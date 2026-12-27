"""RapidOCR (PaddleOCR ONNX) engine and OCR text matching."""

from __future__ import annotations

import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any

from PIL import Image, ImageEnhance

from .errors import AfError
from .image import clamp_rect, load_image, parse_rect


_RAPIDOCR_ENGINE: Any = None
_RAPIDOCR_LOCK = threading.Lock()
_DEFAULT_BACKEND = "rapidocr"


def normalize_ocr_text(text: str) -> str:
    return re.sub(r"\s+", "", text)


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


def _run_rapidocr(path: str) -> dict[str, Any]:
    global _RAPIDOCR_ENGINE
    try:
        from rapidocr_onnxruntime import RapidOCR  # type: ignore[import-not-found]
    except Exception as exc:
        raise AfError("OBSERVE_UNAVAILABLE", f"RapidOCR backend is not installed: {exc}",
                      hint="Install with: pip install rapidocr-onnxruntime") from exc
    # RapidOCR loads three ONNX models; reuse one engine per process.
    with _RAPIDOCR_LOCK:
        if _RAPIDOCR_ENGINE is None:
            try:
                _RAPIDOCR_ENGINE = RapidOCR()
            except Exception as exc:
                raise AfError("OBSERVE_UNAVAILABLE", f"RapidOCR initialization failed: {exc}",
                              hint="Reinstall rapidocr-onnxruntime; its bundled ONNX models may be missing.") from exc
        try:
            raw, _elapsed = _RAPIDOCR_ENGINE(path)
        except Exception as exc:
            raise AfError("OBSERVE_UNAVAILABLE", f"RapidOCR failed: {exc}") from exc
    with Image.open(path) as img:
        width, height = img.size
    lines: list[dict[str, Any]] = []
    for item in raw or []:
        if not item or len(item) < 3:
            continue
        points, text, score = item[0], str(item[1]), item[2]
        xs = [float(p[0]) for p in points]
        ys = [float(p[1]) for p in points]
        x, y = min(xs), min(ys)
        width, height = max(xs) - x, max(ys) - y
        lines.append({
            "text": text,
            "words": [{"text": text, "x": x, "y": y, "width": width, "height": height}],
            "confidence": float(score),
        })
    return {"lang": "rapidocr", "width": width, "height": height, "lines": lines}


def _resolve_scale(scale: Any, width: int, height: int) -> float:
    if scale is None or scale == 1 or scale == 1.0:
        return 1.0
    if isinstance(scale, str) and scale.strip().lower() == "auto":
        m = max(width, height)
        value = 3.0 if m <= 800 else (2.0 if m <= 1600 else 1.0)
    else:
        try:
            value = float(scale)
        except (TypeError, ValueError) as exc:
            raise AfError("USAGE_ERROR", "scale must be a number or 'auto'") from exc
    if not (0.1 <= value <= 8.0):
        raise AfError("USAGE_ERROR", "scale must be between 0.1 and 8.0")
    # Cap prepared images at 4096 px to bound OCR memory and latency.
    longest = max(width, height) * value
    if longest > 4096:
        value = max(0.1, 4096.0 / max(1, max(width, height)))
    return value


def _prepare_ocr_image(image: str, rect: Any, scale: Any, grayscale: bool,
                       contrast: float, sharpen: bool, threshold: int | None,
                       backend: str) -> tuple[str, dict[str, Any], bool]:
    """Apply crop/preprocessing/scale and return (path, meta, is_temporary)."""
    loaded = load_image(image)
    region = {"x": 0, "y": 0, "width": loaded.width, "height": loaded.height}
    if rect is not None:
        parsed = parse_rect(rect)
        region = clamp_rect(loaded, parsed) if parsed is not None else region
    factor = _resolve_scale(scale, region["width"], region["height"])
    work = loaded.image.convert("RGB")
    if rect is not None:
        work = work.crop((region["x"], region["y"],
                          region["x"] + region["width"], region["y"] + region["height"]))
    if grayscale:
        work = work.convert("L")
    if contrast != 1.0:
        work = ImageEnhance.Contrast(work).enhance(float(contrast))
    if sharpen:
        work = ImageEnhance.Sharpness(work).enhance(2.0)
    if threshold is not None:
        if not (0 <= threshold <= 255):
            raise AfError("USAGE_ERROR", "threshold must be between 0 and 255")
        work = work.convert("L").point(lambda p: 255 if p >= threshold else 0)
    if factor != 1.0:
        work = work.resize((max(1, round(work.width * factor)), max(1, round(work.height * factor))),
                           Image.Resampling.LANCZOS)
    changed = (rect is not None or factor != 1.0 or grayscale or contrast != 1.0
               or sharpen or threshold is not None)
    meta = {"backend": backend, "rect": region, "scale": round(factor, 4),
            "grayscale": bool(grayscale), "contrast": float(contrast),
            "sharpen": bool(sharpen), "threshold": threshold}
    if not changed:
        return image, meta, False
    fd, temp_path = tempfile.mkstemp(prefix="af-ocr-", suffix=".png")
    os.close(fd)
    work.save(temp_path)
    return temp_path, meta, True


