"""18.2 的数据时序、真实动力学与回放检查；在 MuJoCo 环境运行。"""

import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "src"))
try:
    import demonstrations as demo
except ModuleNotFoundError as error:
    if error.name != "demonstrations":
        raise
    demo = None


class DemonstrationTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(demo, "18.2 采集与回放程序尚未实现")

    def test_observations_bracket_one_control_period_and_are_snapshots(self):
        episode = demo.collect_episode((0.2, -0.2), (0.8, -0.8),
                                       demo.Config(max_seconds=0.03))
        np.testing.assert_allclose(episode["observations"][0],
                                   [0.2, -0.2, 0, 0, 0.8, -0.8])
        np.testing.assert_allclose(episode["actions"][0], [0.3, -0.3])
        np.testing.assert_allclose(episode["times_s"], [0, 0.01, 0.02, 0.03])
        np.testing.assert_array_equal(episode["next_observations"][:-1],
                                      episode["observations"][1:])
        self.assertFalse(np.array_equal(episode["observations"][0, :4],
                                        episode["next_observations"][0, :4]))

    def test_expert_uses_goal_and_emits_absolute_bounded_targets(self):
        bounds = np.array([[-1.5, 1.5], [-2.0, 2.0]])
        obs = np.array([0.2, -0.2, 0, 0, 0.8, -0.8])
        np.testing.assert_allclose(demo.expert_action(obs, 0.1, bounds), [0.3, -0.3])
        obs[4:] = [-0.8, 0.8]
        np.testing.assert_allclose(demo.expert_action(obs, 0.1, bounds), [0.1, -0.1])
        edge = np.array([1.49, -1.99, 0, 0, 1.5, -2.0])
        np.testing.assert_allclose(demo.expert_action(edge, 0.1, bounds), [1.5, -2.0])

    def test_default_expert_reaches_goal_through_actual_motion(self):
        episode = demo.collect_episode((0, 0), (0.5, -0.8), demo.Config())
        self.assertTrue(episode["terminated"][-1])
        self.assertFalse(episode["truncated"].any())
        final = episode["next_observations"][-1]
        self.assertLessEqual(np.max(np.abs(final[:2] - [0.5, -0.8])), 0.01)
        self.assertLessEqual(np.max(np.abs(final[2:4])), 0.05)
        self.assertTrue(np.all(np.abs(episode["next_observations"][0, :2]) < 0.1))
        self.assertGreater(episode["times_s"][-1], 0.2)

    def test_time_limit_is_truncation_and_keeps_last_observation(self):
        episode = demo.collect_episode((0, 0), (0.5, -0.8),
                                       demo.Config(max_seconds=0.02))
        self.assertEqual(episode["actions"].shape, (2, 2))
        self.assertFalse(episode["terminated"].any())
        np.testing.assert_array_equal(episode["truncated"], [False, True])
        self.assertEqual(episode["next_observations"].shape, (2, 6))

    def test_success_requires_sample_span_and_wins_at_deadline(self):
        episode = demo.collect_episode((0.3, -0.2), (0.3, -0.2),
                                       demo.Config(max_seconds=0.03, hold_seconds=0.02))
        np.testing.assert_array_equal(episode["terminated"], [False, False, True])
        self.assertFalse(episode["truncated"].any())

    def test_saved_actions_replay_and_tampered_actions_diverge(self):
        episode = demo.collect_episode((0.2, -0.2), (0.8, -0.8),
                                       demo.Config(max_seconds=0.12))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "episode.npz"
            demo.save_episode(path, episode)
            loaded = demo.load_episode(path)
        np.testing.assert_array_equal(loaded["observations"], episode["observations"])
        result = demo.replay_episode(loaded)
        self.assertTrue(result["passed"])
        self.assertLessEqual(result["max_q_error_rad"], 1e-9)
        changed = copy.deepcopy(loaded)
        changed["actions"][0, 0] += 0.05
        self.assertFalse(demo.replay_episode(changed)["passed"])

    def test_shifted_or_nonfinite_data_are_rejected(self):
        episode = demo.collect_episode((0, 0), (0.5, -0.8),
                                       demo.Config(max_seconds=0.03))
        for field in ("observations", "actions", "times_s"):
            changed = copy.deepcopy(episode)
            if field == "observations":
                changed[field][1, 0] += 0.1
            elif field == "actions":
                changed[field][0, 0] = np.nan
            else:
                changed[field][1] = 0.002
            with self.subTest(field=field), self.assertRaises(ValueError):
                demo.validate_episode(changed)

    def test_incompatible_scene_is_rejected_before_replay(self):
        episode = demo.collect_episode((0, 0), (0.5, -0.8),
                                       demo.Config(max_seconds=0.02))
        episode["metadata"]["scene_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            demo.replay_episode(episode)

    def test_saved_success_flags_require_actual_goal_and_full_hold_span(self):
        for initial, goal in (((0, 0), (0.5, -0.8)), ((0, 0), (0, 0))):
            episode = demo.collect_episode(initial, goal, demo.Config(max_seconds=0.03))
            episode["terminated"][-1] = True
            episode["truncated"][-1] = False
            with self.subTest(goal=goal), self.assertRaises(ValueError):
                demo.validate_episode(episode)

    def test_replay_metadata_and_configuration_are_validated_on_load(self):
        episode = demo.collect_episode((0, 0), (0.5, -0.8), demo.Config(max_seconds=0.02))
        for field in ("scene_sha256", "mujoco", "episode_id", "config"):
            changed = copy.deepcopy(episode)
            if field == "config":
                changed["metadata"]["config"]["hold_seconds"] = -1
            else:
                del changed["metadata"][field]
            # 绕过save的校验，模拟已被外部编辑或损坏的文件。
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "edited.npz"
                np.savez(path, **{name: changed[name] for name in demo.ARRAY_FIELDS},
                         metadata_json=np.array(json.dumps(changed["metadata"])))
                with self.subTest(field=field), self.assertRaises(ValueError):
                    demo.load_episode(path)

    def test_invalid_configuration_and_joint_targets_are_rejected(self):
        for config in (demo.Config(max_seconds=0.025), demo.Config(hold_seconds=-1),
                       demo.Config(control_stride=0), demo.Config(force_limit_nm=0)):
            with self.subTest(config=config), self.assertRaises(ValueError):
                demo.collect_episode((0, 0), (0.5, -0.8), config)
        with self.assertRaises(ValueError):
            demo.collect_episode((0, 0), (10, 0), demo.Config())

    def test_batch_cli_is_seeded_and_keeps_episodes_separate(self):
        script = HERE / "src" / "demonstrations.py"
        with tempfile.TemporaryDirectory() as folder:
            outputs = [Path(folder) / name for name in ("first", "second")]
            for output in outputs:
                result = subprocess.run([sys.executable, str(script), "collect", "--output", str(output),
                                         "--episodes", "2", "--seed", "11", "--max-seconds", "0.03"],
                                        capture_output=True, text=True, check=True)
                self.assertEqual(json.loads(result.stdout)["episodes"], 2)
                self.assertEqual(len(list(output.glob("episode_*.npz"))), 2)
            for index in range(2):
                episodes = [demo.load_episode(output / f"episode_{index:04d}.npz") for output in outputs]
                self.assertEqual(episodes[0]["metadata"]["episode_id"], index)
                np.testing.assert_array_equal(episodes[0]["observations"], episodes[1]["observations"])
            result = subprocess.run([sys.executable, str(script), "inspect", "--episode",
                                     str(outputs[0] / "episode_0000.npz")],
                                    capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(result.stdout)["transitions"], 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
