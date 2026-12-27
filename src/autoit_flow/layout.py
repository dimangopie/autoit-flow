"""ImgL-style semantic UI layout reconstruction on top of RapidOCR.

ImgL (Image to Layout) turns a screenshot into windows and semantic elements
(button / input / label / text ...) using OCR text plus image geometry.
AutoIt Flow reimplements that pipeline with its bundled RapidOCR engine and
Pillow/numpy heuristics, so it stays offline and needs no Tesseract runtime.

All coordinates are image pixels. Pass ``origin`` to also receive screen
coordinates; the shapes keep the conventions used by ``ocr.*`` and
``detect.*`` (``bbox`` / ``imageX`` / ``imageY`` in image pixels,
``screenX`` / ``screenY`` / ``screenBbox`` when an origin is known, and
``x`` / ``y`` aliases that prefer screen coordinates).
"""

from __future__ import annotations

import math
import re
from typing import Any

import numpy as np
from PIL import Image, ImageFilter

from .errors import AfError
from .image import load_image, parse_rect
from .ocr import normalize_ocr_text, read_image_text

ELEMENT_TYPES = ("button", "iconButton", "input", "label", "text", "toolbar")
DEFAULT_LABEL_PROXIMITY_PX = 40.0
_MAX_ELEMENTS = 2000
_DETECTION_ENGINE = "rapidocr+layout-heuristics"


# ---------------------------------------------------------------------------
# geometry helpers
# ---------------------------------------------------------------------------

def _box(x0: float, y0: float, x1: float, y1: float) -> dict[str, int]:
    x0i, y0i = int(round(x0)), int(round(y0))
    x1i, y1i = int(round(x1)), int(round(y1))
    return {"x": x0i, "y": y0i, "width": max(1, x1i - x0i), "height": max(1, y1i - y0i)}


def _area(box: dict[str, Any]) -> float:
    return float(box.get("width") or 0) * float(box.get("height") or 0)


def _center(box: dict[str, Any]) -> tuple[float, float]:
    return (float(box["x"]) + float(box["width"]) / 2.0,
            float(box["y"]) + float(box["height"]) / 2.0)


def _right(box: dict[str, Any]) -> float:
    return float(box["x"]) + float(box["width"])


def _bottom(box: dict[str, Any]) -> float:
    return float(box["y"]) + float(box["height"])


def _contains_point(box: dict[str, Any], x: float, y: float) -> bool:
    return (float(box["x"]) <= x <= _right(box)
            and float(box["y"]) <= y <= _bottom(box))


def _center_in(inner: dict[str, Any], outer: dict[str, Any]) -> bool:
    cx, cy = _center(inner)
    return _contains_point(outer, cx, cy)


def _intersection_area(a: dict[str, Any], b: dict[str, Any]) -> float:
    x0 = max(float(a["x"]), float(b["x"]))
    y0 = max(float(a["y"]), float(b["y"]))
    x1 = min(_right(a), _right(b))
    y1 = min(_bottom(a), _bottom(b))
    if x1 <= x0 or y1 <= y0:
        return 0.0
    return (x1 - x0) * (y1 - y0)


def _iou(a: dict[str, Any], b: dict[str, Any]) -> float:
    inter = _intersection_area(a, b)
    if inter <= 0:
        return 0.0
    union = _area(a) + _area(b) - inter
    return inter / union if union > 0 else 0.0


def _box_gap(a: dict[str, Any], b: dict[str, Any]) -> float:
    """Euclidean gap between two boxes; zero when they touch or overlap."""
    dx = max(0.0, float(a["x"]) - _right(b), float(b["x"]) - _right(a))
    dy = max(0.0, float(a["y"]) - _bottom(b), float(b["y"]) - _bottom(a))
    return math.hypot(dx, dy)


def _clamp_conf(value: Any, default: float = 0.5) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number > 1.0:
        number = number / 100.0
    return round(max(0.0, min(1.0, number)), 4)


# ---------------------------------------------------------------------------
# image geometry heuristics
# ---------------------------------------------------------------------------

def _detect_titlebar(arr: np.ndarray, width: int, height: int) -> list[dict[str, Any]]:
    band = max(20, int(height * 0.045))
    if band >= height // 2:
        return []
    top = arr[0:band, :, :].reshape(-1, 3).mean(axis=0)
    below = arr[band:min(height, band * 3), :, :].reshape(-1, 3).mean(axis=0)
    diff = float(np.abs(top - below).sum())
    if diff < 18:
        return []
    return [{
        "role": "titlebar",
        "bbox": _box(0, 0, width, band),
        "confidence": 0.72 if diff > 40 else 0.55,
        "source": "titlebar-band",
    }]


