"""Reusable desktop-automation functions built on the AutoIt Flow Python API.

Copy this module into your project (or turn it into a package) and compose the
small, typed functions below instead of saving screen coordinates or YAML flows.
Every locator captures fresh observations at run time, retries until a timeout,
and returns the screen coordinates produced by the observation primitive.
"""

from __future__ import annotations

import time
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
    """Locate visible text and return screen coordinates.

    Raises ``AfError`` (code ``TARGET_NOT_FOUND``) when the text never appears
    before the timeout. ``rect`` limits the search to a screen region; the
    screenshot origin is applied by the caller so results survive window moves.
    """
    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        shot = af.screen.shot(rect=rect) if rect else af.screen.shot()
        hit = af.ocr.find(
            text,
            image=shot["path"],
            lang=lang,
            occurrence=occurrence,
            origin={"x": shot["x"], "y": shot["y"]},
        )
        if hit["found"]:
            return {**hit, "shot": shot}
        if time.monotonic() >= deadline:
            raise AfError(
                "TARGET_NOT_FOUND",
                f'Text "{text}" was not found within {timeout_ms} ms',
                hint="Take a fresh screenshot and inspect OCR results before retrying.",
                details={"text": text, "rect": rect, "timeoutMs": timeout_ms},
            )
        time.sleep(interval_ms / 1000)


def click_text(af: Runtime, text: str, **kwargs: Any) -> dict[str, Any]:
    """Find text with :func:`find_text`, click its center, and return the hit."""
    hit = find_text(af, text, **kwargs)
    af.input.click(hit["screenX"], hit["screenY"])
    return hit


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
    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        shot = af.screen.shot(rect=rect) if rect else af.screen.shot()
        hit = af.image.find(
            shot["path"],
            color,
            tolerance=tolerance,
            occurrence=occurrence,
            origin={"x": shot["x"], "y": shot["y"]},
        )
        if hit["found"]:
            return {**hit, "shot": shot}
        if time.monotonic() >= deadline:
            raise AfError(
                "TARGET_NOT_FOUND",
                f'Color "{color}" was not found within {timeout_ms} ms',
                hint="Sample the region with af.image.sample() or widen the tolerance.",
                details={"color": color, "rect": rect, "tolerance": tolerance},
            )
        time.sleep(interval_ms / 1000)


def click_color(af: Runtime, color: str, **kwargs: Any) -> dict[str, Any]:
    """Find a color with :func:`find_color`, click it, and return the hit."""
    hit = find_color(af, color, **kwargs)
    af.input.click(hit["screenX"], hit["screenY"])
    return hit


def click_text_from_region(af: Runtime, text: str, rect: dict[str, int], **kwargs: Any) -> dict[str, Any]:
    """Region screenshot -> OCR -> click; an explicit pipeline example."""
    shot = af.screen.shot(rect=rect)
    hit = af.ocr.find(
        text,
        image=shot["path"],
        origin={"x": shot["x"], "y": shot["y"]},
        **kwargs,
    )
    if not hit["found"]:
        raise AfError("TARGET_NOT_FOUND", f'Text "{text}" not found in region {rect}')
    af.input.click(hit["screenX"], hit["screenY"])
    return {**hit, "shot": shot}
