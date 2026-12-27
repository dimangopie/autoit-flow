"""Client for the optional hot Runtime daemon (remotefunc HTTP RPC protocol).

Start the daemon once in an interactive desktop session::

    python -m autoit_flow.remote_daemon --port 5555

Then any Python script can share that Runtime::

    from autoit_flow.remote import connect

    af = connect()
    shot = af.screen.shot()
    hit = af.ocr.find("Save", image=shot["path"], origin={"x": shot["x"], "y": shot["y"]})
    af.input.click(hit["screenX"], hit["screenY"])

``close()`` (and the ``with`` context) only detaches this client; call
``shutdown()`` to stop the daemon. Callbacks, generators and live watch handles
cannot cross the RPC boundary; keep those in a local Runtime.
"""

from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.request
from typing import Any

from .errors import AfError

DEFAULT_HOST = "localhost"
DEFAULT_PORT = 5555
DEFAULT_TIMEOUT = 120.0
# Must match autoit_flow.remote_service.RPC_FUNCTION (remotefunc qualified name).
_RPC_FUNCTION = "autoit_flow.remote_service.rpc_invoke"


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise AfError("USAGE_ERROR", f"{name} must be an integer (got {raw!r})") from exc


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise AfError("USAGE_ERROR", f"{name} must be a number (got {raw!r})") from exc


class _RemoteNamespace:
    """Attribute proxy that turns ``af.screen.shot(...)`` into one RPC call."""

    __slots__ = ("_client", "_name")

    def __init__(self, client: "RemoteRuntime", name: str):
        self._client = client
        self._name = name

    def __getattr__(self, method: str):
        if method.startswith("_"):
            raise AttributeError(method)

        def call(*args: Any, **kwargs: Any) -> Any:
            return self._client._invoke(self._name, method, args, kwargs)

        call.__name__ = method
        call.__qualname__ = f"{self._name}.{method}"
        return call

    def __repr__(self) -> str:
        return f"<RemoteNamespace {self._name} via {self._client!r}>"


