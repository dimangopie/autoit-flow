# 01 Getting Started

This chapter walks you through getting AutoIt Flow running on Windows with the Python API, and completing your first "see → act → verify again" operation.

## 1. Prepare the environment

- Windows 10/11
- Python 3.10–3.12 (Windows x64 only; the upper bound comes from the `rapidocr-onnxruntime` `<3.13` constraint)
AutoIt v3 is bundled in the release wheel and used by default, so no separate installation is needed; if you want to use the AutoIt installed on the system, specify it with
`AF_AUTOIT` or the config option `config.autoItPath` (priority: explicit config/environment variable > bundled > system-detected path).

## 2. Install

Run from the project root:

```powershell
python -m pip install -e .
```

The dependencies are Pillow, numpy, onnxruntime, and rapidocr-onnxruntime; the AutoIt scripts, the bundled AutoIt3.exe, the YOLO11n model, and the
Agent skill are installed together with the release wheel.
The RapidOCR PP-OCRv4 ONNX models are already included in the `rapidocr-onnxruntime` package, so no extra Windows OCR language pack download
and no separate build are required.
The wheel bundles the Microsoft Visual C++ 2015-2022 x64 runtime (vcruntime140/msvcp140 family DLLs);
when the library is imported, it loads them app-locally, so target machines do not need a preinstalled VC++ Redistributable.
The data directory defaults to `%APPDATA%\autoit-flow\` and can be overridden with the `AF_HOME` environment variable. It contains `config.json`,
`traces/`, `templates/`, `models/`, `screenshots/`, `logs/`.

### Offline wheel (no network environment)

`dist\autoit_flow-<version>+offline-cp310-cp310-win_amd64.whl` is a self-contained offline installer that includes:

- all third-party dependencies (Pillow, numpy, onnxruntime, rapidocr-onnxruntime and their transitive dependencies)
- the RapidOCR PP-OCRv4 ONNX models (provided with the dependency package)
- the YOLO11n model weights (`yolo11n.onnx`)
- the bundled AutoIt v3 (`AutoIt3.exe` and the `Include\` standard UDFs)
- the Agent skill (the contents of `docs/skills/autoit-flow/`, as package resources)
- the Microsoft Visual C++ runtime DLLs

Install on the target machine with Python 3.10 x64; no network is needed at any point:

```powershell
python -m pip install --no-index --no-deps dist\autoit_flow-<version>+offline-cp310-cp310-win_amd64.whl
```

After installation it is ready to use; the models, AutoIt, and runtime libraries are all provided with the package.
To rebuild, run:

```powershell
python scripts\build_offline_wheel.py
```

The script generates both a regular dependency wheel (`py3-none-win_amd64`) and an offline wheel (`cp310-cp310-win_amd64`);
the model is read from `artifacts\tmp\yolo11n.onnx` by default, and AutoIt is automatically detected at its local installation path.

### Portable release package (optional)

If Python/AutoIt/models are not preinstalled, extract `release/autoit-flow-portable-<version>-win64.zip` to any directory and
run scripts with the bundled `python\python.exe` (equivalent to `run.cmd your_script.py`). The package contains:

- embedded Python 3.10 x64 and all third-party dependencies
- `autoit\AutoIt3.exe` and the `autoit\Include\` standard UDF library
- `data\models\yolo11n.onnx`
- the `skill\autoit-flow\` Agent skill
- a `sitecustomize.py` that automatically sets `AF_HOME` to the portable directory and `AF_AUTOIT` to the bundled AutoIt at startup

See `PORTABLE-README.md` inside the archive for details.
To rebuild, install Python 3.10 x64 and AutoIt v3 on Windows, make sure
`artifacts\tmp\yolo11n.onnx` exists, then run:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_portable.ps1
```

The script packages the wheel, embedded Python, all dependencies, AutoIt (including Include), the YOLO model, documentation,
the skill, and examples into `release\autoit-flow-portable-<version>-win64.zip`.

## 3. First operation

