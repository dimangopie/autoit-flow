"""Decision loop, STS2 scene classification, and randomized benchmark tests."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "examples"))

from decision_loop import classify_scene, run_loop  # noqa: E402
from random_game_benchmark import run_benchmark  # noqa: E402


class DecisionLoopTests(unittest.TestCase):
    def test_observe_decide_execute_verify_success(self):
        world = {"scene": "main_menu"}

        def observe():
            return {"scene": world["scene"]}

        def decide(state):
            if state["scene"] == "done":
                return None
            return {"type": "click", "label": "go", "expect": "done"}

        def execute(_action):
            world["scene"] = "done"
            return {"clicked": True}

        report = run_loop(observe, decide, execute,
                          lambda before, action, after: after["scene"] == action["expect"],
                          max_steps=3)
        self.assertEqual(report["status"], "done")
        self.assertTrue(report["success"])
        self.assertEqual(report["stepCount"], 1)
        self.assertEqual(report["steps"][0]["beforeScene"], "main_menu")
        self.assertEqual(report["steps"][0]["afterScene"], "done")
        self.assertTrue(report["steps"][0]["verified"])
        self.assertIn("totalMs", report["steps"][0]["timing"])

    def test_stuck_limit(self):
        directions = []

        def observe():
            return {"scene": "main_menu"}

        def execute(_action):
            directions.append("click")
            return {"clicked": True}

        report = run_loop(observe,
                          lambda _state: {"type": "click", "label": "单人模式", "expect": "done"},
                          execute,
                          lambda _before, _action, _after: (False, "no change"),
                          max_steps=10, max_stuck=2)
        self.assertEqual(report["status"], "stuck")
        self.assertFalse(report["success"])
        self.assertEqual(len(directions), 2)
        self.assertEqual(report["steps"][0]["verifyReason"], "no change")

    def test_max_steps_and_initial_goal(self):
        report = run_loop(lambda: {"scene": "a"},
                          lambda _state: {"type": "noop", "label": "x"},
                          lambda _action: None,
                          lambda *_args: True,
                          max_steps=2)
        self.assertEqual(report["status"], "max_steps")
        self.assertEqual(report["stepCount"], 2)

        already_done = run_loop(lambda: {"scene": "done"}, lambda _state: None,
                                lambda _action: None, lambda *_args: True)
        self.assertEqual(already_done["status"], "done")
        self.assertEqual(already_done["stepCount"], 0)

    def test_policy_error_is_recorded(self):
        report = run_loop(lambda: {"scene": "unknown"},
                          lambda _state: (_ for _ in ()).throw(ValueError("no policy")),
                          lambda _action: None,
                          lambda *_args: True)
        self.assertEqual(report["status"], "error")
        self.assertIn("no policy", report["error"])


class SceneClassificationTests(unittest.TestCase):
    def test_sts2_scenes(self):
        self.assertEqual(classify_scene(["单人模式", "多人模式", "时间线", "设置", "退出"]), "main_menu")
        self.assertEqual(classify_scene(["单 人 模 式", "多人模式"]), "main_menu")
        self.assertEqual(classify_scene(["标准模式", "每日挑战", "极速", "自定模式"]), "mode_select")
        self.assertEqual(classify_scene(["设置"]), "unknown")


class RealScreenshotOptionalTests(unittest.TestCase):
    MAIN_MENU = ROOT / "artifacts" / "tests" / "spire2-01.png"
    MODE_SELECT = ROOT / "artifacts" / "tests" / "spire2-02-single.png"

    @unittest.skipUnless(MAIN_MENU.exists() and MODE_SELECT.exists(),
                         "local STS2 screenshots not available")
    def test_ocr_classifies_real_sts2_screenshots(self):
        from autoit_flow.ocr import read_image_text

        for path, expected in ((self.MAIN_MENU, "main_menu"), (self.MODE_SELECT, "mode_select")):
            result = read_image_text(path, lang="zh-Hans-CN", scale=1.5)
            self.assertEqual(classify_scene([line["text"] for line in result["lines"]]), expected)


class RandomBenchmarkTests(unittest.TestCase):
    def test_seeded_clean_runs_complete(self):
        report = run_benchmark(episodes=6, seed=123, click_fail_rate=0.0,
                               recognition_error_rate=0.0, max_steps=4)
        metrics = report["metrics"]
        self.assertEqual(metrics["episodes"], 6)
        self.assertEqual(metrics["completed"], 6)
        self.assertEqual(metrics["completionRate"], 1.0)
        self.assertEqual(metrics["stateAccuracy"], 1.0)
        self.assertEqual(metrics["actionSuccessRate"], 1.0)
        self.assertGreater(metrics["avgStepLatencyMs"], 0)
        self.assertEqual(report["failures"], [])
        self.assertTrue(all(item["success"] for item in report["episodes"]))

    def test_failures_are_recorded(self):
        report = run_benchmark(episodes=3, seed=7, click_fail_rate=0.0,
                               recognition_error_rate=1.0, max_steps=4)
        self.assertEqual(report["metrics"]["completed"], 0)
        self.assertEqual(report["metrics"]["completionRate"], 0.0)
        self.assertEqual(len(report["failures"]), 3)
        self.assertTrue(all("unrecognized scene" in (item["error"] or "")
                            for item in report["failures"]))

    def test_click_misses_can_recover_within_stuck_limit(self):
        report = run_benchmark(episodes=10, seed=42, click_fail_rate=0.3,
                               recognition_error_rate=0.0, max_steps=8, max_stuck=4)
        self.assertEqual(len(report["episodes"]), 10)
        self.assertGreaterEqual(report["metrics"]["completionRate"], 0.5)
        self.assertGreater(report["metrics"]["actionSuccessRate"], 0.0)
        self.assertLessEqual(report["metrics"]["actionSuccessRate"], 1.0)


if __name__ == "__main__":
    unittest.main()
