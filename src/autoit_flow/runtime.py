"""Runtime object and the public Python API namespaces."""

from __future__ import annotations

import datetime as _dt
import json
import os
import platform
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .config import (
    detect_autoit_path,
    ensure_data_dirs,
    get_data_dir,
    load_config,
    resolve_autoit_path,
    update_config,
)
from .assets import bundled_autoit_path, bundled_skill_dir
from .callbacks import CallbackAPI
from .detect import DetectionEngine
from .errors import AfError
from .executor import ExecutorClient, default_dispatch_script
from .handlers import register_core_handlers, register_vision_handlers
from .traces import TraceStore, summarize_trace_data
from .watch import WatchAPI

VERSION = "0.8.1"


class RequestContext:
    """Per-call context passed to command handlers."""

    def __init__(self, runtime: "Runtime", trace_id: str):
        self.runtime = runtime
        self.trace_id = trace_id
        self.warnings: list[str] = []
        self.audits: list[dict[str, Any]] = []

    @property
    def stopped(self) -> bool:
        return self.runtime._stop_event.is_set()

    def warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)

    def audit(self, record: dict[str, Any]) -> None:
        self.audits.append(record)

    def config(self) -> dict[str, Any]:
        return self.runtime.get_config()

    def exec(self, command: str, params: dict[str, Any] | None = None, *, timeout_ms: int | None = None) -> Any:
        return self.runtime._exec(command, params or {}, timeout_ms=timeout_ms)

    def wait(self, seconds: float) -> None:
        self.runtime._stop_event.wait(max(0.0, seconds))


