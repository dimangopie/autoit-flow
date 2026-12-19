"""Python-side polling watchers for observation models and game frames."""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import queue
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable, Iterator

import numpy as np
from PIL import Image

from .errors import AfError

WATCH_KINDS = ("window", "process", "file", "ocr", "color", "template", "detect", "frame", "uia", "custom")
_SELECTOR_KEYS = ("window", "selector", "hwnd", "process", "title", "titleRegex", "class", "index", "match")
_VOLATILE_KEYS = {"path", "image", "imagePath", "templatePath", "origin", "capturedAt",
                  "preprocess", "elapsedMs", "screenshot"}


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _clean_for_fingerprint(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _clean_for_fingerprint(v) for k, v in value.items() if k not in _VOLATILE_KEYS}
    if isinstance(value, (list, tuple)):
        return [_clean_for_fingerprint(v) for v in value]
    if isinstance(value, float):
        # Avoid spurious changes from tiny floating point jitter.
        return round(value, 6)
    return value


def default_fingerprint(value: Any) -> str:
    """Stable fingerprint for a watch value, ignoring paths/timestamps/origins."""
    blob = json.dumps(_clean_for_fingerprint(value), sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()


def _default_where(kind: str, value: Any) -> bool:
    if not isinstance(value, dict):
        return bool(value)
    if kind in ("color", "template"):
        return bool(value.get("found"))
    if kind == "ocr":
        if "found" in value:
            return bool(value.get("found"))
        return bool(value.get("text"))
    if kind == "detect":
        return bool(value.get("detections"))
    if kind == "file":
        return bool(value.get("exists"))
    if kind == "process":
        return bool(value.get("processes"))
    if kind == "window":
        if "found" in value:
            return bool(value.get("found"))
        return bool(value.get("windows"))
    if kind == "uia":
        controls = value.get("controls")
        return bool(controls) if controls is not None else bool(value)
    if kind == "frame":
        threshold = float(value.get("changeThreshold", 0.01))
        return float(value.get("changeRatio") or 0.0) >= threshold and not value.get("firstFrame")
    if kind == "custom":
        if "changed" in value:
            return bool(value.get("changed"))
        if "found" in value:
            return bool(value.get("found"))
        return bool(value)
    return bool(value)


class WatchHandle:
    """Background polling watcher returned by :meth:`WatchAPI.start`."""

    def __init__(self, watch: "WatchAPI", kind: str, callback: Callable[[dict[str, Any]], Any] | None,
                 options: dict[str, Any]):
        self._watch = watch
        self.kind = kind
        self.callback = callback
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._worker, name=f"af-watch-{kind}", daemon=True)
        self._events: deque[dict[str, Any]] = deque(maxlen=200)
        self.last_event: dict[str, Any] | None = None
        self.error: BaseException | None = None
        self._options = options

    @property
    def events(self) -> list[dict[str, Any]]:
        return list(self._events)

    @property
    def running(self) -> bool:
        return self._thread.is_alive() and not self._stop_event.is_set()

    def start(self) -> "WatchHandle":
        self._thread.start()
        return self

    def _worker(self) -> None:
        try:
            for event in self._watch._run(stop_event=self._stop_event, **self._options):
                if self._stop_event.is_set():
                    break
                self.last_event = event
                self._events.append(event)
                if self.callback is not None:
                    self.callback(event)
                if self._stop_event.is_set():
                    break
        except AfError as exc:
            if exc.code != "STOPPED":
                self.error = exc
        except BaseException as exc:  # keep callback/thread errors observable on the handle
            self.error = exc

    def stop(self) -> None:
        self._stop_event.set()

    def join(self, timeout: float | None = None) -> "WatchHandle":
        if self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout)
        return self

    wait = join

    def close(self) -> None:
        self.stop()
        self.join(timeout=2.0)

    def __enter__(self) -> "WatchHandle":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


