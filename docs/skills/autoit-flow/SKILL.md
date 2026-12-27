---
name: autoit-flow
description: Drive and automate the Windows desktop from Python with AutoIt Flow — structured observation (windows/UIA, RapidOCR, ImgL-style semantic layout, colors, templates, YOLO), controlled input and reusable Python helpers, plus an optional hot Runtime shared across scripts. Use for GUI tasks (games, browsers, installers, Electron/Chrome apps, Photoshop) or building/testing automation code; import autoit_flow.Runtime and pass data through function arguments and return values.
---

# AutoIt Flow — Agent Playbook

AutoIt Flow is a **Python API library** for Windows desktop automation. A `Runtime` owns config, the
AutoIt executor, OCR/YOLO engines, the layout element registry and traces. Reuse comes from
ordinary Python functions/modules you write, import and test. Use it when you must
**operate a GUI**, not when you can call an API directly.

**Terminology:** an **action** is a reusable Python function composed of **commands**
such as `ocr.find` or `input.click`; a **handler** is a command's implementation.
`af.action_names()` lists registered commands. Full API reference: `docs/02-commands/README.md`.

## Run

Use Python with the package installed (`pip install -e .`); scripts should print JSON results so they
stay inspectable:

```python
from autoit_flow import Runtime

with Runtime() as af:
    print(af.windows.list(visible_only=True))
```

- Use **absolute paths**; coordinates and screenshots are **physical screen pixels** (DPI-aware).
- Create one `Runtime` per script/process and pass `af` to helpers; do not wrap every action in a new
  `Runtime`. `Runtime` starts AutoIt on demand; `with`/`close()` stops watchers and clears process
  state (loaded models, layout element IDs, trace cursor) while config/templates/models persist in
  the data directory.
- For many short scripts, reuse one **hot Runtime** daemon across processes (see below).

## Observation-model priority

Choose the **first model that can reliably identify the target**; do not run every model on every
step, and let the chosen model produce coordinates at run time instead of copying pixels:

1. **Window/control tree + UIA** — `af.windows.list/info/tree`, `af.uia.query`. Best for named,
   accessible controls. UIA is read-only here. For Chromium/Electron windows (`Chrome_WidgetWin*`),
   UIA is often sparse or slow to block: probe shallowly (`depth=2`, small `timeoutMs`) and fall back
   to screenshot + OCR/layout when `timedOut`/sparse. A blocked Chromium UIA call now returns an
   empty `timedOut=True` result instead of stalling for the full executor timeout.
2. **OCR text** — `af.ocr.read/find`. Rendered text of any kind; fast on a small region, but a full
   2560×1528 window OCR can take seconds. Crop with `window`/`rect` and reuse one capture when possible.
3. **Semantic layout (ImgL-style)** — `af.layout.analyze/find`. OCR + geometry typed elements
   (`button`/`iconButton`/`input`/`label`/`text`), associated input labels, element IDs. Use when raw
   OCR is ambiguous, UIA is sparse (Electron/Chrome, custom-drawn UIs), or you need element roles/labels.
4. **Color** — `af.image.sample/find`. State changes, solid regions, custom-drawn anchors.
5. **Template** — `af.template.match`. Stable icons/sprites/styled controls; crop the smallest stable region.
6. **YOLO** — `af.detect.find`. COCO objects only, not generic UI buttons or text-prompted detection.
7. **Your own view of a screenshot** — custom-drawn targets and semantic judgement.
8. **Literal coordinates** — last resort; isolate them in a tiny helper, document the tested
   resolution/DPI, derive relative to a window/anchor when possible, and verify with a fresh screenshot.

`layout` runs OCR internally: when you need both raw OCR and layout output, use one capture via
`af.observe(..., with_ocr=True, with_layout=True)` rather than running OCR twice.

## Locator priority

For a specific target, try APIs in this order (stop at the first reliable hit):