def _detect_panels(arr: np.ndarray, width: int, height: int, *, grid: int = 12) -> list[dict[str, Any]]:
    """Coarse color-grid clustering for window-like regions (ImgL heuristic)."""
    cells: dict[tuple[int, int], np.ndarray] = {}
    for gy in range(grid):
        y0 = gy * height // grid
        y1 = (gy + 1) * height // grid
        if y1 <= y0:
            continue
        for gx in range(grid):
            x0 = gx * width // grid
            x1 = (gx + 1) * width // grid
            if x1 <= x0:
                continue
            block = arr[y0:y1, x0:x1].reshape(-1, 3)
            if block.size:
                cells[(gx, gy)] = block.mean(axis=0)

    seen: set[tuple[int, int]] = set()
    regions: list[dict[str, Any]] = []
    for start in cells:
        if start in seen:
            continue
        stack = [start]
        seen.add(start)
        component: list[tuple[int, int]] = []
        while stack:
            cur = stack.pop()
            component.append(cur)
            gx, gy = cur
            color = cells[cur]
            for neighbor in ((gx + 1, gy), (gx - 1, gy), (gx, gy + 1), (gx, gy - 1)):
                if neighbor in seen or neighbor not in cells:
                    continue
                if float(np.abs(cells[neighbor] - color).sum()) <= 24:
                    seen.add(neighbor)
                    stack.append(neighbor)
        xs = [cell[0] for cell in component]
        ys = [cell[1] for cell in component]
        min_gx, max_gx = min(xs), max(xs)
        min_gy, max_gy = min(ys), max(ys)
        bbox_cells = (max_gx - min_gx + 1) * (max_gy - min_gy + 1)
        if len(component) / bbox_cells < 0.65:
            continue
        x0 = min_gx * width // grid
        y0 = min_gy * height // grid
        x1 = min(width, (max_gx + 1) * width // grid)
        y1 = min(height, (max_gy + 1) * height // grid)
        ratio = ((x1 - x0) * (y1 - y0)) / max(1.0, width * height)
        if ratio < 0.12:
            continue
        regions.append({
            "role": "window" if ratio >= 0.25 else "panel",
            "bbox": _box(x0, y0, x1, y1),
            "confidence": round(min(0.9, 0.5 + ratio), 3),
            "source": "color-grid",
            "areaRatio": round(ratio, 3),
        })
    regions.sort(key=lambda item: _area(item["bbox"]), reverse=True)
    kept: list[dict[str, Any]] = []
    for region in regions:
        if any(_iou(region["bbox"], other["bbox"]) >= 0.85 for other in kept):
            continue
        kept.append(region)
    return kept


def _connected_components(mask: np.ndarray) -> list[tuple[int, int, int, int, int]]:
    """4-connected components as (x0, y0, x1, y1, pixel_count)."""
    height, width = mask.shape
    visited = np.zeros((height, width), dtype=bool)
    components: list[tuple[int, int, int, int, int]] = []
    for start_y, start_x in np.argwhere(mask):
        sy, sx = int(start_y), int(start_x)
        if visited[sy, sx]:
            continue
        stack = [(sy, sx)]
        visited[sy, sx] = True
        min_x = max_x = sx
        min_y = max_y = sy
        count = 0
        while stack:
            y, x = stack.pop()
            count += 1
            if x < min_x:
                min_x = x
            if x > max_x:
                max_x = x
            if y < min_y:
                min_y = y
            if y > max_y:
                max_y = y
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < height and 0 <= nx < width and mask[ny, nx] and not visited[ny, nx]:
                    visited[ny, nx] = True
                    stack.append((ny, nx))
        components.append((min_x, min_y, max_x + 1, max_y + 1, count))
    return components


def _scan_rectangular_frames(edges: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Find rectangle-like frames in a downsampled edge map (ImgL scan)."""
    height, width = edges.shape
    rects: list[tuple[int, int, int, int]] = []
    seen: set[tuple[int, int, int, int]] = set()
    for y_idx, x_idx in np.argwhere(edges):
        y, x = int(y_idx), int(x_idx)
        if y < 1 or x < 1 or y >= height - 2 or x >= width - 2:
            continue
        # ``_looks_like_frame``: at least 4 edge pixels along the short top/left arms.
        if int(edges[y, x:x + 8].sum()) + int(edges[y:y + 4, x].sum()) < 4:
            continue
        x1 = x
        while x1 < width - 1 and edges[y:min(height, y + 6), x1].any():
            x1 += 1
        y1 = y
        while y1 < height - 1 and edges[y1, x:min(width, x + 12)].any():
            y1 += 1
        if x1 - x < 6 or y1 - y < 3:
            continue
        key = (x, y, x1, y1)
        if key in seen:
            continue
        seen.add(key)
        rects.append(key)
        if len(rects) >= 4000:
            break
    return rects


def _detect_frames(image: Image.Image, *, scan_width: int = 480, max_frames: int = 64) -> list[dict[str, Any]]:
    """Detect input/button-like rectangles from image edges."""
    width, height = image.size
    if width < 16 or height < 16:
        return []
    scale = min(1.0, scan_width / float(width))
    sw = max(8, int(round(width * scale)))
    sh = max(8, int(round(height * scale)))
    gray = image.convert("L").resize((sw, sh), Image.Resampling.BILINEAR)
    edges = np.asarray(gray.filter(ImageFilter.FIND_EDGES), dtype=np.uint8) > 40
    edges[0, :] = edges[-1, :] = edges[:, 0] = edges[:, -1] = False
    raw_rects = _scan_rectangular_frames(edges)

    candidates: list[dict[str, Any]] = []
    inverse = 1.0 / scale
    for x, y, x1, y1 in raw_rects:
        box = _box(x * inverse, y * inverse, x1 * inverse, y1 * inverse)
        bw, bh = box["width"], box["height"]
        if bw < 24 or bh < 12:
            continue
        if bw > width * 0.85 or bh > height * 0.45:
            continue
        aspect = bw / max(1.0, bh)
        if aspect < 0.6 or aspect > 20.0:
            continue
        candidates.append({"bbox": box, "aspect": round(aspect, 3), "source": "frame"})

    candidates.sort(key=lambda item: _area(item["bbox"]), reverse=True)
    kept: list[dict[str, Any]] = []
    for candidate in candidates:
        if any(_iou(candidate["bbox"], other["bbox"]) >= 0.6 for other in kept):
            continue
        kept.append(candidate)
        if len(kept) >= max_frames:
            break
    return kept


def _prune_overlaps(items: list[dict[str, Any]], *, iou_threshold: float = 0.55) -> list[dict[str, Any]]:
    """Drop near-duplicate boxes, keeping the largest of each overlapping group."""
    ordered = sorted(items, key=lambda item: _area(item["bbox"]), reverse=True)
    kept: list[dict[str, Any]] = []
    for item in ordered:
        if any(_iou(item["bbox"], other["bbox"]) >= iou_threshold for other in kept):
            continue
        kept.append(item)
    return kept


def _uniform_fraction(arr: np.ndarray, box: dict[str, Any], *, tolerance: int = 18) -> float:
    """Share of pixels close to the region's median color (filled controls score high)."""
    height, width = arr.shape[:2]
    x0 = max(0, int(box["x"]))
    y0 = max(0, int(box["y"]))
    x1 = min(width, int(box["x"]) + int(box["width"]))
    y1 = min(height, int(box["y"]) + int(box["height"]))
    if x1 <= x0 or y1 <= y0:
        return 0.0
    region = arr[y0:y1, x0:x1]
    if region.shape[0] * region.shape[1] > 60000:
        step = max(1, int(math.sqrt(region.shape[0] * region.shape[1] / 60000.0)))
        region = region[::step, ::step]
    pixels = region.reshape(-1, 3).astype(np.int16)
    median = np.median(pixels, axis=0)
    return float((np.abs(pixels - median).max(axis=1) <= tolerance).mean())


def _detect_contrast_blobs(image: Image.Image, *, scan_width: int = 320,
                           max_blobs: int = 32) -> list[dict[str, Any]]:
    """Detect high-contrast blobs (filled/bordered buttons and icons)."""
    width, height = image.size
    if width < 16 or height < 16:
        return []
    scale = min(1.0, scan_width / float(width))
    sw = max(16, int(round(width * scale)))
    sh = max(16, int(round(height * scale)))
    small = image.convert("RGB").resize((sw, sh), Image.Resampling.BILINEAR)
    pixels = np.asarray(small, dtype=np.int16)

    padded = np.pad(pixels, ((1, 1), (1, 1), (0, 0)), mode="edge")
    neighbor_sum = np.zeros_like(pixels)
    for dy in (0, 1, 2):
        for dx in (0, 1, 2):
            if dx == 1 and dy == 1:
                continue
            neighbor_sum += padded[dy:dy + sh, dx:dx + sw]
    neighbor = neighbor_sum // 8
    mask = np.abs(pixels - neighbor).sum(axis=2) > 28

    total = sw * sh
    min_area = max(4, int(total * 0.00015))
    max_area = max(min_area + 1, int(total * 0.012))
    inverse = 1.0 / scale
    blobs: list[dict[str, Any]] = []
    for x0, y0, x1, y1, count in _connected_components(mask):
        if count < min_area or count > max_area:
            continue
        rw, rh = x1 - x0, y1 - y0
        if rw < 2 or rh < 2:
            continue
        aspect = rw / rh
        if aspect < 0.25 or aspect > 6.0:
            continue
        box = _box(x0 * inverse, y0 * inverse, x1 * inverse, y1 * inverse)
        bw, bh = box["width"], box["height"]
        if bw < 8 or bh < 8 or bw > width * 0.4 or bh > height * 0.2:
            continue
        confidence = 0.68 if 1.5 <= aspect <= 4.0 else 0.45
        blobs.append({"bbox": box, "aspect": round(aspect, 3),
                      "confidence": confidence, "source": "contrastBlob"})
    blobs.sort(key=lambda item: (-item["confidence"], -_area(item["bbox"])))
    return blobs[:max_blobs]


# ---------------------------------------------------------------------------
# OCR + classification
# ---------------------------------------------------------------------------

def _ocr_items(ocr_result: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for line in ocr_result.get("lines") or []:
        text = str(line.get("text") or "")
        if not text.strip():
            continue
        words = line.get("words") or []
        if words:
            x = min(float(word.get("x", 0)) for word in words)
            y = min(float(word.get("y", 0)) for word in words)
            right = max(float(word.get("x", 0)) + float(word.get("width", 0)) for word in words)
            bottom = max(float(word.get("y", 0)) + float(word.get("height", 0)) for word in words)
            box = _box(x, y, right, bottom)
        else:
            continue
        items.append({"text": text, "bbox": box,
                      "confidence": _clamp_conf(line.get("confidence", 1.0), 1.0)})
    return items


def _blob_is_mostly_text(blob: dict[str, Any], ocr_items: list[dict[str, Any]]) -> bool:
    blob_area = _area(blob)
    if blob_area <= 0:
        return False
    for item in ocr_items:
        text_box = item["bbox"]
        inter = _intersection_area(blob, text_box)
        if inter <= 0:
            continue
        text_area = _area(text_box)
        if inter >= 0.45 * blob_area:
            return True
        if text_area > 0 and inter >= 0.6 * text_area and blob_area <= 1.6 * text_area:
            return True
    return False


def _text_role(text: str) -> str:
    clean = text.strip()
    if not clean:
        return "text"
    if clean.endswith((":", "：")) and len(clean) <= 30:
        return "label"
    words = clean.split()
    if len(words) <= 3 and len(clean) <= 28 and not clean.isupper():
        return "label"
    return "text"


def _nearest_label(frame: dict[str, Any], ocr_items: list[dict[str, Any]],
                   used: set[int], *, max_distance: float) -> tuple[int, dict[str, Any]] | None:
    best: tuple[int, dict[str, Any]] | None = None
    best_distance = max_distance
    _, frame_cy = _center(frame)
    for index, item in enumerate(ocr_items):
        if index in used:
            continue
        label = item["bbox"]
        text = item["text"].strip()
        if len(text) > 40 or len(text.split()) > 6:
            continue
        label_right = _right(label)
        label_cy = float(label["y"]) + float(label["height"]) / 2.0
        if label_right <= float(frame["x"]) + 8 and abs(label_cy - frame_cy) <= max(label["height"], frame["height"]):
            distance = _box_gap(label, frame)
        elif _bottom(label) <= float(frame["y"]) + 6 and (
                float(label["x"]) < _right(frame) and _right(label) > float(frame["x"])):
            distance = _box_gap(label, frame)
        else:
            continue
        if distance < best_distance:
            best_distance = distance
            best = (index, item)
    return best


def _classify_frames(frames: list[dict[str, Any]], ocr_items: list[dict[str, Any]],
                     arr: np.ndarray, width: int, height: int, *, detect_buttons: bool,
                     detect_inputs: bool) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split detected frames into input candidates and button candidates."""
    inputs: list[dict[str, Any]] = []
    buttons: list[dict[str, Any]] = []
    for candidate in frames:
        box = candidate["bbox"]
        bw, bh = box["width"], box["height"]
        aspect = bw / max(1.0, bh)
        inside = [item for item in ocr_items
                  if _center_in(item["bbox"], box) or _iou(item["bbox"], box) >= 0.2]
        text = " ".join(item["text"] for item in inside).strip()
        compact = normalize_ocr_text(text)
        if inside:
            text_area = sum(_intersection_area(item["bbox"], box) for item in inside)
            coverage = text_area / max(1.0, _area(box))
            max_text_height = max(float(item["bbox"]["height"]) for item in inside)
        else:
            coverage = 0.0
            max_text_height = 0.0
        # A frame that hugs glyphs tightly is the outline of text, not a control.
        if inside and coverage > 0.5:
            continue
        # Filled rectangles (inputs, buttons) are dominated by one background color.
        if _uniform_fraction(arr, box) < 0.5:
            continue

        if detect_inputs and 2.0 <= aspect <= 18.0 and bw >= 40 and bh >= 16 \
                and bh <= height * 0.12 and bw <= width * 0.8:
            # A short label inside a narrow frame is far more likely a button.
            padded = not inside or bh >= max_text_height * 1.2 + 4
            if padded and not (text and len(compact) <= 4 and aspect < 4.0):
                inputs.append({"bbox": box, "confidence": 0.65 if text else 0.5,
                               "source": "frame"})
                continue

        if not detect_buttons:
            continue
        looks_like_button = (bool(text) and 0.6 <= aspect <= 5.5
                             and bh <= min(height * 0.14, 160) and bw <= width * 0.45
                             and len(compact) <= 16 and bh >= max_text_height * 1.15 + 2)
        looks_like_icon = (not text and 0.6 <= aspect <= 1.6 and bw <= 64 and bh <= 64)
        if looks_like_button or looks_like_icon:
            role = "iconButton" if looks_like_icon else "button"
            buttons.append({"bbox": box, "role": role, "text": text or None,
                            "confidence": 0.7 if text else 0.5, "source": "frame"})
    return inputs, buttons


def _blob_buttons(blobs: list[dict[str, Any]], ocr_items: list[dict[str, Any]],
                  width: int, height: int) -> list[dict[str, Any]]:
    buttons: list[dict[str, Any]] = []
    for blob in blobs:
        box = blob["bbox"]
        if _blob_is_mostly_text(box, ocr_items):
            continue
        inside = [item["text"] for item in ocr_items if _center_in(item["bbox"], box)]
        text = " ".join(inside).strip() or None
        if text and len(normalize_ocr_text(text)) > 12:
            continue
        aspect = box["width"] / max(1.0, box["height"])
        role = "iconButton" if not text and box["width"] <= 48 and box["height"] <= 48 \
            and 0.6 <= aspect <= 1.6 else "button"
        buttons.append({"bbox": box, "role": role, "text": text,
                        "confidence": blob["confidence"], "source": "contrastBlob"})
    return buttons


def _assign(items: list[dict[str, Any]], windows: list[dict[str, Any]]) -> tuple[
        dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    buckets: dict[str, list[dict[str, Any]]] = {window["id"]: [] for window in windows}
    orphans: list[dict[str, Any]] = []
    for item in items:
        cx, cy = _center(item["bbox"])
        matches = [window for window in windows if _contains_point(window["bbox"], cx, cy)]
        if not matches:
            orphans.append(item)
            continue
        owner = min(matches, key=lambda window: _area(window["bbox"]))
        buckets[owner["id"]].append(item)
    return buckets, orphans


def _compose_window(window: dict[str, Any], ocr_items: list[dict[str, Any]],
                    buttons: list[dict[str, Any]], inputs: list[dict[str, Any]],
                    *, label_proximity_px: float) -> list[dict[str, Any]]:
    used: set[int] = set()
    drafts: list[dict[str, Any]] = []

    for button in sorted(buttons, key=lambda item: (item["bbox"]["y"], item["bbox"]["x"])):
        matched = [(index, item) for index, item in enumerate(ocr_items)
                   if index not in used and _center_in(item["bbox"], button["bbox"])]
        text = " ".join(item["text"] for _, item in matched).strip() or button.get("text")
        for index, _ in matched:
            used.add(index)
        drafts.append({
            "type": button["role"], "text": text, "bbox": button["bbox"],
            "confidence": _clamp_conf(button["confidence"]),
            "clickable": True, "source": button["source"], "windowId": window["id"],
        })

    for frame in sorted(inputs, key=lambda item: (item["bbox"]["y"], item["bbox"]["x"])):
        box = frame["bbox"]
        matched = [(index, item) for index, item in enumerate(ocr_items)
                   if index not in used and _center_in(item["bbox"], box)]
        text = " ".join(item["text"] for _, item in matched).strip() or None
        for index, _ in matched:
            used.add(index)
        label_match = _nearest_label(box, ocr_items, used, max_distance=label_proximity_px)
        label_text = None
        if label_match is not None:
            label_index, label_item = label_match
            used.add(label_index)
            label_text = label_item["text"]
            drafts.append({
                "type": "label", "text": label_text, "bbox": label_item["bbox"],
                "confidence": label_item["confidence"], "clickable": False,
                "source": "ocr", "windowId": window["id"],
            })
        drafts.append({
            "type": "input", "text": text, "label": label_text, "bbox": box,
            "confidence": _clamp_conf(frame["confidence"]),
            "clickable": True, "source": frame["source"], "windowId": window["id"],
        })

    remaining = [(index, item) for index, item in enumerate(ocr_items) if index not in used]
    for _, item in sorted(remaining, key=lambda pair: (pair[1]["bbox"]["y"], pair[1]["bbox"]["x"])):
        drafts.append({
            "type": _text_role(item["text"]), "text": item["text"], "bbox": item["bbox"],
            "confidence": item["confidence"], "clickable": False,
            "source": "ocr", "windowId": window["id"],
        })

    drafts.sort(key=lambda item: (item["bbox"]["y"], item["bbox"]["x"]))
    return drafts


def _finalize_elements(drafts: list[dict[str, Any]], *, id_prefix: str,
                       origin: dict[str, float] | None) -> list[dict[str, Any]]:
    counters: dict[str, int] = {}
    elements: list[dict[str, Any]] = []
    for draft in drafts:
        role = draft["type"]
        counters[role] = counters.get(role, 0) + 1
        element_id = f"{id_prefix}{role}-{counters[role]}"
        cx, cy = _center(draft["bbox"])
        element: dict[str, Any] = {
            "id": element_id,
            "type": role,
            "text": draft.get("text"),
            "bbox": dict(draft["bbox"]),
            "imageX": round(cx, 1),
            "imageY": round(cy, 1),
            "confidence": draft.get("confidence"),
            "clickable": bool(draft.get("clickable")),
            "windowId": draft.get("windowId"),
            "source": draft.get("source"),
        }
        if draft.get("label") is not None:
            element["label"] = draft["label"]
        if origin:
            box = draft["bbox"]
            element["screenX"] = round(float(origin["x"]) + cx, 1)
            element["screenY"] = round(float(origin["y"]) + cy, 1)
            element["screenBbox"] = {
                "x": float(origin["x"]) + float(box["x"]),
                "y": float(origin["y"]) + float(box["y"]),
                "width": float(box["width"]),
                "height": float(box["height"]),
            }
            element["x"] = element["screenX"]
            element["y"] = element["screenY"]
        else:
            element["x"] = element["imageX"]
            element["y"] = element["imageY"]
        elements.append(element)
    return elements


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------

def analyze_layout(image_path: str, *, origin: dict[str, float] | None = None,
                   ocr_result: dict[str, Any] | None = None,
                   detect_buttons: bool = True, detect_panels: bool = True,
                   detect_inputs: bool = True,
                   label_proximity_px: float = DEFAULT_LABEL_PROXIMITY_PX,
                   id_prefix: str = "") -> dict[str, Any]:
    """Analyze a screenshot and return an ImgL-style semantic scene dict.

    ``ocr_result`` may be supplied to reuse an existing ``ocr.read`` result
    (and to unit-test the heuristics without running OCR).
    """
    if not isinstance(label_proximity_px, (int, float)) or not (0 <= float(label_proximity_px) <= 1000):
        raise AfError("USAGE_ERROR", "labelProximityPx must be between 0 and 1000")
    loaded = load_image(image_path)
    image = loaded.image
    width, height = loaded.width, loaded.height
    if ocr_result is None:
        ocr_result = read_image_text(image_path)
    ocr_items = _ocr_items(ocr_result)

    arr = np.asarray(image.convert("RGB"), dtype=np.uint8)
    titlebars: list[dict[str, Any]] = []
    panels: list[dict[str, Any]] = []
    frames: list[dict[str, Any]] = []
    blobs: list[dict[str, Any]] = []
    if detect_panels:
        titlebars = _detect_titlebar(arr, width, height)
        panels = _detect_panels(arr, width, height)
    if detect_buttons or detect_inputs:
        frames = _prune_overlaps(_detect_frames(image), iou_threshold=0.4)
    if detect_buttons:
        blobs = _detect_contrast_blobs(image)

    inputs, frame_buttons = _classify_frames(frames, ocr_items, arr, width, height,
                                             detect_buttons=detect_buttons,
                                             detect_inputs=detect_inputs)
    blob_buttons = _blob_buttons(blobs, ocr_items, width, height) if detect_buttons else []
    accepted_buttons: list[dict[str, Any]] = list(frame_buttons)
    for candidate in blob_buttons:
        if any(_iou(candidate["bbox"], other["bbox"]) >= 0.4 for other in accepted_buttons):
            continue
        if any(_iou(candidate["bbox"], frame["bbox"]) >= 0.4 for frame in inputs):
            continue
        accepted_buttons.append(candidate)

    full_box = {"x": 0, "y": 0, "width": width, "height": height}
    panel_sources: list[dict[str, Any]] = []
    for panel in panels:
        box = panel["bbox"]
        if _iou(box, full_box) >= 0.9:
            continue
        edges = sum((
            box["x"] <= 1, box["y"] <= 1,
            box["x"] + box["width"] >= width - 1, box["y"] + box["height"] >= height - 1,
        ))
        if edges >= 2 and _area(box) >= 0.6 * width * height:
            continue  # a background color region, not a separate window
        panel_sources.append(panel)
    window_sources = [
        {"role": "window", "bbox": full_box, "confidence": 1.0, "source": "image"},
        *panel_sources,
    ]
    windows: list[dict[str, Any]] = []
    for index, source in enumerate(window_sources):
        windows.append({
            "id": f"win-{index}",
            "bbox": dict(source["bbox"]),
            "title": None,
            "z": len(window_sources) - index,
            "role": source["role"],
            "source": source.get("source", "image"),
            "elementIds": [],
        })

    ocr_buckets, orphan_ocr = _assign(ocr_items, windows)
    button_buckets, orphan_buttons = _assign(accepted_buttons, windows)
    input_buckets, orphan_inputs = _assign(inputs, windows)

    drafts: list[dict[str, Any]] = []
    for window in windows:
        window_ocr = ocr_buckets.get(window["id"], [])
        window_buttons = [
            {**button, "bbox": button["bbox"]} for button in button_buckets.get(window["id"], [])
        ]
        window_inputs = input_buckets.get(window["id"], [])
        window_drafts = _compose_window(window, window_ocr, window_buttons, window_inputs,
                                        label_proximity_px=float(label_proximity_px))
        # Window title from OCR inside the detected title-bar band.
        if titlebars and window["source"] != "image":
            titlebar = titlebars[0]["bbox"]
            if float(window["bbox"]["y"]) <= _bottom(titlebar):
                title_parts = [item["text"] for item in window_ocr
                               if _center_in(item["bbox"], titlebar)]
                if title_parts:
                    window["title"] = " ".join(title_parts).strip()[:80] or None
        drafts.extend(window_drafts)

    orphan_drafts: list[dict[str, Any]] = []
    for orphan in orphan_ocr:
        orphan_drafts.append({
            "type": _text_role(orphan["text"]), "text": orphan["text"], "bbox": orphan["bbox"],
            "confidence": orphan["confidence"], "clickable": False,
            "source": "ocr", "windowId": None,
        })
    for button in orphan_buttons:
        orphan_drafts.append({
            "type": button["role"], "text": button.get("text"), "bbox": button["bbox"],
            "confidence": _clamp_conf(button["confidence"]), "clickable": True,
            "source": button["source"], "windowId": None,
        })
    for frame in orphan_inputs:
        orphan_drafts.append({
            "type": "input", "text": None, "label": None, "bbox": frame["bbox"],
            "confidence": _clamp_conf(frame["confidence"]), "clickable": True,
            "source": frame["source"], "windowId": None,
        })
    orphan_drafts.sort(key=lambda item: (item["bbox"]["y"], item["bbox"]["x"]))
    drafts.extend(orphan_drafts)

    if len(drafts) > _MAX_ELEMENTS:
        raise AfError("USAGE_ERROR", f"layout produced {len(drafts)} elements (limit {_MAX_ELEMENTS})",
                      hint="Analyze a smaller rect/window region, or disable button/input detection.")

    elements = _finalize_elements(drafts, id_prefix=id_prefix, origin=origin)
    element_by_window: dict[str, list[str]] = {window["id"]: [] for window in windows}
    for element in elements:
        window_id = element.get("windowId")
        if window_id in element_by_window:
            element_by_window[window_id].append(element["id"])
    for window in windows:
        window["elementIds"] = element_by_window[window["id"]]

    role_counts: dict[str, int] = {}
    for element in elements:
        role_counts[element["type"]] = role_counts.get(element["type"], 0) + 1

    scene: dict[str, Any] = {
        "image": loaded.path,
        "width": width,
        "height": height,
        "windows": windows,
        "elements": elements,
        "ocrBoxes": [{"text": item["text"], "bbox": dict(item["bbox"]),
                      "confidence": item["confidence"]} for item in ocr_items],
        "metadata": {
            "engine": _DETECTION_ENGINE,
            "ocrBackend": "rapidocr",
            "elementCount": len(elements),
            "windowCount": len(windows),
            "roleCounts": role_counts,
            "labelProximityPx": float(label_proximity_px),
            "detectButtons": bool(detect_buttons),
            "detectPanels": bool(detect_panels),
            "detectInputs": bool(detect_inputs),
        },
    }
    if origin:
        scene["origin"] = {"x": float(origin["x"]), "y": float(origin["y"])}
    return scene


def _normalize_type(value: Any) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        items = [part.strip() for part in value.split(",") if part.strip()]
    elif isinstance(value, (list, tuple, set)):
        items = [str(part).strip() for part in value if str(part).strip()]
    else:
        raise AfError("USAGE_ERROR", "type must be an element type name or a list of them")
    out: list[str] = []
    aliases = {
        "iconbutton": "iconButton", "icon": "iconButton", "icon_button": "iconButton",
        "button": "button", "input": "input", "label": "label", "text": "text",
        "toolbar": "toolbar",
    }
    for item in items:
        key = item.strip().lower().replace("-", "").replace("_", "")
        role = aliases.get(key)
        if role is None:
            raise AfError("USAGE_ERROR", f"unknown element type: {item}",
                          hint=f"Use one of: {', '.join(ELEMENT_TYPES)}")
        if role not in out:
            out.append(role)
    return out


def find_layout_elements(elements: list[dict[str, Any]], *, text: str | None = None,
                         type: Any = None, clickable: bool | None = None,
                         min_confidence: float | None = None,
                         within: Any = None, regex: bool = False,
                         case_sensitive: bool = False) -> list[dict[str, Any]]:
    """Filter layout elements by text, type, clickability or region (image pixels)."""
    roles = _normalize_type(type)
    needle = None
    compiled = None
    if text is not None:
        if not isinstance(text, str) or not text:
            raise AfError("USAGE_ERROR", "text must be a non-empty string")
        if regex:
            try:
                compiled = re.compile(text, 0 if case_sensitive else re.IGNORECASE)
            except re.error as exc:
                raise AfError("USAGE_ERROR", f"invalid regex: {exc}") from exc
        else:
            needle = text if case_sensitive else text.lower()
            needle = re.sub(r"\s+", "", needle)
    region = parse_rect(within) if within is not None else None
    threshold = None
    if min_confidence is not None:
        try:
            threshold = float(min_confidence)
        except (TypeError, ValueError) as exc:
            raise AfError("USAGE_ERROR", "minConfidence must be a number") from exc
        if not 0.0 <= threshold <= 1.0:
            raise AfError("USAGE_ERROR", "minConfidence must be between 0 and 1")

    matches: list[dict[str, Any]] = []
    for element in elements:
        if roles is not None and element.get("type") not in roles:
            continue
        if clickable is not None and bool(element.get("clickable")) is not bool(clickable):
            continue
        if threshold is not None and float(element.get("confidence") or 0.0) < threshold:
            continue
        if region is not None and not _center_in(element["bbox"], region):
            continue
        if text is not None:
            body = element.get("text")
            if not isinstance(body, str) or not body:
                continue
            if compiled is not None:
                if not compiled.search(body):
                    continue
            else:
                haystack = body if case_sensitive else body.lower()
                haystack = re.sub(r"\s+", "", haystack)
                if needle not in haystack:
                    continue
        matches.append(element)
    return matches
