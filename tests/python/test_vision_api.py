"""Image observation primitives against a synthetic PNG (no AutoIt needed)."""

from __future__ import annotations

import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from autoit_flow.runtime import Runtime


def write_png(path: Path, width: int, height: int, pixel_fn) -> None:
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            raw.extend(pixel_fn(x, y))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw)))
    png += chunk(b"IEND", b"")
    path.write_bytes(png)


class VisionAPITests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.rt = Runtime(data_dir=self.root / "data")
        self.img = self.root / "scene.png"

        def pixel(x, y):
            if 10 <= x < 30 and 5 <= y < 25:
                return (255, 0, 0)
            if 40 <= x < 50 and 30 <= y < 40:
                return (0, 0, 255)
            return (255, 255, 255)

        write_png(self.img, 60, 50, pixel)

    def tearDown(self):
        self.rt.close()
        self._tmp.cleanup()

    def test_info_and_color_sample(self):
        info = self.rt.image.info(self.img)
        self.assertEqual(info["width"], 60)
        self.assertEqual(info["height"], 50)
        point = self.rt.image.sample(self.img, x=15, y=10)
        self.assertEqual(point["color"]["hex"], "#ff0000")
        self.assertEqual(point["color"]["rgb"], {"r": 255, "g": 0, "b": 0})
        center = self.rt.image.sample(self.img, x=45, y=35, mode="point")
        self.assertEqual(center["color"]["hex"], "#0000ff")
        average = self.rt.image.sample(self.img, rect={"x": 10, "y": 5, "width": 20, "height": 20}, mode="average")
        self.assertEqual(average["color"]["hex"], "#ff0000")
        with self.assertRaises(Exception):
            self.rt.image.sample(self.img, x=999, y=0)

    def test_color_find_occurrence_and_region_origin(self):
        found = self.rt.image.find(self.img, "#ff0000", tolerance=5)
        self.assertTrue(found["found"])
        self.assertEqual(found["bbox"]["width"], 20)
        self.assertEqual(found["bbox"]["height"], 20)
        self.assertEqual((found["x"], found["y"]), (19, 14))
        region = {"x": 10, "y": 5, "width": 40, "height": 40}
        second = self.rt.image.find(self.img, "#0000ff", occurrence=1, rect=region, origin={"x": 10, "y": 5})
        self.assertTrue(second["found"])
        self.assertEqual(second["imageX"], 44)
        self.assertEqual(second["imageY"], 34)
        self.assertEqual(second["screenX"], 54)
        self.assertEqual(second["screenY"], 39)
        missing = self.rt.image.find(self.img, "#00ff00")
        self.assertFalse(missing["found"])
        too_many = self.rt.image.find(self.img, "#0000ff", occurrence=9)
        self.assertFalse(too_many["found"])


if __name__ == "__main__":
    unittest.main()
