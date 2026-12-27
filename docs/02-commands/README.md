# 02 API and Observation

This chapter explains the Python Runtime's namespaces, observation primitives, and the function-argument style for "observe → coordinates → action".
All calls complete within the current Python process; execution is carried out through a temporary AutoIt child process.

## 1. Basic conventions

```python
from autoit_flow import Runtime, AfError, __version__

with Runtime() as af:
    result = af.windows.list(visible_only=True)
```

- Methods return `dict`/`list` data (on failure they raise `autoit_flow.AfError`, containing `code`, `message`, `hint`, and `details`).
- Terminology: when speaking to users and Agents, an **action** refers to a combination of one or more **commands**,
  usually corresponding to a reusable Python function (e.g. `click_text` = `find_text` + `input.click`);
  a **command** is a single low-level capability registered in the Runtime, and a **handler** is that command's Python implementation.
  `af.action_names()` returns the registered command names.
- Every action is written to the trace; `af.last_trace_id` holds the most recent trace id, and you can troubleshoot with
  `af.traces.recent()` and `af.traces.show(trace_id)`.
- Paths should use absolute paths; coordinates and screenshots are all in **physical screen pixels**.
- Common selector parameters: `hwnd`, `process`/`process_name`, `title`, `class_name`/`class_`, `index`.
  The full method list can be viewed via `af.action_names()`; for protocol details see [Implementation Contracts](../reference/CONTRACTS.md).

## 2. Common namespaces

| Namespace | Example | Description |
| --- | --- | --- |
| `windows` | `af.windows.list(visible_only=True)` / `af.windows.activate(process="notepad.exe")` | List, activate, move, and maximize windows; inspect control trees |
| `uia` | `af.uia.query(process="notepad.exe", view="control", max_depth=6)` | Read-only UI Automation control query |
| `screen` | `af.screen.shot()` / `af.screen.shot(rect={"x": 0, "y": 0, "width": 800, "height": 600})` | Full-screen or region screenshot |
| `input` | `af.input.click(500, 300)` / `af.input.scroll("down", 3)` / `af.input.key("ctrl+s")` / `af.input.type("hello")` | Mouse, mouse wheel, keyboard, text, drag, and continuous strokes |
| `process` | `af.process.start("steam.exe", args=["-applaunch", "1483870"])` | Requires L2 allowlist approval |
| `wait` | `af.wait.for_("window", process="notepad.exe", timeout_ms=10000)` | Wait for window/file/process state |
| `watch` | `af.watch.wait("ocr", text="Start", where=lambda r: r["found"], window=...)` | Monitor changes, wait for conditions, system events, and background callbacks |
| `clipboard` | `af.clipboard.set("hello")` / `af.clipboard.get()` | Clipboard text |
| `ocr` | `af.ocr.read(path, scale="auto")` / `af.ocr.find("Start", image=path)` | OCR text reading and location (supports region selection/preprocessing) |
| `template` | `af.template.capture(...)` / `af.template.match("Button", image=path)` | Template capture, matching, and screen-coordinate mapping |
| `detect` | `af.detect.find(classes="person")` / `af.detect.models()` | YOLO object detection (downloads the model automatically on first call) |
| `layout` | `af.layout.analyze(path)` / `af.layout.find("Save", type="button", scene=scene)` | ImgL-style semantic layout: windows, button/input/label/text elements, associated labels, and element IDs |
| `remote` | `from autoit_flow.remote import connect; af = connect()` | Optional hot Runtime client (requires starting `python -m autoit_flow.remote_daemon` first) |
| `traces` | `af.traces.recent()` / `af.traces.show("...")` | View execution history |
| `config` | `af.config.get()` / `af.config.set({"defaultTimeoutMs": 5000})` | View/modify configuration and permissions |

## 3. Observation primitives

### 3.1 Images and colors

```python
with Runtime() as af:
    shot = af.screen.shot()
    af.image.info(shot["path"])
    af.image.sample(shot["path"], x=20, y=20)
    af.image.sample(shot["path"], mode="average", rect={"x": 0, "y": 0, "width": 100, "height": 50})
    af.image.sample(shot["path"], mode="dominant", rect={"x": 0, "y": 0, "width": 100, "height": 50})
    hit = af.image.find(shot["path"], "#ff8800", tolerance=12,
                        origin={"x": shot["x"], "y": shot["y"]})
    if hit["found"]:
        af.input.click(hit["x"], hit["y"])
```

- `sample` supports `point` (default), `center`, `average`, and `dominant`.
- `find` matches by per-channel difference `tolerance` (0–255, default 12), finds 4-connected regions, and sorts them by area descending;
  `occurrence=N` selects the Nth-largest region.
- When the screenshot origin is supplied, it returns `screenX/screenY` (also as `x/y`); without it, only image coordinates are returned.
- If not found, `found=false` and the coordinate fields are `None`; the caller decides what to do, and no crash occurs on a miss.