| Target | Preferred | Fallback |
| --- | --- | --- |
| Named/structured control | UIA or window/control tree | OCR → semantic layout → template |
| Plain text | `ocr.find` (whitespace-insensitive, `regex`, `occurrence`, `rect`, `origin`) | `layout.find` → template → screenshot |
| Button/input/label by role or label | `layout.find(text=..., type=...)` / `observe(with_layout=True)` elements | OCR + geometry → color/template |
| State or solid-color region | `image.sample/find` | layout/frame view → agent vision |
| Stable icon/sprite | `template.match` | layout `iconButton` → agent vision |
| COCO object | `detect.find` | agent vision |
| Custom-drawn target | custom matcher/observer, template, color, frame watch | agent vision → literal coordinates |

Locator rules:

- Prefer `watch.wait`/`watch.iter` (or a steady-state helper) to wait for the target; avoid fixed
  `sleep` for readiness. See “Waiting and listening”.
- Locator functions only observe and return structured evidence (`found`, `bbox`,
  `screenX/screenY`, element `id`); action functions consume that evidence and never recompute
  coordinates. Catch `AfError` and read `code`/`message`/`hint`/`details`.
- Use semantic parameters (`text`, `color`, `template`, `selector`, `rect`, `tolerance`,
  `occurrence`, `timeout_ms`), not ordinary `x`/`y` inputs, in reusable helpers.
- Window records carry `x/y/width/height/rect` plus `pid/class/title/active`. Under a low-integrity
  process `process` may be empty for windows owned by a higher-integrity process; select by `title`,
  `class`, `pid` or `hwnd`, or run through a Medium-integrity hot Runtime daemon (input there works).
- `ocr.find()` matches carry the matched substring in `match`, the source line in `text`/`lineText`,
  image coordinates in `bbox`, and (when an origin/capture position is known) `screenX/screenY/
  screenBbox`. The top-level best hit also carries those fields; `ocr.read` lines use `text`.
- Verify every side-effecting action with a fresh observation; do not assume a click landed.
- **Click by element:** `hit = af.layout.find("Save", type="button", scene=scene)` then
  `af.input.click(element=hit)` or `af.input.click(element_id=hit["id"])`.
  `element_id` resolves only elements registered by `observe(with_layout=True)` or
  `layout.analyze` in the current Runtime (recent snapshots). `element=` accepts a full element or a
  `layout.find` result. Elements without `screenX/screenY` raise `USAGE_ERROR`; an unknown ID raises
  `TARGET_NOT_FOUND`.

## Semantic layout (ImgL-style)

For UIA-sparse or custom-drawn UIs, rebuild a semantic scene from one screenshot:

```python
with Runtime() as af:
    snap = af.observe(window={"process": "your-app.exe"}, with_ocr=True, with_layout=True)
    hit = af.layout.find("Save", type="button", scene=snap["layout"])
    if hit["found"]:
        af.input.click(element_id=hit["id"])   # or af.input.click(element=hit)
```

- `layout.analyze(image=None, *, rect=None, window=None, monitor=None, origin=None,
  detect_buttons=True, detect_panels=True, detect_inputs=True, label_proximity_px=40)` returns
  `{id, image, width, height, origin?, windows[], elements[], ocrBoxes[], metadata}`. `windows[]` has
  `elementIds`; `elements[]` is flat. Each element has `id`, `type`, `text`, `bbox`, `imageX/imageY`,
  `clickable`, `confidence`, `windowId`, `source`, and `input.label` when associated. With an origin
  it also carries `screenX/screenY/screenBbox`, with `x/y` aliased to screen coordinates.
- `layout.find(text=None, *, type=None, scene=None, image=None, clickable=None, occurrence=1,
  regex=False, case_sensitive=False, min_confidence=None, within=None, max_results=None, ...)` accepts
  `type` as a role name/list and the same capture options as other vision calls. It returns
  `found`, `total`, `matches[]` and the best element's fields. `scene=` reuses an analyzed scene.
