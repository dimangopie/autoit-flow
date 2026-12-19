---
name: autoit-flow
description: Drive and automate the Windows desktop from Python with the local AutoIt Flow library — observe windows/screenshots, click/type, capture and OCR text, sample/find colors, detect COCO objects with YOLO, and write reusable Python automation functions. Use when a task requires operating GUI apps (games, Photoshop, browsers, installers) or building, testing and reusing Python automation code. Import autoit_flow.Runtime from Python and organize reusable helpers as functions that exchange data through arguments and return values.
---

# AutoIt Flow — Agent Playbook

AutoIt Flow is a **Python API library** for Windows desktop automation. `Runtime` exposes
structured primitives: window control, screenshots, mouse/keyboard, clipboard, process control,
image color sampling/matching, RapidOCR (PaddleOCR ONNX), and ONNX YOLO object detection. Reuse comes from ordinary **Python functions and
modules** that you write, import and test.

Use it when you must **operate a GUI**, not when you can call an API directly.

**Terminology (user/Agent facing):** an **action (动作)** is a reusable Python function
that composes one or more **commands (指令)** — for example, `click_text` combines
`find_text` with `input.click`. A **command** is a single Runtime capability such as
`ocr.find` or `input.click`; a **handler** is that command's Python implementation.
Keep the existing `af.action_names()` name; it lists the registered command names.

## Run

Use Python with the package installed (`pip install -e .` in the project root):

```python
from autoit_flow import Runtime

with Runtime() as af:
    print(af.windows.list(visible_only=True))
```

`Runtime` starts AutoIt on demand and closes it on exit. Scripts should print JSON results so they
stay inspectable. Use **absolute paths** (`pathlib.Path` is fine) for image paths; coordinates and
screenshots are **physical screen pixels** (DPI-aware).

## Core loop

1. **See**: `af.windows.list(visible_only=True)`, `af.screen.shot()`, `af.windows.tree(...)`,
   `af.uia.query(...)`, `af.ocr.read(path)`, `af.image.info(path)`, `af.detect.find(path, classes=...)`.
2. **Decide**: locate targets with an **observation model first** — window/control tree, OCR text,
   color matching, YOLO COCO object detection, or your own view of a screenshot when a target is
   custom-drawn. Never hardcode
   coordinates by default.
3. **Act**: activate the window if needed (`af.windows.activate(process="...")`), then
   `af.input.click(...)`, `af.input.key(...)`, `af.input.type(...)`, `af.input.drag(...)`,
   `af.input.stroke(...)`,
   `af.input.set_text(...)`.
4. **Verify**: take a new screenshot / OCR / window list; never assume the action landed.
5. On error catch `autoit_flow.AfError` and read `code`, `message`, `hint`, `details`.
   `af.last_trace_id` identifies the trace; `af.traces.show(id)` returns the recorded calls.

## Observation first, coordinates last

Reusable automation must survive window moves, resolution/DPI changes, theme changes and other
machines. Get that by **identifying targets semantically and letting an observation primitive
produce coordinates at run time**:

1. **Window/control** — `windows.list/info/tree` + selectors (`process`, `title`, `class_name`,
   `hwnd`, `index`) for focus, waits and standard controls; use `uia.query` for a read-only
   UI Automation tree (richer names, roles and values for modern Win32/UWP/Web controls).
   Do not copy an `hwnd` or screen position from one run into a reusable function.
2. **OCR/text** — `ocr.read` / `ocr.find` for buttons, labels, menus, dialogs. Prefer visible text
   over a pixel position.
3. **Color/region** — `image.sample` / `image.find` for swatches, highlights, progress bars and
   solid UI regions. Use a capture `rect` to limit the search area.
4. **Template matching** — `template.capture`/`import_template` saves an icon/button/game sprite crop
   in the data `templates/` folder; `template.match("name", image=path, rect=..., origin=...)`
   locates it with multi-scale FFT NCC and returns `score`, `bbox`, `imageX/imageY`, and
   `screenX/screenY` when `origin` is passed. Use templates for fixed icons, styled buttons and
   game elements where OCR is unreliable; always verify a match with a fresh screenshot or
   another observation primitive before acting.
