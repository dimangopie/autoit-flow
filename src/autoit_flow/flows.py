"""Flow packs: validation, templates, execution, storage and .flowpack archives."""

from __future__ import annotations

import copy
import json
import math
import re
import shutil
import time
import zipfile
from pathlib import Path
from typing import Any

import yaml

from .errors import AfError
from .traces import summarize_trace_data

FLOW_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
STEP_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
INPUT_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
SAVE_NAME_RE = re.compile(r"^[A-Za-z0-9_$-]+$")
FIELD_PATH_RE = re.compile(r"^[A-Za-z0-9_$-]+(?:\.[A-Za-z0-9_$-]+)*$")
WINDOWS_RESERVED_RE = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$", re.IGNORECASE)
INPUT_TYPES = ("string", "number", "boolean", "json", "path")
FLOW_CALL_ACTION = "flow.call"
MAX_FLOW_DEPTH = 8
NON_RETRYABLE = {"USAGE_ERROR", "NEEDS_APPROVAL", "FLOW_INVALID", "FLOW_NOT_FOUND", "STOPPED",
                 "DAEMON_UNAVAILABLE", "CONFIG_ERROR"}


def is_valid_flow_id(value: Any) -> bool:
    return (isinstance(value, str) and bool(FLOW_ID_RE.fullmatch(value)) and ".." not in value
            and not value.endswith(".") and not WINDOWS_RESERVED_RE.fullmatch(value))


def _issue(path: str, message: str) -> dict[str, str]:
    return {"path": path, "message": message}


