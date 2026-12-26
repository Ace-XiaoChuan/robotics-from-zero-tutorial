"""18.3：由完整示教 episode 训练低维 BC，保存带预处理的 CPU 策略。"""

import argparse
import copy
import hashlib
import json
import math
from pathlib import Path
import platform

import numpy as np
import torch
from torch import nn

from demonstrations import JOINTS, load_episode


STAT_NAMES = ("observation_mean", "observation_scale", "action_mean", "action_scale")
OBSERVATION_FIELDS = ["shoulder_rad", "elbow_rad", "shoulder_rad_s", "elbow_rad_s",
                      "goal_shoulder_rad", "goal_elbow_rad"]
CONTRACT_KEYS = ("schema_version", "joint_order", "observation_fields", "action_semantics",
                 "control_bounds_rad", "physics_dt_s", "config", "scene_sha256", "mujoco")


def fit_statistics(observations, actions):
    """逐通道总体标准差；近常量通道保留均值，使用尺度 1。只传入训练数据。"""
    stats = {}
    for name, values in (("observation", observations), ("action", actions)):
        values = np.asarray(values, dtype=np.float64)
        mean, scale = values.mean(axis=0), values.std(axis=0, ddof=0)
        scale = np.where(scale < 1e-6, 1.0, scale)
        stats[f"{name}_mean"] = torch.tensor(mean, dtype=torch.float32)
        stats[f"{name}_scale"] = torch.tensor(scale, dtype=torch.float32)
    return stats


def prepare_data(data_dir, validation_fraction=0.2, split_seed=0):
    if not 0 < validation_fraction < 1:
        raise ValueError("validation_fraction 必须在 0 与 1 之间")
    data_dir = Path(data_dir)
    if not data_dir.exists():
        raise ValueError(f"数据目录不存在：{data_dir}。请检查 --data 是否与采集时的 --output 一致；"
                         "若临时数据已清理，请先重新采集示教。")
    if not data_dir.is_dir():
        raise ValueError(f"--data 必须指向包含 episode_*.npz 的目录，而非单个文件：{data_dir}")
    paths = sorted(data_dir.glob("episode_*.npz"))
    if len(paths) < 2:
        raise ValueError(f"数据目录 {data_dir} 中找到 {len(paths)} 个 episode_*.npz 文件；"
                         "至少需要两条不同的成功 episode，才能划分训练与验证。"
                         "请检查采集目录，或用 collect --episodes 10 --seed 11 采集到新目录。")
    episodes, records, seen = [], [], set()
    contract = None
    for path in paths:
        episode = load_episode(path)
        metadata = episode["metadata"]
        if metadata.get("observation_fields") != OBSERVATION_FIELDS:
            raise ValueError(f"观测字段或顺序不匹配：{path}")
        if not episode["terminated"][-1]:
            raise ValueError(f"本轮只使用成功示教，请为训练单独整理数据目录：{path}")
        current = {key: metadata[key] for key in CONTRACT_KEYS}
        if contract is not None and current != contract:
            raise ValueError(f"episode 的观测、动作、时间或模型契约不一致：{path}")
        contract = current
        identity = tuple(metadata["initial_q_rad"] + metadata["initial_qvel_rad_s"] + metadata["goal_rad"])
        if identity in seen:
            raise ValueError(f"重复初态与目标：确定性轨迹不能跨训练和验证重复使用：{path}")
        seen.add(identity)
        episodes.append(episode)
        records.append({"file": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                        "transitions": len(episode["actions"])})
    count = min(len(paths) - 1, math.ceil(len(paths) * validation_fraction))
    permutation = np.random.default_rng(split_seed).permutation(len(paths))
    indices = {"train": sorted(permutation[count:].tolist()),
               "validation": sorted(permutation[:count].tolist())}
    result = {"contract": contract, "split": {}}
    for name, subset in indices.items():
        observations = np.concatenate([episodes[i]["observations"] for i in subset])
        actions = np.concatenate([episodes[i]["actions"] for i in subset])
        result[name] = (torch.tensor(observations, dtype=torch.float32),
                        torch.tensor(actions, dtype=torch.float32))
        result["split"][name] = [records[i] for i in subset]
        if name == "train":
            result["stats"] = fit_statistics(observations, actions)
    return result