- Element IDs look like `<traceId8>:<type>-<n>`; they are valid only for recent registered snapshots.
- Roles are **heuristics** from OCR text, rectangle borders, filled-background uniformity and icon
  contrast. Expect false positives/negatives: treat results as candidates, check `confidence`,
  `clickable` and associated labels, and verify with a fresh capture/OCR/UIA before acting.
- There is no built-in `watch` kind for layout. To wait for a semantic element, wait on `ocr` and
  then call `layout.find`, or register a `custom` observer that wraps `layout.analyze`.
- Large captures are slow because RapidOCR dominates; pass `rect`/`window` to limit the region.

## Waiting and listening

Prefer observing real state over fixed delays; `time.sleep` is acceptable for backoff or animation
timing, not for guessing readiness.

- `af.watch.wait(kind, where=..., timeout_ms=...)` — one-off condition; returns the matching event
  (`event["value"]` is the snapshot), raises `TIMEOUT`.
- `af.watch.iter(kind, ...)` — change stream (`mode="change"` default; `mode="match"` only when the
  predicate is true; `include_initial=True` emits the initial snapshot).
- `af.watch.start(kind, callback=..., ...)` — background `WatchHandle`; keep callbacks short, signal an
  `Event`/queue, inspect `handle.error`, stop/close it.
- `af.watch.system(events=[...])` — WinEvents for foreground/create/destroy/focus changes; use `with`.
- `kind="frame"` — periodic capture comparison (`change_threshold`/`pixel_threshold`) for custom-drawn
  games with no controls or stable anchors.
- `watch` kinds: `window`, `process`, `file`, `ocr`, `color`, `template`, `detect`, `frame`, `uia`,
  `custom` (no `layout`).

A script that waits for a state change can usually be written as follows:

```python
import time

# Wait for the window to appear, then for some text inside it; both have timeouts that raise TIMEOUT.
win = af.wait.for_("window", title="YourApp", timeout_ms=30000)
ev = af.watch.wait("ocr", text="Done",
                   window={"hwnd": win["hwnd"]}, timeout_ms=120000)
print(ev["value"]["found"])
# Do not pass a local lambda under a remote Runtime; the default OCR predicate is found.

# When no watch kind fits, poll at a short interval with an overall timeout:
deadline = time.monotonic() + 15
while time.monotonic() < deadline:
    # Read the window/screenshot/OCR and check progress or state; break when the condition holds
    ...
    time.sleep(0.3)
else:
    raise TimeoutError("condition not met within 15s")
```

Compare with a fixed wait: taking a screenshot right after `time.sleep(25)` wastes time if the UI
is ready early and captures an intermediate state if the UI is slow; `next(w for w in
af.windows.list(visible_only=True)["windows"] if ...)` raises `StopIteration` when the window does
not exist. Delegating “when to continue” to the observable conditions and timeouts above makes the
script more robust to speed and window changes.

Click as soon as a hit arrives (do not pass a local `lambda` under a remote Runtime; use the default
`found` predicate):

```python
from autoit_flow.errors import AfError

win = af.wait.for_("window", title="YourApp", timeout_ms=30000)
try:
    hit = af.watch.wait("ocr", text="Export Data",
                        window={"hwnd": win["hwnd"]}, timeout_ms=30000)["value"]
    af.input.click(hit["screenX"], hit["screenY"])   # click immediately after the hit, no extra wait
except AfError as exc:
    if exc.code != "TIMEOUT":
        raise
    raise RuntimeError("Export Data did not appear") from exc
```

**Steady-state watch (1-second reference loops; choose pixels or OCR, not both):** A matched
element does not mean the UI has settled. The two examples below sample once per second, treat a
“change ratio > threshold” as “still changing”, and return only after `stable_for` consecutive
samples whose change ratio is at or below the threshold; **pick only one watch method (pixels or
OCR)** and do not run both loops on the same region—repeated screenshots/OCR add latency. The
threshold is a starting point: pixels and OCR both default to 10% (`max_change=0.10`); tune it to
the actual noise/OCR jitter. `changeRatio` is the fraction of changed pixels in the screenshot
(pixels whose grayscale difference is ≥ `pixel_delta`); the OCR text change ratio is
`1 - SequenceMatcher(previous, current).ratio()`.

