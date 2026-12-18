"""ONNX Runtime YOLO detection with lazy, checksum-verified model download."""

from __future__ import annotations

import hashlib
import os
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image

from .assets import bundled_model_path
from .errors import AfError
from .image import load_image

DEFAULT_DETECT_MODEL = "yolo11n"

COCO_CLASSES: tuple[str, ...] = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck",
    "boat", "traffic light", "fire hydrant", "stop sign", "parking meter", "bench",
    "bird", "cat", "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra",
    "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
    "skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove",
    "skateboard", "surfboard", "tennis racket", "bottle", "wine glass", "cup",
    "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich", "orange",
    "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse",
    "remote", "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear", "hair drier",
    "toothbrush",
)

# The first call that needs a model downloads it into <data_dir>/models.
# SHA-256 and size pin the exact official Ultralytics release asset.
DETECT_MODELS: dict[str, dict[str, Any]] = {
    "yolo11n": {
        "url": "https://github.com/ultralytics/assets/releases/download/v8.3.0/yolo11n.onnx",
        "sha256": "634279b40c07c6391472c51ad45b81ebc48706a9a1fe72dd3396322acd0c053b",
        "size": 10930182,
        "inputSize": 640,
        "labels": COCO_CLASSES,
        "format": "yolo11",
    },
}


def _require_runtime():
    try:
        import numpy as np  # noqa: F401
        import onnxruntime as ort
    except ImportError as exc:
        raise AfError(
            "DEPENDENCY_ERROR",
            f"Detection needs numpy and onnxruntime: {exc}",
            hint="Install the detection dependencies: pip install onnxruntime numpy",
        ) from exc
    return np, ort


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_model(url: str, dest: str | Path, *, expected_sha256: str | None = None,
                   expected_size: int | None = None, timeout: float = 120.0) -> Path:
    """Download a model atomically and verify its size/checksum before exposing it."""
    target = Path(dest)
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": "autoit-flow/0.4"})
    digest = hashlib.sha256()
    written = 0
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response, partial.open("wb") as out:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
                written += len(chunk)
        if expected_size is not None and written != expected_size:
            raise AfError(
                "MODEL_DOWNLOAD_ERROR",
                f"Model download size mismatch: expected {expected_size} bytes, got {written}",
                details={"url": url, "expectedSize": expected_size, "size": written},
            )
        if expected_sha256 and digest.hexdigest().lower() != expected_sha256.lower():
            raise AfError(
                "MODEL_DOWNLOAD_ERROR",
                "Model download checksum mismatch",
                hint="Retry the download or place a trusted model file in the models directory.",
                details={"url": url, "expectedSha256": expected_sha256, "sha256": digest.hexdigest()},
            )
        os.replace(partial, target)
        return target
    except AfError:
        try:
            partial.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    except (OSError, urllib.error.URLError) as exc:
        try:
            partial.unlink(missing_ok=True)
        except OSError:
            pass
        raise AfError(
            "MODEL_DOWNLOAD_ERROR",
            f"Model download failed: {exc}",
            hint=f"Download {url} manually into {target} and retry.",
            details={"url": url, "path": str(target)},
        ) from exc


def _normalize_label(value: str) -> str:
    return " ".join(value.strip().lower().replace("_", " ").replace("-", " ").split())


def normalize_classes(value: Any, labels: tuple[str, ...]) -> list[int] | None:
    """Turn class names/ids into a list of COCO class ids. None means all classes."""
    if value is None:
        return None
    if isinstance(value, str):
        if not value.strip():
            return None
        items: list[Any] = [part.strip() for part in value.split(",") if part.strip()]
    elif isinstance(value, (list, tuple, set)):
        items = list(value)
    else:
        raise AfError("USAGE_ERROR", "classes must be a class name, class id, or a list of them")
    if not items:
        return []
    by_name = {_normalize_label(name): idx for idx, name in enumerate(labels)}
    ids: list[int] = []
    for item in items:
        if isinstance(item, bool):
            raise AfError("USAGE_ERROR", "classes entries must be class names or ids")
        if isinstance(item, int):
            class_id = item
        elif isinstance(item, str):
            text = item.strip()
            if text.isdigit():
                class_id = int(text)
            else:
                key = _normalize_label(text)
                if key not in by_name:
                    raise AfError(
                        "USAGE_ERROR",
                        f'Unknown detection class "{text}"',
                        hint="Use a COCO label such as person, car, laptop, cup, or a class id 0-79.",
                    )
                class_id = by_name[key]
        else:
            raise AfError("USAGE_ERROR", "classes entries must be class names or ids")
        if not 0 <= class_id < len(labels):
            raise AfError("USAGE_ERROR", f"Detection class id out of range: {class_id}",
                          hint=f"Use an id between 0 and {len(labels) - 1}.")
        if class_id not in ids:
            ids.append(class_id)
    return ids


