"""Flow execution tests against a Runtime with fake actions (no AutoIt needed)."""

from __future__ import annotations

import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from autoit_flow.errors import AfError
from autoit_flow.runtime import Runtime


def make_pack(root: Path, flow_id: str, manifest: dict, flow_yaml: str) -> Path:
    directory = root / flow_id
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    (directory / "flow.yaml").write_text(flow_yaml, encoding="utf-8")
    return directory


class FlowEngineTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.rt = Runtime(data_dir=self.root / "data")
        self.calls = []

        def echo(args, ctx):
            self.calls.append(("echo", args))
            return {"echo": args.get("value"), "nested": {"hwnd": 4242},
                    "path": "C:\\out.png", "zero": 0}

        def flaky(args, ctx):
            self.calls.append(("flaky", args))
            if len([c for c in self.calls if c[0] == "flaky"]) < 2:
                raise AfError("EXECUTOR_ERROR", "temporary failure")
            return {"ok": True}

        def always_fail(args, ctx):
            raise AfError("EXECUTOR_ERROR", "nope")

        self.rt._handlers["test.echo"] = echo
        self.rt._handlers["test.flaky"] = flaky
        self.rt._handlers["test.fail"] = always_fail

    def tearDown(self):
        self.rt.close()
        self._tmp.cleanup()

    def _save(self, flow_id: str, manifest: dict, yaml: str) -> dict:
        pack = make_pack(self.root / "src", flow_id, manifest, yaml)
        return self.rt.flows.save(pack)

    def test_save_run_outputs_save_mapping_and_dry_run(self):
        manifest = {"schemaVersion": 1, "id": "demo", "name": "Demo", "version": "1.0.0",
                    "status": "active", "inputs": [{"name": "value", "type": "string", "required": True}]}
        yaml = "\n".join([
            "steps:", "  - id: s1", "    action: test.echo", "    with:",
            '      value: "{{ inputs.value }}"', "    save:",
            "      hwnd: nested.hwnd", "      path: path",
            "    expect:", "      zero: 0", "  - id: s2", "    action: test.echo", "    with:",
            '      value: "{{ steps.s1.hwnd }}-{{ inputs.value }}"',
            "outputs:", '  answer: "{{ steps.s2.echo }}"', '  shot: "{{ steps.s1.path }}"', ""])
        saved = self._save("demo", manifest, yaml)
        self.assertEqual(saved["flowId"], "demo")
        dry = self.rt.flow.dry_run("demo", {"value": "hi"})
        self.assertTrue(dry["dryRun"])
        self.assertEqual(len(dry["steps"]), 2)
        self.assertEqual(self.calls, [])
        res = self.rt.flow.run("demo", {"value": "hi"})
        self.assertTrue(res["ok"])
        self.assertEqual(res["outputs"], {"answer": "4242-hi", "shot": "C:\\out.png"})
        self.assertEqual(self.calls[1][1]["value"], "4242-hi")
        self.assertEqual(self.rt.flow.run("demo", value="yo")["outputs"]["answer"], "4242-yo")
        self.assertIn("traceId", self.rt.traces.recent()["traces"][0])

    def test_retry_when_expect_and_on_error(self):
        manifest = {"schemaVersion": 1, "id": "retry", "name": "Retry", "version": "1.0.0", "status": "active"}
        yaml = "\n".join([
            "steps:", "  - id: skip", "    action: test.echo", '    when: "false"', "    with: {}",
            "  - id: flaky", "    action: test.flaky", "    retry:", "      attempts: 2", "      delayMs: 1",
            "    expect:", "      ok: true", "  - id: bad", "    action: test.fail", "    onError: continue",
            "outputs:", '  flaky: "{{ steps.flaky.ok }}"', "",])
        self._save("retry", manifest, yaml)
        res = self.rt.flow.run("retry")
        self.assertTrue(res["steps"][0]["skipped"])
        self.assertEqual(res["steps"][1]["attempts"], 2)
        self.assertFalse(res["steps"][2]["ok"])
        self.assertEqual(res["outputs"], {"flaky": True})
        self.assertEqual(len([c for c in self.calls if c[0] == "flaky"]), 2)
        self._save("expect-fail", {**manifest, "id": "expect-fail"},
                   "steps:\n  - id: s1\n    action: test.echo\n    expect:\n      echo: wrong\n    with: {}\n")
        with self.assertRaises(AfError) as cm:
            self.rt.flow.run("expect-fail")
        self.assertEqual(cm.exception.code, "EXECUTOR_ERROR")

    def test_flow_call_and_cycle_detection(self):
        self._save("child", {"schemaVersion": 1, "id": "child", "name": "Child", "version": "1.0.0", "status": "active",
                             "inputs": [{"name": "x", "type": "number", "required": True}]},
                   "steps:\n  - id: s1\n    action: test.echo\n    with:\n      value: \"{{ inputs.x }}\"\n"
                   "outputs:\n  out: \"{{ steps.s1.echo }}\"\n")
        self._save("parent", {"schemaVersion": 1, "id": "parent", "name": "Parent", "version": "1.0.0", "status": "active"},
                   "steps:\n  - id: c1\n    action: flow.call\n    with:\n      flowId: child\n      inputs:\n        x: 9\n"
                   "outputs:\n  got: \"{{ steps.c1.outputs.out }}\"\n")
        res = self.rt.flow.run("parent")
        self.assertEqual(res["outputs"], {"got": 9})
        self._save("selfcall", {"schemaVersion": 1, "id": "selfcall", "name": "Self", "version": "1.0.0", "status": "draft"},
                   "steps:\n  - id: c1\n    action: flow.call\n    with:\n      flowId: selfcall\n")
        with self.assertRaises(AfError) as cm:
            self.rt.flow.run("selfcall")
        self.assertIn("cycle", cm.exception.message.lower())

    def test_export_import_and_safety(self):
        self._save("packflow", {"schemaVersion": 1, "id": "packflow", "name": "Pack", "version": "1.0.0", "status": "active"},
                   "steps:\n  - id: s1\n    action: test.echo\n    with:\n      value: v\n")
        exported = self.rt.flow.export("packflow")
        self.assertTrue(Path(exported["path"]).exists())
        self.rt.flow.delete("packflow")
        imported = self.rt.flow.import_pack(exported["path"])
        self.assertEqual(imported["flowId"], "packflow")
        self.assertEqual(self.rt.flow.run("packflow")["steps"][0]["ok"], True)
        malicious = self.root / "evil.flowpack"
        with zipfile.ZipFile(malicious, "w") as z:
            z.writestr("manifest.json", json.dumps({"schemaVersion": 1, "id": "evil", "name": "Evil", "version": "1", "status": "active"}))
            z.writestr("flow.yaml", "steps:\n  - id: s1\n    action: test.echo\n    with: {}\n")
            z.writestr("../escape.txt", "x")
        with self.assertRaises(AfError) as cm:
            self.rt.flow.import_pack(malicious)
        self.assertEqual(cm.exception.code, "FLOW_INVALID")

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


if __name__ == "__main__":
    unittest.main()
