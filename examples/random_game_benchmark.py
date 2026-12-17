"""Randomized multi-episode benchmark for the decision loop.

The default simulator models a two-screen game menu (main menu -> single-player
mode selection) and injects random click misses and OCR recognition noise.  It
exists so state-recognition accuracy, action success, latency, completion and
failures can be measured reproducibly without launching a game.  The same
harness accepts any ``observe/decide/execute/verify`` functions, so a live game
adapter can be swapped in by a caller.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path
from typing import Any

from decision_loop import classify_scene, run_loop


SCENE_LABELS = {
    "main_menu": ["单人模式", "多人模式", "时间线", "设置", "退出"],
    "mode_select": ["标准模式", "每日挑战", "极速", "自定模式", "返回"],
}


class MenuSimulator:
    def __init__(self, rng: random.Random, *, click_fail_rate: float = 0.0,
                 recognition_error_rate: float = 0.0):
        self.rng = rng
        self.click_fail_rate = click_fail_rate
        self.recognition_error_rate = recognition_error_rate
        self.scene = "main_menu"
        self.observations = 0
        self.correct_observations = 0

    def observe(self) -> dict[str, Any]:
        time.sleep(self.rng.uniform(0.001, 0.004))
        labels = list(SCENE_LABELS[self.scene])
        corrupted = self.rng.random() < self.recognition_error_rate
        if corrupted:
            # Simulate a noisy OCR frame missing one required label.
            labels = labels[1:] if len(labels) > 1 else []
        scene = classify_scene(labels)
        self.observations += 1
        if scene == self.scene:
            self.correct_observations += 1
        actions = {}
        if scene == "main_menu":
            actions["单人模式"] = {"label": "单人模式", "x": 1000.0, "y": 1000.0}
        elif scene == "mode_select":
            actions["标准模式"] = {"label": "标准模式", "x": 500.0, "y": 500.0}
        return {
            "scene": scene,
            "texts": labels,
            "actions": actions,
            "corrupted": corrupted,
        }

    def execute(self, action: dict[str, Any]) -> dict[str, Any]:
        time.sleep(self.rng.uniform(0.001, 0.006))
        missed = self.rng.random() < self.click_fail_rate
        if not missed and self.scene == "main_menu" and action.get("label") == "单人模式":
            self.scene = "mode_select"
        return {"clicked": action.get("label"), "missed": missed}


def decide(state: dict[str, Any]) -> dict[str, Any] | None:
    if state.get("scene") == "mode_select":
        return None
    if state.get("scene") == "main_menu":
        target = state["actions"]["单人模式"]
        return {"type": "click", "label": "单人模式", "x": target["x"], "y": target["y"],
                "expect": "mode_select"}
    raise ValueError(f"unrecognized scene: {state.get('scene')!r}")


def verify(_before: dict[str, Any], action: dict[str, Any], after: dict[str, Any]) -> tuple[bool, str]:
    expected = action.get("expect")
    if expected and after.get("scene") != expected:
        return False, f"expected {expected!r}, observed {after.get('scene')!r}"
    return True, "observed expected scene"


def run_benchmark(*, episodes: int = 20, seed: int | None = None,
                  click_fail_rate: float = 0.08, recognition_error_rate: float = 0.03,
                  max_steps: int = 8, max_stuck: int = 3) -> dict[str, Any]:
    if episodes < 1:
        raise ValueError("episodes must be >= 1")
    base_seed = seed if seed is not None else random.SystemRandom().randrange(1, 2**31)
    records: list[dict[str, Any]] = []
    total_observations = 0
    correct_observations = 0
    total_steps = 0
    verified_steps = 0
    total_step_latency = 0.0
    total_elapsed = 0.0
    completed = 0

    for index in range(episodes):
        episode_seed = base_seed + index * 7919
        rng = random.Random(episode_seed)
        sim = MenuSimulator(rng, click_fail_rate=click_fail_rate,
                            recognition_error_rate=recognition_error_rate)
        report = run_loop(
            sim.observe,
            decide,
            sim.execute,
            verify,
            max_steps=max_steps,
            max_stuck=max_stuck,
        )
        success = report["success"] and sim.scene == "mode_select"
        if success:
            completed += 1
        total_observations += sim.observations
        correct_observations += sim.correct_observations
        total_steps += report["stepCount"]
        verified_steps += sum(1 for step in report["steps"] if step["verified"])
        total_step_latency += sum(step["timing"]["totalMs"] for step in report["steps"])
        total_elapsed += report["elapsedMs"]
        records.append({
            "episode": index + 1,
            "seed": episode_seed,
            "success": success,
            "status": report["status"],
            "error": report["error"],
            "steps": report["stepCount"],
            "finalScene": sim.scene,
            "elapsedMs": report["elapsedMs"],
            "actionResults": [step["verified"] for step in report["steps"]],
        })

    failures = [record for record in records if not record["success"]]
    return {
        "seed": base_seed,
        "config": {
            "episodes": episodes,
            "clickFailRate": click_fail_rate,
            "recognitionErrorRate": recognition_error_rate,
            "maxSteps": max_steps,
            "maxStuck": max_stuck,
        },
        "metrics": {
            "episodes": episodes,
            "completed": completed,
            "completionRate": completed / episodes,
            "stateAccuracy": correct_observations / total_observations if total_observations else 0.0,
            "actionSuccessRate": verified_steps / total_steps if total_steps else 0.0,
            "avgStepLatencyMs": total_step_latency / total_steps if total_steps else 0.0,
            "avgEpisodeElapsedMs": total_elapsed / episodes,
            "totalSteps": total_steps,
            "totalObservations": total_observations,
        },
        "failures": failures,
        "episodes": records,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--episodes", type=int, default=20)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--click-fail-rate", type=float, default=0.08)
    parser.add_argument("--recognition-error-rate", type=float, default=0.03)
    parser.add_argument("--max-steps", type=int, default=8)
    parser.add_argument("--max-stuck", type=int, default=3)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    report = run_benchmark(
        episodes=args.episodes,
        seed=args.seed,
        click_fail_rate=args.click_fail_rate,
        recognition_error_rate=args.recognition_error_rate,
        max_steps=args.max_steps,
        max_stuck=args.max_stuck,
    )
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
        print(f"Wrote {args.out}")
    print(json.dumps({"seed": report["seed"], "metrics": report["metrics"],
                      "failureCount": len(report["failures"])}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