def preprocess_image(image: Image.Image, input_size: int = 640):
    """Letterbox an image to the YOLO input size and return NCHW float32 RGB."""
    np, _ = _require_runtime()
    rgb = image.convert("RGB")
    width, height = rgb.size
    if width <= 0 or height <= 0:
        raise AfError("USAGE_ERROR", "cannot detect on an empty image")
    scale = min(input_size / width, input_size / height)
    new_w = max(1, int(round(width * scale)))
    new_h = max(1, int(round(height * scale)))
    resized = rgb.resize((new_w, new_h), Image.Resampling.BILINEAR)
    pad_x = (input_size - new_w) // 2
    pad_y = (input_size - new_h) // 2
    canvas = Image.new("RGB", (input_size, input_size), (114, 114, 114))
    canvas.paste(resized, (pad_x, pad_y))
    array = np.asarray(canvas, dtype=np.float32) / 255.0
    tensor = np.ascontiguousarray(np.transpose(array, (2, 0, 1))[None, ...], dtype=np.float32)
    transform = {
        "origWidth": width, "origHeight": height,
        "scale": scale, "padX": pad_x, "padY": pad_y,
        "inputSize": input_size,
    }
    return tensor, transform


def _box_iou(box: Any, boxes: Any) -> Any:
    np, _ = _require_runtime()
    x1 = np.maximum(box[0], boxes[:, 0])
    y1 = np.maximum(box[1], boxes[:, 1])
    x2 = np.minimum(box[2], boxes[:, 2])
    y2 = np.minimum(box[3], boxes[:, 3])
    inter = np.maximum(0.0, x2 - x1) * np.maximum(0.0, y2 - y1)
    area_box = np.maximum(0.0, box[2] - box[0]) * np.maximum(0.0, box[3] - box[1])
    area_boxes = np.maximum(0.0, boxes[:, 2] - boxes[:, 0]) * np.maximum(0.0, boxes[:, 3] - boxes[:, 1])
    union = area_box + area_boxes - inter
    return np.where(union > 0, inter / union, 0.0)


def _nms_indices(boxes: Any, scores: Any, class_ids: Any, iou_threshold: float, max_results: int) -> list[int]:
    np, _ = _require_runtime()
    order = np.argsort(-scores)
    keep: list[int] = []
    while order.size and len(keep) < max_results:
        current = int(order[0])
        keep.append(current)
        if order.size == 1:
            break
        rest = order[1:]
        ious = _box_iou(boxes[current], boxes[rest])
        same_class = class_ids[rest] == class_ids[current]
        order = rest[~(same_class & (ious > iou_threshold))]
    return keep


