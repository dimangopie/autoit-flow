"""Template matching and OCR preprocessing coordinate tests (synthetic PNG)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from autoit_flow import ocr as ocr_module
from autoit_flow.runtime import Runtime


def write_png(path, width, height, pixel_fn):
    import struct
    import zlib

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


class TemplateAPITests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.rt = Runtime(data_dir=self.root / "data")
        self.scene = self.root / "scene.png"

        def pixel(x, y):
            if 20 <= x < 40 and 10 <= y < 25:
                return (220, 30, 40)
            if 70 <= x < 90 and 10 <= y < 25:
                return (220, 30, 40)
            return (250, 250, 250)

        write_png(self.scene, 120, 80, pixel)

    def tearDown(self):
        self.rt.close()
        self._tmp.cleanup()

    def test_capture_match_and_origin_mapping(self):
        captured = self.rt.template.capture(
            image=self.scene, rect={"x": 20, "y": 10, "width": 20, "height": 15}, name="red-block")
        self.assertTrue(Path(captured["path"]).exists())
        self.assertEqual(Path(captured["path"]).stem, "red-block")
        listed = self.rt.template.list()
        self.assertEqual([item["name"] for item in listed["templates"]], ["red-block"])

        found = self.rt.template.match("red-block", image=self.scene)
        self.assertTrue(found["found"])
        self.assertEqual(found["count"], 2)
        self.assertAlmostEqual(found["score"], 1.0, places=4)
        self.assertEqual(found["bbox"], {"x": 20, "y": 10, "width": 20, "height": 15})

        mapped = self.rt.template.match(
            "red-block", image=self.scene, rect={"x": 60, "y": 0, "width": 60, "height": 80},
            origin={"x": 100, "y": 200})
        self.assertTrue(mapped["found"])
        self.assertEqual((mapped["imageX"], mapped["imageY"]), (80.0, 17.5))
        self.assertEqual((mapped["screenX"], mapped["screenY"]), (180.0, 217.5))

        blank = self.root / "blank.png"
        write_png(blank, 60, 50, lambda _x, _y: (255, 255, 255))
        missing = self.rt.template.match("red-block", image=blank)
        self.assertFalse(missing["found"])

    def test_import_template_and_missing_template(self):
        source = self.root / "source.png"
        source.write_bytes(self.scene.read_bytes())
        imported = self.rt.template.import_template(source, name="imported")
        self.assertEqual(Path(imported["path"]).stem, "imported")
        self.assertIn("imported", imported["path"])
        with self.assertRaises(Exception) as cm:
            self.rt.template.match("does-not-exist", image=self.scene)
        self.assertEqual(getattr(cm.exception, "code", None), "TARGET_NOT_FOUND")


class OCRPreprocessTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.image = self.root / "source.png"
        write_png(self.image, 100, 50, lambda x, y: (255, 255, 255) if x < 50 else (10, 20, 30))

    def tearDown(self):
        self._tmp.cleanup()

    def test_preprocess_and_map_coordinates_back_to_original(self):
        calls = {}

        def fake_ocr(path):
            from PIL import Image

            with Image.open(path) as im:
                calls["size"] = im.size
                calls["mode"] = im.mode
            return {
                "lang": "zh-Hans-CN",
                "width": 80,
                "height": 40,
                "lines": [{
                    "text": "文本",
                    "words": [
                        {"text": "文", "x": 10, "y": 4, "width": 10, "height": 8},
                        {"text": "本", "x": 20, "y": 4, "width": 10, "height": 8},
                    ],
                }],
            }

        with mock.patch.object(ocr_module, "_run_rapidocr", side_effect=fake_ocr):
            result = ocr_module.read_image_text(
                str(self.image), "zh-Hans-CN", rect={"x": 20, "y": 10, "width": 40, "height": 20},
                scale=2, grayscale=True, contrast=1.2, sharpen=True, threshold=128)

        self.assertEqual(calls["size"], (80, 40))
        self.assertEqual(calls["mode"], "L")
        self.assertEqual(result["width"], 100)
        self.assertEqual(result["height"], 50)
        self.assertEqual(result["backend"], "rapidocr")
        self.assertEqual(result["preprocess"]["rect"], {"x": 20, "y": 10, "width": 40, "height": 20})
        self.assertEqual(result["preprocess"]["scale"], 2.0)
        word = result["lines"][0]["words"][0]
        self.assertEqual((word["x"], word["y"], word["width"], word["height"]), (25.0, 12.0, 5.0, 4.0))
        self.assertEqual(result["boxes"][0]["x"], 25.0)
        self.assertEqual(result["text"], "文本")

    def test_ocr_find_occurrence_and_screen_origin(self):
        def fake_ocr(path):
            return {
                "lang": "en-US",
                "width": 100,
                "height": 50,
                "lines": [{
                    "text": "Start Start",
                    "words": [
                        {"text": "Start", "x": 10, "y": 10, "width": 30, "height": 10},
                        {"text": "Start", "x": 50, "y": 10, "width": 30, "height": 10},
                    ],
                }],
            }

        with mock.patch.object(ocr_module, "_run_rapidocr", side_effect=fake_ocr):
            first = ocr_module.read_image_text(str(self.image), "en-US")
            from autoit_flow.ocr import find_ocr_matches
            matches = find_ocr_matches(first, "Start")
            self.assertEqual(len(matches), 2)
            self.assertEqual((matches[0]["centerX"], matches[0]["centerY"]), (25.0, 15.0))
            self.assertEqual((matches[1]["centerX"], matches[1]["centerY"]), (65.0, 15.0))

            rt = Runtime(data_dir=self.root / "data")
            try:
                hit = rt.ocr.find("start", image=str(self.image), lang="en-US", occurrence=2,
                                  origin={"x": 1000, "y": 2000})
            finally:
                rt.close()
        self.assertTrue(hit["found"])
        self.assertEqual(hit["total"], 2)
        self.assertEqual((hit["screenX"], hit["screenY"]), (1065.0, 2015.0))
        self.assertEqual(hit["matches"][0]["text"], "Start Start")
        self.assertEqual(hit["matches"][0]["bbox"]["x"], 10)
        self.assertEqual((hit["matches"][1]["screenX"], hit["matches"][1]["screenY"]),
                         (1065.0, 2015.0))
        self.assertEqual(hit["matches"][1]["origin"], {"x": 1000.0, "y": 2000.0})

    def test_windows_backend_is_rejected(self):
        with self.assertRaises(Exception) as cm:
            ocr_module.read_image_text(str(self.image), backend="windows")
        self.assertEqual(getattr(cm.exception, "code", None), "USAGE_ERROR")


if __name__ == "__main__":
    unittest.main()
