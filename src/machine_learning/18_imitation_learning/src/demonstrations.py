"""两关节反馈专家：按控制周期采集、检查并物理回放独立 episode。"""

import argparse
from dataclasses import asdict, dataclass
import hashlib
import json
import math
from pathlib import Path
import platform

import mujoco
import numpy as np


MODEL_DIR = Path(__file__).resolve().parents[3] / "simulation" / "mujoco" / "models"
JOINTS = ("shoulder", "elbow")
ACTUATORS = ("shoulder_servo", "elbow_servo")
ARRAY_FIELDS = ("observations", "actions", "next_observations", "times_s", "terminated", "truncated")


@dataclass(frozen=True)
class Config:
    control_stride: int = 5
    max_seconds: float = 6.0
    max_offset_rad: float = 0.1
    position_tolerance_rad: float = 0.01
    velocity_tolerance_rad_s: float = 0.05
    hold_seconds: float = 0.2
    force_limit_nm: float = 8.0


def scene_sha256():
    digest = hashlib.sha256()
    for name in ("arm_scene.xml", "planar_arm.xml"):
        digest.update(name.encode())
        digest.update((MODEL_DIR / name).read_bytes())
    return digest.hexdigest()


def validate_config(config, physics_dt_s):
    if type(config.control_stride) is not int or config.control_stride <= 0:
        raise ValueError("control_stride 必须为正整数")
    for name, value in asdict(config).items():
        if isinstance(value, bool) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name} 必须为有限正数")
    if not math.isfinite(physics_dt_s) or physics_dt_s <= 0:
        raise ValueError("physics_dt_s 必须为有限正数")
    period = physics_dt_s * config.control_stride
    steps = config.max_seconds / period
    if steps < 1 or not math.isclose(steps, round(steps), abs_tol=1e-9, rel_tol=0):
        raise ValueError("max_seconds 必须为控制周期的正整数倍")


def make_model(config):
    model = mujoco.MjModel.from_xml_path(str(MODEL_DIR / "arm_scene.xml"))
    validate_config(config, float(model.opt.timestep))
    for name in ACTUATORS:
        model.actuator_forcerange[model.actuator(name).id] = [-config.force_limit_nm, config.force_limit_nm]
    return model


def control_bounds(model):
    return np.array([model.actuator_ctrlrange[model.actuator(name).id] for name in ACTUATORS])


def joint_vector(values, bounds, name):
    result = np.asarray(values, dtype=float)
    if result.shape != (2,) or not np.isfinite(result).all():
        raise ValueError(f"{name} 必须包含两个有限关节角，单位 rad")
    if np.any(result < bounds[:, 0]) or np.any(result > bounds[:, 1]):
        raise ValueError(f"{name} 超出关节目标范围")
    return result


def reset_state(model, initial_q, initial_qvel):
    data = mujoco.MjData(model)
    mujoco.mj_resetDataKeyframe(model, data, model.key("home").id)
    for index, (joint, actuator) in enumerate(zip(JOINTS, ACTUATORS)):
        data.joint(joint).qpos[0] = initial_q[index]
        data.joint(joint).qvel[0] = initial_qvel[index]
        data.actuator(actuator).ctrl[0] = initial_q[index]
    mujoco.mj_forward(model, data)
    return data


def observe(data, goal):
    """返回独立快照：[q肩,q肘,qd肩,qd肘,goal肩,goal肘]。"""
    q = [data.joint(name).qpos[0] for name in JOINTS]
    velocity = [data.joint(name).qvel[0] for name in JOINTS]
    return np.array([*q, *velocity, *goal], dtype=float)


def expert_action(observation, max_offset_rad, bounds):
    q, goal = observation[:2], observation[4:6]
    offset = np.clip(goal - q, -max_offset_rad, max_offset_rad)
    return np.clip(q + offset, bounds[:, 0], bounds[:, 1])


def apply_action(model, data, action, control_stride):
    for name, value in zip(ACTUATORS, action):
        data.actuator(name).ctrl[0] = value
    for _ in range(control_stride):
        mujoco.mj_step(model, data)
    mujoco.mj_forward(model, data)