5. **YOLO object detection** — `detect.find` for COCO objects (person, car, cup, laptop, ...) and
   screen targets that color/OCR cannot distinguish; pass `classes=[...]` to narrow results and
   `conf` / `iou` to tune. The default `yolo11n` model auto-downloads (~10.9 MB) on first use.
   This is closed-vocabulary COCO detection, not text-prompted UI detection: there is no
   `detect.desc` / open-vocabulary prompt API. It is not reliable for generic UI buttons.
6. **Your own vision** — inspect `af.screen.shot()` yourself for icon-only, stylized or custom-drawn
   UI that OCR/color cannot separate, then encode the successful observation in a locator function.

Only fall back to literal coordinates when no observation can identify the target. When you must,
verify with a fresh screenshot, keep the coordinate in the smallest possible helper, derive it
relative to a window/anchor when possible, and document the tested resolution and DPI.

## First contact: discover patterns instead of memorizing one screenshot

When you open an unfamiliar app, screen, dialog or game state for the first time, do not jump from
one screenshot to a coordinate. Run a short discovery pass:

1. **Sample before acting.** Capture the baseline, then trigger safe state changes (hover, focus,
   select, open a different item) and collect **at least 2–3 screenshots/instances** of every
   recurring element type. Save the screenshots and crop boxes you used; include the current
   resolution, DPI and theme.
2. **Write down invariants and variables.** Before choosing a locator, state what stays constant
   (shape, border, icon, relative position, color when selected) and what changes (label text,
   hover color, selected item, animation, list content). A locator must be based on the invariant
   part.
3. **Pick the general primitive first.** Prefer UIA/OCR for text or named controls, color for state
   or solid regions, and templates for stable icons/sprites. If you use a template, crop the
   smallest distinctive stable region, not the whole row or screenshot.
4. **Generalize same-type elements.** When several templates would belong to the same element class
   (same button style, list row, card, icon frame, selected/unselected variant), do not save one
   brittle template per screenshot. Use OpenCV on the collected samples to find the shared feature
   — stable pixels/edges/mask, container shape, or keypoint geometry — and build one generic
   template or a custom matcher (`af.template.register_matcher`). Keep per-state variants only when
   the invariant part truly cannot distinguish states. The concrete cv2 recipe is in
   `references/opencv-callbacks.md`.
5. **Validate before believing it.** Test the locator on every collected positive sample and at
   least one look-alike negative screenshot. It must find the positives and reject the negative;
   otherwise refine the rule or fall back to a minimal set of state templates. Then act once and
   verify with a **fresh** screenshot.
6. **Break path dependence.** Before the first action ask: “Am I copying a coordinate or label from
   the last run, or using a rule that will still work when the window moves, the layout changes or
   another item is selected?” Record the discovered UI rule in the helper docstring, and re-observe
   instead of replaying old pixel positions.

## Page UI structure analyzers (UI 结构分析器)

After the discovery pass has explained a page's layout, **turn that knowledge into a page UI
structure analyzer**: a Python function in `automation/` that takes a fresh capture and returns a
plain Python `dict` describing the known elements, their presence/state and their current
coordinates. **The agent should generate this function after finishing the layout discovery**,
rather than leaving the page knowledge only in ad-hoc clicks:

```python
{"page": "home",
 "size": {"width": 1280, "height": 800},
 "elements": {
     "start": {"found": True, "score": 0.97, "bbox": {"x": 520, "y": 640, "width": 180, "height": 56},
               "screenX": 620, "screenY": 760},
     "settings": {"found": False},
 }}
```

Callers then branch on that dict (`state["elements"]["start"]["found"]`) instead of replaying
coordinates or re-taking ad-hoc screenshots. Write one analyzer per page/state (or one function
branching on detected page), validate it on positive and negative screenshots, and use it as the
`observe` step of a decision loop. Record the page map and template names in `docs/apps/`.

### Group templates to reduce matching cost

Templates are plain files under the data directory's `templates/` folder. `template.list()` searches
that folder recursively; the library has no separate group object, so **use directories as groups**
and only search the group belonging to the current page (and, when useful, pass a `rect` so each
match searches only the relevant region). Do not run every template on every frame.

