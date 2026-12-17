"""Load the bundled Microsoft Visual C++ runtime before ONNX Runtime.

The prebuilt ``onnxruntime`` Python wheels import ``MSVCP140.dll`` and
``VCRUNTIME140.dll``.  Official CPython installs already ship the
``vcruntime`` pair, but a clean Windows machine does not necessarily have
``MSVCP140.dll``.  The wheel carries an app-local copy of the redistributable
DLLs under ``_vendor/msvcrt`` and preloads them here so ONNX Runtime does not
depend on a machine-wide VC++ redistributable installation.
"""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

_DLL_DIR = Path(__file__).resolve().parent / "_vendor" / "msvcrt"
_DLL_NAMES = (
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "msvcp140.dll",
    "msvcp140_1.dll",
)
_HANDLES: list[object] = []
_PRELOADED = False


def preload_vc_runtime() -> None:
    """Preload packaged VC++ runtime DLLs on Windows (no-op elsewhere)."""
    global _PRELOADED
    if _PRELOADED:
        return
    _PRELOADED = True
    if sys.platform != "win32" or not _DLL_DIR.is_dir():
        return
    try:
        # Keep the directory handle alive so the loader can resolve sibling
        # dependencies of the preloaded DLLs from the same package folder.
        _HANDLES.append(os.add_dll_directory(str(_DLL_DIR)))
    except (AttributeError, OSError):
        pass
    for name in _DLL_NAMES:
        path = _DLL_DIR / name
        if not path.is_file():
            continue
        try:
            _HANDLES.append(ctypes.WinDLL(str(path)))
        except OSError:
            # If a compatible copy is already loaded, keep going and let a
            # real dependency problem surface as an import error.
            pass
