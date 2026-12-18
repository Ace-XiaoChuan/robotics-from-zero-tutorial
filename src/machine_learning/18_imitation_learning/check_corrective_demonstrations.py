"""18.5：检查状态和标签配对、划分隔离、训练预算及复现实验。"""

import json
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
import torch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "src"))
import behavior_cloning as bc
import corrective_demonstrations as correction
import demonstrations as demo
import policy_rollout as rollout


class CorrectionTests(unittest.TestCase):
    def test_disjoint_cases_and_old_test_exclusion(self):
        previous = rollout.make_cases(8, 23, [])
        additions, validation = correction.development_cases([], 16, 8)
        self.assertEqual((additions, validation), correction.development_cases([], 16, 8))
        self.assertEqual(len(set(map(tuple, correction.identities(previous + additions + validation)))), 32)
        for case in (additions[0], validation[0]):
            with self.assertRaisesRegex(ValueError, "重复"):
                correction.development_cases(correction.identities([case]), 16, 8)

    def test_equal_prefixes_use_same_state_labels_only(self):
        def trace(rows):
            obs = np.zeros((len(rows), 6))
            obs[:, 0] = rows
            return {"observations": obs, "expert_actions_rad": obs[:, :2] + 0.1,
                    "commands_rad": np.zeros((len(rows), 2))}

        expert = [trace([0, 1]), trace([2, 3, 4])]
        policy = [trace([0, -1, -2]), trace([2])]
        original = correction.labeled_pairs(expert)
        lengths, groups = correction.matched_additions(original, expert, policy)
        self.assertEqual(lengths, [2, 1])
        for x, y in groups.values():
            self.assertEqual((x.shape, y.shape), ((3, 6), (3, 2)))
            np.testing.assert_allclose(y, x[:, :2] + 0.1)
        np.testing.assert_array_equal(groups["corrected"][0][:, 0], [0, -1, 2])
        np.testing.assert_array_equal(groups["expert"][0][:, 0], [0, 1, 2])
        with self.assertRaises(ValueError):
            correction.matched_additions(original, expert, policy[::-1])

    def test_simulation_and_training_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for i, goal in enumerate(([0.2, -0.3], [0.3, 0.4], [-0.4, -0.1])):
                demo.save_episode(root / f"episode_{i:04d}.npz",
                                  demo.collect_episode([0, 0], goal, episode_id=i))
            bc.train(root, root / "training", epochs=2, width=8)
            checkpoint = root / "training/policy.pt"
            output = root / "corrections"
            report = correction.experiment(checkpoint, root, output, count=2, validation_count=2, epochs=2)
            self.assertEqual(report, json.loads((output / "report.json").read_text()))
            policy, saved = bc.load_policy(checkpoint)
            original = correction.source_samples(saved, root, "train")
            count = sum(report["paired_lengths"])
            self.assertEqual(report["updates_per_group"], 2 * ((len(original[0]) + count + 127) // 128))
            states = torch.load(output / "states.pt", weights_only=True)
            for key, value in policy.state_dict().items():
                torch.testing.assert_close(value, states["base"][key])
            bounds = np.array(saved["contract"]["control_bounds_rad"])
            with np.load(output / "corrected.npz") as data:
                pairs = data["observations"], data["expert_actions_rad"]
                self.assertEqual(len(pairs[0]), count)
                expected = [demo.expert_action(row, 0.1, bounds) for row in pairs[0]]
                np.testing.assert_allclose(pairs[1], expected)
                # 仅用原训练行和新增行即可逐项复现参数，验证行未参与更新。
                retrained = correction.fine_tune(policy, original, pairs, 2)
                for key, value in retrained.state_dict().items():
                    torch.testing.assert_close(value, states["corrected"][key])
            with np.load(output / "validation_0000_base.npz") as trace:
                frozen = torch.tensor(trace["observations"], dtype=torch.float32)
            for name, state in states.items():
                for key in bc.STAT_NAMES:
                    torch.testing.assert_close(state[key], states["base"][key])
                self.assertEqual(report["results"][name]["rollout"]["attempts"], 2)
                policy.load_state_dict(state)
                with np.load(output / f"validation_0000_{name}.npz") as trace:
                    np.testing.assert_allclose(trace["predictions_on_base_rad"], policy(frozen).detach().numpy())
                    np.testing.assert_array_equal(trace["observations"][0],
                                                  correction.identities(report["validation"])[0])
            with self.assertRaises(FileExistsError):
                correction.experiment(checkpoint, root, output)


if __name__ == "__main__":
    unittest.main(verbosity=2)
