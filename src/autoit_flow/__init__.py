"""AutoIt Flow: Python API for structured Windows desktop automation."""

from ._vcrt import preload_vc_runtime

preload_vc_runtime()

from .errors import AfError
from .runtime import Runtime

__all__ = ["Runtime", "AfError", "__version__"]
__version__ = "0.4.4"
