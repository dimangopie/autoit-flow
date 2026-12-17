"""Input drag/stroke argument and speed conversion tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from autoit_flow import handlers
from autoit_flow.errors import AfError
from autoit_flow.runtime import Runtime


class FakeContext:
    def __init__(self):
        self.calls = []

    def exec(self, action, params):
        self.calls.append((action, params))
        return {"durationMs": params.get("durationMs"), "steps": params.get("steps")}


class InputStrokeTests(unittest.TestCase):
    def test_drag_speed_is_converted_to_duration(self):
        ctx = FakeContext()
        result = handlers.input_drag(
            {"from": {"x": 0, "y": 0}, "to": "300,400", "speed": 500, "steps": 40}, ctx)
        action, params = ctx.calls[0]
        self.assertEqual(action, "input.drag")
        self.assertAlmostEqual(params["durationMs"], 1000.0)
        self.assertEqual(params["steps"], 40)
        self.assertAlmostEqual(result["durationMs"], 1000.0)

    def test_stroke_uses_total_polyline_length_for_speed(self):
        ctx = FakeContext()
        result = handlers.input_stroke(
            {"points": [{"x": 0, "y": 0}, "300,400", {"x": 300, "y": 800}],
             "speed": 100, "steps": 60, "button": "right"}, ctx)
        action, params = ctx.calls[0]
        self.assertEqual(action, "input.stroke")
        self.assertEqual(params["button"], "right")
        self.assertEqual(len(params["points"]), 3)
        self.assertAlmostEqual(params["durationMs"], 9000.0)
        self.assertEqual(params["steps"], 60)
        self.assertEqual(result["steps"], 60)

    def test_stroke_explicit_duration_and_validation(self):
        ctx = FakeContext()
        handlers.input_stroke(
            {"points": [[0, 0], [10, 10]], "durationMs": 800, "steps": 25}, ctx)
        self.assertEqual(ctx.calls[0][1]["durationMs"], 800.0)

        with self.assertRaises(AfError) as cm:
            handlers.input_stroke({"points": [[0, 0]]}, FakeContext())
        self.assertEqual(cm.exception.code, "USAGE_ERROR")
        with self.assertRaises(AfError):
            handlers.input_stroke(
                {"points": [[0, 0], [10, 10]], "durationMs": 500, "speed": 100}, FakeContext())
        with self.assertRaises(AfError):
            handlers.input_stroke(
                {"points": [[0, 0], [10, 10]], "speed": 0}, FakeContext())
        with self.assertRaises(AfError):
            handlers.input_stroke(
                {"points": [[0, 0], [10, 10]], "steps": 0}, FakeContext())
        with self.assertRaises(AfError):
            handlers.input_stroke(
                {"points": [[0, 0], [10, 10]], "button": "middle"}, FakeContext())

    def test_runtime_forwards_speed_and_points(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            rt = Runtime(data_dir=Path(tmp) / "data")
            try:
                with mock.patch.object(rt, "call", return_value={"ok": True}) as call:
                    rt.input.drag({"x": 1, "y": 2}, {"x": 3, "y": 4}, speed=250, steps=15)
                    action, args = call.call_args.args
                    self.assertEqual(action, "input.drag")
                    self.assertEqual(args["speed"], 250)
                    self.assertEqual(args["steps"], 15)

                    rt.input.stroke([(1, 2), (30, 40), (60, 20)], speed=300, steps=30)
                    action, args = call.call_args.args
                    self.assertEqual(action, "input.stroke")
                    self.assertEqual(args["points"], [(1, 2), (30, 40), (60, 20)])
                    self.assertEqual(args["speed"], 300)
                    self.assertEqual(args["steps"], 30)
            finally:
                rt.close()


if __name__ == "__main__":
    unittest.main()