### 3.2 OCR text

```python
with Runtime() as af:
    shot = af.screen.shot()
    af.ocr.read(shot["path"])
    af.ocr.find("Start", image=shot["path"],
                origin={"x": shot["x"], "y": shot["y"]})
    af.ocr.find(pattern="Start|Continue", regex=True, image=shot["path"])

    # Small text/low contrast: crop the region, upscale, and preprocess
    read = af.ocr.read(shot["path"],
                       rect={"x": 800, "y": 400, "width": 600, "height": 400},
                       scale="auto", grayscale=True, contrast=1.3, sharpen=True)
    af.ocr.find("Confirm", image=shot["path"], scale=2)
```

- The default and only built-in OCR engine is RapidOCR (`rapidocr_onnxruntime`, installed with the package, using its built-in
  PP-OCRv4 Chinese/English ONNX model); `backend="rapidocr"` or omitting it uses this engine, and `backend="auto"` is equivalent to `rapidocr`.
- The `lang` parameter is currently ignored; the RapidOCR model handles Chinese and English automatically.
- Chinese OCR often inserts spaces between characters; matching automatically ignores whitespace; `occurrence=N` selects the Nth match.
- `rect` limits the recognition region; `scale` is a number or `"auto"` (small images are upscaled automatically, with the longest edge not exceeding 4096);
  `grayscale`, `contrast`, `sharpen`, and `threshold` are optional. Returned `lines[]`/`boxes[]` coordinates are always mapped back to the original image.
- `ocr.read` returns `lines[]`, `boxes[]`, `text`, `backend`, and `preprocess`; `preprocess` records the crop region,
  scale factor, and preprocessing switches actually used.
- Each item in `matches[]` returned by `ocr.find` contains `text` (the full line containing the match), `lineText`, `match` (the matched
  substring), and `bbox`; when `origin` is passed/inherited it also carries `screenX/screenY/screenBbox`. The top-level best-hit fields are unchanged.
- Stylized fonts, game filters, and icon scenes may not yield text in OCR; in that case fall back to templates, colors, visual inspection, or detection models.

### 3.3 Template matching

```python
with Runtime() as af:
    shot = af.screen.shot()
    # Crop from a screenshot or existing image and save the template to the data directory templates/
    af.template.capture(image=shot["path"], rect={"x": 280, "y": 92, "width": 470, "height": 120},
                        name="Confirm Button")
    af.template.list()
    hit = af.template.match("Confirm Button", image=shot["path"],
                            rect={"x": 200, "y": 60, "width": 800, "height": 300},
                            origin={"x": shot["x"], "y": shot["y"]},
                            threshold=0.82)
    if hit["found"]:
        af.input.click(hit["screenX"], hit["screenY"])
```

- `template.match(template, image=None, ...)` uses multi-scale FFT normalized cross-correlation matching, supporting `threshold`
  (0–1, default 0.8), `scales` (e.g. `[0.8, 1.0, 1.25]`), a `rect` search region, `origin` screen-coordinate mapping,
  `maxResults`, and `nmsIou`; it returns `found`, `count`, `matches[]`, and the best hit's `score`, `bbox`, and
  `imageX/imageY`; with `origin` it also returns `screenX/screenY`, `screenBbox`, and `x/y`.
- `template.capture(image=..., rect=..., name=...)` crops and saves a template from an existing image (if `image` is omitted, it creates one from the current window/
  screen screenshot); `template.import_template(image, name=...)` imports an existing image into the template directory;
  `template.list()` lists templates and their sizes.
- Templates suit targets that OCR handles unreliably, such as icons, fixed-style buttons, and game elements; narrowing `rect` to the area where the target can appear
  significantly speeds up matching and reduces false matches. Matching results should still be verified with a fresh screenshot or another observation primitive.
- For custom algorithms (e.g. OpenCV SIFT/mask matching), register a callback with `af.template.register_matcher(name, fn)`,
  then call `af.template.match(..., matcher=name, matcher_params={...})`; the callback receives context such as `imagePath`,
  `templatePath`, and `searchRect` and returns `matches` in whole-image pixel coordinates; `af` handles coordinate mapping and parameter validation.
  Exceptions and invalid returns are uniformly reported as `CALLBACK_ERROR`; see the API in the [SKILL callback reference](../skills/autoit-flow/references/opencv-callbacks.md).

### 3.4 UIA control query

```python
with Runtime() as af:
    result = af.uia.query(process="notepad.exe", view="control", max_depth=6,
                          max_nodes=500, timeout_ms=3000)
    # result: { hwnd, view, root, nodeCount, truncated, timedOut, maxDepth, maxNodes, elapsedMs }
    nodes = []
    def walk(node):
        nodes.append(node)
        for child in node.get("children") or []:
            walk(child)
    walk(result["root"])

    # You can also merge UIA results into an observation snapshot
    snap = af.observe(process="notepad.exe", with_uia=True)
    print(snap["uia"]["root"]["name"])
```