Save grouped templates with `output="templates/<app>/<page>/<name>.png"` (relative to
`Runtime.data_dir`), then refer to them in `template.match()` as `"<app>/<page>/<name>"`. A simple
template-matcher analyzer that discovers the templates of the requested group automatically:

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
            continue  # 只匹配当前页面组，忽略其他页面
        name = Path(item["path"]).stem
        hit = af.template.match(f"{group}/{name}", image=shot["path"],
                                rect={"x": 0, "y": 0,
                                      "width": shot["width"], "height": shot["height"]},
                                origin=origin, threshold=threshold)
        elements[name] = {"found": hit["found"]}
        if hit["found"]:
            elements[name].update({
                "score": hit["score"], "bbox": hit["bbox"],
                "screenX": hit["screenX"], "screenY": hit["screenY"],
            })
    return {"page": group, "size": {"width": shot["width"], "height": shot["height"]},
            "elements": elements}

# One-time discovery: crop each element into the page's template group.
with Runtime() as af:
    shot = af.screen.shot(window="YourApp.exe")
    af.template.capture(image=shot["path"], rect={"x": 520, "y": 640, "width": 180, "height": 56},
                        output="templates/yourapp/home/start.png")
    af.template.capture(image=shot["path"], rect={"x": 520, "y": 720, "width": 180, "height": 56},
                        output="templates/yourapp/home/settings.png")
    print(analyze_ui(af, "yourapp/home"))
```

`rect` in `template.capture()`/`template.match()` with an `image=` is in image pixels; `origin`
converts the returned match bbox to `screenX/screenY`. The `rect` passed to `match()` here restricts
the search to the window screenshot; for a large group you can pass a smaller per-element region or
split the group further. Re-capture/test the group when the page's resolution, theme or state
changes. When the layout is still unknown, return to the discovery pass instead of adding more
hardcoded coordinates.

## Custom vision callbacks

For an algorithm the built-ins do not cover, register your own callback with
`af.template.register_matcher(name, fn)` or `af.watch.register_observer(name, fn)`;
AutoIt Flow handles capture, scheduling, validation and coordinate mapping. The
callback returns image-pixel coordinates and may use OpenCV. Minimal example:

```python
import cv2

def cv2_ncc(ctx):
    img = cv2.imread(ctx["imagePath"], cv2.IMREAD_GRAYSCALE)
    tpl = cv2.imread(ctx["templatePath"], cv2.IMREAD_GRAYSCALE)
    res = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(res)
    return {"found": score >= ctx["threshold"], "score": score,
            "x": x, "y": y, "width": tpl.shape[1], "height": tpl.shape[0]}

with Runtime() as af:
    af.template.register_matcher("cv2_ncc", cv2_ncc)
    hit = af.template.match("target", image=shot["path"], matcher="cv2_ncc",
                            origin={"x": shot["x"], "y": shot["y"]})
