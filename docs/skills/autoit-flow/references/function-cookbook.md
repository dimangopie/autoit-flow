# Function cookbook (AutoIt Flow)

All examples use the Python library: `pip install -e .`, then `from autoit_flow import Runtime`.
Reuse comes from ordinary Python functions, and data moves between them through **arguments and
return values**.

Build every locator from an observation model so it survives resolution/DPI changes, window moves
and theme changes. Function inputs should be semantic (`text`, `color`, `selector`, `rect`,
`tolerance`, `occurrence`); literal `x`/`y` inputs are only acceptable in a tiny documented helper
when no observation can identify the target.

## 1. Region screenshot → color find → click

```python
from autoit_flow import Runtime

with Runtime() as af:
    rect = {"x": 800, "y": 450, "width": 500, "height": 300}
    shot = af.screen.shot(rect=rect)
    hit = af.image.find(shot["path"], "#3498db", tolerance=4,
                        origin={"x": shot["x"], "y": shot["y"]})
    if hit["found"]:
        af.input.click(hit["screenX"], hit["screenY"])
    else:
        print("not found", shot["path"])
```

## 2. Region screenshot → OCR text → click

```python
from autoit_flow import Runtime

with Runtime() as af:
    rect = {"x": 111, "y": 300, "width": 600, "height": 700}
    shot = af.screen.shot(rect=rect)
    hit = af.ocr.find("Click count", image=shot["path"],
                      origin={"x": shot["x"], "y": shot["y"]})
    if hit["found"]:
        af.input.click(hit["screenX"], hit["screenY"])
```

Capture modes: `rect` is absolute virtual-desktop coordinates; `window={"process": ...},
rect={...}` is relative to the window's visible frame; `monitor=N` is a whole display. The same
options work with `observe(..., with_screenshot=True)` and live OCR/image/template/detect/layout calls.

## 3. Region screenshot → YOLO detection → click

```python
from autoit_flow import Runtime

with Runtime() as af:
    rect = {"x": 0, "y": 0, "width": 1280, "height": 720}
    shot = af.screen.shot(rect=rect)
    result = af.detect.find(
        shot["path"],
        classes=["person", "laptop", "cup"],
        conf=0.25,
        origin={"x": shot["x"], "y": shot["y"]},
    )
    if result["found"]:
        best = max(result["detections"], key=lambda item: item["score"])
        af.input.click(best["screenX"], best["screenY"])
    else:
        print("not found", shot["path"])
```

`classes` uses COCO 80-class names (`af.detect.models()` shows labels and model cache status);
omit it to include all classes. `conf`, `iou` and `maxResults` are adjustable; the first call
downloads `yolo11n.onnx` automatically (about 10.9 MB). Generic UI buttons/text are not COCO
classes, so prefer OCR, color or the control tree for them; this model is suited to object targets in
the scene and custom-drawn targets. When the UI is custom-drawn/Electron, UIA is sparse, and OCR
text lines make it hard to distinguish buttons from inputs, use the semantic layout recipe below.

## 4. Make them reusable functions

```python
from autoit_flow import Runtime, AfError

def find_color(af: Runtime, color: str, *, rect=None, tolerance: int = 12,
               occurrence: int = 1, timeout_ms: int = 3000) -> dict:
    """Return the first matching connected region with screenX/screenY."""
    capture = {"rect": rect} if rect else {}
    try:
        event = af.watch.wait(
            "color", color=color, tolerance=tolerance, occurrence=occurrence,
            where=lambda r: r["found"], timeout_ms=timeout_ms, **capture)
    except AfError as exc:
        if exc.code != "TIMEOUT":
            raise
        raise AfError("TARGET_NOT_FOUND", f'color "{color}" not found',
                      details={"rect": rect, "tolerance": tolerance}) from exc
    return event["value"]

def click_hit(af: Runtime, hit: dict) -> dict:
    """Click a hit produced by a locator function."""
    if not hit.get("found"):
        raise AfError("TARGET_NOT_FOUND", "hit has no usable coordinates")
    af.input.click(hit["screenX"], hit["screenY"])
    return hit

def click_color(af: Runtime, color: str, **kwargs) -> dict:
    return click_hit(af, find_color(af, color, **kwargs))
```

