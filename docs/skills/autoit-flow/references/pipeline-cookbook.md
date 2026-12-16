# Pipeline cookbook (AutoIt Flow)

All examples assume `af` is on PATH and the daemon auto-starts. Coordinates are physical screen
pixels; screenshots are physical pixels. Run from PowerShell and convert output with
`| ConvertFrom-Json` if you need to inspect fields. Every command returns
`{ ok, data, meta }` or `{ ok:false, error, meta }`.

## 0. Observe first — never make coordinates the first choice

Build every locator from an observation model so the same flow survives resolution/DPI changes,
window moves and theme changes:

| Target | Preferred observation | Do not |
| --- | --- | --- |
| Standard window/control | `window list/info/tree`, `--process`/`--title`/`--class` selectors | copy `hwnd` / screen coordinates |
| Button, label, dialog text | `ocr.read` / `ocr.find` (`locate-text`, `region-text`) | guess the button center |
| Color swatch, highlight, region | `screen.shot --rect` → `image.color.find` (`locate-color`, `region-color`) | hardcode swatch coordinates |
| Icon, stylized/custom-drawn game UI | detector/template (when available) or agent screenshot vision | silently fall back to a fixed click point |

The locator step must output `screenX/screenY` (or `x/y`) at run time; the action step consumes
those outputs. Flow inputs should be semantic (`text`, `color`, `selector`, `rect`, `tolerance`,
`occurrence`). A literal `x`/`y` input is acceptable only in a tiny documented atom flow when no
observation can identify the target — never as the main path of a general app flow. Use
`retry`/`wait.for` around observation steps, and add `expect` for the postcondition.

## 1. Region → color → click (色域/取色)

Goal: click a specific colored swatch/region inside a selected screen rectangle.

```powershell
$shot = af screen shot --rect 220,400,420,360 -o C:\tmp\panel.png | ConvertFrom-Json
$shot.data            # { path, x, y, width, height }
$hit = af image color find $shot.data.path --color "#00aaff" --tolerance 14 --origin "$($shot.data.x),$($shot.data.y)" | ConvertFrom-Json
$hit.data             # { found, imageX, imageY, screenX, screenY, bbox, screenBbox, matchedComponent {...} }
af click --x $hit.data.screenX --y $hit.data.screenY
```

Notes:
- `--origin` is the shot's `x,y`; without it you only get image-relative coordinates. `x/y` are
  aliases of `screenX/screenY` when origin is given.
- Components are sorted by area descending; `--occurrence 2` picks the second-largest region.
- Tolerance is max per-channel difference (0–255). For anti-aliased edges use 12–30, for solid UI
  fills 4–12.
- Sample before matching: `af image color sample C:\tmp\panel.png --x 30 --y 30` (point),
  `--mode average --rect 0,0,120,40` (region average), `--mode dominant --rect ...` (most frequent
  color). `image.info <png>` returns dimensions.

## 2. Region → OCR text → click

Goal: click a button/label by its text.

```powershell
$shot = af screen shot --hwnd 123456 -o C:\tmp\window.png | ConvertFrom-Json
$hit = af ocr find --image $shot.data.path --text "开始游戏" --origin "$($shot.data.x),$($shot.data.y)" --lang zh-Hans-CN | ConvertFrom-Json
if ($hit.data.found) { af click --x $hit.data.screenX --y $hit.data.screenY }
```

Notes:
- `ocr.read <png>` returns `lines[]` (text + words) and `boxes[]` (each line with bbox
  `{x,y,width,height}` normalised `normalized`). Use boxes for relative offsets.
- OCR inserts spaces between Chinese characters; matching strips whitespace, so `"开始游戏"` finds
  `"开 始 游 戏"`. Use `--regex` for patterns (matched against whitespace-stripped line text) and
  `--occurrence N` for repeated labels.
- `--lang` defaults to the Windows profile OCR language(s); pass `zh-Hans-CN` or `en-US` when
  known. OCR is weaker on stylised/game fonts — fall back to screenshots + color/geometry or your
  own vision.
- Both `ocr.read` and `ocr.find` accept a PNG path, or no path plus `--hwnd/--window/--rect` to
  capture live (their own screenshot's origin is used automatically).

## 3. Flow version of the above

`examples/flows/region-text/flow.yaml` (the shipped flow; `locate-text` is the full-screen variant):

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

```powershell
af flow validate examples/flows/region-text
af flow save examples/flows/region-text
af flow run region-text --input rect=0,0,2560,1600 --input text=开始 --dry-run
af flow run region-text --input rect=0,0,2560,1600 --input text=开始
# Then `click-text` (or `click-color`) reuses a locate atom via flow.call and clicks its output.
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
`{{ steps.locate.hit.screenX }}`. Avoid calling a flow from itself (cycle detection errors). Keep each atom flow's inputs
typed in its `manifest.json` (`string|number|boolean|json|path`).

## 5. Trace → draft flow → tested flow

1. Do the task manually with `af` commands, verifying each step with screenshots/OCR.
2. `af trace list --limit 10` → `af trace show <traceId>` shows every action and result.
3. Write `manifest.json` + `flow.yaml` (inputs for anything variable; coordinates via
   locate-* flows or screenshot origin mapping, not hard-coded when avoidable).
4. `af flow validate <dir>`, `af flow save <dir>`, `af flow run <id> --dry-run`, then a real run;
   verify outputs/screenshots; set `status: active`, add README with prerequisites/resolution.
5. Share: `af flow export <id> -o <id>.flowpack`; reuse on another machine with `af flow import`.

## 6. Safety & reliability

- L2 (`process.start`, `process.kill`) requires allowlist; `NEEDS_APPROVAL` means ask the human to
  add the target (e.g. `af config set permissions.l2Allowlist '["steam.exe"]'`).
- Re-check window state before input: `af window activate ...` and confirm with `window.info`.
- Prefer `wait.for` (window/process/file) and `retry` over fixed sleeps.
- After a flow run, inspect `failedStep`, `steps[].error` and `meta.traceId`; use `af trace show`
  for detail. `--dry-run` only validates/resolves templates and never touches the desktop.
- Keep screenshots under `C:\Users\Mango\workspace\project\autoit-flow\artifacts\...` (or your test
  output dir); use absolute paths in flows.
