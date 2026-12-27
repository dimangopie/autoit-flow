"""ImgL-style layout analysis, observe snapshot and element-click tests (no AutoIt needed)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

from autoit_flow import handlers
from autoit_flow.errors import AfError
from autoit_flow.layout import analyze_layout, find_layout_elements
from autoit_flow.runtime import Runtime


def _ocr_line(text: str, x: int, y: int, width: int, height: int, confidence: float = 0.98) -> dict:
    return {
        "text": text,
        "confidence": confidence,
        "words": [{"text": text, "x": x, "y": y, "width": width, "height": height}],
    }


class LayoutSceneTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.image_path = self.root / "scene.png"
        image = Image.new("RGB", (900, 500), (245, 245, 245))
        draw = ImageDraw.Draw(image)
        draw.rectangle([40, 40, 860, 460], fill=(255, 255, 255), outline=(160, 160, 160))
        # bordered text input
        draw.rectangle([100, 120, 500, 164], fill=(255, 255, 255), outline=(110, 110, 110))
        # filled button
        draw.rectangle([600, 120, 720, 164], fill=(40, 120, 220), outline=(30, 90, 180))
        image.save(self.image_path)
        self.ocr_result = {
            "width": 900,
            "height": 500,
            "lines": [
                _ocr_line("用户名", 40, 130, 50, 24),
                _ocr_line("请输入用户名", 110, 128, 120, 20),
                _ocr_line("确定", 630, 130, 40, 20),
                _ocr_line("说明文字内容", 100, 260, 220, 22),
            ],
        }

    def tearDown(self):
        self._tmp.cleanup()

    def test_scene_roles_labels_ids_and_origin(self):
        scene = analyze_layout(
            str(self.image_path),
            ocr_result=self.ocr_result,
            origin={"x": 100, "y": 200},
            id_prefix="t1:",
        )
        self.assertEqual((scene["width"], scene["height"]), (900, 500))
        self.assertEqual(scene["origin"], {"x": 100.0, "y": 200.0})
        self.assertTrue(scene["windows"])
        self.assertIn("win-0", [window["id"] for window in scene["windows"]])
        self.assertIn("elements", scene)

        elements = scene["elements"]
        by_role = {}
        for element in elements:
            by_role.setdefault(element["type"], []).append(element)
        self.assertTrue(all(element["id"].startswith("t1:") for element in elements))

        inputs = by_role.get("input", [])
        self.assertEqual(len(inputs), 1)
        self.assertEqual(inputs[0]["text"], "请输入用户名")
        self.assertEqual(inputs[0]["label"], "用户名")
        self.assertTrue(inputs[0]["clickable"])

        buttons = by_role.get("button", [])
        self.assertEqual([button["text"] for button in buttons], ["确定"])
        self.assertTrue(buttons[0]["clickable"])

        labels = by_role.get("label", [])
        self.assertIn("用户名", [label["text"] for label in labels])
        self.assertTrue(all(not label["clickable"] for label in labels))

        # screen coordinates are origin + image coordinates, x/y alias screen coords
        element = inputs[0]
        self.assertEqual(element["screenX"], element["imageX"] + 100)
        self.assertEqual(element["screenY"], element["imageY"] + 200)
        self.assertEqual((element["x"], element["y"]), (element["screenX"], element["screenY"]))
        self.assertEqual(element["screenBbox"]["x"], element["bbox"]["x"] + 100)

        # without an origin the aliases fall back to image coordinates
        image_only = analyze_layout(str(self.image_path), ocr_result=self.ocr_result)
        for item in image_only["elements"]:
            self.assertNotIn("screenX", item)
            self.assertEqual((item["x"], item["y"]), (item["imageX"], item["imageY"]))
            self.assertNotIn("origin", image_only)

    def test_geometry_detects_controls_without_ocr_text(self):
        empty_ocr = {"width": 900, "height": 500, "lines": []}
        with_inputs = analyze_layout(str(self.image_path), ocr_result=empty_ocr)
        self.assertGreaterEqual(with_inputs["metadata"]["roleCounts"].get("input", 0), 1)
        self.assertTrue(any(element["clickable"] for element in with_inputs["elements"]))
        # Without input detection the filled rectangle is reported as a button instead.
        buttons_only = analyze_layout(str(self.image_path), ocr_result=empty_ocr, detect_inputs=False)
        self.assertGreaterEqual(buttons_only["metadata"]["roleCounts"].get("button", 0), 1)

    def test_find_filters_and_normalization(self):
        scene = analyze_layout(str(self.image_path), ocr_result=self.ocr_result)
        elements = scene["elements"]

        hit = find_layout_elements(elements, text="确 定", type="button")
        self.assertEqual(len(hit), 1)
        self.assertEqual(hit[0]["text"], "确定")

        self.assertEqual(len(find_layout_elements(elements, type="input")), 1)
        self.assertEqual(find_layout_elements(elements, text="不会出现"), [])
        self.assertEqual(len(find_layout_elements(elements, type="button", clickable=True)), 1)
        self.assertEqual(find_layout_elements(elements, type="button", clickable=False), [])
        self.assertEqual(len(find_layout_elements(elements, text="确定", regex=True)), 1)
        self.assertEqual(len(find_layout_elements(elements, text="确定", case_sensitive=True)), 1)
        region = {"x": 590, "y": 100, "width": 160, "height": 90}
        self.assertEqual(len(find_layout_elements(elements, type="button", within=region)), 1)
        self.assertEqual(find_layout_elements(elements, type="button",
                                             within={"x": 0, "y": 0, "width": 50, "height": 50}), [])
        with self.assertRaises(AfError):
            find_layout_elements(elements, type="notARole")


class FakeContext:
    """Minimal handler context that serves a real image for screen.capture."""

    def __init__(self, runtime: Runtime, image_path: Path):
        self.runtime = runtime
        self.trace_id = "observe-layout-test"
        self.image_path = image_path
        self.calls: list[tuple[str, dict]] = []
        self.warnings: list[str] = []

    def exec(self, action: str, params: dict, **_kwargs):
        self.calls.append((action, dict(params)))
        if action == "window.list":
            return {"windows": []}
        if action == "screen.capture":
            return {"path": str(self.image_path), "x": 50, "y": 60, "width": 900, "height": 500}
        if action == "input.click":
            return {"x": params["x"], "y": params["y"]}
        return {}

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def config(self):
        return self.runtime.config.get()


class LayoutRuntimeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.rt = Runtime(data_dir=self.root / "data")
        self.image_path = self.root / "scene.png"
        image = Image.new("RGB", (900, 500), (245, 245, 245))
        draw = ImageDraw.Draw(image)
        draw.rectangle([40, 40, 860, 460], fill=(255, 255, 255), outline=(160, 160, 160))
        draw.rectangle([100, 120, 500, 164], fill=(255, 255, 255), outline=(110, 110, 110))
        draw.rectangle([600, 120, 720, 164], fill=(40, 120, 220), outline=(30, 90, 180))
        image.save(self.image_path)
        self.ocr_result = {
            "width": 900,
            "height": 500,
            "lines": [
                _ocr_line("用户名", 40, 130, 50, 24),
                _ocr_line("请输入用户名", 110, 128, 120, 20),
                _ocr_line("确定", 630, 130, 40, 20),
            ],
        }

    def tearDown(self):
        self.rt.close()
        self._tmp.cleanup()

    def test_layout_api_analyze_and_find(self):
        with mock.patch("autoit_flow.layout.read_image_text", return_value=self.ocr_result):
            scene = self.rt.layout.analyze(str(self.image_path), origin={"x": 10, "y": 20})
            self.assertEqual(len(scene["id"]), 8)
            self.assertTrue(scene["elements"])
            for element in scene["elements"]:
                self.assertTrue(element["id"].startswith(f"{scene['id']}:"))
            found = self.rt.layout.find(scene=scene, text="确定", type="button")
            self.assertTrue(found["found"])
            self.assertEqual(found["text"], "确定")
            self.assertEqual(found["screenX"], found["imageX"] + 10)
            self.assertEqual(found["sceneId"], scene["id"])
            # a fresh live analysis with a scene-local find still resolves the element
            fresh = self.rt.layout.find(text="确定", type="button", image=str(self.image_path),
                                        origin={"x": 5, "y": 6})
            self.assertTrue(fresh["found"])
            self.assertEqual(fresh["screenY"], fresh["imageY"] + 6)
            self.assertIsNotNone(fresh["id"])
            # replaying ids registered by the handler works through the runtime registry
            self.assertIsNotNone(self.rt._resolve_element(fresh["id"]))

    def test_observe_with_ocr_and_layout_and_click_by_element(self):
        ctx = FakeContext(self.rt, self.image_path)
        with mock.patch.object(handlers, "read_image_text", return_value=self.ocr_result):
            snapshot = handlers.observe(
                {"withOcr": True, "withLayout": True, "rect": {"x": 50, "y": 60, "width": 900, "height": 500}},
                ctx,
            )
        self.assertEqual(snapshot["snapshotId"], ctx.trace_id)
        self.assertEqual(snapshot["ocr"]["lines"][0]["text"], "用户名")
        self.assertIn("layout", snapshot)
        elements = snapshot["elements"]
        self.assertEqual(snapshot["layout"]["elements"], elements)
        self.assertTrue(all(element["id"].startswith(f"{ctx.trace_id[:8]}:") for element in elements))
        button = next(element for element in elements if element["type"] == "button")
        self.assertEqual((button["screenX"], button["screenY"]), (button["imageX"] + 50,
                                                                  button["imageY"] + 60))

        # click by element id resolves through the runtime registry
        result = handlers.input_click({"elementId": button["id"]}, ctx)
        self.assertEqual(result["elementId"], button["id"])
        action, params = ctx.calls[-1]
        self.assertEqual(action, "input.click")
        self.assertEqual((params["x"], params["y"]), (button["screenX"], button["screenY"]))

        # click by element dict uses its screen coordinates
        handlers.input_click({"element": button}, ctx)
        _, params = ctx.calls[-1]
        self.assertEqual((params["x"], params["y"]), (button["screenX"], button["screenY"]))

    def test_click_by_element_errors(self):
        ctx = FakeContext(self.rt, self.image_path)
        with self.assertRaises(AfError) as cm:
            handlers.input_click({"elementId": "missing:button-9"}, ctx)
        self.assertEqual(cm.exception.code, "TARGET_NOT_FOUND")

        image_only = analyze_layout(str(self.image_path), ocr_result=self.ocr_result)
        element = next(item for item in image_only["elements"] if item["type"] == "button")
        with self.assertRaises(AfError) as cm:
            handlers.input_click({"element": element}, ctx)
        self.assertEqual(cm.exception.code, "USAGE_ERROR")
        self.assertNotIn("screenX", element)

    def test_runtime_click_forwards_element_arguments(self):
        with mock.patch.object(self.rt, "call", return_value={"ok": True}) as call:
            self.rt.input.click(element_id="abc:button-1")
            action, args = call.call_args.args
            self.assertEqual(action, "input.click")
            self.assertEqual(args["elementId"], "abc:button-1")

            element = {"id": "abc:button-2", "screenX": 5, "screenY": 6}
            self.rt.input.click(element=element)
            action, args = call.call_args.args
            self.assertEqual(action, "input.click")
            self.assertEqual(args["element"], element)


if __name__ == "__main__":
    unittest.main()
