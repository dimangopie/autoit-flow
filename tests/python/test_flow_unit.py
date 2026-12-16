"""Unit tests for flow templates, inputs, validation and packs (no AutoIt needed)."""

from __future__ import annotations

import json
import unittest

from autoit_flow.errors import AfError
from autoit_flow.flows import (
    check_call_inputs,
    coerce_input_value,
    contains_template,
    get_by_path,
    is_valid_flow_id,
    resolve_flow_inputs,
    resolve_templates,
    validate_pack_texts,
    wrap_bare_refs,
)

ACTIONS = ["window.list", "window.info", "wait.for", "screen.shot"]
INPUTS = {
    "count": 42, "flag": False, "name": "Ada", "obj": {"a": 1, "b": [2, 3]},
    "nothing": None, "ratio": 0.5,
}
TCTX = {
    "inputs": INPUTS,
    "steps": {"s1": {"path": "C:\\shots\\a.png", "nested": {"hwnd": 123},
                     "items": [{"id": "x"}, {"id": "y"}], "zero": 0}},
}


class FlowUnitTests(unittest.TestCase):
    def assert_af_error(self, fn, code: str, includes: list[str] | None = None) -> AfError:
        with self.assertRaises(AfError) as cm:
            fn()
        err = cm.exception
        self.assertEqual(err.code, code, str(err))
        for part in includes or []:
            self.assertIn(part, err.message)
        return err

    def test_whole_string_template_preserves_types(self):
        out = resolve_templates({"n": "{{ inputs.count }}", "flag": "{{ inputs.flag }}",
                                 "zero": "{{ steps.s1.zero }}", "o": "{{ inputs.obj }}",
                                 "z": "{{ inputs.nothing }}"}, TCTX)
        self.assertEqual(out["n"], 42)
        self.assertIs(type(out["n"]), int)
        self.assertIs(out["flag"], False)
        self.assertEqual(out["zero"], 0)
        self.assertEqual(out["o"], {"a": 1, "b": [2, 3]})
        self.assertIsNone(out["z"])
        self.assertEqual(resolve_templates("  {{ inputs.ratio }}  ", TCTX), 0.5)

    def test_embedded_templates_stringify(self):
        out = resolve_templates({"a": "hello {{ inputs.name }} #{{ inputs.count }}",
                                 "b": "flag={{ inputs.flag }}",
                                 "c": "obj={{ inputs.obj }}",
                                 "d": "{{ inputs.name }}/{{ inputs.name }}"}, TCTX)
        self.assertEqual(out["a"], "hello Ada #42")
        self.assertEqual(out["b"], "flag=false")
        self.assertEqual(out["c"], 'obj={"a": 1, "b": [2, 3]}')
        self.assertEqual(out["d"], "Ada/Ada")

    def test_recursive_resolution_and_step_indexes(self):
        out = resolve_templates({
            "nested": {"n": "{{ inputs.count }}", "arr": ["{{ inputs.count }}", "v={{ inputs.name }}", 5, None, True]},
            "list": [{"deep": ["{{ steps.s1.nested.hwnd }}", "{{ inputs.obj }}"]}],
            "item": "{{ steps.s1.items.1.id }}",
        }, TCTX)
        self.assertEqual(out["nested"], {"n": 42, "arr": [42, "v=Ada", 5, None, True]})
        self.assertEqual(out["list"], [{"deep": [123, {"a": 1, "b": [2, 3]}]}])
        self.assertEqual(out["item"], "y")

    def test_get_by_path_and_bare_refs(self):
        data = {"window": {"hwnd": 7}, "items": [{"id": "a"}], "zero": 0, "n": None}
        self.assertEqual(get_by_path(data, "window.hwnd"), (True, 7))
        self.assertEqual(get_by_path(data, "items.0.id"), (True, "a"))
        self.assertEqual(get_by_path(data, "zero"), (True, 0))
        self.assertEqual(get_by_path(data, "n"), (True, None))
        self.assertFalse(get_by_path(data, "missing")[0])
        self.assertFalse(get_by_path(data, "items.5.id")[0])
        self.assertEqual(wrap_bare_refs({"a": "steps.s1.path", "b": "literal", "c": ["inputs.x", 3]}),
                         {"a": "{{ steps.s1.path }}", "b": "literal", "c": ["{{ inputs.x }}", 3]})

    def test_template_errors_and_dry_run(self):
        err = self.assert_af_error(
            lambda: resolve_templates({"a": "{{ steps.s2.x }}"}, TCTX, path="steps.s3.with"),
            "FLOW_INVALID", ["steps.s3.with", "steps.s2.x"])
        self.assertEqual(err.details["expression"], "steps.s2.x")
        self.assertEqual(err.details["path"], "steps.s3.with.a")
        self.assert_af_error(lambda: resolve_templates("{{ inputs.nope }}", TCTX), "FLOW_INVALID", ["nope"])
        self.assert_af_error(lambda: resolve_templates("{{ inputs.name", TCTX), "FLOW_INVALID", ["Unclosed"])
        out = resolve_templates({"p": "{{ steps.s1.path }}", "n": "{{ inputs.count }}",
                                 "m": "x-{{ steps.s1.path }}-{{ inputs.count }}"},
                                {"inputs": INPUTS, "steps": {}}, dry_run=True, path="steps.s1.with")
        self.assertEqual(out, {"p": "{{ steps.s1.path }}", "n": 42,
                               "m": "x-{{ steps.s1.path }}-42"})
        self.assert_af_error(lambda: resolve_templates("{{ inputs.nope }}", {"inputs": INPUTS, "steps": {}},
                                                      dry_run=True, path="x"), "FLOW_INVALID", ["nope"])
        self.assertTrue(contains_template({"a": ["x", {"b": "{{ y }}"}]}))
        self.assertFalse(contains_template({"a": ["x", 1, None]}))

    def test_inputs_coercion_and_resolution(self):
        def d(name, itype, **extra):
            return {"name": name, "type": itype, **extra}
        self.assertEqual(coerce_input_value(d("count", "number"), " 2.5 ", "f"), 2.5)
        self.assertEqual(coerce_input_value(d("count", "number"), "5", "f"), 5)
        self.assertIs(coerce_input_value(d("flag", "boolean"), "false", "f"), False)
        self.assertEqual(coerce_input_value(d("obj", "json"), '{"a":1}', "f"), {"a": 1})
        err = self.assert_af_error(lambda: coerce_input_value(d("count", "number"), "abc", "demo"),
                                   "FLOW_INVALID", ["count", "demo"])
        self.assertEqual(err.details["input"], "count")
        self.assert_af_error(lambda: coerce_input_value(d("flag", "boolean"), "maybe", "demo"), "FLOW_INVALID")
        self.assert_af_error(lambda: coerce_input_value(d("label", "string"), 5, "demo"), "FLOW_INVALID")
        manifest = {"id": "f", "inputs": [d("count", "number", required=True),
                                          d("flag", "boolean", default=False),
                                          d("label", "string")]}
        res = resolve_flow_inputs(manifest, {"count": "7", "label": "hi"}, "f")
        self.assertEqual(res["inputs"], {"count": 7, "flag": False, "label": "hi"})
        err = self.assert_af_error(lambda: resolve_flow_inputs(manifest, {}, "f"), "FLOW_INVALID", ["required", "count"])
        self.assertEqual(err.details["missing"], ["count"])
        err = self.assert_af_error(lambda: resolve_flow_inputs(manifest, {"count": 1, "nope": "x"}, "f"),
                                   "FLOW_INVALID", ["unknown", "nope"])
        self.assertEqual(err.details["unknown"], ["nope"])
        res2 = resolve_flow_inputs(manifest, {"count": "3", "flag": "true"}, "f")
        self.assertEqual(res2["inputs"], {"count": 3, "flag": True})

    def test_check_call_inputs(self):
        manifest = {"id": "callee", "inputs": [{"name": "count", "type": "number", "required": True},
                                               {"name": "flag", "type": "boolean", "default": True}]}
        check_call_inputs(manifest, {"count": 3, "flag": "false"}, "caller", "s1")
        check_call_inputs(manifest, {"count": "{{ inputs.n }}"}, "caller", "s1")
        self.assert_af_error(lambda: check_call_inputs(manifest, {"count": "abc"}, "caller", "s1"), "FLOW_INVALID", ["count", "number"])
        self.assert_af_error(lambda: check_call_inputs(manifest, {"flag": True}, "caller", "s1"), "FLOW_INVALID", ["missing", "count"])
        self.assert_af_error(lambda: check_call_inputs(manifest, {"count": 1, "extra": 2}, "caller", "s1"), "FLOW_INVALID", ["extra"])

    def test_validate_bad_pack(self):
        manifest_text = json.dumps({"schemaVersion": 1, "id": "bad-flow", "name": "Bad flow",
                                    "version": "1.0.0", "status": "draft"})
        bad_yaml = "\n".join([
            "steps:", "  - id: s1", "    action: window.list", "    save:",
            '      okValue: "window.hwnd"', "  - id: s1", "    action: no.such.action",
            "  - id: s2", "    action: flow.call", "    with: {}", "  - id: s3",
            "    action: window.list", "    save:", '      bad: "a..b"',
            '  - id: "bad id!"', "    action: screen.shot", '    expect: "not-a-mapping"',
            "  - id: s4", "    action: wait.for", "    with:", "      for: file",
            '      path: "{{ inputs.missing }}"', "outputs:",
            '  "bad key": "{{ steps.s1.window }}"', ""])
        v = validate_pack_texts(manifest_text, bad_yaml, ACTIONS)
        self.assertFalse(v["valid"])
        paths = [e["path"] for e in v["errors"]]
        self.assertTrue(any(p == "flow.steps[1].id" for p in paths), v["errors"])
        self.assertTrue(any(p == "flow.steps[1].action" for p in paths))
        self.assertTrue(any(p == "flow.steps[2].with" for p in paths))
        self.assertTrue(any(p == "flow.steps[3].save.bad" for p in paths))
        self.assertTrue(any(p == "flow.steps[4].id" for p in paths))
        self.assertTrue(any(p == "flow.steps[4].expect" for p in paths))
        self.assertTrue(any(p == "flow.outputs" for p in paths))
        self.assertTrue(any("draft" in w["message"].lower() for w in v["warnings"]))

    def test_validate_good_pack_and_misc_errors(self):
        manifest_text = json.dumps({"schemaVersion": 1, "id": "good-flow", "name": "Good",
                                    "version": "1.0.0", "status": "active",
                                    "inputs": [{"name": "label", "type": "string", "required": False, "default": "x"}]})
        yaml = "\n".join(["steps:", "  - id: s1", "    action: window.list", "    with:",
                          "      visibleOnly: true", "    save:", "      count: windows",
                          "    retry:", "      attempts: 3", "      delayMs: 50",
                          "    expect:", "      ok: true", "    when: true", "    onError: continue",
                          "  - id: s2", "    action: screen.shot", "    with:",
                          '      note: "{{ inputs.label }}"', "outputs:",
                          '  first: "{{ steps.s1.count }}"', ""])
        v = validate_pack_texts(manifest_text, yaml, ACTIONS)
        self.assertTrue(v["valid"], v["errors"])
        self.assertEqual(len(v["flow"]["steps"]), 2)
        self.assertEqual(v["flow"]["steps"][0]["retry"]["attempts"], 3)
        self.assertFalse(any("never referenced" in w["message"] for w in v["warnings"]))
        unused = validate_pack_texts(manifest_text, "steps:\n  - id: s1\n    action: window.list\n    with: {}\n", ACTIONS)
        self.assertTrue(unused["valid"])
        self.assertTrue(any("never referenced" in w["message"] for w in unused["warnings"]))
        bad_manifest = json.dumps({"schemaVersion": 1, "id": "Bad Flow", "name": "x", "version": "1", "status": "draft"})
        self.assertFalse(validate_pack_texts(bad_manifest, "steps:\n  - id: s1\n    action: window.list\n    with: {}\n", ACTIONS)["valid"])
        self.assertFalse(validate_pack_texts("{not json", "steps:\n  - id: s1\n    action: window.list\n    with: {}\n", ACTIONS)["valid"])
        self.assertFalse(validate_pack_texts(manifest_text, "steps: [unclosed", ACTIONS)["valid"])
        self.assertFalse(validate_pack_texts(manifest_text, "steps: []\n", ACTIONS)["valid"])
        v5 = validate_pack_texts(manifest_text, yaml, ACTIONS, expected_id="other-id")
        self.assertTrue(any(e["path"] == "manifest.id" for e in v5["errors"]))
        for ok in ["desktop-check", "a", "flow_1", "Flow.v2", "x-9"]:
            self.assertTrue(is_valid_flow_id(ok), ok)
        for bad in ["", "..", "../x", "a/b", "a b", "CON", "nul", "trail.", "x" * 200, 123, None]:
            self.assertFalse(is_valid_flow_id(bad), repr(bad))


if __name__ == "__main__":
    unittest.main()