```python
from autoit_flow import Runtime

with Runtime() as af:
    print(af.doctor()["healthy"])
    print(af.windows.list(visible_only=True))
    shot = af.screen.shot()
    print(shot["path"], shot["x"], shot["y"])
    print(af.image.info(shot["path"]))
    print(af.ocr.read(shot["path"]))
    print(af.detect.find(shot["path"], classes=["person", "laptop"],
                         origin={"x": shot["x"], "y": shot["y"]}))
```

- `Runtime()` creates the AutoIt executor on demand; exiting the `with` block shuts it down and leaves no background service.
- `windows.list(visible_only=True)` returns visible windows (title, process, position, size).
- `screen.shot()` returns the PNG path, its origin on screen (`x,y`), and `dpi`; all coordinates are physical pixels (typically 1.5x at 150% DPI).
  A full-screen capture has origin `(0,0)`, so image pixels can be passed directly to `input.*`; for a window/region capture, add `shot["x"]`/`shot["y"]` or use the locator's `screenX/screenY`. To check calibration, move to a target and compare with `af.cursor.position()`; raw Win32 `GetCursorPos` from a DPI-unaware Python process can be virtualized.
- `image.info` reads image dimensions; `ocr.read` recognizes Chinese and English text with the bundled RapidOCR model, and returns a normal result even when there is no text.
- `detect.find` performs object detection with local YOLO11n (ONNX Runtime, 80 COCO classes); on the first call, if there is no model under `models/`, it automatically downloads
  weights of about 10.9 MB and verifies them, then reuses the local cache. The default model is not good at recognizing generic UI buttons; prefer the control tree, OCR, and color for buttons/text.
- `layout.analyze(shot["path"], origin=...)` builds on RapidOCR to provide windows and `button`/`input`/`label`/`text`
  semantic elements, element IDs, and screen coordinates; it suits Electron/Chrome interfaces where UIA is sparse. Roles are heuristic candidates and must be re-checked before acting.

## 4. First action and function reuse

Do not hard-code coordinates from observation results; first let an observation primitive return screen coordinates, then perform the action:

```python
from autoit_flow import Runtime

with Runtime() as af:
    shot = af.screen.shot()
    hit = af.ocr.find("Start", image=shot["path"],
                      origin={"x": shot["x"], "y": shot["y"]})
    if hit["found"]:
        af.input.click(hit["screenX"], hit["screenY"])
```

`af.windows.activate(...)` handles the foreground-lock fallbacks and returns the refreshed window record; use it instead of adding a custom Win32 wrapper. `af.input.click(..., window=...)` and `af.input.scroll(..., window=...)` can activate as part of the action.

For repeated use, wrap "screenshot → locate → click" into functions: the locate function returns the hit result, and the caller passes it as an argument to the click function (see `examples/reusable_functions.py` for a complete example):

```python
from autoit_flow import Runtime
from examples.reusable_functions import click_text

with Runtime() as af:
    hit = click_text(af, "Start")
    print(hit["screenX"], hit["screenY"])
```

You can also execute atomic actions directly:

```python
with Runtime() as af:
    af.input.click(500, 300)
    af.input.key("ctrl+s")
    af.input.type("hello")
    af.input.drag(from_={"x": 100, "y": 100}, to={"x": 400, "y": 300})
```

After every operation, take a new screenshot/OCR to verify; do not assume the action took effect. `process.start`/`process.kill`
are high-risk L2 operations and require allow-listing the target program in `permissions.l2Allowlist` first, or calling
`af.config.allow_l2("notepad.exe")` (only when the user asks for it).

## 5. FAQ

- **ImportError: autoit_flow**: confirm that it was installed with `pip install -e .`, or add `src` to `PYTHONPATH`.
- **AutoIt not found**: check the AutoIt v3 installation path, or set `AF_AUTOIT` / `config.autoItPath`.
- **Clicks land in the wrong place**: check the screenshot origin and DPI; all coordinates are physical pixels, and a full-screen screenshot is usually `0,0,2560,1600`.
- **OCR cannot find game text**: OCR may still fail with decorative fonts/filters; fall back to color location, template matching, or vision (see chapters 02 and 04).
- **The first detection call is slow**: the first `detect.find` needs to download the model; use `af.detect.models()` to check the cache status, or pass an existing `.onnx` path manually.

Next: [02 API and Observation](<../02-commands/README.md>).
