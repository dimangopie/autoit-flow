"""Template for writing action functions (action = composition of commands).

Terminology:
- command: a single Runtime primitive, such as ``af.ocr.find`` or ``af.input.click``.
- action: a reusable Python function that composes commands, such as ``click_text``.
- handler: the Python implementation of a command.

Waiting style: prefer waiting on an observed state with ``af.watch.wait`` or
``af.watch.iter`` over sleeping a fixed interval. Time intervals are a recommendation
to reduce, not a prohibition: a short sleep is still fine for polling backoff,
animation timing, or other genuinely time-based waits.
"""

from __future__ import annotations

from typing import Any

from autoit_flow import AfError, Runtime


def wait_text(
    af: Runtime,
    text: str,
    *,
    window: dict[str, Any] | str | None = None,
    rect: dict[str, int] | None = None,
    occurrence: int = 1,
    timeout_ms: int = 10000,
) -> dict[str, Any]:
    """Action: wait until OCR sees the text and return its screen hit."""
    capture = {"window": window} if window is not None else ({"rect": rect} if rect else {})
    try:
        event = af.watch.wait(
            "ocr",
            text=text,
            occurrence=occurrence,
            where=lambda result: result["found"],
            timeout_ms=timeout_ms,
            **capture,
        )
    except AfError as exc:
        if exc.code != "TIMEOUT":
            raise
        raise AfError(
            "TARGET_NOT_FOUND",
            f'Text "{text}" not found within {timeout_ms} ms',
            hint="Inspect af.ocr.read() on a fresh screenshot and the search area.",
            details={"text": text, "window": window, "rect": rect},
        ) from exc
    return event["value"]


def click_text(
    af: Runtime,
    text: str,
    *,
    window: dict[str, Any] | str | None = None,
    rect: dict[str, int] | None = None,
    timeout_ms: int = 10000,
) -> dict[str, Any]:
    """Action: wait for text, then click its observed center; return the hit."""
    hit = wait_text(
        af,
        text,
        window=window,
        rect=rect,
        timeout_ms=timeout_ms,
    )
    af.input.click(hit["screenX"], hit["screenY"])
    return hit


def verify_text(
    af: Runtime,
    text: str,
    *,
    window: dict[str, Any] | str | None = None,
    rect: dict[str, int] | None = None,
    timeout_ms: int = 5000,
) -> bool:
    """Action: verify a postcondition by observing the text again."""
    try:
        wait_text(af, text, window=window, rect=rect, timeout_ms=timeout_ms)
    except AfError as exc:
        if exc.code == "TARGET_NOT_FOUND":
            return False
        raise
    return True


if __name__ == "__main__":
    with Runtime() as runtime:
        print(runtime.action_names())
