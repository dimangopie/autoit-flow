"""Read-only UI Automation queries against a real AutoIt test window."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from autoit_flow.config import detect_autoit_path
from autoit_flow.errors import AfError
from autoit_flow.runtime import Runtime

AUTOIT = detect_autoit_path()
WINDOW_TITLE = "AutoIt Flow UIA Test"

GUI_SCRIPT = r"""#include <GUIConstantsEx.au3>
#include <WindowsConstants.au3>
Opt("WinTitleMatchMode", 3)
Local $h = GUICreate("AutoIt Flow UIA Test", 440, 260)
GUICtrlCreateLabel("Name", 20, 20, 80, 20)
GUICtrlCreateInput("hello", 100, 20, 200, 24)
GUICtrlCreateButton("Save", 100, 60, 100, 28)
GUICtrlCreateCheckbox("Enable option", 100, 100, 140, 24)
GUICtrlSetState(-1, $GUI_CHECKED)
GUISetState(@SW_SHOW)
While 1
    Local $msg = GUIGetMsg()
    If $msg = $GUI_EVENT_CLOSE Then ExitLoop
WEnd
"""


def _walk(node, out):
    out.append(node)
    for child in node.get("children") or []:
        _walk(child, out)


@unittest.skipUnless(AUTOIT, "AutoIt3 is required for UIA integration tests")
class UiaQueryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.rt = Runtime(data_dir=self.root / "data", autoit_path=AUTOIT)
        self.gui_path = self.root / "uia_gui.au3"
        self.gui_path.write_text(GUI_SCRIPT, encoding="ascii")
        self.proc = subprocess.Popen(
            [AUTOIT, str(self.gui_path)],
            cwd=str(self.root),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.rt.wait.for_(for_="window", title=WINDOW_TITLE, timeout_ms=15000)
        self.window = self.rt.windows.info(title=WINDOW_TITLE)

    def tearDown(self):
        self.rt.close()
        try:
            self.proc.terminate()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()
        self._tmp.cleanup()

    def test_query_exposes_window_and_controls(self):
        result = self.rt.uia.query(
            hwnd=self.window["hwnd"], view="control", depth=6, max_nodes=500, timeout_ms=5000
        )
        self.assertEqual(result["view"], "control")
        self.assertEqual(result["hwnd"], self.window["hwnd"])
        self.assertFalse(result["timedOut"])
        root = result["root"]
        self.assertEqual(root["controlType"], "Window")
        self.assertEqual(root["name"], WINDOW_TITLE)
        self.assertIn("localizedControlType", root)
        self.assertGreaterEqual(root["width"], 400)
        nodes = []
        _walk(root, nodes)
        buttons = [n for n in nodes if n.get("name") == "Save" and n.get("controlType") == "Button"]
        self.assertTrue(buttons, f"Save button not found in {[n.get('name') for n in nodes]}")
        self.assertGreater(buttons[0]["width"], 0)
        edits = [n for n in nodes if n.get("value") == "hello" or n.get("name") == "hello"]
        self.assertTrue(edits, f"Edit with hello not found in {[(n.get('name'), n.get('value'), n.get('controlType')) for n in nodes]}")

    def test_depth_and_node_limits(self):
        shallow = self.rt.uia.query(hwnd=self.window["hwnd"], depth=0, max_nodes=100, timeout_ms=5000)
        self.assertEqual(shallow["nodeCount"], 1)
        self.assertNotIn("children", shallow["root"])
        limited = self.rt.uia.query(hwnd=self.window["hwnd"], depth=5, max_nodes=1, timeout_ms=5000)
        self.assertEqual(limited["nodeCount"], 1)
        self.assertTrue(limited["truncated"])

    def test_window_relative_capture_and_observe_rect(self):
        from PIL import Image

        hwnd = self.window["hwnd"]
        base = self.rt.screen.shot(hwnd=hwnd)
        self.assertGreater(base["width"], 100)
        relative = {"x": 20, "y": 15, "width": 120, "height": 80}
        rel = self.rt.screen.shot(hwnd=hwnd, rect=relative)
        self.assertEqual((rel["width"], rel["height"]), (120, 80))
        self.assertEqual((rel["x"], rel["y"]), (base["x"] + 20, base["y"] + 15))
        with Image.open(rel["path"]) as image:
            self.assertEqual(image.size, (120, 80))

        absolute = self.rt.observe(rect={"x": 30, "y": 40, "width": 90, "height": 70},
                                   with_screenshot=True)
        self.assertEqual(absolute["screenshot"]["x"], 30)
        self.assertEqual(absolute["screenshot"]["y"], 40)
        self.assertEqual((absolute["screenshot"]["width"], absolute["screenshot"]["height"]),
                         (90, 70))

        window_observe = self.rt.observe(hwnd=hwnd, rect=relative, with_screenshot=True)
        self.assertEqual(window_observe["window"]["hwnd"], hwnd)
        self.assertEqual((window_observe["screenshot"]["x"], window_observe["screenshot"]["y"]),
                         (base["x"] + 20, base["y"] + 15))
        self.assertEqual((window_observe["screenshot"]["width"],
                          window_observe["screenshot"]["height"]), (120, 80))

        with self.assertRaises(AfError) as cm:
            self.rt.screen.shot(hwnd=hwnd, monitor=1)
        self.assertEqual(cm.exception.code, "USAGE_ERROR")
        with self.assertRaises(AfError) as cm:
            self.rt.screen.shot(rect=relative, monitor=1)
        self.assertEqual(cm.exception.code, "USAGE_ERROR")

    def test_observe_with_uia_and_config(self):
        snapshot = self.rt.observe(hwnd=self.window["hwnd"], with_uia=True)
        self.assertIn("uia", snapshot)
        self.assertEqual(snapshot["uia"]["root"]["name"], WINDOW_TITLE)
        updated = self.rt.config.set({"observe": {"uia": {"maxDepth": 4}}})
        self.assertEqual(updated["observe"]["uia"]["maxDepth"], 4)
        with self.assertRaises(AfError) as cm:
            self.rt.config.set({"observe": {"uia": {"view": "bogus"}}})
        self.assertEqual(cm.exception.code, "CONFIG_ERROR")
        with self.assertRaises(AfError) as cm:
            self.rt.uia.query(hwnd=self.window["hwnd"], view="bogus")
        self.assertEqual(cm.exception.code, "USAGE_ERROR")


if __name__ == "__main__":
    unittest.main()