def read_image_text(image: str | Path, lang: str | None = None, *, backend: str | None = None,
                    rect: Any = None, scale: Any = 1.0, grayscale: bool = False,
                    contrast: float = 1.0, sharpen: bool = False,
                    threshold: int | None = None) -> dict[str, Any]:
    """Read text with optional crop, scale and preprocessing.

    Coordinates in returned lines/boxes always refer to the original full image.
    The OCR engine is the bundled RapidOCR (PaddleOCR PP-OCRv4 ONNX) model.
    ``backend`` is "rapidocr" (default) or "auto" (legacy alias); ``lang`` is
    accepted for API compatibility and ignored by the model backend.
    """
    image = str(image)
    if not image or not Path(image).exists():
        raise AfError("TARGET_NOT_FOUND", f"image file not found: {image}",
                      hint="Pass an existing PNG path, or capture a screenshot first.")
    selected = (backend or _DEFAULT_BACKEND).strip().lower()
    if selected not in ("rapidocr", "auto"):
        raise AfError("USAGE_ERROR", 'backend must be "rapidocr" or "auto"',
                      hint='Use the default backend or backend="rapidocr"; the Windows OCR backend was removed.')
    try:
        contrast_value = float(contrast)
    except (TypeError, ValueError) as exc:
        raise AfError("USAGE_ERROR", "contrast must be a number") from exc
    if contrast_value <= 0 or contrast_value > 10:
        raise AfError("USAGE_ERROR", "contrast must be between 0 and 10")
    if threshold is not None:
        try:
            threshold = int(threshold)
        except (TypeError, ValueError) as exc:
            raise AfError("USAGE_ERROR", "threshold must be an integer 0..255") from exc
    loaded = load_image(image)
    prepared = image
    prep_meta: dict[str, Any] = {}
    temporary = False
    try:
        chosen = "rapidocr"
        prepared, prep_meta, temporary = _prepare_ocr_image(
            image, rect, scale, grayscale, contrast_value, sharpen, threshold, chosen)
        raw = _run_rapidocr(prepared)
    finally:
        if temporary:
            try:
                Path(prepared).unlink(missing_ok=True)
            except OSError:
                pass
    factor = float(prep_meta.get("scale") or 1.0)
    region = prep_meta.get("rect") or {"x": 0, "y": 0, "width": loaded.width, "height": loaded.height}
    lines: list[dict[str, Any]] = []
    for line in raw["lines"]:
        words = []
        for word in (line.get("words") or []):
            words.append({
                "text": str(word.get("text", "")),
                "x": region["x"] + float(word.get("x") or 0) / factor,
                "y": region["y"] + float(word.get("y") or 0) / factor,
                "width": float(word.get("width") or 0) / factor,
                "height": float(word.get("height") or 0) / factor,
            })
        entry: dict[str, Any] = {"text": str(line.get("text", "")), "words": words}
        if "confidence" in line:
            entry["confidence"] = line["confidence"]
        lines.append(entry)
    return {
        "lang": str(raw.get("lang") or lang or ""),
        "backend": prep_meta.get("backend"),
        "width": loaded.width,
        "height": loaded.height,
        "lines": lines,
        "boxes": _boxes_from_lines(lines),
        "text": "\n".join(line["text"] for line in lines),
        "preprocess": prep_meta,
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
                "text": line.get("text", ""),
                "lineText": line.get("text", ""),
                "normalizedLine": normalized,
                "x": x, "y": y,
                "width": right - x, "height": bottom - y,
                "bbox": {"x": x, "y": y, "width": right - x, "height": bottom - y},
                "centerX": (x + right) / 2, "centerY": (y + bottom) / 2,
            })
    filtered = matches[occurrence - 1:] if occurrence > 1 else matches
    if max_results is not None:
        filtered = filtered[:max_results]
    return filtered
