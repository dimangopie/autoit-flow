"""Runtime surface tests: configuration, traces, and absence of a flow engine."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from autoit_flow.errors import AfError
from autoit_flow.runtime import Runtime


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.rt = Runtime(data_dir=self.root / "data")

    def tearDown(self):
        self.rt.close()
        self._tmp.cleanup()

    def test_config_and_traces_api(self):
        cfg = self.rt.config.get()
        self.assertEqual(cfg["defaultTimeoutMs"], 10000)
        updated = self.rt.config.set({"defaultTimeoutMs": 5000})
        self.assertEqual(updated["defaultTimeoutMs"], 5000)
        updated = self.rt.config.allow_l2("notepad.exe")
        self.assertIn("notepad.exe", updated["permissions"]["l2Allowlist"])
        with self.assertRaises(AfError) as cm:
            self.rt.config.set({"bogus": 1})
        self.assertEqual(cm.exception.code, "CONFIG_ERROR")
        self.assertTrue(self.rt.ping()["pong"])
        recent = self.rt.traces.recent()
        trace_id = recent["traces"][0]["traceId"]
        shown = self.rt.traces.show(trace_id)
        self.assertGreaterEqual(shown["count"], 1)

    def test_no_flow_api_or_action(self):
        self.assertFalse(hasattr(self.rt, "flows"))
        self.assertFalse(hasattr(self.rt, "flow"))
        actions = self.rt.action_names()
        self.assertFalse(any(name.startswith("flow.") for name in actions))
        self.assertNotIn("flowsDir", self.rt.paths)
        self.assertFalse((self.rt.paths["dataDir"] / "flows").exists())


if __name__ == "__main__":
    unittest.main()
