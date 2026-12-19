"""Argument-building tests for unified screen capture parameters."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from autoit_flow import handlers
from autoit_flow.errors import AfError
from autoit_flow.runtime import Runtime

ACTIVE_WINDOW = {
    "hwnd": 99,
    "title": "Active Window",
    "process": "active.exe",
    "class": "ActiveClass",
    "visible": True,
    "active": True,
    "x": 100,
    "y": 100,
    "width": 800,
    "height": 600,
}
TARGET_WINDOW = {
    "hwnd": 77,
    "title": "Target Window",
    "process": "target.exe",
    "class": "TargetClass",
    "visible": True,
    "active": False,
    "x": 200,
    "y": 150,
    "width": 640,
    "height": 480,
}


class FakeContext:
    def __init__(self, runtime: Runtime, windows: list[dict] | None = None):
        self.runtime = runtime
        self.trace_id = "capture-test"
        self.windows = list(windows or [])
        self.calls: list[tuple[str, dict]] = []
        self.warnings: list[str] = []

    def exec(self, action: str, params: dict, **_kwargs):
        self.calls.append((action, dict(params)))
        if action == "window.list":
            return {"windows": self.windows}
        if action == "window.info":
            for window in self.windows:
                if window.get("hwnd") == params.get("hwnd"):
                    return window
            raise AfError("TARGET_NOT_FOUND", "window not found")
        if action == "screen.capture":
            rect = params.get("rect") or {"x": 0, "y": 0, "width": 100, "height": 100}
            return {
                "path": params["output"],
                "x": rect["x"],
                "y": rect["y"],
                "width": rect["width"],
                "height": rect["height"],
            }
        return {}

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def config(self):
        return self.runtime.config.get()


class CaptureParamsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.rt = Runtime(data_dir=self.root / "data")
        self.ctx = FakeContext(self.rt, [ACTIVE_WINDOW, TARGET_WINDOW])

    def tearDown(self):
        self.rt.close()
        self._tmp.cleanup()

    @staticmethod
    def _capture_call(ctx: FakeContext) -> dict:
        calls = [params for action, params in ctx.calls if action == "screen.capture"]
        if len(calls) != 1:
            raise AssertionError(f"expected one screen.capture call, got {calls}")
        return calls[0]

    def test_rect_only_is_absolute_and_ignores_active_window(self):
        handlers.screen_shot({"rect": {"x": 10, "y": -20, "width": 30, "height": 40}}, self.ctx)
        params = self._capture_call(self.ctx)
        self.assertEqual(params["rect"], {"x": 10.0, "y": -20.0, "width": 30.0, "height": 40.0})
        self.assertNotIn("hwnd", params)
        self.assertNotIn("monitor", params)

    def test_window_plus_rect_builds_relative_params(self):
        handlers.screen_shot(
            {"hwnd": 77, "rect": {"x": 5, "y": 6, "width": 70, "height": 80}}, self.ctx)
        params = self._capture_call(self.ctx)
        self.assertEqual(params["hwnd"], 77)
        self.assertEqual(params["rect"], {"x": 5.0, "y": 6.0, "width": 70.0, "height": 80.0})

    def test_monitor_builds_monitor_params_without_window(self):
        handlers.screen_shot({"monitor": 2}, self.ctx)
        params = self._capture_call(self.ctx)
        self.assertEqual(params["monitor"], 2.0)
        self.assertNotIn("hwnd", params)
        self.assertNotIn("rect", params)

    def test_conflicting_capture_modes_raise_usage_error(self):
        for args in (
            {"hwnd": 77, "monitor": 2},
            {"rect": {"x": 0, "y": 0, "width": 10, "height": 10}, "monitor": 2},
            {"window": {"hwnd": 77}, "rect": {"x": 0, "y": 0, "width": 10, "height": 10},
             "monitor": 2},
        ):
            with self.subTest(args=args):
                with self.assertRaises(AfError) as cm:
                    handlers.screen_shot(args, FakeContext(self.rt, [ACTIVE_WINDOW, TARGET_WINDOW]))
                self.assertEqual(cm.exception.code, "USAGE_ERROR")

    def test_shared_vision_capture_uses_rect_params(self):
        path, origin = handlers._capture_if_needed(
            {"rect": {"x": 12, "y": 34, "width": 50, "height": 60}}, self.ctx)
        params = self._capture_call(self.ctx)
        self.assertNotIn("hwnd", params)
        self.assertEqual(params["rect"], {"x": 12.0, "y": 34.0, "width": 50.0, "height": 60.0})
        self.assertEqual(origin, {"x": 12.0, "y": 34.0})
        self.assertTrue(path.endswith(".png"))

    def test_observe_rect_captures_absolute_region(self):
        snapshot = handlers.observe(
            {"rect": {"x": 22, "y": 33, "width": 120, "height": 90}, "withScreenshot": True},
            self.ctx)
        params = self._capture_call(self.ctx)
        self.assertNotIn("hwnd", params)
        self.assertEqual(params["rect"], {"x": 22.0, "y": 33.0, "width": 120.0, "height": 90.0})
        self.assertEqual(snapshot["screenshot"]["width"], 120.0)
        self.assertEqual(snapshot["screenshot"]["x"], 22.0)
        self.assertEqual(snapshot["window"]["hwnd"], 99)

    def test_observe_monitor_captures_monitor(self):
        handlers.observe({"monitor": 2, "withScreenshot": True}, self.ctx)
        params = self._capture_call(self.ctx)
        self.assertNotIn("hwnd", params)
        self.assertNotIn("rect", params)
        self.assertEqual(params["monitor"], 2.0)

    def test_observe_window_rect_keeps_window_and_relative_rect(self):
        snapshot = handlers.observe(
            {"hwnd": 77, "rect": {"x": 4, "y": 5, "width": 60, "height": 70},
             "withScreenshot": True}, self.ctx)
        params = self._capture_call(self.ctx)
        self.assertEqual(params["hwnd"], 77)
        self.assertEqual(params["rect"], {"x": 4.0, "y": 5.0, "width": 60.0, "height": 70.0})
        self.assertEqual(snapshot["window"]["hwnd"], 77)

    def test_observe_without_region_keeps_active_window_capture(self):
        handlers.observe({"withScreenshot": True}, self.ctx)
        params = self._capture_call(self.ctx)
        self.assertEqual(params["hwnd"], 99)
        self.assertNotIn("rect", params)
        self.assertNotIn("monitor", params)

    def test_observe_with_detect_reuses_region_capture(self):
        from unittest import mock

        with mock.patch.object(handlers, "_run_detection",
                               return_value={"detections": [], "model": "fake"}) as detect:
            snapshot = handlers.observe(
                {"rect": {"x": 1, "y": 2, "width": 30, "height": 40}, "withDetect": True},
                self.ctx)
        params = self._capture_call(self.ctx)
        self.assertNotIn("hwnd", params)
        self.assertEqual(params["rect"]["x"], 1.0)
        self.assertEqual(snapshot["detections"], [])
        self.assertEqual(detect.call_args.args[1], self._capture_call(self.ctx)["output"])
        self.assertEqual(detect.call_args.args[2], {"x": 1.0, "y": 2.0})


if __name__ == "__main__":
    unittest.main()