def decode_outputs(output: Any, transform: dict[str, Any], labels: tuple[str, ...], *,
                   conf: float, iou: float, class_ids: list[int] | None,
                   max_results: int) -> list[dict[str, Any]]:
    """Decode common YOLOv8/YOLO11 ONNX outputs into image-coordinate detections."""
    np, _ = _require_runtime()
    raw = np.asarray(output, dtype=np.float32)
    if raw.ndim == 3:
        raw = raw[0]
    if raw.ndim != 2:
        raise AfError("DETECT_ERROR", f"unexpected YOLO output shape: {raw.shape}")

    channels = len(labels) + 4
    fused = raw.shape[1] == 6 and raw.shape[0] not in (channels, channels + 1)
    if fused:
        # Export with embedded NMS: rows are [x1, y1, x2, y2, score, class_id].
        boxes = raw[:, :4].astype(np.float32)
        scores = raw[:, 4].astype(np.float32)
        classes = np.rint(raw[:, 5]).astype(np.int32)
        mask = scores >= conf
        if class_ids is not None:
            mask &= np.isin(classes, class_ids)
        boxes, scores, classes = boxes[mask], scores[mask], classes[mask]
    else:
        if raw.shape[0] in (channels, channels + 1):
            predictions = raw.T
        elif raw.shape[1] in (channels, channels + 1):
            predictions = raw
        else:
            raise AfError("DETECT_ERROR",
                          f"unexpected YOLO output shape {raw.shape}; expected {channels} channels for {len(labels)} labels")
        if predictions.shape[1] == channels + 1:
            # YOLOv5-style objectness channel (kept for custom exports).
            objectness = predictions[:, 4:5]
            class_scores = predictions[:, 5:] * objectness
        else:
            class_scores = predictions[:, 4:]
        classes = np.argmax(class_scores, axis=1).astype(np.int32)
        scores = class_scores[np.arange(class_scores.shape[0]), classes].astype(np.float32)
        mask = scores >= conf
        if class_ids is not None:
            mask &= np.isin(classes, class_ids)
        cxcywh = predictions[mask, :4]
        x1 = cxcywh[:, 0] - cxcywh[:, 2] / 2.0
        y1 = cxcywh[:, 1] - cxcywh[:, 3] / 2.0
        x2 = cxcywh[:, 0] + cxcywh[:, 2] / 2.0
        y2 = cxcywh[:, 1] + cxcywh[:, 3] / 2.0
        boxes = np.stack([x1, y1, x2, y2], axis=1).astype(np.float32)
        scores = scores[mask]
        classes = classes[mask]

    if boxes.shape[0] == 0:
        return []

    width = transform["origWidth"]
    height = transform["origHeight"]
    scale = transform["scale"]
    pad_x = transform["padX"]
    pad_y = transform["padY"]
    boxes[:, [0, 2]] = np.clip((boxes[:, [0, 2]] - pad_x) / scale, 0.0, width)
    boxes[:, [1, 3]] = np.clip((boxes[:, [1, 3]] - pad_y) / scale, 0.0, height)
    valid = (boxes[:, 2] - boxes[:, 0] >= 1.0) & (boxes[:, 3] - boxes[:, 1] >= 1.0)
    boxes, scores, classes = boxes[valid], scores[valid], classes[valid]
    if boxes.shape[0] == 0:
        return []

    keep = _nms_indices(boxes, scores, classes, iou, max_results)
    results: list[dict[str, Any]] = []
    for idx in keep:
        x1, y1, x2, y2 = (float(v) for v in boxes[idx])
        bx = max(0, int(round(x1)))
        by = max(0, int(round(y1)))
        bw = max(1, int(round(x2)) - bx)
        bh = max(1, int(round(y2)) - by)
        class_id = int(classes[idx])
        results.append({
            "classId": class_id,
            "label": labels[class_id] if 0 <= class_id < len(labels) else f"class_{class_id}",
            "score": round(float(scores[idx]), 4),
            "imageX": round((x1 + x2) / 2.0, 1),
            "imageY": round((y1 + y2) / 2.0, 1),
            "bbox": {"x": bx, "y": by, "width": bw, "height": bh},
        })
    return results