def _value_kind(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def input_value_matches_type(value: Any, input_type: str) -> bool:
    if input_type in ("string", "path"):
        return isinstance(value, str)
    if input_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    if input_type == "boolean":
        return isinstance(value, bool)
    return True


def parse_manifest_text(text: str) -> dict[str, Any]:
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    try:
        raw = json.loads(text.lstrip("\ufeff"))
    except Exception as exc:
        return {"valid": False, "errors": [_issue("manifest.json", f"Invalid JSON: {exc}")], "warnings": []}
    if not isinstance(raw, dict):
        return {"valid": False, "errors": [_issue("manifest", "manifest.json must be an object")], "warnings": []}
    if raw.get("schemaVersion") != 1:
        errors.append(_issue("manifest.schemaVersion", "schemaVersion must be 1"))
    flow_id = raw.get("id")
    if not is_valid_flow_id(flow_id):
        errors.append(_issue("manifest.id",
                             "Flow id must be 1-80 characters of letters, digits, '.', '_' or '-' and start with a letter or digit"))
    for key in ("name", "version"):
        if not isinstance(raw.get(key), str) or not raw.get(key):
            errors.append(_issue(f"manifest.{key}", f"{key} must be a non-empty string"))
    if raw.get("status") not in ("draft", "active"):
        errors.append(_issue("manifest.status", 'status must be "draft" or "active"'))
    if "description" in raw and not isinstance(raw["description"], str):
        errors.append(_issue("manifest.description", "description must be a string"))
    inputs = raw.get("inputs", [])
    if not isinstance(inputs, list):
        errors.append(_issue("manifest.inputs", "inputs must be an array"))
        inputs = []
    clean_inputs = []
    for i, item in enumerate(inputs):
        p = f"manifest.inputs[{i}]"
        if not isinstance(item, dict):
            errors.append(_issue(p, "input must be an object"))
            continue
        unknown = set(item) - {"name", "type", "required", "default", "description"}
        if unknown:
            errors.append(_issue(p, f"Unrecognized keys: {', '.join(sorted(unknown))}"))
        if not isinstance(item.get("name"), str) or not item.get("name"):
            errors.append(_issue(f"{p}.name", "name must be a non-empty string"))
        itype = item.get("type", "string")
        if itype not in INPUT_TYPES:
            errors.append(_issue(f"{p}.type", f"type must be one of {' | '.join(INPUT_TYPES)}"))
        if "required" in item and not isinstance(item["required"], bool):
            errors.append(_issue(f"{p}.required", "required must be a boolean"))
        if "description" in item and not isinstance(item["description"], str):
            errors.append(_issue(f"{p}.description", "description must be a string"))
        if "default" in item and itype in INPUT_TYPES and not input_value_matches_type(item["default"], itype):
            errors.append(_issue(f"{p}.default", f"Default value must be a {itype}"))
        clean_inputs.append({"name": item.get("name", ""), "type": itype,
                             **({"required": item["required"]} if "required" in item else {}),
                             **({"default": item["default"]} if "default" in item else {}),
                             **({"description": item["description"]} if "description" in item else {})})
    outputs = raw.get("outputs", [])
    if not isinstance(outputs, list):
        errors.append(_issue("manifest.outputs", "outputs must be an array"))
        outputs = []
    for i, item in enumerate(outputs):
        if not isinstance(item, dict):
            errors.append(_issue(f"manifest.outputs[{i}]", "output must be an object"))
            continue
        if not isinstance(item.get("name"), str) or not item.get("name"):
            errors.append(_issue(f"manifest.outputs[{i}].name", "name must be a non-empty string"))
    tags = raw.get("tags", [])
    if not isinstance(tags, list) or any(not isinstance(t, str) for t in tags):
        errors.append(_issue("manifest.tags", "tags must be an array of strings"))
        tags = []
    manifest = {
        "schemaVersion": 1, "id": flow_id, "name": raw.get("name"), "version": raw.get("version"),
        "status": raw.get("status"), "inputs": clean_inputs, "outputs": outputs, "tags": tags,
    }
    if isinstance(raw.get("description"), str):
        manifest["description"] = raw["description"]
    if isinstance(raw.get("permissions"), list):
        manifest["permissions"] = raw["permissions"]
    return {"valid": not errors, "errors": errors, "warnings": warnings, "manifest": manifest}


def parse_flow_text(text: str) -> dict[str, Any]:
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    try:
        raw = yaml.safe_load(text.lstrip("\ufeff"))
    except Exception as exc:
        return {"valid": False, "errors": [_issue("flow.yaml", f"Invalid YAML: {exc}")], "warnings": []}
    if raw is None:
        return {"valid": False, "errors": [_issue("flow.yaml", 'flow.yaml is empty; expected a mapping with a "steps" list')], "warnings": []}
    if not isinstance(raw, dict):
        return {"valid": False, "errors": [_issue("flow.yaml", f'flow.yaml must be a mapping with a "steps" list, got {_value_kind(raw)}')], "warnings": []}
    unknown_top = set(raw) - {"steps", "outputs"}
    if unknown_top:
        errors.append(_issue("flow", f"Unrecognized keys: {', '.join(sorted(unknown_top))}"))
    steps = raw.get("steps")
    if not isinstance(steps, list) or not steps:
        errors.append(_issue("flow.steps", "steps must be a non-empty array"))
        steps = []
    clean_steps = []
    for i, item in enumerate(steps):
        p = f"flow.steps[{i}]"
        if not isinstance(item, dict):
            errors.append(_issue(p, "step must be an object"))
            continue
        unknown = set(item) - {"id", "action", "with", "save", "when", "retry", "onError", "expect"}
        if unknown:
            errors.append(_issue(p, f"Unrecognized keys: {', '.join(sorted(unknown))}"))
        if not isinstance(item.get("id"), str) or not item.get("id"):
            errors.append(_issue(f"{p}.id", "id must be a non-empty string"))
        if not isinstance(item.get("action"), str) or not item.get("action"):
            errors.append(_issue(f"{p}.action", "action must be a non-empty string"))
        with_obj = item.get("with", {})
        if not isinstance(with_obj, dict):
            errors.append(_issue(f"{p}.with", "with must be an object"))
            with_obj = {}
        save = item.get("save")
        if save is not None and (not isinstance(save, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in save.items())):
            errors.append(_issue(f"{p}.save", "save must be a mapping of name to dotted field path"))
        if "when" in item and not isinstance(item["when"], (bool, str, int, float)):
            errors.append(_issue(f"{p}.when", "when must be a boolean, string or number"))
        retry = item.get("retry")
        if retry is not None:
            if not isinstance(retry, dict):
                errors.append(_issue(f"{p}.retry", "retry must be an object"))
            else:
                unknown = set(retry) - {"attempts", "delayMs"}
                if unknown:
                    errors.append(_issue(f"{p}.retry", f"Unrecognized keys: {', '.join(sorted(unknown))}"))
                attempts = retry.get("attempts")
                if not isinstance(attempts, int) or isinstance(attempts, bool) or not (1 <= attempts <= 100):
                    errors.append(_issue(f"{p}.retry.attempts", "attempts must be an integer between 1 and 100"))
                delay = retry.get("delayMs", 0)
                if not isinstance(delay, int) or isinstance(delay, bool) or not (0 <= delay <= 600000):
                    errors.append(_issue(f"{p}.retry.delayMs", "delayMs must be an integer between 0 and 600000"))
        if item.get("onError") not in (None, "fail", "continue"):
            errors.append(_issue(f"{p}.onError", 'onError must be "fail" or "continue"'))
        if "expect" in item and not isinstance(item["expect"], dict):
            errors.append(_issue(f"{p}.expect", "expect must be a mapping of field name to expected value"))
        clean = {"id": item.get("id"), "action": item.get("action"), "with": with_obj}
        if save is not None:
            clean["save"] = save
        if "when" in item:
            clean["when"] = item["when"]
        if isinstance(retry, dict):
            clean["retry"] = {"attempts": retry.get("attempts"), "delayMs": retry.get("delayMs", 0)}
        if "onError" in item:
            clean["onError"] = item["onError"]
        if "expect" in item:
            clean["expect"] = item["expect"]
        clean_steps.append(clean)
    outputs = raw.get("outputs")
    if outputs is not None and not isinstance(outputs, dict):
        errors.append(_issue("flow.outputs", "outputs must be a mapping"))
    flow = {"steps": clean_steps}
    if isinstance(outputs, dict):
        flow["outputs"] = outputs
    return {"valid": not errors, "errors": errors, "warnings": warnings, "flow": flow}


def check_semantics(manifest: dict[str, Any], flow: dict[str, Any], actions: list[str]) -> dict[str, Any]:
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    known = set(actions) | {FLOW_CALL_ACTION}
    input_names: set[str] = set()
    for i, item in enumerate(manifest.get("inputs", [])):
        p = f"manifest.inputs[{i}]"
        name = item.get("name", "")
        if not INPUT_NAME_RE.fullmatch(name):
            errors.append(_issue(f"{p}.name",
                                 f'Input name "{name}" must start with a letter or "_" and use only letters, digits, "_" or "-" (no dots)'))
        if name in input_names:
            errors.append(_issue(f"{p}.name", f'Duplicate input name "{name}"'))
        input_names.add(name)
        if "default" in item and not input_value_matches_type(item["default"], item.get("type", "string")):
            errors.append(_issue(f"{p}.default", f'Default value for input "{name}" must be a {item.get("type", "string")}'))
    output_names: set[str] = set()
    for i, item in enumerate(manifest.get("outputs", [])):
        name = item.get("name")
        if name in output_names:
            errors.append(_issue(f"manifest.outputs[{i}].name", f'Duplicate output name "{name}"'))
        output_names.add(name)
    step_ids: dict[str, int] = {}
    for i, step in enumerate(flow.get("steps", [])):
        sp = f"flow.steps[{i}]"
        sid = step.get("id", "")
        if sid in step_ids:
            errors.append(_issue(f"{sp}.id", f'Duplicate step id "{sid}" (also used by flow.steps[{step_ids[sid]}])'))
        else:
            step_ids[sid] = i
        if not STEP_ID_RE.fullmatch(sid):
            errors.append(_issue(f"{sp}.id",
                                 f'Step id "{sid}" must start with a letter or digit and use only letters, digits, "_" or "-" (no dots or spaces)'))
        action = step.get("action", "")
        if action not in known:
            errors.append(_issue(f"{sp}.action",
                                 f'Unknown action "{action}". Actions must be registered runtime command names or flow.call'))
        if action == FLOW_CALL_ACTION:
            with_obj = step.get("with") or {}
            if not any(k in with_obj for k in ("flowId", "flow", "id")):
                errors.append(_issue(f"{sp}.with", "flow.call steps require a target: with.flowId (or with.flow / with.id)"))
        for name, ref in (step.get("save") or {}).items():
            if not SAVE_NAME_RE.fullmatch(name):
                errors.append(_issue(f"{sp}.save", f'Save name "{name}" must use only letters, digits, "_", "$" or "-" (no dots)'))
            if not isinstance(ref, str) or not FIELD_PATH_RE.fullmatch(ref):
                errors.append(_issue(f"{sp}.save.{name}", f'Save path "{ref}" must be a dotted field path such as "path" or "window.hwnd"'))
        if "expect" in step and not isinstance(step["expect"], dict):
            errors.append(_issue(f"{sp}.expect",
                                 f'expect must be a mapping of field name to expected value (got {_value_kind(step["expect"])})'))
    for key in (flow.get("outputs") or {}):
        if not SAVE_NAME_RE.fullmatch(key):
            errors.append(_issue("flow.outputs", f'Output name "{key}" must use only letters, digits, "_", "$" or "-"'))
    flow_text = json.dumps({"flow": flow, "manifestOutputs": None if flow.get("outputs") is not None else manifest.get("outputs")})
    for item in manifest.get("inputs", []):
        name = item.get("name", "")
        if f"inputs.{name}" not in flow_text:
            warnings.append(_issue("manifest.inputs",
                                   f'Input "{name}" is declared in the manifest but never referenced in flow.yaml or output templates'))
    if any(s.get("onError") == "continue" for s in flow.get("steps", [])):
        warnings.append(_issue("flow.steps",
                               'One or more steps use onError: "continue"; the flow still succeeds when those steps fail and outputs may reference their error entries'))
    return {"errors": errors, "warnings": warnings}


def validate_parsed_pack(manifest: dict[str, Any], flow: dict[str, Any], actions: list[str]) -> dict[str, Any]:
    sem = check_semantics(manifest, flow, actions)
    warnings = list(sem["warnings"])
    if manifest.get("status") == "draft":
        warnings.insert(0, _issue("manifest.status", 'Flow status is "draft"; it can still be run'))
    return {"valid": not sem["errors"], "errors": sem["errors"], "warnings": warnings}


def validate_pack_texts(manifest_text: str | None, flow_text: str | None, actions: list[str],
                        expected_id: str | None = None) -> dict[str, Any]:
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    manifest = flow = None
    if manifest_text is None:
        errors.append(_issue("manifest.json", "Missing manifest.json"))
    else:
        pm = parse_manifest_text(manifest_text)
        errors.extend(pm["errors"])
        warnings.extend(pm["warnings"])
        manifest = pm.get("manifest")
    if flow_text is None:
        errors.append(_issue("flow.yaml", "Missing flow.yaml"))
    else:
        pf = parse_flow_text(flow_text)
        errors.extend(pf["errors"])
        warnings.extend(pf["warnings"])
        flow = pf.get("flow")
    if manifest and expected_id is not None and manifest.get("id") != expected_id:
        errors.append(_issue("manifest.id",
                             f'manifest.json declares id "{manifest.get("id")}" but the flow is stored/requested as "{expected_id}"'))
    if manifest and flow:
        full = validate_parsed_pack(manifest, flow, actions)
        errors.extend(full["errors"])
        warnings.extend(full["warnings"])
    result = {"valid": not errors, "errors": errors, "warnings": warnings}
    if manifest:
        result["manifest"] = manifest
    if flow:
        result["flow"] = flow
    return result


def summarize_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    out = {"id": manifest.get("id"), "name": manifest.get("name"), "version": manifest.get("version"),
           "status": manifest.get("status")}
    if manifest.get("description") is not None:
        out["description"] = manifest["description"]
    if manifest.get("tags"):
        out["tags"] = manifest["tags"]
    return out


# ---------------------------------------------------------------------------
# templates
# ---------------------------------------------------------------------------

WHOLE_RE = re.compile(r"^\s*\{\{\s*([^{}]+?)\s*\}\}\s*$")
EMBEDDED_RE = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
REF_RE = re.compile(r"^(inputs|steps)(\.[A-Za-z0-9_$-]+)+$")
BARE_REF_RE = re.compile(r"^(inputs|steps)(\.[A-Za-z0-9_$-]+)+$")


def _step_part(container: Any, part: str) -> tuple[bool, Any]:
    if isinstance(container, list):
        if not re.fullmatch(r"\d+", part):
            return False, None
        idx = int(part)
        return (True, container[idx]) if idx < len(container) else (False, None)
    if isinstance(container, dict):
        if part in container:
            return True, container[part]
        return False, None
    return False, None


def lookup_ref(parts: list[str], ctx: dict[str, Any]) -> tuple[bool, Any]:
    root, rest = parts[0], parts[1:]
    if root == "inputs":
        if not rest:
            return False, None
        cur: Any = ctx.get("inputs", {})
        for part in rest:
            found, cur = _step_part(cur, part)
            if not found:
                return False, None
        return True, cur
    if root == "steps":
        if len(rest) < 2:
            return False, None
        state = ctx.get("steps", {}).get(rest[0])
        if state is None:
            return False, None
        cur = state
        for part in rest[1:]:
            found, cur = _step_part(cur, part)
            if not found:
                return False, None
        return True, cur
    return False, None


def _missing_ref(expr: str, path: str | None) -> AfError:
    prefix = f"{path}: " if path else ""
    return AfError("FLOW_INVALID", f'{prefix}Unknown template reference "{{{{ {expr.strip()} }}}}"',
                   hint="Use {{ inputs.<name> }} or {{ steps.<stepId>.<field> }}; the step must have produced the field before it is referenced.",
                   details={"expression": expr.strip(), **({"path": path} if path else {})})


def _resolve_whole(expr: str, ctx: dict[str, Any], dry_run: bool, path: str | None) -> Any:
    trimmed = expr.strip()
    if not REF_RE.fullmatch(trimmed):
        raise AfError("FLOW_INVALID", f'{path + ": " if path else ""}Invalid template expression "{{{{ {trimmed} }}}}"',
                      hint="Expressions must look like {{ inputs.x }} or {{ steps.<id>.<field> }}.",
                      details={"expression": trimmed, **({"path": path} if path else {})})
    parts = trimmed.split(".")
    found, value = lookup_ref(parts, ctx)
    if not found:
        if dry_run and parts[0] == "steps":
            return f"{{{{ {trimmed} }}}}"
        raise _missing_ref(expr, path)
    return value


def _stringify_interpolated(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    try:
        return json.dumps(value, ensure_ascii=False)
    except Exception:
        return str(value)


def _resolve_string(text: str, ctx: dict[str, Any], dry_run: bool, path: str | None) -> Any:
    whole = WHOLE_RE.fullmatch(text)
    if whole:
        return _resolve_whole(whole.group(1), ctx, dry_run, path)
    open_count = text.count("{{")
    match_count = 0

    def repl(match: re.Match) -> str:
        nonlocal match_count
        match_count += 1
        expr = match.group(1).strip()
        if not REF_RE.fullmatch(expr):
            raise AfError("FLOW_INVALID", f'{path + ": " if path else ""}Invalid template expression "{{{{ {expr} }}}}"',
                          hint="Expressions must look like {{ inputs.x }} or {{ steps.<id>.<field> }}.",
                          details={"expression": expr, **({"path": path} if path else {})})
        parts = expr.split(".")
        found, value = lookup_ref(parts, ctx)
        if not found:
            if dry_run and parts[0] == "steps":
                return f"{{{{ {expr} }}}}"
            raise _missing_ref(expr, path)
        return _stringify_interpolated(value)

    replaced = EMBEDDED_RE.sub(repl, text)
    if open_count != match_count:
        raise AfError("FLOW_INVALID", f'{path + ": " if path else ""}Unclosed or malformed template expression in "{text}"',
                      hint='Write references as {{ inputs.x }} or {{ steps.<id>.<field> }}; literal "{{" is not supported.',
                      details={"value": text, **({"path": path} if path else {})})
    return replaced


def resolve_templates(value: Any, ctx: dict[str, Any], *, dry_run: bool = False, path: str | None = None) -> Any:
    if isinstance(value, str):
        return _resolve_string(value, ctx, dry_run, path)
    if isinstance(value, list):
        return [resolve_templates(item, ctx, dry_run=dry_run, path=f"{path or 'value'}[{i}]") for i, item in enumerate(value)]
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            out[key] = resolve_templates(item, ctx, dry_run=dry_run, path=f"{path}.{key}" if path else key)
        return out
    return value


def contains_template(value: Any) -> bool:
    if isinstance(value, str):
        return "{{" in value
    if isinstance(value, list):
        return any(contains_template(v) for v in value)
    if isinstance(value, dict):
        return any(contains_template(v) for v in value.values())
    return False


def get_by_path(root: Any, dotted: str) -> tuple[bool, Any]:
    cur = root
    for part in dotted.split("."):
        found, cur = _step_part(cur, part)
        if not found:
            return False, None
    return True, cur


def wrap_bare_refs(value: Any) -> Any:
    if isinstance(value, str):
        trimmed = value.strip()
        if BARE_REF_RE.fullmatch(trimmed):
            return f"{{{{ {trimmed} }}}}"
        return value
    if isinstance(value, list):
        return [wrap_bare_refs(v) for v in value]
    if isinstance(value, dict):
        return {k: wrap_bare_refs(v) for k, v in value.items()}
    return value


# ---------------------------------------------------------------------------
# inputs
# ---------------------------------------------------------------------------

def _describe_value(value: Any) -> str:
    if isinstance(value, str):
        shown = value if len(value) <= 60 else value[:57] + "..."
        return f'string "{shown}"'
    if value is None:
        return "null"
    if isinstance(value, list):
        return "array"
    return type(value).__name__


def coerce_input_value(defn: dict[str, Any], value: Any, flow_id: str) -> Any:
    itype = defn.get("type", "string")
    name = defn.get("name")

    def fail(expected: str):
        raise AfError("FLOW_INVALID", f'Invalid value for input "{name}" of flow "{flow_id}": expected {expected}, got {_describe_value(value)}',
                      details={"flowId": flow_id, "input": name, "expected": itype, "received": _describe_value(value)})

    if itype in ("string", "path"):
        if isinstance(value, str):
            return value
        fail("a string")
    if itype == "number":
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            return value
        if isinstance(value, str) and value.strip():
            try:
                n = float(value)
                if math.isfinite(n):
                    return int(n) if n.is_integer() else n
            except ValueError:
                pass
        fail("a number")
    if itype == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            v = value.strip().lower()
            if v in ("true", "1"):
                return True
            if v in ("false", "0"):
                return False
        fail("a boolean (true/false)")
    if itype == "json":
        if isinstance(value, str):
            try:
                return json.loads(value.lstrip("\ufeff"))
            except Exception:
                fail("valid JSON")
        return value
    return value


def resolve_flow_inputs(manifest: dict[str, Any], raw: dict[str, Any], flow_id: str | None = None) -> dict[str, Any]:
    flow_id = flow_id or manifest.get("id", "")
    if not isinstance(raw, dict):
        raise AfError("FLOW_INVALID", f'Inputs for flow "{flow_id}" must be an object of name → value',
                      details={"flowId": flow_id})
    defs = manifest.get("inputs", [])
    declared = {d["name"]: d for d in defs}
    unknown = [k for k in raw if k not in declared]
    if unknown:
        names = [d["name"] for d in defs]
        raise AfError("FLOW_INVALID", f'Flow "{flow_id}" received unknown input{"s" if len(unknown) > 1 else ""}: {", ".join(unknown)}',
                      hint=f'Declared inputs: {", ".join(names)}.' if names else "This flow declares no inputs; pass none.",
                      details={"flowId": flow_id, "unknown": unknown, "declared": names})
    missing = [d["name"] for d in defs
               if d.get("required") is True and "default" not in d and d["name"] not in raw]
    if missing:
        raise AfError("FLOW_INVALID", f'Flow "{flow_id}" is missing required input{"s" if len(missing) > 1 else ""}: {", ".join(missing)}',
                      hint="Pass them as keyword arguments or in inputs={...}.",
                      details={"flowId": flow_id, "missing": missing})
    inputs: dict[str, Any] = {}
    for defn in defs:
        name = defn["name"]
        if name not in raw or raw[name] is None:
            if "default" in defn:
                inputs[name] = copy.deepcopy(defn["default"])
            continue
        inputs[name] = coerce_input_value(defn, raw[name], flow_id)
    return {"inputs": inputs, "warnings": []}


def check_call_inputs(manifest: dict[str, Any], raw: dict[str, Any], flow_id: str, step_id: str) -> None:
    defs = manifest.get("inputs", [])
    declared = {d["name"]: d for d in defs}
    unknown = [k for k in raw if k not in declared]
    if unknown:
        names = [d["name"] for d in defs]
        raise AfError("FLOW_INVALID",
                      f'Step "{step_id}" calls flow "{manifest.get("id")}" with unknown input{"s" if len(unknown) > 1 else ""}: {", ".join(unknown)}',
                      details={"flowId": flow_id, "stepId": step_id, "targetFlowId": manifest.get("id"),
                               "unknown": unknown, "declared": names})
    for defn in defs:
        value = raw.get(defn["name"])
        if value is None:
            if defn.get("required") is True and "default" not in defn:
                raise AfError("FLOW_INVALID",
                              f'Step "{step_id}" calls flow "{manifest.get("id")}" but is missing required input "{defn["name"]}"',
                              details={"flowId": flow_id, "stepId": step_id, "targetFlowId": manifest.get("id"),
                                       "missing": [defn["name"]]})
            continue
        if contains_template(value):
            continue
        itype = defn.get("type", "string")
        candidate = value
        if itype == "number" and isinstance(value, str):
            try:
                candidate = float(value)
            except ValueError:
                candidate = None
        elif itype == "boolean" and isinstance(value, str) and value.strip().lower() in ("true", "false", "1", "0"):
            candidate = value.strip().lower() in ("true", "1")
        elif itype == "json" and isinstance(value, str):
            try:
                candidate = json.loads(value)
            except Exception:
                candidate = None
        if not input_value_matches_type(candidate, itype):
            raise AfError("FLOW_INVALID",
                          f'Step "{step_id}" passes {_describe_value(value)} for input "{defn["name"]}" of flow "{manifest.get("id")}", which expects {itype}',
                          details={"flowId": flow_id, "stepId": step_id, "targetFlowId": manifest.get("id"),
                                   "input": defn["name"], "expected": itype})


# ---------------------------------------------------------------------------
# execution
# ---------------------------------------------------------------------------

def _payload_of(err: Exception) -> dict[str, Any]:
    if isinstance(err, AfError):
        return err.to_payload()
    return {"code": "INTERNAL_ERROR", "message": str(err)}


def _evaluate_when(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() not in ("", "false", "0", "null", "undefined", "no", "off")
    if value is None:
        return False
    if isinstance(value, (list, tuple)):
        return len(value) > 0
    return True


def _fmt_value(value: Any) -> str:
    if value is None:
        return "null"
    try:
        text = json.dumps(value, ensure_ascii=False)
    except Exception:
        return str(value)
    return text if len(text) <= 120 else text[:117] + "..."


def _deep_equal(a: Any, b: Any) -> bool:
    if a == b and type(a) == type(b):
        return True
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_deep_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_deep_equal(a[k], b[k]) for k in a)
    return False


def _data_to_state(data: Any) -> dict[str, Any]:
    if isinstance(data, dict):
        return dict(data)
    if data is None:
        return {}
    return {"value": data}


def _apply_saves(save: dict[str, str], data: Any, state: dict[str, Any], flow_id: str, step_id: str) -> None:
    resolved: dict[str, Any] = {}
    for name, path in save.items():
        found, value = get_by_path(data, path)
        if not found:
            available = list(data.keys()) if isinstance(data, dict) else []
            raise AfError("FLOW_INVALID",
                          f'save mapping "{name}" for step "{step_id}": path "{path}" was not found in the step result',
                          hint=(f'Available top-level fields: {", ".join(available)}.' if available
                                else "The step returned no fields to save from."),
                          details={"flowId": flow_id, "stepId": step_id, "save": name, "path": path,
                                   "available": available})
        resolved[name] = value
    state.update(resolved)


def _check_expect(expect: Any, data: Any, tctx: dict[str, Any], flow_id: str, step_id: str, action: str) -> None:
    if not isinstance(expect, dict):
        raise AfError("FLOW_INVALID", f'expect for step "{step_id}" must be a mapping of field → expected value',
                      details={"flowId": flow_id, "stepId": step_id})
    resolved = resolve_templates(expect, tctx, path=f"steps.{step_id}.expect")
    mismatches = []
    for field, expected in resolved.items():
        if field == "ok":
            if isinstance(data, dict) and "ok" in data:
                actual, found = data["ok"], True
            else:
                actual, found = True, True
        else:
            found, actual = get_by_path(data, field)
        if not found or not _deep_equal(actual, expected):
            mismatches.append({"field": field, "expected": expected, "actual": actual if found else None})
    if mismatches:
        first = mismatches[0]
        raise AfError("EXECUTOR_ERROR",
                      f'Expectation failed for step "{step_id}" ({action}): field "{first["field"]}" expected '
                      f'{_fmt_value(first["expected"])}, got {_fmt_value(first["actual"])}',
                      hint="Fix the step's expect mapping or the step arguments; field paths are dotted paths into the step data.",
                      details={"flowId": flow_id, "stepId": step_id, "action": action, "mismatches": mismatches})


def _compute_outputs(pack: dict[str, Any], tctx: dict[str, Any], dry_run: bool = False) -> dict[str, Any] | None:
    mapping = None
    flow = pack["flow"]
    manifest = pack["manifest"]
    if flow.get("outputs") is not None:
        mapping = wrap_bare_refs(flow["outputs"])
    elif manifest.get("outputs"):
        mapping = {out["name"]: wrap_bare_refs(out["value"]) for out in manifest["outputs"] if "value" in out}
        if not mapping:
            mapping = None
    if mapping is None:
        return None
    return resolve_templates(mapping, tctx, dry_run=dry_run, path="outputs")


def _append_step_trace(runtime, ctx, *, command: str, args: Any, ok: bool, elapsed_ms: int,
                       data: Any = None, error: dict[str, Any] | None = None, flow_id: str,
                       parent_flow_id: str | None = None, step_id: str = "", attempts: int = 1,
                       audit_start: int = 0, warn_start: int = 0) -> None:
    try:
        entry: dict[str, Any] = {
            "traceId": ctx.trace_id,
            "ts": _now_iso(),
            "command": command,
            "args": summarize_trace_data(args),
            "ok": ok,
            "elapsedMs": elapsed_ms,
            "source": "flow",
            "flowId": flow_id,
            "stepId": step_id,
        }
        if error is not None:
            entry["error"] = error
        if data is not None:
            entry["data"] = summarize_trace_data(data)
        if parent_flow_id is not None:
            entry["parentFlowId"] = parent_flow_id
        if attempts > 1:
            entry["attempts"] = attempts
        audit = ctx.audits[audit_start:]
        warnings = ctx.warnings[warn_start:]
        if audit:
            entry["audit"] = audit
        if warnings:
            entry["warnings"] = warnings
        runtime.trace_store.append(entry)
    except Exception:
        pass


def _now_iso() -> str:
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def _fail_flow(flow_id: str, step: dict[str, Any], payload: dict[str, Any], results: list[dict[str, Any]]):
    raise AfError(payload.get("code", "INTERNAL_ERROR"),
                  f'Flow "{flow_id}" failed at step "{step["id"]}" ({step["action"]}): {payload.get("message", "")}',
                  hint=payload.get("hint"),
                  details={"flowId": flow_id, "failedStep": step["id"], "failedAction": step["action"],
                           "error": payload, "steps": results})


def _run_flow_call(runtime, ctx, step, resolved_with, flow_id, stack, depth):
    target_raw = resolved_with.get("flowId", resolved_with.get("flow", resolved_with.get("id")))
    if not isinstance(target_raw, str) or not is_valid_flow_id(target_raw):
        raise AfError("FLOW_INVALID",
                      f'flow.call step "{step["id"]}" requires with.flowId (a valid flow id), got {_fmt_value(target_raw)}',
                      details={"flowId": flow_id, "stepId": step["id"], "with": resolved_with})
    target_id = target_raw
    if target_id in stack:
        raise AfError("FLOW_INVALID", f'Flow call cycle detected: {" -> ".join(stack + [target_id])}',
                      hint="A flow must not call itself directly or indirectly.",
                      details={"flowId": flow_id, "stepId": step["id"], "stack": stack + [target_id]})
    if depth >= MAX_FLOW_DEPTH:
        raise AfError("FLOW_INVALID", f'Flow call depth limit ({MAX_FLOW_DEPTH}) exceeded calling "{target_id}"',
                      details={"flowId": flow_id, "stepId": step["id"], "depth": depth, "stack": stack + [target_id]})
    callee = runtime.flow_store.load(target_id, runtime.action_names())
    raw_inputs = resolved_with.get("inputs", {})
    if not isinstance(raw_inputs, dict):
        raise AfError("FLOW_INVALID", f'flow.call step "{step["id"]}" inputs must be an object',
                      details={"flowId": flow_id, "stepId": step["id"], "targetFlowId": target_id})
    callee_inputs = resolve_flow_inputs(callee["manifest"], raw_inputs, target_id)["inputs"]
    return execute_flow(runtime, ctx, {"manifest": callee["manifest"], "flow": callee["flow"]},
                        target_id, callee_inputs, stack=stack + [target_id], depth=depth + 1,
                        parent_flow_id=flow_id)


def execute_flow(runtime, ctx, pack: dict[str, Any], flow_id: str, inputs: dict[str, Any],
                 stack: list[str] | None = None, depth: int = 0,
                 parent_flow_id: str | None = None) -> dict[str, Any]:
    stack = stack or [flow_id]
    started = time.monotonic()
    steps_state: dict[str, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []
    for step in pack["flow"]["steps"]:
        tctx = {"inputs": inputs, "steps": steps_state}
        step_path = f'steps.{step["id"]}'
        t0 = time.monotonic()
        should_run = True
        if step.get("when") is not None:
            try:
                raw_when = step["when"]
                when_value = raw_when if isinstance(raw_when, (bool, int, float)) else resolve_templates(
                    raw_when, tctx, path=f"{step_path}.when")
            except Exception as exc:
                payload = _payload_of(exc)
                results.append({"id": step["id"], "action": step["action"], "ok": False, "error": payload,
                                "durationMs": int((time.monotonic() - t0) * 1000)})
                _fail_flow(flow_id, step, payload, results)
            should_run = _evaluate_when(when_value)
        if not should_run:
            results.append({"id": step["id"], "action": step["action"], "ok": True, "skipped": True,
                            "durationMs": int((time.monotonic() - t0) * 1000)})
            continue
        try:
            resolved_with = resolve_templates(step.get("with") or {}, tctx, path=f"{step_path}.with")
        except Exception as exc:
            payload = _payload_of(exc)
            results.append({"id": step["id"], "action": step["action"], "ok": False, "error": payload,
                            "durationMs": int((time.monotonic() - t0) * 1000)})
            _fail_flow(flow_id, step, payload, results)
        retry = step.get("retry") or {}
        max_attempts = int(retry.get("attempts", 1))
        retry_delay_ms = int(retry.get("delayMs", 0))
        audit_start = len(ctx.audits)
        warn_start = len(ctx.warnings)
        attempts = 0
        data = None
        failure: dict[str, Any] | None = None
        success = False
        for attempt in range(1, max_attempts + 1):
            attempts = attempt
            if ctx.stopped:
                failure = {"code": "STOPPED", "message": "Stop requested before step execution"}
                break
            try:
                if step["action"] == FLOW_CALL_ACTION:
                    data = _run_flow_call(runtime, ctx, step, resolved_with, flow_id, stack, depth)
                else:
                    handler = runtime._handlers.get(step["action"])
                    if handler is None:
                        raise AfError("USAGE_ERROR", f'Unknown command: {step["action"]}')
                    data = handler(resolved_with, ctx)
                success = True
                failure = None
                break
            except Exception as exc:
                failure = _payload_of(exc)
                if attempt >= max_attempts or ctx.stopped or failure.get("code") in NON_RETRYABLE:
                    break
                if retry_delay_ms > 0:
                    ctx.wait(retry_delay_ms / 1000.0)
        state: dict[str, Any] | None = None
        if success:
            try:
                state = _data_to_state(data)
                if step.get("save"):
                    _apply_saves(step["save"], data, state, flow_id, step["id"])
                if step.get("expect") is not None:
                    expect_ctx = {"inputs": inputs, "steps": {**steps_state, step["id"]: state}}
                    _check_expect(step["expect"], data, expect_ctx, flow_id, step["id"], step["action"])
            except Exception as exc:
                success = False
                state = None
                failure = _payload_of(exc)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        if success:
            steps_state[step["id"]] = state or {}
            result: dict[str, Any] = {"id": step["id"], "action": step["action"], "ok": True,
                                      "durationMs": elapsed_ms}
            if data is not None:
                result["data"] = data
            if attempts > 1:
                result["attempts"] = attempts
            results.append(result)
            _append_step_trace(runtime, ctx, command=step["action"], args=resolved_with, ok=True,
                               elapsed_ms=elapsed_ms, data=data, flow_id=flow_id,
                               parent_flow_id=parent_flow_id, step_id=step["id"], attempts=attempts,
                               audit_start=audit_start, warn_start=warn_start)
            continue
        payload = failure or {"code": "INTERNAL_ERROR", "message": "Step failed without an error payload"}
        result = {"id": step["id"], "action": step["action"], "ok": False, "error": payload,
                  "durationMs": elapsed_ms}
        if attempts > 1 or max_attempts > 1:
            result["attempts"] = attempts
        results.append(result)
        _append_step_trace(runtime, ctx, command=step["action"], args=resolved_with, ok=False,
                           elapsed_ms=elapsed_ms, error=payload, flow_id=flow_id,
                           parent_flow_id=parent_flow_id, step_id=step["id"], attempts=attempts,
                           audit_start=audit_start, warn_start=warn_start)
        if step.get("onError") == "continue":
            steps_state[step["id"]] = {"error": payload}
            continue
        _fail_flow(flow_id, step, payload, results)
    outputs = None
    try:
        outputs = _compute_outputs(pack, {"inputs": inputs, "steps": steps_state})
    except Exception as exc:
        payload = _payload_of(exc)
        raise AfError(payload.get("code", "INTERNAL_ERROR"),
                      f'Flow "{flow_id}" failed while resolving outputs: {payload.get("message", "")}',
                      hint=payload.get("hint"),
                      details={"flowId": flow_id, "failedStage": "outputs", "error": payload, "steps": results}) from exc
    out: dict[str, Any] = {"flowId": flow_id, "ok": True, "steps": results,
                           "durationMs": int((time.monotonic() - started) * 1000)}
    if outputs:
        out["outputs"] = outputs
    return out


def _check_call_for_dry_run(runtime, flow_id: str, step_id: str, with_obj: dict[str, Any], stack: list[str], depth: int):
    target = with_obj.get("flowId", with_obj.get("flow", with_obj.get("id")))
    if target is None:
        raise AfError("FLOW_INVALID", f'flow.call step "{step_id}" requires with.flowId (or with.flow / with.id)',
                      details={"flowId": flow_id, "stepId": step_id})
    if not isinstance(target, str):
        raise AfError("FLOW_INVALID", f'flow.call step "{step_id}" requires a string target flow id',
                      details={"flowId": flow_id, "stepId": step_id, "target": target})
    if "{{" in target:
        return
    if not is_valid_flow_id(target):
        raise AfError("FLOW_INVALID", f'flow.call step "{step_id}" has invalid target flow id "{target}"',
                      details={"flowId": flow_id, "stepId": step_id, "target": target})
    if target in stack:
        raise AfError("FLOW_INVALID", f'Flow call cycle detected: {" -> ".join(stack + [target])}',
                      details={"flowId": flow_id, "stepId": step_id, "stack": stack + [target]})
    if depth >= MAX_FLOW_DEPTH:
        raise AfError("FLOW_INVALID", f'Flow call depth limit ({MAX_FLOW_DEPTH}) exceeded calling "{target}"',
                      details={"flowId": flow_id, "stepId": step_id, "depth": depth})
    try:
        callee = runtime.flow_store.load(target, runtime.action_names())
    except AfError as exc:
        payload = exc.to_payload()
        raise AfError(payload["code"],
                      f'flow.call step "{step_id}" in flow "{flow_id}" cannot load target flow "{target}": {payload["message"]}',
                      hint=payload.get("hint"),
                      details={"flowId": flow_id, "stepId": step_id, "targetFlowId": target, "error": payload}) from exc
    raw_inputs = with_obj.get("inputs")
    if raw_inputs is None:
        raw_inputs = {}
    if not isinstance(raw_inputs, dict):
        if contains_template(raw_inputs):
            return
        raise AfError("FLOW_INVALID", f'flow.call step "{step_id}" inputs must be an object',
                      details={"flowId": flow_id, "stepId": step_id, "targetFlowId": target})
    check_call_inputs(callee["manifest"], raw_inputs, flow_id, step_id)


def dry_run_flow(runtime, pack: dict[str, Any], flow_id: str, inputs: dict[str, Any]) -> dict[str, Any]:
    started = time.monotonic()
    tctx = {"inputs": inputs, "steps": {}}
    steps: list[dict[str, Any]] = []
    for step in pack["flow"]["steps"]:
        step_path = f'steps.{step["id"]}'
        when_result: Any = True
        if "when" in step:
            raw = step["when"]
            if isinstance(raw, bool):
                when_result = raw
            elif isinstance(raw, (int, float)):
                when_result = raw != 0
            else:
                try:
                    resolved = resolve_templates(raw, tctx, dry_run=True, path=f"{step_path}.when")
                    if isinstance(resolved, bool):
                        when_result = resolved
                    elif isinstance(resolved, (int, float)):
                        when_result = resolved != 0
                    elif isinstance(resolved, str):
                        when_result = "deferred" if contains_template(resolved) else _evaluate_when(resolved)
                    else:
                        when_result = "deferred"
                except Exception as exc:
                    payload = _payload_of(exc)
                    raise AfError(payload["code"],
                                  f'Flow "{flow_id}" dry-run failed at step "{step["id"]}" when: {payload["message"]}',
                                  hint=payload.get("hint"),
                                  details={"flowId": flow_id, "failedStep": step["id"], "error": payload}) from exc
        try:
            resolved_with = resolve_templates(step.get("with") or {}, tctx, dry_run=True, path=f"{step_path}.with")
        except Exception as exc:
            payload = _payload_of(exc)
            raise AfError(payload["code"],
                          f'Flow "{flow_id}" dry-run failed at step "{step["id"]}" with: {payload["message"]}',
                          hint=payload.get("hint"),
                          details={"flowId": flow_id, "failedStep": step["id"], "error": payload}) from exc
        skipped = when_result is False
        if not skipped and step["action"] == FLOW_CALL_ACTION:
            try:
                _check_call_for_dry_run(runtime, flow_id, step["id"], resolved_with, [flow_id], 0)
            except Exception as exc:
                if isinstance(exc, AfError) and "flow.call step" in str(exc):
                    raise
                payload = _payload_of(exc)
                raise AfError(payload["code"],
                              f'Flow "{flow_id}" dry-run failed at step "{step["id"]}": {payload["message"]}',
                              hint=payload.get("hint"),
                              details=payload.get("details") or {"flowId": flow_id, "failedStep": step["id"], "error": payload}) from exc
        entry: dict[str, Any] = {"id": step["id"], "action": step["action"], "with": resolved_with}
        if "when" in step:
            entry["when"] = step["when"]
            entry["whenResult"] = when_result
        if skipped:
            entry["skipped"] = True
        if step.get("save"):
            entry["save"] = step["save"]
        if "expect" in step:
            entry["expect"] = step["expect"]
        steps.append(entry)
    try:
        outputs = _compute_outputs(pack, tctx, dry_run=True)
    except Exception as exc:
        payload = _payload_of(exc)
        raise AfError(payload["code"],
                      f'Flow "{flow_id}" dry-run failed while resolving outputs: {payload["message"]}',
                      hint=payload.get("hint"),
                      details={"flowId": flow_id, "failedStage": "outputs", "error": payload}) from exc
    out: dict[str, Any] = {"flowId": flow_id, "ok": True, "dryRun": True, "inputs": inputs, "steps": steps,
                           "durationMs": int((time.monotonic() - started) * 1000)}
    if outputs:
        out["outputs"] = outputs
    return out


# ---------------------------------------------------------------------------
# storage and archives
# ---------------------------------------------------------------------------

def _list_files_recursive(directory: Path) -> list[str]:
    out: list[str] = []
    if not directory.exists():
        return out
    for path in directory.rglob("*"):
        if path.is_file():
            out.append(path.relative_to(directory).as_posix())
    return sorted(out)


def _read_text_if_exists(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8-sig") if path.exists() else None
    except OSError:
        return None


def normalize_zip_entry_name(name: str) -> str | None:
    if not name or "\x00" in name:
        return None
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        return None
    parts = []
    for part in normalized.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            return None
        parts.append(part)
    return "/".join(parts) if parts else None


def read_flowpack(file: str | Path, actions: list[str]) -> dict[str, Any]:
    path = Path(file).expanduser().resolve()
    if not path.exists():
        raise AfError("FLOW_NOT_FOUND", f"Flowpack file not found: {path}",
                      details={"path": str(path)})
    if path.is_dir():
        raise AfError("FLOW_INVALID", f"Expected a .flowpack file but got a directory: {path}",
                      hint="Use Runtime.flows.save() for a flow pack directory.", details={"path": str(path)})
    errors: list[dict[str, str]] = []
    entries: dict[str, bytes] = {}
    try:
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                normalized = normalize_zip_entry_name(info.filename)
                if normalized is None:
                    errors.append(_issue("flowpack",
                                         f'Unsafe zip entry "{info.filename}" (absolute path, drive letter or ".." traversal)'))
                    continue
                try:
                    entries[normalized] = archive.read(info)
                except Exception as exc:
                    errors.append(_issue("flowpack", f'Cannot read zip entry "{info.filename}": {exc}'))
    except zipfile.BadZipFile as exc:
        raise AfError("FLOW_INVALID", f"Cannot read .flowpack archive {path}: {exc}", details={"path": str(path)}) from exc
    names = list(entries)
    prefix = ""
    if "manifest.json" not in entries and names:
        first_segments = {n.split("/")[0] for n in names}
        if len(first_segments) == 1:
            only = next(iter(first_segments))
            if any(n.startswith(only + "/") for n in names):
                prefix = only + "/"
    if prefix:
        entries = {n[len(prefix):]: data for n, data in entries.items() if n.startswith(prefix)}
    manifest_text = entries.get("manifest.json", b"").decode("utf-8-sig") if "manifest.json" in entries else None
    flow_data = entries.get("flow.yaml", entries.get("flow.yml"))
    flow_text = flow_data.decode("utf-8-sig") if flow_data is not None else None
    validation = validate_pack_texts(manifest_text, flow_text, actions)
    errors.extend(validation["errors"])
    result = {"path": str(path), "prefix": prefix, "entries": entries, "files": sorted(entries),
              "valid": not errors, "errors": errors, "warnings": validation["warnings"]}
    if validation.get("manifest"):
        result["manifest"] = validation["manifest"]
        result["id"] = validation["manifest"]["id"]
    if validation.get("flow"):
        result["flow"] = validation["flow"]
    return result


class FlowStore:
    def __init__(self, runtime):
        self.runtime = runtime

    @property
    def flows_dir(self) -> Path:
        return self.runtime.paths["flowsDir"]

    def flow_dir_for(self, flow_id: Any) -> Path:
        if not is_valid_flow_id(flow_id):
            raise AfError("FLOW_INVALID", f"Invalid flow id {flow_id!r}",
                          hint="Flow ids are 1-80 characters of letters, digits, '.', '_' or '-', start with a letter or digit, and must not contain '..'.",
                          details={"id": flow_id})
        return self.flows_dir / flow_id

    def exists(self, flow_id: str) -> bool:
        try:
            return is_valid_flow_id(flow_id) and self.flow_dir_for(flow_id).exists()
        except Exception:
            return False

    def read_stored(self, flow_id: str, actions: list[str]) -> dict[str, Any]:
        directory = self.flow_dir_for(flow_id)
        manifest_text = _read_text_if_exists(directory / "manifest.json")
        flow_text = _read_text_if_exists(directory / "flow.yaml") or _read_text_if_exists(directory / "flow.yml")
        validation = validate_pack_texts(manifest_text, flow_text, actions, expected_id=flow_id)
        files = _list_files_recursive(directory)
        out = {"id": flow_id, "dir": str(directory), "valid": validation["valid"],
               "errors": validation["errors"], "warnings": validation["warnings"], "files": files,
               "templates": [f for f in files if f.startswith("templates/")]}
        if validation.get("manifest"):
            out["manifest"] = validation["manifest"]
        if validation.get("flow"):
            out["flow"] = validation["flow"]
        if manifest_text is not None:
            out["manifestText"] = manifest_text
        if flow_text is not None:
            out["flowText"] = flow_text
        return out

    def load(self, flow_id: str, actions: list[str]) -> dict[str, Any]:
        directory = self.flow_dir_for(flow_id)
        if not directory.exists():
            raise AfError("FLOW_NOT_FOUND", f"Flow not found: {flow_id}",
                          hint="Use Runtime.flows.list() to see stored flows, or Runtime.flows.save(<dir>) to add one.",
                          details={"id": flow_id, "path": str(directory)})
        stored = self.read_stored(flow_id, actions)
        if not stored["valid"] or not stored.get("manifest") or not stored.get("flow"):
            first = stored["errors"][0] if stored["errors"] else {"path": "flow", "message": "unknown validation error"}
            suffix = f' (+{len(stored["errors"]) - 1} more)' if len(stored["errors"]) > 1 else ""
            raise AfError("FLOW_INVALID",
                          f'Flow "{flow_id}" is invalid: {first["path"]}: {first["message"]}{suffix}',
                          hint=f"Use Runtime.flows.show({flow_id!r}) for the full list of errors.",
                          details={"id": flow_id, "path": str(directory), "errors": stored["errors"],
                                   "warnings": stored["warnings"]})
        return stored

    def list(self, actions: list[str], status: str | None = None, tags: list[str] | None = None) -> list[dict[str, Any]]:
        if not self.flows_dir.exists():
            return []
        out = []
        for child in sorted(self.flows_dir.iterdir(), key=lambda p: p.name):
            if not child.is_dir() or not is_valid_flow_id(child.name):
                continue
            stored = self.read_stored(child.name, actions)
            manifest = stored.get("manifest")
            if status is not None and (not manifest or manifest.get("status") != status):
                continue
            wanted_tags = tags or []
            if wanted_tags and not all(t in (manifest or {}).get("tags", []) for t in wanted_tags):
                continue
            summary = summarize_manifest(manifest) if manifest else {"id": child.name, "name": child.name,
                                                                     "version": "0.0.0", "status": "draft"}
            out.append({**summary, "valid": stored["valid"], "errorCount": len(stored["errors"]),
                        "errors": stored["errors"], "warnings": stored["warnings"]})
        return sorted(out, key=lambda f: str(f.get("id", "")))

    def save_from_dir(self, source_dir: str | Path, actions: list[str], force: bool = False,
                      draft: bool = False) -> dict[str, Any]:
        src = Path(source_dir).expanduser().resolve()
        if not src.exists():
            raise AfError("FLOW_INVALID", f"Flow source directory not found: {src}",
                          hint="Pass a directory containing manifest.json and flow.yaml.", details={"dir": str(src)})
        if not src.is_dir():
            raise AfError("FLOW_INVALID", f"Flow source path is not a directory: {src}",
                          hint="Use Runtime.flows.import_pack() for a .flowpack archive.", details={"dir": str(src)})
        manifest_text = _read_text_if_exists(src / "manifest.json")
        flow_text = _read_text_if_exists(src / "flow.yaml") or _read_text_if_exists(src / "flow.yml")
        validation = validate_pack_texts(manifest_text, flow_text, actions)
        if not validation["valid"] or not validation.get("manifest"):
            first = validation["errors"][0] if validation["errors"] else {"path": "flow", "message": "unknown validation error"}
            suffix = f' (+{len(validation["errors"]) - 1} more)' if len(validation["errors"]) > 1 else ""
            raise AfError("FLOW_INVALID",
                          f'Flow pack validation failed: {first["path"]}: {first["message"]}{suffix}',
                          hint=f"Use Runtime.flows.validate({str(src)!r}) for the full list of errors.",
                          details={"dir": str(src), "errors": validation["errors"], "warnings": validation["warnings"]})
        manifest = validation["manifest"]
        flow_id = manifest["id"]
        dest = self.flow_dir_for(flow_id)
        dest_exists = dest.exists()
        if dest_exists and not force:
            raise AfError("USAGE_ERROR", f'Flow "{flow_id}" already exists in the store',
                          hint="Use force=True to overwrite it, or delete the stored flow first.",
                          details={"id": flow_id, "path": str(dest)})
        try:
            src.relative_to(dest)
            overlap = True
        except ValueError:
            try:
                dest.relative_to(src)
                overlap = True
            except ValueError:
                overlap = False
        if overlap:
            raise AfError("USAGE_ERROR", f'Refusing to save flow "{flow_id}": source directory and destination overlap',
                          hint="The source directory must not be (or contain) the destination under <dataDir>/flows.",
                          details={"id": flow_id, "dir": str(src), "path": str(dest)})
        files = _list_files_recursive(src)
        if dest_exists:
            shutil.rmtree(dest)
        dest.mkdir(parents=True, exist_ok=True)
        for rel in files:
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src / rel, target)
        saved_manifest = dict(manifest)
        if draft:
            saved_manifest["status"] = "draft"
            (dest / "manifest.json").write_text(json.dumps(saved_manifest, ensure_ascii=False, indent=2) + "\n",
                                                encoding="utf-8")
        return {"id": flow_id, "path": str(dest), "files": files, "overwritten": dest_exists,
                "manifest": saved_manifest}

    def import_flowpack(self, file: str | Path, actions: list[str], force: bool = False) -> dict[str, Any]:
        archive = read_flowpack(file, actions)
        if not archive["valid"] or not archive.get("id") or not archive.get("manifest"):
            first = archive["errors"][0] if archive["errors"] else {"path": "flow", "message": "unknown validation error"}
            suffix = f' (+{len(archive["errors"]) - 1} more)' if len(archive["errors"]) > 1 else ""
            raise AfError("FLOW_INVALID",
                          f'Flowpack validation failed: {first["path"]}: {first["message"]}{suffix}',
                          hint=f"Validate the archive path with Runtime.flows.validate().",
                          details={"file": str(Path(file).resolve()), "errors": archive["errors"],
                                   "warnings": archive["warnings"]})
        flow_id = archive["id"]
        dest = self.flow_dir_for(flow_id)
        dest_exists = dest.exists()
        if dest_exists and not force:
            raise AfError("USAGE_ERROR", f'Flow "{flow_id}" already exists in the store',
                          hint="Use force=True to overwrite it, or delete the stored flow first.",
                          details={"id": flow_id, "path": str(dest)})
        if dest_exists:
            shutil.rmtree(dest)
        dest.mkdir(parents=True, exist_ok=True)
        for rel, data in archive["entries"].items():
            target = (dest / rel).resolve()
            try:
                target.relative_to(dest.resolve())
            except ValueError as exc:
                raise AfError("FLOW_INVALID", f'Refusing to extract zip entry outside the flow directory: "{rel}"',
                              details={"entry": rel}) from exc
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        return {"id": flow_id, "path": str(dest), "files": sorted(archive["entries"]),
                "overwritten": dest_exists, "manifest": archive["manifest"]}

    def export(self, flow_id: str, actions: list[str], output: str | Path | None = None) -> dict[str, Any]:
        stored = self.load(flow_id, actions)
        directory = Path(stored["dir"])
        output_file = Path(output).expanduser().resolve() if output else (self.flows_dir / f"{flow_id}.flowpack").resolve()
        files = _list_files_recursive(directory)
        if not files:
            raise AfError("FLOW_INVALID", f"Cannot export an empty flow directory: {directory}")
        output_file.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(output_file, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for rel in files:
                archive.write(directory / rel, arcname=rel)
        return {"id": flow_id, "path": str(output_file), "bytes": output_file.stat().st_size, "files": files}

    def delete(self, flow_id: str) -> dict[str, Any]:
        directory = self.flow_dir_for(flow_id)
        if not directory.exists():
            raise AfError("FLOW_NOT_FOUND", f"Flow not found: {flow_id}", details={"id": flow_id, "path": str(directory)})
        shutil.rmtree(directory)
        return {"id": flow_id, "path": str(directory), "deleted": True}


# ---------------------------------------------------------------------------
# flow command handlers
# ---------------------------------------------------------------------------

def _flow_id_arg(args: dict[str, Any], what: str) -> str:
    flow_id = args.get("id") or args.get("flowId")
    if not isinstance(flow_id, str) or not flow_id:
        raise AfError("USAGE_ERROR", f"Missing {what} id", hint=f"Pass id=<flow id>.")
    return flow_id


def _collect_tags(args: dict[str, Any]) -> list[str]:
    out = []
    for raw in (args.get("tag"), args.get("tags")):
        if isinstance(raw, str):
            out.extend(t.strip() for t in raw.split(",") if t.strip())
        elif isinstance(raw, (list, tuple)):
            out.extend(str(t).strip() for t in raw if str(t).strip())
    return out


def register_flow_handlers(runtime) -> None:
    store = FlowStore(runtime)
    runtime.flow_store = store
    actions = runtime.action_names

    def flow_list(args, ctx):
        status = args.get("status")
        if status is not None and status not in ("draft", "active"):
            raise AfError("USAGE_ERROR", f'Invalid status "{status}"; expected "draft" or "active"', details={"status": status})
        flows = store.list(actions(), status=status, tags=_collect_tags(args))
        return {"flows": flows, "count": len(flows)}

    def flow_show(args, ctx):
        flow_id = _flow_id_arg(args, "show")
        if not store.exists(flow_id):
            raise AfError("FLOW_NOT_FOUND", f"Flow not found: {flow_id}",
                          hint="Use Runtime.flows.list() to see stored flows.", details={"id": flow_id})
        stored = store.read_stored(flow_id, actions())
        return {
            "flowId": stored["id"], "id": stored["id"], "path": stored["dir"],
            **({"summary": summarize_manifest(stored["manifest"])} if stored.get("manifest") else {}),
            "valid": stored["valid"], "errors": stored["errors"], "warnings": stored["warnings"],
            "manifest": stored.get("manifest"), "flow": stored.get("flow"),
            "manifestJson": stored.get("manifestText"), "flowYaml": stored.get("flowText"),
            "files": stored["files"], "templates": stored["templates"], "availableActions": actions(),
        }

    def flow_validate(args, ctx):
        target = args.get("path") or args.get("dir") or args.get("file") or args.get("id")
        if not isinstance(target, str) or not target:
            raise AfError("USAGE_ERROR", "Missing flow id or path to validate")
        if is_valid_flow_id(target) and store.exists(target):
            stored = store.read_stored(target, actions())
            return {"target": target, "kind": "stored", "flowId": stored["id"], "path": stored["dir"],
                    "valid": stored["valid"], "errors": stored["errors"], "warnings": stored["warnings"],
                    **({"summary": summarize_manifest(stored["manifest"])} if stored.get("manifest") else {}),
                    "files": stored["files"]}
        abs_path = Path(target).expanduser().resolve()
        if abs_path.exists() and abs_path.is_dir():
            manifest_text = _read_text_if_exists(abs_path / "manifest.json")
            flow_text = _read_text_if_exists(abs_path / "flow.yaml") or _read_text_if_exists(abs_path / "flow.yml")
            validation = validate_pack_texts(manifest_text, flow_text, actions())
            out = {"target": target, "kind": "directory", "path": str(abs_path), "valid": validation["valid"],
                   "errors": validation["errors"], "warnings": validation["warnings"]}
            if validation.get("manifest"):
                out["flowId"] = validation["manifest"]["id"]
            return out
        if abs_path.exists() and abs_path.is_file():
            archive = read_flowpack(abs_path, actions())
            return {"target": target, "kind": "flowpack", "path": str(abs_path), "valid": archive["valid"],
                    "errors": archive["errors"], "warnings": archive["warnings"],
                    **({"flowId": archive["id"]} if archive.get("id") else {}), "files": archive["files"]}
        raise AfError("FLOW_NOT_FOUND", f'Flow "{target}" is neither a stored flow nor an existing path',
                      hint="Use Runtime.flows.list() for stored flows, or pass a pack directory / .flowpack file path.",
                      details={"target": target})

    def flow_save(args, ctx):
        dir_arg = args.get("dir") or args.get("path") or args.get("source")
        if not isinstance(dir_arg, str) or not dir_arg:
            raise AfError("USAGE_ERROR", "Missing flow pack directory")
        result = store.save_from_dir(dir_arg, actions(), force=bool(args.get("force")), draft=bool(args.get("draft")))
        return {"flowId": result["id"], "id": result["id"], "saved": True, "path": result["path"],
                "overwritten": result["overwritten"], "files": result["files"],
                "summary": summarize_manifest(result["manifest"])}

    def flow_import(args, ctx):
        file_arg = args.get("file") or args.get("path") or args.get("source")
        if not isinstance(file_arg, str) or not file_arg:
            raise AfError("USAGE_ERROR", "Missing .flowpack file")
        result = store.import_flowpack(file_arg, actions(), force=bool(args.get("force")))
        return {"flowId": result["id"], "id": result["id"], "imported": True, "path": result["path"],
                "overwritten": result["overwritten"], "files": result["files"],
                "summary": summarize_manifest(result["manifest"])}

    def flow_export(args, ctx):
        flow_id = _flow_id_arg(args, "export")
        output = args.get("output") or args.get("out") or args.get("file")
        result = store.export(flow_id, actions(), output)
        return {"flowId": result["id"], "id": result["id"], "exported": True, "path": result["path"],
                "bytes": result["bytes"], "files": result["files"]}

    def flow_delete(args, ctx):
        flow_id = _flow_id_arg(args, "delete")
        result = store.delete(flow_id)
        return {"flowId": result["id"], "id": result["id"], "deleted": True, "path": result["path"]}

    def flow_run(args, ctx):
        flow_id = args.get("id") or args.get("flowId") or args.get("flow")
        if not isinstance(flow_id, str) or not flow_id:
            raise AfError("USAGE_ERROR", "Missing flow id to run")
        pack = store.load(flow_id, actions())
        raw_inputs = args.get("inputs") or {}
        if isinstance(raw_inputs, str):
            try:
                raw_inputs = json.loads(raw_inputs)
            except Exception as exc:
                raise AfError("FLOW_INVALID", f"Cannot parse inputs: {exc}") from exc
        if not isinstance(raw_inputs, dict):
            raise AfError("FLOW_INVALID", "inputs must be an object of input name to value")
        resolved = resolve_flow_inputs(pack["manifest"], raw_inputs, flow_id)
        for warning in resolved["warnings"]:
            ctx.warn(warning)
        if args.get("dryRun") is True:
            return dry_run_flow(runtime, {"manifest": pack["manifest"], "flow": pack["flow"]},
                                flow_id, resolved["inputs"])
        return execute_flow(runtime, ctx, {"manifest": pack["manifest"], "flow": pack["flow"]},
                            flow_id, resolved["inputs"])

    def flow_call(args, ctx):
        raise AfError("FLOW_INVALID", "flow.call can only be used as a step action inside a flow",
                      hint="Invoke flows with Runtime.flows.run(), or use action: flow.call in flow.yaml.")

    runtime._handlers.update({
        "flow.list": flow_list,
        "flow.show": flow_show,
        "flow.validate": flow_validate,
        "flow.save": flow_save,
        "flow.import": flow_import,
        "flow.export": flow_export,
        "flow.delete": flow_delete,
        "flow.run": flow_run,
        "flow.call": flow_call,
    })
