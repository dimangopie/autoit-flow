"""Per-Runtime callback registration for user-supplied vision algorithms."""

from __future__ import annotations

import re
import threading
from typing import Any, Callable

from .errors import AfError

CALLBACK_KINDS = ("template_matcher", "watch_observer")
_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")


class CallbackAPI:
    """Register user callbacks that replace heavy vision computations.

    AutoIt Flow owns registration, capture, scheduling, validation and
    coordinate mapping. The callback owns the algorithm; for example it can
    use OpenCV without making OpenCV a dependency of the core package.
    """

    def __init__(self, runtime):
        self._rt = runtime
        self._callbacks: dict[str, dict[str, Callable[..., Any]]] = {
            kind: {} for kind in CALLBACK_KINDS
        }
        self._lock = threading.RLock()

    def _validate_kind(self, kind: Any) -> str:
        if not isinstance(kind, str) or kind not in CALLBACK_KINDS:
            raise AfError("USAGE_ERROR", f"unknown callback kind: {kind!r}",
                          hint=f"Use one of: {', '.join(CALLBACK_KINDS)}")
        return kind

    def _validate_name(self, name: Any) -> str:
        if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
            raise AfError("USAGE_ERROR",
                          "callback name must match [A-Za-z_][A-Za-z0-9_.-]*",
                          details={"name": name})
        return name

    def register(self, kind: str, name: str, func: Callable[..., Any], *,
                 replace: bool = False) -> dict[str, Any]:
        """Register a named callback; duplicate names require ``replace=True``."""
        kind = self._validate_kind(kind)
        name = self._validate_name(name)
        if not callable(func):
            raise AfError("USAGE_ERROR", "callback must be callable")
        with self._lock:
            registry = self._callbacks[kind]
            if name in registry and not replace:
                raise AfError("USAGE_ERROR", f'callback "{kind}:{name}" is already registered',
                              hint="Use replace=True or unregister it first.",
                              details={"kind": kind, "name": name})
            registry[name] = func
        return {"kind": kind, "name": name, "registered": True, "replaced": bool(replace)}

    def unregister(self, kind: str, name: str) -> dict[str, Any]:
        kind = self._validate_kind(kind)
        name = self._validate_name(name)
        with self._lock:
            registry = self._callbacks[kind]
            if name not in registry:
                raise AfError("TARGET_NOT_FOUND", f'callback "{kind}:{name}" is not registered',
                              details={"kind": kind, "name": name})
            del registry[name]
        return {"kind": kind, "name": name, "unregistered": True}

    def list(self, kind: str | None = None) -> dict[str, Any]:
        if kind is not None:
            kind = self._validate_kind(kind)
            with self._lock:
                names = sorted(self._callbacks[kind])
            return {"kind": kind, "names": names, "count": len(names)}
        with self._lock:
            callbacks = {k: sorted(v) for k, v in self._callbacks.items()}
        return {"callbacks": callbacks, "count": sum(len(v) for v in callbacks.values())}

    def _resolve(self, kind: str, name: Any) -> Callable[..., Any]:
        kind = self._validate_kind(kind)
        if not isinstance(name, str) or not name:
            raise AfError("USAGE_ERROR", "callback name must be a non-empty string")
        with self._lock:
            func = self._callbacks[kind].get(name)
            available = sorted(self._callbacks[kind])
        if func is None:
            raise AfError("TARGET_NOT_FOUND", f'callback "{kind}:{name}" is not registered',
                          hint=("Register it with Runtime.callbacks.register(...) or "
                                f"Runtime.{'template' if kind == 'template_matcher' else 'watch'}"
                                f".register_{'matcher' if kind == 'template_matcher' else 'observer'}(...)."),
                          details={"kind": kind, "name": name, "available": available})
        return func

    # Convenience helpers used by the template/watch namespaces.
    def register_template_matcher(self, name: str, func: Callable[..., Any], *,
                                  replace: bool = False) -> dict[str, Any]:
        return self.register("template_matcher", name, func, replace=replace)

    def unregister_template_matcher(self, name: str) -> dict[str, Any]:
        return self.unregister("template_matcher", name)

    def register_watch_observer(self, name: str, func: Callable[..., Any], *,
                                replace: bool = False) -> dict[str, Any]:
        return self.register("watch_observer", name, func, replace=replace)

    def unregister_watch_observer(self, name: str) -> dict[str, Any]:
        return self.unregister("watch_observer", name)