Copy `examples/reusable_functions.py` into your project as a starting module, then add app helpers
that call these functions. `examples/action_template.py` is a shorter action-oriented template.
Waiting by observation through `watch.wait` is recommended; a fixed `sleep` is not forbidden for
backoff or animation timing.

## 5. Pass data with function arguments

Store a locator's result in a variable and pass it to the next function as an argument:

```python
from autoit_flow import Runtime
from automation.common import click_hit, click_text, find_color, find_text

with Runtime() as af:
    af.windows.activate(process="YourApp.exe")
    click_text(af, "Settings")
    hit = find_color(af, "#3498db", rect={"x": 800, "y": 450, "width": 500, "height": 300})
    click_hit(af, hit)
    found = find_text(af, "Saved", timeout_ms=5000)
    assert found["found"]
```

Guidelines for composed code:

- One action per helper, semantic keyword inputs, locators return hits, actions accept hits or
  coordinates produced by locators.
- A locator never clicks; a click helper never verifies; a task script composes and verifies.
- Keep verification functions explicit (`verify_text`, `sample_color`, `wait_for_window`), so a
  failed postcondition raises with a clear error instead of silently continuing.
- Do not introduce an implicit artifact chain or runner: pass ordinary Python values directly.

## 6. From exploration to tested code

1. Explore interactively: use an IPython session or a small Python script in the interactive desktop
   session, keep one `Runtime` alive, and print or inspect JSON after each step. IPython is optional;
   if an Agent cannot keep a REPL open, use small scripts or the optional hot Runtime.
2. Inspect `af.screen.shot()["path"]`, `af.traces.show(af.last_trace_id)`, `af.ocr.read(...)`,
   `af.image.sample(...)`, `af.detect.find(...)`; identify targets with OCR/color/selector/detection.
3. Extract repeated patterns into typed functions under `autoit-flow/automation/`; keep templates
   in `autoit-flow/templates/`, scripts in `autoit-flow/scripts/`, and software/script docs in
   `autoit-flow/docs/`; parameterize text, color, selector, rect, tolerance and occurrence instead
   of copying coordinates.
4. Unit-test pure transforms and locator behavior with synthetic PNGs or a fake Runtime.
5. Run the composed script on the real app; verify postconditions by observing again.
6. Record prerequisites, tested screen resolution/DPI and side effects in docstrings or a README.

## 7. Wait and watch

```python
def wait_and_click(af, text, window=None, timeout_ms=10000):
    hit = af.watch.wait("ocr", text=text, window=window,
                        timeout_ms=timeout_ms)
    return af.input.click(hit["value"]["screenX"], hit["value"]["screenY"])

def watch_dialog_closed(af, title, timeout_ms=10000):
    for ev in af.watch.system(events=["destroy"], timeout_ms=timeout_ms):
        if ev["window"]["title"] == title:
            return ev
    raise TimeoutError(f"window did not close: {title}")
```

- Prefer `watch.wait(..., where=...)` over `sleep` + repeated observation for one-off readiness;
  keep `sleep` only for backoff, animation timing, or genuinely time-based waits (not mandatory).
- Use `watch.iter("frame", ..., change_threshold=0.02)` for games/custom-drawn UI; choose
  `change_threshold` relative to the scene's noise level.
- `watch.start(..., callback=...)` returns a handle; stop it in `finally` and check `handle.error`.
- System hooks are fast and event-driven for window lifecycle; polling watchers are the fallback for
  visual/text/control state. Chain watchers in a helper rather than expecting one watcher to watch
  multiple kinds at once.

### Steady-state watch (wait until the UI settles)

