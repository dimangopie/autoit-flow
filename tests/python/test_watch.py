"""Watch API tests using mocked observations (no AutoIt/desktop needed)."""

from __future__ import annotations

import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from autoit_flow.errors import AfError
from autoit_flow.runtime import Runtime


def write_solid(path: Path, color: tuple[int, int, int], size: tuple[int, int] = (40, 30),
                box: tuple[int, int, int, int] | None = None, box_color: tuple[int, int, int] | None = None) -> None:
    image = Image.new("RGB", size, color)
    if box is not None and box_color is not None:
        image.paste(box_color, box)
    image.save(path)


class WatchTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.rt = Runtime(data_dir=self.root / "data")

    def tearDown(self):
        self.rt.close()
        self._tmp.cleanup()

    def test_iter_ocr_change(self):
        image = self.root / "scene.png"
        write_solid(image, (255, 255, 255))
        responses = [
            {"found": False, "total": 0, "matches": []},
            {"found": False, "total": 0, "matches": []},
            {"found": True, "total": 1, "matches": [{"match": "开始"}]},
        ]
        with mock.patch.object(self.rt.ocr, "find", side_effect=responses):
            events = list(self.rt.watch.iter("ocr", image=str(image), text="开始",
                                             interval_ms=10, timeout_ms=1000, max_events=1))
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertTrue(event["changed"])
        self.assertEqual(event["kind"], "ocr")
        self.assertTrue(event["value"]["found"])
        self.assertGreaterEqual(event["elapsedMs"], 0)

    def test_wait_color_uses_capture_origin(self):
        image = self.root / "screen.png"
        write_solid(image, (20, 30, 40), box=(10, 5, 30, 20), box_color=(220, 30, 40))
        shot = {"path": str(image), "x": 100, "y": 200, "width": 40, "height": 30}
        with mock.patch.object(self.rt.screen, "shot", return_value=shot):
            event = self.rt.watch.wait("color", color="#dc1e28", tolerance=2,
                                       interval_ms=10, timeout_ms=500)
        self.assertEqual(event["kind"], "color")
        self.assertTrue(event["value"]["found"])
        self.assertAlmostEqual(event["value"]["screenX"], 120.0, delta=3)
        self.assertAlmostEqual(event["value"]["screenY"], 212.5, delta=3)

    def test_change_mode_emits_when_default_predicate_is_false(self):
        image = self.root / "scene.png"
        write_solid(image, (255, 255, 255))
        responses = [
            {"found": False, "total": 0, "matches": [], "text": "a"},
            {"found": False, "total": 1, "matches": [], "text": "b"},
        ]
        with mock.patch.object(self.rt.ocr, "find", side_effect=responses):
            events = list(self.rt.watch.iter("ocr", image=str(image), text="x",
                                             interval_ms=10, timeout_ms=500, max_events=1))
        self.assertEqual(len(events), 1)
        self.assertFalse(events[0]["value"]["found"])
        self.assertEqual(events[0]["value"]["text"], "b")

    def test_start_file_callback_and_stop(self):
        target = self.root / "appeared.txt"
        seen = threading.Event()
        received = []

        def callback(event):
            received.append(event)
            seen.set()

        handle = self.rt.watch.start(
            "file", callback, path=str(target), mode="match",
            where=lambda value: bool(value.get("exists")), interval_ms=20,
        )
        time.sleep(0.05)
        target.write_text("hello", encoding="utf-8")
        self.assertTrue(seen.wait(1.0))
        handle.stop()
        handle.join(1.0)
        self.assertIsNone(handle.error)
        self.assertTrue(received[0]["value"]["exists"])

    def test_frame_diff_detects_change(self):
        first = self.root / "frame1.png"
        second = self.root / "frame2.png"
        write_solid(first, (0, 0, 0))
        write_solid(second, (0, 0, 0), box=(0, 0, 20, 30), box_color=(255, 255, 255))
        shots = [
            {"path": str(first), "x": 0, "y": 0},
            {"path": str(second), "x": 0, "y": 0},
            {"path": str(second), "x": 0, "y": 0},
        ]
        with mock.patch.object(self.rt.screen, "shot", side_effect=shots):
            events = list(self.rt.watch.iter("frame", interval_ms=10, timeout_ms=500, max_events=1,
                                             change_threshold=0.1, pixel_threshold=20))
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertTrue(event["changed"])
        self.assertFalse(event["value"]["firstFrame"])
        self.assertGreater(event["value"]["changeRatio"], 0.3)
        self.assertGreater(event["value"]["meanDiff"], 50)

    def test_wait_timeout_raises(self):
        with self.assertRaises(AfError) as cm:
            self.rt.watch.wait("file", path=str(self.root / "never.txt"), timeout_ms=30, interval_ms=10)
        self.assertEqual(cm.exception.code, "TIMEOUT")

    def test_system_event_names_validation(self):
        try:
            with self.assertRaises(AfError) as cm:
                self.rt.watch.system(events=["not-an-event"])
            self.assertEqual(cm.exception.code, "USAGE_ERROR")
        except AfError as exc:
            if exc.code == "OBSERVE_UNAVAILABLE":
                self.skipTest("WinEvent hooks require Windows")
            raise


if __name__ == "__main__":
    unittest.main()
