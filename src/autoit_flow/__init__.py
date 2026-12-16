"""AutoIt Flow: Python API for structured Windows desktop automation."""

from .errors import AfError
from .runtime import Runtime

__all__ = ["Runtime", "AfError", "__version__"]
__version__ = "0.2.0"

