"""Minimal observe -> decide -> execute -> verify decision loop.

The loop is deliberately policy-agnostic: ``decide`` is the seam where an AI
agent (or a small rule-based policy) turns a structured UI state into one
action.  The bundled Slay the Spire 2 policy only navigates the main menu to
the single-player mode screen, which is enough to demonstrate the loop
against a real, complex game UI without needing game-specific progress logic.

Run live (game must already be at its main menu):

    python examples/decision_loop.py --live
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from typing import Any, Callable

from autoit_flow import Runtime


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _fingerprint(state: dict[str, Any], action: dict[str, Any] | None) -> str:
    if action is None:
        return "done"
    return f"{state.get('scene')}:{action.get('type')}:{action.get('label')}"


def run_loop(
    observe: Callable[[], dict[str, Any]],
    decide: Callable[[dict[str, Any]], dict[str, Any] | None],
    execute: Callable[[dict[str, Any]], Any],
    verify: Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], bool | tuple[bool, str]],
    *,
    max_steps: int = 12,
    max_stuck: int = 3,
    on_step: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Run a bounded decision loop.

    ``decide(state)`` returns an action dict, or ``None`` when the goal is
    already reached.  ``verify(before, action, after)`` returns a bool or
    ``(ok, reason)``.  The loop stops on success, ``max_steps``, or when the
    same action is tried from the same state ``max_stuck`` times in a row.
    """
    if max_steps < 1:
        raise ValueError("max_steps must be >= 1")
    if max_stuck < 1:
        raise ValueError("max_stuck must be >= 1")

    started = time.perf_counter()
    steps: list[dict[str, Any]] = []
    status = "max_steps"
    error: str | None = None
    state: dict[str, Any] | None = None

    try:
        initial_start = time.perf_counter()
        state = observe()
        initial_observe_ms = (time.perf_counter() - initial_start) * 1000
        for index in range(1, max_steps + 1):
            action = decide(state)
            if action is None:
                status = "done"
                break

            execute_start = time.perf_counter()
            execute_result = execute(action)
            execute_ms = (time.perf_counter() - execute_start) * 1000
            after_start = time.perf_counter()
            after = observe()
            after_ms = (time.perf_counter() - after_start) * 1000

            verdict = verify(state, action, after)
            if isinstance(verdict, tuple):
                verified, reason = bool(verdict[0]), str(verdict[1] or "")
            else:
                verified, reason = bool(verdict), ""

            record = {
                "step": index,
                "action": action,
                "executeResult": execute_result,
                "beforeScene": state.get("scene"),
                "afterScene": after.get("scene"),
                "verified": verified,
                "verifyReason": reason,
                "fingerprint": _fingerprint(state, action),
                "timing": {
                    "executeMs": round(execute_ms, 2),
                    "afterObserveMs": round(after_ms, 2),
                    "totalMs": round(execute_ms + after_ms, 2),
                },
            }
            steps.append(record)
            if on_step is not None:
                on_step(record)

            streak = 0
            for previous in reversed(steps):
                if previous["fingerprint"] == record["fingerprint"]:
                    streak += 1
                else:
                    break
            if streak >= max_stuck:
                status = "stuck"
                break
            state = after
        if status == "max_steps":
            if decide(state) is None:
                status = "done"
    except Exception as exc:  # noqa: BLE001 - report agent/adapter failures
        status = "error"
        error = f"{type(exc).__name__}: {exc}"

    elapsed_ms = (time.perf_counter() - started) * 1000
    return {
        "status": status,
        "success": status == "done",
        "error": error,
        "steps": steps,
        "stepCount": len(steps),
        "initialObserveMs": round(initial_observe_ms, 2) if "initial_observe_ms" in locals() else None,
        "elapsedMs": round(elapsed_ms, 2),
        "finalScene": (state or {}).get("scene"),
    }


def classify_scene(texts: list[str]) -> str:
    joined = "|".join(_normalize(text) for text in texts)
    if "单人模式" in joined and "多人模式" in joined:
        return "main_menu"
    if all(label in joined for label in ("标准模式", "每日挑战", "自定模式")):
        return "mode_select"
    return "unknown"


def observe_sts2(af: Runtime, *, window_title: str = "Slay the Spire 2", lang: str = "zh-Hans-CN",
                 ocr_scale: float | str = 1.5) -> dict[str, Any]:
    """Capture the game window and turn OCR output into a structured state."""
    shot = af.screen.shot(title=window_title)
    result = af.ocr.read(shot["path"], lang=lang, scale=ocr_scale)
    texts = [str(line.get("text", "")) for line in result.get("lines", [])]
    origin = {"x": float(shot.get("x", 0)), "y": float(shot.get("y", 0))}
    actions: dict[str, dict[str, Any]] = {}
    for box in result.get("boxes", []):
        label = _normalize(str(box.get("text", "")))
        for wanted in ("单人模式", "多人模式", "标准模式", "每日挑战", "自定模式"):
            if wanted in label:
                actions.setdefault(wanted, {
                    "label": wanted,
                    "x": origin["x"] + float(box["x"]) + float(box["width"]) / 2,
                    "y": origin["y"] + float(box["y"]) + float(box["height"]) / 2,
                    "bbox": {key: box[key] for key in ("x", "y", "width", "height")},
                    "imageX": float(box["x"]) + float(box["width"]) / 2,
                    "imageY": float(box["y"]) + float(box["height"]) / 2,
                })
    return {
        "scene": classify_scene(texts),
        "texts": texts,
        "text": result.get("text", ""),
        "boxes": result.get("boxes", []),
        "actions": actions,
        "shot": shot["path"],
        "origin": origin,
        "preprocess": result.get("preprocess", {}),
    }


def sts2_decide(state: dict[str, Any]) -> dict[str, Any] | None:
    """Rule-based stand-in for an AI agent: main menu -> single-player screen."""
    if state.get("scene") == "mode_select":
        return None
    if state.get("scene") == "main_menu" and "单人模式" in state.get("actions", {}):
        target = state["actions"]["单人模式"]
        return {
            "type": "click",
            "label": "单人模式",
            "x": target["x"],
            "y": target["y"],
            "expect": "mode_select",
        }
    raise ValueError(f"no policy action for scene {state.get('scene')!r}")


def sts2_verify(before: dict[str, Any], action: dict[str, Any], after: dict[str, Any]) -> tuple[bool, str]:
    expected = action.get("expect")
    if expected and after.get("scene") != expected:
        return False, f"expected scene {expected!r}, got {after.get('scene')!r}"
    if before.get("scene") == after.get("scene") and not expected:
        return False, "scene did not change"
    return True, "observed expected scene"


def run_sts2_menu(af: Runtime, *, max_steps: int = 4, max_stuck: int = 2) -> dict[str, Any]:
    def execute(action: dict[str, Any]) -> dict[str, Any]:
        af.input.click(action["x"], action["y"])
        return {"clicked": action["label"], "x": action["x"], "y": action["y"]}

    return run_loop(
        lambda: observe_sts2(af),
        sts2_decide,
        execute,
        sts2_verify,
        max_steps=max_steps,
        max_stuck=max_stuck,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="drive the running Slay the Spire 2 window")
    parser.add_argument("--max-steps", type=int, default=4)
    parser.add_argument("--max-stuck", type=int, default=2)
    args = parser.parse_args(argv)
    if not args.live:
        parser.print_help()
        return 2
    af = Runtime()
    try:
        report = run_sts2_menu(af, max_steps=args.max_steps, max_stuck=args.max_stuck)
    finally:
        af.close()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["success"] else 1


if __name__ == "__main__":
    sys.exit(main())