def collect_episode(initial_q, goal, config=None, episode_id=0):
    config = config or Config()
    model = make_model(config)
    bounds = control_bounds(model)
    initial_q = joint_vector(initial_q, bounds, "initial_q")
    goal = joint_vector(goal, bounds, "goal")
    data = reset_state(model, initial_q, np.zeros(2))
    period = float(model.opt.timestep) * config.control_stride
    maximum_steps = round(config.max_seconds / period)
    observations, actions, next_observations = [], [], []
    times, terminated, truncated = [float(data.time)], [], []
    in_range_since = None

    for step in range(maximum_steps):
        observation = observe(data, goal)
        action = expert_action(observation, config.max_offset_rad, bounds)
        apply_action(model, data, action, config.control_stride)
        next_observation = observe(data, goal)
        now = float(data.time)

        in_range = (np.max(np.abs(next_observation[:2] - goal)) <= config.position_tolerance_rad
                    and np.max(np.abs(next_observation[2:4])) <= config.velocity_tolerance_rad_s)
        in_range_since = (now if in_range_since is None else in_range_since) if in_range else None
        success = in_range_since is not None and now - in_range_since >= config.hold_seconds - 1e-12
        timeout = step + 1 == maximum_steps and not success

        observations.append(observation)
        actions.append(action)
        next_observations.append(next_observation)
        times.append(now)
        terminated.append(success)
        truncated.append(timeout)
        if success or timeout:
            break

    episode = {
        "observations": np.asarray(observations), "actions": np.asarray(actions),
        "next_observations": np.asarray(next_observations), "times_s": np.asarray(times),
        "terminated": np.asarray(terminated, dtype=bool), "truncated": np.asarray(truncated, dtype=bool),
        "metadata": {
            "schema_version": 1, "episode_id": int(episode_id), "config": asdict(config),
            "python": platform.python_version(), "mujoco": mujoco.__version__, "numpy": np.__version__,
            "scene_sha256": scene_sha256(), "physics_dt_s": float(model.opt.timestep),
            "joint_order": list(JOINTS), "action_semantics": "absolute_joint_position_rad",
            "observation_fields": ["shoulder_rad", "elbow_rad", "shoulder_rad_s", "elbow_rad_s",
                                   "goal_shoulder_rad", "goal_elbow_rad"],
            "control_bounds_rad": bounds.tolist(), "initial_q_rad": initial_q.tolist(),
            "initial_qvel_rad_s": [0.0, 0.0], "goal_rad": goal.tolist(),
        },
    }
    validate_episode(episode)
    return episode


