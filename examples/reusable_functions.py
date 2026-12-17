"""Reusable desktop-automation functions built on the AutoIt Flow Python API.

Functions exchange data through explicit arguments and return values: a locator
returns a hit dictionary, and the caller passes that dictionary to ``click_hit``
or inspects its fields. Plain Python calls pass those values directly. Copy this
module into ``automation/`` and add app-specific helpers.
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
    """Locate visible text and return a hit with screen coordinates.

    Args:
        af: The runtime to drive.
        text: Visible text to find.
        rect: Optional screen region ``{x, y, width, height}`` to restrict capture.
        lang: Windows OCR language tag; ``None`` uses the profile languages.
        occurrence: Which match to return when the text occurs more than once.
        timeout_ms: Total time to keep observing before failing.
        interval_ms: Delay between observations.

    Returns:
        The OCR hit dictionary (``found``, ``screenX/screenY``, ``bbox``, ...).

    Raises:
        AfError: ``TARGET_NOT_FOUND`` when the text never appears before timeout.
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
            return hit
        if time.monotonic() >= deadline:
            raise AfError(
                "TARGET_NOT_FOUND",
                f'Text "{text}" was not found within {timeout_ms} ms',
                hint="Take a fresh screenshot and inspect af.ocr.read(shot['path']).",
                details={"text": text, "rect": rect, "timeoutMs": timeout_ms},
            )
        time.sleep(interval_ms / 1000)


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
            return hit
        if time.monotonic() >= deadline:
            raise AfError(
                "TARGET_NOT_FOUND",
                f'Color "{color}" was not found within {timeout_ms} ms',
                hint="Sample the region with af.image.sample() or widen the tolerance.",
                details={"color": color, "rect": rect, "tolerance": tolerance},
            )
        time.sleep(interval_ms / 1000)


def click_color(af: Runtime, color: str, **kwargs: Any) -> dict[str, Any]:
    """Find a color, pass the returned hit to click_hit, and return that hit."""
    return click_hit(af, find_color(af, color, **kwargs))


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