```python
import time
import numpy as np
from PIL import Image

def wait_region_pixels_settled(af, window, rect, *, timeout_ms=30000,
                               stable_for=2, max_change=0.10, pixel_delta=20):
    """1 s sampling; return when changed pixels <= 10% for two consecutive samples."""
    deadline = time.monotonic() + timeout_ms / 1000
    previous, stable = None, 0
    while time.monotonic() < deadline:
        shot = af.screen.shot(window=window, rect=rect)
        with Image.open(shot["path"]) as image:
            current = np.array(image.convert("L"), dtype=np.int16)
        if previous is not None and current.shape == previous.shape:
            change = float((np.abs(current - previous) >= pixel_delta).mean())
            stable = stable + 1 if change <= max_change else 0
            if stable >= stable_for:
                return shot, change
        else:
            stable = 0
        previous = current
        time.sleep(1)
    raise TimeoutError(f"region did not settle within {timeout_ms} ms")
```

```python
import difflib
import time

def wait_region_text_settled(af, window, rect, *, timeout_ms=30000,
                             stable_for=2, max_change=0.10):
    """1 s OCR sampling; return when the normalized text changes <= 10% per sample."""
    deadline = time.monotonic() + timeout_ms / 1000
    previous, stable = None, 0
    while time.monotonic() < deadline:
        shot = af.screen.shot(window=window, rect=rect)
        current = "".join(af.ocr.read(shot["path"])["text"].split())
        if previous is not None:
            change = 1.0 - difflib.SequenceMatcher(None, previous, current).ratio()
            stable = stable + 1 if change <= max_change else 0
            if stable >= stable_for:
                return shot, current, change
        else:
            stable = 0
        previous = current
        time.sleep(1)
    raise TimeoutError(f"OCR text did not settle within {timeout_ms} ms")

# Once the region is settled, locate and click on that same screenshot immediately, with no extra wait.
shot, text, _ = wait_region_text_settled(
    af, {"hwnd": win["hwnd"]}, rect={"x": 700, "y": 80, "width": 1800, "height": 1300})
hit = af.ocr.find("Export Data", image=shot["path"],
                  origin={"x": shot["x"], "y": shot["y"]})
if not hit["found"]:
    raise RuntimeError("Export Data is not in the settled screenshot")
af.input.click(hit["screenX"], hit["screenY"])
```

Restricting the region with `rect` significantly lowers OCR cost; for transient toasts/popups,
prefer the `watch.wait` click-on-hit approach above instead of waiting for them to “settle”. Under
a remote Runtime, do not pass a local `lambda` to `watch.wait`; keep `watch.iter`/`watch.start`
generators and callbacks local. For more reusable versions see `references/function-cookbook.md`.

## First contact: discover patterns, then write a page analyzer

### Unfamiliar software: search for a tutorial first

When the app or website is unfamiliar, spend a few minutes searching for official help or a recent
step-by-step tutorial before clicking through the UI. A tutorial often gives the intended menu path,
required account/plan, and known traps (login/cookie, free-plan limits, cleanup). Treat it as a
hypothesis and verify each step with UIA/OCR/screenshots because UI versions differ. Example: the
Octoparse help page for “Weibo hot search list collection” gives the target URL, the “Expand
selection → Select all similar groups” list-selection path and a login/cookie note; with those in
hand, exploration reduces to checking a few concrete states. Record useful links/steps in
`docs/apps/` for the next run.

