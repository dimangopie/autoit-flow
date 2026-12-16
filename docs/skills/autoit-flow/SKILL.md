---
name: autoit-flow
description: Drive and automate the Windows desktop with the local AutoIt Flow (`af`) CLI — observe windows/screenshots, click/type, capture and OCR text, sample/find colors, and write or reuse repeatable flows. Use when a task requires operating GUI apps (games, Photoshop, browsers, installers) or when you need to build/test/reuse a flow pipeline.
---

# AutoIt Flow (af) — Agent Playbook

AutoIt Flow is a local Windows automation daemon (`af`) that gives an AI agent structured,
JSON-only desktop primitives: window control, screenshots, mouse/keyboard, OCR, image color
sampling/matching, and reusable YAML flows. Use it when you must **operate a GUI**, not when
you can use a CLI/API directly.

## Core loop

Every `af` call prints exactly one JSON envelope: `{ ok, data | error, meta: { traceId, elapsedMs } }`.

1. **See**: `af window list`, `af screen shot -o <png>`, `af window tree <selector>`, `af ocr read <png>`, `af image info <png>`.
2. **Decide**: locate the target with an **observation model first** — window/control tree, OCR text,
   color matching, or a detector/agent vision when available. Do **not** guess or hardcode screen
   coordinates as the default; coordinates are only a fallback for targets no observation can identify.
3. **Act**: keep a window active (`af click ... --hwnd <h>` auto-activates for click/key/type when a
   selector is given), then `af click`, `af key`, `af type`, `af drag`, `af set-text`.
4. **Verify**: take a new screenshot / OCR / window list; never assume the action landed.
5. On error, read `error.code`, `error.message`, `error.hint`, `error.details`; `meta.traceId` lets you
   run `af trace show <traceId>` to inspect step results.

Start the daemon implicitly by running any command (`af daemon start` is optional). All paths in
flow files and image/OCR commands should be **absolute**; coordinates are **physical screen pixels**
(DPI-aware, usually 150% = 1.5x; screenshots are physical pixels).

## Observation first, coordinates last (generalization rule)

Flows should keep working when the window moves, the resolution/DPI changes, the theme changes, or
the UI is on another machine. The way to get that is to **identify targets semantically and let an
observation primitive produce the coordinates at run time**:

1. **Window/control observations** — use `window list/info/tree` and selectors (`--process`,
   `--title`, `--class`, `--hwnd`) for focus, waits and standard controls; never copy an `hwnd` or
   screen position from one run into a reusable flow.
2. **OCR / text** — `ocr.read` + `ocr.find` (or the `locate-text` / `region-text` flows) for buttons,
   labels, menus, dialogs. Prefer visible text (`text: "确定"`) over a pixel position.
3. **Color / region matching** — `image.color.sample` + `image.color.find` (or `locate-color` /
   `region-color`) for color swatches, selection highlights, progress bars, or solid UI regions.
   Use a region rect (`screen.shot --rect`) to limit the search area and reduce false matches.
4. **Detectors / agent vision** — use template/YOLO detection when available (planned; the skill's
   model-first rule applies as soon as such a command exists), and your own screenshot vision for
   icon-only, stylized or custom-drawn UI that OCR/color cannot separate.

Only fall back to literal coordinates when no observation can identify the target (for example a
unique visual game button or a one-off positioning click). When you must:

- Verify it visually with a fresh screenshot and prefer a retry/wait before clicking.
- Keep the coordinate in the smallest possible atom flow as an input, derive it relative to a
  window/observation anchor when possible, and document the tested resolution and DPI.
- Do not use coordinate-heavy flows as templates for new apps — rebuild the locator with OCR,
  color, selectors or detection first.

In a reusable flow, inputs should be semantic (`text`, `color`, `selector`, `rect`, `tolerance`,
`occurrence`), not `x`/`y` copied from a previous run. Let an observation step produce
`screenX/screenY` and pass that to `input.click`/`input.drag`. This is the difference between a
one-off script and a flow that generalizes.

## Common commands

```powershell
af window list --visible
af window info --process notepad.exe          # selector: --hwnd | --process | --title <regex> | --class | --index
af window activate --process Photoshop.exe
af screen shot -o C:\tmp\shot.png             # or --rect x,y,w,h | --monitor N | --hwnd <h>
af wait for window --process Photoshop.exe --timeout 15000
af click --x 500 --y 300 --double
af key "ctrl+s" --process notepad.exe
af type "hello" --process notepad.exe
af drag --from 100,100 --to 400,300
af image color sample C:\tmp\shot.png --x 20 --y 20
af image color sample C:\tmp\shot.png --mode average --rect 0,0,100,50
af image color find C:\tmp\shot.png --color "#ff8800" --tolerance 12 --origin 0,0
af ocr read C:\tmp\shot.png --lang zh-Hans-CN
af ocr find --image C:\tmp\shot.png --text "开始" --origin 0,0
af flow list
af flow run <id> --input key=value
```

Safety: `process.start` / `process.kill` are L2 and require the target in
`permissions.l2Allowlist` (human-configured). Do **not** self-approve L2; if you get
`NEEDS_APPROVAL`, ask the user to allow the executable. Do not close/kill unrelated apps. Run
destructive flows with `--dry-run` first. Read-only observation, clicks, keys, OCR and image
commands do not need approval.

## Pipeline thinking (compose primitives)

A pipeline passes **artifacts** from one primitive to the next. Observation results become
coordinates at run time — never hardcode them in reusable flows:

- `screen.shot` returns `{ path, x, y, width, height }` where `(x,y)` is the screen position of the
  image's top-left pixel.