class WatchAPI:
    """Observation polling API exposed as ``Runtime.watch``.

    The watcher loop runs in Python and calls the regular Runtime APIs on each
    tick.  ``mode="change"`` emits when the normalized observation changes;
    ``mode="match"`` emits on every tick where ``where(value)`` is true.
    """

    def __init__(self, runtime):
        self._rt = runtime

    def _validate(self, kind: str, where: Any, mode: str, interval_ms: Any,
                  timeout_ms: Any, max_events: Any, errors: str) -> None:
        if kind not in WATCH_KINDS:
            raise AfError("USAGE_ERROR", f"unknown watch kind: {kind}",
                          hint=f"Use one of: {', '.join(WATCH_KINDS)}")
        if mode not in ("change", "match"):
            raise AfError("USAGE_ERROR", 'watch mode must be "change" or "match"')
        if where is not None and not callable(where):
            raise AfError("USAGE_ERROR", "where must be callable: where=lambda value: ...")
        try:
            interval = float(interval_ms)
        except (TypeError, ValueError) as exc:
            raise AfError("USAGE_ERROR", "interval_ms must be a number") from exc
        if interval < 10 or interval > 3600000:
            raise AfError("USAGE_ERROR", "interval_ms must be between 10 and 3600000")
        if timeout_ms is not None:
            try:
                timeout = float(timeout_ms)
            except (TypeError, ValueError) as exc:
                raise AfError("USAGE_ERROR", "timeout_ms must be a number") from exc
            if timeout < 0:
                raise AfError("USAGE_ERROR", "timeout_ms must be >= 0")
        if max_events is not None:
            try:
                maximum = int(max_events)
            except (TypeError, ValueError) as exc:
                raise AfError("USAGE_ERROR", "max_events must be an integer >= 1") from exc
            if maximum < 1:
                raise AfError("USAGE_ERROR", "max_events must be an integer >= 1")
        if errors not in ("raise", "skip"):
            raise AfError("USAGE_ERROR", 'errors must be "raise" or "skip"')

    def iter(self, kind: str, *, where: Callable[[Any], Any] | None = None,
             mode: str = "change", interval_ms: float = 200, timeout_ms: float | None = None,
             max_events: int | None = None, include_initial: bool = False,
             fingerprint: Callable[[Any], Any] | None = None, errors: str = "raise",
             **options: Any) -> Iterator[dict[str, Any]]:
        """Yield watch events as an iterator.

        ``kind`` is one of window, process, file, ocr, color, template,
        detect, frame, uia, or custom.  Source arguments are passed through to the
        corresponding Runtime API (for example ``image=``, ``window=``,
        ``title=``, ``rect=``, ``color=``, ``template=``, ``classes=``,
        ``text=``, ``path=``, or for custom: ``observer="registered-name"`` and
        ``params={...}``).

        With ``mode="change"`` (default), an event is yielded when the
        fingerprint of ``value`` differs from the previous poll.  With
        ``mode="match"``, an event is yielded whenever ``where(value)`` is
        truthy; when ``where`` is omitted a sensible default predicate is used
        (for example ``found`` for color/template/OCR or non-empty
        ``detections`` for detect).
        """
        if "condition" in options and where is None:
            where = options.pop("condition")
        self._validate(kind, where, mode, interval_ms, timeout_ms, max_events, errors)
        if fingerprint is not None and not callable(fingerprint):
            raise AfError("USAGE_ERROR", "fingerprint must be callable: fingerprint=lambda value: ...")
        opts = {"kind": kind, "where": where, "mode": mode, "interval_ms": interval_ms,
                "timeout_ms": timeout_ms, "max_events": max_events,
                "include_initial": bool(include_initial), "fingerprint": fingerprint,
                "errors": errors, "options": dict(options)}
        return self._run(**opts)

    def wait(self, kind: str, *, where: Callable[[Any], Any] | None = None,
             mode: str = "match", interval_ms: float = 200, timeout_ms: float | None = None,
             **options: Any) -> dict[str, Any]:
        """Block until one matching watch event occurs, or raise TIMEOUT."""
        if timeout_ms is None:
            timeout_ms = self._rt.get_config().get("defaultTimeoutMs", 10000)
        started = time.monotonic()
        for event in self.iter(kind, where=where, mode=mode, interval_ms=interval_ms,
                               timeout_ms=timeout_ms, max_events=1, **options):
            return event
        raise AfError("TIMEOUT", f"Timed out after {timeout_ms}ms waiting for {kind} watch",
                      hint="Increase timeout_ms, relax where, or check the target observation.",
                      details={"kind": kind, "timeoutMs": timeout_ms,
                               "elapsedMs": int((time.monotonic() - started) * 1000)})

    def start(self, kind: str, callback: Callable[[dict[str, Any]], Any] | None = None,
              **options: Any) -> WatchHandle:
        """Start a background watch thread.

        ``callback(event)`` is called from the watcher thread for every event.
        Use ``handle.stop()``/``handle.close()`` to stop it and inspect
        ``handle.error`` for callback/observation failures.
        """
        if callback is not None and not callable(callback):
            raise AfError("USAGE_ERROR", "callback must be callable")
        # Delegate validation to iter() by creating the handle from the same options.
        params = dict(options)
        where = params.pop("where", None)
        mode = params.pop("mode", "change")
        interval = params.pop("interval_ms", 200)
        timeout = params.pop("timeout_ms", None)
        max_events = params.pop("max_events", None)
        include_initial = params.pop("include_initial", False)
        fingerprint = params.pop("fingerprint", None)
        errors = params.pop("errors", "raise")
        if "condition" in params and where is None:
            where = params.pop("condition")
        self._validate(kind, where, mode, interval, timeout, max_events, errors)
        opts = {"kind": kind, "where": where, "mode": mode, "interval_ms": interval,
                "timeout_ms": timeout, "max_events": max_events,
                "include_initial": bool(include_initial), "fingerprint": fingerprint,
                "errors": errors, "options": params}
        handle = WatchHandle(self, kind, callback, opts)
        self._rt._watches.append(handle)
        return handle.start()

    def system(self, events: Any = None, *, callback: Callable[[dict[str, Any]], Any] | None = None,
               timeout_ms: float | None = None, max_events: int | None = None,
               window_only: bool = True, include_children: bool = False):
        """Start a native WinEvent watcher for window/foreground/creation events."""
        from .win_events import SystemWatch

        return SystemWatch(self._rt, events, window_only=window_only,
                           include_children=include_children, callback=callback,
                           timeout_ms=timeout_ms, max_events=max_events)

    def register_observer(self, name: str, observer: Callable[[dict[str, Any]], dict[str, Any]], *,
                          replace: bool = False) -> dict[str, Any]:
        """Register a custom watch observer callable on this Runtime."""
        return self._rt.callbacks.register("watch_observer", name, observer, replace=replace)

    def unregister_observer(self, name: str) -> dict[str, Any]:
        return self._rt.callbacks.unregister("watch_observer", name)

    def observers(self) -> dict[str, Any]:
        return self._rt.callbacks.list("watch_observer")

    # -- snapshot implementations -----------------------------------------

    def _capture(self, options: dict[str, Any]) -> tuple[str, dict[str, float] | None, dict[str, Any]]:
        """Return (image path, screen origin, remaining analysis args)."""
        args = dict(options)
        image = args.pop("image", None)
        origin = args.pop("origin", None)
        if image:
            return str(image), ({"x": float(origin["x"]), "y": float(origin["y"])}
                                if isinstance(origin, dict) else origin), args
        capture: dict[str, Any] = {}
        for key in ("window", "selector", "hwnd", "process", "title", "titleRegex", "class", "index",
                    "match", "rect", "monitor", "output"):
            if key in args and args[key] is not None:
                capture[key] = args.pop(key)
        shot = self._rt.screen.shot(**capture)
        if not isinstance(shot, dict) or not shot.get("path"):
            raise AfError("OBSERVE_UNAVAILABLE", "screen.shot returned no image path")
        screen_origin = {"x": float(shot.get("x", 0)), "y": float(shot.get("y", 0))}
        return str(shot["path"]), screen_origin, args

    def _snapshot(self, kind: str, options: dict[str, Any]) -> Any:
        if kind == "window":
            selector = {k: options[k] for k in _SELECTOR_KEYS
                        if k in options and options[k] is not None}
            if selector:
                try:
                    info = self._rt.windows.info(**selector)
                    info = dict(info) if isinstance(info, dict) else {"window": info}
                    info["found"] = True
                    return info
                except AfError as exc:
                    if exc.code == "TARGET_NOT_FOUND":
                        return {"found": False, "selector": selector}
                    raise
            return self._rt.windows.list(visible_only=bool(options.get("visible_only", True)))
        if kind == "process":
            name = options.get("name")
            pid = options.get("pid")
            args = {"name": name} if name else {}
            result = self._rt.process.list(**args)
            processes = list(result.get("processes") or [])
            if pid is not None:
                processes = [p for p in processes if int(p.get("pid", -1)) == int(pid)]
            return {"processes": processes, "name": name, "pid": pid}
        if kind == "file":
            path = options.get("path") or options.get("file")
            if not isinstance(path, str) or not path:
                raise AfError("USAGE_ERROR", 'watch kind="file" requires path="..."')
            target = Path(path).expanduser()
            exists = target.exists()
            value: dict[str, Any] = {"path": str(target), "exists": exists}
            if exists:
                try:
                    stat = target.stat()
                    value.update({"size": stat.st_size, "mtimeNs": stat.st_mtime_ns,
                                  "isFile": target.is_file(), "isDir": target.is_dir()})
                except OSError:
                    pass
            return value
        if kind == "uia":
            args = dict(options)
            for key in ("view", "depth", "max_depth", "max_nodes", "timeout_ms"):
                if key in args and args[key] is None:
                    args.pop(key)
            return self._rt.uia.query(**args)
        if kind == "custom":
            args = dict(options)
            observer_name = args.pop("observer", None)
            if not isinstance(observer_name, str) or not observer_name:
                raise AfError("USAGE_ERROR", 'watch kind="custom" requires observer="registered-name"')
            params = args.pop("params", None)
            if params is None:
                params = {}
            if not isinstance(params, dict):
                raise AfError("USAGE_ERROR", "watch custom params must be an object")
            callback = self._rt.callbacks._resolve("watch_observer", observer_name)
            path, origin, remaining = self._capture(args)
            context = {
                "observer": observer_name,
                "imagePath": path,
                "screenOrigin": origin,
                "params": dict(params),
                "options": remaining,
                "runtime": self._rt,
            }
            try:
                value = callback(context)
            except Exception as exc:
                raise AfError("CALLBACK_ERROR",
                              f'watch observer callback "{observer_name}" failed: {exc}',
                              hint="Check the observer callback; exceptions are reported as CALLBACK_ERROR.",
                              details={"observer": observer_name, "errorType": type(exc).__name__}) from exc
            if not isinstance(value, dict):
                raise AfError("CALLBACK_ERROR",
                              f'watch observer callback "{observer_name}" must return a dict',
                              details={"observer": observer_name, "type": type(value).__name__})
            return value
        if kind == "frame":
            raise AfError("INTERNAL_ERROR", "frame watches use _frame_snapshot")
        path, origin, args = self._capture(options)
        if kind == "ocr":
            if "text" in args or "pattern" in args:
                result = self._rt.ocr.find(image=path, origin=origin, **args)
            else:
                payload = {"image": path, **args}
                if origin:
                    payload["origin"] = origin
                result = self._rt.call("ocr.read", payload)
            return result
        if kind == "color":
            color = args.pop("color", None)
            if color is None:
                raise AfError("USAGE_ERROR", 'watch kind="color" requires color="#rrggbb"')
            return self._rt.image.find(path, color=color, origin=origin, **args)
        if kind == "template":
            template = args.pop("template", None)
            if not template:
                raise AfError("USAGE_ERROR", 'watch kind="template" requires template="name"')
            return self._rt.template.match(template, image=path, origin=origin, **args)
        if kind == "detect":
            return self._rt.detect.find(image=path, origin=origin, **args)
        raise AfError("USAGE_ERROR", f"unsupported watch kind: {kind}")

    def _frame_snapshot(self, options: dict[str, Any], previous: Any) -> tuple[dict[str, Any], bool, Any, str]:
        args = dict(options)
        pixel_threshold = float(args.pop("pixelThreshold", args.pop("pixel_threshold", 20)))
        change_threshold = float(args.pop("changeThreshold", args.pop("change_threshold", 0.01)))
        if pixel_threshold < 0 or pixel_threshold > 255:
            raise AfError("USAGE_ERROR", "pixel_threshold must be between 0 and 255")
        if not (0.0 <= change_threshold <= 1.0):
            raise AfError("USAGE_ERROR", "change_threshold must be between 0 and 1")
        path, origin, _ = self._capture(args)
        with Image.open(path) as image:
            width, height = image.size
            pixels = np.asarray(image.convert("L"), dtype=np.int16)
        first = previous is None
        if first:
            changed_pixels = 0
            ratio = 0.0
            mean = 0.0
            shape_changed = False
        elif previous.shape != pixels.shape:
            changed_pixels = int(pixels.size)
            ratio = 1.0
            mean = float(abs(pixels.mean() - previous.mean()))
            shape_changed = True
        else:
            delta = np.abs(pixels - previous)
            changed_pixels = int((delta >= pixel_threshold).sum())
            ratio = changed_pixels / float(pixels.size)
            mean = float(delta.mean())
            shape_changed = False
        changed = (not first) and (ratio >= change_threshold or shape_changed)
        value = {
            "x": origin["x"] if origin else 0.0, "y": origin["y"] if origin else 0.0,
            "width": width, "height": height, "path": path,
            "changeRatio": ratio, "meanDiff": mean, "changedPixels": changed_pixels,
            "pixelThreshold": pixel_threshold, "changeThreshold": change_threshold,
            "firstFrame": first, "shapeChanged": shape_changed,
        }
        digest = hashlib.sha1(pixels.tobytes()).hexdigest()
        return value, changed, pixels, digest

    def _run(self, *, kind: str, where: Callable[[Any], Any] | None, mode: str,
             interval_ms: float, timeout_ms: float | None, max_events: int | None,
             include_initial: bool, fingerprint: Callable[[Any], Any] | None,
             errors: str, options: dict[str, Any],
             stop_event: threading.Event | None = None) -> Iterator[dict[str, Any]]:
        started = time.monotonic()
        deadline = (started + float(timeout_ms) / 1000.0) if timeout_ms is not None else None
        previous_fp: str | None = None
        previous_frame: Any = None
        first = True
        seq = 0
        emitted = 0
        while True:
            if self._rt._stop_event.is_set():
                raise AfError("STOPPED", "Watch stopped")
            if stop_event is not None and stop_event.is_set():
                return
            try:
                if kind == "frame":
                    value, changed, previous_frame, digest = self._frame_snapshot(options, previous_frame)
                    fp = str(fingerprint(value)) if fingerprint else digest
                else:
                    value = self._snapshot(kind, options)
                    fp = str(fingerprint(value)) if fingerprint else default_fingerprint(value)
                    changed = (not first) and fp != previous_fp
            except Exception as exc:
                if errors == "skip":
                    value = {"error": str(exc), "code": getattr(exc, "code", None)}
                    fp = default_fingerprint(value)
                    changed = False
                    first = False
                else:
                    if isinstance(exc, AfError):
                        raise
                    raise AfError("WATCH_ERROR", f"{kind} watch observation failed: {exc}") from exc
            else:
                if mode == "match":
                    matched = bool(where(value)) if where is not None else _default_where(kind, value)
                else:
                    matched = bool(where(value)) if where is not None else True
                should_emit = False
                if mode == "match":
                    should_emit = matched
                else:
                    should_emit = (changed or first) and matched and (not first or include_initial)
                if should_emit:
                    seq += 1
                    yield {
                        "kind": kind, "seq": seq, "mode": mode, "timestamp": _now_iso(),
                        "elapsedMs": int((time.monotonic() - started) * 1000),
                        "changed": bool(changed), "initial": bool(first),
                        "fingerprint": fp, "value": value,
                    }
                    emitted += 1
                    if max_events is not None and emitted >= int(max_events):
                        return
                first = False
                previous_fp = fp

            now = time.monotonic()
            if deadline is not None and now >= deadline:
                return
            delay = float(interval_ms) / 1000.0
            if deadline is not None:
                delay = min(delay, max(0.0, deadline - now))
            end = now + delay
            while True:
                if self._rt._stop_event.is_set():
                    raise AfError("STOPPED", "Watch stopped")
                if stop_event is not None and stop_event.is_set():
                    return
                remaining = end - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(remaining, 0.02))
