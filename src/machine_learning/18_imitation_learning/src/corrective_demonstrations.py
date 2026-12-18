"""18.5：固定起点、标注数与训练预算，比较普通示教和一轮策略访问状态标注。"""

import argparse
import copy
import hashlib
import json
from pathlib import Path
import platform

import mujoco
import numpy as np
import torch

import behavior_cloning as bc
import demonstrations as demo
import policy_rollout as rollout


def identities(cases):
    return [case["initial_q_rad"] + [0.0, 0.0] + case["goal_rad"] for case in cases]


def development_cases(source, count, validation_count):
    # 18.4 的旧测试已用于提出问题，既不拿来训练，也不把它当成新验证。
    previous = rollout.make_cases(8, 23, [])
    excluded = source + identities(previous)
    additions = rollout.make_cases(count, 31, excluded)
    validation = rollout.make_cases(validation_count, 37, excluded + identities(additions))
    return additions, validation


def source_samples(checkpoint, directory, subset):
    episodes = [demo.load_episode(directory / item["file"])
                for item in checkpoint["training"]["split"][subset]]
    return tuple(np.concatenate([episode[key] for episode in episodes])
                 for key in ("observations", "actions"))


def run_cases(policy, cases, contract):
    traces, summaries = [], []
    for case in cases:
        trace, summary = rollout.run_episode(policy, case["initial_q_rad"], case["goal_rad"], contract)
        traces.append(trace)
        summaries.append(dict(summary, case_id=case["case_id"]))
    return traces, rollout.aggregate(summaries)


def labeled_pairs(traces, lengths=None):
    """每个访问状态配同状态专家标签。绝不将策略的实发命令当成纠正标签。"""
    if lengths is None:
        lengths = [len(t["observations"]) for t in traces]
    return tuple(np.concatenate([trace[key][:n] for trace, n in zip(traces, lengths)])
                 for key in ("observations", "expert_actions_rad"))


def matched_additions(original, expert, visited):
    # 每个新起点只取两次执行共有的时段，避免超时的策略获得更多标签。
    if not expert or len(expert) != len(visited):
        raise ValueError("每个新增条件都需要一对轨迹")
    for a, b in zip(expert, visited):
        if not np.array_equal(a["observations"][0], b["observations"][0]):
            raise ValueError("两条轨迹的初态与目标必须相同")
    lengths = [min(len(a["observations"]), len(b["observations"])) for a, b in zip(expert, visited)]
    indices = np.random.default_rng(41).integers(len(original[0]), size=sum(lengths))
    return lengths, {"repeat": tuple(x[indices] for x in original),
                     "expert": labeled_pairs(expert, lengths),
                     "corrected": labeled_pairs(visited, lengths)}


def tensors(samples):
    return tuple(torch.as_tensor(a, dtype=torch.float32) for a in samples)


def fine_tune(base, original, extra, epochs):
    """各组从同一份 BC 副本出发，固定标准化统计、打乱次序与更新次数。"""
    policy = copy.deepcopy(base)
    policy.train()
    obs, actions = tensors(tuple(np.concatenate([a, b]) for a, b in zip(original, extra)))
    targets = (actions - policy.action_mean) / policy.action_scale
    optimizer = torch.optim.Adam(policy.parameters(), lr=0.001)
    rng = torch.Generator().manual_seed(43)
    for _ in range(epochs):
        for batch in torch.randperm(len(obs), generator=rng).split(128):
            optimizer.zero_grad(set_to_none=True)
            prediction = policy.normalized(obs[batch])
            loss = torch.nn.functional.mse_loss(prediction, targets[batch])
            if not torch.isfinite(loss):
                raise ValueError("微调损失不是有限值")
            loss.backward()
            optimizer.step()
    return policy.eval()


def velocity_coverage(obs, low, high):
    v = obs[:, 3]  # elbow_rad_s
    return {"rows": len(v), "min_rad_s": float(v.min()), "max_rad_s": float(v.max()),
            "outside_rows": int(((v < low) | (v > high)).sum())}


def validation_metrics(model, traces, summary, offline, frozen, low, high):
    # 固定同一批旧策略观测比较命令，然后用各自的新轨迹比较实际到达情况。
    final = np.array([s["final_goal_error_rad"] for s in summary["episodes"]])
    return {"offline_rmse_rad": bc.evaluate(model, offline)["rmse_rad"],
            "frozen_rmse_rad": bc.evaluate(model, frozen)["rmse_rad"],
            "mean_final_max_error_rad": float(np.abs(final).max(axis=1).mean()),
            "elbow_velocity": velocity_coverage(np.concatenate([t["observations"] for t in traces]), low, high),
            "rollout": summary}


