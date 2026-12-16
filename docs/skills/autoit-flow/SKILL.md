---
name: autoit-flow
description: Drive and automate the Windows desktop from Python with the local AutoIt Flow library — observe windows/screenshots, click/type, capture and OCR text, sample/find colors, and write or reuse repeatable flows. Use when a task requires operating GUI apps (games, Photoshop, browsers, installers) or when you need to build/test/reuse a flow pipeline. There is no CLI; call autoit_flow.Runtime from Python.
---

# AutoIt Flow — Agent Playbook

AutoIt Flow is a **Python library** for Windows desktop automation. It exposes structured
primitives: window control, screenshots, mouse/keyboard, OCR, image color sampling/matching, and
reusable YAML flows. There is **no daemon and no CLI** — run Python that imports `autoit_flow`.
Use it when you must **operate a GUI**, not when you can call an API directly.

## How to run it

Use Python with the package installed (`pip install -e .` in the project root). A typical script:

```python
import json
from autoit_flow import Runtime

with Runtime() as af:
    result = af.windows.list(visible_only=True)
    print(json.dumps(result, ensure_ascii=False))
```

For multi-step work, write a `.py` script (or pass a `-c` snippet), run it with the system Python,
and print JSON so results stay inspectable. `Runtime` starts AutoIt on demand and closes it on exit.
All paths in flows and image/OCR calls should preferably be **absolute**; coordinates are
**physical screen pixels** (DPI-aware; screenshots are physical pixels).

## Core loop

1. **See**: `af.windows.list(visible_only=True)`, `af.screen.shot()`, `af.windows.tree(...)`,
   `af.ocr.read(path)`, `af.image.info(path)`.
2. **Decide**: locate the target with an **observation model first** — window/control tree, OCR text,
   color matching, or a detector/agent vision when available. Do **not** guess or hardcode screen
   coordinates as the default; coordinates are only a fallback for targets no observation can identify.
3. **Act**: activate the window when needed (`af.windows.activate(process="...")`), then
   `af.input.click(...)`, `af.input.key(...)`, `af.input.type(...)`, `af.input.drag(...)`,
   `af.input.set_text(...)`.
4. **Verify**: take a new screenshot / OCR / window list; never assume the action landed.
5. On error, catch `autoit_flow.AfError` and read `code`, `message`, `hint`, `details`.
   `af.last_trace_id` identifies the trace; `af.traces.show(id)` returns the recorded steps.

## Observation first, coordinates last (generalization rule)

Flows should keep working when the window moves, the resolution/DPI changes, the theme changes, or
the UI is on another machine. Get that by **identifying targets semantically and letting an
observation primitive produce the coordinates at run time**:

1. **Window/control observations** — use `windows.list/info/tree` and selectors (`process`, `title`,
   `class_name`, `hwnd`, `index`) for focus, waits and standard controls; never copy an `hwnd` or
   screen position from one run into a reusable flow.
2. **OCR / text** — `ocr.read` + `ocr.find` (or the `locate-text` / `region-text` flows) for buttons,
   labels, menus, dialogs. Prefer visible text (`"确定"`) over a pixel position.
3. **Color / region matching** — `image.sample` + `image.find` (or `locate-color` / `region-color`)
   for color swatches, selection highlights, progress bars, or solid UI regions. Use a capture
   `rect` to limit the search area and reduce false matches.
4. **Detectors / agent vision** — use template/YOLO detection when available (planned), and your
   own screenshot vision for icon-only, stylized or custom-drawn UI that OCR/color cannot separate.

Only fall back to literal coordinates when no observation can identify the target. When you must:
verify it visually with a fresh screenshot, prefer retry/wait, keep the coordinate in the smallest
possible atom flow as an input, derive it relative to a window/observation anchor when possible, and
document the tested resolution and DPI.

In reusable flows, inputs should be semantic (`text`, `color`, `selector`, `rect`, `tolerance`,
`occurrence`), not `x`/`y` copied from a previous run. Let an observation step produce
`screenX/screenY` and pass that to `input.click`/`input.drag`.

## Common API calls

```python
from autoit_flow import Runtime

with Runtime() as af:
    print(af.windows.list(visible_only=True))
    print(af.windows.info(process="notepad.exe"))       # selectors: hwnd | process | title | class_name | index
    af.windows.activate(process="Photoshop.exe")
    shot = af.screen.shot()                             # or rect={x,y,width,height} | monitor=N | window=...
    print(shot["path"], shot["x"], shot["y"], shot["width"], shot["height"])
    af.wait.for_(window={"process": "Photoshop.exe"}, timeout_ms=15000)
    af.input.click(500, 300, double=True)
    af.input.key("ctrl+s", process="notepad.exe")
    af.input.type("hello", process="notepad.exe")
    af.input.drag(from_={"x": 100, "y": 100}, to={"x": 400, "y": 300})
    af.image.sample(shot["path"], x=20, y=20)
    af.image.sample(shot["path"], mode="average", rect={"x": 0, "y": 0, "width": 100, "height": 50})
    af.image.find(shot["path"], "#ff8800", tolerance=12, origin={"x": shot["x"], "y": shot["y"]})
    af.ocr.read(shot["path"], lang="zh-Hans-CN")
    hit = af.ocr.find("开始", image=shot["path"], origin={"x": shot["x"], "y": shot["y"]})
    af.flows.list()
    af.flows.run("desktop-check")
```

See `af.action_names()` for the full backend action list. Data-returning methods use camelCase keys
matching the flow/template field names (for example `screenX`, `found`, `path`).