For live discovery, keep one `Runtime` alive across probes. If IPython is available, launch it in the
interactive desktop session and inspect results after each small snippet; this avoids reloading the
OCR/YOLO models for every step and preserves objects for follow-up questions. IPython is optional:
when an Agent cannot keep a REPL open, use small Python scripts or the optional hot Runtime instead.
Close the Runtime when finished, and move successful probes into reusable scripts/functions rather
than leaving exploration only in a REPL.

```python
# in ipython, from the same interactive Windows desktop session
from autoit_flow import Runtime

af = Runtime()
shot = af.screen.shot()
print(af.ocr.read(shot["path"])["text"][:200])
# ... probe, inspect, repeat; close when done ...
af.close()
```

For an unfamiliar app/screen/dialog/state, do not jump from one screenshot to a coordinate:

1. **Sample before acting:** capture the baseline, trigger safe state changes (hover/focus/select) and
   collect 2–3 instances of each recurring element; note resolution/DPI/theme.
2. **Separate invariants from variables:** shape/icon/relative position/selected color vs text,
   hover, state, animation. Build the locator on the invariant part.
3. **Pick the general primitive first:** UIA/OCR for text/named controls; `layout` for typed
   buttons/inputs when UIA is sparse; color for state/solid regions; templates for stable icons.
4. **Generalize same-type elements:** use samples to find shared features/templates, or register a
   custom matcher (`af.template.register_matcher`). Keep per-state variants only when necessary.
5. **Validate before believing it:** test every positive sample and at least one look-alike negative;
   then act once and verify.
6. **Break path dependence:** ask whether the rule survives window moves, layout changes and different
   selections; record it in the helper docstring and re-observe.

After discovery, write a **page UI structure analyzer** in `automation/`: a function taking a fresh
capture and returning a plain dict of known elements, presence/state and coordinates, e.g.
`{"page": "home", "size": {...}, "elements": {"start": {"found": True, "score": 0.97, "bbox": {...},
"screenX": 620, "screenY": 760}, "settings": {"found": False}}}`. Callers branch on that dict; validate
the analyzer on positive and negative screenshots and use it as the `observe` step of a decision loop.

Templates live under `data_dir/templates/`. The library has no group object: use directories as groups
(`templates/<app>/<page>/<name>.png`), search only the current group, and pass a small `rect` when one
region matters. Re-capture/test groups when resolution, theme or state changes.

## Writing reusable automation code

Use `autoit-flow` as a subproject:

```
<main_project>/<sub_project>/
├── README.md
├── release/
│   └── skill-<name>-<version>.zip   # generated skill zip
├── automation/           # importable helpers: common.py, <app>.py
├── scripts/              # task entry scripts composing helpers
├── templates/            # templates grouped by app/page/state
├── docs/
│   ├── apps/             # UI maps, locator rules, resolutions/DPI, pitfalls
│   └── scripts/          # how to run scripts, inputs and limits
└── tests/                # unit tests with synthetic images/fake Runtime
```

Point the runtime at it with `Runtime(data_dir=Path(__file__).resolve().parents[1])` so templates live
under `autoit-flow/templates/` (default `Runtime()` uses `%APPDATA%\autoit-flow/templates`). Put one
responsibility per function, accept `af: Runtime` first, use keyword-only semantic options, retry
locators with a deadline, raise `AfError` with hints, return structured evidence, compose rather than
copy-paste, verify side effects, avoid hidden globals, and document purpose/args/returns/exceptions/
side effects plus tested resolution/DPI. Examples: `examples/reusable_functions.py`,
`examples/action_template.py`, `references/function-cookbook.md`.

### Automation-project README and skill packaging

The subproject's `README.md` is both human documentation and the manifest used to package the
subproject as a distributable DSH skill. It must include `version` and start with YAML front matter:

```yaml
---
name: <kebab-case-name>
version: <version>
description: "<one-line description>"
entry: scripts/<entry>.py
---
```

Required sections, in this order: `Features`, `Environment and Dependencies`, `Script List`,
`Usage Example`, `Input and Output`, `Safety and Permissions`, `Limitations`; each must have
content. See [README.md](README.md) for the full standard, directory requirements and a copyable
template.

