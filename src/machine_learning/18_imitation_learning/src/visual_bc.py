"""18.7：在 18.6 的同一批推方块示教上比较冻结与微调。"""

import argparse
import copy
import json
from pathlib import Path

import mujoco
import numpy as np
import torch
from torch import nn
import torchvision
from torchvision.models import squeezenet1_1, SqueezeNet1_1_Weights

import visual_demonstrations as push
from behavior_cloning import fit_statistics


def dataset(folder):
    images, robots, labels, cases = [], [], [], []
    for path in sorted(folder.glob("*.npz")):
        with np.load(path) as d:
            s = d["state"]
            if not d["success"] or d["rgb"].shape != (len(s), 64, 64, 3):
                raise ValueError(f"需要 18.6 的成功示教：{path}")
            images.append(d["rgb"])
            robots.append(s[:, :4])
            labels.append(d["action_m"] - s[:, :2])
            cases.append(np.r_[s[0, :2], s[0, 4:6], d["goal_m"]])
    if not cases:
        raise ValueError(f"未找到 18.6 示教：{folder}")
    return (torch.from_numpy(np.concatenate(images)),
            torch.tensor(np.concatenate(robots), dtype=torch.float32),
            torch.tensor(np.concatenate(labels), dtype=torch.float32), cases)


class VisualBC(nn.Module):
    def __init__(self, weights=None):
        super().__init__()
        layers = squeezenet1_1(weights=weights).features
        self.prefix = layers[:3].requires_grad_(False)
        self.fire = layers[3]
        self.head = nn.Sequential(nn.Linear(2052, 64), nn.ReLU(), nn.Dropout(0.1),
                                  nn.Linear(64, 2))
        self.register_buffer("mean", torch.tensor([0.485, 0.456, 0.406])[:, None, None])
        self.register_buffer("std", torch.tensor([0.229, 0.224, 0.225])[:, None, None])
        for name, size in (("observation", 4), ("action", 2)):
            self.register_buffer(name + "_mean", torch.zeros(size))
            self.register_buffer(name + "_scale", torch.ones(size))

    def encode(self, rgb):
        pixels = rgb.permute(0, 3, 1, 2).float() / 255
        return self.prefix((pixels - self.mean) / self.std)

    def normalized(self, cache, robot):
        maps = self.fire(cache)
        visual = nn.functional.adaptive_avg_pool2d(maps, 4).flatten(1)
        visual = nn.functional.normalize(visual, dim=1) * 4
        proprio = (robot - self.observation_mean) / self.observation_scale
        return self.head(torch.cat([visual, proprio], dim=1))

    def forward(self, rgb, robot):
        z = self.normalized(self.encode(rgb), robot)
        return z * self.action_scale + self.action_mean

    @torch.no_grad()
    def predict(self, rgb, robot):
        image = torch.from_numpy(rgb[None])
        state = torch.tensor(robot[None], dtype=torch.float32)
        return self(image, state)[0].numpy()


def load_policy(path):
    policy = VisualBC()
    policy.load_state_dict(torch.load(path, map_location="cpu", weights_only=True))
    return policy.eval()


def train(policy, data, tune, epochs):
    cache, robot, delta = data
    policy.fire.requires_grad_(tune)
    policy.train()
    policy.prefix.eval()
    policy.fire.train(tune)
    groups = [{"params": policy.head.parameters(), "lr": 0.001}]
    if tune:
        groups.append({"params": policy.fire.parameters(), "lr": 0.0001})
    optimizer = torch.optim.Adam(groups)
    target = (delta - policy.action_mean) / policy.action_scale
    torch.manual_seed(73)
    gradients = None
    for _ in range(epochs):
        for idx in torch.randperm(len(robot)).split(64):
            optimizer.zero_grad(set_to_none=True)
            prediction = policy.normalized(cache[idx], robot[idx])
            loss = nn.functional.mse_loss(prediction, target[idx])
            loss.backward()
            if gradients is None:
                gradients = {name: None if p.grad is None else float(p.grad.norm())
                             for name, p in policy.named_parameters() if name.endswith("weight")}
            optimizer.step()
    return gradients


@torch.no_grad()
def evaluate(policy, validation, output):
    rgb, robot, delta, cases = validation
    predictions = torch.cat([policy(x, r) for x, r in zip(rgb.split(64), robot.split(64))])
    rmse = (predictions - delta).square().mean(0).sqrt() * 1000
    model = mujoco.MjModel.from_xml_path(str(push.SCENE))
    results = []
    for i, case in enumerate(cases):
        trace = push.rollout(model, case, visual_policy=policy.predict)
        np.savez_compressed(output / f"{i:03}.npz", **trace)
        distance = np.linalg.norm(trace["next_state"][:, 4:6] - case[4:], axis=1)
        results.append(dict(id=i, success=trace["success"], steps=len(distance),
                            final_mm=float(distance[-1]*1000), min_mm=float(distance.min()*1000)))
    return dict(rmse_mm=rmse.tolist(), first_delta_mm=(predictions[0]*1000).tolist(),
                successes=sum(r["success"] for r in results), cases=results)


def run(data, output, epochs=20):
    if epochs < 1:
        raise ValueError("epochs 必须为正")
    torch.set_num_threads(2)
    torch.manual_seed(71)
    rgb, robot, delta, cases = dataset(data / "train")
    validation = dataset(data / "validation")
    all_cases = cases + validation[-1]
    if len(set(map(tuple, all_cases))) != len(all_cases):
        raise ValueError("初始条件重复")
    base = VisualBC(SqueezeNet1_1_Weights.IMAGENET1K_V1)
    for name, value in fit_statistics(robot, delta).items():
        getattr(base, name).copy_(value)
    cache = torch.cat([base.encode(x) for x in rgb.split(64)])
    output.mkdir(parents=True, exist_ok=False)
    report = dict(torch=str(torch.__version__), torchvision=str(torchvision.__version__),
                  epochs=epochs, train_rows=len(robot), validation_rows=len(validation[0]))
    for name in ("frozen", "tuned"):
        folder = output / name
        folder.mkdir()
        policy = copy.deepcopy(base)
        grads = train(policy, (cache, robot, delta), name == "tuned", epochs)
        path = folder / "visual.pt"
        torch.save(policy.state_dict(), path)
        report[name] = evaluate(load_policy(path), validation, folder)
        report[name]["first_grad_norm"] = grads
        print(name, report[name]["rmse_mm"], report[name]["successes"], flush=True)
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=20)
    args = parser.parse_args()
    run(args.data, args.output, args.epochs)