- `uia.query` is a read-only query; it does not move focus, click, or modify controls. Selector parameters are the same as the window methods (`hwnd`,
  `process`, `title`, `class_`, `index`, etc.), and on top of that it accepts `view` (`control`/`content`/`raw`, default
  `control`), `depth`, `maxNodes`, and `timeoutMs`.
- Returned tree nodes contain `name`, `controlType`/`controlTypeId`, `localizedControlType`, `automationId`,
  `className`, `x`/`y`/`width`/`height`, `enabled`, `offscreen`, `keyboardFocusable`,
  `hasKeyboardFocus`, `processId`, and `depth`, with `value` attached when present; child nodes are in `children[]`.
- Node limits, depth, and timeout all truncate traversal and set `truncated`/`timedOut`; `observe(with_uia=True)` also supports
  `uia_view`, `uia_depth`, `uia_max_nodes`, and `uia_timeout_ms`. Defaults can be set in
  `config.observe.uia` (`enabled`, `view`, `maxDepth`, `maxNodes`, `timeoutMs`).
- This is a cross-process read-only query with no cached-request optimization, and it provides no UIA actions (for clicking/setting values, still use
  `input.*` or `control.*`).
- Chromium/Electron windows (`Chrome_WidgetWin*`) often expose only a few UIA nodes and may hang; first probe shallowly with
  `depth=2`/a smaller `timeoutMs`, and switch to screenshot + OCR/layout when `timedOut=True`. For such windows,
  the executor's wait timeout cap is 8 seconds; on timeout it returns an empty result with `root=None`, `timedOut=True`, and a `hint`;
  timeouts for other window types still raise `TIMEOUT`.

### 3.5 YOLO object detection

```python
with Runtime() as af:
    shot = af.screen.shot()
    result = af.detect.find(
        shot["path"],
        classes=["person", "laptop"],   # omit or None means all COCO classes
        conf=0.25,
        origin={"x": shot["x"], "y": shot["y"]},
    )
    if result["found"]:
        best = result["detections"][0]
        af.input.click(best["screenX"], best["screenY"])

    # When no image is available, capture by window/region and detect directly
    af.detect.find(classes="cup", rect={"x": 0, "y": 0, "width": 800, "height": 600})
    print(af.detect.models())           # show model path, size, and whether cached
```

- `detect.find(image=None, *, classes=None, model=None, conf=None, iou=None, max_results=None, rect=None, origin=None, ...)`:
  uses `yolo11n` by default (YOLO11n ONNX, 80 COCO classes), running inference on `onnxruntime` CPU; `classes` accepts class names, class IDs,
  a comma-separated string, or a list; unknown class names raise `USAGE_ERROR`.
- On first use, if there is no model under `models/`, it downloads automatically from the model manifest URL to `<data directory>/models/yolo11n.onnx`,
  verifies SHA-256 and size, and then writes atomically; the first call waits for the download (about 10.9 MB, possibly long on slow networks), after which it hits the local cache.
  `model` can also take an existing local `.onnx` path (currently decoded with COCO labels).
- Returns `width`, `height`, `model`, `found`, `count`, and `detections[]`; each detection contains `classId`, `label`, `score`,
  `imageX/imageY`, and `bbox`. With `origin`, `screenX/screenY`, `screenBbox`, and `x/y` are also added, ready to pass directly to click/drag.
- `detect.all(...)` is equivalent to `detect.find(...)` without a `classes` restriction; `detect.models()` lists known models and local cache status
  without triggering a download. Default thresholds can be set in `config.detect` (`model`, `conf`, `iou`, `maxResults`).
- The default model is a general-purpose object detector, good at COCO objects (people, cars, cups, computers, etc.); for generic UI recognition of buttons/icons,
  still prefer the window/control tree, OCR, color matching, or the Agent's own view of screenshots. `af.observe(withDetect=True)` can merge detection results into the observation snapshot.
- When no target is detected, `found=false` and `detections=[]`, with no error raised; a model download failure raises `MODEL_DOWNLOAD_ERROR`, and an inference failure raises `DETECT_ERROR`.

### 3.6 Region screenshots and parameter passing

Three capture modes use the same set of parameter rules: `screen.shot`, `observe(with_screenshot=True)`, and the live-capturing `ocr.*`, `image.*`,
`template.capture/match`, `detect.find`, `layout.analyze/find`, and `watch.*` calls that capture live when `image` is omitted all reuse this logic:

