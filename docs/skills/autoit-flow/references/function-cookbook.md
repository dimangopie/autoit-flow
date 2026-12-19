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
    hit = af.ocr.find("点击次数", image=shot["path"],
                      origin={"x": shot["x"], "y": shot["y"]})
    if hit["found"]:
        af.input.click(hit["screenX"], hit["screenY"])
```

Capture modes: `rect` is absolute virtual-desktop coordinates; `window={"process": ...},
rect={...}` is relative to the window's visible frame; `monitor=N` is a whole display. The same
options work with `observe(..., with_screenshot=True)` and live OCR/image/template/detect calls.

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

`classes` 使用 COCO 80 类名称（`af.detect.models()` 可查看标签与模型缓存状态）；省略表示全部类。
`conf`、`iou`、`maxResults` 可调；首次调用会自动下载 `yolo11n.onnx`（约 10.9 MB）。
通用 UI 按钮/文本不在 COCO 类中，优先用 OCR、颜色或控件树；这个模型适合画面中的物体目标和自定义绘制目标。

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
    click_text(af, "设置")
    hit = find_color(af, "#3498db", rect={"x": 800, "y": 450, "width": 500, "height": 300})
    click_hit(af, hit)
    found = find_text(af, "已保存", timeout_ms=5000)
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

1. Explore interactively with a small Python script and print JSON after each step.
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
                        where=lambda r: r["found"], timeout_ms=timeout_ms)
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

# Example: wait until "确定" is visible AND the OCR snapshot has been unchanged for 400 ms.
ev = wait_stable(af, "ocr", condition=lambda v: v["found"],
                 text="确定", window={"process": "YourApp.exe"}, stable_ms=400)
```

- Reset stability on any fingerprint change or condition becoming false; keep an overall timeout.
- For game/custom-drawn scenes, use `kind="frame"` and require `event["value"]["changeRatio"]`
  below `change_threshold` for several consecutive polls instead of OCR fingerprints.
- This is still observation-driven: do not replace the stability window with a guessed fixed
  `sleep`. There is no built-in `mode="stable"`; this helper is the reusable pattern.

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
