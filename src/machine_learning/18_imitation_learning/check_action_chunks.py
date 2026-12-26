"""检查窗口、遮罩、推理分支和执行时间对齐。"""
from pathlib import Path
import sys

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).parent / "src"))
from action_chunks import ACT, windows
from chunk_rollout import Scheduler


def check_training():
    actions = torch.arange(10.).reshape(5, 2)
    y, mask = windows(actions, [3, 2], 4)
    assert mask.sum(1).tolist() == [3, 2, 1, 2, 1]
    assert y[1, :, 0].tolist() == [2, 4, 0, 0]
    assert y[3, :, 0].tolist() == [6, 8, 0, 0]
    net = ACT(4)
    visual, robot = torch.randn(5, 128, 16), torch.randn(5, 4)
    y.requires_grad_()
    torch.manual_seed(3)
    a, kl = net(visual, robot, y, mask)
    ((a-y)[mask].abs().mean() + .01*kl).backward()
    assert not y.grad[~mask].any()
    for layer in (net.stats, net.out, net.image):
        assert layer.weight.grad.norm() > 0
    torch.manual_seed(3)
    changed, other = net(visual, robot, y.masked_fill(~mask[..., None], 99.), mask)
    torch.testing.assert_close(a, changed)
    torch.testing.assert_close(kl, other)
    net.eval()
    pred, _ = net(visual, robot)
    with torch.no_grad():
        net.stats.bias.fill_(2.)
    torch.testing.assert_close(pred, net(visual, robot)[0])


class ClockModel:
    h = 3

    def predict(self, rgb, robot):
        return np.array([[10*robot+i, 0.] for i in range(self.h)])


def check_time():
    policy = Scheduler(ClockModel(), k=2)
    assert [policy(None, t)[0] for t in range(5)] == [0, 1, 20, 21, 40]
    policy.reset()
    assert policy(None, 0)[0] == 0
    avg = Scheduler(ClockModel(), ensemble=True)
    got = [avg(None, t)[0] for t in range(4)]
    w = np.exp(-.01*np.arange(3))
    np.testing.assert_allclose(got, [0, np.average([1, 10], weights=w[:2]),
                                     np.average([2, 11, 20], weights=w),
                                     np.average([12, 21, 30], weights=w)])
    avg.reset()
    assert avg(None, 0)[0] == 0 and len(avg.ms) == 1


if __name__ == "__main__":
    torch.set_num_threads(1)
    torch.manual_seed(7)
    check_training()
    check_time()
    print("窗口、梯度、推理与时间对齐检查通过")