A matching condition can be true while a loading animation, transition or refresh is still
running. Wait for both the condition and a stable fingerprint for `stable_ms`:

```python
import time

def wait_stable(af, kind, condition=None, *, stable_ms=500, timeout_ms=5000,
                interval_ms=100, **options):
    last_fp, stable_since = None, None
    for event in af.watch.iter(kind, mode="match", where=lambda _v: True,
                               interval_ms=interval_ms, timeout_ms=timeout_ms,
                               include_initial=True, **options):
        now = time.monotonic()
        ok = condition is None or condition(event["value"])
        if not ok or event["fingerprint"] != last_fp:
            last_fp, stable_since = event["fingerprint"], now
        elif (now - stable_since) * 1000 >= stable_ms:
            return event
    raise TimeoutError("UI did not reach a stable state")

# Example: wait until "OK" is visible AND the OCR snapshot has been unchanged for 400 ms.
ev = wait_stable(af, "ocr", condition=lambda v: v["found"],
                 text="OK", window={"process": "YourApp.exe"}, stable_ms=400)
```

- Reset stability on any fingerprint change or condition becoming false; keep an overall timeout.
- For game/custom-drawn scenes, use `kind="frame"` and require `event["value"]["changeRatio"]`
  below `change_threshold` for several consecutive polls instead of OCR fingerprints.
- This is still observation-driven: do not replace the stability window with a guessed fixed
  `sleep`. There is no built-in `mode="stable"`; this helper is the reusable pattern.

### 1-second pixel / OCR text stability helpers

These are the reference loops for “still changing” thresholds. Use **one** of them—pixels or OCR,
not both in parallel (two loops mean redundant screenshots/OCR and worse latency).
`pixelChange > 10%` or `OCR text change > 10%` means the region is still moving; return only after
`stable_for` consecutive samples are at or below the threshold. Sampling itself is one screenshot per
second; the sleep is only the sample interval, not a guessed readiness delay.

```python
import difflib
import time
import numpy as np
from PIL import Image

def wait_region_pixels_settled(af, window, rect, *, timeout_ms=30000,
                               stable_for=2, max_change=0.10, pixel_delta=20):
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

def wait_region_text_settled(af, window, rect, *, timeout_ms=30000,
                             stable_for=2, max_change=0.10):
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
```

After the helper returns, locate and click from that same screenshot without another wait:

```python
shot, text, _ = wait_region_text_settled(
    af, {"hwnd": win["hwnd"]}, rect={"x": 700, "y": 80, "width": 1800, "height": 1300})
hit = af.ocr.find("Export Data", image=shot["path"],
                  origin={"x": shot["x"], "y": shot["y"]})
if hit["found"]:
    af.input.click(hit["screenX"], hit["screenY"])
```

For transient targets use `watch.wait("ocr", text=...)` and click its returned hit immediately;
under a remote Runtime omit `where`/local lambdas, and keep `watch.iter`/callbacks in a local Runtime.

## 8. Checklist

- No hidden state; pass values as function arguments.
- No hard-coded coordinates unless isolated as a documented fallback.
- Retries wait on observation (e.g. `watch.wait`) rather than a fixed `sleep` for readiness; time
  intervals are a recommendation to reduce, not a prohibition.
- Every side-effecting helper returns evidence or verifies its result.
- Paths are absolute; screenshots/OCR results stay inspectable.
- L2 actions (`process.start/kill`) require user-approved allowlist entries.

## 9. Custom OpenCV callbacks

For custom template matching or custom frame-based watches, register your own
callback (`af.template.register_matcher` / `af.watch.register_observer`) and
see [opencv-callbacks.md](opencv-callbacks.md) for the full callback contract.

## 10. Semantic layout (ImgL-style) → element → click

When UIA is sparse (Electron/Chrome UIs, games) and raw OCR lines do not tell you which text is a
button, input or label, let `af.layout` classify the screenshot with OCR + geometry and click by
element id:

