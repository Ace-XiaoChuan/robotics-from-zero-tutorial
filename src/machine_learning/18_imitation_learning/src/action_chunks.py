"""18.9～18.11：推方块的单步、分块 MLP 与小型 ACT，共用冻结视觉特征。"""

import argparse
from pathlib import Path

import numpy as np
import torch
from torch import nn

import visual_bc as bc
from behavior_cloning import fit_statistics


def windows(actions, lengths, h):
    """actions 按 episode 顺序拼接。True 代表有效位置。"""
    if h < 1 or any(n < 1 for n in lengths) or sum(lengths) != len(actions):
        raise ValueError("窗口长度或 episode 边界错误")
    target = actions.new_zeros(len(actions), h, 2)
    valid = torch.zeros(len(actions), h, dtype=torch.bool)
    start = 0
    for n in lengths:
        for j in range(min(h, n)):
            target[start:start+n-j, j] = actions[start+j:start+n]
            valid[start:start+n-j, j] = True
        start += n
    return target, valid


class ACT(nn.Module):
    """单层编码器与解码器，4 维潜变量。"""
    def __init__(self, h):
        super().__init__()
        config = dict(d_model=32, nhead=4, dim_feedforward=64, dropout=0., batch_first=True)
        self.posterior = nn.TransformerEncoderLayer(**config)
        self.action = nn.Linear(2, 32)
        self.summary = nn.Parameter(torch.randn(1, 1, 32))
        self.positions = nn.Parameter(torch.randn(1, h, 32))
        self.stats = nn.Linear(32, 8)
        self.robot = nn.Linear(4, 32)
        self.latent = nn.Linear(4, 32)
        self.image = nn.Linear(128, 32)
        self.spatial = nn.Parameter(torch.randn(1, 16, 32))
        self.encoder = nn.TransformerEncoderLayer(**config)
        self.decoder = nn.TransformerDecoderLayer(**config)
        self.queries = nn.Parameter(torch.randn(1, h, 32))
        self.out = nn.Linear(32, 2)

    def forward(self, visual, robot, target=None, valid=None):
        b = len(robot)
        state = self.robot(robot)[:, None]
        z = robot.new_zeros(b, 4)
        kl = robot.new_zeros(())
        if target is not None:
            tokens = torch.cat([self.summary.expand(b, -1, -1), state,
                                self.action(target) + self.positions], dim=1)
            padding = nn.functional.pad(~valid, (2, 0), value=False)
            summary = self.posterior(tokens, src_key_padding_mask=padding)[:, 0]
            mu, logvar = self.stats(summary).chunk(2, dim=-1)
            z = mu + (0.5 * logvar).exp() * torch.randn_like(mu)
            kl = 0.5 * (mu.square() + logvar.exp() - 1 - logvar).sum(-1).mean()
        pixels = self.image(visual.transpose(1, 2)) + self.spatial
        memory = self.encoder(torch.cat([state, self.latent(z)[:, None], pixels], dim=1))
        decoded = self.decoder(self.queries.expand(b, -1, -1), memory)
        return self.out(decoded), kl


class ChunkPolicy(bc.VisualBC):
    def __init__(self, kind, h, weights=None):
        super().__init__(weights)
        self.h = h
        self.fire.requires_grad_(False)
        if kind == "act":
            self.head = ACT(h)
        elif kind == "mlp":
            self.head = nn.Sequential(nn.Linear(2052, 64), nn.ReLU(), nn.Linear(64, 2*h))
        else:
            raise ValueError(kind)

    def features(self, rgb):
        maps = self.fire(self.encode(rgb))
        flat = nn.functional.adaptive_avg_pool2d(maps, 4).flatten(1)
        return (nn.functional.normalize(flat, dim=1) * 4).reshape(-1, 128, 16)

    def normalized(self, visual, robot, target=None, valid=None):
        state = (robot - self.observation_mean) / self.observation_scale
        if isinstance(self.head, ACT):
            return self.head(visual, state, target, valid)
        x = torch.cat([visual.flatten(1), state], dim=1)
        return self.head(x).reshape(-1, self.h, 2), state.new_zeros(())

    def forward(self, rgb, robot):
        pred, _ = self.normalized(self.features(rgb), robot)
        return pred * self.action_scale + self.action_mean


def load(path):
    saved = torch.load(path, map_location="cpu", weights_only=True)
    policy = ChunkPolicy(saved["kind"], saved["h"])
    policy.load_state_dict(saved["state"])
    return policy.eval()


def prepare(folder, policy):
    rgb, robot, delta, cases = bc.dataset(folder)
    lengths = []
    for path in sorted(folder.glob("*.npz")):
        with np.load(path) as data:
            lengths.append(len(data["state"]))
    visual = torch.cat([policy.features(x) for x in rgb.split(64)])
    return visual, robot, delta, lengths, cases


def train(policy, data, epochs, beta, loss):
    visual, robot, delta, lengths, _ = data
    for key, value in fit_statistics(robot, delta).items():
        getattr(policy, key).copy_(value)
    target, valid = windows((delta-policy.action_mean)/policy.action_scale, lengths, policy.h)
    optimizer = torch.optim.Adam(policy.head.parameters(), lr=0.001)
    shuffle = torch.Generator().manual_seed(73)
    history = []
    for _ in range(epochs):
        losses = []
        for idx in torch.randperm(len(robot), generator=shuffle).split(64):
            y, mask = target[idx], valid[idx]
            pred, kl = policy.normalized(visual[idx], robot[idx], y, mask)
            diff = (pred - y)[mask]
            recon = diff.abs().mean() if loss == "l1" else diff.square().mean()
            optimizer.zero_grad()
            (recon + beta * kl).backward()
            optimizer.step()
            losses.append([recon.item(), kl.item()])
        history.append(torch.tensor(losses).mean(0).tolist())
    return history


@torch.no_grad()
def errors(policy, data):
    visual, robot, delta, lengths, _ = data
    target, valid = windows(delta, lengths, policy.h)
    pred, _ = policy.normalized(visual, robot)
    diff = (pred * policy.action_scale + policy.action_mean - target) * 1000
    return [diff[valid[:, j], j].square().mean(0).sqrt().tolist() for j in range(policy.h)]


def run(data, output, epochs=20, loss="l1", beta=0.01):
    torch.set_num_threads(1)
    output.mkdir(parents=True)
    base = ChunkPolicy("mlp", 1, bc.SqueezeNet1_1_Weights.IMAGENET1K_V1)
    training = prepare(data / "train", base)
    validation = prepare(data / "validation", base)
    for kind, h in [("mlp", 1), ("mlp", 4), ("act", 4)]:
        torch.manual_seed(71)
        model = ChunkPolicy(kind, h)
        model.prefix.load_state_dict(base.prefix.state_dict())
        model.fire.load_state_dict(base.fire.state_dict())
        history = train(model, training, epochs, beta=beta, loss=loss)
        path = output / f"{kind}{h}.pt"
        torch.save(dict(loss=loss, kind=kind, h=h, epochs=epochs, beta=beta, lr=0.001,
                        batch=64, seed=71, shuffle_seed=73, history=history,
                        state=model.state_dict()), path)
        print(path.name, history[0], history[-1], errors(load(path), validation), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--loss", choices=("l1", "mse"), default="l1")
    parser.add_argument("--beta", type=float, default=0.01)
    args = parser.parse_args()
    run(**vars(args))
