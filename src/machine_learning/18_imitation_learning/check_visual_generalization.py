"""18.8：检查对照组的输入、物理状态、配对与统计。"""

from pathlib import Path
import sys
import unittest

import mujoco
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
import visual_generalization as experiment
import visual_demonstrations as push


class ComparisonTest(unittest.TestCase):
    def test_cases(self):
        cases = [tuple(c) for seed, n in [(61, 64), (62, 12), (63, 24)]
                 for c in push.conditions(seed, n)]
        self.assertEqual(len(set(cases)), len(cases))

    def test_images(self):
        q, b, g = np.array([[-.1, 0.], [0., 0.], [.08, 0.]])
        rgb = push.render(q, b, g)
        for mode, color in [("no_block", [225, 115, 30]), ("no_goal", [35, 155, 95]),
                            ("background", [240, 240, 240])]:
            mask = np.all(rgb == color, axis=2)
            self.assertTrue(mask.any())
            changed = experiment.camera(mode)(q, b, g)
            np.testing.assert_array_equal(np.any(changed != rgb, axis=2), mask)
        np.testing.assert_array_equal(experiment.camera("dim")(q, b, g), rgb // 2)
        np.testing.assert_array_equal(experiment.camera("blank")(q, b, g), 240)
        # 方块遮住绿圈时，去掉方块应恢复完整绿圈。
        np.testing.assert_array_equal(experiment.camera("no_block")(q, g, g),
                                      experiment.camera("no_block")(q, b, g))

    def test_same_controls_same_physics(self):
        model = mujoco.MjModel.from_xml_path(str(push.SCENE))
        case = next(push.conditions(63, 1))
        ref = push.rollout(model, case)
        for mode in ("no_block", "no_goal", "background", "dim", "blank"):
            trace = push.rollout(model, case, camera=experiment.camera(mode))
            self.assertFalse(np.array_equal(trace["rgb"], ref["rgb"]))
            for key in ("state", "action_m", "next_state", "goal_m"):
                np.testing.assert_array_equal(trace[key], ref[key])
            self.assertEqual(experiment.summarize(trace), experiment.summarize(ref))
            self.assertTrue(trace["success"])


if __name__ == "__main__":
    unittest.main()
