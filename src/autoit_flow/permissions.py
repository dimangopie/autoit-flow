"""L2 allowlist checks for process start/kill."""

from __future__ import annotations

import fnmatch
import re
from pathlib import PureWindowsPath
from typing import Any

from .errors import AfError


def wildcard_match(pattern: str, value: str) -> bool:
    return fnmatch.fnmatchcase(value.lower(), pattern.lower())


def normalize_exe_name(path: str) -> str:
    return PureWindowsPath(path.replace("/", "\\")).name.lower()


def is_uri(value: str) -> bool:
    return bool(re.match(r"^[a-z][a-z0-9+.-]*://", value, re.IGNORECASE))


def process_start_candidates(target: str) -> list[str]:
    raw = target.strip()
    if not raw:
        return []
    out = [raw]
    if not is_uri(raw):
        exe = normalize_exe_name(raw)
        if exe not in out:
            out.append(exe)
        if exe.endswith(".exe") and exe[:-4] not in out:
            out.append(exe[:-4])
    return out


def process_kill_candidates(name_or_path: str) -> list[str]:
    raw = name_or_path.strip()
    out: list[str] = []
    if not raw:
        return out
    out.append(raw)
    exe = normalize_exe_name(raw)
    if exe not in out:
        out.append(exe)
    if exe.endswith(".exe") and exe[:-4] not in out:
        out.append(exe[:-4])
    return out


def check_l2_allowlist(cfg: dict[str, Any], candidates: list[str]) -> tuple[bool, str | None]:
    entries = (cfg.get("permissions") or {}).get("l2Allowlist") or []
    for entry in entries:
        e = str(entry).strip()
        if not e:
            continue
        for candidate in candidates:
            if wildcard_match(e, candidate):
                return True, e
    return False, None


def suggested_allow_entry(target: str) -> str:
    raw = target.strip()
    if is_uri(raw):
        return raw
    return normalize_exe_name(raw) or raw


def require_l2(ctx, cfg: dict[str, Any], action: str, target: str, candidates: list[str],
               details: dict[str, Any] | None = None) -> None:
    allowed, matched = check_l2_allowlist(cfg, candidates)
    ctx.audit({"level": "L2", "action": action, "target": target, "allowed": allowed,
               "detail": f'matched "{matched}"' if matched else "not in allowlist"})
    if allowed:
        return
    suggestion = suggested_allow_entry(target)
    raise AfError(
        "NEEDS_APPROVAL",
        f'Action "{action}" on "{target}" requires approval (L2 allowlist)',
        hint=f'Add "{suggestion}" to permissions.l2Allowlist in the config (or use Runtime.config.allow_l2). '
             "A human should configure the allowlist; agents may not self-approve.",
        details={"suggestion": suggestion, "target": target, "candidates": candidates,
                 "currentAllowlist": (cfg.get("permissions") or {}).get("l2Allowlist") or [],
                 **(details or {})},
    )

