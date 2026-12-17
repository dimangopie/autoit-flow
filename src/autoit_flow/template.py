"""Template capture and normalized cross-correlation template matching.

The matcher is implemented with NumPy FFTs so the core package keeps no
OpenCV dependency. It searches a grayscale template at one or more scales,
suppresses overlapping candidates with IoU-based non-maximum suppression, and
maps coordinates back to the original image and optional screen origin.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .errors import AfError
from .image import clamp_rect, load_image, parse_origin, parse_rect


def _gray_array(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert("L"), dtype=np.float64)


def _integral(arr: np.ndarray) -> np.ndarray:
    return np.pad(arr, ((1, 0), (1, 0)), mode="constant").cumsum(axis=0).cumsum(axis=1)


def _window_sums(integral: np.ndarray, height: int, width: int) -> np.ndarray:
    return (integral[height:, width:] - integral[:-height, width:]
            - integral[height:, :-width] + integral[:-height, :-width])


def _ncc_map(image: np.ndarray, template: np.ndarray) -> np.ndarray | None:
    """Return the normalized cross-correlation map for a valid template placement."""
    ih, iw = image.shape
    th, tw = template.shape
    if th > ih or tw > iw or th == 0 or tw == 0:
        return None
    # Correlation = convolution with the 180-degree rotated template.  Use a
    # full-size FFT and keep only the valid placement region.
    shape = (ih, iw)
    f_img = np.fft.rfft2(image, s=shape)
    f_tpl = np.fft.rfft2(template[::-1, ::-1], s=shape)
    corr = np.fft.irfft2(f_img * f_tpl, s=shape)
    corr = corr[th - 1:ih, tw - 1:iw]
    if corr.shape != (ih - th + 1, iw - tw + 1):
        return None

    ii = _integral(image)
    ii2 = _integral(image * image)
    n = float(th * tw)
    sum_i = _window_sums(ii, th, tw)
    sum_i2 = _window_sums(ii2, th, tw)
    t_mean = float(template.mean())
    t_centered = template - t_mean
    t_norm = float(np.sqrt(np.sum(t_centered * t_centered)))
    var_i = sum_i2 - (sum_i * sum_i) / n
    var_i = np.maximum(var_i, 0.0)
    if t_norm <= 1e-12:
        # A constant template has no variance, so NCC is undefined. Fall back
        # to a mean/standard-deviation distance score in [-1, 1].
        mean_i = sum_i / n
        rmse = np.sqrt(np.maximum(0.0, var_i / n + (mean_i - t_mean) ** 2))
        return np.clip(1.0 - rmse / 255.0, -1.0, 1.0)
    num = corr - t_mean * sum_i
    den = np.sqrt(var_i) * t_norm
    with np.errstate(divide="ignore", invalid="ignore"):
        scores = np.where(den > 1e-12, num / den, 0.0)
    return np.clip(scores, -1.0, 1.0)


def _parse_scales(value: Any) -> list[float]:
    if value is None:
        return [1.0]
    if isinstance(value, (int, float)):
        items = [value]
    elif isinstance(value, str):
        try:
            items = [float(p.strip()) for p in value.split(",") if p.strip()]
        except ValueError as exc:
            raise AfError("USAGE_ERROR", "scales must be numbers between 0.1 and 4") from exc
    elif isinstance(value, (list, tuple)):
        items = list(value)
    else:
        raise AfError("USAGE_ERROR", "scales must be a number or a list of numbers")
    out: list[float] = []
    for item in items:
        try:
            scale = float(item)
        except (TypeError, ValueError) as exc:
            raise AfError("USAGE_ERROR", f"invalid template scale: {item!r}") from exc
        if not (0.1 <= scale <= 4.0):
            raise AfError("USAGE_ERROR", "template scale must be between 0.1 and 4.0")
        if all(abs(scale - s) > 1e-6 for s in out):
            out.append(scale)
    if not out:
        raise AfError("USAGE_ERROR", "scales must contain at least one value")
    if len(out) > 12:
        raise AfError("USAGE_ERROR", "at most 12 template scales are allowed per call")
    return out


def _bbox_iou(a: dict[str, Any], b: dict[str, Any]) -> float:
    ax1, ay1 = a["x"], a["y"]
    ax2, ay2 = ax1 + a["width"], ay1 + a["height"]
    bx1, by1 = b["x"], b["y"]
    bx2, by2 = bx1 + b["width"], by1 + b["height"]
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0, ix2 - ix1), max(0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = a["width"] * a["height"]
    area_b = b["width"] * b["height"]
    return inter / max(1.0, area_a + area_b - inter)


def match_template(
    image_path: str | Path,
    template_path: str | Path,
    *,
    threshold: float = 0.8,
    scales: Any = None,
    rect: Any = None,
    origin: Any = None,
    max_results: int = 20,
    nms_iou: float = 0.3,
    occurrence: int = 1,
    max_results_per_scale: int = 2000,
) -> dict[str, Any]:
    """Find template matches in an image and return ranked candidates.

    ``rect`` limits the search to an image-coordinate region. ``origin`` maps
    image pixels to screen pixels and produces ``screenX``/``screenY`` fields.
    Scores are normalized cross-correlation values in [-1, 1].
    """
    if not (0.0 <= float(threshold) <= 1.0):
        raise AfError("USAGE_ERROR", "threshold must be between 0 and 1")
    if not (0.0 <= float(nms_iou) <= 1.0):
        raise AfError("USAGE_ERROR", "nms_iou must be between 0 and 1")
    if max_results < 1 or max_results > 500:
        raise AfError("USAGE_ERROR", "max_results must be between 1 and 500")
    if occurrence < 1:
        raise AfError("USAGE_ERROR", "occurrence must be >= 1")
    scale_list = _parse_scales(scales)
    origin_pt = parse_origin(origin)

    source = load_image(image_path)
    tpl_loaded = load_image(template_path)
    region = (clamp_rect(source, parse_rect(rect)) if rect is not None else
              {"x": 0, "y": 0, "width": source.width, "height": source.height})
    search = source.image.crop((region["x"], region["y"],
                                region["x"] + region["width"], region["y"] + region["height"]))
    search_gray = _gray_array(search)
    # Keep the template as RGBA when scaling, then convert to grayscale.
    tpl_rgba = tpl_loaded.image

    candidates: list[dict[str, Any]] = []
    scales_used: list[float] = []
    for scale in scale_list:
        tw = max(1, int(round(tpl_loaded.width * scale)))
        th = max(1, int(round(tpl_loaded.height * scale)))
        if tw > search.width or th > search.height:
            continue
        scaled = tpl_rgba.resize((tw, th), Image.Resampling.LANCZOS) if scale != 1.0 else tpl_rgba
        tpl_gray = _gray_array(scaled)
        scores = _ncc_map(search_gray, tpl_gray)
        if scores is None:
            continue
        scales_used.append(scale)
        mask = scores >= threshold
        count = int(mask.sum())
        if count == 0:
            continue
        # Avoid materializing huge plateau sets: keep the top peaks.
        flat = np.flatnonzero(mask.ravel())
        if flat.size > max_results_per_scale:
            vals = scores.ravel()[flat]
            keep = np.argpartition(vals, -max_results_per_scale)[-max_results_per_scale:]
            flat = flat[keep]
        ys, xs = np.unravel_index(flat, scores.shape)
        for y, x in zip(ys.tolist(), xs.tolist()):
            x0, y0 = region["x"] + x, region["y"] + y
            candidates.append({
                "score": round(float(scores[y, x]), 5),
                "scale": scale,
                "x": x0, "y": y0, "width": tw, "height": th,
                "centerX": x0 + tw / 2.0, "centerY": y0 + th / 2.0,
            })

    candidates.sort(key=lambda item: (-item["score"], -item["scale"], item["y"], item["x"]))
    kept: list[dict[str, Any]] = []
    for cand in candidates:
        if all(_bbox_iou(cand, prev) <= nms_iou for prev in kept):
            kept.append(cand)
        if len(kept) >= max_results:
            break

    image_info = {"path": source.path, "width": source.width, "height": source.height}
    template_info = {"path": tpl_loaded.path, "width": tpl_loaded.width, "height": tpl_loaded.height}
    base: dict[str, Any] = {
        "image": image_info,
        "template": template_info,
        "threshold": float(threshold),
        "scales": scales_used,
        "searchRect": region,
        "occurrence": occurrence,
        "found": len(kept) >= occurrence,
        "count": len(kept),
        "matches": [],
    }
    for item in kept[:max(max_results, occurrence)]:
        match = dict(item)
        match["bbox"] = {"x": item["x"], "y": item["y"], "width": item["width"], "height": item["height"]}
        if origin_pt:
            match["screenX"] = origin_pt["x"] + item["centerX"]
            match["screenY"] = origin_pt["y"] + item["centerY"]
            match["screenBbox"] = {
                "x": origin_pt["x"] + item["x"], "y": origin_pt["y"] + item["y"],
                "width": item["width"], "height": item["height"],
            }
            match["x"] = match["screenX"]
            match["y"] = match["screenY"]
        base["matches"].append(match)
    if not base["found"]:
        for key in ("imageX", "imageY", "screenX", "screenY", "bbox", "screenBbox", "x", "y", "score", "scale"):
            base[key] = None
        return base
    chosen = base["matches"][occurrence - 1]
    base["score"] = chosen["score"]
    base["scale"] = chosen["scale"]
    base["imageX"] = chosen["centerX"]
    base["imageY"] = chosen["centerY"]
    base["bbox"] = chosen["bbox"]
    if origin_pt:
        base["screenX"] = chosen["screenX"]
        base["screenY"] = chosen["screenY"]
        base["screenBbox"] = chosen["screenBbox"]
        base["x"], base["y"] = chosen["screenX"], chosen["screenY"]
    else:
        base["x"], base["y"] = chosen["centerX"], chosen["centerY"]
    return base


def save_template_crop(image_path: str | Path, rect: Any, output_path: str | Path) -> dict[str, Any]:
    """Crop ``rect`` from an existing image and save it as a template PNG."""
    source = load_image(image_path)
    if rect is None:
        region = {"x": 0, "y": 0, "width": source.width, "height": source.height}
    else:
        region = clamp_rect(source, parse_rect(rect))
    crop = source.image.crop((region["x"], region["y"],
                              region["x"] + region["width"], region["y"] + region["height"]))
    out = Path(output_path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    crop.save(out)
    return {
        "image": {"path": source.path, "width": source.width, "height": source.height},
        "crop": region,
        "template": {"path": str(out), "width": region["width"], "height": region["height"]},
        "path": str(out),
        "width": region["width"],
        "height": region["height"],
    }
