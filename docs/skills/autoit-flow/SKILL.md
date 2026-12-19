---
name: autoit-flow
description: Drive and automate the Windows desktop from Python with the local AutoIt Flow library — observe windows/screenshots, click/type, capture and OCR text, sample/find colors, detect COCO objects with YOLO, and write reusable Python automation functions. Use when a task requires operating GUI apps (games, Photoshop, browsers, installers) or building, testing and reusing Python automation code. Import autoit_flow.Runtime from Python and organize reusable helpers as functions that exchange data through arguments and return values.
---

# AutoIt Flow — Agent Playbook

AutoIt Flow is a **Python API library** for Windows desktop automation. `Runtime` exposes
structured primitives: window control, screenshots, mouse/keyboard, clipboard, process control,
image color sampling/matching, RapidOCR (PaddleOCR ONNX), and ONNX YOLO object detection. Reuse
comes from ordinary **Python functions and modules** that you write, import and test. Use it when
you must **operate a GUI**, not when you can call an API directly.

**Terminology:** an **action (动作)** is a reusable Python function composed of **commands (指令)**
such as `ocr.find` or `input.click`; a **handler** is a command's implementation.
`af.action_names()` lists the registered commands. Full API details are in `docs/02-commands/README.md`.

## Run

Use Python with the package installed (`pip install -e .` in the project root); scripts should print
JSON results so they stay inspectable:

```python
from autoit_flow import Runtime

with Runtime() as af:
    print(af.windows.list(visible_only=True))
```

`Runtime` starts AutoIt on demand and closes it on exit. Use **absolute paths** for image paths;
coordinates and screenshots are **physical screen pixels** (DPI-aware).

## Core loop

1. **See** — `af.windows.list/info/tree`, `af.uia.query`, `af.screen.shot()`, `af.ocr.read/find`,
   `af.image.sample/find`, `af.template.match`, `af.detect.find`. Prefer an **observation model first**
   and let it produce coordinates at run time: window/UIA tree → OCR text → color regions →
   templates for stable icons/sprites → YOLO only for COCO objects (not generic UI buttons) →
   your own view of a screenshot for custom-drawn targets. `uia.query` is read-only; YOLO is
   closed-vocabulary COCO, not text-prompted UI detection.
2. **Decide** — use `af.watch.wait/iter` or your page analyzer (below); do not hardcode coordinates
   by default.
3. **Act** — activate the window if needed, then `af.input.click/key/type/drag/stroke/set_text`.
4. **Verify** — take a fresh screenshot / OCR / window check; never assume the action landed.
5. On error catch `autoit_flow.AfError` and read `code`, `message`, `hint`, `details`.
   `af.last_trace_id` identifies the trace; `af.traces.show(id)` returns recorded calls.

Only fall back to literal coordinates when no observation can identify the target. When you must,
put the coordinate in the smallest helper, derive it relative to a window/anchor when possible,
document the tested resolution/DPI, and verify with a fresh screenshot.

## First contact: discover patterns instead of memorizing one screenshot

When you open an unfamiliar app, screen, dialog or game state for the first time, do not jump from
one screenshot to a coordinate:

1. **Sample before acting.** Capture the baseline, trigger safe state changes (hover, focus, select,
   open another item) and collect **2–3 screenshots/instances** of each recurring element. Save the
   crops and note resolution/DPI/theme.
2. **Separate invariants from variables.** State what stays constant (shape, icon, relative
   position, selected color) versus what changes (text, hover, state, animation). Base the locator
   on the invariant part.
3. **Pick the general primitive first.** UIA/OCR for text/named controls, color for state/solid
   regions, templates for stable icons/sprites. Crop the smallest distinctive stable region.
4. **Generalize same-type elements.** For a family (button style, row, card, icon frame,
   selected/unselected variants), use OpenCV on the samples to find the shared feature/template, or
   register a custom matcher (`af.template.register_matcher`). Keep per-state variants only when the
   invariant cannot distinguish states. See `references/opencv-callbacks.md`.
5. **Validate before believing it.** Test every positive sample and at least one look-alike negative;
   refine or fall back to minimal state templates, then act once and verify with a fresh screenshot.
6. **Break path dependence.** Ask whether you are copying a coordinate/label from the last run or
   using a rule that survives window moves, layout changes and different selections. Record the
   rule in the helper docstring and re-observe instead of replaying old pixels.

