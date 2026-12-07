"""18.4：固定低维 BC 策略，在独立初态上用真实动力学与反馈专家成对评估。"""

import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import platform
from time import perf_counter

import mujoco
import numpy as np
import torch

import demonstrations as demo
from behavior_cloning import CONTRACT_KEYS, OBSERVATION_FIELDS, load_policy


class RolloutStopped(ValueError):
    """运行中停止，同时携带停止前已完成的转换和明确的异常结果。"""

    def __init__(self, message, trace, summary):
        super().__init__(message)
        self.trace, self.summary = trace, summary


def deployment_model(contract):
    """先匹配采集时的模型、动作与时间条件，再允许策略发出命令。"""
    config = demo.Config(**contract["config"])
    model = demo.make_model(config)
    actual = {"schema_version": 1, "joint_order": list(demo.JOINTS),
              "observation_fields": OBSERVATION_FIELDS,
              "action_semantics": "absolute_joint_position_rad",
              "control_bounds_rad": demo.control_bounds(model).tolist(),
              "physics_dt_s": float(model.opt.timestep), "config": asdict(config),
              "scene_sha256": demo.scene_sha256(), "mujoco": mujoco.__version__}
    for key in CONTRACT_KEYS:
        if contract[key] != actual[key]:
            raise ValueError(f"当前执行环境与 checkpoint 的 {key} 不匹配")
    return model, config


def source_identities(checkpoint, data_dir):
    """核对训练和验证的原始文件摘要，返回需要从独立测试排除的初态与目标。"""
    identities, seen = [], set()
    for subset in ("train", "validation"):
        records = checkpoint["training"]["split"][subset]
        if not records:
            raise ValueError("checkpoint 缺少训练或验证文件记录")
        for record in records:
            name = record["file"]
            if Path(name).name != name or name in seen:
                raise ValueError("训练与验证文件记录重复或文件名无效")
            seen.add(name)
            path = Path(data_dir) / name
            if hashlib.sha256(path.read_bytes()).hexdigest() != record["sha256"]:
                raise ValueError(f"示教文件摘要与 checkpoint 不匹配：{path}")
            episode = demo.load_episode(path)
            metadata = episode["metadata"]
            if any(metadata[key] != checkpoint["contract"][key] for key in CONTRACT_KEYS):
                raise ValueError(f"示教文件与 checkpoint 执行条件不一致：{path}")
            identities.append(metadata["initial_q_rad"] + metadata["initial_qvel_rad_s"] + metadata["goal_rad"])
    return identities


def make_cases(count, seed, excluded):
    """在原采集范围内预先固定新条件，禁止与训练、验证或本次其他条件重复。"""
    if type(count) is not int or count <= 0:
        raise ValueError("episodes 必须为正整数")
    rng = np.random.default_rng(seed)
    identities = list(excluded)
    cases = []
    for index in range(count):
        initial = rng.uniform([-0.6, -0.8], [0.6, 0.8]).tolist()
        goal = rng.uniform([-0.9, -1.2], [0.9, 1.2]).tolist()
        identity = initial + [0.0, 0.0] + goal
        if any(np.allclose(identity, other, atol=1e-12, rtol=0) for other in identities):
            raise ValueError("测试条件与训练、验证或其他测试条件重复，请预留不同初态与目标")
        identities.append(identity)
        cases.append({"case_id": index, "initial_q_rad": initial, "goal_rad": goal})
    return cases


