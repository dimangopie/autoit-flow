# Function cookbook (AutoIt Flow)

All examples use the Python library: `pip install -e .`, then `from autoit_flow import Runtime`.
There is no flow engine: reuse comes from ordinary Python functions, and data moves between them
through **arguments and return values**.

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
    hit = af.ocr.find("点击次数", image=shot["path"], lang="zh-Hans-CN",
                      origin={"x": shot["x"], "y": shot["y"]})
    if hit["found"]:
        af.input.click(hit["screenX"], hit["screenY"])
```

## 3. Make them reusable functions

```python
import time
from autoit_flow import Runtime, AfError

def find_color(af: Runtime, color: str, *, rect=None, tolerance: int = 12,
               occurrence: int = 1, timeout_ms: int = 3000) -> dict:
    """Return the first matching connected region with screenX/screenY."""
    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        shot = af.screen.shot(rect=rect) if rect else af.screen.shot()
        hit = af.image.find(shot["path"], color, tolerance=tolerance,
                            occurrence=occurrence, origin={"x": shot["x"], "y": shot["y"]})
        if hit["found"]:
            return hit
        if time.monotonic() >= deadline:
            raise AfError("TARGET_NOT_FOUND", f'color "{color}" not found',
                          details={"rect": rect, "tolerance": tolerance})
        time.sleep(0.25)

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
that call these functions.

## 4. Pass data with function arguments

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

## 5. From exploration to tested code

1. Explore interactively with a small Python script and print JSON after each step.
2. Inspect `af.screen.shot()["path"]`, `af.traces.show(af.last_trace_id)`, `af.ocr.read(...)`,
   `af.image.sample(...)`; identify targets with OCR/color/selector.
3. Extract repeated patterns into typed functions under `automation/`; parameterize text, color,
   selector, rect, tolerance and occurrence instead of copying coordinates.
4. Unit-test pure transforms and locator behavior with synthetic PNGs or a fake Runtime.
5. Run the composed script on the real app; verify postconditions by observing again.
6. Record prerequisites, tested screen resolution/DPI and side effects in docstrings or a README.

## 6. Checklist

- No `af.flows`, no YAML/JSON flow packs, no `flow.run`.
- No hidden artifact chain; pass values as function arguments.
- No hard-coded coordinates unless isolated as a documented fallback.
- Retries use a deadline and observation, not fixed `sleep` for readiness.
- Every side-effecting helper returns evidence or verifies its result.
- Paths are absolute; screenshots/OCR results stay inspectable.
- L2 actions (`process.start/kill`) require user-approved allowlist entries.