```python
with Runtime() as af:
    # 1) rect: absolute-coordinate region on the virtual desktop (may be negative, supports multiple monitors)
    shot = af.screen.shot(rect={"x": 800, "y": 450, "width": 500, "height": 300})

    # 2) window + rect: rect is relative to the top-left of the target window's visible area; anything outside the window is cropped
    panel = af.screen.shot(window={"process": "notepad.exe"},
                           rect={"x": 0, "y": 0, "width": 400, "height": 200})

    # 3) monitor: a whole display
    full = af.screen.shot(monitor=2)

    # observe supports the same rect / monitor / window+rect and matches the screenshot results above
    snap = af.observe(rect={"x": 800, "y": 450, "width": 500, "height": 300},
                      with_screenshot=True)
    snap_win = af.observe(window={"title": "*Notepad*"},
                          rect={"x": 0, "y": 0, "width": 400, "height": 200},
                          with_screenshot=True)

    # For live capture, pass the region directly to the observation API without taking a manual screenshot first
    hit = af.ocr.find("OK", window={"process": "notepad.exe"},
                      rect={"x": 0, "y": 0, "width": 400, "height": 200})
```

- The `x/y` in return values is always the physical-pixel coordinate of the top-left corner of the capture result on the **virtual desktop**; in `rect` mode it is the passed
  `x/y`, and in `window + rect` mode it is the window's visible-area origin plus the relative offset.
- `window`/`selector` can be combined with `rect` but not with `monitor`; without a window, `rect` and
  `monitor` are mutually exclusive. Conflicting parameters raise `USAGE_ERROR` rather than silently ignoring one.
- When `observe` receives no `rect`/`monitor`, it keeps its original behavior: capture the full visible area of the current active window (or the specified window);
  when `rect` or `monitor` is passed, it captures by virtual desktop/display, while a window can still be specified for window observation items such as `with_uia`.
- Image coordinates and screen coordinates are still bridged via `origin={"x": shot["x"], "y": shot["y"]}`:

```python
with Runtime() as af:
    shot = af.screen.shot(rect={"x": 800, "y": 450, "width": 500, "height": 300})
    hit = af.image.find(shot["path"], "#3498db", tolerance=4,
                        origin={"x": shot["x"], "y": shot["y"]})
    if hit["found"]:
        af.input.click(hit["screenX"], hit["screenY"])
```

Wrapping these two pieces into reusable functions is all that is needed: a locator function returns the hit result (including `screenX/screenY`), and the caller passes it as an argument to a click function, for example the
`find_color` / `click_color`, `find_text` / `click_text`, and `find_detection` provided by `examples/reusable_functions.py`;
functions under `autoit-flow/automation/` should use semantic parameters and be composed through parameters and return values.

### 3.7 Drag, continuous strokes, mouse wheel, and multi-monitor coordinates

```python
with Runtime() as af:
    # Two-point drag: straight line; speed is in physical pixels/second
    af.input.drag(from_=(100, 100), to=(400, 300), speed=800)

    # One continuous stroke: interpolate along the polyline, pressing/releasing the mouse only once overall
    af.input.stroke(
        points=[(100, 100), (300, 100), (300, 250), (120, 250)],
        speed=400,
        steps=120,
    )

    # Mouse wheel: 3 notches down at a screen position; optionally activate a window first
    af.input.scroll("down", 3, x=1200, y=800, window={"process": "your-app.exe"})

    # Multiple monitors: use physical screen coordinates directly; secondary screens may be at negative y or to the right of the primary screen
    info = af.screen.info()
    print(info["monitors"])          # [{index, x, y, width, height, primary}, ...]
    shot = af.screen.shot(monitor=2) # returns that display's raw physical pixels and x/y
```

- `drag(from_, to, duration_ms=None, speed=None, steps=None, button="left", mods=None)`:
  two-point linear movement from the start to the end; without `duration_ms`/`speed`, the default is about 300 ms.
- `stroke(points, duration_ms=None, speed=None, steps=None, button="left", mods=None)`:
  `points` requires at least two points (`{x,y}`, `[x,y]`, or `"x,y"`); holds the mouse button and moves uniformly along the polyline without releasing it;
  on completion it returns `pointCount`, `durationMs`, `steps`, `button`, `start`, and `end`.
- `scroll(direction="down", steps=1, x=None, y=None, mods=None, window=None)`:
  `direction` is `up`, `down`, `left`, or `right`; `steps` is a positive integer number of wheel notches (one notch is 120 units).
  If `x`/`y` are given, the pointer moves there first; otherwise scrolling happens at the current pointer.
  A `window`/selector activates that window first, and `mods` (for example `"ctrl"` or `"shift"`) are held during the wheel events.
  The return value includes `direction`, `steps`, `delta` (total signed delta), `horizontal`, and the pointer `x`/`y`.
  Verify the resulting UI state; a wheel event is not guaranteed to have reached the intended scroll position.
- Both drawing methods support the speed parameter `speed` (physical pixels/second), converting travel time from the total path length;
  `speed` and `duration_ms` are mutually exclusive, and passing both raises `USAGE_ERROR`. `steps` is the number of interpolation steps (default about `duration_ms/8`,
  minimum 20, maximum 2000); higher `speed` means shorter duration. The actual `durationMs` in the return value is the movement interpolation duration and excludes
  the fixed overhead of pressing/releasing the mouse and waiting.