def validate_episode(episode):
    """校验训练/回放依赖的形状、因果配对、时间和结束标志。"""
    try:
        metadata = episode["metadata"]
        config = Config(**metadata["config"])
        validate_config(config, metadata["physics_dt_s"])
        if type(metadata["episode_id"]) is not int or metadata["episode_id"] < 0:
            raise ValueError("episode_id 必须为非负整数")
        for name in ("python", "mujoco", "numpy"):
            if not isinstance(metadata[name], str) or not metadata[name].strip():
                raise ValueError(f"缺少有效的 {name} 版本")
        digest = metadata["scene_sha256"]
        if (not isinstance(digest, str) or len(digest) != 64
                or any(character not in "0123456789abcdef" for character in digest)):
            raise ValueError("scene_sha256 必须为 64 位十六进制摘要")
        actions = np.asarray(episode["actions"])
        count = len(actions)
        shapes = {"observations": (count, 6), "actions": (count, 2),
                  "next_observations": (count, 6), "times_s": (count + 1,),
                  "terminated": (count,), "truncated": (count,)}
        if count == 0 or metadata["schema_version"] != 1 or metadata["joint_order"] != list(JOINTS):
            raise ValueError("episode 为空、格式版本或关节顺序不匹配")
        if metadata["action_semantics"] != "absolute_joint_position_rad":
            raise ValueError("动作语义不匹配")
        for name, shape in shapes.items():
            array = np.asarray(episode[name])
            if array.shape != shape or array.dtype.kind not in "fibu" or not np.isfinite(array).all():
                raise ValueError(f"{name} 形状错误或包含非法数值")
        obs, following = episode["observations"], episode["next_observations"]
        bounds = np.asarray(metadata["control_bounds_rad"], dtype=float)
        if bounds.shape != (2, 2) or not np.isfinite(bounds).all() or np.any(bounds[:, 0] >= bounds[:, 1]):
            raise ValueError("control_bounds_rad 无效")
        initial = joint_vector(metadata["initial_q_rad"], bounds, "initial_q")
        goal = joint_vector(metadata["goal_rad"], bounds, "goal")
        initial_velocity = np.asarray(metadata["initial_qvel_rad_s"], dtype=float)
        if initial_velocity.shape != (2,) or not np.isfinite(initial_velocity).all():
            raise ValueError("初速度无效")
        if not np.array_equal(obs[0], np.r_[initial, initial_velocity, goal]):
            raise ValueError("初始观测与元数据不一致")
        if not np.array_equal(following[:-1], obs[1:]):
            raise ValueError("动作前后观测不连贯，可能发生时间错配")
        if not np.all(obs[:, 4:6] == goal) or not np.all(following[:, 4:6] == goal):
            raise ValueError("episode 内目标发生变化")
        if np.any(actions < bounds[:, 0]) or np.any(actions > bounds[:, 1]):
            raise ValueError("动作超过实发目标范围")
        period = metadata["physics_dt_s"] * config.control_stride
        times = episode["times_s"]
        if (not math.isfinite(period) or period <= 0 or abs(times[0]) > 1e-12
                or not np.allclose(np.diff(times), period, rtol=0, atol=1e-10)
                or times[-1] > config.max_seconds + 1e-10):
            raise ValueError("仿真时间未按控制周期对齐")
        terminal, timeout = episode["terminated"], episode["truncated"]
        if terminal.dtype != bool or timeout.dtype != bool:
            raise ValueError("结束标志必须为布尔数组")
        if (terminal[:-1].any() or timeout[:-1].any() or bool(terminal[-1]) == bool(timeout[-1])):
            raise ValueError("只能在最后一次转换标记成功或时间截断")
        if timeout[-1] and not math.isclose(times[-1], config.max_seconds, abs_tol=1e-10, rel_tol=0):
            raise ValueError("时间截断未发生在时限")
        # 从保存的响应重新计算结束条件，不能只信任文件中的 success 标记。
        within = (np.max(np.abs(following[:, :2] - goal), axis=1) <= config.position_tolerance_rad) & (
            np.max(np.abs(following[:, 2:4]), axis=1) <= config.velocity_tolerance_rad_s)
        in_range_since = None
        for index, in_range in enumerate(within):
            now = times[index + 1]
            if not in_range:
                in_range_since = None
            elif in_range_since is None:
                in_range_since = now
            success = in_range_since is not None and now - in_range_since >= config.hold_seconds - 1e-12
            if bool(terminal[index]) != success:
                raise ValueError("成功标志与实际到位状态或保持时长不一致")
    except (KeyError, TypeError, IndexError) as error:
        raise ValueError(f"episode 字段或元数据无效：{error}") from error


def save_episode(path, episode):
    validate_episode(episode)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        np.savez_compressed(stream, **{name: episode[name] for name in ARRAY_FIELDS},
                            metadata_json=np.array(json.dumps(episode["metadata"], ensure_ascii=False)))


def load_episode(path):
    try:
        with np.load(path, allow_pickle=False) as archive:
            episode = {name: archive[name].copy() for name in ARRAY_FIELDS}
            episode["metadata"] = json.loads(str(archive["metadata_json"].item()))
    except (KeyError, TypeError, json.JSONDecodeError) as error:
        raise ValueError(f"episode 文件格式无效：{error}") from error
    validate_episode(episode)
    return episode


