"""Locations of optional assets bundled into release wheels."""

from __future__ import annotations

from pathlib import Path


def _package_dir() -> Path:
    return Path(__file__).resolve().parent


def bundled_skill_dir() -> Path:
    """Return the bundled Agent skill directory inside this installation."""
    return _package_dir() / "resources" / "skills" / "autoit-flow"


def bundled_model_path(name: str) -> Path | None:
    """Return the bundled ONNX model path when present."""
    path = _package_dir() / "resources" / "models" / f"{name}.onnx"
    return path if path.is_file() else None


def bundled_autoit_path() -> Path | None:
    """Return the bundled AutoIt3.exe path when present."""
    path = _package_dir() / "resources" / "autoit" / "AutoIt3.exe"
    return path if path.is_file() else None