```python
from autoit_flow import Runtime

with Runtime() as af:
    shot = af.screen.shot(window={"process": "your-app.exe"})
    scene = af.layout.analyze(shot["path"], origin={"x": shot["x"], "y": shot["y"]})
    hit = af.layout.find("Save", type="button", scene=scene)
    if hit["found"]:
        af.input.click(element_id=hit["id"])
    # one capture for OCR + layout, with element ids registered for clicking
    snap = af.observe(window={"process": "your-app.exe"}, with_ocr=True, with_layout=True)
    for element in snap["elements"]:
        if element["type"] == "input":
            print(element["label"], element["screenX"], element["screenY"])
```

- `layout.analyze(image=None, ...)` accepts the shared `rect`/`window`/`monitor` capture options;
  pass `origin` (or use a live capture) so elements carry `screenX/screenY`.
- Elements are typed candidates from heuristics: `button`, `iconButton`, `input`, `label`, `text`.
  Check `confidence`, `label` and a fresh screenshot/OCR/UIA before acting; expect some
  false positives/negatives on custom-drawn or complex UIs.
- `input.click(element=<element>)` and `input.click(element_id="<id>")` click the element center;
  the id form only resolves elements registered by `layout.analyze`/`observe(with_layout=True)`
  in the current Runtime (recent snapshots, bounded registry).

## 11. Hot Runtime across scripts (remotefunc)

When a workflow is split into many short scripts, start one daemon once in the interactive desktop
session and reuse its loaded models, trace history and element-id registry:

```powershell
python -m autoit_flow.remote_daemon --port 5555
```

```python
from autoit_flow.remote import connect

af = connect()                      # localhost:5555; timeout=120s per call by default
af.health()                         # lazy connect: fail fast if the daemon is not running
win = af.wait.for_("window", process="your-app.exe", timeout_ms=30000)
shot = af.screen.shot(hwnd=win["hwnd"])
scene = af.layout.analyze(shot["path"], origin={"x": shot["x"], "y": shot["y"]})
hit = af.layout.find("Save", type="button", scene=scene)
af.input.click(element_id=hit["id"])
# another script process can click the same id later; af.close() only detaches
```

- Same API as a local `Runtime`; `AfError` fields survive the round trip. `remotefunc` is installed
  with the package; the daemon is opt-in and must run in an interactive session.
- Calls are JSON-only and serialized on the server. Callbacks, generators and live watch handles
  cannot cross the boundary (keep them local); `watch.wait` returning a dict is fine.
- `af.shutdown()` stops the daemon; `af.close()`/`with` does not. Use a local `Runtime` when
  cross-script reuse is not needed.
- The example above uses `wait.for_`/`watch.wait` and semantic selectors; `health()` fails fast when the daemon is absent,
  and screenshot coordinates need `origin` before clicking.

## 12. Wheel scrolling and coordinate checks

```python
from autoit_flow import Runtime

with Runtime() as af:
    af.windows.activate(title="Your App")
    af.input.scroll("down", 3, x=1200, y=800)   # 3 wheel notches at that screen point
    af.input.move(1200, 800)
    print(af.cursor.position())                 # should report about (1200, 800)
```

- `input.scroll(direction, steps, x=None, y=None, mods=None, window=None)` supports `up`, `down`,
  `left`, and `right`; each step is 120 wheel units. Pass `window=` to activate a target first, or
  call `windows.activate(...)` separately. Verify the visible result: a wheel event does not prove a
  specific row or node was reached.
- Use `windows.activate(...)` instead of custom AttachThreadInput/SetForegroundWindow wrappers; it
  returns the refreshed window record and raises with a hint if the app cannot be brought forward.
- For window/region screenshots, add `shot["x"]`/`shot["y"]` to image coordinates or use locator
  `screenX/screenY`; a full-screen screenshot starts at `(0,0)`. Compare `input.move` with
  `cursor.position` for a quick calibration check. Do not use a raw `ctypes` `GetCursorPos` from a
  DPI-unaware Python process to calibrate.
