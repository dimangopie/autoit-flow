"""PNG/image inspection helpers (color sample and connected-region find)."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from .errors import AfError


@dataclass
class LoadedImage:
    path: str
    width: int
    height: int
    image: Image.Image


def load_image(path: str | Path) -> LoadedImage:
    file = Path(path)
    if not path or not file.exists():
        raise AfError("TARGET_NOT_FOUND", f"image file not found: {path}",
                      hint="Pass an existing image path (for example the path returned by Runtime.screen.shot()).")
    try:
        img = Image.open(file)
        img.load()
        img = img.convert("RGBA")
    except Exception as exc:
        raise AfError("USAGE_ERROR", f'cannot decode image "{path}": {exc}',
                      hint="Pass a valid image file readable by Pillow.") from exc
    return LoadedImage(str(file), img.width, img.height, img)


def rgb_to_hex(color: dict[str, float]) -> str:
    def h(n: float) -> str:
        return f"{max(0, min(255, round(n))):02x}"
    return f"#{h(color['r'])}{h(color['g'])}{h(color['b'])}"


def parse_color(value: Any) -> dict[str, int]:
    if isinstance(value, str):
        s = value.strip()
        if s.lower().startswith("0x"):
            s = s[2:]
        s = s.lstrip("#")
        if len(s) == 3 and all(c in "0123456789abcdefABCDEF" for c in s):
            return {"r": int(s[0] * 2, 16), "g": int(s[1] * 2, 16), "b": int(s[2] * 2, 16)}
        if len(s) == 6 and all(c in "0123456789abcdefABCDEF" for c in s):
            return {"r": int(s[0:2], 16), "g": int(s[2:4], 16), "b": int(s[4:6], 16)}
        raise AfError("USAGE_ERROR", f'invalid color "{value}"', hint="Use hex like #ff8800 or #f80.")
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        return parse_color({"r": value[0], "g": value[1], "b": value[2]})
    if isinstance(value, dict) and all(k in value for k in ("r", "g", "b")):
        try:
            return {"r": round(float(value["r"])), "g": round(float(value["g"])), "b": round(float(value["b"]))}
        except (TypeError, ValueError):
            pass
    raise AfError("USAGE_ERROR", f"invalid color value: {value!r}")


def parse_rect(value: Any) -> dict[str, int] | None:
    if value is None:
        return None
    obj: dict[str, Any]
    if isinstance(value, str):
        parts = [p.strip() for p in value.split(",")]
        try:
            nums = [float(p) for p in parts]
        except ValueError:
            nums = []
        if len(nums) != 4:
            raise AfError("USAGE_ERROR", f'rect must be "x,y,w,h" (got "{value}")')
        obj = {"x": nums[0], "y": nums[1], "width": nums[2], "height": nums[3]}
    elif isinstance(value, (list, tuple)) and len(value) == 4:
        obj = {"x": value[0], "y": value[1], "width": value[2], "height": value[3]}
    elif isinstance(value, dict):
        obj = value
    else:
        raise AfError("USAGE_ERROR", "rect must be {x,y,width,height} or [x,y,width,height]")
    try:
        x, y, width, height = (float(obj[k]) for k in ("x", "y", "width", "height"))
    except (KeyError, TypeError, ValueError) as exc:
        raise AfError("USAGE_ERROR", "rect requires numeric x, y, width > 0, height > 0") from exc
    if width <= 0 or height <= 0:
        raise AfError("USAGE_ERROR", "rect requires numeric x, y, width > 0, height > 0")
    return {"x": round(x), "y": round(y), "width": round(width), "height": round(height)}


def clamp_rect(img: LoadedImage, rect: dict[str, int]) -> dict[str, int]:
    x = max(0, min(img.width, rect["x"]))
    y = max(0, min(img.height, rect["y"]))
    right = max(x, min(img.width, rect["x"] + rect["width"]))
    bottom = max(y, min(img.height, rect["y"] + rect["height"]))
    if right <= x or bottom <= y:
        raise AfError("USAGE_ERROR",
                      f"rect {rect['x']},{rect['y']},{rect['width']},{rect['height']} is outside the image "
                      f"({img.width}x{img.height})")
    return {"x": x, "y": y, "width": right - x, "height": bottom - y}


def _pixel(img: LoadedImage, x: int, y: int) -> tuple[int, int, int, int]:
    return img.image.getpixel((x, y))


def sample_color(img: LoadedImage, *, x: float | None = None, y: float | None = None,
                 mode: str | None = None, rect: Any = None) -> dict[str, Any]:
    mode_value = (mode or ("average" if rect is not None else "point")).lower()
    image_info = {"path": img.path, "width": img.width, "height": img.height}
    if mode_value in ("point", "center"):
        px = img.width // 2 if mode_value == "center" or x is None else round(float(x))
        py = img.height // 2 if mode_value == "center" or y is None else round(float(y))
        if px < 0 or py < 0 or px >= img.width or py >= img.height:
            raise AfError("USAGE_ERROR", f"point ({px},{py}) is outside the image ({img.width}x{img.height})")
        r, g, b, a = _pixel(img, px, py)
        color = {"r": r, "g": g, "b": b}
        return {"image": image_info, "mode": mode_value,
                "sample": {"x": px, "y": py, "width": 1, "height": 1},
                "color": {"hex": rgb_to_hex(color), "rgb": color, "alpha": a}}
    if mode_value not in ("average", "dominant"):
        raise AfError("USAGE_ERROR", f'unknown color sample mode "{mode}"',
                      hint="Use point | center | average | dominant.")
    region = clamp_rect(img, parse_rect(rect)) if rect is not None else {"x": 0, "y": 0, "width": img.width, "height": img.height}
    if mode_value == "average":
        total_r = total_g = total_b = total_a = 0
        n = 0
        for py in range(region["y"], region["y"] + region["height"]):
            for px in range(region["x"], region["x"] + region["width"]):
                r, g, b, a = _pixel(img, px, py)
                total_r += r
                total_g += g
                total_b += b
                total_a += a
                n += 1
        color = {"r": round(total_r / n), "g": round(total_g / n), "b": round(total_b / n)}
        return {"image": image_info, "mode": mode_value, "sample": region,
                "color": {"hex": rgb_to_hex(color), "rgb": color, "alpha": round(total_a / n)}}
    counts: dict[tuple[int, int, int], int] = {}
    alpha: dict[tuple[int, int, int], int] = {}
    best_key: tuple[int, int, int] = (0, 0, 0)
    best_count = 0
    for py in range(region["y"], region["y"] + region["height"]):
        for px in range(region["x"], region["x"] + region["width"]):
            r, g, b, a = _pixel(img, px, py)
            key = (r, g, b)
            next_count = counts.get(key, 0) + 1
            counts[key] = next_count
            alpha[key] = a
            if next_count > best_count:
                best_count = next_count
                best_key = key
    color = {"r": best_key[0], "g": best_key[1], "b": best_key[2]}
    return {"image": image_info, "mode": mode_value, "sample": region,
            "color": {"hex": rgb_to_hex(color), "rgb": color, "alpha": alpha.get(best_key, 255)}}


def parse_origin(value: Any) -> dict[str, float] | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        return {"x": float(value[0]), "y": float(value[1])}
    if isinstance(value, dict) and "x" in value and "y" in value:
        try:
            return {"x": float(value["x"]), "y": float(value["y"])}
        except (TypeError, ValueError):
            pass
    raise AfError("USAGE_ERROR", "origin must be {x,y} or [x,y]")


def find_color(img: LoadedImage, *, color: Any, tolerance: float | None = 12, rect: Any = None,
               occurrence: int | None = 1, origin: Any = None,
               max_components: int | None = 50) -> dict[str, Any]:
    target = parse_color(color)
    tol = 12 if tolerance is None else float(tolerance)
    if tol < 0 or tol > 255:
        raise AfError("USAGE_ERROR", "tolerance must be between 0 and 255")
    occ = max(1, int(occurrence if occurrence is not None else 1))
    max_comp = max(1, int(max_components if max_components is not None else 50))
    region = clamp_rect(img, parse_rect(rect)) if rect is not None else {"x": 0, "y": 0, "width": img.width, "height": img.height}
    origin_pt = parse_origin(origin)
    rw, rh = region["width"], region["height"]
    pixels = img.image.load()
    matches = bytearray(rw * rh)
    for yy in range(rh):
        for xx in range(rw):
            r, g, b, _a = pixels[region["x"] + xx, region["y"] + yy]
            if abs(r - target["r"]) <= tol and abs(g - target["g"]) <= tol and abs(b - target["b"]) <= tol:
                matches[yy * rw + xx] = 1
    labels = [-1] * (rw * rh)
    components: list[dict[str, Any]] = []
    for start in range(rw * rh):
        if not matches[start] or labels[start] != -1:
            continue
        if len(components) >= max_comp:
            break
        comp_id = len(components)
        queue: deque[int] = deque()
        labels[start] = comp_id
        queue.append(start)
        min_x = rw
        min_y = rh
        max_x = max_y = -1
        area = sum_x = sum_y = 0
        while queue:
            idx = queue.popleft()
            x = idx % rw
            y = idx // rw
            area += 1
            sum_x += x
            sum_y += y
            min_x = min(min_x, x)
            min_y = min(min_y, y)
            max_x = max(max_x, x)
            max_y = max(max_y, y)
            if x > 0:
                ni = idx - 1
                if matches[ni] and labels[ni] == -1:
                    labels[ni] = comp_id
                    queue.append(ni)
            if x < rw - 1:
                ni = idx + 1
                if matches[ni] and labels[ni] == -1:
                    labels[ni] = comp_id
                    queue.append(ni)
            if y > 0:
                ni = idx - rw
                if matches[ni] and labels[ni] == -1:
                    labels[ni] = comp_id
                    queue.append(ni)
            if y < rh - 1:
                ni = idx + rw
                if matches[ni] and labels[ni] == -1:
                    labels[ni] = comp_id
                    queue.append(ni)
        components.append({
            "id": comp_id,
            "x": region["x"] + min_x,
            "y": region["y"] + min_y,
            "width": max_x - min_x + 1,
            "height": max_y - min_y + 1,
            "area": area,
            "centroid": {"x": region["x"] + sum_x / area, "y": region["y"] + sum_y / area},
        })
    components.sort(key=lambda c: (-c["area"], c["y"], c["x"]))
    base: dict[str, Any] = {
        "image": {"path": img.path, "width": img.width, "height": img.height},
        "target": {"hex": rgb_to_hex(target), "rgb": target},
        "tolerance": tol,
        "found": len(components) >= occ,
        "components": len(components),
        "occurrence": occ,
    }
    if not base["found"]:
        return base
    comp = components[occ - 1]
    cx = comp["x"] + comp["width"] / 2
    cy = comp["y"] + comp["height"] / 2
    best_x = round(cx)
    best_y = round(cy)
    best_d = float("inf")
    comp_id = comp["id"]
    for py in range(comp["y"], comp["y"] + comp["height"]):
        for px in range(comp["x"], comp["x"] + comp["width"]):
            if labels[(py - region["y"]) * rw + (px - region["x"])] != comp_id:
                continue
            d = (px + 0.5 - cx) ** 2 + (py + 0.5 - cy) ** 2
            if d < best_d:
                best_d = d
                best_x, best_y = px, py
    bbox = {"x": comp["x"], "y": comp["y"], "width": comp["width"], "height": comp["height"]}
    base["matchedComponent"] = {**bbox, "area": comp["area"], "centroid": comp["centroid"]}
    base["imageX"] = best_x
    base["imageY"] = best_y
    base["bbox"] = bbox
    if origin_pt:
        base["screenX"] = origin_pt["x"] + best_x
        base["screenY"] = origin_pt["y"] + best_y
        base["screenBbox"] = {"x": origin_pt["x"] + bbox["x"], "y": origin_pt["y"] + bbox["y"],
                              "width": bbox["width"], "height": bbox["height"]}
    return base