## Page UI structure analyzers (UI 结构分析器)

After the discovery pass explains a page's layout, **the agent should generate a page UI structure
analyzer** in `automation/`: a Python function that takes a fresh capture and returns a plain Python
`dict` of the known elements, their presence/state and current coordinates, rather than leaving
page knowledge only in ad-hoc clicks:

```python
{"page": "home",
 "size": {"width": 1280, "height": 800},
 "elements": {
     "start": {"found": True, "score": 0.97,
               "bbox": {"x": 520, "y": 640, "width": 180, "height": 56},
               "screenX": 620, "screenY": 760},
     "settings": {"found": False},
 }}
```

Callers branch on that dict (`state["elements"]["start"]["found"]`) instead of replaying
coordinates or taking ad-hoc screenshots. Write one analyzer per page/state (or one function
branching on the detected page), validate it on positive and negative screenshots, and use it as
the `observe` step of a decision loop. Record the page map and template names in `docs/apps/`.

### Group templates to reduce matching cost

Templates are files under the data directory's `templates/` folder. `template.list()` searches
recursively; the library has no separate group object, so **use directories as groups** and only
search the group for the current page (and pass a `rect` when only one region matters). Do not run
every template on every frame.

Save grouped templates with `output="templates/<app>/<page>/<name>.png"` (relative to
`Runtime.data_dir`), then refer to them in `template.match()` as `"<app>/<page>/<name>"`. An
analyzer that discovers the requested group's templates automatically:

```python
from pathlib import Path
from autoit_flow import Runtime

def analyze_ui(af: Runtime, group: str, *, window="YourApp.exe",
               threshold: float = 0.82) -> dict:
    """Observe one page group and return its structure as a plain Python dict."""
    shot = af.screen.shot(window=window)
    origin = {"x": shot["x"], "y": shot["y"]}
    marker = f"/templates/{group}/"
    elements = {}
    for item in af.template.list()["templates"]:
        if marker not in item["path"].replace("\\", "/"):
            continue  # 只匹配当前页面组
        name = Path(item["path"]).stem
        hit = af.template.match(f"{group}/{name}", image=shot["path"],
                                origin=origin, threshold=threshold)
        elements[name] = {"found": hit["found"]}
        if hit["found"]:
            elements[name].update({
                "score": hit["score"], "bbox": hit["bbox"],
                "screenX": hit["screenX"], "screenY": hit["screenY"],
            })
    return {"page": group, "size": {"width": shot["width"], "height": shot["height"]},
            "elements": elements}

# One-time discovery: crop each element into the page's group.
with Runtime() as af:
    shot = af.screen.shot(window="YourApp.exe")
    af.template.capture(image=shot["path"], rect={"x": 520, "y": 640, "width": 180, "height": 56},
                        output="templates/yourapp/home/start.png")
    af.template.capture(image=shot["path"], rect={"x": 520, "y": 720, "width": 180, "height": 56},
                        output="templates/yourapp/home/settings.png")
    print(analyze_ui(af, "yourapp/home"))
```

With an `image=`, `rect` is in image pixels and `origin` maps matches to `screenX/screenY`. For a
large group, pass a smaller per-element `rect` or split the group. Re-capture/test the group when
resolution, theme or state changes; if the layout is still unknown, return to discovery.

## Waiting and listening

Prefer observing real state over fixed delays; `time.sleep` is acceptable for backoff or animation
timing but not for guessing readiness.

- `af.watch.wait(kind, where=..., timeout_ms=...)` — one-off condition; returns the matching event
  (`event["value"]` is the snapshot), raises `TIMEOUT`.
- `af.watch.iter(kind, ...)` — change stream (`mode="change"` by default, `mode="match"` only when
  the predicate is true; `include_initial=True` yields the initial snapshot).
- `af.watch.start(kind, callback=..., ...)` — background `WatchHandle`; keep callbacks short,
  signal an `Event`/queue, inspect `handle.error`, and stop/close it.
- `af.watch.system(events=[...])` — WinEvents for foreground/create/destroy/focus changes without
  polling; always use a `with` block.
- `kind="frame"` — periodic window/rect capture comparison (`change_threshold`/`pixel_threshold`)
  for custom-drawn games with no accessible controls or stable anchors.

