"""18.7：使用随机初始化的小批次核对梯度路径，测试不下载权重。"""

from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
import visual_bc as bc


class VisualTest(unittest.TestCase):
    def setUp(self):
        torch.set_num_threads(2)
        torch.manual_seed(9)
        self.model = bc.VisualBC()
        self.rgb = torch.randint(256, (5, 64, 64, 3), dtype=torch.uint8)
        self.robot = torch.randn(5, 4)

    def test_updates(self):
        cache = self.model.encode(self.rgb)
        self.assertEqual(cache.shape, (5, 64, 15, 15))
        self.assertFalse(cache.requires_grad)
        for tune in (False, True):
            model = bc.VisualBC()
            model.load_state_dict(self.model.state_dict())
            grads = bc.train(model, (cache, self.robot, torch.ones(5, 2)), tune, 1)
            self.assertIsNone(grads["prefix.0.weight"])
            self.assertEqual(grads["fire.squeeze.weight"] is not None, tune)
            self.assertTrue(model.head.training)
            for name, p in model.named_parameters():
                changed = not torch.equal(p, self.model.state_dict()[name])
                self.assertEqual(changed, name.startswith("head") or
                                 (tune and name.startswith("fire")), name)

    def test_restore(self):
        self.model.eval()
        self.model.action_scale.fill_(0.005)
        self.model.action_mean.fill_(0.01)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "visual.pt"
            torch.save(self.model.state_dict(), path)
            restored = bc.load_policy(path)
            self.assertFalse(restored.head.training)
            torch.testing.assert_close(restored(self.rgb, self.robot),
                                       self.model(self.rgb, self.robot))

    def test_visual_interface(self):
        case = next(bc.push.conditions(62, 1))
        model = bc.mujoco.MjModel.from_xml_path(str(bc.push.SCENE))

        def predict(rgb, robot):
            self.assertEqual(rgb.shape, (64, 64, 3))
            self.assertEqual(robot.shape, (4,))
            return np.array([0.001, 0.0])

        trace = bc.push.rollout(model, case, visual_policy=predict)
        np.testing.assert_allclose(trace["raw_m"][:, 0], trace["state"][:, 0] + 0.001)
        np.testing.assert_allclose(trace["raw_m"][:, 1], trace["state"][:, 1])


if __name__ == "__main__":
    unittest.main()
