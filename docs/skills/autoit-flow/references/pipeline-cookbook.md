# Pipeline cookbook (AutoIt Flow)

All examples use the Python library: `pip install -e .`, then `from autoit_flow import Runtime`.
Coordinates are physical screen pixels; screenshots are physical pixels. Methods return plain
Python dicts/lists and raise `autoit_flow.AfError` on failure.

## 0. Observe first — never make coordinates the first choice

Build every locator from an observation model so the same flow survives resolution/DPI changes,
window moves and theme changes:

| Target | Preferred observation | Do not |
| --- | --- | --- |
| Standard window/control | `windows.list/info/tree`, `process`/`title`/`class_name` selectors | copy `hwnd` / screen coordinates |
| Button, label, dialog text | `ocr.read` / `ocr.find` (`locate-text`, `region-text`) | guess the button center |
| Color swatch, highlight, region | `screen.shot(rect=...)` → `image.find` (`locate-color`, `region-color`) | hardcode swatch coordinates |
| Icon, stylized/custom-drawn game UI | detector/template (when available) or agent screenshot vision | silently fall back to a fixed click point |

The locator step must output `screenX/screenY` (or `x/y`) at run time; the action step consumes
those outputs. Flow inputs should be semantic (`text`, `color`, `selector`, `rect`, `tolerance`,
`occurrence`). A literal `x`/`y` input is acceptable only in a tiny documented atom flow when no
observation can identify the target — never as the main path of a general app flow. Use
`retry`/`wait.for` around observation steps, and add `expect` for the postcondition.

## 1. Region → color → click (色域/取色)

Goal: click a specific colored swatch/region inside a selected screen rectangle.

```python
from autoit_flow import Runtime

with Runtime() as af:
    shot = af.screen.shot(rect={"x": 220, "y": 400, "width": 420, "height": 360})
    hit = af.image.find(shot["path"], "#00aaff", tolerance=14,
                        origin={"x": shot["x"], "y": shot["y"]})
    if hit["found"]:
        af.input.click(hit["screenX"], hit["screenY"])
```

Notes:
- `origin` is the shot's `x,y`; without it you only get image-relative coordinates. `x/y` are
  aliases of `screenX/screenY` when origin is given.
- Components are sorted by area descending; `occurrence=2` picks the second-largest region.
- Tolerance is max per-channel difference (0–255). For anti-aliased edges use 12–30, for solid UI
  fills 4–12.
- Sample before matching: `af.image.sample(path, x=30, y=30)` (point),
  `af.image.sample(path, mode="average", rect={...})` (region average),
  `af.image.sample(path, mode="dominant", rect={...})` (most frequent color).
  `af.image.info(path)` returns dimensions.

## 2. Region → OCR text → click

Goal: click a button/label by its text.

```python
from autoit_flow import Runtime

with Runtime() as af:
    shot = af.screen.shot(window={"process": "notepad.exe"})
    hit = af.ocr.find("开始游戏", image=shot["path"],
                      origin={"x": shot["x"], "y": shot["y"]}, lang="zh-Hans-CN")
    if hit["found"]:
        af.input.click(hit["screenX"], hit["screenY"])
```

Notes:
- `ocr.read(path)` returns `lines[]` (text + words) and `boxes[]` (each line with bbox
  `{x,y,width,height}` and normalized coordinates). Use boxes for relative offsets.
- OCR inserts spaces between Chinese characters; matching strips whitespace, so `"开始游戏"` finds
  `"开 始 游 戏"`. Use `regex=True` for patterns and `occurrence=N` for repeated labels.
- `lang` defaults to the Windows profile OCR language(s); pass `zh-Hans-CN` or `en-US` when
  known. OCR is weaker on stylised/game fonts — fall back to screenshots + color/geometry or your
  own vision.
- `ocr.read` and `ocr.find` accept a PNG path, or no path plus `window=...`/`rect=...` to capture
  live (the capture origin is applied automatically).

## 3. Flow version of the above

`examples/flows/region-text/flow.yaml` (`locate-text` is the full-screen variant):

```yaml
steps:
  - id: shot
    action: screen.shot
    with:
      rect: "{{ inputs.rect }}"
  - id: find
    action: ocr.find
    with:
      image: "{{ steps.shot.path }}"
      text: "{{ inputs.text }}"
      lang: "{{ inputs.lang }}"
      occurrence: "{{ inputs.occurrence }}"
      origin: { x: "{{ steps.shot.x }}", y: "{{ steps.shot.y }}" }
outputs:
  found: "{{ steps.find.found }}"
  x: "{{ steps.find.x }}"
  y: "{{ steps.find.y }}"
  screenX: "{{ steps.find.screenX }}"
  screenY: "{{ steps.find.screenY }}"
  shotPath: "{{ steps.shot.path }}"
```

Run:

```python
from autoit_flow import Runtime

with Runtime() as af:
    af.flows.validate("examples/flows/region-text")
    af.flows.save("examples/flows/region-text", force=True)
    print(af.flows.dry_run("region-text", {"rect": [0, 0, 2560, 1600], "text": "开始"}))
    print(af.flows.run("region-text", {"rect": [0, 0, 2560, 1600], "text": "开始"}))
```

For color instead of text, swap the `find` step for:

```yaml
  - id: find
    action: image.color.find
    with:
      image: "{{ steps.shot.path }}"
      color: "{{ inputs.color }}"
      tolerance: "{{ inputs.tolerance }}"
      origin: { x: "{{ steps.shot.x }}", y: "{{ steps.shot.y }}" }
```

## 4. Reuse via sub-flows (`flow.call`)

Create small atom flows (`locate-text`, `locate-color`, `focus-window`) and compose:

```yaml
  - id: locate
    action: flow.call
    with:
      flowId: locate-text
      inputs:
        text: "{{ inputs.buttonText }}"
        rect: "{{ inputs.rect }}"
    save:
      hit: outputs
```

The `flow.call` step's data is `{ flowId, ok, steps, outputs?, durationMs }`. `save: { hit: outputs }`
stores the callee's outputs under `steps.locate.hit`; later steps read e.g.
`{{ steps.locate.hit.screenX }}`. Avoid calling a flow from itself (cycle detection errors). Keep each
atom flow's inputs typed in its `manifest.json` (`string|number|boolean|json|path`).

## 5. Trace → draft flow → tested flow

1. Do the task manually with Runtime API calls, verifying each step with screenshots/OCR.
2. `af.traces.recent()` → `af.traces.show(trace_id)` shows every action and result.
3. Write `manifest.json` + `flow.yaml` (inputs for anything variable; coordinates via
   locate-* flows or screenshot origin mapping, not hard-coded when avoidable).
4. `af.flows.validate(dir)`, `af.flows.save(dir, force=True)`, `af.flows.dry_run(id)`, then a real
   run; verify outputs/screenshots; set `status: active`, add README with prerequisites/resolution.
5. Share: `af.flows.export(id, id + ".flowpack")`; reuse on another machine with `af.flows.import_pack`.

## 6. Safety & reliability

- L2 (`process.start`, `process.kill`) requires allowlist; `NEEDS_APPROVAL` means ask the human to
  add the target (e.g. `af.config.allow_l2("steam.exe")`).
- Re-check window state before input: `af.windows.activate(...)` and confirm with `windows.info(...)`.
- Prefer `wait.for_(...)` (window/process/file) and `retry` over fixed sleeps.
- After a flow run, inspect step failures and `af.traces.show(...)` for detail. `dry_run=True` only
  validates/resolves templates and never touches the desktop.
- Keep screenshots under your test output dir; use absolute paths in flows.
