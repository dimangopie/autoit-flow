"""Window activation return and error handling tests."""

from __future__ import annotations

import unittest
from unittest import mock

from autoit_flow import handlers
from autoit_flow.errors import AfError


WINDOW_BEFORE = {
    "hwnd": 101,
    "title": "Sample App",
    "active": False,
    "minimized": True,
}
WINDOW_AFTER = {
    "hwnd": 101,
    "title": "Sample App",
    "active": True,
    "minimized": False,
}


class FakeContext:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def exec(self, action, params):
        self.calls.append((action, params))
        if self.error is not None:
            raise self.error
        return self.response


class WindowActivateTests(unittest.TestCase):
    def test_activate_returns_refreshed_active_window(self):
        ctx = FakeContext(response=WINDOW_AFTER)
        with mock.patch.object(handlers, "resolve_window", return_value=WINDOW_BEFORE):
            result = handlers.window_activate({"hwnd": 101}, ctx)
        self.assertEqual(ctx.calls, [("window.activate", {"hwnd": 101})])
        self.assertIs(result["active"], True)
        self.assertIs(result["window"]["active"], True)
        self.assertIs(result["window"]["minimized"], False)

    def test_activate_error_has_state_hint(self):
        ctx = FakeContext(error=AfError("EXECUTOR_ERROR", "could not activate"))
        with mock.patch.object(handlers, "resolve_window", return_value=WINDOW_BEFORE):
            with self.assertRaises(AfError) as cm:
                handlers.window_activate({"hwnd": 101}, ctx)
        self.assertEqual(cm.exception.code, "EXECUTOR_ERROR")
        self.assertIn("saved settings", cm.exception.hint or "")
        self.assertIn("foreground hwnd of 0", cm.exception.hint or "")


if __name__ == "__main__":
    unittest.main()
