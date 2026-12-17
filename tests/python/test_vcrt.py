"""Bundled app-local VC++ runtime loading tests (Windows only)."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
VENDOR = ROOT / "src" / "autoit_flow" / "_vendor" / "msvcrt"
DLL_NAMES = ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll", "msvcp140_1.dll")


@unittest.skipUnless(sys.platform == "win32", "Windows-only VC++ runtime test")
class BundledVcRuntimeTests(unittest.TestCase):
    def test_bundled_dlls_are_present(self):
        for name in DLL_NAMES:
            self.assertTrue((VENDOR / name).is_file(), name)

    def test_preload_uses_package_msvcp(self):
        script = r"""
import ctypes
import json
import autoit_flow
import onnxruntime

k = ctypes.windll.kernel32
k.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
k.GetModuleHandleW.restype = ctypes.c_void_p
k.GetModuleFileNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint]
k.GetModuleFileNameW.restype = ctypes.c_uint

def module_path(name):
    handle = k.GetModuleHandleW(name)
    if not handle:
        return None
    buffer = ctypes.create_unicode_buffer(32768)
    length = k.GetModuleFileNameW(handle, buffer, len(buffer))
    return buffer.value if length else None

print(json.dumps({
    "msvcp140.dll": module_path("msvcp140.dll"),
    "msvcp140_1.dll": module_path("msvcp140_1.dll"),
    "providers": onnxruntime.get_available_providers(),
}))
"""
        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
        proc = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        import json

        paths = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(Path(paths["msvcp140.dll"]).resolve(), (VENDOR / "msvcp140.dll").resolve())
        self.assertEqual(Path(paths["msvcp140_1.dll"]).resolve(), (VENDOR / "msvcp140_1.dll").resolve())
        self.assertIn("CPUExecutionProvider", paths["providers"])


if __name__ == "__main__":
    unittest.main()
