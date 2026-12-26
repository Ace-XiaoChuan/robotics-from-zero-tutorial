"""18.12～18.13：固定权重，比较执行前缀和同一时刻的预测集成。"""

import argparse
from collections import Counter
import json
from pathlib import Path
from time import perf_counter

import mujoco
import numpy as np
import torch

import action_chunks as chunks
import visual_demonstrations as push


class Scheduler:
    """每调用一次消费一个仿真控制周期。暂停时不调用，复位时清空。"""
    def __init__(self, model, k=1, ensemble=False):
        if not 1 <= k <= model.h or (ensemble and k != 1):
            raise ValueError("要求 1 ≤ K ≤ H，集成时 K=1")
        self.model, self.k, self.ensemble = model, k, ensemble
        self.reset()

    def reset(self):
        self.t = 0
        self.blocks = []
        self.ms = []

    def __call__(self, rgb, robot):
        t = self.t
        if t % self.k == 0:
            start = perf_counter()
            block = self.model.predict(rgb, robot)
            self.ms.append(1000 * (perf_counter() - start))
            if not self.ensemble:
                self.blocks.clear()
            self.blocks.append((t, block))
        self.blocks = [(s, a) for s, a in self.blocks if t-s < len(a)]
        candidates = [a[t-s] for s, a in self.blocks]
        weights = np.exp(-0.01 * np.arange(len(candidates)))
        self.t += 1
        return np.average(candidates, axis=0, weights=weights)


def metrics(trace):
    after = trace["next_state"]
    distance = np.linalg.norm(after[:, 4:6] - trace["goal_m"], axis=1) * 1000
    motion = np.linalg.norm(after[:, 4:6] - trace["state"][0, 4:6], axis=1) * 1000
    if trace["success"]:
        stage = "success"
    elif distance.min() <= 10:
        stage = "hold"
    elif motion.max() < 1:
        stage = "approach"
    else:
        stage = "push"
    delta = trace["action_m"] - trace["state"][:, :2]
    change = np.linalg.norm(np.diff(delta, axis=0), axis=1).mean() * 1000
    return dict(stage=stage, steps=len(after), final_mm=float(distance[-1]),
                min_mm=float(distance.min()), change_mm=float(change))


def run(data, models, output, test=False):
    torch.set_num_threads(1)
    scene = mujoco.MjModel.from_xml_path(str(push.SCENE))
    cases = list(push.conditions(64, 24) if test else push.conditions(62, 12))
    known = set()
    for split in ("train", "validation"):
        initial = list(map(tuple, chunks.bc.dataset(data / split)[-1]))
        if split == "validation" and not test and initial != list(map(tuple, cases)):
            raise ValueError("验证条件与 18.6 不一致")
        if known.intersection(initial) or len(set(initial)) != len(initial):
            raise ValueError("初态重复")
        known.update(initial)
    if test and known.intersection(map(tuple, cases)):
        raise ValueError("测试初态重复")
    output.mkdir(parents=True)
    report = {}
    low = push.load_policy(data / "push_delta_m.pt")
    for name, k, ensemble in [("low", 1, False), ("mlp1", 1, False),
                              ("mlp4", 1, False), ("mlp4", 4, False),
                              ("act4", 1, False), ("act4", 4, False), ("act4", 1, True)]:
        tag = name + ("_ensemble" if ensemble else f"_k{k}")
        folder = output / tag
        folder.mkdir()
        rows, times = [], []
        if name != "low":
            schedule = Scheduler(chunks.load(models / f"{name}.pt"), k, ensemble)
        for i, case in enumerate(cases):
            if name == "low":
                trace = push.rollout(scene, case, low)
            else:
                schedule.reset()
                trace = push.rollout(scene, case, visual_policy=schedule)
                times.extend(schedule.ms)
            rows.append(metrics(trace))
            np.savez_compressed(folder / f"{i:03}.npz", **trace)
        summary = dict(counts=dict(Counter(r["stage"] for r in rows)),
                       final_mm=float(np.mean([r["final_mm"] for r in rows])),
                       change_mm=float(np.mean([r["change_mm"] for r in rows])),
                       calls=len(times) if times else sum(r["steps"] for r in rows),
                       median_ms=float(np.median(times)) if times else None)
        print(tag, summary, flush=True)
        report[tag] = dict(**summary, cases=rows)
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("data", "models", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--test", action="store_true")
    run(**vars(parser.parse_args()))