class RemoteRuntime:
    """A client-side proxy for a Runtime owned by the hot Runtime daemon.

    Namespaces mirror the local ``Runtime`` (``screen``, ``input``, ``ocr``,
    ``layout``, ``detect``, ...). The daemon executes the real API method, so
    argument normalization, ``AfError`` codes, screenshots and the layout
    element-id registry all behave like a local Runtime.
    """

    is_remote = True

    def __init__(self, host: str | None = None, port: int | None = None,
                 timeout: float | None = None):
        self.host = host or os.environ.get("AF_REMOTE_HOST") or DEFAULT_HOST
        if port is not None:
            try:
                self.port = int(port)
            except (TypeError, ValueError) as exc:
                raise AfError("USAGE_ERROR", f"port must be an integer (got {port!r})") from exc
        else:
            self.port = _env_int("AF_REMOTE_PORT", DEFAULT_PORT)
        if timeout is not None:
            try:
                self.timeout = float(timeout)
            except (TypeError, ValueError) as exc:
                raise AfError("USAGE_ERROR", f"timeout must be a number (got {timeout!r})") from exc
        else:
            self.timeout = _env_float("AF_REMOTE_TIMEOUT", DEFAULT_TIMEOUT)
        if not 1 <= self.port <= 65535:
            raise AfError("USAGE_ERROR", "port must be between 1 and 65535")
        if self.timeout <= 0:
            raise AfError("USAGE_ERROR", "timeout must be greater than 0 seconds")
        self._namespaces: dict[str, _RemoteNamespace] = {}

    # -- transport ---------------------------------------------------------

    def _url(self) -> str:
        return f"http://{self.host}:{self.port}/"

    def _post(self, function: str, args: list[Any], kwargs: dict[str, Any]) -> dict[str, Any]:
        payload = {"function": function, "args": args, "kwargs": kwargs}
        try:
            body = json.dumps(payload).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise AfError(
                "USAGE_ERROR",
                f"remote arguments must be JSON-serializable: {exc}",
                hint="Callbacks and live objects cannot cross the RPC boundary; keep them in a local Runtime.",
            ) from exc
        request = urllib.request.Request(
            self._url(), data=body, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                response_body = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            try:
                data = json.loads(exc.read().decode("utf-8"))
            except Exception:
                data = {}
            message = data.get("error") or f"HTTP {exc.code}"
            raise AfError(
                "REMOTE_ERROR",
                f"hot Runtime request failed: {message}",
                details={"status": exc.code, "traceback": str(data.get("traceback") or "")[:4000]},
            ) from exc
        except (socket.timeout, TimeoutError) as exc:
            raise AfError(
                "TIMEOUT",
                f"hot Runtime call timed out after {self.timeout:g}s",
                hint="Increase RemoteRuntime(timeout=...); a long call may still be running in the daemon.",
            ) from exc
        except urllib.error.URLError as exc:
            reason = exc.reason
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise AfError(
                    "TIMEOUT",
                    f"hot Runtime call timed out after {self.timeout:g}s",
                    hint="Increase RemoteRuntime(timeout=...); a long call may still be running in the daemon.",
                ) from exc
            raise AfError(
                "REMOTE_UNAVAILABLE",
                f"hot Runtime daemon is not reachable at {self._url()}: {reason}",
                hint="Start it in the interactive desktop session: python -m autoit_flow.remote_daemon --port "
                     + str(self.port),
            ) from exc
        except OSError as exc:
            raise AfError(
                "REMOTE_UNAVAILABLE",
                f"hot Runtime daemon is not reachable at {self._url()}: {exc}",
                hint="Start it in the interactive desktop session: python -m autoit_flow.remote_daemon --port "
                     + str(self.port),
            ) from exc
        try:
            data = json.loads(response_body)
        except json.JSONDecodeError as exc:
            raise AfError("REMOTE_ERROR", "hot Runtime returned invalid JSON",
                          details={"bodyHead": response_body[:500]}) from exc
        if not isinstance(data, dict):
            raise AfError("REMOTE_ERROR", "hot Runtime returned an unexpected response")
        return data

    def _invoke(self, namespace: str, method: str, args: tuple[Any, ...] = (),
                kwargs: dict[str, Any] | None = None) -> Any:
        kwargs = dict(kwargs or {})
        response = self._post(_RPC_FUNCTION, [namespace, method, list(args), kwargs], {})
        if not response.get("success"):
            raise AfError(
                "REMOTE_ERROR",
                f"hot Runtime call failed: {response.get('error') or 'unknown error'}",
                details={"traceback": str(response.get("traceback") or "")[:4000]},
            )
        result = response.get("result")
        if not isinstance(result, dict) or "ok" not in result:
            raise AfError("REMOTE_ERROR", "hot Runtime returned an unexpected envelope",
                          details={"response": result if isinstance(result, (dict, str)) else None})
        if result.get("ok"):
            return result.get("result")
        error = result.get("error") if isinstance(result.get("error"), dict) else {}
        raise AfError(
            str(error.get("code") or "REMOTE_ERROR"),
            str(error.get("message") or "remote call failed"),
            hint=error.get("hint"),
            details=error.get("details"),
        )

    def __getattr__(self, name: str) -> _RemoteNamespace:
        if name.startswith("_"):
            raise AttributeError(name)
        namespace = self._namespaces.get(name)
        if namespace is None:
            namespace = _RemoteNamespace(self, name)
            self._namespaces[name] = namespace
        return namespace

    # -- Runtime-level methods --------------------------------------------

    def observe(self, **kwargs: Any) -> dict[str, Any]:
        return self._invoke("__runtime__", "observe", (), kwargs)

    def doctor(self) -> dict[str, Any]:
        return self._invoke("__runtime__", "doctor")

    def ping(self) -> dict[str, Any]:
        return self._invoke("__runtime__", "ping")

    def action_names(self) -> list[str]:
        return self._invoke("__runtime__", "action_names")

    def skill_dir(self) -> str:
        return self._invoke("__runtime__", "skill_dir")

    def call(self, command: str, args: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        return self._invoke("__runtime__", "call", (command, args), kwargs)

    def stop(self) -> None:
        return self._invoke("__runtime__", "stop")

    @property
    def last_trace_id(self) -> str | None:
        return self._invoke("__runtime__", "last_trace_id")

    # -- daemon control ----------------------------------------------------

    def health(self) -> dict[str, Any]:
        """Return daemon status (version, dataDir, pid, port, startedAt)."""
        return self._invoke("__remote__", "health")

    def shutdown(self) -> dict[str, Any]:
        """Ask the daemon to stop. Other clients lose access afterwards."""
        return self._invoke("__remote__", "shutdown")

    def close(self) -> None:
        """Detach this client only; the daemon keeps running for other scripts."""
        return None

    def __enter__(self) -> "RemoteRuntime":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"<RemoteRuntime {self._url()}>"


def connect(host: str | None = None, port: int | None = None,
            timeout: float | None = None) -> RemoteRuntime:
    """Connect to a hot Runtime daemon (defaults: localhost:5555, 120s timeout)."""
    return RemoteRuntime(host=host, port=port, timeout=timeout)