```

For custom watch observers use `af.watch.wait/iter/start("custom", observer="name", ...)`.
The callback contracts, watch context, error handling and cv2 pitfalls are in
`references/opencv-callbacks.md`; do not expand OpenCV algorithms in this file.

## Waiting and listening

Prefer observing real state over fixed time delays. This is a recommendation, not a ban:
`time.sleep` is still fine for backoff between retries, animation timing, or when a fixed wait
is genuinely required — just don't use it to guess whether the UI is ready. Use the helper
template below to guide the observation-first style, and choose the lightest watcher:

- **One-off condition**: `af.watch.wait(kind, where=..., timeout_ms=...)`; it returns the matching
  event (`event["value"]` is the snapshot) and raises `TIMEOUT` instead of hanging forever. The
  predicate receives the snapshot and can combine fields, e.g.
  `lambda r: r["found"] and r["centerX"] > 800`.
- **Change stream**: `af.watch.iter(kind, ...)` yields on fingerprint changes. `mode="change"`
  emits any change by default (including a target disappearing); `mode="match"` emits only when the
  predicate is true. `include_initial=True` yields the starting snapshot first.
- **Background callback**: `af.watch.start(kind, callback=..., ...)` returns a `WatchHandle`;
  `stop()`/`close()` release the thread. Callbacks run on the watcher thread — keep them short,
  set an `Event`/queue for follow-up work, and inspect `handle.error`.
- **System events**: `af.watch.system(events=[...])` hooks WinEvents (fast window
  create/destroy/foreground/focus/minimize events) without polling; use it when you wait for window
  switches or dialogs to open, and always stop it (`with` block).
- **Visual/game state**: OCR/color/template/detect watches poll the screen; `kind="frame"` compares
  periodic window/rect captures (`change_threshold` and `pixel_threshold`) and is the right choice
  when a game has no accessible controls and no stable text/color anchor.

**Steady-state watch (稳态监听)**: a match is not the same as a settled UI. Loading spinners,
animations, delayed dialogs and list refreshes can produce a true predicate while the scene is
still moving. For actions that require a stable screen (clicking a button after a transition,
reading a value, starting an input), combine the target predicate with a stability window: keep
sampling and require the **same fingerprint (or `frame` change ratio below threshold) for
`stable_ms`** — for example 300–500 ms — before acting; reset the timer whenever the fingerprint,
target visibility or geometry changes. Implement it in a helper with `watch.iter(mode="match",
where=lambda _v: True, ...)` tracking `event["fingerprint"]` and `time.monotonic()`, or on
`kind="frame"` with `event["value"]["changeRatio"]`; combine it with the target check and always
keep an overall timeout. There is no built-in `mode="stable"` today: steady-state watch is an
observation pattern, not a fixed `sleep` — the wait ends because the observed state proved stable,
not because a guessed delay elapsed. See `references/function-cookbook.md` for a helper.

Use steady-state watch for **animations, cutscenes, loading screens and other transitions**, but
guard against small jitter: blinking cursors/carets, clocks, particle effects, hover highlights or
rendering noise can keep changing the fingerprint and prevent stabilization. Ignore irrelevant
changing fields in a custom `fingerprint` (or watch only the target's semantic value/geometry), or
set `frame` pixel/change thresholds tolerant of noise; calibrate `stable_ms` and thresholds on real
samples instead of requiring pixel-perfect stillness.

Pick `kind` from the observation that actually represents the state (`window`/`process`/`file` for
lifecycle, `ocr`/`color`/`template`/`detect`/`uia` for UI, `frame` for custom-drawn scenes). Watchers
do not compose multiple kinds in one call: chain waits/iterators in a helper function, and keep
timeouts plus a clear failure path so an agent can recover.

## Writing reusable automation code

When a sequence is repeated, hard to explain, or shared across scripts, **write Python functions
in a module**.

### Module layout

AutoIt Flow is usually **not the main project**: it is a subproject that lives in its own fixed-name
folder under the main project. Use the fixed folder name `autoit-flow/` (the hyphen keeps it from
shadowing the installed `autoit_flow` Python package). Keep templates, task scripts, documentation,
automation code and tests in separate folders inside that subproject:

```
main_project/
  autoit-flow/                  # fixed subproject folder; not the main project
    automation/                 # reusable Python helpers (importable package)
      __init__.py
      common.py                 # find_text, click_text, find_color, click_color, verify_*
      <app>.py                  # app-specific helpers built from common.py
    scripts/                    # task entry scripts: compose helpers with Runtime()
    templates/                  # many template assets (group by app/state as needed)
    docs/
      apps/                     # software manuals: UI map, states, locator rules, resolution/DPI
      scripts/                  # usage instructions for each script: purpose, inputs, steps, limits
    tests/
      test_common.py            # unit tests with synthetic images / fake Runtime
