"""18.6：平面推方块，配对俯视 RGB 与专家命令，训练并闭环验证低维 BC。"""

import argparse
import json
from pathlib import Path
import platform

import mujoco
import numpy as np
import torch

from behavior_cloning import fit_statistics, Policy

SCENE = Path(__file__).with_name("push.xml")
SUBSTEPS = 25
LIMIT = 50
PIXELS = (np.arange(64) + 0.5 - 32) * 0.005
X, Y = np.meshgrid(PIXELS, -PIXELS)


def render(q, block, goal, *, background=240):
    """正交投影，像素中心采样。绿色目标环在物体下方。"""
    rgb = np.full((64, 64, 3), background, dtype=np.uint8)
    if goal is not None:
        radius = np.hypot(X - goal[0], Y - goal[1])
        rgb[(radius >= 0.025) & (radius <= 0.032)] = [35, 155, 95]
    if block is not None:
        rgb[(abs(X - block[0]) <= 0.02) & (abs(Y - block[1]) <= 0.02)] = [225, 115, 30]
    rgb[np.hypot(X - q[0], Y - q[1]) <= 0.01] = [35, 95, 195]
    return rgb


def conditions(seed, count):
    rng = np.random.default_rng(seed)
    for _ in range(count):
        x, y, bx, by, gx = rng.uniform(
            [-0.13, -0.08, -0.04, -0.06, 0.05],
            [-0.10, 0.08, 0.0, 0.06, 0.11])
        yield np.array([x, y, bx, by, gx, by])


def expert(q, block, goal):
    # 偏得太远时，先在方块左边留出 15 mm 空隙。
    end = goal[0] - 0.03
    if abs(q[1] - block[1]) > 0.005:
        end = min(end, block[0] - 0.045)
    return np.array([min(q[0] + 0.012, end), block[1]])


def observe(data):
    return np.r_[data.qpos[:2], data.qvel[:2], data.qpos[2:], data.qvel[2:]]


def features(state, goal):
    # 用两个相对位置替代绝对位置，保留推头速度。
    return np.r_[state[4:6] - state[:2], state[2:4], goal - state[4:6]]


@torch.no_grad()
def rollout(model, initial, policy=None, *, goal_only=False, visual_policy=None, camera=render):
    data = mujoco.MjData(model)
    data.qpos[:] = initial[:4]
    goal = initial[4:]
    rows = []
    held = 0
    for _ in range(LIMIT):
        state = observe(data)
        q, block = state[:2], state[4:6]
        rgb = camera(q, block, goal)
        if visual_policy is not None:
            raw = q + visual_policy(rgb, state[:4])
        elif goal_only:
            # 对照：只知道目标和推头位置，始终沿目标高度向右走。
            raw = np.array([min(q[0] + 0.012, goal[0] - 0.03), goal[1]])
        elif policy is None:
            raw = expert(q, block, goal)
        else:
            obs = torch.tensor(features(state, goal), dtype=torch.float32)
            raw = q + policy(obs).numpy()
        if not np.isfinite(raw).all():
            raise ValueError("无效预测")
        action = np.clip(raw, *model.actuator_ctrlrange.T)
        time = data.time
        data.ctrl[:] = action
        mujoco.mj_step(model, data, nstep=SUBSTEPS)
        after = observe(data)
        rows.append((time, rgb, state, raw, action, after))
        inside = np.linalg.norm(goal - after[4:6]) <= 0.01
        slow = np.linalg.norm(after[6:]) <= 0.01
        held = held + 1 if inside and slow else 0
        if held == 4:
            break
    names = ("time_s", "rgb", "state", "raw_m", "action_m", "next_state")
    return dict(zip(names, map(np.stack, zip(*rows))), goal_m=goal, success=held == 4)


def samples(paths):
    inputs, labels = [], []
    for path in paths:
        with np.load(path) as episode:
            state = episode["state"]
            inputs.extend(features(s, episode["goal_m"]) for s in state)
            labels.extend(episode["action_m"] - state[:, :2])
    return torch.tensor(np.stack(inputs), dtype=torch.float32), torch.tensor(
        np.stack(labels), dtype=torch.float32)


def train(paths, output):
    torch.set_num_threads(1)
    torch.manual_seed(7)
    x, y = samples(paths)
    # 复用 18.3 的 6 → 2 网络，这里的输出为推头位置增量（m）。
    policy = Policy(fit_statistics(x, y))
    target = (y - policy.action_mean) / policy.action_scale
    optimizer = torch.optim.Adam(policy.parameters(), lr=0.001)
    for _ in range(80):
        for batch in torch.randperm(len(x)).split(128):
            loss = torch.nn.functional.mse_loss(policy.normalized(x[batch]), target[batch])
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
    torch.save(policy.state_dict(), output)
    return len(x)


def load_policy(path):
    state = torch.load(path, weights_only=True, map_location="cpu")
    policy = Policy(state)
    policy.load_state_dict(state)
    return policy.eval()


def run(output):
    output.mkdir(parents=True, exist_ok=False)
    model = mujoco.MjModel.from_xml_path(str(SCENE))
    split = {"train": list(conditions(61, 64)), "validation": list(conditions(62, 12))}
    report = {"python": platform.python_version(), "numpy": np.__version__,
              "mujoco": mujoco.__version__, "torch": str(torch.__version__)}
    for name, cases in split.items():
        folder = output / name
        folder.mkdir()
        for i, case in enumerate(cases):
            episode = rollout(model, case)
            if not episode["success"]:
                raise ValueError(f"专家超时：{name}/{i}")
            np.savez_compressed(folder / f"{i:03}.npz", **episode)
    path = output / "push_delta_m.pt"
    report["train_rows"] = train(sorted((output / "train").glob("*.npz")), path)
    policy = load_policy(path)
    x, y = samples(sorted((output / "validation").glob("*.npz")))
    with torch.no_grad():
        report["validation_rows"] = len(x)
        report["rmse_mm"] = (1000 * (policy(x) - y).square().mean(0).sqrt()).tolist()
    results = []
    (output / "rollout").mkdir()
    for i, case in enumerate(split["validation"]):
        trace = rollout(model, case, policy)
        np.savez_compressed(output / "rollout" / f"{i:03}.npz", **trace)
        error = case[4:] - trace["next_state"][-1, 4:6]
        results.append(dict(id=i, success=trace["success"], steps=len(trace["state"]),
                            final_mm=float(np.linalg.norm(error) * 1000)))
    report["successes"] = sum(row["success"] for row in results)
    report["goal_only_successes"] = sum(
        rollout(model, case, goal_only=True)["success"] for case in split["validation"])
    report["validation"] = results
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    print(json.dumps(run(parser.parse_args().output), indent=2))