This skill ships two standard-library scripts. Run them with a subproject path (the script paths
are relative to this skill's base directory):

```powershell
python scripts/validate_skill.py <sub_project>
python scripts/build_skill.py <sub_project>
```

`validate_skill.py` checks the required directories, the README manifest and that the `entry`
script exists under `scripts/` inside the project. `build_skill.py` validates first, then writes
`<sub_project>/release/skill-<name>-<version>.zip`. The archive root contains a generated
`SKILL.md` (name/description front matter plus the README body), `README.md`, `automation/`,
`scripts/`, `templates/` and `docs/`; `tests/` and `release/` are not packaged.

### Passing data between functions

- `screen.shot()` returns `{path, x, y, width, height}`; `(x, y)` is the screen position of the image's
  top-left pixel. Pass `image=shot["path"]` and `origin={"x": shot["x"], "y": shot["y"]}` to locators.
- Capture targets: `rect` is absolute virtual-desktop coordinates; `window`/selector + `rect` is
  relative to the window's visible frame (clipped); `monitor=N` is one display. `window+monitor` and
  `rect+monitor` without a window raise `USAGE_ERROR`. `screen.shot`, `observe(with_screenshot=True)`
  and live `ocr`/`image`/`template`/`detect`/`layout` calls share these rules. With no
  `window`/`rect`/`monitor`, `screen.shot()` captures only the primary monitor; use `screen.info()`
  for every monitor's physical rect and keep DPI awareness consistent across processes.
- `image.*`, `ocr.*`, `layout.*` return **image-pixel** coordinates (`bbox`, `imageX/imageY`); pass
  `origin` to get `screenX/screenY`. `image.find`/`ocr.find`/`layout.find` return `x/y` aliases.
- Compose region → locator → action through return values:
  `shot = af.screen.shot(rect=...)` → `hit = af.ocr.find("OK", image=shot["path"], origin=...)` →
  `af.input.click(hit["screenX"], hit["screenY"])`. The same applies to `image.find`,
  `template.match`, `layout.find` (prefer `input.click(element=hit)`/`element_id=...`) and
  `observe(...)["elements"]`. Pass OCR `boxes[]`/sampled colors to pure helpers; never recompute.
- `windows.activate(...)` already handles the foreground-lock fallback and returns `{hwnd, active, window}`
  with the refreshed record. Use it (or `window=` on input calls) instead of adding a custom
  AttachThreadInput/SetForegroundWindow wrapper.
- `input.scroll(direction="down", steps=1, x=None, y=None, ...)` scrolls one wheel notch per step
  (`up`/`down`/`left`/`right`); `x`/`y` move the pointer first. It returns the signed `delta`,
  `horizontal`, and pointer position. Verify the new UI state; scrolling does not guarantee a target.
- To sanity-check coordinates, call `af.input.move(x, y)` and compare with `af.cursor.position()`
  (within about 1 px). Full-screen screenshot pixels are directly usable; for window/region captures
  add `shot["x"]`/`shot["y"]` or use `screenX/screenY`. `shot["dpi"]` shows the display scale. Do not
  calibrate with raw `ctypes` `GetCursorPos` from a DPI-unaware Python process.

## Custom vision callbacks

For algorithms the built-ins lack, register `af.template.register_matcher(name, fn)` or
`af.watch.register_observer(name, fn)`. AutoIt Flow handles capture, scheduling, validation and
coordinate mapping; callbacks return image-pixel coordinates and may use OpenCV. Use
`af.watch.wait/iter/start("custom", observer="name", ...)`. See `references/opencv-callbacks.md` for
contracts, watch context, error handling and cv2 pitfalls.

## Decision loops and randomized tests

Separate observation, decision, action and verification. `examples/decision_loop.py` provides
`run_loop(observe, decide, execute, verify, max_steps=..., max_stuck=...)` returning per-step timing,
verification, status and errors; an Agent can replace the rule policy at `decide`. Verify every
action against a fresh observation. `examples/random_game_benchmark.py` (seeded, repeatable) records
completion rate, state-recognition accuracy, action success rate, latency and failures.

## Hot Runtime across scripts

When many short scripts would each reload OCR/YOLO models and lose the layout element-ID registry,
start one daemon once in the interactive desktop session and connect scripts to the same Runtime:

```powershell
python -m autoit_flow.remote_daemon --port 5555
```

```python
from autoit_flow.remote import connect

af = connect()           # localhost:5555, 120s per call; lazy: does not start the daemon
af.health()              # fails fast with REMOTE_UNAVAILABLE when no daemon is running

# Wait for the window/state; no guessed sleep.
win = af.wait.for_("window", process="your-app.exe", timeout_ms=30000)
shot = af.screen.shot(hwnd=win["hwnd"], output=r"C:\path\progress.png")
read = af.ocr.read(shot["path"])
print(read["text"][:500])
hit = af.ocr.find("Save", image=shot["path"],
                  origin={"x": shot["x"], "y": shot["y"]})
af.close()               # detaches only; daemon keeps running for other scripts
# af.shutdown()          # only when you really want to stop the shared Runtime
```

- Same namespaces and parameter semantics as a local `Runtime`; `AfError` codes/hints/details are
  preserved. `input.click(element_id=...)` works across clients because the element registry lives in
  the daemon. Calls are serialized on the server, so a long call (e.g. `watch.wait`) blocks other
  clients.
- `connect()` is lazy and never starts the daemon or contacts it until the first call. The example
  calls `af.health()` before any real work, so a missing daemon fails fast with `REMOTE_UNAVAILABLE`.
  A `time.sleep(25)` followed by `windows.list(...)`/`next(... by hwnd ...)` is the pattern this
  example replaces: the window may appear at a different time and `hwnd` is not stable.
- Window selectors (`process`/`title`) or the window returned by `wait.for_` survive recreation;
  a hard-coded `hwnd` works only while that same window object exists.
- Coordinates from `ocr.read`/`layout.analyze` on a screenshot are image pixels: pass
  `origin={"x": shot["x"], "y": shot["y"]}` (or use `ocr.find(..., image=..., origin=...)`) before
  clicking. `close()` detaches the client; only `shutdown()` stops the daemon.
- Callbacks, `watch.iter/start/system` generators/live handles, `template.register_matcher` and
  `watch.register_observer` cannot cross the RPC boundary: keep them in a local Runtime
  (`REMOTE_UNSUPPORTED` / `USAGE_ERROR`). `watch.wait` returning a dict works subject to timeout.
- **Integrity (Windows UIPI):** synthetic input only reaches windows whose integrity is not higher than
  the Runtime process. `input.click/move/scroll/key/type` preflight the target's integrity and raise
  `UIPI_BLOCKED` instead of silently succeeding when it is too low. Start the daemon from a normal
  Medium/High-integrity interactive desktop session; a shell forced to Low cannot drive Medium apps,
  and input there may be dropped without changing the UI. The same low-integrity context may leave
  `process` empty in `windows.list`; use title/class/pid then.
- The remote namespace proxy is dynamic (`dir()` is not useful); common remote-safe call shapes:
  `screen.shot(window=None, rect=None, monitor=None, output=None)`;
  `windows.list(visible_only=True)` / `windows.info(hwnd=...)`;
  `ocr.read(image=None, rect=None, scale=...)`; `ocr.find(text, image=None, origin=None, ...)`;
  `input.click(x=None, y=None, button="left", window=..., target=..., element=..., element_id=None)`;
  `input.scroll(direction="down", steps=1, x=None, y=None, window=...)`;
  `input.type(text, delay_ms=None, window=...)`; `input.key(keys, window=...)`;
  `input.set_text(text, window=..., control_id=None, control_class=None)`;
  `wait.for_(kind, timeout_ms=..., **selector)`;
  `watch.wait(kind, timeout_ms=..., **source_args)`; `observe(with_ocr=True, with_layout=True, ...)`.
- `remotefunc` is installed with the package. The daemon is opt-in and loopback-only with no
  authentication — use it only in a trusted local environment; run it in an interactive desktop
  session (not a headless service) so screenshot/input/UIA work.
- Do not mix a local `Runtime()` and a hot daemon against the same `AF_HOME` for GUI calls; use
  `connect()` for observations/input while the daemon owns the Runtime, and keep local Runtime only
  for callbacks/generators/local-only helpers (or use a separate data directory).

## Native Windows dialogs (#32770)

For a standard save/open/confirm dialog, wait for it as a window and prefer its native controls over
clicking file paths:

```python
def flatten_controls(nodes):
    for node in nodes:
        yield node
        yield from flatten_controls(node.get("children") or [])

dlg = af.wait.for_("window", title="Save As", timeout_ms=10000)
tree = af.windows.tree(window=dlg, depth=8, max_nodes=1000)
edits = [c for c in flatten_controls(tree["controls"])
         if c.get("class", "").lower() == "edit" and c.get("visible")]
if not edits:
    raise RuntimeError("no visible Edit control in the save dialog")
edit = edits[-1]                       # usually the filename field
af.input.set_text(path, window=dlg, control_id=edit["controlId"])
af.input.key("enter", window=dlg)      # then verify the dialog closed and the file exists
```

Many demo apps show a separate owned window titled `Webpack App` or a duplicate title; enumerate
`windows.list` and choose the new/dialog `hwnd` instead of only matching the title. If the dialog
does not expose useful child controls, use UIA on that dialog; if that also fails, fall back to a
short keyboard sequence (focus the field, `ctrl+a`, type the absolute path, `enter`) and verify the
result.

## Troubleshooting quick checks

- **Input reports success but the UI never changes:** check `UIPI_BLOCKED`/process integrity; start
  the daemon from a normal interactive session. A Low-integrity shell cannot drive Medium windows.
  `input.type/key` are preflighted for target integrity too; low-integrity `windows.list` may omit
  `process` names.
- **Activation keeps failing or the foreground hwnd is 0:** call `windows.activate(...)`, check the
  returned `window.active`, and look for modal dialogs or an invalid app state (corrupt settings or
  save files, an app still starting). The executor already tries WinActivate, an ALT unlock, and
  AttachThreadInput + BringWindowToTop/SetForegroundWindow/SetFocus; do not wrap it in a custom Win32
  activation helper. Bring the app forward manually or restart it if needed.
- **UIA is slow/empty on a Chromium/Electron app:** use a shallow probe first; treat
  `timedOut=True` as a signal to switch to screenshot + OCR/layout.
- **A click opened a menu/popup but the window screenshot is unchanged:** popups and owned menus are
  often separate HWNDs. Enumerate `windows.list` for a new/dialog `hwnd` and capture that window, or
  fall back to a full desktop/monitor screenshot and OCR; do not keep clicking the same coordinates.
- **OCR on a large window is slow or loses table structure:** pass `window`/`rect` and `scale`; use
  OCR `boxes[]`/line boxes grouped by `y` for row checks, or validate against the exported table file
  instead of flattened `text`.

## Safety

`process.start` / `process.kill` are L2 and require the target in `permissions.l2Allowlist`
(human-configured). Do **not** self-approve L2; on `NEEDS_APPROVAL`, ask the user to allow the
executable. Do not close/kill unrelated apps. Read-only observation, clicks, keys, OCR, layout and
image operations do not need approval.

More recipes: `references/function-cookbook.md`; custom callbacks: `references/opencv-callbacks.md`;
skill README/standard and packaging scripts: `README.md`, `scripts/`; full API: `docs/02-commands/README.md`.
