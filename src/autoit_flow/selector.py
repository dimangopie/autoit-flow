"""Window selector construction and resolution."""

from __future__ import annotations

import re
from typing import Any

from .errors import AfError
from .permissions import wildcard_match


def _is_dict(value: Any) -> bool:
    return isinstance(value, dict)


def parse_hwnd_value(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        try:
            return int(s, 16) if re.fullmatch(r"0x[0-9a-fA-F]+", s) else int(float(s))
        except ValueError:
            return None
    return None


def selector_from_args(args: dict[str, Any], fields: list[str] | None = None) -> dict[str, Any] | None:
    fields = fields or ["selector", "window", "match"]
    sel: dict[str, Any] = {}
    hwnd = parse_hwnd_value(args.get("hwnd"))
    if hwnd is not None:
        sel["hwnd"] = hwnd
    for field in fields:
        obj = args.get(field)
        if isinstance(obj, dict):
            sub = selector_from_args(obj, [])
            if sub:
                sel.update(sub)
    direct_hwnd = parse_hwnd_value(args.get("targetHwnd"))
    if direct_hwnd is not None and "hwnd" not in sel:
        sel["hwnd"] = direct_hwnd
    if isinstance(args.get("process"), str) and args["process"]:
        sel["process"] = args["process"]
    if isinstance(args.get("class"), str) and args["class"]:
        sel["class"] = args["class"]
    if isinstance(args.get("titleRegex"), str) and args["titleRegex"]:
        sel["titleRegex"] = args["titleRegex"]
    if isinstance(args.get("title"), str) and args["title"]:
        sel.setdefault("titleRegex", args["title"])
    if args.get("index") not in (None, ""):
        try:
            sel["index"] = int(float(args["index"]))
        except (TypeError, ValueError) as exc:
            raise AfError("USAGE_ERROR", f"Invalid window index: {args['index']}",
                          hint="index is a zero-based integer.") from exc
    return {k: v for k, v in sel.items() if v not in (None, "")} or None


def _match_process(window_process: str, pattern: str) -> bool:
    wp = (window_process or "").lower()
    pat = pattern.lower()
    w_no_ext = wp[:-4] if wp.endswith(".exe") else wp
    p_no_ext = pat[:-4] if pat.endswith(".exe") else pat
    return any([
        wildcard_match(pat, wp),
        wildcard_match(pat, w_no_ext),
        wildcard_match(p_no_ext + ".exe", wp),
        wildcard_match(p_no_ext, wp),
        wp == p_no_ext,
    ])


def filter_windows(windows: list[dict[str, Any]], sel: dict[str, Any]) -> list[dict[str, Any]]:
    title_re = None
    if sel.get("titleRegex") is not None:
        try:
            title_re = re.compile(sel["titleRegex"], re.IGNORECASE)
        except re.error as exc:
            raise AfError("USAGE_ERROR", f"Invalid --title regex: {sel['titleRegex']}",
                          hint=f"Regex error: {exc}", details={"titleRegex": sel["titleRegex"]}) from exc
    out = []
    for w in windows:
        if sel.get("hwnd") is not None and int(w.get("hwnd", -1)) != int(sel["hwnd"]):
            continue
        if sel.get("process") is not None and not _match_process(w.get("process", ""), sel["process"]):
            continue
        if sel.get("class") is not None and not wildcard_match(sel["class"], w.get("class", "") or ""):
            continue
        if title_re is not None and not title_re.search(w.get("title", "") or ""):
            continue
        out.append(w)
    return out


def summarize_window(w: dict[str, Any]) -> dict[str, Any]:
    return {"hwnd": w.get("hwnd"), "title": w.get("title", ""), "process": w.get("process", ""), "class": w.get("class", "")}


def list_windows(ctx, visible_only: bool = False) -> list[dict[str, Any]]:
    data = ctx.exec("window.list", {"visibleOnly": visible_only})
    return list(data.get("windows") or []) if isinstance(data, dict) else []


def _candidates_for(windows: list[dict[str, Any]], sel: dict[str, Any]) -> list[dict[str, Any]]:
    pool: list[dict[str, Any]] = []
    seen: set[int] = set()

    def add(w: dict[str, Any]) -> None:
        hwnd = w.get("hwnd")
        if hwnd in seen:
            return
        seen.add(hwnd)
        pool.append(w)

    for field in ("process", "class", "titleRegex"):
        value = sel.get(field)
        if value is None:
            continue
        try:
            for w in windows:
                if filter_windows([w], {field: value}):
                    add(w)
        except Exception:
            pass
    if sel.get("process"):
        q = re.sub(r"\.exe$", "", sel["process"], flags=re.IGNORECASE).lower()
        for w in windows:
            if q and q in (w.get("process", "") or "").lower():
                add(w)
    visible = [w for w in windows if w.get("visible") is not False]
    for w in visible:
        if w.get("active"):
            add(w)
    for w in visible:
        add(w)
    return [summarize_window(w) for w in pool[:12]]


def _describe_selector(sel: dict[str, Any]) -> str:
    parts = []
    if sel.get("hwnd") is not None:
        parts.append(f"hwnd={sel['hwnd']}")
    if sel.get("process") is not None:
        parts.append(f"process={sel['process']}")
    if sel.get("class") is not None:
        parts.append(f"class={sel['class']}")
    if sel.get("titleRegex") is not None:
        parts.append(f"title=/{sel['titleRegex']}/")
    if sel.get("index") is not None:
        parts.append(f"index={sel['index']}")
    return " ".join(parts)


def resolve_window(ctx, args: dict[str, Any], fields: list[str] | None = None) -> dict[str, Any]:
    sel = selector_from_args(args, fields or ["selector", "window", "match"])
    if not sel:
        raise AfError("USAGE_ERROR", "A window target is required",
                      hint="Provide hwnd, or a selector such as process=, title=, class_= [index=].")
    has_filters = any(sel.get(k) is not None for k in ("process", "class", "titleRegex"))
    if sel.get("hwnd") is not None and not has_filters:
        hwnd = int(sel["hwnd"])
        try:
            return ctx.exec("window.info", {"hwnd": hwnd})
        except AfError as exc:
            if exc.code == "TARGET_NOT_FOUND":
                candidates = []
                try:
                    candidates = [summarize_window(w) for w in list_windows(ctx, False)[:12]]
                except Exception:
                    pass
                raise AfError("TARGET_NOT_FOUND", f"No window with hwnd {hwnd}",
                              hint="The window may have closed. List current windows with Runtime.windows.list().",
                              details={"selector": sel, "candidates": candidates}) from exc
            raise
    visible_only = bool(args.get("visibleOnly") is True)
    all_windows = list_windows(ctx, visible_only)
    matches = filter_windows(all_windows, sel)
    index = sel.get("index")
    described = _describe_selector(sel)
    if not matches:
        raise AfError("TARGET_NOT_FOUND", f"No window matches selector: {described}",
                      hint="List available windows with Runtime.windows.list() or broaden process/title.",
                      details={"selector": sel, "candidates": _candidates_for(all_windows, sel)})
    if index is not None:
        if index < 0 or index >= len(matches):
            raise AfError("TARGET_NOT_FOUND",
                          f"Window index {index} out of range for selector: {described} ({len(matches)} matches)",
                          hint=f"Use index between 0 and {len(matches) - 1}, or narrow the selector.",
                          details={"selector": sel, "count": len(matches),
                                   "candidates": [summarize_window(w) for w in matches[:12]]})
        return matches[index]
    if len(matches) > 1:
        primary = [w for w in matches if w.get("visible") is not False and not w.get("minimized")
                   and (w.get("width") or 0) > 0 and (w.get("height") or 0) > 0]
        if len(primary) == 1:
            return primary[0]
        if len(primary) > 1:
            matches = primary
        raise AfError("TARGET_NOT_UNIQUE", f"{len(matches)} windows match selector: {described}",
                      hint="Add index N, use hwnd, or narrow process/title/class.",
                      details={"selector": sel, "count": len(matches),
                               "candidates": [summarize_window(w) for w in matches[:12]]})
    return matches[0]

