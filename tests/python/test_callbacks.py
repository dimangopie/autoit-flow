"""Tests for per-Runtime callback registration and custom vision callbacks."""

from __future__ import annotations

import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from autoit_flow import AfError
from autoit_flow.runtime import Runtime


def write_png(path, width, height, pixel_fn):
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            raw.extend(pixel_fn(x, y))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw)))
    png += chunk(b"IEND", b"")
    path.write_bytes(png)


def scene_pixel(x, y):
    if 20 <= x < 40 and 10 <= y < 25:
        return (220, 30, 40)
    if 70 <= x < 90 and 45 <= y < 60:
        if (x + y) % 6 < 2:
            return (250, 250, 250)
        return (30, 60, 220)
    return (250, 250, 250)


class CallbackRegistryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.rt = Runtime(data_dir=self.root / "data")
        self.scene = self.root / "scene.png"
        write_png(self.scene, 120, 80, scene_pixel)
        self.template = self.rt.template.capture(
            image=self.scene, rect={"x": 70, "y": 45, "width": 20, "height": 15}, name="blue-block")

    def tearDown(self):
        self.rt.close()
        self._tmp.cleanup()

    def test_register_list_replace_unregister(self):
        def callback(_ctx):
            return {"matches": []}

        self.assertEqual(
            self.rt.template.register_matcher("m1", callback),
            {"kind": "template_matcher", "name": "m1", "registered": True, "replaced": False},
        )
        with self.assertRaises(AfError) as cm:
            self.rt.template.register_matcher("m1", callback)
        self.assertEqual(cm.exception.code, "USAGE_ERROR")
        self.assertTrue(self.rt.template.register_matcher("m1", callback, replace=True)["replaced"])
        self.assertEqual(self.rt.template.matchers()["names"], ["m1"])

        def observer(_ctx):
            return {"found": True}

        self.assertTrue(self.rt.watch.register_observer("w1", observer)["registered"])
        self.assertEqual(self.rt.watch.observers()["names"], ["w1"])
        self.assertEqual(self.rt.callbacks.list()["callbacks"],
                         {"template_matcher": ["m1"], "watch_observer": ["w1"]})
        self.assertTrue(self.rt.template.unregister_matcher("m1")["unregistered"])
        self.assertTrue(self.rt.watch.unregister_observer("w1")["unregistered"])
        with self.assertRaises(AfError) as cm:
            self.rt.template.unregister_matcher("m1")
        self.assertEqual(cm.exception.code, "TARGET_NOT_FOUND")
        with self.assertRaises(AfError) as cm:
            self.rt.callbacks.register("unknown", "x", callback)
        self.assertEqual(cm.exception.code, "USAGE_ERROR")
        with self.assertRaises(AfError) as cm:
            self.rt.callbacks.register("template_matcher", "bad name", callback)
        self.assertEqual(cm.exception.code, "USAGE_ERROR")

    def test_custom_template_matcher_maps_coordinates(self):
        seen = {}

        def matcher(ctx):
            seen.update(ctx)
            return {
                "found": True,
                "matches": [
                    {"x": 10, "y": 20, "width": 20, "height": 10, "score": 0.9, "tag": "first"},
                    {"x": 50, "y": 10, "width": 20, "height": 10, "score": 0.8, "tag": "second"},
                ],
            }

        self.rt.template.register_matcher("external", matcher)
        hit = self.rt.template.match(
            "blue-block", image=str(self.scene), matcher="external",
            rect={"x": 40, "y": 0, "width": 80, "height": 80},
            origin={"x": 100, "y": 200}, occurrence=2,
            matcher_params={"score_mode": "custom"},
        )
        self.assertEqual(seen["matcher"], "external")
        self.assertEqual(seen["params"], {"score_mode": "custom"})
        self.assertEqual(seen["searchRect"], {"x": 40, "y": 0, "width": 80, "height": 80})
        self.assertEqual(seen["imageSize"], {"width": 120, "height": 80})
        self.assertEqual(seen["templateSize"], {"width": 20, "height": 15})
        self.assertEqual(hit["matcher"], "external")
        self.assertTrue(hit["found"])
        self.assertEqual(hit["count"], 2)
        self.assertEqual(hit["score"], 0.8)
        self.assertEqual((hit["imageX"], hit["imageY"]), (60.0, 15.0))
        self.assertEqual((hit["screenX"], hit["screenY"]), (160.0, 215.0))
        self.assertEqual(hit["bbox"], {"x": 50.0, "y": 10.0, "width": 20.0, "height": 10.0})
        self.assertEqual(hit["screenBbox"], {"x": 150.0, "y": 210.0, "width": 20.0, "height": 10.0})
        self.assertEqual(hit["matches"][0]["tag"], "first")

        missing = self.rt.template.match(
            "blue-block", image=str(self.scene), matcher="external", occurrence=3)
        self.assertFalse(missing["found"])
        self.assertEqual(missing["count"], 2)
        self.assertIsNone(missing["score"])
        self.assertIsNone(missing["bbox"])

    def test_callback_validation_errors(self):
        def raising(_ctx):
            raise RuntimeError("boom")

        self.rt.template.register_matcher("raising", raising)
        with self.assertRaises(AfError) as cm:
            self.rt.template.match("blue-block", image=str(self.scene), matcher="raising")
        self.assertEqual(cm.exception.code, "CALLBACK_ERROR")
        self.assertIn("boom", cm.exception.message)

        self.rt.template.register_matcher("bad-shape", lambda _ctx: {"matches": [{"x": 1, "y": 2}]})
        with self.assertRaises(AfError) as cm:
            self.rt.template.match("blue-block", image=str(self.scene), matcher="bad-shape")
        self.assertEqual(cm.exception.code, "CALLBACK_ERROR")

        with self.assertRaises(AfError) as cm:
            self.rt.template.match("blue-block", image=str(self.scene), matcher="missing")
        self.assertEqual(cm.exception.code, "TARGET_NOT_FOUND")
        self.assertIn("missing", cm.exception.message)

    def test_custom_watch_observer(self):
        seen = {}

        def observer(ctx):
            seen.update(ctx)
            return {"found": True, "changed": False, "params": ctx["params"]}

        self.rt.watch.register_observer("file-check", observer)
        event = self.rt.watch.wait(
            "custom", observer="file-check", image=str(self.scene.resolve()),
            params={"threshold": 7}, mode="match", where=lambda value: value["found"],
            interval_ms=10, timeout_ms=1000,
        )
        self.assertEqual(event["kind"], "custom")
        self.assertEqual(seen["imagePath"], str(self.scene.resolve()))
        self.assertEqual(seen["params"], {"threshold": 7})
        self.assertEqual(event["value"]["params"], {"threshold": 7})

        self.rt.watch.register_observer("bad-observer", lambda _ctx: 42)
        with self.assertRaises(AfError) as cm:
            self.rt.watch.wait("custom", observer="bad-observer", image=str(self.scene),
                               where=lambda value: value["found"], interval_ms=10, timeout_ms=500)
        self.assertEqual(cm.exception.code, "CALLBACK_ERROR")
        with self.assertRaises(AfError) as cm:
            self.rt.watch.wait("custom", observer="missing", image=str(self.scene),
                               where=lambda value: value["found"], interval_ms=10, timeout_ms=500)
        self.assertEqual(cm.exception.code, "TARGET_NOT_FOUND")

    def test_cv2_template_matcher_when_available(self):
        try:
            import cv2
        except Exception as exc:  # optional user algorithm dependency
            self.skipTest(f"OpenCV not installed: {exc}")

        def cv2_matcher(ctx):
            image = cv2.imread(ctx["imagePath"], cv2.IMREAD_GRAYSCALE)
            template = cv2.imread(ctx["templatePath"], cv2.IMREAD_GRAYSCALE)
            result = cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED)
            _min_val, max_val, _min_loc, max_loc = cv2.minMaxLoc(result)
            return {
                "matches": [{
                    "x": max_loc[0], "y": max_loc[1],
                    "width": template.shape[1], "height": template.shape[0],
                    "score": float(max_val),
                }],
                "found": bool(max_val >= ctx["threshold"]),
            }

        self.rt.template.register_matcher("cv2_ncc", cv2_matcher)
        hit = self.rt.template.match("blue-block", image=str(self.scene), matcher="cv2_ncc",
                                    threshold=0.8, origin={"x": 1000, "y": 2000})
        self.assertTrue(hit["found"])
        self.assertAlmostEqual(hit["score"], 1.0, places=4)
        self.assertEqual((hit["imageX"], hit["imageY"]), (80.0, 52.5))
        self.assertEqual((hit["screenX"], hit["screenY"]), (1080.0, 2052.5))


if __name__ == "__main__":
    unittest.main()