**Steady-state watch (稳态监听):** a match is not a settled UI. For actions after transitions, wait
until the target predicate holds and the fingerprint (`event["fingerprint"]`, or `frame`
`changeRatio`) has stayed stable for `stable_ms` (e.g. 300–500 ms), with an overall timeout. Ignore
irrelevant jitter (cursors, clocks, particles) in the fingerprint/threshold; there is no built-in
`mode="stable"`. See `references/function-cookbook.md` for a helper.

## Writing reusable automation code

Use `autoit-flow/` as a subproject folder (the hyphen avoids shadowing the `autoit_flow` package):

```
main_project/autoit-flow/
  automation/           # importable helpers: common.py, <app>.py
  scripts/              # task entry scripts composing helpers
  templates/            # templates grouped by app/page/state
  docs/apps/            # UI maps, locator rules, resolutions/DPI, pitfalls
  docs/scripts/         # how to run scripts, inputs and limits
  tests/                # unit tests with synthetic images/fake Runtime
```

Point the runtime at the subproject with `Runtime(data_dir=Path(__file__).resolve().parents[1])`
so project templates live in `autoit-flow/templates/` (default `Runtime()` uses
`%APPDATA%\autoit-flow/templates`). Put one responsibility per function, accept `af: Runtime`
first, use keyword-only semantic options (no ordinary `x`/`y` parameters), retry locators with a
deadline, raise `AfError` with hints, return structured evidence (`found`, `bbox`,
`screenX/screenY`), compose instead of copy-pasting, verify side effects, avoid hidden globals,
and document purpose/args/return shape/exceptions/side effects. Full helper patterns are in
`examples/reusable_functions.py`, `examples/action_template.py` and
`references/function-cookbook.md`.

## Passing data between functions

- `screen.shot()` returns `{path, x, y, width, height}`; `(x, y)` is the screen position of the
  image's top-left pixel. Keep it in a variable and pass `image=shot["path"]` and
  `origin={"x": shot["x"], "y": shot["y"]}` as needed.
- Capture targets: `rect` is absolute virtual-desktop coordinates; `window`/selector + `rect` is
  relative to the window's visible frame (clipped); `monitor=N` is one display. `window+monitor`
  and `rect+monitor` without a window raise `USAGE_ERROR`. `observe(..., with_screenshot=True)`
  and live OCR/image/template/detect calls accept the same parameters.
- `image.*` and `ocr.*` return **image-pixel** coordinates (`bbox`, `imageX/imageY`); pass
  `origin` to get `screenX/screenY`. `image.find` also aliases `x/y` to screen coordinates when
  `origin` is given; `ocr.find` returns `screenX/screenY` and `x/y`.
- Compose region → locator → action through return values: `shot = af.screen.shot(rect=...)`,
  `hit = af.ocr.find("确定", image=shot["path"], origin=...)`, then
  `af.input.click(hit["screenX"], hit["screenY"])`. The same pattern applies to `image.find` and
  template matches. Pass OCR `boxes[]` or sampled colors to pure helpers for field extraction or
  assertions; never recompute coordinates in the caller.

## Custom vision callbacks

For algorithms the built-ins lack, register `af.template.register_matcher(name, fn)` or
`af.watch.register_observer(name, fn)`; AutoIt Flow handles capture, scheduling, validation and
coordinate mapping. Callbacks return image-pixel coordinates and may use OpenCV. Use
`af.watch.wait/iter/start("custom", observer="name", ...)` for observers. See
`references/opencv-callbacks.md` for contracts, watch context, error handling and cv2 pitfalls.

## Decision loops and randomized tests

Separate observation, decision, action and verification. `examples/decision_loop.py` provides
`run_loop(observe, decide, execute, verify, max_steps=..., max_stuck=...)` returning per-step
timing, verification outcome, status and errors; an AI agent can replace the rule policy at the
`decide` seam. Verify every action against a fresh observation. Use
`examples/random_game_benchmark.py` (seeded, repeatable) to stress-test state recognition and
actions and record completion rate, state accuracy, action success rate, latency and failures.

## Safety

`process.start` / `process.kill` are L2 and require the target in `permissions.l2Allowlist`
(human-configured). Do **not** self-approve L2; if you get `NEEDS_APPROVAL`, ask the user to allow
the executable. Do not close/kill unrelated apps. Read-only observation, clicks, keys, OCR and image
operations do not need approval.

More recipes: `references/function-cookbook.md`; full command/API reference: `docs/02-commands/README.md`.