def experiment(checkpoint_path, data_dir, output, *, count=16, validation_count=8, epochs=100):
    if epochs < 1:
        raise ValueError("epochs 必须为正整数")
    torch.set_num_threads(1)
    base, checkpoint = bc.load_policy(checkpoint_path)
    contract = checkpoint["contract"]
    rollout.deployment_model(contract)
    source = rollout.source_identities(checkpoint, data_dir)
    additions, validation = development_cases(source, count, validation_count)
    original = source_samples(checkpoint, data_dir, "train")
    offline = tensors(source_samples(checkpoint, data_dir, "validation"))
    low, high = original[0][:, 3].min(), original[0][:, 3].max()
    report = {"versions": {"python": platform.python_version(), "mujoco": mujoco.__version__,
                           "numpy": np.__version__, "torch": str(torch.__version__)},
              "checkpoint_sha256": hashlib.sha256(checkpoint_path.read_bytes()).hexdigest(),
              "source_split": checkpoint["training"]["split"], "contract": contract,
              "best_epoch": checkpoint["training"]["best_epoch"],
              "config": {"epochs": epochs, "batch_size": 128, "learning_rate": 0.001,
                         "repeat_seed": 41, "shuffle_seed": 43, "addition_seed": 31, "validation_seed": 37},
              "additions": additions, "validation": validation}
    output.mkdir(parents=True, exist_ok=False)

    def save(name, content):
        (output / name).write_text(json.dumps(content, ensure_ascii=False, indent=2,
                                              allow_nan=False) + "\n")

    save("cases.json", report)
    expert, _ = run_cases(None, additions, contract)
    visited, _ = run_cases(base, additions, contract)
    lengths, groups = matched_additions(original, expert, visited)
    np.savez_compressed(output / "collection_0000.npz", **visited[0])
    report["paired_lengths"] = lengths
    report["updates_per_group"] = epochs * ((len(original[0]) + sum(lengths) + 127) // 128)
    report["training_coverage"] = {"original": velocity_coverage(original[0], low, high)}
    models = {"base": base}
    for name, samples in groups.items():
        report["training_coverage"][name] = velocity_coverage(samples[0], low, high)
        np.savez_compressed(output / f"{name}.npz", observations=samples[0], expert_actions_rad=samples[1])
        models[name] = fine_tune(base, original, samples, epochs)

    # 所有模型都已经固定。验证中的专家建议只用来打分。
    results = {}
    base_traces, base_summary = run_cases(base, validation, contract)
    frozen = tensors(labeled_pairs(base_traces))
    first_base = torch.tensor(base_traces[0]["observations"], dtype=torch.float32)
    for name, model in models.items():
        traces, summary = ((base_traces, base_summary) if name == "base"
                           else run_cases(model, validation, contract))
        # 对照同一时刻的两种输入。额外前向只为查阅，绝不送回仿真。
        first = traces[0]
        with torch.no_grad():
            predictions = model(first_base).numpy()
        np.savez_compressed(output / f"validation_0000_{name}.npz",
                            **first, predictions_on_base_rad=predictions)
        results[name] = validation_metrics(model, traces, summary, offline, frozen, low, high)
    report["results"] = results
    # 和 18.3 的原始检查点分开保存，避免沿用旧划分把新增条件当成独立测试。
    torch.save({name: model.state_dict() for name, model in models.items()}, output / "states.pt")
    save("report.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = experiment(args.checkpoint, args.data, args.output)
    except (ValueError, OSError, KeyError, RuntimeError) as error:
        parser.exit(2, f"错误：{error}\n")
    print(f"每个微调组追加 {sum(report['paired_lengths'])} 行，更新 {report['updates_per_group']} 次")
    for name, result in report["results"].items():
        metric = result["rollout"]
        print(f"{name:10} 旧策略状态动作 RMSE (rad) {np.round(result['frozen_rmse_rad'], 5)}  "
              f"最终最大关节误差均值 {result['mean_final_max_error_rad']:.5f} rad  "
              f"成功 {metric['successes']}/{metric['attempts']}")
    print(args.output / "report.json")


if __name__ == "__main__":
    main()
