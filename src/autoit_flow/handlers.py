"""Core and vision command handlers registered on a Runtime object."""

from __future__ import annotations

import datetime as _dt
import json
import math
import re
import shutil
import time
from pathlib import Path
from typing import Any

from .config import ensure_data_dirs, update_config
from .errors import AfError
from .image import find_color, load_image, parse_origin, sample_color
from .layout import DEFAULT_LABEL_PROXIMITY_PX, analyze_layout, find_layout_elements
from .ocr import find_ocr_matches, read_image_text
from .permissions import (
    process_kill_candidates,
    process_start_candidates,
    require_l2,
    wildcard_match,
)
from .selector import filter_windows, list_windows, resolve_window, selector_from_args
from .template import match_template, match_template_with_callback, save_template_crop


def _opt_string(value: Any, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise AfError("USAGE_ERROR", f"{name} must be a string")
    return value


def _req_string(args: dict[str, Any], key: str, hint: str | None = None) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value:
        raise AfError("USAGE_ERROR", f'Missing required argument "{key}"', hint=hint)
    return value


def _opt_number(value: Any, name: str) -> float | None:
    if value is None or value == "":
        return None
    try:
        n = float(value)
    except (TypeError, ValueError) as exc:
        raise AfError("USAGE_ERROR", f"{name} must be a number, got: {value}") from exc
    if not math.isfinite(n):
        raise AfError("USAGE_ERROR", f"{name} must be a finite number, got: {value}")
    return n


def _req_number(args: dict[str, Any], key: str, hint: str | None = None) -> float:
    n = _opt_number(args.get(key), key)
    if n is None:
        raise AfError("USAGE_ERROR", f'Missing required argument "{key}"', hint=hint)
    return n


def _opt_bool(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if value in ("true", "1", 1):
        return True
    if value in ("false", "0", 0):
        return False
    return bool(value)


def _parse_mods(value: Any) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        return [str(x) for x in value]
    if isinstance(value, str):
        parts = [p.strip() for p in value.split(",") if p.strip()]
        return parts or None
    raise AfError("USAGE_ERROR", "mods must be an array of strings or a comma-separated string")


def _parse_point(value: Any, name: str) -> dict[str, float]:
    if isinstance(value, dict):
        x = _opt_number(value.get("x"), f"{name}.x")
        y = _opt_number(value.get("y"), f"{name}.y")
        if x is None or y is None:
            raise AfError("USAGE_ERROR", f"{name} requires numeric x and y")
        return {"x": x, "y": y}
    if isinstance(value, (list, tuple)) and len(value) == 2:
        x = _opt_number(value[0], f"{name}.x")
        y = _opt_number(value[1], f"{name}.y")
        if x is None or y is None:
            raise AfError("USAGE_ERROR", f"{name} requires numeric x and y")
        return {"x": x, "y": y}
    if isinstance(value, str):
        try:
            parts = [float(p.strip()) for p in value.split(",")]
        except ValueError:
            parts = []
        if len(parts) == 2 and all(math.isfinite(v) for v in parts):
            return {"x": parts[0], "y": parts[1]}
    raise AfError("USAGE_ERROR", f'{name} must be {{x,y}} or "x,y"')


def _parse_rect(value: Any) -> dict[str, float]:
    if isinstance(value, dict):
        x = _opt_number(value.get("x"), "rect.x")
        y = _opt_number(value.get("y"), "rect.y")
        width = _opt_number(value.get("width"), "rect.width")
        height = _opt_number(value.get("height"), "rect.height")
        if None in (x, y, width, height):
            raise AfError("USAGE_ERROR", "rect requires x, y, width, height")
        if width < 0 or height < 0:
            raise AfError("USAGE_ERROR", "rect width/height must be >= 0")
        return {"x": x, "y": y, "width": width, "height": height}
    if isinstance(value, str):
        try:
            parts = [float(p.strip()) for p in value.split(",")]
        except ValueError:
            parts = []
        if len(parts) == 4 and all(math.isfinite(v) for v in parts):
            return {"x": parts[0], "y": parts[1], "width": parts[2], "height": parts[3]}
    raise AfError("USAGE_ERROR", 'rect must be {x,y,width,height} or "x,y,w,h"')


def _resolve_output_path(runtime, output: Any, fallback_name: str) -> Path:
    if isinstance(output, str) and output:
        p = Path(output).expanduser()
        return p.resolve() if p.is_absolute() else (runtime.data_dir / p).resolve()
    return runtime.paths["screenshotsDir"] / fallback_name


def _resolve_image_path(runtime, value: Any) -> str:
    if not isinstance(value, str) or not value:
        raise AfError("USAGE_ERROR", "image path is required",
                      hint="Pass image=<path> (for example the path from Runtime.screen.shot()).")
    p = Path(value).expanduser()
    if p.is_absolute():
        return str(p)
    cwd_path = (Path.cwd() / p).resolve()
    if cwd_path.exists():
        return str(cwd_path)
    return str((runtime.data_dir / p).resolve())


def _resolve_template_path(runtime, value: Any) -> str:
    if not isinstance(value, str) or not value:
        raise AfError("USAGE_ERROR", "template path or name is required",
                      hint="Pass template=<path|name>; use Runtime.template.list() to see saved templates.")
    p = Path(value).expanduser()
    candidates: list[Path] = []
    if p.is_absolute():
        candidates.append(p)
    else:
        candidates.append((Path.cwd() / p).resolve())
        candidates.append((runtime.paths["templatesDir"] / p).resolve())
        if not p.suffix:
            candidates.append((runtime.paths["templatesDir"] / (value + ".png")).resolve())
    for candidate in candidates:
        if candidate.exists() and candidate.is_file():
            return str(candidate.resolve())
    raise AfError("TARGET_NOT_FOUND", f"template not found: {value}",
                  hint="Use Runtime.template.capture() to save a template, or Runtime.template.list().",
                  details={"template": value, "templatesDir": str(runtime.paths["templatesDir"])})


def _template_output_path(runtime, args: dict[str, Any], fallback_name: str) -> Path:
    output = args.get("output")
    if isinstance(output, str) and output:
        p = Path(output).expanduser()
        return p.resolve() if p.is_absolute() else (runtime.data_dir / p).resolve()
    name = args.get("name")
    if isinstance(name, str) and name.strip():
        clean = Path(name.strip()).name
        if not clean.lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".webp")):
            clean += ".png"
        return (runtime.paths["templatesDir"] / clean).resolve()
    return (runtime.paths["templatesDir"] / fallback_name).resolve()


def _activate_window(ctx, window: dict[str, Any]) -> dict[str, Any]:
    """Activate ``window`` and return its refreshed window record."""
    try:
        data = ctx.exec("window.activate", {"hwnd": window["hwnd"]})
    except AfError as exc:
        if exc.code == "EXECUTOR_ERROR":
            raise AfError(
                exc.code,
                exc.message,
                hint="If activation keeps failing, bring the window forward manually once, "
                     "dismiss modal dialogs, and check the target app's state or saved settings. "
                     "A foreground hwnd of 0 can indicate an unhealthy app or a desktop transition.",
                details=exc.details,
            ) from exc
        raise
    if isinstance(data, dict):
        merged = {**window, **data}
        if "active" not in data:
            merged["active"] = True
        return merged
    return {**window, "active": True}


def _activate_if_requested(ctx, args: dict[str, Any]) -> dict[str, Any] | None:
    sel = selector_from_args(args, ["window", "selector", "match"])
    if not sel:
        return None
    window = resolve_window(ctx, args, ["window", "selector", "match"])
    return _activate_window(ctx, window)