Safety: `process.start` / `process.kill` are L2 and require the target in
`permissions.l2Allowlist` (human-configured). Do **not** self-approve L2; if you get
`NEEDS_APPROVAL`, ask the user to allow the executable. Do not close/kill unrelated apps. Run
destructive flows with `dry_run=True` first. Read-only observation, clicks, keys, OCR and image
operations do not need approval.

## Pipeline thinking (compose primitives)

A pipeline passes **artifacts** from one primitive to the next. Observation results become
coordinates at run time — never hardcode them in reusable flows:

- `screen.shot()` returns `{ path, x, y, width, height }` where `(x,y)` is the screen position of
  the image's top-left pixel.
- `image.*` and `ocr.*` work in **image pixels**. Pass `origin={"x": shot["x"], "y": shot["y"]}`
  to also get **screen** coords for clicking: `image.find` returns `screenX/screenY` (alias `x/y`),
  `ocr.find` returns `screenX/screenY` (`x/y`).
- Examples of pipelines (all start from an observation, not a guessed click point):
  - **Region → color → click**: `shot = af.screen.shot(rect=...)` → `hit = af.image.find(shot["path"], "#...", origin=...)` → `af.input.click(hit["screenX"], hit["screenY"])`.
  - **Region → text → click**: `shot = af.screen.shot()` → `hit = af.ocr.find("确定", image=shot["path"], origin=...)` → click `hit["x"], hit["y"]`. This is "选区截图 + 文本".
  - **Color → assert → branch**: sample a pixel (`image.sample`) and compare `hex` to confirm a selection/highlight.
  - **OCR line → field extraction**: `ocr.read` gives `boxes[]` with per-line bbox; compute relative offsets or click the line center.
  - **Sub-flow reuse**: put locate/click atoms in a flow and call it from bigger flows with
    `flow.call` + inputs (e.g. `locate-text` called by many app flows).

Color matching details: `image.find` matches each channel within `tolerance` (0–255, default 12),
finds 4-connected components, sorts by area descending, and `occurrence=N` picks the N-th largest;
it returns `imageX/imageY`, `bbox`, `screenX/screenY`. OCR uses Windows OCR (`lang="zh-Hans-CN"` or
`"en-US"`; omit to use profile languages), matching strips whitespace that OCR inserts between CJK
characters, `regex=True` enables regex, `occurrence` picks the N-th match. Image/OCR methods accept
either an image path or a live selector/rect to capture; `ocr.read` results include `boxes`.

More recipes: see `references/pipeline-cookbook.md` in this skill folder.

## Writing flows

Use a flow when the sequence is repeatable, shareable, or worth replaying. For one-off work,
direct API calls are fine; convert successful traces into a flow with `af.flows.save(...)` after
inspecting `af.traces.recent()` / `af.traces.show(id)`.

A flow pack is a directory:

```
examples/flows/<id>/
  manifest.json    # schemaVersion 1, id, name, version, status: draft|active, inputs[], outputs[], tags[]
  flow.yaml        # steps: [...], outputs: {...}
  README.md        # optional
```

`manifest.json` inputs: `{ name, type: string|number|boolean|json|path, required?, default?, description? }`.
`flow.yaml` steps: `{ id, action, with, save?, when?, retry?: {attempts, delayMs}, onError?: fail|continue, expect? }`.
`action` is any registered action command (`window.*`, `input.*`, `screen.shot`, `image.*`,
`ocr.*`, `flow.call`, ...). Template references inside `with` (recursively): `{{ inputs.x }}`,
`{{ steps.<id>.<field> }}`. `save` maps an alias to a dot-path in the step's returned data; without
`save`, `steps.<id>.<field>` still works. `expect` asserts fields of the result. `when` can be a
boolean or a template that resolves truthy/falsy (e.g. `when: "{{ steps.find.found }}"`).
`flow.call` takes `with: { flowId: "<id>", inputs: { ... } }`.

**Build → validate → dry-run → save → run:**

```python
from autoit_flow import Runtime

with Runtime() as af:
    af.flows.validate("C:\\path\\to\\flow-pack-dir")      # schema/template/action checks
    af.flows.save("C:\\path\\to\\flow-pack-dir", force=True)
    af.flows.dry_run("my-flow", {"count": 3})             # resolve inputs/templates, no execution
    result = af.flows.run("my-flow", {"count": 3})        # execute; returns steps[] and outputs
    print(af.flows.list())
    print(af.flows.show("my-flow"))
    pack = af.flows.export("my-flow", "my-flow.flowpack")
    af.flows.import_pack(pack["path"], force=True)
```

Rules that keep flows reusable: kebab-case `id`; typed **semantic** inputs (`text`, `color`,
`selector`, `rect`, `tolerance`) with defaults instead of hard-coded coordinates; locate targets
with an observation step and pass its outputs to `input.*`; one responsibility per flow; compose
with `flow.call` rather than copy-paste; mark experimental flows `draft`, only `active` when tested.
Use `retry`/`wait.for` for transient UI waits and `expect` for postconditions. Avoid `sleep`
assumptions. If a coordinate fallback is unavoidable, isolate it in a tiny input-driven atom flow
and document resolution/DPI. Do not embed secrets in flows. A flow that starts/closes processes still
obeys the L2 allowlist.

Minimal pipeline flow:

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

From a real trace: use `af.traces.recent()` then `af.traces.show(id)` to collect the successful
sequence and saved data, turn it into a draft pack, validate/dry-run, then test and set
`status: active`. Store reusable app-specific flows under `examples/flows/` and import via
`af.flows.import_pack` or `af.flows.save`. Keep a short README in the pack with prerequisites,
inputs, and verified screen resolution.
