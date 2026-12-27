"""Small robustness tests for handler fallbacks."""

from __future__ import annotations

import unittest

from autoit_flow import handlers
from autoit_flow.errors import AfError


class TimeoutContext:
    def __init__(self):
        self.warnings = []

    def exec(self, action, params, **kwargs):
        raise AfError("TIMEOUT", f"{action} timed out")

    def warn(self, message):
        self.warnings.append(message)

    def config(self):
        return {}


class UiaTimeoutTests(unittest.TestCase):
    def test_chromium_uia_timeout_returns_partial_result(self):
        ctx = TimeoutContext()
        window = {"hwnd": 123, "class": "Chrome_WidgetWin_1"}
        result = handlers._uia_query_window(ctx, window)
        self.assertTrue(result["timedOut"])
        self.assertTrue(result["truncated"])
        self.assertIsNone(result["root"])
        self.assertEqual(result["nodeCount"], 0)
        self.assertEqual(result["error"]["code"], "TIMEOUT")
        self.assertTrue(any("Chromium/Electron" in warning for warning in ctx.warnings))

    def test_non_chromium_uia_timeout_still_raises(self):
        ctx = TimeoutContext()
        with self.assertRaises(AfError) as cm:
            handlers._uia_query_window(ctx, {"hwnd": 123, "class": "Notepad"})
        self.assertEqual(cm.exception.code, "TIMEOUT")


if __name__ == "__main__":
    unittest.main()
