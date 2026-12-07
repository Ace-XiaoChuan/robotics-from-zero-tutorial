"""18.4：检查真实动力学闭环、指标、部署条件与独立测试隔离。"""

import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import torch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "src"))
import demonstrations as demo
import behavior_cloning as bc

try:
    import policy_rollout as rollout
except ModuleNotFoundError as error:
    if error.name != "policy_rollout":
        raise
    rollout = None


class ConstantPolicy(torch.nn.Module):
    """明确输出物理关节目标，用于观察限幅、停留和非法输出。"""

    def __init__(self, action):
        super().__init__()
        self.register_buffer("action", torch.tensor(action, dtype=torch.float32))

    def forward(self, observations):
        return self.action.expand(len(observations), -1)


class PolicyRolloutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)
        cls.folder = tempfile.TemporaryDirectory()
        cls.root = Path(cls.folder.name)
        cls.data_dir = cls.root / "data"
        for index, (initial, goal) in enumerate([
            ([0, 0], [0.5, -0.8]), ([0.2, -0.3], [-0.5, 0.6]),
            ([-0.3, 0.2], [0.7, -0.4]), ([0.4, 0.4], [-0.6, -0.7]),
        ]):
            demo.save_episode(cls.data_dir / f"episode_{index:04d}.npz",
                              demo.collect_episode(initial, goal, episode_id=index))
        bc.train(cls.data_dir, cls.root / "train", epochs=2, width=8)
        cls.path = cls.root / "train" / "policy.pt"
        cls.policy, cls.checkpoint = bc.load_policy(cls.path)
        cls.contract = cls.checkpoint["contract"]

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def setUp(self):
        self.assertIsNotNone(rollout, "18.4 闭环执行程序尚未实现")

    def test_expert_reaches_goal_through_dynamics_and_observes_actual_state(self):
        trace, summary = rollout.run_episode(None, [0, 0], [0.5, -0.8], self.contract)
        self.assertTrue(summary["success"])
        self.assertEqual(summary["end_reason"], "success")
        self.assertEqual(summary["failure_stage"], None)
        np.testing.assert_array_equal(trace["observations"][1:], trace["next_observations"][:-1])
        np.testing.assert_allclose(trace["commands_rad"][0], [0.1, -0.1])
        self.assertGreater(np.max(np.abs(trace["next_observations"][0, :2])), 0)
        self.assertGreater(np.max(np.abs(trace["next_observations"][0, :2] - [0.1, -0.1])), 0.05)
        np.testing.assert_allclose(np.diff(trace["times_s"]), 0.01, atol=1e-12)
        self.assertLessEqual(max(abs(x) for x in summary["final_goal_error_rad"]), 0.01)
        self.assertGreater(summary["tracking_rmse_rad"][0], 0)
        self.assertEqual(summary["action_rmse_rad"], [0.0, 0.0])

    def test_clipping_preserves_raw_error_and_tracking_uses_sent_command(self):
        contract = copy.deepcopy(self.contract)
        contract["config"]["max_seconds"] = 0.02
        trace, summary = rollout.run_episode(ConstantPolicy([3, -4]), [0, 0], [0.5, -0.8], contract)
        np.testing.assert_array_equal(trace["raw_actions_rad"], [[3, -4], [3, -4]])
        np.testing.assert_array_equal(trace["commands_rad"], [[1.5, -2], [1.5, -2]])
        self.assertEqual(summary["clipped_steps"], 2)
        self.assertGreater(summary["action_rmse_rad"][0], 2.8)
        expected = np.sqrt(np.mean((trace["next_observations"][:, :2] - [1.5, -2]) ** 2, axis=0))
        np.testing.assert_allclose(summary["tracking_rmse_rad"], expected)
        self.assertFalse(summary["success"])
        self.assertEqual(summary["completion_time_s"], None)
        self.assertEqual(summary["failure_stage"], "position_not_reached")

    def test_success_requires_holding_instead_of_one_in_range_sample(self):
        trace, summary = rollout.run_episode(ConstantPolicy([0, 0]), [0, 0], [0, 0], self.contract)
        self.assertTrue(summary["success"])
        self.assertAlmostEqual(summary["completion_time_s"], 0.21)
        self.assertEqual(len(trace["commands_rad"]), 21)
        contract = copy.deepcopy(self.contract)
        contract["config"]["max_seconds"] = 0.02
        _, summary = rollout.run_episode(ConstantPolicy([0, 0]), [0, 0], [0, 0], contract)
        self.assertEqual(summary["end_reason"], "time_limit")
        self.assertEqual(summary["failure_stage"], "hold_incomplete")

    def test_nonfinite_or_wrong_size_prediction_is_rejected(self):
        for action in ([float("nan"), 0], [float("inf"), 0], [0, 0, 0]):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, "预测"):
                rollout.run_episode(ConstantPolicy(action), [0, 0], [0.5, -0.8], self.contract)

    def test_runtime_invalid_prediction_preserves_prefix_and_marks_unexecuted_jobs(self):
        class DelayedInvalidPolicy(ConstantPolicy):
            def __init__(self):
                super().__init__([0.3, -0.3])
                self.calls = 0

            def forward(self, observations):
                self.calls += 1
                if self.calls == 3:
                    return torch.full((1, 2), float("nan"))
                return super().forward(observations)

        # 非法预测前的两个真实控制周期必须留下，不能把第三条命令发给仿真。
        with self.assertRaises(ValueError) as stopped:
            rollout.run_episode(DelayedInvalidPolicy(), [0, 0], [0.5, -0.8], self.contract)
        trace = getattr(stopped.exception, "trace", None)
        self.assertIsNotNone(trace, "运行中出错丢失了此前已完成的轨迹")
        self.assertEqual(len(trace["commands_rad"]), 2)
        np.testing.assert_allclose(trace["times_s"], [0, 0.01, 0.02], atol=1e-12)
        output = self.root / "aborted"
        # 仅替换模型加载返回的策略；执行、落盘、指标和停止行为均走真实实现。
        with patch.object(rollout, "load_policy", return_value=(DelayedInvalidPolicy(), self.checkpoint)):
            report = rollout.evaluate_checkpoint(self.path, self.data_dir, output, episodes=2, seed=23)
        self.assertEqual(report["evaluation_status"], "aborted")
        self.assertEqual(report["bc"]["attempts"], 1)
        self.assertEqual(report["bc"]["episodes"][0]["end_reason"], "invalid_prediction")
        self.assertEqual(report["expert"]["attempts"], 0)
        self.assertEqual(report["not_run"], [{"case_id": 0, "actor": "expert"},
                                           {"case_id": 1, "actor": "bc"},
                                           {"case_id": 1, "actor": "expert"}])
        with np.load(output / "bc_0000.npz", allow_pickle=False) as saved:
            self.assertEqual(len(saved["commands_rad"]), 2)
        self.assertEqual(json.loads((output / "report.json").read_text()), report)

    def test_deployment_rejects_incompatible_scene_time_bounds_and_version(self):
        for key, value in [("scene_sha256", "0" * 64), ("physics_dt_s", 0.004),
                           ("control_bounds_rad", [[-1, 1], [-2, 2]]), ("mujoco", "0.0")]:
            contract = copy.deepcopy(self.contract)
            contract[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                rollout.run_episode(self.policy, [0, 0], [0.5, -0.8], contract)

    def test_source_manifest_and_test_identity_are_checked(self):
        identities = rollout.source_identities(self.checkpoint, self.data_dir)
        self.assertEqual(len(identities), 4)
        cases = rollout.make_cases(3, 23, identities)
        self.assertEqual(cases, rollout.make_cases(3, 23, identities))
        with self.assertRaisesRegex(ValueError, "重复"):
            rollout.make_cases(3, 23, identities + [cases[0]["initial_q_rad"] + [0, 0] + cases[0]["goal_rad"]])
        for count in (0, -1):
            with self.assertRaises(ValueError):
                rollout.make_cases(count, 23, identities)
        with tempfile.TemporaryDirectory() as folder:
            for path in self.data_dir.glob("*.npz"):
                (Path(folder) / path.name).write_bytes(path.read_bytes())
            path = Path(folder) / "episode_0000.npz"
            path.write_bytes(path.read_bytes() + b"changed")
            with self.assertRaisesRegex(ValueError, "摘要"):
                rollout.source_identities(self.checkpoint, folder)

    def test_cli_saves_paired_results_without_changing_checkpoint_or_overwriting(self):
        output = self.root / "evaluation"
        before = hashlib.sha256(self.path.read_bytes()).hexdigest()
        command = [sys.executable, str(HERE / "src" / "policy_rollout.py"),
                   "--checkpoint", str(self.path), "--data", str(self.data_dir),
                   "--output", str(output), "--episodes", "2", "--seed", "23"]
        completed = subprocess.run(command, capture_output=True, text=True, check=True)
        report = json.loads(completed.stdout)
        self.assertEqual(report, json.loads((output / "report.json").read_text()))
        self.assertEqual(report["bc"]["attempts"], 2)
        self.assertEqual(report["expert"]["successes"], 2)
        self.assertEqual(len(report["cases"]), 2)
        self.assertEqual(before, hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual(report["checkpoint_sha256"], before)
        for index in range(2):
            with np.load(output / f"bc_{index:04d}.npz", allow_pickle=False) as policy_trace, \
                    np.load(output / f"expert_{index:04d}.npz", allow_pickle=False) as expert_trace:
                np.testing.assert_array_equal(policy_trace["observations"][0], expert_trace["observations"][0])
        self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
