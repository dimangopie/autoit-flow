"""Reusable desktop-automation action functions built on the AutoIt Flow Python API.

Functions exchange data through explicit arguments and return values: a locator
returns a hit dictionary, and the caller passes that dictionary to ``click_hit``
or inspects its fields. Plain Python calls pass those values directly. Copy this
module into ``automation/`` and add app-specific helpers.

Terminology: an action is a reusable function that composes commands (for example
``click_text`` = ``find_text`` + ``input.click``); ``command`` is a single Runtime
primitive. Locators wait with ``watch.wait`` instead of a fixed sleep; a short
sleep remains acceptable for backoff or animation timing when needed.
"""

from __future__ import annotations

from typing import Any

from autoit_flow import AfError, Runtime


def find_text(
    af: Runtime,
    text: str,
    *,
    rect: dict[str, int] | None = None,
    lang: str | None = "zh-Hans-CN",
    occurrence: int = 1,
    timeout_ms: int = 3000,
    interval_ms: int = 250,
) -> dict[str, Any]:
    """Locate visible text and return a hit with screen coordinates.

    Args:
        af: The runtime to drive.
        text: Visible text to find.
        rect: Optional screen region ``{x, y, width, height}`` to restrict capture.
        lang: Kept for API compatibility; RapidOCR handles Chinese/English and ignores it.
        occurrence: Which match to return when the text occurs more than once.
        timeout_ms: Total time to keep observing before failing.
        interval_ms: Delay between observations.

    Returns:
        The OCR hit dictionary (``found``, ``screenX/screenY``, ``bbox``, ...).

    Raises:
        AfError: ``TARGET_NOT_FOUND`` when the text never appears before timeout.
    """
    try:
        event = af.watch.wait(
            "ocr",
            text=text,
            lang=lang,
            occurrence=occurrence,
            interval_ms=interval_ms,
            where=lambda result: result["found"],
            timeout_ms=timeout_ms,
            **({"rect": rect} if rect else {}),
        )
    except AfError as exc:
        if exc.code != "TIMEOUT":
            raise
        raise AfError(
            "TARGET_NOT_FOUND",
            f'Text "{text}" was not found within {timeout_ms} ms',
            hint="Take a fresh screenshot and inspect af.ocr.read(shot['path']).",
            details={"text": text, "rect": rect, "timeoutMs": timeout_ms},
        ) from exc
    return event["value"]


def click_hit(af: Runtime, hit: dict[str, Any]) -> dict[str, Any]:
    """Click the center of a hit returned by a locator function."""
    if not hit.get("found") or hit.get("screenX") is None or hit.get("screenY") is None:
        raise AfError(
            "TARGET_NOT_FOUND",
            "Cannot click a locator result that has no screen coordinates",
            hint="Only pass a hit with found=True and screenX/screenY from find_text/find_color.",
        )
    af.input.click(hit["screenX"], hit["screenY"])
    return hit


def click_text(af: Runtime, text: str, **kwargs: Any) -> dict[str, Any]:
    """Find text, pass the returned hit to click_hit, and return that hit."""
    return click_hit(af, find_text(af, text, **kwargs))


def find_color(
    af: Runtime,
    color: str,
    *,
    rect: dict[str, int] | None = None,
    tolerance: int = 12,
    occurrence: int = 1,
    timeout_ms: int = 3000,
    interval_ms: int = 250,
) -> dict[str, Any]:
    """Locate a connected region of ``color`` inside an optional screen rect."""
    try:
        event = af.watch.wait(
            "color",
            color=color,
            tolerance=tolerance,
            occurrence=occurrence,
            interval_ms=interval_ms,
            where=lambda result: result["found"],
            timeout_ms=timeout_ms,
            **({"rect": rect} if rect else {}),
        )
    except AfError as exc:
        if exc.code != "TIMEOUT":
            raise
        raise AfError(
            "TARGET_NOT_FOUND",
            f'Color "{color}" was not found within {timeout_ms} ms',
            hint="Sample the region with af.image.sample() or widen the tolerance.",
            details={"color": color, "rect": rect, "tolerance": tolerance},
        ) from exc
    return event["value"]


def click_color(af: Runtime, color: str, **kwargs: Any) -> dict[str, Any]:
    """Find a color, pass the returned hit to click_hit, and return that hit."""
    return click_hit(af, find_color(af, color, **kwargs))


def find_detection(
    af: Runtime,
    classes: str | list[str] | None = None,
    *,
    rect: dict[str, int] | None = None,
    model: str | None = None,
    conf: float = 0.25,
    iou: float = 0.45,
    occurrence: int = 1,
    timeout_ms: int = 3000,
    interval_ms: int = 250,
) -> dict[str, Any]:
    """Locate a YOLO detection hit and return the selected detection as a clickable hit.

    Args:
        af: The runtime to drive.
        classes: COCO class name(s) or id(s); ``None`` detects all classes.
        rect: Optional screen region ``{x, y, width, height}`` to restrict capture.
        model: Optional model name (default ``yolo11n``) or an existing ``.onnx`` path.
        conf: Minimum confidence.
        iou: NMS IoU threshold.
        occurrence: Which detection (1-based, highest confidence first) to return.
        timeout_ms: Total time to keep observing before failing.
        interval_ms: Delay between observations.

    Returns:
        The selected detection dictionary with ``found=True`` and ``screenX/screenY``.

    Raises:
        AfError: ``TARGET_NOT_FOUND`` when no detection appears before timeout.
    """
    if occurrence < 1:
        raise AfError("USAGE_ERROR", "occurrence must be >= 1")
    try:
        event = af.watch.wait(
            "detect",
            classes=classes,
            model=model,
            conf=conf,
            iou=iou,
            interval_ms=interval_ms,
            where=lambda result: len(result.get("detections") or []) >= occurrence,
            timeout_ms=timeout_ms,
            **({"rect": rect} if rect else {}),
        )
    except AfError as exc:
        if exc.code != "TIMEOUT":
            raise
        raise AfError(
            "TARGET_NOT_FOUND",
            f'No detection matching classes={classes!r} within {timeout_ms} ms',
            hint="Inspect the screenshot or lower conf / widen rect.",
            details={"classes": classes, "rect": rect, "conf": conf, "timeoutMs": timeout_ms},
        ) from exc
    result = event["value"]
    detections = sorted(result["detections"], key=lambda item: item["score"], reverse=True)
    hit = dict(detections[occurrence - 1])
    hit["found"] = True
    hit["image"] = result.get("image")
    hit["model"] = result.get("model")
    return hit


def click_detection(af: Runtime, classes: str | list[str] | None = None, **kwargs: Any) -> dict[str, Any]:
    """Find a detection, pass the returned hit to click_hit, and return that hit."""
    return click_hit(af, find_detection(af, classes, **kwargs))


def click_text_in_region(
    af: Runtime,
    text: str,
    rect: dict[str, int],
    *,
    lang: str | None = "zh-Hans-CN",
    occurrence: int = 1,
) -> dict[str, Any]:
    """Capture one region, OCR it, pass the hit to click_hit, and return it."""
    shot = af.screen.shot(rect=rect)
    hit = af.ocr.find(
        text,
        image=shot["path"],
        lang=lang,
        occurrence=occurrence,
        origin={"x": shot["x"], "y": shot["y"]},
    )
    return click_hit(af, hit)