def episode_result(rows, times, final, goal, config, reason, error=None):
    """只汇总已完整执行且响应有效的转换；零转换的异常不虚构误差。"""
    count = len(rows["commands_rad"])
    widths = {"observations": 6, "next_observations": 6, "raw_actions_rad": 2,
              "commands_rad": 2, "expert_actions_rad": 2}
    trace = {key: np.asarray(value).reshape(count, widths[key]) if key in widths else
             np.asarray(value, dtype=bool if key in ("terminated", "truncated") else float)
             for key, value in rows.items()}
    trace["times_s"] = np.asarray(times)
    success = reason == "success"
    position_ok = np.max(np.abs(final[:2] - goal)) <= config.position_tolerance_rad
    velocity_ok = np.max(np.abs(final[2:4])) <= config.velocity_tolerance_rad_s
    failure = None if success else (reason if error else
              "position_not_reached" if not position_ok else
              "not_settled" if not velocity_ok else "hold_incomplete")
    summary = {"success": success, "end_reason": reason, "failure_stage": failure,
               "transitions": count, "duration_s": times[-1],
               "completion_time_s": times[-1] if success else None,
               "final_q_rad": final[:2].tolist(), "final_qvel_rad_s": final[2:4].tolist(),
               "final_goal_error_rad": (goal - final[:2]).tolist(),
               "action_rmse_rad": None, "tracking_rmse_rad": None,
               "clipped_steps": int(np.any(trace["raw_actions_rad"] != trace["commands_rad"], axis=1).sum()),
               "mean_inference_ms": float(trace["inference_ms"].mean()) if count else None}
    if count:
        # 动作误差在该 actor 自己访问的状态上计算，跟踪误差使用执行后的角度。
        action_error = trace["raw_actions_rad"] - trace["expert_actions_rad"]
        tracking_error = trace["next_observations"][:, :2] - trace["commands_rad"]
        summary["action_rmse_rad"] = np.sqrt((action_error ** 2).mean(0)).tolist()
        summary["tracking_rmse_rad"] = np.sqrt((tracking_error ** 2).mean(0)).tolist()
    if error:
        summary["error"] = error
    return trace, summary


@torch.no_grad()
def run_episode(policy, initial, goal, contract):
    """policy=None 为专家基线；每次重新读取实际状态，不读取示教的下一帧。"""
    model, config = deployment_model(contract)
    bounds = demo.control_bounds(model)
    initial = demo.joint_vector(initial, bounds, "initial")
    goal = demo.joint_vector(goal, bounds, "goal")
    data = demo.reset_state(model, initial, np.zeros(2))
    period = float(model.opt.timestep) * config.control_stride
    if policy is not None:
        policy.eval()
    fields = ("observations", "raw_actions_rad", "commands_rad", "expert_actions_rad",
              "next_observations", "inference_ms", "terminated", "truncated")
    rows = {key: [] for key in fields}
    times, in_range_since = [float(data.time)], None
    maximum_steps = round(config.max_seconds / period)

    def stop(reason, message, observation):
        trace, summary = episode_result(rows, times, observation, goal, config, reason, message)
        raise RolloutStopped(message, trace, summary)

    for step in range(maximum_steps):
        observation = demo.observe(data, goal)
        expert = demo.expert_action(observation, config.max_offset_rad, bounds)
        started = perf_counter()
        if policy is None:
            raw = expert.copy()
        else:
            tensor = torch.tensor(observation[None], dtype=torch.float32)
            prediction = policy(tensor)
            if prediction.shape != (1, 2):
                stop("invalid_prediction", "策略预测必须为 [1,2] 的绝对关节目标", observation)
            raw = prediction[0].cpu().numpy().astype(float)
        elapsed_ms = (perf_counter() - started) * 1000
        if not np.isfinite(raw).all():
            stop("invalid_prediction", "策略预测含非有限数值，已停止，未发送该命令", observation)
        command = np.clip(raw, bounds[:, 0], bounds[:, 1])

        # 唯一运动入口是执行器 ctrl 和 mj_step；qpos 只在复位时写入。
        demo.apply_action(model, data, command, config.control_stride)
        following = demo.observe(data, goal)
        now = float(data.time)
        if not np.isfinite(following).all() or not np.isclose(now, (step + 1) * period, atol=1e-10, rtol=0):
            stop("invalid_simulation", "仿真响应无效或时间未按周期推进，已停止；保留此前有效转换", observation)
        position_ok = np.max(np.abs(following[:2] - goal)) <= config.position_tolerance_rad
        velocity_ok = np.max(np.abs(following[2:4])) <= config.velocity_tolerance_rad_s
        within = position_ok and velocity_ok
        in_range_since = (now if in_range_since is None else in_range_since) if within else None
        success = in_range_since is not None and now - in_range_since >= config.hold_seconds - 1e-12
        timeout = step + 1 == maximum_steps and not success
        values = (observation, raw, command, expert, following, elapsed_ms, success, timeout)
        for key, value in zip(fields, values):
            rows[key].append(value)
        times.append(now)
        if success or timeout:
            break

    return episode_result(rows, times, following, goal, config, "success" if success else "time_limit")