- Mouse coordinates always use physical screen pixels. A multi-monitor virtual desktop may have negative coordinates (e.g. a secondary screen origin of `(2560,-326)`);
  `input.*` already uses virtual-desktop absolute coordinates, `screen.shot(rect=...)` may return negative `x/y`, and color/text/template location results combined with
  `origin` also produce correct `screenX/screenY`. The `N` in `screen.shot(monitor=N)` comes from the `index` in
  `screen.info()["monitors"]` (1-based, primary screen first).

### 3.8 Listening with watch

`af.watch` listens within the Python process; it starts no additional service. It offers three approaches:

Time intervals are only a suggestion: prefer `watch.wait` / `watch.iter` to observe real state, and reduce guessing that the UI is ready with a fixed `sleep`;
`sleep` is still usable for scenarios that genuinely require a fixed delay, such as polling backoff or animation timing, and is not strictly forbidden.
You can directly use the action function templates in `examples/action_template.py` (`wait_text` / `click_text`).

| Approach | Usage | When to use |
| --- | --- | --- |
| Polling watch | `af.watch.wait/iter/start(kind, ...)` | Repeatedly observes windows, OCR, colors, templates, detections, UIA, processes, or files and compares with the previous snapshot |
| System events | `af.watch.system(...)` | Native WinEvent Hook monitoring window creation/destruction, foreground switches, focus, show/hide, minimize, etc.; fast response and no polling |
| Frame watch | `af.watch.*("frame", ...)` | Periodically captures a window/region and analyzes the pixel change ratio, suitable for custom-drawn UIs such as games |

All polling watches support `kind`: `window`, `process`, `file`, `ocr`, `color`, `template`, `detect`,
`frame`, and `uia`. Observation parameters share names with the corresponding APIs, e.g. `text`, `color`, `template`, `classes`, `image`,
`window`, `rect`, and `origin`; when `image`/`window` are omitted, it captures the full screen live.

```python
with Runtime() as af:
    # Wait for text to appear; on timeout raises TIMEOUT, which can be caught to retry or return failure
    hit = af.watch.wait("ocr", text="Start", window={"title": "*My Game*"},
                        where=lambda r: r["found"], timeout_ms=10000)

    # Color match/change (where filters snapshots satisfying the condition)
    red = af.watch.wait("color", color="#e74c3c", tolerance=8, window="...",
                        where=lambda r: r["found"], timeout_ms=5000)

    # Change stream: one event per fingerprint change, until timeout/max_events
    for event in af.watch.iter("ocr", text="Start", window="...",
                               interval_ms=200, max_events=3, timeout_ms=20000):
        print(event["changed"], event["value"]["found"])

    # Game frame: capture the window every 150ms; only emit events when the change ratio exceeds 2%
    for event in af.watch.iter("frame", window={"title": "*Slay the Spire 2*"},
                               interval_ms=150, change_threshold=0.02,
                               pixel_threshold=25, max_events=5):
        print(event["value"]["changeRatio"])

    # Background callback: runs on the watch thread; an exception is recorded in handle.error and stops the watch
    handle = af.watch.start(
        "template", template="Confirm Button", window="...", mode="match",
        where=lambda r: r["found"], interval_ms=250,
        callback=lambda event: print("find confirm", event["value"]["center"]),
    )
    try:
        handle.join(timeout_ms=30000)
        if handle.error:
            print("callback error", handle.error)
    finally:
        handle.stop()

    # Native system events: event names foreground/create/destroy/show/hide/focus/
    # namechange/movesize/locationchange/minimize/minimizeend
    with af.watch.system(events=["foreground", "create", "destroy"],
                         window_only=True) as sys_watch:
        for event in sys_watch.iter(timeout_ms=5000, max_events=5):
            print(event["event"], event["window"]["title"], event["window"]["pid"])
```

- `iter(kind, where=None, mode="change", interval_ms=200, timeout_ms=None, max_events=None,
  include_initial=False, fingerprint=None, errors="raise", **options)`: a generator. By default it emits
  an event only when the snapshot fingerprint changes; `mode="match"` emits only when `where` matches; `where` is a Python predicate that receives the snapshot/window info/frame difference,
  and returning true means a match. `include_initial=True` emits the first snapshot before waiting. `errors="skip"` ignores a single failed observation; by default it raises immediately.
- `wait(kind, where=None, mode="match", timeout_ms=None, **options)`: blocks until a match and returns the event object
  (same as `iter`; `event["value"]` is the snapshot at match time); on timeout raises `TIMEOUT`. Suitable for scripts that "wait until the button appears before continuing";
  prefer it over hand-written `sleep` polling.
- `start(kind, callback=None, **options)`: listens on a background thread and returns a `WatchHandle`; `stop()`/`close()` stops it,
  `join(timeout_ms)` waits, and `last_event`/`events`/`error` expose status. A callback exception is saved to `error`.