```

Put reusable helpers under `autoit-flow/automation/` and import them from task scripts (add
`Path(__file__).resolve().parents[1]` to `sys.path` or run with that subproject folder on
`PYTHONPATH`). Add new helpers to the existing module/section instead of rewriting the same
sequence; a task script should read like a short sequence of function calls with explicit
arguments.

- **Templates stay in `autoit-flow/templates/`**, not scattered next to scripts or the main
  project. Point the runtime at the subproject so project-specific templates live there:
  `Runtime(data_dir=Path(__file__).resolve().parents[1])` makes `af.template.*` use
  `autoit-flow/templates/` (default `Runtime()` uses `%APPDATA%\autoit-flow\templates`). Name
  templates by app/role/state and keep a short note in the software manual describing each one.
- **Scripts stay in `autoit-flow/scripts/`**, with one entry point per task. They call helpers from
  `automation/` rather than embedding long sequences or image paths inline.
- **Documentation stays in `autoit-flow/docs/`**: `docs/apps/` records the discovered software
  manual (window/state map, recurring element classes, invariants/variables, tested resolution and
  DPI, known pitfalls); `docs/scripts/` records how to run each script and what it expects. Update
  the relevant manual when a script discovers a new rule or template; keep templates, scripts and
  their docs consistent.

### Function rules

1. **One responsibility per function**, imperative name: `find_text`, `click_text`,
   `find_color`, `click_color`, `open_window`, `select_swatch`. A locator only observes and returns
   a hit; a click helper composes locator + action; a verify helper observes the postcondition.
2. **Accept `af: Runtime` first** (or keep `Runtime` on a small class). Keyword-only options after
   `*`. Add type hints on parameters and return values.
3. **Semantic inputs only**: `text`, `color`, `selector`, `rect`, `tolerance`, `lang`,
   `occurrence`, `timeout_ms`. No `x`/`y` parameters in general helpers. If coordinates are truly
   unavoidable, isolate them in a tiny helper whose docstring states it is a calibrated fallback
   with resolution/DPI.
4. **Locators retry with a deadline**, then raise `AfError` (`TARGET_NOT_FOUND` or `TIMEOUT`) with
   a useful `hint`/`details`. Actions (click/key/type) stay separate and are called after the locator
   returns. Prefer observing with `watch.wait` / `watch.iter` or `wait.for_`; a fixed `sleep` is
   not forbidden for backoff or animation timing, but don't use it to guess readiness.
5. **Return structured evidence**: the locator hit (including `screenX/screenY`, `bbox`, `found`).
   Callers pass the returned hit to a click helper (or pass its coordinates to
   `af.input.click(hit["screenX"], hit["screenY"])`); never recompute them from a screenshot in the
   caller. Data moves between functions only through arguments and return values.
6. **Compose instead of copy-paste**: `click_text` calls `find_text` and passes its hit to
   `click_hit`; a task script calls `click_text`, then `verify_text`, then `click_color`; share pure
   data transforms (color math, rectangle offsets, parsing) as plain functions that unit tests can
   call.
7. **Verify every side-effecting helper** (or return enough for the caller to verify). Raise when
   the postcondition is missing; don't print "done" without checking.
8. **No hidden global state**, no secrets/tokens in code. Use `with Runtime() as af:` for lifecycle.
   Closing/starting processes still obeys the L2 allowlist.
9. **Document in the docstring**: purpose, args, return shape, exceptions, app/prerequisites,
   tested screen/DPI if relevant. Mention side effects (clicks, typing, closing windows).

### Standard helper template

```python
from __future__ import annotations

from typing import Any
from autoit_flow import AfError, Runtime

def find_text(
    af: Runtime,
    text: str,
    *,
    window: dict[str, Any] | str | None = None,
    rect: dict[str, int] | None = None,
    occurrence: int = 1,
    timeout_ms: int = 3000,
) -> dict[str, Any]:
    """Action: wait until OCR sees visible text; return the screen hit."""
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

def click_text(af: Runtime, text: str, **kwargs: Any) -> dict[str, Any]:
    """Action: find text and click its center; returns the locator hit."""
    hit = find_text(af, text, **kwargs)
    af.input.click(hit["screenX"], hit["screenY"])
    return hit
```

The template deliberately waits with `watch.wait` instead of sleeping a fixed interval. A complete
copyable version is in `examples/reusable_functions.py`; a shorter action-oriented template is
`examples/action_template.py`.

### Composing a task

```python
from autoit_flow import Runtime
from automation.common import click_hit, click_text, find_color, find_text

with Runtime() as af:
    af.windows.activate(process="YourApp.exe")
    click_text(af, "设置")
    hit = find_color(af, "#3498db", rect={"x": 800, "y": 450, "width": 500, "height": 300}, tolerance=4)
    click_hit(af, hit)
    # verify: observe again after acting
    assert find_text(af, "已保存", timeout_ms=5000)["found"]
