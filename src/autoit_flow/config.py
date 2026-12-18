"""Paths, defaults and persisted configuration for the runtime."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

from .assets import bundled_autoit_path
from .errors import AfError


def get_data_dir(data_dir: str | Path | None = None) -> Path:
    if data_dir is not None:
        return Path(data_dir).expanduser().resolve()
    if os.environ.get("AF_HOME"):
        return Path(os.environ["AF_HOME"]).expanduser().resolve()
    appdata = os.environ.get("APPDATA")
    if appdata:
        return (Path(appdata) / "autoit-flow").resolve()
    return (Path.home() / "AppData" / "Roaming" / "autoit-flow").resolve()


def get_paths(data_dir: str | Path | None = None) -> dict[str, Path]:
    root = get_data_dir(data_dir)
    return {
        "dataDir": root,
        "configFile": root / "config.json",
        "tracesDir": root / "traces",
        "templatesDir": root / "templates",
        "modelsDir": root / "models",
        "logsDir": root / "logs",
        "screenshotsDir": root / "screenshots",
        "tmpDir": root / "tmp",
    }


def ensure_data_dirs(data_dir: str | Path | None = None) -> dict[str, Path]:
    paths = get_paths(data_dir)
    for key in ("dataDir", "tracesDir", "templatesDir", "modelsDir", "logsDir", "screenshotsDir", "tmpDir"):
        paths[key].mkdir(parents=True, exist_ok=True)
    return paths


def detect_autoit_path() -> str | None:
    env_path = os.environ.get("AF_AUTOIT") or os.environ.get("AUTOIT_FLOW_AUTOIT")
    if env_path:
        return env_path
    # Prefer the interpreter bundled inside the package: wheels are built as
    # self-contained Windows archives and should work without a system AutoIt.
    bundled = bundled_autoit_path()
    if bundled is not None:
        return str(bundled)
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    candidates = [
        Path(local) / "Programs" / "AutoIt3" / "AutoIt3.exe",
        Path(r"C:\Program Files (x86)\AutoIt3\AutoIt3.exe"),
        Path(r"C:\Program Files\AutoIt3\AutoIt3.exe"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return None


def default_config() -> dict[str, Any]:
    return {
        "defaultTimeoutMs": 10000,
        "permissions": {"l2Allowlist": []},
        "detect": {"model": "yolo11n", "conf": 0.25, "iou": 0.45, "maxResults": 100},
        "observe": {
            "uia": {"enabled": True, "view": "control", "maxDepth": 8, "maxNodes": 500, "timeoutMs": 3000},
            "ocr": {"enabled": False},
            "detect": {"enabled": False, "minConf": 0.3, "nmsIou": 0.45, "maxResults": 50},
        },
    }


def _is_plain_dict(value: Any) -> bool:
    return isinstance(value, dict)


def deep_merge(base: Any, patch: Any) -> Any:
    if not _is_plain_dict(base) or not _is_plain_dict(patch):
        return copy.deepcopy(base if patch is None else patch)
    out = copy.deepcopy(base)
    for key, value in patch.items():
        if value is None:
            continue
        if _is_plain_dict(value) and _is_plain_dict(out.get(key)):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _assert_known_keys(patch: Any, template: Any, prefix: str = "") -> None:
    if not _is_plain_dict(patch):
        return
    if not _is_plain_dict(template):
        raise AfError("CONFIG_ERROR", f'Config key "{prefix}" is not an object',
                      hint='Inspect the current config with Runtime.config.get().')
    for key, value in patch.items():
        path = f"{prefix}.{key}" if prefix else key
        if key not in template:
            valid = ", ".join(template.keys())
            raise AfError("CONFIG_ERROR", f'Unknown config key "{path}"',
                          hint=f'Valid keys{" under " + prefix if prefix else ""}: {valid}',
                          details={"key": path})
        if _is_plain_dict(value):
            _assert_known_keys(value, template[key], path)


def _validate_config(cfg: dict[str, Any]) -> dict[str, Any]:
    if not _is_plain_dict(cfg):
        raise AfError("CONFIG_ERROR", "Config must be a JSON object")
    allowed = {"autoItPath", "executorScript", "defaultTimeoutMs", "permissions", "detect", "observe"}
    unknown = [k for k in cfg if k not in allowed]
    if unknown:
        raise AfError("CONFIG_ERROR", f"Unknown config keys: {', '.join(unknown)}")
    timeout = cfg.get("defaultTimeoutMs")
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not (50 <= timeout <= 600000):
        raise AfError("CONFIG_ERROR", "defaultTimeoutMs must be an integer between 50 and 600000")
    perms = cfg.get("permissions")
    if not _is_plain_dict(perms) or not isinstance(perms.get("l2Allowlist"), list):
        raise AfError("CONFIG_ERROR", "permissions.l2Allowlist must be an array of strings")
    if any(not isinstance(x, str) or not x.strip() for x in perms["l2Allowlist"]):
        raise AfError("CONFIG_ERROR", "permissions.l2Allowlist entries must be non-empty strings")
    if "autoItPath" in cfg and (not isinstance(cfg["autoItPath"], str) or not cfg["autoItPath"].strip()):
        raise AfError("CONFIG_ERROR", "autoItPath must be a non-empty string when provided")
    if "executorScript" in cfg and (not isinstance(cfg["executorScript"], str) or not cfg["executorScript"].strip()):
        raise AfError("CONFIG_ERROR", "executorScript must be a non-empty string when provided")
    detect = cfg.get("detect")
    if not _is_plain_dict(detect):
        raise AfError("CONFIG_ERROR", "detect must be an object")
    if not isinstance(detect.get("model"), str) or not detect["model"].strip():
        raise AfError("CONFIG_ERROR", "detect.model must be a non-empty string")
    for key, low, high in (("conf", 0.0, 1.0), ("iou", 0.0, 1.0)):
        value = detect.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not (low <= float(value) <= high):
            raise AfError("CONFIG_ERROR", f"detect.{key} must be a number between {low} and {high}")
    max_results = detect.get("maxResults")
    if isinstance(max_results, bool) or not isinstance(max_results, int) or not (1 <= max_results <= 500):
        raise AfError("CONFIG_ERROR", "detect.maxResults must be an integer between 1 and 500")
    observe = cfg.get("observe")
    if not _is_plain_dict(observe):
        raise AfError("CONFIG_ERROR", "observe must be an object")
    uia = observe.get("uia")
    if not _is_plain_dict(uia):
        raise AfError("CONFIG_ERROR", "observe.uia must be an object")
    if not isinstance(uia.get("enabled"), bool):
        raise AfError("CONFIG_ERROR", "observe.uia.enabled must be a boolean")
    if uia.get("view") not in ("control", "content", "raw"):
        raise AfError("CONFIG_ERROR", "observe.uia.view must be one of: control, content, raw")
    for key, low, high in (("maxDepth", 0, 64), ("maxNodes", 1, 5000), ("timeoutMs", 100, 30000)):
        value = uia.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or not (low <= value <= high):
            raise AfError("CONFIG_ERROR", f"observe.uia.{key} must be an integer between {low} and {high}")
    return cfg


def load_config(data_dir: str | Path | None = None) -> dict[str, Any]:
    paths = ensure_data_dirs(data_dir)
    config_file = paths["configFile"]
    if not config_file.exists():
        return default_config()
    try:
        raw = json.loads(config_file.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        raise AfError("CONFIG_ERROR", f"Failed to load config: {exc}",
                      hint="Fix or delete the config.json file.") from exc
    if not isinstance(raw, dict):
        raise AfError("CONFIG_ERROR", "Config file must contain a JSON object")
    # Older releases had a daemon process and persisted daemonPort; the
    # library-only runtime no longer starts a server, so ignore that legacy key.
    raw.pop("daemonPort", None)
    merged = deep_merge(default_config(), raw)
    return _validate_config(merged)


def save_config(cfg: dict[str, Any], data_dir: str | Path | None = None) -> dict[str, Any]:
    paths = ensure_data_dirs(data_dir)
    _validate_config(cfg)
    paths["configFile"].write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return cfg


def update_config(data_dir: str | Path | None, patch: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(patch, dict):
        raise AfError("USAGE_ERROR", "config patch must be an object")
    _assert_known_keys(patch, {**default_config(), "autoItPath": "", "executorScript": ""})
    current = load_config(data_dir)
    merged = deep_merge(current, patch)
    return save_config(merged, data_dir)


def resolve_autoit_path(cfg: dict[str, Any], override: str | None = None) -> str:
    path = override or cfg.get("autoItPath") or detect_autoit_path()
    if not path:
        raise AfError("EXECUTOR_ERROR", "AutoIt3.exe not found; set config autoItPath or environment variable AF_AUTOIT",
                      hint="Install AutoIt3 or pass autoit_path to Runtime().")
    return path