class Runtime:
    """An AutoIt Flow runtime.

    The runtime object itself owns configuration, the AutoIt executor and
    traces.
    """

    def __init__(self, *, data_dir: str | Path | None = None, autoit_path: str | None = None,
                 config: dict[str, Any] | None = None, timeout_ms: int | None = None):
        self.version = VERSION
        self.python_version = platform.python_version()
        self.data_dir = get_data_dir(data_dir)
        self.paths = ensure_data_dirs(self.data_dir)
        self.started_at = _now_iso()
        self._stop_event = threading.Event()
        self._autoit_override = autoit_path
        self._timeout_ms = timeout_ms
        self._executor: ExecutorClient | None = None
        self._executor_key: tuple[str, str] | None = None
        self._handlers: dict[str, Any] = {}
        self._watches: list[Any] = []
        self._elements: dict[str, dict[str, Any]] = {}
        self._elements_lock = threading.Lock()
        if config:
            update_config(self.data_dir, config)
        self._detector = DetectionEngine(self)
        self.trace_store = TraceStore(self.data_dir)
        register_core_handlers(self)
        register_vision_handlers(self)
        self.windows = WindowsAPI(self)
        self.process = ProcessAPI(self)
        self.screen = ScreenAPI(self)
        self.cursor = CursorAPI(self)
        self.input = InputAPI(self)
        self.clipboard = ClipboardAPI(self)
        self.wait = WaitAPI(self)
        self.image = ImageAPI(self)
        self.ocr = OcrAPI(self)
        self.detect = DetectAPI(self)
        self.layout = LayoutAPI(self)
        self.callbacks = CallbackAPI(self)
        self.template = TemplateAPI(self)
        self.uia = UiaAPI(self)
        self.watch = WatchAPI(self)
        self.config = ConfigAPI(self)
        self.traces = TracesAPI(self)
        self.trace = self.traces
        self.last_trace_id: str | None = None

    # -- lifecycle ---------------------------------------------------------

    def close(self) -> None:
        self._stop_event.set()
        for watcher in list(self._watches):
            try:
                if hasattr(watcher, "close"):
                    watcher.close()
                else:
                    watcher.stop()
            except Exception:
                pass
        self._watches.clear()
        self._detector.close()
        with self._elements_lock:
            self._elements.clear()
        if self._executor is not None:
            self._executor.close()
            self._executor = None
            self._executor_key = None

    def __enter__(self) -> "Runtime":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def stop(self) -> None:
        self._stop_event.set()
        for watcher in list(self._watches):
            try:
                watcher.stop()
            except Exception:
                pass

    # -- configuration / executor -----------------------------------------

    def get_config(self) -> dict[str, Any]:
        return load_config(self.data_dir)

    def action_names(self) -> list[str]:
        return list(self._handlers.keys())

    # -- snapshot element registry -----------------------------------------

    def _remember_elements(self, elements: list[dict[str, Any]], *, limit: int = 2000) -> None:
        """Register layout elements (by id) so input.click(element_id=...) can resolve them."""
        with self._elements_lock:
            for element in elements:
                element_id = element.get("id")
                if not isinstance(element_id, str) or not element_id:
                    continue
                self._elements.pop(element_id, None)
                self._elements[element_id] = dict(element)
            while len(self._elements) > limit:
                del self._elements[next(iter(self._elements))]

    def _resolve_element(self, element_id: str) -> dict[str, Any] | None:
        with self._elements_lock:
            element = self._elements.get(element_id)
            return dict(element) if element is not None else None

    def skill_dir(self) -> str:
        """Return the bundled Agent skill directory shipped in release wheels."""
        path = bundled_skill_dir()
        if not path.is_dir():
            raise AfError("TARGET_NOT_FOUND", "The Agent skill is not bundled in this installation",
                          hint="Use the offline release wheel, or read docs/skills/autoit-flow in the repository.")
        return str(path)

    def _dispatch_path(self, cfg: dict[str, Any]) -> Path:
        configured = cfg.get("executorScript") or os.environ.get("AF_DISPATCH")
        path = Path(configured).expanduser() if configured else default_dispatch_script()
        if not path.is_absolute():
            path = (Path.cwd() / path).resolve()
        return path

    def _exec(self, command: str, params: dict[str, Any] | None = None, *, timeout_ms: int | None = None) -> Any:
        cfg = self.get_config()
        autoit = resolve_autoit_path(cfg, self._autoit_override)
        dispatch = self._dispatch_path(cfg)
        key = (autoit, str(dispatch))
        if self._executor is None or self._executor_key != key:
            if self._executor is not None:
                self._executor.close()
            self._executor = ExecutorClient(autoit, dispatch, self.paths["tmpDir"],
                                             timeout_ms=15000)
            self._executor_key = key
        return self._executor.call(command, params or {}, timeout_ms=timeout_ms)

    # -- call tracing ------------------------------------------------------

    def call(self, command: str, args: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        """Invoke a registered action by its internal command name and record a trace."""
        merged: dict[str, Any] = {}
        if args:
            if not isinstance(args, dict):
                raise AfError("USAGE_ERROR", "args must be a mapping")
            merged.update(args)
        merged.update(kwargs)
        handler = self._handlers.get(command)
        if handler is None:
            raise AfError("USAGE_ERROR", f"Unknown command: {command}",
                          hint="Use a public Runtime namespace method, or see Runtime.action_names().")
        trace_id = str(uuid.uuid4())
        self.last_trace_id = trace_id
        ctx = RequestContext(self, trace_id)
        started = time.monotonic()
        ok = False
        data: Any = None
        error: dict[str, Any] | None = None
        try:
            data = handler(merged, ctx)
            ok = True
            return data
        except AfError as exc:
            error = exc.to_payload()
            raise
        except Exception as exc:
            error = {"code": "INTERNAL_ERROR", "message": str(exc)}
            raise AfError("INTERNAL_ERROR", str(exc)) from exc
        finally:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            entry: dict[str, Any] = {
                "traceId": trace_id, "ts": _now_iso(), "command": command,
                "args": summarize_trace_data(merged), "ok": ok, "elapsedMs": elapsed_ms,
            }
            if error is not None:
                entry["error"] = error
            if data is not None:
                entry["data"] = summarize_trace_data(data)
            if ctx.warnings:
                entry["warnings"] = list(ctx.warnings)
            if ctx.audits:
                entry["audit"] = list(ctx.audits)
            try:
                self.trace_store.append(entry)
            except Exception:
                pass

    # -- diagnostics -------------------------------------------------------

    def ping(self) -> dict[str, Any]:
        return self.call("system.ping")

    def observe(self, **kwargs: Any) -> dict[str, Any]:
        """Capture a snapshot of the active (or selected) window.

        Supported options mirror the former `observe` command: withTree,
        withScreenshot, withUia, withOcr, withDetect, withTemplates, plus window
        selector fields and snake_case aliases such as with_tree.
        """
        mapping = {
            "with_tree": "withTree", "with_screenshot": "withScreenshot",
            "with_uia": "withUia", "with_ocr": "withOcr", "with_detect": "withDetect",
            "with_layout": "withLayout",
            "with_templates": "withTemplates", "max_nodes": "maxNodes",
            "title_regex": "titleRegex", "class_": "class",
            "screenshot_output": "screenshotOutput", "detect_desc": "detectDesc",
            "detect_classes": "detectClasses",
            "uia_view": "uiaView", "uia_depth": "uiaDepth",
            "uia_max_nodes": "uiaMaxNodes", "uia_timeout_ms": "uiaTimeoutMs",
            "layout_detect_buttons": "layoutDetectButtons",
            "layout_detect_panels": "layoutDetectPanels",
            "layout_detect_inputs": "layoutDetectInputs",
            "layout_label_proximity_px": "layoutLabelProximityPx",
        }
        args: dict[str, Any] = {}
        for key, value in kwargs.items():
            if value is None:
                continue
            args[mapping.get(key, key)] = value
        return self.call("observe", args)

    def doctor(self) -> dict[str, Any]:
        return self.call("system.doctor")

    def _doctor_report(self) -> dict[str, Any]:
        checks: list[dict[str, Any]] = []
        cfg: dict[str, Any]
        config_error: str | None = None
        config_exists = self.paths["configFile"].exists()
        try:
            cfg = self.get_config()
        except Exception as exc:
            config_error = str(exc)
            cfg = {}
        py_ok = os.sys.version_info >= (3, 10)  # type: ignore[attr-defined]
        checks.append({"name": "python", "ok": py_ok,
                       "message": f"Python {self.python_version}" + ("" if py_ok else " (requires >= 3.10)"),
                       "details": {"version": self.python_version, "required": ">=3.10"}})
        autoit = None
        source = "none"
        try:
            if self._autoit_override:
                autoit, source = self._autoit_override, "override"
            elif cfg.get("autoItPath"):
                autoit, source = cfg["autoItPath"], "config"
            else:
                autoit = detect_autoit_path()
                source = "detected" if autoit else "none"
        except Exception:
            pass
        autoit_ok = bool(autoit and Path(autoit).exists())
        bundled_autoit = bundled_autoit_path()
        if autoit_ok and bundled_autoit and Path(autoit).resolve() == bundled_autoit.resolve():
            source = "bundled"
        checks.append({
            "name": "autoItPath", "ok": autoit_ok,
            "message": (f"AutoIt3.exe found ({source}): {autoit}" if autoit_ok else
                        (f"AutoIt3.exe not found at: {autoit}" if autoit else
                         "AutoIt3.exe not found; set config autoItPath or env AF_AUTOIT")),
            "details": {"path": autoit, "source": source},
        })
        data_ok = True
        data_error = None
        probe = self.paths["dataDir"] / f".doctor-{os.getpid()}-{time.time_ns()}.tmp"
        try:
            self.paths["dataDir"].mkdir(parents=True, exist_ok=True)
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except Exception as exc:
            data_ok, data_error = False, str(exc)
            try:
                probe.unlink(missing_ok=True)
            except OSError:
                pass
        checks.append({"name": "dataDirWritable", "ok": data_ok,
                       "message": (f"Data directory writable: {self.paths['dataDir']}" if data_ok
                                   else f"Data directory not writable: {self.paths['dataDir']}"),
                       "details": {"path": str(self.paths["dataDir"]),
                                   **({"error": data_error} if data_error else {})}})
        checks.append({"name": "config", "ok": config_error is None,
                       "message": (f"config.json is invalid: {config_error}" if config_error else
                                   (f"config.json readable: {self.paths['configFile']}" if config_exists else
                                    f"config.json not present (defaults in use): {self.paths['configFile']}")),
                       "details": {"path": str(self.paths["configFile"]), "exists": config_exists,
                                   **({"error": config_error} if config_error else {})}})
        dispatch = self._dispatch_path(cfg)
        script_ok = dispatch.exists()
        checks.append({"name": "executorScript", "ok": script_ok,
                       "message": (f"Executor script present: {dispatch}" if script_ok
                                   else f"Executor script missing: {dispatch}"),
                       "details": {"path": str(dispatch)}})
        try:
            import onnxruntime as ort
            detect_ok = True
            detect_message = f"onnxruntime available: {ort.__version__} (CPUExecutionProvider)"
        except Exception as exc:
            detect_ok = False
            detect_message = f"onnxruntime not available: {exc}"
        checks.append({"name": "detect", "ok": detect_ok, "message": detect_message,
                       "details": {"onnxruntime": detect_ok,
                                   "modelsDir": str(self.paths["modelsDir"]),
                                   "models": self._detector.models()["models"]}})
        try:
            import importlib.metadata as importlib_metadata
            from rapidocr_onnxruntime import RapidOCR  # noqa: F401
            try:
                ocr_version = importlib_metadata.version("rapidocr-onnxruntime")
            except Exception:
                ocr_version = "unknown"
            ocr_ok = True
            ocr_message = f"RapidOCR available: rapidocr-onnxruntime {ocr_version} (bundled PP-OCRv4 ONNX models)"
        except Exception as exc:
            ocr_ok = False
            ocr_message = f"RapidOCR not available: {exc}"
        checks.append({"name": "ocr", "ok": ocr_ok, "message": ocr_message,
                       "details": {"rapidocr": ocr_ok, "backend": "rapidocr",
                                   "models": "bundled"}})
        checks.append({"name": "runtime", "ok": True, "message": "runtime object ready (no daemon)",
                       "details": {"version": self.version, "python": self.python_version,
                                   "startedAt": self.started_at}})
        return {"healthy": all(c["ok"] for c in checks), "checks": checks,
                "summary": {"pythonVersion": self.python_version, "autoItPath": autoit,
                            "dataDir": str(self.paths["dataDir"]), "configPath": str(self.paths["configFile"]),
                            "executorScript": str(dispatch), "version": self.version,
                            "runtime": {"ok": True, "message": "runtime object ready (no daemon)"}}}


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _selector_args(selector: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in selector.items():
        if value is None:
            continue
        if key == "class_":
            out["class"] = value
        elif key == "title_regex":
            out["titleRegex"] = value
        elif key == "visible_only":
            out["visibleOnly"] = value
        elif key in ("selector", "window", "match"):
            out[key] = value
        elif key in ("hwnd", "process", "class", "title", "titleRegex", "index", "targetHwnd"):
            out[key] = value
        else:
            # Unknown keyword: pass it through so handlers can reject or use it.
            out[key] = value
    return out


class WindowsAPI:
    def __init__(self, runtime: Runtime):
        self._rt = runtime

    def list(self, visible_only: bool = False) -> dict[str, Any]:
        return self._rt.call("window.list", {"visibleOnly": visible_only})

    def info(self, **selector: Any) -> dict[str, Any]:
        return self._rt.call("window.info", _selector_args(selector))

    def activate(self, **selector: Any) -> dict[str, Any]:
        return self._rt.call("window.activate", _selector_args(selector))

    def close(self, force: bool = False, **selector: Any) -> dict[str, Any]:
        return self._rt.call("window.close", {**_selector_args(selector), "force": force})

    def show(self, state: str, **selector: Any) -> dict[str, Any]:
        return self._rt.call("window.show", {**_selector_args(selector), "state": state})

    def move(self, x: float, y: float, width: float, height: float, **selector: Any) -> dict[str, Any]:
        return self._rt.call("window.move", {**_selector_args(selector), "x": x, "y": y,
                                             "width": width, "height": height})

    def tree(self, depth: int | None = None, max_nodes: int | None = None, **selector: Any) -> dict[str, Any]:
        args = _selector_args(selector)
        if depth is not None:
            args["depth"] = depth
        if max_nodes is not None:
            args["maxNodes"] = max_nodes
        return self._rt.call("window.tree", args)

    def wait(self, **selector: Any) -> dict[str, Any]:
        args = _selector_args(selector)
        if "title_regex" in selector:
            args["titleRegex"] = selector["title_regex"]
        return self._rt.call("wait.for", {"for": "window", **args})


class ProcessAPI:
    def __init__(self, runtime: Runtime):
        self._rt = runtime

    def list(self, name: str | None = None) -> dict[str, Any]:
        args: dict[str, Any] = {}
        if name is not None:
            args["name"] = name
        return self._rt.call("process.list", args)

    def start(self, path: str, args: str | list[str] | None = None, cwd: str | None = None,
              shell: bool | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"path": path}
        if args is not None:
            payload["args"] = args
        if cwd is not None:
            payload["cwd"] = cwd
        if shell is not None:
            payload["shell"] = shell
        return self._rt.call("process.start", payload)

    def kill(self, pid: int | None = None, name: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if pid is not None:
            payload["pid"] = pid
        if name is not None:
            payload["name"] = name
        return self._rt.call("process.kill", payload)


class ScreenAPI:
    def __init__(self, runtime: Runtime):
        self._rt = runtime

    def shot(self, window: Any = None, rect: Any = None, monitor: int | None = None,
             output: str | None = None, **selector: Any) -> dict[str, Any]:
        args = _selector_args(selector)
        if window is not None:
            args["window"] = window
        if rect is not None:
            args["rect"] = rect
        if monitor is not None:
            args["monitor"] = monitor
        if output is not None:
            args["output"] = output
        return self._rt.call("screen.shot", args)

    def info(self) -> Any:
        return self._rt.call("screen.info", {})


class CursorAPI:
    def __init__(self, runtime: Runtime):
        self._rt = runtime

    def position(self) -> Any:
        return self._rt.call("cursor.position", {})


class InputAPI:
    def __init__(self, runtime: Runtime):
        self._rt = runtime

    def click(self, x: float | None = None, y: float | None = None, button: str = "left",
              double: bool = False, mods: Any = None, window: Any = None, target: Any = None,
              element: Any = None, element_id: str | None = None,
              **selector: Any) -> dict[str, Any]:
        args = _selector_args(selector)
        if x is not None:
            args["x"] = x
        if y is not None:
            args["y"] = y
        if button != "left":
            args["button"] = button
        if double:
            args["double"] = True
        if mods is not None:
            args["mods"] = mods
        if window is not None:
            args["window"] = window
        if target is not None:
            args["target"] = target
        if element is not None:
            args["element"] = element
        if element_id is not None:
            args["elementId"] = element_id
        return self._rt.call("input.click", args)

    def scroll(self, direction: str = "down", steps: int = 1,
               x: float | None = None, y: float | None = None,
               mods: Any = None, window: Any = None, **selector: Any) -> dict[str, Any]:
        """Scroll the mouse wheel at ``(x, y)`` or at the current pointer.

        ``direction`` is up, down, left, or right. Each step is one standard
        wheel notch (120 units). A window selector activates that window first.
        """
        args = _selector_args(selector)
        args["direction"] = direction
        args["steps"] = steps
        if x is not None:
            args["x"] = x
        if y is not None:
            args["y"] = y
        if mods is not None:
            args["mods"] = mods
        if window is not None:
            args["window"] = window
        return self._rt.call("input.scroll", args)

    def move(self, x: float, y: float, duration_ms: int | None = None) -> dict[str, Any]:
        args: dict[str, Any] = {"x": x, "y": y}
        if duration_ms is not None:
            args["durationMs"] = duration_ms
        return self._rt.call("input.move", args)

    def drag(self, from_: Any = None, to: Any = None, duration_ms: int | None = None,
             speed: float | None = None,
             steps: int | None = None, button: str | None = None, mods: Any = None,
             **kwargs: Any) -> Any:
        from_pt = from_ if from_ is not None else kwargs.pop("from", None)
        if to is None:
            to = kwargs.pop("to", None)
        args: dict[str, Any] = {"from": from_pt, "to": to}
        if duration_ms is not None:
            args["durationMs"] = duration_ms
        if speed is not None:
            args["speed"] = speed
        if steps is not None:
            args["steps"] = steps
        if button is not None:
            args["button"] = button
        if mods is not None:
            args["mods"] = mods
        return self._rt.call("input.drag", args)

    def stroke(self, points: Any = None, duration_ms: int | None = None,
               speed: float | None = None, steps: int | None = None,
               button: str | None = None, mods: Any = None) -> Any:
        """Draw one continuous mouse stroke through ``points`` ({x,y} or "x,y").

        ``speed`` is in physical pixels per second and is converted to a
        duration from the total polyline length; pass either speed or
        duration_ms, not both.
        """
        args: dict[str, Any] = {"points": points}
        if duration_ms is not None:
            args["durationMs"] = duration_ms
        if speed is not None:
            args["speed"] = speed
        if steps is not None:
            args["steps"] = steps
        if button is not None:
            args["button"] = button
        if mods is not None:
            args["mods"] = mods
        return self._rt.call("input.stroke", args)

    def key(self, keys: str | list[str], **selector: Any) -> dict[str, Any]:
        return self._rt.call("input.key", {**_selector_args(selector), "keys": keys})

    def type(self, text: str, delay_ms: int | None = None, **selector: Any) -> dict[str, Any]:
        args = _selector_args(selector)
        args["text"] = text
        if delay_ms is not None:
            args["delayMs"] = delay_ms
        return self._rt.call("input.type", args)

    def set_text(self, text: str, window: Any = None, control_id: int | None = None,
                 control_class: str | None = None, control_text: str | None = None,
                 target: Any = None, **selector: Any) -> dict[str, Any]:
        args = _selector_args(selector)
        args["text"] = text
        if window is not None:
            args["window"] = window
        if control_id is not None:
            args["controlId"] = control_id
        if control_class is not None:
            args["class"] = control_class
        if control_text is not None:
            args["controlText"] = control_text
        if target is not None:
            args["target"] = target
        return self._rt.call("input.settext", args)


class ClipboardAPI:
    def __init__(self, runtime: Runtime):
        self._rt = runtime

    def get(self) -> dict[str, Any]:
        return self._rt.call("clipboard.get", {})

    def set(self, text: str) -> dict[str, Any]:
        return self._rt.call("clipboard.set", {"text": text})


class WaitAPI:
    def __init__(self, runtime: Runtime):
        self._rt = runtime

    def for_(self, for_: str | None = None, **kwargs: Any) -> dict[str, Any]:
        kind = for_ or kwargs.pop("kind", None)
        args: dict[str, Any] = {}
        if kind is not None:
            args["for"] = kind
        for key, value in kwargs.items():
            if value is None:
                continue
            mapping = {
                "timeout_ms": "timeoutMs", "interval_ms": "intervalMs",
                "title_regex": "titleRegex", "class_": "class",
            }
            args[mapping.get(key, key)] = value
        return self._rt.call("wait.for", args)


class ImageAPI:
    def __init__(self, runtime: Runtime):
        self._rt = runtime

    def info(self, image: str | None = None, **kwargs: Any) -> dict[str, Any]:
        args: dict[str, Any] = {}
        if image is not None:
            args["image"] = str(image)
        for key in ("image", "path"):
            if key in kwargs:
                args[key] = kwargs[key]
        return self._rt.call("image.info", args)

    def sample(self, image: str | None = None, *, mode: str | None = None, x: float | None = None,
               y: float | None = None, rect: Any = None, **kwargs: Any) -> dict[str, Any]:
        args: dict[str, Any] = {}
        if image is not None:
            args["image"] = str(image)
        args.update(kwargs)
        if mode is not None:
            args["mode"] = mode
        if x is not None:
            args["x"] = x
        if y is not None:
            args["y"] = y
        if rect is not None:
            args["rect"] = rect
        return self._rt.call("image.color.sample", args)

    def find(self, image: str | None = None, color: Any = None, *, tolerance: float | None = None,
             rect: Any = None, occurrence: int | None = None, origin: Any = None,
             max_components: int | None = None, **kwargs: Any) -> dict[str, Any]:
        args: dict[str, Any] = {}
        if image is not None:
            args["image"] = str(image)
        if color is not None:
            args["color"] = color
        args.update(kwargs)
        if tolerance is not None:
            args["tolerance"] = tolerance
        if rect is not None:
            args["rect"] = rect
        if occurrence is not None:
            args["occurrence"] = occurrence
        if origin is not None:
            args["origin"] = origin
        if max_components is not None:
            args["maxComponents"] = max_components
        return self._rt.call("image.color.find", args)


class OcrAPI:
    def __init__(self, runtime: Runtime):
        self._rt = runtime

    @staticmethod
    def _capture_args(kwargs: dict[str, Any]) -> dict[str, Any]:
        out = _selector_args(kwargs)
        return out

    def read(self, image: str | None = None, *, lang: str | None = None, rect: Any = None,
             scale: Any = None, backend: str | None = None, grayscale: bool | None = None,
             contrast: float | None = None, sharpen: bool | None = None,
             threshold: int | None = None, **kwargs: Any) -> dict[str, Any]:
        args: dict[str, Any] = {}
        if image is not None:
            args["image"] = str(image)
        args.update(self._capture_args(kwargs))
        if lang is not None:
            args["lang"] = lang
        if rect is not None:
            args["rect"] = rect
        if scale is not None:
            args["scale"] = scale
        if backend is not None:
            args["backend"] = backend
        if grayscale is not None:
            args["grayscale"] = grayscale
        if contrast is not None:
            args["contrast"] = contrast
        if sharpen is not None:
            args["sharpen"] = sharpen
        if threshold is not None:
            args["threshold"] = threshold
        return self._rt.call("ocr.read", args)

    def find(self, text: str | None = None, *, pattern: str | None = None, image: str | None = None,
             lang: str | None = None, occurrence: int | None = None, regex: bool = False,
             case_sensitive: bool = False, origin: Any = None, rect: Any = None,
             scale: Any = None, backend: str | None = None, grayscale: bool | None = None,
             contrast: float | None = None, sharpen: bool | None = None,
             threshold: int | None = None, **kwargs: Any) -> dict[str, Any]:
        args: dict[str, Any] = {}
        if image is not None:
            args["image"] = str(image)
        args.update(self._capture_args(kwargs))
        if text is not None:
            args["text"] = text
        if pattern is not None:
            args["pattern"] = pattern
        if lang is not None:
            args["lang"] = lang
        if occurrence is not None:
            args["occurrence"] = occurrence
        if regex:
            args["regex"] = True
        if case_sensitive:
            args["caseSensitive"] = True
        if origin is not None:
            args["origin"] = origin
        if rect is not None:
            args["rect"] = rect
        if scale is not None:
            args["scale"] = scale
        if backend is not None:
            args["backend"] = backend
        if grayscale is not None:
            args["grayscale"] = grayscale
        if contrast is not None:
            args["contrast"] = contrast
        if sharpen is not None:
            args["sharpen"] = sharpen
        if threshold is not None:
            args["threshold"] = threshold
        return self._rt.call("ocr.find", args)


class DetectAPI:
    """ONNX Runtime YOLO detection. The first call downloads the model if needed."""

    def __init__(self, runtime: Runtime):
        self._rt = runtime

    def find(self, image: str | None = None, *, classes: Any = None, model: str | None = None,
             conf: float | None = None, confidence: float | None = None, min_conf: float | None = None,
             iou: float | None = None, nms_iou: float | None = None,
             max_results: int | None = None, rect: Any = None, origin: Any = None,
             **kwargs: Any) -> dict[str, Any]:
        args = _selector_args(kwargs)
        if image is not None:
            args["image"] = str(image)
        if classes is not None:
            args["classes"] = classes
        if model is not None:
            args["model"] = model
        threshold = conf if conf is not None else (confidence if confidence is not None else min_conf)
        if threshold is not None:
            args["conf"] = threshold
        overlap = iou if iou is not None else nms_iou
        if overlap is not None:
            args["iou"] = overlap
        if max_results is not None:
            args["maxResults"] = max_results
        if rect is not None:
            args["rect"] = rect
        if origin is not None:
            args["origin"] = origin
        return self._rt.call("detect.find", args)

    def all(self, image: str | None = None, **kwargs: Any) -> dict[str, Any]:
        """Detect all COCO classes (or the classes passed explicitly)."""
        return self.find(image, **kwargs)

    def models(self) -> dict[str, Any]:
        """List known detection models and whether each file is cached locally."""
        return self._rt.call("detect.models", {})


class LayoutAPI:
    """ImgL-style semantic UI layout over RapidOCR (windows, roles, element ids)."""

    def __init__(self, runtime: Runtime):
        self._rt = runtime

    def analyze(self, image: str | None = None, *, rect: Any = None, origin: Any = None,
                window: Any = None, monitor: int | None = None,
                detect_buttons: bool | None = None, detect_panels: bool | None = None,
                detect_inputs: bool | None = None,
                label_proximity_px: float | None = None, **kwargs: Any) -> dict[str, Any]:
        args = _selector_args(kwargs)
        if image is not None:
            args["image"] = str(image)
        if rect is not None:
            args["rect"] = rect
        if origin is not None:
            args["origin"] = origin
        if window is not None:
            args["window"] = window
        if monitor is not None:
            args["monitor"] = monitor
        if detect_buttons is not None:
            args["detectButtons"] = detect_buttons
        if detect_panels is not None:
            args["detectPanels"] = detect_panels
        if detect_inputs is not None:
            args["detectInputs"] = detect_inputs
        if label_proximity_px is not None:
            args["labelProximityPx"] = label_proximity_px
        return self._rt.call("layout.analyze", args)

    def find(self, text: str | None = None, *, type: Any = None, scene: dict[str, Any] | None = None,
             image: str | None = None, clickable: bool | None = None,
             occurrence: int | None = None, regex: bool = False, case_sensitive: bool = False,
             min_confidence: float | None = None, within: Any = None,
             max_results: int | None = None, rect: Any = None, origin: Any = None,
             window: Any = None, monitor: int | None = None, **kwargs: Any) -> dict[str, Any]:
        args = _selector_args(kwargs)
        if text is not None:
            args["text"] = text
        if type is not None:
            args["type"] = type
        if scene is not None:
            args["scene"] = scene
        if image is not None:
            args["image"] = str(image)
        if clickable is not None:
            args["clickable"] = clickable
        if occurrence is not None:
            args["occurrence"] = occurrence
        if regex:
            args["regex"] = True
        if case_sensitive:
            args["caseSensitive"] = True
        if min_confidence is not None:
            args["minConfidence"] = min_confidence
        if within is not None:
            args["within"] = within
        if max_results is not None:
            args["maxResults"] = max_results
        if rect is not None:
            args["rect"] = rect
        if origin is not None:
            args["origin"] = origin
        if window is not None:
            args["window"] = window
        if monitor is not None:
            args["monitor"] = monitor
        return self._rt.call("layout.find", args)


class TemplateAPI:
    """Capture, list and match image templates for fixed UI elements."""

    def __init__(self, runtime: Runtime):
        self._rt = runtime

    def list(self) -> dict[str, Any]:
        return self._rt.call("template.list", {})

    def register_matcher(self, name: str, matcher, *, replace: bool = False) -> dict[str, Any]:
        """Register a custom template matcher callback on this Runtime."""
        return self._rt.callbacks.register("template_matcher", name, matcher, replace=replace)

    def unregister_matcher(self, name: str) -> dict[str, Any]:
        return self._rt.callbacks.unregister("template_matcher", name)

    def matchers(self) -> dict[str, Any]:
        return self._rt.callbacks.list("template_matcher")

    def capture(self, image: str | None = None, *, rect: Any = None, name: str | None = None,
                output: str | Path | None = None, **kwargs: Any) -> dict[str, Any]:
        args = _selector_args(kwargs)
        if image is not None:
            args["image"] = str(image)
        if rect is not None:
            args["rect"] = rect
        if name is not None:
            args["name"] = name
        if output is not None:
            args["output"] = str(output)
        return self._rt.call("template.capture", args)

    def match(self, template: str | None = None, image: str | None = None, *,
              threshold: float | None = None, scales: Any = None, rect: Any = None,
              origin: Any = None, occurrence: int | None = None,
              max_results: int | None = None, nms_iou: float | None = None,
              matcher: str | None = None, matcher_params: dict[str, Any] | None = None,
              **kwargs: Any) -> dict[str, Any]:
        args = _selector_args(kwargs)
        if template is not None:
            args["template"] = str(template)
        if image is not None:
            args["image"] = str(image)
        if threshold is not None:
            args["threshold"] = threshold
        if scales is not None:
            args["scales"] = scales
        if rect is not None:
            args["rect"] = rect
        if origin is not None:
            args["origin"] = origin
        if occurrence is not None:
            args["occurrence"] = occurrence
        if max_results is not None:
            args["maxResults"] = max_results
        if nms_iou is not None:
            args["nmsIou"] = nms_iou
        if matcher is not None:
            args["matcher"] = matcher
        if matcher_params is not None:
            args["matcherParams"] = matcher_params
        return self._rt.call("template.match", args)

    def import_template(self, image: str, *, name: str | None = None,
                        output: str | Path | None = None) -> dict[str, Any]:
        args: dict[str, Any] = {"image": str(image)}
        if name is not None:
            args["name"] = name
        if output is not None:
            args["output"] = str(output)
        return self._rt.call("template.import", args)


class ConfigAPI:
    def __init__(self, runtime: Runtime):
        self._rt = runtime

    def get(self) -> dict[str, Any]:
        return self._rt.call("config.get", {})

    def set(self, patch: dict[str, Any] | None = None, *, key: str | None = None,
            value: Any = None, **kwargs: Any) -> dict[str, Any]:
        args: dict[str, Any] = {}
        if patch is not None:
            args["patch"] = patch
        elif key is not None:
            args["key"] = key
            args["value"] = value
        elif kwargs:
            args["patch"] = kwargs
        else:
            raise AfError("USAGE_ERROR", "config.set requires patch or key/value")
        return self._rt.call("config.set", args)

    update = set

    def allow_l2(self, *entries: str) -> dict[str, Any]:
        """Append executable/URI patterns to the human-managed L2 allowlist."""
        current = self.get()
        allowlist = list((current.get("permissions") or {}).get("l2Allowlist") or [])
        for entry in entries:
            if isinstance(entry, str) and entry.strip() and entry.strip() not in allowlist:
                allowlist.append(entry.strip())
        return self.set({"permissions": {"l2Allowlist": allowlist}})


class UiaAPI:
    """Read-only UI Automation queries against a window."""

    def __init__(self, runtime: Runtime):
        self._rt = runtime

    def query(self, view: str | None = None, depth: int | None = None,
              max_depth: int | None = None, max_nodes: int | None = None,
              timeout_ms: int | None = None, **selector: Any) -> dict[str, Any]:
        args = _selector_args(selector)
        if view is not None:
            args["view"] = view
        if depth is not None:
            args["depth"] = depth
        elif max_depth is not None:
            args["depth"] = max_depth
        if max_nodes is not None:
            args["maxNodes"] = max_nodes
        if timeout_ms is not None:
            args["timeoutMs"] = timeout_ms
        return self._rt.call("uia.query", args)


class TracesAPI:
    def __init__(self, runtime: Runtime):
        self._rt = runtime

    def recent(self, limit: int = 20) -> dict[str, Any]:
        return self._rt.call("trace.list", {"limit": limit})

    def show(self, trace_id: str) -> dict[str, Any]:
        return self._rt.call("trace.show", {"traceId": trace_id})

    def export(self, trace_id: str, output: str | Path | None = None) -> dict[str, Any]:
        args: dict[str, Any] = {"traceId": trace_id}
        if output is not None:
            args["output"] = str(output)
        return self._rt.call("trace.export", args)