def _capture_params(ctx, args: dict[str, Any], output: Path, *,
                    window: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build screen.capture args for the three explicit capture modes.

    - no target + rect: absolute virtual-desktop region
    - window/selector + rect: rect is relative to that window's visible frame
    - monitor: a whole monitor (cannot be combined with window or rect)
    """
    sel = selector_from_args(args)
    if window is None and sel:
        window = resolve_window(ctx, args, ["window", "selector", "match"])
    rect_given = args.get("rect") is not None
    monitor_given = args.get("monitor") is not None
    if window is not None and monitor_given:
        raise AfError(
            "USAGE_ERROR",
            "window/selector and monitor cannot be combined",
            hint="Pass a window selector (optionally with rect relative to the window), "
                 "or monitor without a window.",
        )
    if rect_given and monitor_given and window is None:
        raise AfError(
            "USAGE_ERROR",
            "rect and monitor cannot be combined",
            hint="rect uses absolute virtual-desktop coordinates; monitor captures a whole display.",
        )
    params: dict[str, Any] = {"output": str(output)}
    if window is not None:
        params["hwnd"] = window["hwnd"]
    if rect_given:
        params["rect"] = _parse_rect(args["rect"])
    if monitor_given:
        params["monitor"] = _opt_number(args["monitor"], "monitor")
    return params


def _run_capture(ctx, args: dict[str, Any], output: Path, *,
                 window: dict[str, Any] | None = None) -> dict[str, Any]:
    output.parent.mkdir(parents=True, exist_ok=True)
    params = _capture_params(ctx, args, output, window=window)
    data = ctx.exec("screen.capture", params)
    return dict(data) if isinstance(data, dict) else {}


# ---------------------------------------------------------------------------
# system / config
# ---------------------------------------------------------------------------

def system_ping(_args: dict[str, Any], ctx) -> dict[str, Any]:
    return {"pong": True, "version": ctx.runtime.version, "python": ctx.runtime.python_version,
            "startedAt": ctx.runtime.started_at}


def system_doctor(_args: dict[str, Any], ctx) -> dict[str, Any]:
    return ctx.runtime._doctor_report()


def config_get(_args: dict[str, Any], ctx) -> dict[str, Any]:
    return ctx.config()


def config_set(args: dict[str, Any], ctx) -> dict[str, Any]:
    if isinstance(args.get("patch"), dict):
        patch = args["patch"]
    elif isinstance(args.get("key"), str) and args["key"]:
        parts = [p for p in args["key"].split(".") if p]
        if not parts:
            raise AfError("USAGE_ERROR", "Config key must not be empty")
        patch = {}
        cur = patch
        for part in parts[:-1]:
            nxt: dict[str, Any] = {}
            cur[part] = nxt
            cur = nxt
        cur[parts[-1]] = args.get("value")
    elif args and "key" not in args and "patch" not in args:
        patch = args
    else:
        raise AfError("USAGE_ERROR", "config.set requires patch or key/value")
    return update_config(ctx.runtime.data_dir, patch)


# ---------------------------------------------------------------------------
# windows
# ---------------------------------------------------------------------------

def window_list(args: dict[str, Any], ctx) -> dict[str, Any]:
    visible_only = _opt_bool(args.get("visibleOnly")) or False
    data = ctx.exec("window.list", {"visibleOnly": visible_only})
    return {"windows": list(data.get("windows") or []) if isinstance(data, dict) else []}


def window_info(args: dict[str, Any], ctx) -> dict[str, Any]:
    return resolve_window(ctx, args)


def window_activate(args: dict[str, Any], ctx) -> dict[str, Any]:
    window = resolve_window(ctx, args)
    window = _activate_window(ctx, window)
    return {"hwnd": window["hwnd"], "active": bool(window.get("active")), "window": window}


def window_close(args: dict[str, Any], ctx) -> dict[str, Any]:
    window = resolve_window(ctx, args)
    force = _opt_bool(args.get("force")) or False
    data = ctx.exec("window.close", {"hwnd": window["hwnd"], "force": force})
    closed = data.get("closed", True) if isinstance(data, dict) else True
    return {"hwnd": window["hwnd"], "closed": closed, "window": window}


def window_show(args: dict[str, Any], ctx) -> dict[str, Any]:
    state = str(args.get("state") or "").lower()
    if state not in ("maximize", "minimize", "restore"):
        raise AfError("USAGE_ERROR", f'window.show requires state: maximize | minimize | restore (got "{state or "none"}")')
    window = resolve_window(ctx, args)
    ctx.exec("window.show", {"hwnd": window["hwnd"], "state": state})
    return {"hwnd": window["hwnd"], "state": state, "window": window}


def window_move(args: dict[str, Any], ctx) -> dict[str, Any]:
    x = _req_number(args, "x")
    y = _req_number(args, "y")
    width = _req_number(args, "width")
    height = _req_number(args, "height")
    window = resolve_window(ctx, args)
    ctx.exec("window.move", {"hwnd": window["hwnd"], "x": x, "y": y, "width": width, "height": height})
    return {"hwnd": window["hwnd"], "x": x, "y": y, "width": width, "height": height, "window": window}


def window_tree(args: dict[str, Any], ctx) -> dict[str, Any]:
    window = resolve_window(ctx, args)
    params: dict[str, Any] = {"hwnd": window["hwnd"]}
    depth = _opt_number(args.get("depth"), "depth")
    max_nodes = _opt_number(args.get("maxNodes"), "maxNodes")
    if depth is not None:
        params["depth"] = depth
    if max_nodes is not None:
        params["maxNodes"] = max_nodes
    data = ctx.exec("window.tree", params)
    controls = list(data.get("controls") or []) if isinstance(data, dict) else []
    return {"hwnd": window["hwnd"], "window": window, "controls": controls}


def _opt_int(value: Any, name: str, low: int, high: int) -> int | None:
    number = _opt_number(value, name)
    if number is None:
        return None
    if not number.is_integer():
        raise AfError("USAGE_ERROR", f"{name} must be an integer between {low} and {high}")
    result = int(number)
    if not low <= result <= high:
        raise AfError("USAGE_ERROR", f"{name} must be an integer between {low} and {high}")
    return result


def _is_chromium_window(window: dict[str, Any]) -> bool:
    """Chromium/Electron windows often expose a sparse tree and can stall UIA."""
    window_class = str(window.get("class") or "")
    return window_class.startswith("Chrome_WidgetWin")


def _uia_query_window(ctx, window: dict[str, Any], *, view: Any = None, depth: Any = None,
                      max_nodes: Any = None, timeout_ms: Any = None) -> dict[str, Any]:
    cfg_uia = ((ctx.config().get("observe") or {}).get("uia") or {})
    if view is None:
        view = cfg_uia.get("view", "control")
    if not isinstance(view, str) or view.lower() not in ("control", "content", "raw"):
        raise AfError("USAGE_ERROR", "view must be one of: control, content, raw")
    if depth is None:
        depth = cfg_uia.get("maxDepth", 8)
    if max_nodes is None:
        max_nodes = cfg_uia.get("maxNodes", 500)
    if timeout_ms is None:
        timeout_ms = cfg_uia.get("timeoutMs", 3000)
    depth_int = _opt_int(depth, "depth", 0, 64)
    max_nodes_int = _opt_int(max_nodes, "maxNodes", 1, 5000)
    timeout_int = _opt_int(timeout_ms, "timeoutMs", 100, 30000)
    params = {
        "hwnd": window["hwnd"],
        "view": view.lower(),
        "depth": depth_int,
        "maxNodes": max_nodes_int,
        "timeoutMs": timeout_int,
    }
    exec_timeout = max(15000, timeout_int + 5000)
    if _is_chromium_window(window):
        # A blocked Chromium UIA call holds the serialized hot Runtime; do not
        # let one query occupy it for the full 15-30 s fallback window.
        exec_timeout = min(exec_timeout, 8000)
    try:
        data = ctx.exec("uia.query", params, timeout_ms=exec_timeout)
    except AfError as exc:
        if exc.code != "TIMEOUT" or not _is_chromium_window(window):
            raise
        ctx.warn("uia.query timed out on a Chromium/Electron window; using an empty timedOut "
                 "result. Use screenshot + OCR/layout for this window.")
        return {
            "hwnd": window["hwnd"],
            "view": view.lower(),
            "root": None,
            "nodeCount": 0,
            "truncated": True,
            "timedOut": True,
            "maxDepth": depth_int,
            "maxNodes": max_nodes_int,
            "elapsedMs": exec_timeout,
            "error": exc.to_payload(),
            "hint": "Chromium/Electron UIA timed out. Prefer OCR/layout plus screenshots; "
                    "try a shallow probe (depth=2, maxNodes=50, timeoutMs=1000) only if controls are needed.",
        }
    return data if isinstance(data, dict) else {}


def uia_query(args: dict[str, Any], ctx) -> dict[str, Any]:
    window = resolve_window(ctx, args)
    view = args.get("view")
    depth = args.get("depth") if "depth" in args else args.get("maxDepth")
    max_nodes = args.get("maxNodes")
    timeout_ms = args.get("timeoutMs")
    data = dict(_uia_query_window(
        ctx,
        window,
        view=view,
        depth=depth,
        max_nodes=max_nodes,
        timeout_ms=timeout_ms,
    ))
    data.setdefault("hwnd", window["hwnd"])
    data["window"] = window
    return data


# ---------------------------------------------------------------------------
# processes
# ---------------------------------------------------------------------------

def process_list(args: dict[str, Any], ctx) -> dict[str, Any]:
    params: dict[str, Any] = {}
    name = _opt_string(args.get("name"), "name")
    if name:
        params["name"] = name
    data = ctx.exec("process.list", params)
    return {"processes": list(data.get("processes") or []) if isinstance(data, dict) else []}


def process_start(args: dict[str, Any], ctx) -> dict[str, Any]:
    target = _req_string(args, "path", hint="Pass path=<executable or URI>.")
    cfg = ctx.config()
    require_l2(ctx, cfg, "process.start", target, process_start_candidates(target))
    params: dict[str, Any] = {"path": target}
    if args.get("args") is not None:
        if isinstance(args["args"], (str, list, tuple)):
            params["args"] = args["args"]
        else:
            raise AfError("USAGE_ERROR", "args must be a string or an array of strings")
    if isinstance(args.get("cwd"), str):
        params["cwd"] = args["cwd"]
    shell = _opt_bool(args.get("shell"))
    if shell is not None:
        params["shell"] = shell
    data = ctx.exec("process.start", params)
    return {"pid": data.get("pid") if isinstance(data, dict) else None, "path": target}


def process_kill(args: dict[str, Any], ctx) -> dict[str, Any]:
    cfg = ctx.config()
    pid = _opt_number(args.get("pid"), "pid")
    name = _opt_string(args.get("name"), "name")
    if pid is None and not name:
        raise AfError("USAGE_ERROR", "process.kill requires pid or name")
    if pid is not None:
        data = ctx.exec("process.list", {})
        found = next((p for p in (data.get("processes") or []) if int(p.get("pid", -1)) == int(pid)), None) \
            if isinstance(data, dict) else None
        if not found:
            raise AfError("TARGET_NOT_FOUND", f"No process with pid {pid}",
                          hint="Use Runtime.process.list() to see running processes.", details={"pid": pid})
        proc_name = found.get("name", "")
        require_l2(ctx, cfg, "process.kill", proc_name, process_kill_candidates(proc_name), details={"pid": int(pid)})
        res = ctx.exec("process.kill", {"pid": int(pid)})
        killed = res.get("killed") if isinstance(res, dict) else 0
        return {"pid": int(pid), "name": proc_name, "killed": killed or 0}
    require_l2(ctx, cfg, "process.kill", name, process_kill_candidates(name))
    res = ctx.exec("process.kill", {"name": name})
    killed = res.get("killed") if isinstance(res, dict) else 0
    return {"name": name, "killed": killed or 0}


# ---------------------------------------------------------------------------
# screen / cursor / input / clipboard
# ---------------------------------------------------------------------------

def screen_shot(args: dict[str, Any], ctx) -> dict[str, Any]:
    ensure_data_dirs(ctx.runtime.data_dir)
    output = _resolve_output_path(ctx.runtime, args.get("output"), f"{ctx.trace_id}.png")
    data = _run_capture(ctx, args, output)
    return {**data, "path": data.get("path") or str(output)}


def screen_info(_args: dict[str, Any], ctx) -> Any:
    return ctx.exec("screen.info", {})


def cursor_position(_args: dict[str, Any], ctx) -> Any:
    return ctx.exec("cursor.position", {})


def input_click(args: dict[str, Any], ctx) -> dict[str, Any]:
    x = _opt_number(args.get("x"), "x")
    y = _opt_number(args.get("y"), "y")
    target = args.get("target")
    if isinstance(target, dict):
        x = _opt_number(target.get("x"), "target.x") if x is None else x
        y = _opt_number(target.get("y"), "target.y") if y is None else y
    element = args.get("element")
    element_id = args.get("elementId")
    source_element: dict[str, Any] | None = None
    if isinstance(element, dict):
        source_element = element
    elif element is not None:
        raise AfError("USAGE_ERROR", "element must be an element object from layout.analyze/find/observe")
    if element_id not in (None, ""):
        if not isinstance(element_id, str):
            raise AfError("USAGE_ERROR", "elementId must be a string")
        source_element = ctx.runtime._resolve_element(element_id)
        if source_element is None:
            raise AfError(
                "TARGET_NOT_FOUND",
                f"element id not found: {element_id}",
                hint="Run observe(with_layout=True) or layout.analyze first and use an id from its elements.",
            )
    if source_element is not None and (x is None or y is None):
        screen_x = _opt_number(source_element.get("screenX"), "element.screenX")
        screen_y = _opt_number(source_element.get("screenY"), "element.screenY")
        if screen_x is None or screen_y is None:
            raise AfError(
                "USAGE_ERROR",
                "element has no screen coordinates",
                hint="Analyze a live capture (window/rect/monitor) or pass origin so the element carries screenX/screenY.",
            )
        x = screen_x if x is None else x
        y = screen_y if y is None else y
    if x is None or y is None:
        raise AfError("USAGE_ERROR", "input.click requires x and y, an element, or an elementId")
    button = (_opt_string(args.get("button"), "button") or "left").lower()
    if button not in ("left", "right", "middle"):
        raise AfError("USAGE_ERROR", f'button must be left | right | middle (got "{button}")')
    window = _activate_if_requested(ctx, args)
    params: dict[str, Any] = {"x": x, "y": y, "button": button}
    if _opt_bool(args.get("double")):
        params["double"] = True
    mods = _parse_mods(args.get("mods"))
    if mods:
        params["mods"] = mods
    data = ctx.exec("input.click", params)
    out = {"x": data.get("x", x) if isinstance(data, dict) else x,
           "y": data.get("y", y) if isinstance(data, dict) else y, "button": button}
    if params.get("double"):
        out["double"] = True
    if mods:
        out["mods"] = mods
    if window:
        out["window"] = window
    if source_element is not None:
        out["elementId"] = source_element.get("id")
        out["element"] = {
            key: source_element.get(key)
            for key in ("id", "type", "text", "bbox", "clickable")
            if key in source_element
        }
    return out


def input_scroll(args: dict[str, Any], ctx) -> dict[str, Any]:
    direction = (_opt_string(args.get("direction"), "direction") or "down").strip().lower()
    if direction not in ("up", "down", "left", "right"):
        raise AfError("USAGE_ERROR", 'direction must be up | down | left | right',
                      hint='Use direction="down" and a positive steps value to scroll down.')
    raw_steps = args.get("steps", 1)
    steps = _opt_number(raw_steps, "steps")
    if steps is None:
        steps = 1
    if steps != int(steps) or steps < 1:
        raise AfError("USAGE_ERROR", "steps must be a positive integer",
                      hint="One step equals one standard wheel notch (120 units).")
    step_count = int(steps)
    x = _opt_number(args.get("x"), "x")
    y = _opt_number(args.get("y"), "y")
    if (x is None) != (y is None):
        raise AfError("USAGE_ERROR", "x and y must be provided together")
    window = _activate_if_requested(ctx, args)
    params: dict[str, Any] = {"direction": direction, "steps": step_count}
    if x is not None:
        params["x"] = x
        params["y"] = y
    mods = _parse_mods(args.get("mods"))
    if mods:
        params["mods"] = mods
    data = ctx.exec("input.scroll", params)
    out: dict[str, Any] = {"direction": direction, "steps": step_count}
    if isinstance(data, dict):
        for key in ("delta", "horizontal", "x", "y"):
            if key in data:
                out[key] = data[key]
    if x is not None:
        out.setdefault("x", x)
        out.setdefault("y", y)
    if mods:
        out["mods"] = mods
    if window:
        out["window"] = window
    return out


def input_move(args: dict[str, Any], ctx) -> dict[str, Any]:
    x = _req_number(args, "x")
    y = _req_number(args, "y")
    params: dict[str, Any] = {"x": x, "y": y}
    duration = _opt_number(args.get("durationMs"), "durationMs")
    if duration is not None:
        params["durationMs"] = duration
    data = ctx.exec("input.move", params)
    return {"x": data.get("x", x) if isinstance(data, dict) else x,
            "y": data.get("y", y) if isinstance(data, dict) else y}


def input_drag(args: dict[str, Any], ctx) -> Any:
    if args.get("from") is None or args.get("to") is None:
        raise AfError("USAGE_ERROR", 'input.drag requires "from" and "to" points')
    from_pt = _parse_point(args["from"], "from")
    to_pt = _parse_point(args["to"], "to")
    params: dict[str, Any] = {"from": from_pt, "to": to_pt}
    duration = _opt_number(args.get("durationMs"), "durationMs")
    speed = _opt_number(args.get("speed"), "speed")
    if duration is not None and speed is not None:
        raise AfError("USAGE_ERROR", "provide either durationMs or speed, not both")
    if duration is not None:
        if duration <= 0:
            raise AfError("USAGE_ERROR", "durationMs must be greater than 0")
        params["durationMs"] = duration
    elif speed is not None:
        if speed <= 0:
            raise AfError("USAGE_ERROR", "speed must be greater than 0")
        distance = math.hypot(to_pt["x"] - from_pt["x"], to_pt["y"] - from_pt["y"])
        duration = max(1.0, distance / speed * 1000.0)
        params["durationMs"] = duration
    steps = _opt_number(args.get("steps"), "steps")
    if steps is not None:
        if steps < 1:
            raise AfError("USAGE_ERROR", "steps must be at least 1")
        params["steps"] = steps
    button = _opt_string(args.get("button"), "button")
    if button:
        if button not in ("left", "right"):
            raise AfError("USAGE_ERROR", "drag button must be left | right")
        params["button"] = button
    mods = _parse_mods(args.get("mods"))
    if mods:
        params["mods"] = mods
    data = ctx.exec("input.drag", params)
    return data if data is not None else {"from": from_pt, "to": to_pt}


def input_stroke(args: dict[str, Any], ctx) -> Any:
    raw_points = args.get("points")
    if not isinstance(raw_points, (list, tuple)) or len(raw_points) < 2:
        raise AfError("USAGE_ERROR", "input.stroke requires points as an array of at least two {x,y} points")
    points = [_parse_point(point, f"points[{index}]") for index, point in enumerate(raw_points)]
    params: dict[str, Any] = {"points": points}
    duration = _opt_number(args.get("durationMs"), "durationMs")
    speed = _opt_number(args.get("speed"), "speed")
    if duration is not None and speed is not None:
        raise AfError("USAGE_ERROR", "provide either durationMs or speed, not both")
    if duration is not None:
        if duration <= 0:
            raise AfError("USAGE_ERROR", "durationMs must be greater than 0")
        params["durationMs"] = duration
    elif speed is not None:
        if speed <= 0:
            raise AfError("USAGE_ERROR", "speed must be greater than 0")
        distance = sum(
            math.hypot(points[i + 1]["x"] - points[i]["x"], points[i + 1]["y"] - points[i]["y"])
            for i in range(len(points) - 1)
        )
        params["durationMs"] = max(1.0, distance / speed * 1000.0)
    steps = _opt_number(args.get("steps"), "steps")
    if steps is not None:
        if steps < 1:
            raise AfError("USAGE_ERROR", "steps must be at least 1")
        params["steps"] = steps
    button = _opt_string(args.get("button"), "button")
    if button:
        if button not in ("left", "right"):
            raise AfError("USAGE_ERROR", "stroke button must be left | right")
        params["button"] = button
    mods = _parse_mods(args.get("mods"))
    if mods:
        params["mods"] = mods
    data = ctx.exec("input.stroke", params)
    return data if data is not None else {
        "pointCount": len(points), "start": points[0], "end": points[-1],
    }


def input_key(args: dict[str, Any], ctx) -> dict[str, Any]:
    keys = args.get("keys")
    if not ((isinstance(keys, str) and keys) or
            (isinstance(keys, (list, tuple)) and keys and all(isinstance(k, str) for k in keys))):
        raise AfError("USAGE_ERROR", 'input.key requires keys (e.g. "ctrl+s" or an array of strings)')
    window = _activate_if_requested(ctx, args)
    data = ctx.exec("input.key", {"keys": keys})
    out: dict[str, Any] = {"ok": True}
    if isinstance(data, dict):
        out.update(data)
    if window:
        out["window"] = window
    return out


def input_type(args: dict[str, Any], ctx) -> dict[str, Any]:
    if not isinstance(args.get("text"), str):
        raise AfError("USAGE_ERROR", "input.type requires text")
    params: dict[str, Any] = {"text": args["text"]}
    delay = _opt_number(args.get("delayMs"), "delayMs")
    if delay is not None:
        params["delayMs"] = delay
    window = _activate_if_requested(ctx, args)
    data = ctx.exec("input.type", params)
    out: dict[str, Any] = {"ok": True}
    if isinstance(data, dict):
        out.update(data)
    if window:
        out["window"] = window
    return out


def input_settext(args: dict[str, Any], ctx) -> dict[str, Any]:
    target = args.get("target") if isinstance(args.get("target"), dict) else {}
    text = args.get("text", target.get("value", target.get("text")))
    if not isinstance(text, str):
        raise AfError("USAGE_ERROR", "input.settext requires text")
    combined: dict[str, Any] = {
        "hwnd": args.get("hwnd", target.get("hwnd")),
        "selector": args.get("selector"),
        "window": args.get("window", target.get("window")),
        "process": args.get("process", target.get("process")),
        "title": args.get("title", target.get("title")),
        "titleRegex": args.get("titleRegex", target.get("titleRegex")),
        "index": args.get("index", target.get("index")),
    }
    control_id = _opt_number(args.get("controlId", target.get("controlId")), "controlId")
    control_class = _opt_string(args.get("class", target.get("class")), "class")
    control_text = _opt_string(args.get("controlText", target.get("controlText")), "controlText")
    if control_id is None and control_class is None and control_text is None and "class" in args:
        control_class = _opt_string(args.get("class"), "class")
        control_id = None
    has_control = control_id is not None or control_class is not None or control_text is not None
    window = None
    hwnd = None
    if selector_from_args(combined, ["selector", "window"]):
        window = resolve_window(ctx, combined, ["selector", "window"])
        hwnd = window["hwnd"]
    if has_control:
        if hwnd is None:
            raise AfError("USAGE_ERROR", "A control target requires a window (hwnd or selector)")
        params: dict[str, Any] = {"hwnd": hwnd, "value": text}
        if control_id is not None:
            params["controlId"] = control_id
        if control_class is not None:
            params["class"] = control_class
        if control_text is not None:
            params["text"] = control_text
        data = ctx.exec("control.settext", params)
        out: dict[str, Any] = {"ok": True, "method": "control", "hwnd": hwnd}
        if window:
            out["window"] = window
        if isinstance(data, dict):
            out.update(data)
        return out
    ctx.exec("clipboard.set", {"text": text})
    if hwnd is not None:
        ctx.exec("window.activate", {"hwnd": hwnd})
    ctx.exec("input.key", {"keys": "ctrl+v"})
    out = {"ok": True, "method": "clipboard", "textLength": len(text)}
    if hwnd is not None:
        out["hwnd"] = hwnd
    if window:
        out["window"] = window
    return out


def clipboard_get(_args: dict[str, Any], ctx) -> dict[str, Any]:
    data = ctx.exec("clipboard.get", {})
    return {"text": data.get("text", "") if isinstance(data, dict) else ""}


def clipboard_set(args: dict[str, Any], ctx) -> dict[str, Any]:
    if not isinstance(args.get("text"), str):
        raise AfError("USAGE_ERROR", "clipboard.set requires text")
    ctx.exec("clipboard.set", {"text": args["text"]})
    return {"ok": True}


# ---------------------------------------------------------------------------
# wait / observe
# ---------------------------------------------------------------------------

def _process_name_matches(actual: str | None, wanted: str) -> bool:
    a = (actual or "").lower()
    w = wanted.lower()
    if wildcard_match(w, a):
        return True
    strip = lambda s: s[:-4] if s.endswith(".exe") else s
    return strip(a) == strip(w)


def wait_for(args: dict[str, Any], ctx) -> dict[str, Any]:
    kind = str(args.get("for") or args.get("kind") or "").lower()
    if kind not in ("window", "process", "process-exit", "file", "file-exists"):
        raise AfError("USAGE_ERROR", f'wait.for requires for="window | process | process-exit | file" (got "{kind or "none"}")')
    cfg = ctx.config()
    timeout_ms = _opt_number(args.get("timeoutMs", args.get("timeout")), "timeoutMs")
    if timeout_ms is None:
        timeout_ms = cfg["defaultTimeoutMs"]
    interval_ms = max(25.0, _opt_number(args.get("intervalMs", args.get("interval")), "intervalMs") or 200)
    started = time.monotonic()
    deadline = started + timeout_ms / 1000.0
    selector = None
    wanted_name = None
    wanted_pid = None
    wanted_path = None
    if kind == "window":
        selector = selector_from_args({
            "match": args.get("match"), "selector": args.get("selector"), "hwnd": args.get("hwnd"),
            "process": args.get("process"), "class": args.get("class"), "title": args.get("title"),
            "titleRegex": args.get("titleRegex"), "index": args.get("index"),
        }, ["match", "selector"])
        if not selector:
            raise AfError("USAGE_ERROR", "wait.for window requires a selector")
        if selector.get("titleRegex") is not None:
            try:
                re.compile(selector["titleRegex"], re.IGNORECASE)
            except re.error as exc:
                raise AfError("USAGE_ERROR", f"Invalid title regex: {selector['titleRegex']}", hint=str(exc)) from exc
    elif kind in ("process", "process-exit"):
        wanted_name = _opt_string(args.get("name"), "name")
        wanted_pid = _opt_number(args.get("pid"), "pid")
        if not wanted_name and wanted_pid is None:
            raise AfError("USAGE_ERROR", f"wait.for {kind} requires name or pid")
    else:
        wanted_path = _opt_string(args.get("path"), "path")
        if not wanted_path:
            raise AfError("USAGE_ERROR", "wait.for file requires path")

    def condition_summary() -> dict[str, Any]:
        if kind == "window":
            return {"selector": selector}
        if kind in ("file", "file-exists"):
            return {"path": wanted_path}
        return {"name": wanted_name, "pid": wanted_pid}

    def check():
        if kind == "window":
            windows = list_windows(ctx, True)
            matches = filter_windows(windows, selector or {})
            if selector and selector.get("index") is None and len(matches) > 1:
                primary = [w for w in matches if w.get("visible") is not False and not w.get("minimized")
                           and (w.get("width") or 0) > 0 and (w.get("height") or 0) > 0]
                if primary:
                    matches = primary
            index = selector.get("index", 0) if selector else 0
            if len(matches) > index:
                w = matches[index]
                return {"found": True, "hwnd": w.get("hwnd"), "window": w}
            return None
        if kind in ("file", "file-exists"):
            return {"found": True, "path": wanted_path} if wanted_path and Path(wanted_path).exists() else None
        params: dict[str, Any] = {}
        if wanted_name:
            params["name"] = wanted_name
        data = ctx.exec("process.list", params)
        procs = list(data.get("processes") or []) if isinstance(data, dict) else []
        if wanted_pid is not None:
            procs = [p for p in procs if int(p.get("pid", -1)) == int(wanted_pid)]
        if wanted_name:
            procs = [p for p in procs if _process_name_matches(p.get("name"), wanted_name)]
        running = len(procs) > 0
        if kind == "process" and running:
            return {"found": True, "processes": procs}
        if kind == "process-exit" and not running:
            return {"exited": True, "name": wanted_name, "pid": wanted_pid, "processes": []}
        return None

    while True:
        if ctx.stopped:
            raise AfError("STOPPED", "Operation stopped while waiting",
                          details={"for": kind, "elapsedMs": int((time.monotonic() - started) * 1000), **condition_summary()})
        result = check()
        if result is not None:
            elapsed = int((time.monotonic() - started) * 1000)
            return {**result, "elapsedMs": elapsed}
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        ctx.wait(min(interval_ms / 1000.0, remaining))
    elapsed = int((time.monotonic() - started) * 1000)
    raise AfError("TIMEOUT", f"Timed out after {elapsed}ms waiting for {kind}",
                  hint="Increase timeoutMs, or check the target condition.",
                  details={"for": kind, "elapsedMs": elapsed, "timeoutMs": timeout_ms, **condition_summary()})


def _layout_flag(value: Any, default: bool = True) -> bool:
    flag = _opt_bool(value)
    return default if flag is None else flag


def _layout_label_proximity(args: dict[str, Any]) -> float:
    value = _opt_number(args.get("labelProximityPx", args.get("layoutLabelProximityPx")),
                        "labelProximityPx")
    return DEFAULT_LABEL_PROXIMITY_PX if value is None else value


def observe(args: dict[str, Any], ctx) -> dict[str, Any]:
    snapshot: dict[str, Any] = {"capturedAt": _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")}
    sel = selector_from_args(args, ["selector", "window"])
    window = None
    if sel:
        window = resolve_window(ctx, args, ["selector", "window"])
    else:
        try:
            windows = list_windows(ctx, True)
            window = next((w for w in windows if w.get("active") is True), None)
        except Exception as exc:
            ctx.warn(f"Could not determine active window: {exc}")
    if window:
        snapshot["window"] = window
    # Explicit rect/monitor capture a screen region, not the active window.
    # Otherwise observe keeps its original behavior and captures the window.
    capture_window = window if (sel or (args.get("rect") is None and args.get("monitor") is None)) else None

    def capture_live(output: Path) -> dict[str, Any]:
        return _run_capture(ctx, args, output, window=capture_window)

    captured: dict[str, Any] = {}

    def capture_image() -> tuple[str, dict[str, float] | None]:
        if captured.get("path"):
            return str(captured["path"]), captured.get("origin")
        output = _resolve_output_path(
            ctx.runtime, args.get("output", args.get("screenshotOutput")), f"{ctx.trace_id}.png")
        shot = capture_live(output)
        path = str(shot.get("path") or output)
        origin = None
        if "x" in shot and "y" in shot:
            origin = {"x": float(shot["x"]), "y": float(shot["y"])}
        captured["path"] = path
        captured["origin"] = origin
        return path, origin

    def visual_image() -> tuple[str, dict[str, float] | None]:
        shot = snapshot.get("screenshot")
        if isinstance(shot, dict) and shot.get("path"):
            origin = None
            if "x" in shot and "y" in shot:
                origin = {"x": float(shot["x"]), "y": float(shot["y"])}
            return str(shot["path"]), origin
        return capture_image()

    if _opt_bool(args.get("withTree")):
        if not window:
            ctx.warn("withTree requested but no target window was resolved; controls omitted.")
        else:
            params: dict[str, Any] = {"hwnd": window["hwnd"]}
            depth = _opt_number(args.get("depth"), "depth")
            max_nodes = _opt_number(args.get("maxNodes"), "maxNodes")
            if depth is not None:
                params["depth"] = depth
            if max_nodes is not None:
                params["maxNodes"] = max_nodes
            try:
                data = ctx.exec("window.tree", params)
                snapshot["controls"] = list(data.get("controls") or []) if isinstance(data, dict) else []
            except Exception as exc:
                ctx.warn(f"window.tree failed: {exc}")
    want_screenshot = bool(_opt_bool(args.get("withScreenshot")) or _opt_bool(args.get("screen")) or _opt_bool(args.get("screenshot")))
    if want_screenshot:
        output = _resolve_output_path(ctx.runtime, args.get("output", args.get("screenshotOutput")), f"{ctx.trace_id}.png")
        shot = capture_live(output)
        snapshot["screenshot"] = {**shot, "path": shot.get("path") or str(output)}
    if _opt_bool(args.get("withUia")):
        if not window:
            ctx.warn("withUia requested but no target window was resolved; uia omitted.")
        else:
            try:
                snapshot["uia"] = _uia_query_window(
                    ctx,
                    window,
                    view=args.get("uiaView"),
                    depth=args.get("uiaDepth"),
                    max_nodes=args.get("uiaMaxNodes"),
                    timeout_ms=args.get("uiaTimeoutMs"),
                )
            except Exception as exc:
                ctx.warn(f"UIA observation failed: {exc}")
    want_ocr = bool(_opt_bool(args.get("withOcr")))
    want_layout = bool(_opt_bool(args.get("withLayout")))
    if want_ocr or want_layout:
        image_path, visual_origin = visual_image()
        ocr_result = None
        if want_ocr:
            try:
                ocr_result = read_image_text(image_path)
                snapshot["ocr"] = {"image": image_path, **ocr_result}
                if visual_origin:
                    snapshot["ocr"]["origin"] = visual_origin
            except Exception as exc:
                ctx.warn(f"withOcr failed: {exc}")
        if want_layout:
            try:
                scene = analyze_layout(
                    image_path,
                    origin=visual_origin,
                    ocr_result=ocr_result,
                    detect_buttons=_layout_flag(args.get("layoutDetectButtons", args.get("detectButtons"))),
                    detect_panels=_layout_flag(args.get("layoutDetectPanels", args.get("detectPanels"))),
                    detect_inputs=_layout_flag(args.get("layoutDetectInputs", args.get("detectInputs"))),
                    label_proximity_px=_layout_label_proximity(args),
                    id_prefix=f"{ctx.trace_id[:8]}:",
                )
                scene["id"] = ctx.trace_id[:8]
                snapshot["layout"] = scene
                snapshot["elements"] = scene["elements"]
                snapshot["snapshotId"] = ctx.trace_id
                ctx.runtime._remember_elements(scene["elements"])
            except Exception as exc:
                ctx.warn(f"withLayout failed: {exc}")
    if args.get("detectDesc"):
        ctx.warn("Open-vocabulary detectDesc is not implemented; use Runtime.detect.find(classes=[...]) instead.")
    if _opt_bool(args.get("withDetect")):
        try:
            shot = snapshot.get("screenshot")
            if isinstance(shot, dict) and shot.get("path"):
                detect_image = str(shot["path"])
                detect_origin = None
                if "x" in shot and "y" in shot:
                    detect_origin = {"x": float(shot["x"]), "y": float(shot["y"])}
            else:
                detect_image, detect_origin = capture_image()
            observe_detect = ((ctx.config().get("observe") or {}).get("detect") or {})
            detect_args = {
                "conf": observe_detect.get("minConf", 0.3),
                "iou": observe_detect.get("nmsIou", 0.45),
                "maxResults": observe_detect.get("maxResults", 50),
            }
            if args.get("detectClasses") is not None:
                detect_args["classes"] = args.get("detectClasses")
            detected = _run_detection(ctx, detect_image, detect_origin, detect_args)
            snapshot["detections"] = detected["detections"]
            snapshot["detectModel"] = detected["model"]
        except Exception as exc:
            ctx.warn(f"withDetect failed: {exc}")
    tpl = args.get("withTemplates")
    if tpl:
        names = _template_names(tpl)
        if not names:
            ctx.warn("withTemplates must be a template name or a list of names; templates field omitted.")
        else:
            screenshot = snapshot.get("screenshot")
            try:
                if isinstance(screenshot, dict) and screenshot.get("path"):
                    template_image = str(screenshot["path"])
                    template_origin = None
                    if "x" in screenshot and "y" in screenshot:
                        template_origin = {"x": float(screenshot["x"]), "y": float(screenshot["y"])}
                else:
                    template_image, template_origin = capture_image()
                threshold = float(_opt_number(args.get("templateThreshold"), "templateThreshold") or 0.85)
                results = []
                for name in names:
                    try:
                        tpl_path = _resolve_template_path(ctx.runtime, name)
                        matched = match_template(template_image, tpl_path, threshold=threshold,
                                                 origin=template_origin)
                        results.append({"template": name, **matched})
                    except Exception as exc:
                        ctx.warn(f"template '{name}' failed: {exc}")
                snapshot["templates"] = results
            except Exception as exc:
                ctx.warn(f"withTemplates failed: {exc}")
    return snapshot


def _observe_unavailable(command: str, _args: dict[str, Any] | None = None, _ctx=None):
    raise AfError("OBSERVE_UNAVAILABLE", f"{command} is not available: observation service not enabled/implemented",
                  hint="Use Runtime.observe(), Runtime.image, or Runtime.ocr for current observation support.",
                  details={"command": command})


# ---------------------------------------------------------------------------
# trace
# ---------------------------------------------------------------------------

def trace_list(args: dict[str, Any], ctx) -> dict[str, Any]:
    limit = _opt_number(args.get("limit"), "limit") or 20
    limit_int = min(500, max(1, int(limit)))
    traces = ctx.runtime.trace_store.recent(limit_int)
    return {"traces": traces, "count": len(traces), "limit": limit_int}


def trace_show(args: dict[str, Any], ctx) -> dict[str, Any]:
    trace_id = _req_string(args, "traceId", hint="Pass trace_id=<id>.")
    entries = ctx.runtime.trace_store.find(trace_id)
    if not entries:
        raise AfError("TARGET_NOT_FOUND", f"Trace not found: {trace_id}",
                      hint="Use Runtime.traces.recent() to see recent trace IDs.", details={"traceId": trace_id})
    return {"traceId": trace_id, "count": len(entries), "entries": entries}


def trace_export(args: dict[str, Any], ctx) -> dict[str, Any]:
    trace_id = _req_string(args, "traceId")
    output = _opt_string(args.get("output"), "output")
    return ctx.runtime.trace_store.export(trace_id, output)


# ---------------------------------------------------------------------------
# vision
# ---------------------------------------------------------------------------

def _vision_origin(args: dict[str, Any]) -> dict[str, float] | None:
    try:
        return parse_origin(args.get("origin"))
    except AfError as exc:
        raise AfError("USAGE_ERROR", "origin must be {x,y}, [x,y], or 'x,y'") from exc


def _capture_if_needed(args: dict[str, Any], ctx) -> tuple[str, dict[str, float] | None]:
    given = args.get("image") or args.get("path")
    if isinstance(given, str) and given:
        return _resolve_image_path(ctx.runtime, given), None
    output = _resolve_output_path(ctx.runtime, args.get("output"), f"{ctx.trace_id}.png")
    shot = _run_capture(ctx, args, output)
    path = shot.get("path") or str(output)
    origin = None
    if "x" in shot and "y" in shot:
        origin = {"x": float(shot["x"]), "y": float(shot["y"])}
    return str(path), origin


def image_info(args: dict[str, Any], ctx) -> dict[str, Any]:
    img = load_image(_resolve_image_path(ctx.runtime, args.get("image") or args.get("path")))
    return {"image": img.path, "width": img.width, "height": img.height}


def image_color_sample(args: dict[str, Any], ctx) -> dict[str, Any]:
    img = load_image(_resolve_image_path(ctx.runtime, args.get("image") or args.get("path")))
    mode = args.get("mode") if isinstance(args.get("mode"), str) else None
    if mode and mode.lower() not in ("point", "center", "average", "dominant"):
        raise AfError("USAGE_ERROR", f'unknown sample mode "{mode}"',
                      hint="Use point | center | average | dominant.")
    return sample_color(img, x=_opt_number(args.get("x"), "x"), y=_opt_number(args.get("y"), "y"),
                        mode=mode, rect=args.get("rect"))


def image_color_find(args: dict[str, Any], ctx) -> dict[str, Any]:
    img = load_image(_resolve_image_path(ctx.runtime, args.get("image") or args.get("path")))
    color = args.get("color", args.get("hex"))
    if color is None:
        raise AfError("USAGE_ERROR", "color is required")
    origin = _vision_origin(args)
    res = find_color(img, color=color, tolerance=_opt_number(args.get("tolerance"), "tolerance"),
                     rect=args.get("rect"), occurrence=_opt_number(args.get("occurrence"), "occurrence"),
                     origin=origin, max_components=_opt_number(args.get("maxComponents"), "maxComponents"))
    out: dict[str, Any] = dict(res)
    if res.get("found"):
        out["x"] = res.get("screenX", res.get("imageX"))
        out["y"] = res.get("screenY", res.get("imageY"))
    else:
        for key in ("x", "y", "imageX", "imageY", "screenX", "screenY", "bbox", "screenBbox"):
            out[key] = None
    return out


def _ocr_inputs(args: dict[str, Any], ctx) -> tuple[str, dict[str, float] | None, Any]:
    given = args.get("image") or args.get("path")
    if isinstance(given, str) and given:
        return _resolve_image_path(ctx.runtime, given), _vision_origin(args), args.get("rect")
    image, cap_origin = _capture_if_needed(args, ctx)
    return image, _vision_origin(args) or cap_origin, None


def _ocr_options(args: dict[str, Any]) -> dict[str, Any]:
    contrast = _opt_number(args.get("contrast"), "contrast")
    threshold = _opt_number(args.get("threshold"), "threshold")
    return {
        "backend": args.get("backend") if isinstance(args.get("backend"), str) else None,
        "scale": args.get("scale", args.get("upscale", 1.0)),
        "grayscale": bool(_opt_bool(args.get("grayscale"))),
        "contrast": 1.0 if contrast is None else contrast,
        "sharpen": bool(_opt_bool(args.get("sharpen"))),
        "threshold": threshold,
    }


def ocr_read(args: dict[str, Any], ctx) -> dict[str, Any]:
    image, origin, ocr_rect = _ocr_inputs(args, ctx)
    result = read_image_text(image, args.get("lang"), rect=ocr_rect, **_ocr_options(args))
    out: dict[str, Any] = {"image": image}
    if origin:
        out["origin"] = origin
    out.update({"lang": result["lang"], "width": result["width"], "height": result["height"],
                "lines": result["lines"], "boxes": result["boxes"], "text": result["text"],
                "backend": result["backend"], "preprocess": result["preprocess"]})
    return out


def _ocr_match_view(match: dict[str, Any], origin: dict[str, float] | None) -> dict[str, Any]:
    """Return one OCR match with stable text/bbox aliases and screen coordinates."""
    item = dict(match)
    item.setdefault("text", item.get("lineText") or item.get("match") or "")
    item.setdefault("lineText", item.get("text", ""))
    item.setdefault("bbox", {"x": item["x"], "y": item["y"],
                             "width": item["width"], "height": item["height"]})
    if origin:
        item["origin"] = dict(origin)
        item["screenX"] = origin["x"] + item["centerX"]
        item["screenY"] = origin["y"] + item["centerY"]
        item["screenBbox"] = {"x": origin["x"] + item["x"], "y": origin["y"] + item["y"],
                              "width": item["width"], "height": item["height"]}
    return item


def ocr_find(args: dict[str, Any], ctx) -> dict[str, Any]:
    pattern = args.get("text") or args.get("pattern")
    if not isinstance(pattern, str) or not pattern:
        raise AfError("USAGE_ERROR", "text is required")
    image, origin, ocr_rect = _ocr_inputs(args, ctx)
    result = read_image_text(image, args.get("lang"), rect=ocr_rect, **_ocr_options(args))
    regex = bool(_opt_bool(args.get("regex")))
    case_sensitive = bool(_opt_bool(args.get("caseSensitive")))
    matches = find_ocr_matches(result, pattern, regex=regex, case_sensitive=case_sensitive,
                               occurrence=1, max_results=200)
    matches = [_ocr_match_view(match, origin) for match in matches]
    occurrence = max(1, int(_opt_number(args.get("occurrence"), "occurrence") or 1))
    match = matches[occurrence - 1] if occurrence - 1 < len(matches) else None
    base: dict[str, Any] = {"image": image}
    if origin:
        base["origin"] = origin
    base.update({"found": match is not None, "occurrence": occurrence, "total": len(matches), "matches": matches})
    if match:
        base["imageX"] = match["centerX"]
        base["imageY"] = match["centerY"]
        base["bbox"] = {"x": match["x"], "y": match["y"], "width": match["width"], "height": match["height"]}
        if origin:
            base["screenX"] = origin["x"] + match["centerX"]
            base["screenY"] = origin["y"] + match["centerY"]
            base["screenBbox"] = {"x": origin["x"] + match["x"], "y": origin["y"] + match["y"],
                                  "width": match["width"], "height": match["height"]}
        base["x"] = base.get("screenX", base.get("imageX"))
        base["y"] = base.get("screenY", base.get("imageY"))
    else:
        for key in ("imageX", "imageY", "screenX", "screenY", "bbox", "screenBbox", "x", "y"):
            base[key] = None
    return base


def _run_detection(ctx, image: str, origin: dict[str, float] | None,
                   args: dict[str, Any]) -> dict[str, Any]:
    classes = args.get("classes")
    if isinstance(classes, str) and not classes.strip():
        classes = None
    conf = args.get("conf", args.get("confidence", args.get("minConf")))
    iou = args.get("iou", args.get("nmsIou"))
    max_results = args.get("maxResults", args.get("max_results"))
    result = ctx.runtime._detector.find(
        image,
        model=args.get("model") if isinstance(args.get("model"), str) else None,
        classes=classes,
        conf=_opt_number(conf, "conf"),
        iou=_opt_number(iou, "iou"),
        max_results=int(_opt_number(max_results, "maxResults")) if max_results is not None else None,
    )
    out: dict[str, Any] = {"image": image}
    if origin:
        out["origin"] = origin
    out.update(result)
    for det in out["detections"]:
        if origin:
            bbox = det["bbox"]
            det["screenBbox"] = {"x": origin["x"] + bbox["x"], "y": origin["y"] + bbox["y"],
                                 "width": bbox["width"], "height": bbox["height"]}
            det["screenX"] = origin["x"] + det["imageX"]
            det["screenY"] = origin["y"] + det["imageY"]
            det["x"], det["y"] = det["screenX"], det["screenY"]
        else:
            det["x"], det["y"] = det["imageX"], det["imageY"]
    return out


def detect_find(args: dict[str, Any], ctx) -> dict[str, Any]:
    image, cap_origin = _capture_if_needed(args, ctx)
    origin = _vision_origin(args) or cap_origin
    return _run_detection(ctx, image, origin, args)


def detect_models(args: dict[str, Any], ctx) -> dict[str, Any]:
    return ctx.runtime._detector.models()


def _layout_scene(args: dict[str, Any], ctx) -> dict[str, Any]:
    given = args.get("image") or args.get("path")
    if isinstance(given, str) and given:
        image_path = _resolve_image_path(ctx.runtime, given)
        origin = _vision_origin(args)
    else:
        image_path, cap_origin = _capture_if_needed(args, ctx)
        origin = _vision_origin(args) or cap_origin
    scene = analyze_layout(
        image_path,
        origin=origin,
        detect_buttons=_layout_flag(args.get("detectButtons", args.get("layoutDetectButtons"))),
        detect_panels=_layout_flag(args.get("detectPanels", args.get("layoutDetectPanels"))),
        detect_inputs=_layout_flag(args.get("detectInputs", args.get("layoutDetectInputs"))),
        label_proximity_px=_layout_label_proximity(args),
        id_prefix=f"{ctx.trace_id[:8]}:",
    )
    scene["id"] = ctx.trace_id[:8]
    ctx.runtime._remember_elements(scene["elements"])
    return scene


def layout_analyze(args: dict[str, Any], ctx) -> dict[str, Any]:
    return _layout_scene(args, ctx)


def layout_find(args: dict[str, Any], ctx) -> dict[str, Any]:
    scene = args.get("scene")
    if scene is None:
        scene = _layout_scene(args, ctx)
    elif not isinstance(scene, dict):
        raise AfError("USAGE_ERROR", "scene must be a layout scene dict returned by layout.analyze/observe")
    text = args.get("text")
    if text is None:
        text = args.get("pattern")
    type_filter = args.get("type")
    if type_filter is None:
        type_filter = args.get("role")
    clickable_arg = args.get("clickable")
    clickable = _opt_bool(clickable_arg) if clickable_arg is not None else None
    matches = find_layout_elements(
        scene.get("elements") or [],
        text=text,
        type=type_filter,
        clickable=clickable,
        min_confidence=_opt_number(args.get("minConfidence", args.get("minConf")), "minConfidence"),
        within=args.get("within"),
        regex=bool(_opt_bool(args.get("regex"))),
        case_sensitive=bool(_opt_bool(args.get("caseSensitive"))),
    )
    occurrence = max(1, int(_opt_number(args.get("occurrence"), "occurrence") or 1))
    max_results = _opt_number(args.get("maxResults"), "maxResults")
    limit = min(500, max(1, int(max_results))) if max_results is not None else 500
    element = matches[occurrence - 1] if occurrence <= len(matches) else None
    base: dict[str, Any] = {
        "found": element is not None,
        "occurrence": occurrence,
        "total": len(matches),
        "matches": matches[:limit],
        "image": scene.get("image"),
        "width": scene.get("width"),
        "height": scene.get("height"),
    }
    if scene.get("id"):
        base["sceneId"] = scene.get("id")
    origin = scene.get("origin")
    if origin:
        base["origin"] = origin
    keys = ("id", "type", "text", "label", "clickable", "confidence", "windowId",
            "bbox", "imageX", "imageY", "screenX", "screenY", "screenBbox", "x", "y", "source")
    if element is not None:
        for key in keys:
            if key in element:
                base[key] = element[key]
    else:
        for key in keys:
            base[key] = None
    return base


def _template_names(value: Any) -> list[str]:
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, (list, tuple)):
        return [str(part).strip() for part in value if str(part).strip()]
    return []


def template_list(_args: dict[str, Any], ctx) -> dict[str, Any]:
    root = ctx.runtime.paths["templatesDir"]
    items: list[dict[str, Any]] = []
    if root.exists():
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".bmp", ".webp"):
                continue
            try:
                img = load_image(path)
                width, height = img.width, img.height
            except Exception:
                width = height = None
            items.append({
                "name": path.stem,
                "file": path.name,
                "path": str(path.resolve()),
                "width": width,
                "height": height,
                "size": path.stat().st_size,
            })
    return {"templatesDir": str(root), "templates": items, "count": len(items)}


def template_capture(args: dict[str, Any], ctx) -> dict[str, Any]:
    """Crop an existing image, or capture the live desktop, as a PNG template."""
    given = args.get("image") or args.get("path")
    if isinstance(given, str) and given:
        image_path = _resolve_image_path(ctx.runtime, given)
        output = _template_output_path(ctx.runtime, args, f"template-{ctx.trace_id}.png")
        origin = _vision_origin(args)
        rect = args.get("rect")
        result = save_template_crop(image_path, rect, output)
        if origin:
            result["origin"] = origin
        return result

    output = _template_output_path(ctx.runtime, args, f"template-{ctx.trace_id}.png")
    shot = _run_capture(ctx, args, output)
    path = shot.get("path") or str(output)
    result: dict[str, Any] = {
        "path": path,
        "width": shot.get("width"),
        "height": shot.get("height"),
        "template": {"path": path, "width": shot.get("width"), "height": shot.get("height")},
    }
    if "x" in shot and "y" in shot:
        result["origin"] = {"x": float(shot["x"]), "y": float(shot["y"])}
    if args.get("rect") is not None:
        result["rect"] = _parse_rect(args["rect"])
    return result


def template_match(args: dict[str, Any], ctx) -> dict[str, Any]:
    given = args.get("image") or args.get("path")
    if isinstance(given, str) and given:
        image = _resolve_image_path(ctx.runtime, given)
        cap_origin = None
        search_rect = args.get("rect")
    else:
        image, cap_origin = _capture_if_needed(args, ctx)
        search_rect = None
    origin = _vision_origin(args) or cap_origin
    template_path = _resolve_template_path(ctx.runtime, args.get("template") or args.get("name"))
    threshold = float(_opt_number(args.get("threshold"), "threshold") if args.get("threshold") is not None else 0.8)
    max_results = int(_opt_number(args.get("maxResults"), "maxResults") or 20)
    nms_iou = float(_opt_number(args.get("nmsIou"), "nmsIou") if args.get("nmsIou") is not None else 0.3)
    occurrence = int(_opt_number(args.get("occurrence"), "occurrence") or 1)
    matcher_name = args.get("matcher")
    if matcher_name not in (None, "", "builtin"):
        if not isinstance(matcher_name, str):
            raise AfError("USAGE_ERROR", "matcher must be a registered template matcher name")
        callback = ctx.runtime.callbacks._resolve("template_matcher", matcher_name)
        params = args.get("matcherParams")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            raise AfError("USAGE_ERROR", "matcherParams must be an object")
        return match_template_with_callback(
            callback,
            matcher_name=matcher_name,
            image_path=image,
            template_path=template_path,
            threshold=threshold,
            scales=args.get("scales"),
            rect=search_rect,
            origin=origin,
            max_results=max_results,
            nms_iou=nms_iou,
            occurrence=occurrence,
            callback_params=params,
        )
    return match_template(
        image,
        template_path,
        threshold=threshold,
        scales=args.get("scales"),
        rect=search_rect,
        origin=origin,
        max_results=max_results,
        nms_iou=nms_iou,
        occurrence=occurrence,
    )


def template_import(args: dict[str, Any], ctx) -> dict[str, Any]:
    source = _resolve_image_path(ctx.runtime, args.get("image") or args.get("path"))
    img = load_image(source)
    output = _template_output_path(ctx.runtime, args, Path(source).name)
    output.parent.mkdir(parents=True, exist_ok=True)
    if Path(source).resolve() != output:
        shutil.copyfile(source, output)
    return {
        "image": {"path": img.path, "width": img.width, "height": img.height},
        "template": {"path": str(output), "width": img.width, "height": img.height},
        "path": str(output),
        "width": img.width,
        "height": img.height,
    }


def detect_desc_unavailable(command: str, _args: dict[str, Any] | None = None, _ctx=None):
    raise AfError("OBSERVE_UNAVAILABLE",
                  f"{command} (open-vocabulary detection) is not available in this build",
                  hint="Use Runtime.detect.find(classes=[...]) with a YOLO COCO class, or Runtime.ocr for text.")


def register_core_handlers(runtime) -> None:
    handlers = {
        "system.ping": system_ping,
        "system.doctor": system_doctor,
        "config.get": config_get,
        "config.set": config_set,
        "window.list": window_list,
        "window.info": window_info,
        "window.activate": window_activate,
        "window.close": window_close,
        "window.show": window_show,
        "window.move": window_move,
        "window.tree": window_tree,
        "uia.query": uia_query,
        "process.list": process_list,
        "process.start": process_start,
        "process.kill": process_kill,
        "screen.shot": screen_shot,
        "screen.info": screen_info,
        "cursor.position": cursor_position,
        "input.click": input_click,
        "input.scroll": input_scroll,
        "input.move": input_move,
        "input.drag": input_drag,
        "input.stroke": input_stroke,
        "input.key": input_key,
        "input.type": input_type,
        "input.settext": input_settext,
        "clipboard.get": clipboard_get,
        "clipboard.set": clipboard_set,
        "wait.for": wait_for,
        "observe": observe,
        "detect.all": detect_find,
        "detect.find": detect_find,
        "detect.models": detect_models,
        "detect.desc": detect_desc_unavailable,
        "layout.analyze": layout_analyze,
        "layout.find": layout_find,
        "template.list": template_list,
        "template.capture": template_capture,
        "template.match": template_match,
        "template.import": template_import,
        "trace.list": trace_list,
        "trace.show": trace_show,
        "trace.export": trace_export,
    }
    runtime._handlers.update(handlers)


def register_vision_handlers(runtime) -> None:
    runtime._handlers.update({
        "image.info": image_info,
        "image.color.sample": image_color_sample,
        "image.color.find": image_color_find,
        "ocr.read": ocr_read,
        "ocr.find": ocr_find,
    })