- The `event` structure is uniform: `kind`, `changed`, `matched`, `value`, `fingerprint`, `previous`, `at`, and `elapsedMs`;
  system events additionally have an `event` name and `window` info. For `watch.wait("window", where=lambda w: w.get("found"), ...)`
  the `value` is the window result; for `watch.wait("ocr", ...)` the `value` is the full OCR result (including `found`/`matches`).
- `mode="change"` does not apply the "match" predicate by default; any change (including `found` going from true to false) emits an event; pass
  `where` if filtering is needed. `frame` changes are controlled by `change_threshold` (0–1, default 0.01) and `pixel_threshold` (0–255, default 20),
  and runtime can also be limited via `timeout_ms` and `max_events`.
- `af.watch.system(...)` uses the native WinEvent Hook (`SetWinEventHook`), with a dedicated thread receiving and dispatching events;
  `window_only=True` filters out non-window/invisible events by default, and `include_children` controls child windows. System event listening is currently a
  Windows implementation; remember `stop()` or use `with` when ending it.
- Callbacks run on the watch thread; do not perform long blocking operations inside them. To chain follow-up actions, set an `Event`
  or put events into a queue in the callback, and have the main thread perform input actions.
- Custom frame observers: `af.watch.register_observer(name, fn)`, then use
  `af.watch.wait/iter/start("custom", observer=name, params={...}, window=...)`; each round first captures according to `image=`/
  `window=`/`rect=`/`monitor=`, and the callback reads `imagePath`/`params` from the context and returns a JSON-compatible dict.
  `mode="change"` triggers on fingerprint changes of the return value, and `mode="match"` triggers on `where(value)`; the default predicate checks, in order,
  `changed`, `found`, and truthiness.

### 3.9 Steady-state watch

Listening should not just wait for the "target to appear": loading animations, transitions, delayed dialogs, and list refreshes may make a condition briefly true while the UI is
not yet stable. A **steady-state watch** observes after the target condition is met and requires the target/frame to remain unchanged across consecutive samples for a
stable period (e.g. `stable_ms=500`) before considering it safe to act; any fingerprint change, target disappearance, or geometry change during this period
resets the timer, and a total timeout is always set. The difference from a fixed `sleep` is that the wait ends because a stable state was observed, not
because some amount of time was guessed.

Currently there is no built-in `mode="stable"`; you can implement it yourself with `watch.iter(mode="match", where=lambda _v: True)` reading each round's
`event["fingerprint"]`; for game frames you can also use the `changeRatio` of `kind="frame"` to check that multiple consecutive frames are
below a threshold. Example:

```python
import time

def wait_stable(af, kind, condition=None, stable_ms=500, timeout_ms=5000, **options):
    last_fp, stable_since = None, None
    for event in af.watch.iter(
        kind, mode="match", where=lambda _v: True,
        interval_ms=options.pop("interval_ms", 100),
        timeout_ms=timeout_ms, include_initial=True, **options,
    ):
        now = time.monotonic()
        ok = condition is None or condition(event["value"])
        if not ok or event["fingerprint"] != last_fp:
            last_fp, stable_since = event["fingerprint"], now
        elif (now - stable_since) * 1000 >= stable_ms:
            return event
    raise TimeoutError("UI did not reach a stable state")
```

When using it, set `condition` to the target predicate (e.g. `lambda v: v["found"]`) and verify the operation result with a fresh
screenshot after calling `wait_stable`.

SKILL.md's "steady-state watch" and `references/function-cookbook.md` also provide reference examples of 1-second loops based on pixel change ratio
or OCR text change ratio (both treat >10% as still changing by default; pick one for the target, do not run both loops at once),
as well as patterns for clicking immediately upon a match.

### 3.10 Semantic layout (ImgL-style, `af.layout`)

On top of RapidOCR, geometric heuristics reconstruct the screenshot into an ImgL (Image to Layout) style semantic layout: windows/panels,
typed elements (`button`/`iconButton`/`input`/`label`/`text`), element IDs, and screen coordinates. It reuses the existing
RapidOCR and Pillow/numpy, adds no dependencies, and requires no Tesseract, OpenCV, or separate vision model.

```python
with Runtime() as af:
    shot = af.screen.shot(window={"process": "octopus.exe"})
    scene = af.layout.analyze(shot["path"], origin={"x": shot["x"], "y": shot["y"]})
    hit = af.layout.find("Edit Task", type="button", scene=scene)
    if hit["found"]:
        af.input.click(element_id=hit["id"])   # or af.input.click(element=hit)

    # One screenshot yields both OCR and semantic elements; element IDs are registered and can be clicked by ID directly
    snap = af.observe(window={"process": "octopus.exe"},
                      with_ocr=True, with_layout=True)
    button = next(e for e in snap["elements"] if e["type"] == "button")
    af.input.click(element_id=button["id"])
```

