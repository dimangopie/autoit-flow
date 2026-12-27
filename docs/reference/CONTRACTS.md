# AutoIt Flow Implementation Contracts

AutoIt Flow is a public **Python API library** (`autoit_flow`).
The optional persistent hot Runtime starts on demand via `autoit_flow.remote_daemon` and `remotefunc`, and is not running by default.
This document records module boundaries, data conventions, and the AutoIt executor protocol for developers and test maintainers.

## 1. Directories and responsibilities

| Path | Responsibility |
| --- | --- |
| `src/autoit_flow/runtime.py` | `Runtime` object, namespace API, lifecycle, on-demand creation of the AutoIt executor, trace recording |
| `src/autoit_flow/handlers.py` | Action handler functions for window/process/input/screen/wait/UIA, and common observation entry points |
| `src/autoit_flow/image.py`, `ocr.py` | Image information/color picking/connected-component search, and the RapidOCR (PaddleOCR ONNX) adapter |
| `src/autoit_flow/detect.py` | YOLO11n ONNX model download/cache, preprocessing, inference, and NMS decoding |
| `src/autoit_flow/layout.py` | ImgL-style semantic layout: on top of RapidOCR, classifies windows and button/input/label/text elements using geometric heuristics such as borders/contrasting color blocks/uniformity, and generates element IDs |
| `src/autoit_flow/remote.py` | Optional hot Runtime client (HTTP/JSON RPC, `RemoteRuntime`/`connect`) |
| `src/autoit_flow/remote_service.py`, `remote_daemon.py` | Hot Runtime server side (HTTP server based on `remotefunc`'s `@shared`) and the `python -m autoit_flow.remote_daemon` entry point |
| `src/autoit_flow/selector.py`, `permissions.py` | Selector parsing, window matching, L2 permission allowlist |
| `src/autoit_flow/config.py`, `traces.py`, `errors.py` | Configuration, traces, `AfError` error model |
| `src/autoit_flow/executor.py`, `au3/**` | AutoIt executor client and `.au3` scripts distributed with the package |
| `src/autoit_flow/_vcrt.py`, `_vendor/msvcrt/**` | Preload the bundled VC++ x64 runtime DLLs on Windows (used by ONNX Runtime) to avoid depending on the system VC++ Redistributable |
| `tests/python/**` | Python unit/component tests (cases that do not rely on real AutoIt use a temporary data directory) |

## 2. Runtime and error conventions

- Entry point: `from autoit_flow import Runtime`. `Runtime(data_dir=..., autoit_path=..., config=...)`
  supports the `with` context; on exit it shuts down the executor and ends wait events.
- Public namespaces: `windows`, `process`, `screen`, `cursor`, `input`, `clipboard`, `wait`,
  `uia`, `image`, `ocr`, `detect`, `layout`, `config`, `traces` (alias `trace`), as well as
  `doctor()`, `observe(...)`, `ping()`, `call(action, args)`.
- All return values are JSON-serializable Python data with camelCase field names:
  `screen.shot` → `{ path, x, y, width, height, ... }`; `ocr.find` → `{ found, x, y, screenX,
  screenY, bbox, matches, ... }`; each entry in `ocr.find().matches[]` contains `text` (the whole line it is on), `lineText`,
  `match` (the matched substring), `bbox`, and, when an origin is present, also `screenX/screenY/screenBbox`; `image.find` →
  `{ found, imageX, imageY, screenX, screenY, bbox,
  matchedComponent, ... }`; `detect.find` → `{ width, height, model, found, count, detections[] }`.
  `layout.analyze` → `{ id, image, width, height, origin?, windows[], elements[], ocrBoxes[],
  metadata }`; each element contains `id`, `type` (`button`/`iconButton`/`input`/`label`/`text`), `text`,
  `bbox`, `imageX/imageY`, `clickable`, `confidence`, `windowId`, and `input` may carry `label`; when a screen origin is available,
  `screenX/screenY/screenBbox` are attached, and the `x/y` aliases prefer screen coordinates. `layout.find` → `{ found, occurrence,
  total, matches[], ... }` with the best element's fields. Element IDs are `<first 8 characters of traceId>:<type>-<index>`.
- `uia.query` → `{ hwnd, view, root, nodeCount, truncated, timedOut, maxDepth, maxNodes, elapsedMs }`;
  `root` is a read-only UIA node tree (`name`, `controlType`, `controlTypeId`, `localizedControlType`,
  `automationId`, `className`, `x`/`y`/`width`/`height`, `enabled`, `offscreen`, `keyboardFocusable`,
  `hasKeyboardFocus`, `processId`, `depth`, with `value` when available and child nodes in `children[]`).
  `observe(with_uia=True)` writes the same result into the snapshot's `uia` field.
  `observe(with_ocr=True)` writes the `ocr.read` result into the `ocr` field; `observe(with_layout=True)` writes the layout scene into the
  `layout` field and the element list into the `elements` field, and registers element IDs (the snapshot carries `snapshotId`). The latter two share one screenshot.
  `input.click(element=<element>)` or `input.click(element_id="<id>")` clicks at the element's `screenX/screenY`;
  an unregistered ID raises `TARGET_NOT_FOUND`, and an element missing screen coordinates raises `USAGE_ERROR`.
  `input.scroll` returns `{ direction, steps, delta, horizontal, x, y }`; `direction` is `up`/`down`/`left`/`right`
  and each step is one 120-unit wheel notch. `windows.activate` returns `{ hwnd, active, window }` after
  refreshing the window record; it includes the foreground-lock fallbacks and reports target/foreground hwnds
  in the error message when activation fails.
  Window records from `windows.list/info` contain `x/y/width/height/rect` and `pid/class/title/visible/active`;
  when `process` queries a higher-integrity window from a low-integrity process, the result may be empty and it should fall back to `title/class/pid/hwnd`.
- Errors are uniformly raised as `AfError(code, message, hint?, details?)`. Error codes: `USAGE_ERROR`,
  `TARGET_NOT_FOUND`, `TARGET_NOT_UNIQUE`, `TIMEOUT`, `NEEDS_APPROVAL`,
  `CONFIG_ERROR`, `EXECUTOR_ERROR`, `OBSERVE_UNAVAILABLE`, `MODEL_DOWNLOAD_ERROR`,
  `DETECT_ERROR`, `DEPENDENCY_ERROR`, `INTERNAL_ERROR`, `UIPI_BLOCKED`, `REMOTE_UNAVAILABLE`,
  `REMOTE_ERROR`, `REMOTE_UNSUPPORTED`.
- `input.click/move/scroll/key/type` pre-checks the integrity levels of the target window and the Runtime; if the target is higher, it raises
  `UIPI_BLOCKED` instead of silently failing to send. The hot Runtime
  daemon must be started in a normal (Medium or higher) interactive desktop session; processes downgraded to Low by a sandbox can only drive windows that are also Low.
- Screen coordinates and `cursor.position` are physical pixels from the DPI-aware AutoIt executor. Image pixels from a
  window/region screenshot need the screenshot origin (`shot["x"]`, `shot["y"]`); locator results expose screen coordinates.
  Use `input.move` followed by `cursor.position` for a calibration check; raw `GetCursorPos` from a DPI-unaware process can differ.
- Every action is written to `<data directory>/traces/`; `Runtime.last_trace_id` points to the most recent call,
  and `traces.recent(limit)` and `traces.show(trace_id)` read them.

## 3. Data directory

The data directory is determined by `AF_HOME`, defaulting to `%APPDATA%\autoit-flow`. It contains:

- `config.json`: user configuration (timeouts, AutoIt path, permission allowlist, etc.).
- `traces/`, `screenshots/`, `logs/`, `templates/`, `models/`: runtime artifacts and reserved directories;
  `models/` caches automatically downloaded YOLO ONNX weights (downloads first write a `.part` temporary file and atomically replace it after verification).

## 4. AutoIt executor protocol

- The Python client writes `request.json` (UTF-8, no BOM) under `<tmpDir>` and invokes
  `<autoit.exe> /ErrorStdOut <dispatch.au3> request.json`, waits for the process to exit, then reads `response.json`,
  all under timeout control (a timeout terminates the process and returns `TIMEOUT`).
- One call = one AutoIt child process (no persistent session). Request/response fields:
  `{ id, command, params }` → `{ id, ok, data?, error? }`.
- Encoding is uniformly UTF-8; logs must not be written to stdout; parameter validation failures return `USAGE_ERROR`, a missing target returns
  `TARGET_NOT_FOUND`, and execution failures return `EXECUTOR_ERROR`.
- Commands include: `ping`, `window.list/info/activate/close/show/move/tree`, `uia.query`, `screen.capture`,
  `cursor.position`, `input.click/scroll/move/drag/key/type`, `input.settext`, `clipboard.get/set`,
  `process.list/start/kill`, `wait.for`, `window.capture`, etc.; the corresponding client wrappers are in
  `handlers.py` and the `Runtime` namespaces.
- Python-side observation commands (which do not go through the AutoIt executor): `ocr.read/find`, `image.*`, `template.*`, `detect.*`,
  `layout.analyze/find`, `observe`, etc.
- UIA queries use the `IUIAutomation` COM interface directly (`ControlViewWalker`/`ContentViewWalker`/`RawViewWalker`),
  without cached requests; traversal is bounded by `depth`/`maxNodes`/`timeoutMs` and returns `truncated`/`timedOut` flags.
  For `Chrome_WidgetWin*` windows, the executor wait limit is 8 seconds; if the executor times out, `uia.query` returns
  an empty result with `root=None`, `nodeCount=0`, `truncated=true`, `timedOut=true`, plus `error`/`hint`,
  without raising `TIMEOUT`; timeouts for other windows still raise per the original protocol.

## 5. Optional hot Runtime (remotefunc)

- The optional modules `remote.py`/`remote_service.py`/`remote_daemon.py` provide the
  `python -m autoit_flow.remote_daemon [--port N] [--data-dir PATH] [--autoit PATH]` daemon, which holds one `Runtime`
  inside the process; it must run in an interactive desktop session. The server registers with `remotefunc`'s `@shared` and starts an HTTP server
  (loopback only), exposing only `autoit_flow.remote_service.rpc_invoke` externally.
- The client `autoit_flow.remote.connect(host=..., port=..., timeout=...)` uses the same HTTP/JSON protocol and sends
  `{function: "autoit_flow.remote_service.rpc_invoke", args: [namespace, method, args, kwargs], kwargs: {}}`,
  and the server returns `{ok: true, result}` or `{ok: false, error: {code, message?, hint?, details?}}`. The client's default per-call timeout
  is 120 seconds and is configurable; it does not depend on the `remotefunc` client (whose fixed 30-second timeout is insufficient). The `function` name stays
  consistent between `remote_service.RPC_FUNCTION` and the client constant.
- Client namespace methods are the same as the local `Runtime` (real API methods are executed by the server); `__runtime__` proxies Runtime-level methods and
  properties, and `__remote__` provides `health`/`shutdown`; `close()`/`with` only disconnect the client, while `shutdown()` stops the daemon.
  The server serializes calls with a lock; long calls block other clients.
- Only JSON-serializable arguments/return values are supported: callback arguments raise `USAGE_ERROR` when JSON serialization fails on the client; when a generator,
  `WatchHandle`, or another non-serializable result is returned, the server returns `REMOTE_UNSUPPORTED`.
- Transport failures return `REMOTE_UNAVAILABLE`, and client timeouts return `TIMEOUT`; when a dependency is missing, `serve()` raises
  `DEPENDENCY_ERROR`. `remotefunc` has no authentication and its protocol accepts a pickle fallback, so it should only be used in a trusted local environment and must not expose the port.

## 6. Permissions and security

- `process.start` / `process.kill` are L2: the target process name/executable path must be in
  `config.permissions.l2Allowlist`, otherwise `NEEDS_APPROVAL` is raised.
- `Runtime.config.allow_l2(*entries)` is the explicit authorization entry point; other `config.set(...)` calls validate configuration keys.

## 7. Code reuse conventions

- Repeated operations are written by users as Python functions/modules (recommended in the main project's fixed subproject directory
  `autoit-flow/automation/`, with templates, scripts, and documentation in `autoit-flow/templates/`,
  `autoit-flow/scripts/`, and `autoit-flow/docs/` respectively); the guidelines are in the
  [Agent skill](../skills/autoit-flow/SKILL.md) and `examples/reusable_functions.py`:
  single responsibility, `af: Runtime` first parameter, semantic parameters, timeout retries, structured returns, composition-based reuse.
- Functions pass data between one another only through arguments and return values.

## 8. Testing and build

- Install: `python -m pip install -e .` (`remotefunc` for the hot Runtime is already a regular dependency). Build and package data are managed by `pyproject.toml`
  (`au3/**/*.au3` and `resources/**/*` are shipped with the package).
- Tests: `$env:PYTHONPATH="src"; python -m unittest discover -s tests/python -v`.
  When `remotefunc` is not installed, tests that depend on the real `remotefunc` server are skipped automatically; client protocol tests do not depend on it.
- Real desktop verification must run in an interactive Windows session and must allow the test script to start/close the target application.
