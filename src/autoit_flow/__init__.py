"""AutoIt Flow: Python API for structured Windows desktop automation."""

import sys as _sys
from pathlib import Path as _Path

# The offline release wheel vendors all runtime dependencies under
# ``_vendor/site-packages``.  Add that directory before importing any module
# that needs Pillow/numpy/onnxruntime/RapidOCR.
_VENDOR_SITE = _Path(__file__).resolve().parent / "_vendor" / "site-packages"
if _VENDOR_SITE.is_dir():
    _vendor_text = str(_VENDOR_SITE)
    if _vendor_text not in _sys.path:
        _sys.path.insert(0, _vendor_text)

from ._vcrt import preload_vc_runtime

preload_vc_runtime()

from .assets import bundled_autoit_path, bundled_model_path, bundled_skill_dir
from .errors import AfError
from .runtime import Runtime

__all__ = ["Runtime", "AfError", "__version__", "bundled_skill_dir",
           "bundled_model_path", "bundled_autoit_path"]
__version__ = "0.6.0"
