"""Windows.Media.Ocr bridge and OCR text matching."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from .errors import AfError


def ocr_script_path() -> Path:
    env = os.environ.get("AF_OCR_SCRIPT")
    if env:
        return Path(env).expanduser().resolve()
    return Path(__file__).resolve().parent / "resources" / "ocr" / "windows-ocr.ps1"


def normalize_ocr_text(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _parse_json_output(stdout: str) -> Any:
    text = stdout.lstrip("\ufeff").strip()
    if not text:
        raise ValueError("empty OCR output")
    start = text.find("{")
    if start < 0:
        raise ValueError(f"OCR output is not JSON: {text[:200]}")
    return json.loads(text[start:])


def _boxes_from_lines(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    boxes = []
    for line in lines:
        words = line.get("words") or []
        if not words:
            continue
        x = min(float(w.get("x", 0)) for w in words)
        y = min(float(w.get("y", 0)) for w in words)
        right = max(float(w.get("x", 0)) + float(w.get("width", 0)) for w in words)
        bottom = max(float(w.get("y", 0)) + float(w.get("height", 0)) for w in words)
        boxes.append({"text": line.get("text", ""), "normalized": normalize_ocr_text(line.get("text", "")),
                      "x": x, "y": y, "width": right - x, "height": bottom - y, "words": words})
    return boxes


def read_image_text(image: str | Path, lang: str | None = None) -> dict[str, Any]:
    image = str(image)
    if not image or not Path(image).exists():
        raise AfError("TARGET_NOT_FOUND", f"image file not found: {image}",
                      hint="Pass an existing PNG path, or capture a screenshot first.")
    script = ocr_script_path()
    if not script.exists():
        raise AfError("OBSERVE_UNAVAILABLE", f"OCR helper script is missing: {script}")
    powershell = os.environ.get("AF_POWERSHELL", "powershell.exe")
    args = [powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Path", image]
    if lang:
        args.extend(["-Lang", lang])
    stdout = stderr = ""
    try:
        proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        stdout, stderr = proc.stdout, proc.stderr
        if proc.returncode != 0:
            raise subprocess.CalledProcessError(proc.returncode, args, stdout, stderr)
    except subprocess.TimeoutExpired as exc:
        raise AfError("OBSERVE_UNAVAILABLE", "Windows OCR failed: timed out after 30s") from exc
    except Exception as exc:
        stdout = getattr(exc, "stdout", stdout) or ""
        stderr = getattr(exc, "stderr", stderr) or ""
        detail = (stderr or str(exc) or "OCR failed").replace("\r", "").strip()
        raise AfError("OBSERVE_UNAVAILABLE", f"Windows OCR failed: {detail[:800]}",
                      hint="Windows.Media.Ocr requires at least one OCR language pack "
                           "(Settings > Time & language > Language).",
                      details={"stderr": detail[:2000]}) from exc
    try:
        parsed = _parse_json_output(stdout)
    except Exception as exc:
        raise AfError("EXECUTOR_ERROR", f"could not parse OCR output: {exc}",
                      details={"stderr": stderr[:1000], "stdout": stdout[:1000]}) from exc
    if not isinstance(parsed, dict) or not isinstance(parsed.get("lines"), list):
        raise AfError("EXECUTOR_ERROR", 'OCR output is missing "lines"')
    lines = []
    for line in parsed["lines"]:
        words = []
        for word in (line.get("words") or []):
            words.append({
                "text": str(word.get("text", "")),
                "x": float(word.get("x") or 0), "y": float(word.get("y") or 0),
                "width": float(word.get("width") or 0), "height": float(word.get("height") or 0),
            })
        lines.append({"text": str(line.get("text", "")), "words": words})
    return {
        "lang": str(parsed.get("lang") or lang or ""),
        "width": int(parsed.get("width") or 0),
        "height": int(parsed.get("height") or 0),
        "lines": lines,
        "boxes": _boxes_from_lines(lines),
    }


def _char_boxes(line: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for word in line.get("words") or []:
        chars = list(re.sub(r"\s+", "", str(word.get("text", ""))))
        if not chars:
            continue
        cw = float(word.get("width", 0)) / len(chars)
        for i, ch in enumerate(chars):
            out.append({"ch": ch, "x": float(word.get("x", 0)) + cw * i, "y": float(word.get("y", 0)),
                        "width": cw, "height": float(word.get("height", 0))})
    return out


def find_ocr_matches(result: dict[str, Any], pattern: str, *, regex: bool = False,
                     case_sensitive: bool = False, occurrence: int = 1, max_results: int | None = None) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    compiled = None
    if regex:
        try:
            compiled = re.compile(pattern, 0 if case_sensitive else re.IGNORECASE)
        except re.error as exc:
            raise AfError("USAGE_ERROR", f"invalid regex: {exc}") from exc
    needle = normalize_ocr_text(pattern)
    for line in result.get("lines") or []:
        chars = _char_boxes(line)
        normalized = "".join(c["ch"] for c in chars)
        if not normalized:
            continue
        targets: list[tuple[int, int]] = []
        if compiled is not None:
            for m in compiled.finditer(normalized):
                if m.end() == m.start():
                    continue
                targets.append((m.start(), m.end()))
        else:
            hay = normalized if case_sensitive else normalized.lower()
            q = needle if case_sensitive else needle.lower()
            if not q:
                continue
            start = 0
            while True:
                idx = hay.find(q, start)
                if idx < 0:
                    break
                targets.append((idx, idx + len(q)))
                start = idx + max(1, len(q))
        for start_idx, end_idx in targets:
            span = chars[start_idx:end_idx]
            if not span:
                continue
            x = min(c["x"] for c in span)
            y = min(c["y"] for c in span)
            right = max(c["x"] + c["width"] for c in span)
            bottom = max(c["y"] + c["height"] for c in span)
            matches.append({
                "match": normalized[start_idx:end_idx],
                "index": start_idx,
                "lineText": line.get("text", ""),
                "normalizedLine": normalized,
                "x": x, "y": y,
                "width": right - x, "height": bottom - y,
                "centerX": (x + right) / 2, "centerY": (y + bottom) / 2,
            })
    filtered = matches[occurrence - 1:] if occurrence > 1 else matches
    if max_results is not None:
        filtered = filtered[:max_results]
    return filtered