```

Test helpers in isolation (fake `Runtime` or synthetic PNGs) and test the composed script on the
real app. On failure inspect `af.traces.recent()` / `af.traces.show(id)` and the last screenshot.

## Passing data between functions

Pass values through normal function arguments and return values:

- `screen.shot()` returns `{ path, x, y, width, height }` where `(x,y)` is the screen position of
  the image's top-left pixel. Keep it in a local variable and pass what the next function needs
  (`image=shot["path"]`, `origin={"x": shot["x"], "y": shot["y"]}`).
- Capture targets are explicit: `rect` is absolute virtual-desktop coordinates; `window`/selector +
  `rect` is relative to the window's visible frame (clipped to the window); `monitor=N` captures a
  whole display. Do not combine `window` with `monitor`, or `rect` with `monitor` without a window
  (`USAGE_ERROR`). `observe(rect=..., with_screenshot=True)` and the live OCR/image/template/detect
  calls accept the same parameters.
- `image.*` and `ocr.*` work in **image pixels**; pass `origin={"x": shot["x"], "y": shot["y"]}`
  when you need **screen** coords. `image.find` returns `screenX/screenY` (alias `x/y`);
  `ocr.find` returns `screenX/screenY` (`x/y`).
- **Region → text → click**: `shot = af.screen.shot(rect=...)`; `hit = af.ocr.find("确定",
  image=shot["path"], origin=...)`; `click_hit(af, hit)` (or `af.input.click(hit["screenX"],
  hit["screenY"])`).
- **Region → color → click**: `shot = af.screen.shot(rect=...)`; `hit = af.image.find(shot["path"],
  "#3498db", tolerance=4, origin=...)`; `click_hit(af, hit)`.
- **Color → assert/branch**: `sample = af.image.sample(...)`; compare `sample["hex"]` to confirm a
  selection/highlight.
- **OCR line → field extraction**: `read = af.ocr.read(...)` gives `boxes[]`; pass `read` to a
  pure function that computes offsets or line centers.
- **Reuse**: package the above as Python functions in `automation/`; pass locator results as
  arguments to action/verification functions.

## API cheat sheet

```python
from autoit_flow import Runtime

with Runtime() as af:
    af.windows.list(visible_only=True)
    af.windows.info(process="notepad.exe")       # selectors: hwnd | process | title | class_name | index
    af.windows.activate(process="notepad.exe")
    af.windows.tree(process="notepad.exe")
    shot = af.screen.shot()                      # whole active window; or monitor=N
    area = af.screen.shot(rect={"x": 100, "y": 100, "width": 400, "height": 300})  # absolute desktop rect
    panel = af.screen.shot(window={"process": "notepad.exe"},
                            rect={"x": 0, "y": 0, "width": 400, "height": 200})   # relative to window
    snap = af.observe(rect={"x": 100, "y": 100, "width": 400, "height": 300},
                      with_screenshot=True)
    af.wait.for_(window={"process": "notepad.exe"}, timeout_ms=15000)
    hit = af.watch.wait("ocr", text="确认", window={"process": "notepad.exe"},
                        where=lambda r: r["found"], timeout_ms=5000)
    for ev in af.watch.iter("frame", window={"title": "*Game*"},
                            change_threshold=0.02, max_events=3):
        print(ev["value"]["changeRatio"])
    handle = af.watch.start("color", callback=on_red, color="#e74c3c",
                            window="...", interval_ms=200)
    with af.watch.system(events=["foreground", "create", "destroy"]) as sw:
        ev = next(sw.iter(timeout_ms=5000))
    af.input.click(shot["x"] + 100, shot["y"] + 100, double=True)
    af.input.key("ctrl+s", process="notepad.exe")
    af.input.type("hello", process="notepad.exe")
    af.input.drag(from_={"x": 100, "y": 100}, to={"x": 400, "y": 300})
    af.input.drag(from_={"x": 100, "y": 100}, to={"x": 400, "y": 300}, speed=800)
    af.input.stroke(points=[(100, 100), (300, 100), (300, 250)], speed=400)
    af.image.sample(shot["path"], x=20, y=20)
    af.image.sample(shot["path"], mode="average", rect={"x": 0, "y": 0, "width": 100, "height": 50})
    af.image.find(shot["path"], "#ff8800", tolerance=12, origin={"x": shot["x"], "y": shot["y"]})
    af.ocr.read(shot["path"], scale="auto", rect={x, y, width, height},
                grayscale=True, contrast=1.3, sharpen=True)
    hit = af.ocr.find("开始", image=shot["path"], origin={"x": shot["x"], "y": shot["y"]})
    af.template.capture(image=shot["path"], rect={x, y, width, height}, name="确认按钮")
    thit = af.template.match("确认按钮", image=shot["path"], rect={x, y, width, height},
                             origin={"x": shot["x"], "y": shot["y"]}, threshold=0.82)
    af.detect.find(shot["path"], classes=["person", "laptop"], conf=0.25,
                         origin={"x": shot["x"], "y": shot["y"]})
    hit = af.detect.find(classes="cup", rect={"x": 0, "y": 0, "width": 800, "height": 600})  # live capture
    uia = af.uia.query(process="notepad.exe", view="control", depth=6, max_nodes=500)
    print(uia["root"].get("children"))
    snap = af.observe(process="notepad.exe", with_uia=True)   # snapshot["uia"]
    af.process.start("notepad.exe")              # L2: needs allowlist
    af.config.allow_l2("notepad.exe")            # only when the human asks
