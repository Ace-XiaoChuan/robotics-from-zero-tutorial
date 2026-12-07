"""18.3：检查数据隔离、物理单位、训练梯度和 checkpoint 恢复。"""

import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import torch


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "src"))
import demonstrations as demo

try:
    import behavior_cloning as bc
except ModuleNotFoundError as error:
    if error.name != "behavior_cloning":
        raise
    bc = None


class BehaviorCloningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)
        cls.folder = tempfile.TemporaryDirectory()
        cls.data_dir = Path(cls.folder.name) / "data"
        for index, (initial, goal) in enumerate([
            ([0, 0], [0.5, -0.8]), ([0.2, -0.3], [-0.5, 0.6]),
            ([-0.3, 0.2], [0.7, -0.4]), ([0.4, 0.4], [-0.6, -0.7]),
            ([-0.2, -0.4], [0.4, 0.8]), ([0.1, 0.3], [-0.7, 0.2]),
        ]):
            demo.save_episode(cls.data_dir / f"episode_{index:04d}.npz",
                              demo.collect_episode(initial, goal, episode_id=index))

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def setUp(self):
        self.assertIsNotNone(bc, "18.3 行为克隆训练程序尚未实现")

    def test_whole_episodes_are_disjoint_and_statistics_use_training_only(self):
        data = bc.prepare_data(self.data_dir, validation_fraction=0.34, split_seed=3)
        training = {item["file"] for item in data["split"]["train"]}
        validation = {item["file"] for item in data["split"]["validation"]}
        self.assertFalse(training & validation)
        self.assertEqual(len(training | validation), 6)
        self.assertEqual(len(validation), 3)
        raw = [demo.load_episode(self.data_dir / name) for name in sorted(training)]
        obs = np.concatenate([item["observations"] for item in raw])
        actions = np.concatenate([item["actions"] for item in raw])
        np.testing.assert_allclose(data["stats"]["observation_mean"], obs.mean(0), atol=1e-7)
        np.testing.assert_allclose(data["stats"]["action_mean"], actions.mean(0), atol=1e-7)
        np.testing.assert_allclose(data["stats"]["action_scale"], actions.std(0), atol=1e-7)
        self.assertEqual(len(data["train"][0]), len(obs))
        other = bc.prepare_data(self.data_dir, validation_fraction=0.34, split_seed=3)
        self.assertEqual(data["split"], other["split"])

    def test_constant_channels_have_finite_reversible_scaling(self):
        stats = bc.fit_statistics(np.ones((3, 6)) * 2, np.ones((3, 2)) * 0.4)
        np.testing.assert_array_equal(stats["observation_scale"], np.ones(6))
        np.testing.assert_array_equal(stats["action_scale"], np.ones(2))
        policy = bc.Policy(stats, width=8)
        with torch.no_grad():
            for parameter in policy.parameters():
                parameter.zero_()
            np.testing.assert_allclose(policy(torch.ones(1, 6) * 2), [[0.4, 0.4]])

    def test_duplicate_trajectories_and_mixed_contracts_are_rejected(self):
        episode = demo.load_episode(self.data_dir / "episode_0000.npz")
        with tempfile.TemporaryDirectory() as folder:
            demo.save_episode(Path(folder) / "episode_0000.npz", episode)
            duplicate = copy.deepcopy(episode)
            duplicate["metadata"]["episode_id"] = 91
            demo.save_episode(Path(folder) / "episode_0091.npz", duplicate)
            with self.assertRaisesRegex(ValueError, "重复"):
                bc.prepare_data(folder)
        with tempfile.TemporaryDirectory() as folder:
            demo.save_episode(Path(folder) / "episode_0000.npz", episode)
            other = demo.collect_episode([0.1, 0], [0.5, -0.8],
                                         demo.Config(control_stride=10))
            demo.save_episode(Path(folder) / "episode_0001.npz", other)
            with self.assertRaisesRegex(ValueError, "契约"):
                bc.prepare_data(folder)

    def test_single_or_unsuccessful_episode_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            demo.save_episode(Path(folder) / "episode_0000.npz",
                              demo.collect_episode([0, 0], [0.5, -0.8]))
            with self.assertRaises(ValueError):
                bc.prepare_data(folder)
            demo.save_episode(Path(folder) / "episode_0001.npz",
                              demo.collect_episode([0.1, 0], [0.5, -0.8],
                                                   demo.Config(max_seconds=0.02)))
            with self.assertRaisesRegex(ValueError, "成功"):
                bc.prepare_data(folder)

    def test_wrong_observation_order_is_rejected_in_data(self):
        with tempfile.TemporaryDirectory() as folder:
            for index in range(2):
                episode = demo.load_episode(self.data_dir / f"episode_{index:04d}.npz")
                episode["metadata"]["observation_fields"][0:2] = ["elbow_rad", "shoulder_rad"]
                demo.save_episode(Path(folder) / f"episode_{index:04d}.npz", episode)
            with self.assertRaisesRegex(ValueError, "观测"):
                bc.prepare_data(folder)

    def test_wrong_observation_order_is_rejected_in_checkpoint(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "run"
            bc.train(self.data_dir, output, epochs=1, width=8)
            checkpoint = torch.load(output / "policy.pt", weights_only=True)
            checkpoint["contract"]["observation_fields"] = ["unexpected"] * 6
            torch.save(checkpoint, output / "wrong.pt")
            with self.assertRaisesRegex(ValueError, "观测"):
                bc.load_policy(output / "wrong.pt")

    def test_physical_rmse_does_not_clip_bad_predictions(self):
        stats = bc.fit_statistics(np.zeros((2, 6)), np.zeros((2, 2)))
        policy = bc.Policy(stats, width=8)
        with torch.no_grad():
            for parameter in policy.parameters():
                parameter.zero_()
            policy.net[-1].bias.copy_(torch.tensor([3.0, -4.0]))
        metrics = bc.evaluate(policy, (torch.zeros(3, 6), torch.zeros(3, 2)))
        np.testing.assert_allclose(metrics["rmse_rad"], [3, 4])
        self.assertEqual(metrics["normalized_mse"], 12.5)
        self.assertEqual(metrics["max_abs_error_rad"], 4)

    def test_training_reduces_loss_and_restores_predictions_in_a_new_process(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "run"
            report = bc.train(self.data_dir, output, epochs=50, width=32, seed=7)
            self.assertLess(report["best_validation"]["normalized_mse"],
                            report["initial_validation"]["normalized_mse"] * 0.3)
            self.assertLess(report["train"]["normalized_mse"], 0.03)
            trace = report["first_update"]
            np.testing.assert_allclose(trace["output_gradient_first"],
                2 * (np.array(trace["prediction_normalized_first"])
                     - trace["target_normalized_first"]) / (trace["batch_size"] * 2), atol=1e-8)
            self.assertNotEqual(trace["weight_before"], trace["weight_after"])
            self.assertGreater(abs(trace["weight_gradient"]), 0)
            policy, checkpoint = bc.load_policy(output / "policy.pt")
            with torch.no_grad():
                predicted = policy(torch.tensor([[0, 0, 0, 0, 0.5, -0.8]])).tolist()
            result = subprocess.run([sys.executable, str(HERE / "src/behavior_cloning.py"),
                "inspect", "--checkpoint", str(output / "policy.pt"),
                "--observation", "0", "0", "0", "0", "0.5", "-0.8"],
                check=True, capture_output=True, text=True)
            np.testing.assert_allclose(json.loads(result.stdout)["prediction_rad"], predicted[0], atol=1e-7)
            self.assertEqual(checkpoint["contract"]["action_semantics"], "absolute_joint_position_rad")
            self.assertEqual(report["best_epoch"], min(report["history"],
                             key=lambda row: row["validation_normalized_mse"])["epoch"])
            self.assertTrue((output / "metrics.json").is_file())
            with self.assertRaises(FileExistsError):
                bc.train(self.data_dir, output, epochs=1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
