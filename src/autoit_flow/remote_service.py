"""Server side of the optional hot Runtime, hosted with ``remotefunc``.

Start it from an interactive desktop session with::

    python -m autoit_flow.remote_daemon --port 5555

The daemon owns one long-lived :class:`autoit_flow.Runtime`. Other Python
processes use ``autoit_flow.remote.connect()`` to call the same Runtime (and
therefore reuse its loaded OCR/YOLO models, AutoIt executor config, trace
history, and layout element registry). The module is imported under its real
name by ``remote_daemon`` so the remotefunc function name stays stable:
``autoit_flow.remote_service.rpc_invoke``.
"""

from __future__ import annotations

import json
import os
import platform
import threading
import time
from pathlib import Path
from typing import Any

from .errors import AfError
from .runtime import Runtime

RPC_FUNCTION = "autoit_flow.remote_service.rpc_invoke"
DEFAULT_PORT = 5555

try:  # remotefunc is an optional dependency (pip install "autoit-flow[remote]")
    from remotefunc import shared as _shared
    from remotefunc.server import shutdown_server as _shutdown_server
    from remotefunc.server import start_server as _start_server
    _REMOTEFUNC_ERROR: ImportError | None = None
except ImportError as exc:  # pragma: no cover - exercised only without the extra
    _REMOTEFUNC_ERROR = exc

    def _shared(func):  # type: ignore[no-redef]
        return func

    def _start_server(port: int = DEFAULT_PORT):  # type: ignore[no-redef]
        raise AfError(
            "DEPENDENCY_ERROR",
            "The hot Runtime requires the optional 'remotefunc' package",
            hint='Install it with: python -m pip install "autoit-flow[remote]" (or: python -m pip install remotefunc)',
            details={"error": str(_REMOTEFUNC_ERROR)},
        )

    def _shutdown_server():  # type: ignore[no-redef]
        return None


class _State:
    runtime: Runtime | None = None
    port: int = DEFAULT_PORT
    started_at: float | None = None
    stop_event = threading.Event()
    lock = threading.RLock()


_STATE = _State()


def _error(code: str, message: str, *, hint: str | None = None,
           details: Any = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if hint is not None:
        error["hint"] = hint
    if details is not None:
        error["details"] = details
    return error


def _health() -> dict[str, Any]:
    runtime = _STATE.runtime
    return {
        "status": "ok" if runtime is not None else "starting",
        "runtimeVersion": getattr(runtime, "version", None),
        "pythonVersion": platform.python_version(),
        "dataDir": str(runtime.data_dir) if runtime is not None else None,
        "port": _STATE.port,
        "pid": os.getpid(),
        "startedAt": _STATE.started_at,
    }


def _json_ready(value: Any) -> tuple[bool, str | None]:
    try:
        json.dumps(value)
        return True, None
    except (TypeError, ValueError) as exc:
        return False, str(exc)


@_shared
def rpc_invoke(namespace: str, method: str, args: list[Any], kwargs: dict[str, Any]) -> dict[str, Any]:
    """Execute one AutoIt Flow API call on the daemon-owned Runtime."""
    if not isinstance(namespace, str) or not isinstance(method, str):
        return {"ok": False, "error": _error("USAGE_ERROR", "namespace and method must be strings")}
    if not isinstance(args, list) or not isinstance(kwargs, dict):
        return {"ok": False, "error": _error("USAGE_ERROR", "args must be a list and kwargs an object")}

    # Control methods stay available even while a long UI call holds the lock.
    if namespace == "__remote__":
        if method == "health":
            return {"ok": True, "result": _health()}
        if method == "shutdown":
            _STATE.stop_event.set()
            return {"ok": True, "result": {"stopping": True, "pid": os.getpid(), "port": _STATE.port}}
        return {"ok": False, "error": _error("USAGE_ERROR", f"unknown remote control method: {method}")}

    with _STATE.lock:
        runtime = _STATE.runtime
        if runtime is None:
            return {"ok": False, "error": _error(
                "REMOTE_UNAVAILABLE", "the hot Runtime has not been initialized",
                hint="Start the daemon with: python -m autoit_flow.remote_daemon")}
        try:
            if namespace == "__runtime__":
                target = getattr(runtime, method)
            else:
                target = getattr(getattr(runtime, namespace), method)
        except AttributeError:
            return {"ok": False, "error": _error(
                "USAGE_ERROR", f"unknown AutoIt Flow API: {namespace}.{method}",
                hint="Use Runtime namespaces/methods or check af.action_names(); "
                     "see docs/02-commands/README.md.")}
        try:
            result = target(*args, **kwargs) if callable(target) else target
        except AfError as exc:
            return {"ok": False, "error": exc.to_payload()}
        except Exception as exc:  # keep unexpected failures structured for the client
            return {"ok": False, "error": _error(
                "INTERNAL_ERROR", f"{type(exc).__name__}: {exc}",
                details={"namespace": namespace, "method": method})}

    ok, reason = _json_ready(result)
    if not ok:
        return {"ok": False, "error": _error(
            "REMOTE_UNSUPPORTED",
            f"the result of {namespace}.{method} cannot cross the RPC boundary as JSON",
            hint="Callbacks, generators, watch handles and other live objects stay local; "
                 "use a local Runtime for those APIs.",
            details={"reason": reason, "namespace": namespace, "method": method})}
    return {"ok": True, "result": result}


def serve(*, port: int | None = None, data_dir: str | Path | None = None,
          autoit_path: str | None = None) -> None:
    """Run one hot Runtime until shutdown, holding the current process open."""
    if _REMOTEFUNC_ERROR is not None:
        raise AfError(
            "DEPENDENCY_ERROR",
            "The hot Runtime requires the optional 'remotefunc' package",
            hint='Install it with: python -m pip install "autoit-flow[remote]" (or: python -m pip install remotefunc)',
            details={"error": str(_REMOTEFUNC_ERROR)},
        )
    if _STATE.runtime is not None:
        raise AfError("USAGE_ERROR", "a hot Runtime is already serving in this process")
    if port is None:
        raw_port = os.environ.get("AF_REMOTE_PORT", str(DEFAULT_PORT))
        try:
            port = int(raw_port)
        except ValueError as exc:
            raise AfError("USAGE_ERROR", f"AF_REMOTE_PORT must be an integer (got {raw_port!r})") from exc
    if not 1 <= int(port) <= 65535:
        raise AfError("USAGE_ERROR", "port must be between 1 and 65535")

    runtime = Runtime(data_dir=data_dir, autoit_path=autoit_path)
    _STATE.stop_event.clear()
    _STATE.runtime = runtime
    _STATE.port = int(port)
    _STATE.started_at = time.time()
    try:
        _start_server(_STATE.port)
    except Exception as exc:
        _STATE.runtime = None
        runtime.close()
        raise AfError(
            "REMOTE_ERROR",
            f"cannot start the hot Runtime RPC server on localhost:{_STATE.port}: {exc}",
            hint="Choose another --port; the port may already be in use, and the daemon must run in an interactive desktop session.",
        ) from exc

    print(f"[autoit-flow] hot Runtime ready on http://localhost:{_STATE.port} (pid {os.getpid()})", flush=True)
    try:
        while not _STATE.stop_event.wait(0.25):
            pass
    except KeyboardInterrupt:
        pass
    finally:
        print("[autoit-flow] stopping hot Runtime ...", flush=True)
        runtime.stop()
        with _STATE.lock:
            _shutdown_server()
            runtime.close()
            _STATE.runtime = None
            _STATE.started_at = None
        _STATE.stop_event.clear()