class DetectionEngine:
    """Owns lazily loaded ONNX Runtime sessions for one Runtime object."""

    def __init__(self, runtime):
        self._runtime = runtime
        self._lock = threading.RLock()
        self._sessions: dict[str, tuple[Any, str]] = {}

    def close(self) -> None:
        with self._lock:
            self._sessions.clear()

    def models(self) -> dict[str, Any]:
        paths = self._runtime.paths
        out = []
        for name, spec in DETECT_MODELS.items():
            path = paths["modelsDir"] / f"{name}.onnx"
            bundled = bundled_model_path(name)
            bundled_ok = bool(bundled and _safe_sha256(bundled) == spec["sha256"])
            cached_ok = path.exists() and _safe_sha256(path) == spec["sha256"]
            out.append({
                "name": name,
                "url": spec["url"],
                "size": spec["size"],
                "sha256": spec["sha256"],
                "inputSize": spec["inputSize"],
                "labels": list(spec["labels"]),
                "path": str(path),
                "cached": cached_ok,
                "bundled": bundled_ok,
                "bundledPath": str(bundled) if bundled else None,
                "source": "bundled" if bundled_ok else ("cache" if cached_ok else "download"),
            })
        return {"default": DEFAULT_DETECT_MODEL, "models": out, "modelsDir": str(paths["modelsDir"])}

    def _resolve_model(self, value: str | None) -> tuple[dict[str, Any], Path, bool]:
        model = value or DEFAULT_DETECT_MODEL
        if not isinstance(model, str) or not model.strip():
            raise AfError("USAGE_ERROR", "model must be a non-empty model name or .onnx path")
        candidate = Path(model).expanduser()
        if candidate.suffix.lower() == ".onnx" and candidate.exists():
            return ({"name": candidate.stem, "labels": COCO_CLASSES, "inputSize": 640, "format": "onnx"},
                    candidate.resolve(), False)
        if model in DETECT_MODELS:
            spec = dict(DETECT_MODELS[model])
            spec["name"] = model
            target = self._runtime.paths["modelsDir"] / f"{model}.onnx"
            downloaded = False
            with self._lock:
                target_ok = target.exists() and _sha256_file(target).lower() == spec["sha256"].lower()
                if target_ok:
                    return spec, target, False
                bundled = bundled_model_path(model)
                if bundled is not None and _sha256_file(bundled).lower() == spec["sha256"].lower():
                    return spec, bundled.resolve(), False
                if not target_ok:
                    download_model(spec["url"], target, expected_sha256=spec["sha256"],
                                   expected_size=spec["size"])
                    downloaded = True
            return spec, target, downloaded
        local = self._runtime.paths["modelsDir"] / f"{model}.onnx"
        if local.exists():
            return ({"name": model, "labels": COCO_CLASSES, "inputSize": 640, "format": "onnx"},
                    local.resolve(), False)
        raise AfError("USAGE_ERROR", f"Unknown detection model: {model}",
                      hint=f"Use one of: {', '.join(DETECT_MODELS)} or pass an existing .onnx file path.")

    def _session(self, path: Path) -> tuple[Any, str]:
        _, ort = _require_runtime()
        key = str(path)
        with self._lock:
            cached = self._sessions.get(key)
            if cached is not None:
                return cached
            try:
                session = ort.InferenceSession(key, providers=["CPUExecutionProvider"])
            except Exception as exc:
                raise AfError("DETECT_ERROR", f"Failed to load detection model {key}: {exc}",
                              hint="Delete the cached model file so the next call downloads it again.") from exc
            inputs = session.get_inputs()
            if not inputs:
                raise AfError("DETECT_ERROR", f"ONNX model has no inputs: {key}")
            entry = (session, inputs[0].name)
            self._sessions[key] = entry
            return entry

    def find(self, image_path: str, *, model: str | None = None, classes: Any = None,
             conf: float | None = None, iou: float | None = None,
             max_results: int | None = None) -> dict[str, Any]:
        cfg = self._runtime.get_config()
        dcfg = cfg.get("detect") or {}
        spec, path, downloaded = self._resolve_model(model if model is not None else dcfg.get("model"))
        labels = tuple(spec["labels"])
        class_ids = normalize_classes(classes, labels)
        conf_value = float(dcfg.get("conf", 0.25) if conf is None else conf)
        iou_value = float(dcfg.get("iou", 0.45) if iou is None else iou)
        max_value = int(dcfg.get("maxResults", 100) if max_results is None else max_results)
        if not 0.0 <= conf_value <= 1.0:
            raise AfError("USAGE_ERROR", "conf must be between 0 and 1")
        if not 0.0 <= iou_value <= 1.0:
            raise AfError("USAGE_ERROR", "iou must be between 0 and 1")
        if not 1 <= max_value <= 500:
            raise AfError("USAGE_ERROR", "maxResults must be between 1 and 500")

        session, input_name = self._session(path)
        image = load_image(image_path)
        tensor, transform = preprocess_image(image.image, spec["inputSize"])
        try:
            outputs = session.run(None, {input_name: tensor})
        except Exception as exc:
            raise AfError("DETECT_ERROR", f"YOLO inference failed: {exc}") from exc
        detections = decode_outputs(outputs[0], transform, labels, conf=conf_value, iou=iou_value,
                                    class_ids=class_ids, max_results=max_value)
        return {
            "width": image.width,
            "height": image.height,
            "model": {
                "name": spec["name"],
                "path": str(path),
                "inputSize": spec["inputSize"],
                "format": spec["format"],
                "downloaded": downloaded,
                "bundled": str(path) == str(bundled_model_path(spec["name"]) or ""),
            },
            "found": bool(detections),
            "count": len(detections),
            "detections": detections,
        }


def _safe_sha256(path: Path) -> str:
    try:
        return _sha256_file(path)
    except OSError:
        return ""