def replay_episode(episode):
    validate_episode(episode)
    metadata = episode["metadata"]
    if metadata["scene_sha256"] != scene_sha256() or metadata["mujoco"] != mujoco.__version__:
        raise ValueError("模型内容或 MuJoCo 版本不匹配，无法按原条件回放")
    config = Config(**metadata["config"])
    model = make_model(config)
    if (not np.array_equal(control_bounds(model), metadata["control_bounds_rad"])
            or not math.isclose(float(model.opt.timestep), metadata["physics_dt_s"], abs_tol=1e-15)):
        raise ValueError("执行器范围或物理步长不匹配")
    data = reset_state(model, metadata["initial_q_rad"], metadata["initial_qvel_rad_s"])
    maximum_q, maximum_velocity, maximum_time = 0.0, 0.0, 0.0
    for index, action in enumerate(episode["actions"]):
        apply_action(model, data, action, config.control_stride)
        actual = observe(data, metadata["goal_rad"])
        expected = episode["next_observations"][index]
        maximum_q = max(maximum_q, float(np.max(np.abs(actual[:2] - expected[:2]))))
        maximum_velocity = max(maximum_velocity, float(np.max(np.abs(actual[2:4] - expected[2:4]))))
        maximum_time = max(maximum_time, abs(float(data.time) - episode["times_s"][index + 1]))
    return {"episode_id": metadata["episode_id"], "replayed_transitions": len(episode["actions"]),
            "source_success": bool(episode["terminated"][-1]),
            "max_q_error_rad": maximum_q, "max_qvel_error_rad_s": maximum_velocity,
            "max_time_error_s": maximum_time,
            "passed": maximum_q <= 1e-9 and maximum_velocity <= 1e-9 and maximum_time <= 1e-10}


def episode_summary(episode):
    final = episode["next_observations"][-1]
    goal = np.asarray(episode["metadata"]["goal_rad"])
    return {"episode_id": episode["metadata"]["episode_id"],
            "transitions": len(episode["actions"]), "duration_s": float(episode["times_s"][-1]),
            "success": bool(episode["terminated"][-1]),
            "end_reason": "success" if episode["terminated"][-1] else "time_limit",
            "final_q_rad": final[:2].tolist(), "final_qvel_rad_s": final[2:4].tolist(),
            "final_goal_error_rad": (goal - final[:2]).tolist()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("collect", help="采集独立 episode，输出目录中的已有文件不会被覆盖")
    collect.add_argument("--output", required=True, type=Path)
    collect.add_argument("--episodes", type=int, default=1)
    collect.add_argument("--seed", type=int, default=0)
    collect.add_argument("--initial", type=float, nargs=2, default=[0.0, 0.0], metavar=("SHOULDER", "ELBOW"))
    collect.add_argument("--goal", type=float, nargs=2, default=[0.5, -0.8], metavar=("SHOULDER", "ELBOW"))
    collect.add_argument("--max-seconds", type=float, default=6.0)
    collect.add_argument("--force-limit", type=float, default=8.0, help="单个执行器力矩上限，N·m")
    for name in ("inspect", "replay"):
        command = commands.add_parser(name, help="检查字段和第一条转换" if name == "inspect" else "执行保存动作并比较轨迹")
        command.add_argument("--episode", required=True, type=Path)
    args = parser.parse_args()

    try:
        if args.command == "collect":
            if args.episodes <= 0:
                raise ValueError("episodes 必须为正整数")
            files = [args.output / f"episode_{index:04d}.npz" for index in range(args.episodes)]
            if any(path.exists() for path in files):
                raise FileExistsError("目标 episode 已存在，请换一个输出目录")
            rng = np.random.default_rng(args.seed)
            config = Config(max_seconds=args.max_seconds, force_limit_nm=args.force_limit)
            summaries = []
            for index, path in enumerate(files):
                initial = args.initial if index == 0 else rng.uniform([-0.6, -0.8], [0.6, 0.8])
                goal = args.goal if index == 0 else rng.uniform([-0.9, -1.2], [0.9, 1.2])
                episode = collect_episode(initial, goal, config, episode_id=index)
                episode["metadata"]["collection_seed"] = args.seed
                save_episode(path, episode)
                summaries.append(episode_summary(episode))
            result = {"episodes": len(files), "successes": sum(item["success"] for item in summaries),
                      "files": [str(path) for path in files], "episode_summaries": summaries}
        else:
            episode = load_episode(args.episode)
            if args.command == "replay":
                result = replay_episode(episode)
            else:
                result = {**episode_summary(episode), "observation_shape": list(episode["observations"].shape),
                          "action_shape": list(episode["actions"].shape), "metadata": episode["metadata"],
                          "first_transition": {"time_s": float(episode["times_s"][0]),
                              "observation": episode["observations"][0].tolist(),
                              "action_rad": episode["actions"][0].tolist(),
                              "next_time_s": float(episode["times_s"][1]),
                              "next_observation": episode["next_observations"][0].tolist()}}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("passed", True) else 1
    except (ValueError, OSError) as error:
        parser.exit(2, f"错误：{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