class Policy(nn.Module):
    """normalized() 用于训练；forward() 接收物理观测，返回反标准化动作（18.3 为绝对角度 rad，18.6 为位置增量 m）。"""

    def __init__(self, stats, width=64):
        super().__init__()
        for name in STAT_NAMES:
            self.register_buffer(name, stats[name].detach().clone())
        self.net = nn.Sequential(nn.Linear(6, width), nn.ReLU(),
                                 nn.Linear(width, width), nn.ReLU(), nn.Linear(width, 2))

    def normalized(self, observations):
        z_observation = (observations - self.observation_mean) / self.observation_scale
        return self.net(z_observation)

    def forward(self, observations):
        return self.normalized(observations) * self.action_scale + self.action_mean


@torch.no_grad()
def evaluate(policy, samples):
    policy.eval()
    observations, actions = samples
    difference = policy(observations) - actions
    return {"normalized_mse": float(((difference / policy.action_scale) ** 2).mean()),
            "rmse_rad": torch.sqrt((difference ** 2).mean(dim=0)).tolist(),
            "max_abs_error_rad": float(difference.abs().max())}


def train(data_dir, output, *, epochs=300, width=64, batch_size=128, learning_rate=1e-3,
          seed=7, split_seed=0, validation_fraction=0.2):
    for name, value in (("epochs", epochs), ("width", width), ("batch_size", batch_size)):
        if type(value) is not int or value <= 0:
            raise ValueError(f"{name} 必须为正整数")
    if not math.isfinite(learning_rate) or learning_rate <= 0:
        raise ValueError("learning_rate 必须为有限正数")
    data = prepare_data(data_dir, validation_fraction, split_seed)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(1)
    torch.manual_seed(seed)
    policy = Policy(data["stats"], width)
    optimizer = torch.optim.Adam(policy.parameters(), lr=learning_rate)
    observations, actions = data["train"]
    targets = (actions - policy.action_mean) / policy.action_scale
    initial_validation = evaluate(policy, data["validation"])
    best_loss = initial_validation["normalized_mse"]
    best_epoch, best_state = 0, copy.deepcopy(policy.state_dict())
    initial_train = evaluate(policy, data["train"])
    history = [{"epoch": 0, "train_normalized_mse": initial_train["normalized_mse"],
                "validation_normalized_mse": best_loss}]
    first_update = None

    for epoch in range(1, epochs + 1):
        policy.train()
        for indices in torch.randperm(len(observations)).split(batch_size):
            optimizer.zero_grad(set_to_none=True)
            prediction = policy.normalized(observations[indices])
            loss = nn.functional.mse_loss(prediction, targets[indices])
            if first_update is None:
                prediction.retain_grad()
            loss.backward()
            if first_update is None:
                weight = policy.net[-1].weight
                flat_index = int(weight.grad.abs().argmax())
                row, column = divmod(flat_index, width)
                first_update = {"batch_size": len(indices), "loss": float(loss.detach()),
                    "observation_shape": list(observations[indices].shape),
                    "prediction_shape": list(prediction.shape),
                    "prediction_normalized_first": prediction[0].detach().tolist(),
                    "target_normalized_first": targets[indices][0].tolist(),
                    "output_gradient_first": prediction.grad[0].tolist(),
                    "weight_name": "net.4.weight", "weight_index": [row, column],
                    "weight_before": float(weight[row, column].detach()),
                    "weight_gradient": float(weight.grad[row, column]),
                    "first_layer_gradient_norm": float(policy.net[0].weight.grad.norm())}
                optimizer.step()
                first_update["weight_after"] = float(weight[row, column].detach())
            else:
                optimizer.step()
        training = evaluate(policy, data["train"])
        validation = evaluate(policy, data["validation"])
        if not math.isfinite(training["normalized_mse"] + validation["normalized_mse"]):
            raise ValueError("训练出现非有限损失，请检查数据与学习率")
        history.append({"epoch": epoch, "train_normalized_mse": training["normalized_mse"],
                        "validation_normalized_mse": validation["normalized_mse"]})
        if validation["normalized_mse"] < best_loss:
            best_loss, best_epoch = validation["normalized_mse"], epoch
            best_state = copy.deepcopy(policy.state_dict())

    policy.load_state_dict(best_state)
    validation_actions = data["validation"][1]
    constant_error = validation_actions - policy.action_mean
    report = {"versions": {"python": platform.python_version(), "torch": str(torch.__version__),
                            "numpy": np.__version__},
              "config": {"epochs": epochs, "width": width, "batch_size": batch_size,
                         "learning_rate": learning_rate, "seed": seed, "split_seed": split_seed,
                         "validation_fraction": validation_fraction, "device": "cpu", "threads": 1},
              "split": data["split"], "train_samples": len(observations),
              "validation_samples": len(validation_actions), "best_epoch": best_epoch,
              "initial_train": initial_train, "initial_validation": initial_validation,
              "train": evaluate(policy, data["train"]),
              "best_validation": evaluate(policy, data["validation"]),
              "constant_baseline_validation_rmse_rad": torch.sqrt((constant_error ** 2).mean(0)).tolist(),
              "first_update": first_update, "history": history}
    checkpoint = {"schema_version": 1, "width": width, "state_dict": best_state,
                  "contract": data["contract"], "training": report}
    with (output / "policy.pt").open("xb") as stream:
        torch.save(checkpoint, stream)
    (output / "metrics.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return report


def load_policy(path):
    checkpoint = torch.load(path, map_location="cpu", weights_only=True)
    contract = checkpoint["contract"]
    if contract.get("observation_fields") != OBSERVATION_FIELDS:
        raise ValueError("checkpoint 观测字段或顺序不匹配")
    if (checkpoint["schema_version"] != 1 or contract["joint_order"] != list(JOINTS)
            or contract["action_semantics"] != "absolute_joint_position_rad"):
        raise ValueError("checkpoint 版本或动作契约不匹配")
    state = checkpoint["state_dict"]
    for name, size in zip(STAT_NAMES, (6, 6, 2, 2)):
        if state[name].shape != (size,) or not torch.isfinite(state[name]).all():
            raise ValueError(f"checkpoint 的 {name} 无效")
        if name.endswith("scale") and not (state[name] > 0).all():
            raise ValueError("checkpoint 归一化尺度必须为正")
    policy = Policy({name: state[name] for name in STAT_NAMES}, checkpoint["width"])
    policy.load_state_dict(state, strict=True)
    if any(not torch.isfinite(parameter).all() for parameter in policy.parameters()):
        raise ValueError("checkpoint 包含非有限模型参数")
    policy.eval()
    return policy, checkpoint


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    training = commands.add_parser("train", help="按 episode 划分并训练，不覆盖已有输出目录")
    training.add_argument("--data", type=Path, required=True)
    training.add_argument("--output", type=Path, required=True)
    training.add_argument("--epochs", type=int, default=300)
    training.add_argument("--width", type=int, default=64)
    training.add_argument("--batch-size", type=int, default=128)
    training.add_argument("--learning-rate", type=float, default=1e-3)
    training.add_argument("--seed", type=int, default=7)
    training.add_argument("--split-seed", type=int, default=0)
    training.add_argument("--validation-fraction", type=float, default=0.2)
    inspection = commands.add_parser("inspect", help="加载配套预处理与模型，离线预测一条观测")
    inspection.add_argument("--checkpoint", type=Path, required=True)
    inspection.add_argument("--observation", type=float, nargs=6,
                            default=[0, 0, 0, 0, 0.5, -0.8])
    args = parser.parse_args()
    try:
        if args.command == "train":
            report = train(args.data, args.output, epochs=args.epochs, width=args.width,
                           batch_size=args.batch_size, learning_rate=args.learning_rate, seed=args.seed,
                           split_seed=args.split_seed, validation_fraction=args.validation_fraction)
            result = {key: value for key, value in report.items() if key != "history"}
            result["checkpoint"] = str(args.output / "policy.pt")
        else:
            policy, checkpoint = load_policy(args.checkpoint)
            observation = torch.tensor(args.observation, dtype=torch.float32)
            if not torch.isfinite(observation).all():
                raise ValueError("观测必须为六个有限数值")
            with torch.no_grad():
                prediction = policy(observation[None])[0]
            bounds = np.asarray(checkpoint["contract"]["control_bounds_rad"])
            result = {"observation": args.observation, "prediction_rad": prediction.tolist(),
                      "within_control_bounds": bool(np.all(prediction.numpy() >= bounds[:, 0])
                                                    and np.all(prediction.numpy() <= bounds[:, 1])),
                      "best_epoch": checkpoint["training"]["best_epoch"],
                      "contract": checkpoint["contract"]}
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError, KeyError, RuntimeError) as error:
        parser.exit(2, f"错误：{error}\n")


if __name__ == "__main__":
    main()
