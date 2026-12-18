"""Native Win32 WinEvent watcher (ctypes, Windows only)."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import datetime as _dt
import queue
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator

from .errors import AfError

_EVENT_IDS = {
    "foreground": 0x0003,
    "minimize": 0x0016,
    "minimizeend": 0x0017,
    "movesize": 0x000A,
    "create": 0x8000,
    "destroy": 0x8001,
    "show": 0x8002,
    "hide": 0x8003,
    "focus": 0x8005,
    "locationchange": 0x800B,
    "namechange": 0x800C,
}
_DEFAULT_EVENTS = ["foreground", "create", "destroy", "show", "hide", "minimize", "minimizeend", "movesize"]

_EVENT_MIN = 0x00000001
_EVENT_MAX = 0x7FFFFFFF
_WINEVENT_OUTOFCONTEXT = 0x0000
_WM_QUIT = 0x0012
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

if sys.platform == "win32":
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
else:
    _user32 = None
    _kernel32 = None

_WINEVENTPROC = ctypes.WINFUNCTYPE(
    None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND, wintypes.LONG,
    wintypes.LONG, wintypes.DWORD, wintypes.DWORD,
)


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _require_windows() -> None:
    if sys.platform != "win32" or _user32 is None:
        raise AfError("OBSERVE_UNAVAILABLE", "system event watching requires Windows")


def _configure_api() -> None:
    _user32.SetWinEventHook.argtypes = [
        wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE, _WINEVENTPROC,
        wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
    ]
    _user32.SetWinEventHook.restype = wintypes.HANDLE
    _user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
    _user32.UnhookWinEvent.restype = wintypes.BOOL
    _user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    _user32.GetMessageW.restype = wintypes.BOOL
    _user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _user32.PostThreadMessageW.restype = wintypes.BOOL
    _user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetClassNameW.restype = ctypes.c_int
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.GetParent.argtypes = [wintypes.HWND]
    _user32.GetParent.restype = wintypes.HWND
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
    ]
    _kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL


def _process_name(pid: int) -> str | None:
    if not pid or not _kernel32:
        return None
    handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return Path(buf.value).name
    finally:
        _kernel32.CloseHandle(handle)
    return None


def _window_info(hwnd: int) -> dict[str, Any]:
    title_buf = ctypes.create_unicode_buffer(512)
    _user32.GetWindowTextW(hwnd, title_buf, 512)
    class_buf = ctypes.create_unicode_buffer(256)
    _user32.GetClassNameW(hwnd, class_buf, 256)
    pid = wintypes.DWORD(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    rect = wintypes.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return {
        "hwnd": int(hwnd),
        "title": title_buf.value,
        "class": class_buf.value,
        "pid": int(pid.value),
        "process": _process_name(int(pid.value)),
        "x": int(rect.left), "y": int(rect.top),
        "width": int(rect.right - rect.left), "height": int(rect.bottom - rect.top),
        "visible": bool(_user32.IsWindowVisible(hwnd)),
    }


class SystemWatch:
    """Native window/foreground event watcher backed by WinEvent hooks."""

    def __init__(self, runtime, events: Any = None, *, window_only: bool = True,
                 include_children: bool = False, callback: Callable[[dict[str, Any]], Any] | None = None,
                 timeout_ms: float | None = None, max_events: int | None = None):
        _require_windows()
        _configure_api()
        if isinstance(events, str):
            selected = [part.strip() for part in events.split(",") if part.strip()]
        elif events is None:
            selected = list(_DEFAULT_EVENTS)
        elif isinstance(events, (list, tuple, set)):
            selected = [str(part) for part in events]
        else:
            raise AfError("USAGE_ERROR", "events must be a list of event names or a comma-separated string")
        unknown = [name for name in selected if name not in _EVENT_IDS]
        if unknown:
            raise AfError("USAGE_ERROR", f"unknown system event(s): {', '.join(unknown)}",
                          hint=f"Use one of: {', '.join(_EVENT_IDS)}")
        if not selected:
            raise AfError("USAGE_ERROR", "at least one system event is required")
        if callback is not None and not callable(callback):
            raise AfError("USAGE_ERROR", "callback must be callable")
        self._runtime = runtime
        self.events = selected
        self._event_ids = {_EVENT_IDS[name] for name in selected}
        self._id_to_name = {value: name for name, value in _EVENT_IDS.items()}
        self._window_only = bool(window_only and not include_children)
        self._callback = callback
        self._stop_event = threading.Event()
        self._ready = threading.Event()
        self._queue: queue.Queue[dict[str, Any]] = queue.Queue()
        self._thread_id = 0
        self._hook = None
        self._hook_callback = None
        self._error: BaseException | None = None
        self._count = 0
        self._max_events = int(max_events) if max_events is not None else None
        self._dispatcher: threading.Thread | None = None
        self._timer: threading.Timer | None = None
        self._hook_thread = threading.Thread(target=self._hook_loop, name="af-winevent", daemon=True)
        self._runtime._watches.append(self)
        self._hook_thread.start()
        if not self._ready.wait(3.0):
            self.stop()
            raise AfError("OBSERVE_UNAVAILABLE", "WinEvent hook thread did not start")
        if self._error is not None:
            self.stop()
            raise AfError("OBSERVE_UNAVAILABLE", f"could not install WinEvent hook: {self._error}")
        if timeout_ms is not None:
            if timeout_ms < 0:
                raise AfError("USAGE_ERROR", "timeout_ms must be >= 0")
            self._timer = threading.Timer(float(timeout_ms) / 1000.0, self.stop)
            self._timer.daemon = True
            self._timer.start()
        if callback is not None:
            self._dispatcher = threading.Thread(target=self._dispatch_loop, name="af-winevent-callback", daemon=True)
            self._dispatcher.start()

    @property
    def error(self) -> BaseException | None:
        return self._error

    @property
    def running(self) -> bool:
        return self._hook_thread.is_alive() and not self._stop_event.is_set()

    def _on_event(self, _hook, event_id, hwnd, id_object, id_child, _thread_id, event_time) -> None:
        try:
            if event_id not in self._event_ids or not hwnd:
                return
            if self._window_only and id_object != 0:
                return
            if self._window_only and event_id not in (0x0003, 0x0016, 0x0017):
                if _user32.GetParent(hwnd):
                    return
            info = _window_info(int(hwnd))
            self._count += 1
            record = {
                "seq": self._count,
                "event": self._id_to_name.get(event_id, hex(event_id)),
                "eventId": int(event_id),
                "timestamp": _now_iso(),
                "hwnd": int(hwnd),
                "idObject": int(id_object),
                "idChild": int(id_child),
                "threadId": int(_thread_id),
                "eventTime": int(event_time),
                "window": info,
            }
            self._queue.put(record)
        except Exception as exc:
            self._error = exc

    def _hook_loop(self) -> None:
        try:
            self._thread_id = int(_kernel32.GetCurrentThreadId())
            self._hook_callback = _WINEVENTPROC(self._on_event)
            self._hook = _user32.SetWinEventHook(
                _EVENT_MIN, _EVENT_MAX, None, self._hook_callback, 0, 0, _WINEVENT_OUTOFCONTEXT,
            )
            if not self._hook:
                self._error = AfError("OBSERVE_UNAVAILABLE", "SetWinEventHook failed")
                self._ready.set()
                return
            self._ready.set()
            msg = wintypes.MSG()
            while not self._stop_event.is_set():
                ret = _user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret == 0 or ret == -1:
                    break
                _user32.TranslateMessage(ctypes.byref(msg))
                _user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:
            self._error = exc
            self._ready.set()
        finally:
            if self._hook:
                try:
                    _user32.UnhookWinEvent(self._hook)
                except Exception:
                    pass
                self._hook = None

    def _dispatch_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                event = self._queue.get(timeout=0.1)
            except queue.Empty:
                continue
            if event is None:
                break
            try:
                self._callback(event)
            except BaseException as exc:
                self._error = exc
                self._stop_event.set()
                break

    def stop(self) -> None:
        self._stop_event.set()
        if self._timer is not None:
            self._timer.cancel()
        thread_id = self._thread_id
        if thread_id and _user32 is not None:
            try:
                _user32.PostThreadMessageW(thread_id, _WM_QUIT, 0, 0)
            except Exception:
                pass
        if self._dispatcher is not None:
            try:
                self._queue.put_nowait(None)  # type: ignore[arg-type]
            except Exception:
                pass

    def join(self, timeout: float | None = None) -> "SystemWatch":
        end = None if timeout is None else time.monotonic() + timeout
        for thread in (self._dispatcher, self._hook_thread):
            if thread is None or not thread.is_alive() or thread is threading.current_thread():
                continue
            remaining = None if end is None else max(0.0, end - time.monotonic())
            thread.join(remaining)
        return self

    def close(self) -> None:
        self.stop()
        self.join(2.0)

    def __enter__(self) -> "SystemWatch":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def iter(self, *, timeout_ms: float | None = None, max_events: int | None = None,
             where: Callable[[dict[str, Any]], Any] | None = None) -> Iterator[dict[str, Any]]:
        if self._callback is not None:
            raise AfError("USAGE_ERROR", "iter() cannot be used with a callback; iterate events instead")
        deadline = time.monotonic() + float(timeout_ms) / 1000.0 if timeout_ms is not None else None
        emitted = 0
        limit = max_events if max_events is not None else None
        try:
            while True:
                remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
                if remaining is not None and remaining <= 0:
                    return
                try:
                    if remaining is None:
                        event = self._queue.get(timeout=0.2)
                    else:
                        event = self._queue.get(timeout=min(0.2, remaining))
                except queue.Empty:
                    if self._stop_event.is_set():
                        return
                    continue
                if event is None:
                    return
                if where is not None and not where(event):
                    continue
                yield event
                emitted += 1
                if limit is not None and emitted >= limit:
                    return
                if self._stop_event.is_set() and self._queue.empty():
                    return
        finally:
            self.stop()

    def wait(self, *, where: Callable[[dict[str, Any]], Any] | None = None,
             timeout_ms: float | None = None) -> dict[str, Any]:
        started = time.monotonic()
        if timeout_ms is None:
            timeout_ms = 10000
        for event in self.iter(timeout_ms=timeout_ms, max_events=1, where=where):
            return event
        raise AfError("TIMEOUT", f"Timed out after {timeout_ms}ms waiting for system event",
                      hint="Check the selected events and window_only/include_children.",
                      details={"events": self.events, "timeoutMs": timeout_ms,
                               "elapsedMs": int((time.monotonic() - started) * 1000)})
