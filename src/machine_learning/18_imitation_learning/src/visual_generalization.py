"""18.8：固定策略，在同一初态上比较图像干预前后的首步命令和闭环结果。"""

import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
import torch

import visual_bc
import visual_demonstrations as push


def camera(mode):
    """仅改变观测。隐藏物体时重新绘制下层，避免留下轮廓。"""
    if mode == "normal":
        return push.render
    if mode == "no_block":
        return lambda q, b, g: push.render(q, None, g)
    if mode == "no_goal":
        return lambda q, b, g: push.render(q, b, None)
    if mode == "blank":
        return lambda q, b, g: np.full((64, 64, 3), 240, dtype=np.uint8)
    if mode == "background":
        return lambda q, b, g: push.render(q, b, g, background=160)
    if mode == "dim":
        return lambda q, b, g: push.render(q, b, g) // 2
    raise ValueError(mode)


def summarize(trace):
    states = trace["next_state"]
    distances = np.linalg.norm(states[:, 4:6] - trace["goal_m"], axis=1) * 1000
    return dict(success=trace["success"], steps=len(states),
                first_mm=((trace["raw_m"][0] - trace["state"][0, :2]) * 1000).tolist(),
                final_mm=float(distances[-1]), min_mm=float(distances.min()),
                travel_mm=float(np.linalg.norm(states[-1, 4:6] - trace["state"][0, 4:6]) * 1000))


def evaluate(model, cases, folder, **kwargs):
    folder.mkdir()
    rows = []
    for i, case in enumerate(cases):
        trace = push.rollout(model, case, **kwargs)
        np.savez_compressed(folder / f"{i:03}.npz", **trace)
        rows.append(summarize(trace))
    return dict(successes=sum(r["success"] for r in rows),
                mean_final_mm=float(np.mean([r["final_mm"] for r in rows])), cases=rows)


def run(data, vision, output):
    torch.set_num_threads(1)
    model = mujoco.MjModel.from_xml_path(str(push.SCENE))
    low = push.load_policy(data / "push_delta_m.pt")
    policies = {name: visual_bc.load_policy(vision / name / "visual.pt")
                for name in ("frozen", "tuned")}
    cases = list(push.conditions(63, 24))
    shifted = np.copy(cases)
    shifted[:, 1] = np.copysign(0.10, shifted[:, 1])
    output.mkdir(parents=True, exist_ok=False)
    report = {}
    for name, policy in {"low": low, **policies}.items():
        options = dict(policy=policy) if name == "low" else dict(visual_policy=policy.predict)
        groups = report[name] = {}
        modes = ["normal", "start"]
        if name != "low":
            modes.extend(["no_block", "no_goal", "blank", "background", "dim"])
        for mode in modes:
            group = evaluate(model, shifted if mode == "start" else cases,
                             output / f"{name}_{mode}",
                             camera=camera("normal" if mode == "start" else mode), **options)
            groups[mode] = group
            if mode not in ("normal", "start"):
                # 每对轨迹只有第一次决策必然共享同一物理状态。
                changes = [np.array(r["first_mm"]) - ref["first_mm"]
                           for r, ref in zip(group["cases"], groups["normal"]["cases"])]
                group["mean_abs_change_mm"] = np.abs(changes).mean(axis=0).tolist()
            print(name, mode, group["successes"], round(group["mean_final_mm"], 2),
                  np.round(group.get("mean_abs_change_mm", []), 2), flush=True)
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("data", "vision", "output"):
        parser.add_argument("--" + arg, type=Path, required=True)
    args = parser.parse_args()
    run(args.data, args.vision, args.output)