- `layout.analyze(image=None, *, rect=None, window=None, monitor=None, origin=None,
  detect_buttons=True, detect_panels=True, detect_inputs=True, label_proximity_px=40)`:
  `image` takes a screenshot path; if omitted, it captures live following the unified capture rules (`rect`/`window`/`monitor`) and automatically uses the capture position as
  `origin`. It returns `{id, image, width, height, origin?, windows[], elements[], ocrBoxes[], metadata}`.
  `windows[]` contains `id`, `bbox`, `title`, `role`, `source`, and `elementIds`; `elements[]` is a flat element list.
  Each element contains `id`, `type`, `text`, `bbox` (image coordinates), `imageX/imageY`, `clickable`, `confidence`,
  `windowId`, and `source`, with `input` additionally carrying an associated `label`; with `origin`, `screenX/screenY/screenBbox` are attached, and
  `x/y` equals the screen coordinates (otherwise the image coordinates). Element IDs look like `<first 8 chars of traceId>:<type>-<index>`
  (e.g. `3f2a9c1b:button-2`) and are unique within a scene.
- `layout.find(text=None, *, type=None, scene=None, image=None, clickable=None, occurrence=1,
  regex=False, case_sensitive=False, min_confidence=None, within=None, max_results=None, ...)`:
  filters by text, role (`type` can be a single name or a list), clickability, confidence, and region; `scene=` reuses an existing analysis result,
  otherwise it re-analyzes (you can pass `image` or capture parameters). It returns `{found, occurrence, total, matches[], ...}`,
  and on a hit the top level also carries the best element's `id/type/text/label/bbox/imageX/imageY/(screenX/screenY/x/y)/confidence`.
  Text matching ignores whitespace and case by default; `within` is an image-coordinate region.
- Role detection is heuristic: rectangle border + uniform fill + text padding is classified as `input`/`button`, high-contrast color blocks as
  `iconButton`/`button`, and the remaining OCR lines as `label`/`text` by length and colon; rectangles without OCR text may be classified as
  `input`. Both false positives and false negatives can occur, so treat results as candidate locations and verify with a fresh screenshot, OCR, UIA, or template before acting.
  Windows/panels come from coarse color clustering; when there is no clear partition, it falls back to a single window covering the whole screenshot (you can pass `detect_panels=False`
  if needed to disable panel detection).
- `observe(with_layout=True)` writes the same scene into the snapshot's `layout` field and the element list into `elements`;
  `observe(with_ocr=True)` writes the `ocr.read` result into the `ocr` field; both share the same screenshot.
  Such snapshots carry a `snapshotId` (trace id). `input.click(element_id=<id>)` resolves and clicks the screen center of the most recently registered element;
  `input.click(element=<element dict>)` directly accepts the return item of `layout.find` or `elements[]`.
  If an element has no `screenX/screenY` (analyzed without `origin` and not captured live), it raises `USAGE_ERROR`; an unknown ID raises
  `TARGET_NOT_FOUND`. Element registration keeps the most recent ~2000 items, equivalent to the most recent several scenes.
- Performance: full-screen capture time is dominated by RapidOCR; geometry analysis adds only a few seconds (for large images, use `rect`/`window` to narrow the region).

### 3.11 Persistent hot Runtime (optional, remotefunc)

When running many short scripts, each new process reloads the OCR/YOLO models and loses the element ID registry. The optional hot Runtime starts a daemon once in the
interactive desktop session, holding a single `Runtime`; other scripts call the same Runtime through `autoit_flow.remote.connect()`. `remotefunc>=0.1.0,<0.2` is installed with the package as a runtime dependency; the hot Runtime itself starts on demand,
and the local `Runtime` remains the default.

```powershell
# Terminal 1: start in the interactive desktop session (keep it running)
python -m autoit_flow.remote_daemon --port 5555
```

```python
# Terminal 2 / any script process
from autoit_flow.remote import connect

af = connect()                      # defaults to localhost:5555, per-call timeout 120s
print(af.health())                  # status / runtimeVersion / dataDir / pid / port / startedAt
shot = af.screen.shot()
hit = af.ocr.find("Save", image=shot["path"], origin={"x": shot["x"], "y": shot["y"]})
af.input.click(hit["screenX"], hit["screenY"])
af.shutdown()                       # stops the daemon; af.close() only disconnects this client
```

- Entry point: `python -m autoit_flow.remote_daemon [--port N] [--data-dir PATH] [--autoit PATH]`; `--data-dir`
  defaults to following `AF_HOME`/`%APPDATA%\autoit-flow`. It must be started in an **interactive Windows session** that can access the desktop (it cannot run as a
  desktop-less service), otherwise screenshots/input/UIA are unavailable. The default port is 5555 and can be changed with `--port` or the environment variable `AF_REMOTE_PORT`;
  the client also reads `AF_REMOTE_HOST` and `AF_REMOTE_TIMEOUT`.
