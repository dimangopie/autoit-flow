# 04 Agent Usage

AutoIt Flow provides structured desktop operating capabilities for Agents; this chapter explains how to hand the skill shipped with the project to an Agent.

## 1. Where the skill is

The skill ships with the project and is located at:

- [docs/skills/autoit-flow/SKILL.md](../skills/autoit-flow/SKILL.md): complete operations manual and coding guidelines
- [docs/skills/autoit-flow/README.md](../skills/autoit-flow/README.md): skill features, automation subproject README standard, and skill packaging scripts
- [docs/skills/autoit-flow/references/function-cookbook.md](../skills/autoit-flow/references/function-cookbook.md): function recipes and argument-passing examples
- [examples/reusable_functions.py](../../examples/reusable_functions.py): reusable functions you can copy directly
- [examples/action_template.py](../../examples/action_template.py): action (action = composition of commands) function template

If the Agent supports a skill directory, copy or install `docs/skills/autoit-flow/` into its skill directory
(in a DSH project this is usually `.dsh/skills/autoit-flow/`, then reload the skill).
Command examples in the skill are mainly the Python API; for **Agents that can execute Python directly**, the desktop is usually operated
through a Python script that calls `autoit_flow.Runtime`.

## 2. Core principles of the skill

1. **Observation first, coordinates as fallback**: prefer windows/controls, OCR text, color matching, template matching, YOLO object detection, and Agent vision;
   do not hard-code screen coordinates.
2. **Reuse through Python functions**: write repeated steps as typed, single-responsibility functions under `autoit-flow/automation/`.
3. **Semantic parameters**: use semantic function inputs such as `text`, `color`, `selector`, `rect`, `tolerance`, `occurrence`,
   `timeout_ms`; do not pass hard-coded coordinates.
4. **Verify after every action**: take a new screenshot / OCR / check window state; do not assume the operation took effect.
5. **Safety boundary**: `process.start` / `process.kill` require the L2 allowlist; on `NEEDS_APPROVAL`,
   ask the user to allow it.

In terminology, for users and Agents an **action** refers to a combination of one or more **commands** and the corresponding function
(for example `click_text`); a `command` is a single low-level Runtime call, and a `handler` is its implementation.
`af.action_names()` returns the registered command names.

## 3. Agent work loop

1. **See**: `af.windows.list(visible_only=True)`, `af.screen.shot()`, `af.ocr.read(...)`, `af.windows.tree(...)`,
   `af.layout.analyze(...)`, `af.template.match(...)`, `af.detect.find(...)` (COCO objects).
2. **Decide**: use OCR/semantic layout/template/color/selector/detection to identify the target and obtain screen coordinates; for generic UI buttons, input fields, and text
   prefer the control tree/OCR/`layout`, use templates for icons or fixed-style elements, and `detect` for object targets.
3. **Act**: `af.input.click(...)` / `af.input.scroll(...)` / `af.input.key(...)` / `af.input.type(...)` / `af.input.drag(...)` / `af.input.stroke(...)`.
4. **Verify**: take another screenshot or OCR to confirm that the state changed.
5. **Reuse**: when a task repeats, turn successful steps into standard functions (locate function, action function, verify function), put them in the
   `autoit-flow/automation/` module and compose them; place templates, scripts, and docs in
   `autoit-flow/templates/`, `autoit-flow/scripts/`, `autoit-flow/docs/` respectively;
   verify with unit tests or a real-machine script before reuse.

`af.windows.activate(...)` already tries the foreground-lock fallbacks and returns the refreshed window record;
input coordinates are physical screen pixels. See [Window activation and coordinate calibration](../02-commands/README.md#312-window-activation-and-coordinate-calibration)
for the built-in activation behavior, DPI handling, and calibration check; do not add a raw Win32 activation wrapper.

## 4. Minimal example

```python
from autoit_flow import Runtime

with Runtime() as af:
    af.windows.list(visible_only=True)
    shot = af.screen.shot()
    hit = af.ocr.find("Start", image=shot["path"], origin={"x": shot["x"], "y": shot["y"]})
    if hit["found"]:
        af.input.click(hit["screenX"], hit["screenY"])
    after = af.screen.shot()
```

## 5. Decision loop and random benchmark

- [examples/decision_loop.py](../../examples/decision_loop.py) provides a minimal reusable loop
  `run_loop(observe, decide, execute, verify, max_steps=..., max_stuck=...)`:
  each step first observes structured state, `decide` (which can be a rule policy or an external Agent) returns an action, and after executing it the loop observes and verifies again;
  it supports a maximum step count and repeated-action/stuck limits, and returns per-step duration, verification results, and failure reasons.
  The file includes an OCR example for the Slay the Spire 2 main menu → single-player mode page; when the game is at the main menu you can run
  `python examples/decision_loop.py --live`.
- [examples/random_game_benchmark.py](../../examples/random_game_benchmark.py) uses random clicks, misses,
  and OCR noise for reproducible multi-round tests, outputting completion rate, state-recognition accuracy, action success rate, average step latency, and per-round failure records;
  use `--seed` to reproduce a run and write a JSON report.

For more complete function and argument-passing patterns, see [02 API and Observation](<../02-commands/README.md>) and
[03 Code and Function Reuse](<../03-code-reuse/README.md>).

## 6. Optional hot Runtime (reuse across scripts)

When running short scripts repeatedly, start `python -m autoit_flow.remote_daemon` once in an interactive desktop session, and scripts use
`from autoit_flow.remote import connect; af = connect()` to share the same Runtime (already-loaded models, traces, element IDs).
`remotefunc` is installed with the package, and the daemon starts on demand; callbacks, generators, and watch handles stay in the local Runtime. For details, see
the "persistent hot Runtime" section of [02 API and Observation](<../02-commands/README.md>).