def aggregate(summaries):
    """成功率按尝试计数，误差按实际决策行加权，完成时间仅包含成功尝试。"""
    successes = [item for item in summaries if item["success"]]
    measured = [item for item in summaries if item["transitions"]]
    counts = np.array([item["transitions"] for item in measured])
    result = {"attempts": len(summaries), "successes": len(successes),
              "success_rate": len(successes) / len(summaries) if summaries else None,
              "mean_completion_time_s": float(np.mean([item["completion_time_s"] for item in successes]))
                                         if successes else None,
              "failure_counts": {}, "episodes": summaries}
    for key in ("action_rmse_rad", "tracking_rmse_rad"):
        result[key] = np.sqrt(np.average(np.array([item[key] for item in measured]) ** 2,
                                         axis=0, weights=counts)).tolist() if measured else None
    for item in summaries:
        if not item["success"]:
            stage = item["failure_stage"]
            result["failure_counts"][stage] = result["failure_counts"].get(stage, 0) + 1
    return result


def evaluate_checkpoint(checkpoint_path, data_dir, output, *, episodes=1, seed=23):
    torch.set_num_threads(1)
    policy, checkpoint = load_policy(checkpoint_path)
    deployment_model(checkpoint["contract"])
    excluded = source_identities(checkpoint, data_dir)
    cases = make_cases(episodes, seed, excluded)
    report = {"schema_version": 1, "checkpoint_sha256": hashlib.sha256(Path(checkpoint_path).read_bytes()).hexdigest(),
              "best_epoch": checkpoint["training"]["best_epoch"],
              "versions": {"python": platform.python_version(), "numpy": np.__version__,
                           "mujoco": mujoco.__version__, "torch": str(torch.__version__)},
              "contract": checkpoint["contract"], "source_split": checkpoint["training"]["split"],
              "test_seed": seed, "excluded_conditions": len(excluded), "cases": cases}
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    # 清单在执行前落盘，失败场景不能被事后丢弃或换掉。
    (output / "cases.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    summaries = {"bc": [], "expert": []}
    jobs = [(case, name) for case in cases for name in ("bc", "expert")]
    report["evaluation_status"], report["not_run"] = "complete", []
    for job_index, (case, name) in enumerate(jobs):
        actor = policy if name == "bc" else None
        try:
            trace, summary = run_episode(actor, case["initial_q_rad"], case["goal_rad"], checkpoint["contract"])
        except RolloutStopped as stopped:
            trace, summary = stopped.trace, stopped.summary
            report["evaluation_status"] = "aborted"
            report["not_run"] = [{"case_id": pending["case_id"], "actor": pending_name}
                                 for pending, pending_name in jobs[job_index + 1:]]
        summary["case_id"] = case["case_id"]
        summaries[name].append(summary)
        metadata = {"actor": name, "case": case, "contract": checkpoint["contract"], "summary": summary}
        with (output / f"{name}_{case['case_id']:04d}.npz").open("xb") as stream:
            np.savez_compressed(stream, **trace, metadata_json=np.array(json.dumps(metadata, ensure_ascii=False)))
        if report["evaluation_status"] == "aborted":
            break
    report.update({name: aggregate(items) for name, items in summaries.items()})
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", required=True, type=Path)
    parser.add_argument("--data", required=True, type=Path, help="该 checkpoint 使用的原始示教目录，用于核对独立条件")
    parser.add_argument("--output", required=True, type=Path, help="尚不存在的结果目录")
    parser.add_argument("--episodes", type=int, default=1)
    parser.add_argument("--seed", type=int, default=23)
    args = parser.parse_args()
    try:
        report = evaluate_checkpoint(args.checkpoint, args.data, args.output, episodes=args.episodes, seed=args.seed)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2 if report["evaluation_status"] == "aborted" else 0
    except (ValueError, OSError, KeyError, TypeError, RuntimeError) as error:
        parser.exit(2, f"错误：{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