```

See `af.action_names()` for backend actions. Data-returning methods use camelCase keys (`screenX`,
`found`, `path`, `imageX`, ...).

Color matching: `image.find` matches each channel within `tolerance` (0–255, default 12), finds
4-connected components, sorts by area descending, `occurrence=N` picks the N-th largest; returns
`imageX/imageY`, `bbox`, `screenX/screenY`. OCR uses the bundled RapidOCR (PaddleOCR PP-OCRv4 ONNX)
engine by default; it handles Chinese/English without Windows OCR language packs. `lang` is accepted for
compatibility and ignored; matching strips whitespace OCR inserts between CJK characters, `regex=True`
enables regex, `occurrence` picks the N-th match.
OCR accepts optional `rect`, `scale` (number or `"auto"`), `grayscale`, `contrast`, `sharpen`,
`threshold`; returned box coordinates always map back to the original image. Template matching
(`template.match`) returns `found/count/matches/score/bbox/imageX/imageY`, plus `screenX/screenY`
with `origin`; use `template.list()` to see saved templates. Image/OCR/template methods accept either an
image path or a live selector/rect to capture; `ocr.read` includes `boxes`. `detect.find` accepts an
image path or a live selector/rect, returns `found`, `count`, `model`, and `detections[]`
(`label`, `score`, `imageX/imageY`, `bbox`; with `origin` also `screenX/screenY` and `screenBbox`);
`classes` are COCO names/ids (`af.detect.models()` lists labels and cache status). For reusable
helpers, wrap `detect.find` with a timeout/occurrence loop and then pass the hit to `click_hit`.
`uia.query` returns a read-only tree (`root`, `nodeCount`, `truncated`, `timedOut`) with
`name`, `controlType`, `localizedControlType`, `automationId`, `className`, `x/y/width/height`,
`enabled`, `offscreen`, `value` (when present) and `children[]`; tune `view` (`control`/`content`/`raw`),
`depth`, `max_nodes`, `timeout_ms`, or configure `observe.uia` and use `af.observe(with_uia=True)`.

## Decision loops and randomized tests

For multi-step UI tasks, separate observation, decision, action and verification instead of burying
clicks in one script. A minimal reusable implementation is in `examples/decision_loop.py`:
`run_loop(observe, decide, execute, verify, max_steps=..., max_stuck=...)` returns per-step timing,
verification outcome, final status and error. `decide` receives a structured state and returns an
action dict or `None` when the goal is reached; an AI agent can replace the rule-based policy at
that seam. Verify every action against a **fresh** observation. Use `examples/random_game_benchmark.py`
(seeded, repeatable) to stress-test state recognition and actions and record completion rate,
state accuracy, action success rate, latency and failure details.

## Safety

`process.start` / `process.kill` are L2 and require the target in `permissions.l2Allowlist`
(human-configured). Do **not** self-approve L2; if you get `NEEDS_APPROVAL`, ask the user to allow
the executable. Do not close/kill unrelated apps. Read-only observation, clicks, keys, OCR and image
operations do not need approval.

More recipes: `references/function-cookbook.md` in this skill folder.