- Client: `connect(host=None, port=None, timeout=None)` returns a `RemoteRuntime` with the same namespaces as the local `Runtime`
  (`af.screen.*`, `af.ocr.*`, `af.layout.*`, `af.detect.*`, `af.input.*`, etc.), plus `observe`,
  `doctor`, `ping`, `call`, `action_names`, `skill_dir`, `last_trace_id`, `health()`, and `shutdown()`.
  `close()` and `with` exit only disconnect the client; they do not stop the shared Runtime.
- The server executes the real `Runtime` API methods, so parameter compatibility, `AfError`'s `code/message/hint/details`, screen coordinates, and
  the element ID registry match local behavior; `input.click(element_id=...)` can click, from another script, an element registered earlier by
  `observe(with_layout=True)`/`layout.analyze()`. The server locks calls and executes them serially to avoid multiple scripts
  manipulating the mouse/keyboard at once; long calls (e.g. `watch.wait`) block other clients until they finish.
- Timeout: `timeout` is the per-RPC timeout (default 120 seconds, adjustable with `connect(timeout=...)` or `AF_REMOTE_TIMEOUT`);
  a timeout only interrupts the client's wait, and the server-side call may still continue and hold the serial lock. Full-screen OCR/layout is relatively slow, so pass
  `rect`/`window` to narrow the region.
- Transport supports only JSON-serializable arguments and return values: `watch.iter`/`watch.start`/`watch.system` return generators or handles,
  and callback-accepting APIs such as `template.register_matcher`, `watch.register_observer`, and `callbacks.*` cannot be used across processes;
  they yield explicit `REMOTE_UNSUPPORTED`/`USAGE_ERROR`. Callbacks, generators, and handles remain in the local Runtime. Blocking calls that return a dict, such as `watch.wait`,
  work (mind the timeout).
- Dependencies and security: `remotefunc` (MIT, pure Python) is installed with the package and is also bundled in the offline wheel; if the dependency is stripped from the environment,
  the server reports `DEPENDENCY_ERROR` and suggests installing it. The `remotefunc` server listens only on loopback, but the protocol supports pickle
  fallback and has no authentication — use it only in a trusted local environment, and do not expose the port to untrusted networks.
- Integrity: `input.click/move/scroll/key/type` pre-checks the integrity of the target window and the Runtime, raising `UIPI_BLOCKED` when the target is higher;
  normal applications require the daemon to be started from a normal (Medium or higher) interactive desktop session. A shell forced down to Low by a sandbox or
  launcher cannot drive Medium windows, and starting the daemon in that shell does not solve it.

### 3.12 Window activation and coordinate calibration

- `af.windows.activate(...)` already handles the Windows foreground lock. The executor tries `WinActivate`,
  an ALT-key unlock, and `AttachThreadInput` + `BringWindowToTop`/`SetForegroundWindow`/`SetFocus`.
  A custom Win32 activation wrapper is not needed. The call returns `{hwnd, active, window}` with a refreshed
  window record whose `active` is the post-activation state. If the window still cannot be brought forward,
  it raises `EXECUTOR_ERROR` with the target and foreground hwnds in the message.
- `af.input.*` and `af.cursor.position()` use the DPI-aware AutoIt executor; coordinates are physical screen pixels.
  For a full-screen screenshot with origin `(0, 0)`, image pixels are screen pixels and can be passed directly
  to `input.*`. For a window/region/monitor screenshot, add `shot["x"]` and `shot["y"]` to image coordinates
  or use the `screenX/screenY` returned by locators. `shot["dpi"]` reports the display scale
  (for example `{"x": 144, "y": 144}` at 150%).

```python
target = (hit["screenX"], hit["screenY"])
af.input.move(*target)
pos = af.cursor.position()
assert abs(pos["x"] - target[0]) <= 1 and abs(pos["y"] - target[1]) <= 1
```

Use `af.cursor.position()` for this sanity check. A direct Win32 `GetCursorPos` or `MouseMove` call from a
DPI-unaware Python process via `ctypes` may use virtualized coordinates; use the AutoIt Flow APIs and
`screenX/screenY` results instead. If activation fails or reports a foreground hwnd of 0, check the target
application's state (modal dialogs, corrupt saved settings/options, or an app still starting) before retrying.

## 4. Observe first, coordinates as fallback

Do not hard-code coordinates from visual estimation or a previous screenshot. First have an observation primitive (window/control, OCR, semantic layout, color, template matching, YOLO detection)
produce `screenX/screenY` at run time, then pass it to click/drag. This way functions keep working when windows move or resolution/DPI changes;
only use coordinates as a fallback for targets that genuinely cannot be recognized by observation (e.g. a unique custom-drawn game button), and keep those coordinates confined to the smallest possible helper function.
Full specification: [Agent skill](../skills/autoit-flow/SKILL.md).

Next: [03 Code and Function Reuse](<../03-code-reuse/README.md>).
