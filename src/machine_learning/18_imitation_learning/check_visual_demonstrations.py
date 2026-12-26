"""18.6：核对决策前图像、执行时序、终止条件与低维策略恢复。"""

from pathlib import Path
import sys
import tempfile
import unittest

import mujoco
import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
import visual_demonstrations as push


class PushTest(unittest.TestCase):
    def setUp(self):
        self.model = mujoco.MjModel.from_xml_path(str(push.SCENE))
        self.case = next(push.conditions(62, 1))

    def test_pairing(self):
        d = push.rollout(self.model, self.case)
        self.assertTrue(d["success"])
        np.testing.assert_allclose(d["time_s"], np.arange(len(d["state"])) * 0.05)
        np.testing.assert_array_equal(d["state"][1:], d["next_state"][:-1])
        for state, rgb, action in zip(d["state"], d["rgb"], d["action_m"]):
            q, block = state[:2], state[4:6]
            np.testing.assert_array_equal(rgb, push.render(q, block, self.case[4:]))
            np.testing.assert_allclose(action, push.expert(q, block, self.case[4:]))
        self.assertGreater(d["next_state"][7, 4], d["state"][7, 4])
        end = d["next_state"][-5:]
        self.assertTrue(np.all(np.linalg.norm(end[:, 4:6] - self.case[4:], axis=1) <= 0.01))
        speeds = np.linalg.norm(end[:, 6:], axis=1)
        self.assertGreater(speeds[0], 0.01)
        self.assertTrue(np.all(speeds[1:] <= 0.01))

    def test_timeout_and_clipping(self):
        d = push.rollout(self.model, self.case, lambda x: torch.tensor([-1., 0.]))
        self.assertFalse(d["success"])
        self.assertEqual(len(d["state"]), push.LIMIT)
        self.assertTrue(np.all(d["raw_m"][:, 0] < -0.15))
        np.testing.assert_allclose(d["action_m"][:, 0], -0.15)

    def test_split_and_reload(self):
        train = list(push.conditions(61, 64))
        self.assertEqual(len(set(map(tuple, train + list(push.conditions(62, 12))))), 76)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.npz"
            checkpoint = Path(folder) / "model.pt"
            np.savez(path, **push.rollout(self.model, train[0]))
            push.train([path], checkpoint)
            policy = push.load_policy(checkpoint)
            x, y = push.samples([path])
            torch.testing.assert_close(policy.observation_mean, x.mean(0))
            torch.testing.assert_close(policy.action_mean, y.mean(0))
            self.assertTrue(torch.isfinite(policy(x)).all())
            self.assertEqual(policy(x).shape, y.shape)


if __name__ == "__main__":
    unittest.main()