- `image.*` and `ocr.*` work in **image pixels**. Pass `--origin` / `origin: {x,y}` (the shot's
  `x,y`) to also get **screen** coords for clicking: `image.color.find` returns `screenX/screenY`
  (alias `x/y`), `ocr.find` returns `screenX/screenY` (`x/y`).
- Examples of pipelines (all start from an observation, not a guessed click point):
  - **Region → color → click**: `screen shot --rect ...` → `image.color.find --color ... --origin <shot.x>,<shot.y>` → `click --x screenX --y screenY`. This is "选区截图 + 抽取/匹配颜色".
  - **Region → text → click**: `screen shot` → `ocr.find --text "确定" --origin <shot.x>,<shot.y>` → click `x/y`. This is "选区截图 + 文本".
  - **Color → assert → branch**: sample a pixel (`image.color.sample`) and compare its `hex`; use
    it to confirm a selection/highlight before next step.
  - **OCR line → field extraction**: `ocr.read` gives `boxes[]` with per-line bbox; compute relative
    offsets or click the line center.
  - **Sub-flow reuse**: put locate/click atoms in a flow and call it from bigger flows with
    `flow.call` + inputs (e.g. `locate-text` called by many app flows).

Color matching details: `image.color.find` matches each channel within `--tolerance` (0–255, default
12), finds 4-connected components, sorts by area descending, and `--occurrence N` picks the N-th
largest; it returns `imageX/imageY`, `bbox`, `screenX/screenY`. OCR: `ocr.read` uses Windows OCR
(language `--lang zh-Hans-CN` or `en-US`; omit to use profile languages), matching strips
whitespace that OCR inserts between CJK characters, `--regex` enables regex, `--occurrence` picks
the N-th match. All image/OCR commands accept either an image path or a live selector/rect to
capture, and `ocr` results include `boxes`.

Use a visual/agent screenshot or detector when OCR is weak (icons, custom-drawn UI, games), and use
`window tree` when the target is a standard Win32 control app. More recipes: see
`references/pipeline-cookbook.md` in this skill folder.

## Writing flows

Use a flow when the sequence is repeatable, shareable, or worth replaying. For one-off work,
direct commands are fine; convert successful traces with `af trace show <traceId>` into a flow.

A flow pack is a directory:

```
examples/flows/<id>/
  manifest.json    # schemaVersion 1, id, name, version, status: draft|active, inputs[], outputs[], tags[]
  flow.yaml        # steps: [...], outputs: {...}
  templates/       # optional image templates (future)
  README.md        # optional
```

`manifest.json` inputs: `{ name, type: string|number|boolean|json|path, required?, default?, description? }`.
`flow.yaml` steps: `{ id, action, with, save?, when?, retry?: {attempts, delayMs}, onError?: fail|continue, expect? }`.
`action` is any daemon command (`window.*`, `input.*`, `screen.shot`, `image.*`,
`ocr.*`, `flow.call`, ...). Template references inside `with` (recursively): `{{ inputs.x }}`,
`{{ steps.<id>.<field> }}`. `save` maps an alias to a dot-path in the step's `data`; without `save`,
`steps.<id>.<dataField>` still works. `expect` asserts fields of the result (mismatch fails the
step). `when` can be a boolean or a template that resolves truthy/falsy (e.g.
`when: "{{ steps.find.found }}"`). `flow.call` takes `with: { flowId: "<id>", inputs: { ... } }`.

**Build → validate → dry-run → save → run:**

```powershell
# 1. Write files under examples/flows/<id>/ (or any temp dir)
af flow validate C:\path\to\flow-pack-dir      # schema/template/action checks
af flow save C:\path\to\flow-pack-dir          # copies into data dir <AF_HOME>/flows/<id>/
af flow run <id> --input count=3 --dry-run     # resolve inputs/templates without executing
af flow run <id> --input count=3               # execute; returns steps[] and outputs
af flow list ; af flow show <id> ; af flow export <id> -o <id>.flowpack
af flow import <id>.flowpack
```

Rules that keep flows reusable: kebab-case `id`; typed **semantic** inputs (`text`, `color`,
`selector`, `rect`, `tolerance`) with defaults instead of hard-coded coordinates; locate targets
with an observation step and pass its outputs to `input.*`; one responsibility per flow; compose
with `flow.call` rather than copy-paste; mark experimental flows `draft`, only `active` when tested.
Use `retry` for transient UI waits (e.g. finding a window/text/detection) and `expect` for
postconditions. Avoid `sleep` assumptions — prefer `wait.for` or retry. If a coordinate fallback is
unavoidable, isolate it in a tiny input-driven atom flow and document resolution/DPI. Do not embed
secrets in flows. A flow that starts/closes processes still obeys the L2 allowlist.

Minimal pipeline flow (`examples/flows/vision-click` style):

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
      origin: { x: "{{ steps.shot.x }}", y: "{{ steps.shot.y }}" }
  - id: click
    action: input.click
    with:
      x: "{{ steps.find.x }}"
      y: "{{ steps.find.y }}"
    when: "{{ steps.find.found }}"
outputs:
  found: "{{ steps.find.found }}"
  point: "{{ steps.find.x }}"
```

From a real trace: use `af trace list` then `af trace show <traceId>` to collect the successful
command sequence and saved data, turn it into a draft pack, validate/dry-run, then test and set
`status: active`. Store reusable app-specific flows (`draw-guess-pig`, `photoshop-...`,
`browser-...`) under `examples/flows/` and import via `af flow import` or `af flow save`.
Keep a short README in the pack with prerequisites, inputs, and verified screen resolution.
