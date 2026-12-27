# AutoIt Flow

English | [Chinese](README.zh.md)

Let Agents and Python programs reliably operate the Windows desktop through **structured observation + controlled atomic actions + reusable Python code**.

AutoIt Flow is a **Python API library**. A `Runtime` owns configuration, the AutoIt executor, and traces. Reusable operations are ordinary Python functions/modules; pass data through parameters and return values.

**Terminology:** **AI** is the broader field of artificial intelligence; **LLM** is a language model; **Agent** is the system that observes, decides, and uses tools. These docs use "Agent" for the acting system, which may be LLM-backed.

## Documentation

The documentation entry point is [docs/README.md](docs/README.md):

- [01 Getting started](docs/01-getting-started/README.md): installation, first run, and a first reusable function
- [02 API and observation](docs/02-commands/README.md): Runtime Python API, window/input commands, color, OCR, semantic layout, YOLO observation primitives, and optional hot Runtime
- [03 Code and function reuse](docs/03-code-reuse/README.md): function conventions, module organization, data passing, and function composition
- [04 Agent usage](docs/04-agent/README.md): the Agent loop and how to use the skill
- [Agent skill](docs/skills/autoit-flow/SKILL.md): the complete playbook shipped with the project (including coding conventions)
- [Skill overview and packaging](docs/skills/autoit-flow/README.md): skill capabilities, the automation-project README standard, and the validation/skill-zip scripts
- [Function cookbook](docs/skills/autoit-flow/references/function-cookbook.md): OCR/color/YOLO detection/semantic layout/hot Runtime/region selection/function-reuse recipes
- [Example functions](examples/reusable_functions.py): copyable locator/click helpers
- [Action function template](examples/action_template.py): action template using `watch.wait` to wait for state instead of fixed sleeps
- [Implementation contracts](docs/reference/CONTRACTS.md): module interfaces and protocols (developer reference)

## Quick start

```powershell
python -m pip install -e .
```

```python
from autoit_flow import Runtime

with Runtime() as af:
    print(af.windows.list(visible_only=True))
    shot = af.screen.shot()
    print(shot["path"], shot["x"], shot["y"], shot["width"], shot["height"])
    found = af.ocr.find("Start", image=shot["path"],
                        origin={"x": shot["x"], "y": shot["y"]})
    if found["found"]:
        af.input.click(found["screenX"], found["screenY"])
```

Requirements: Windows 10/11 x64 (Windows only), Python 3.10–3.12 (`rapidocr-onnxruntime` requires Python <3.13).
AutoIt v3 is bundled in the release wheel and is used by default; to use another installation, override it with `AF_AUTOIT` or `config.autoItPath`.
Runtime data lives in `%APPDATA%\autoit-flow\` (override with `AF_HOME`).
The release wheel carries the Microsoft Visual C++ 2015-2022 x64 runtime DLLs (`vcruntime140` / `msvcp140` family). They are loaded from the package when `autoit_flow` is imported, so the target machine does not need a separate VC++ Redistributable installation; Windows 10/11 includes UCRT.
The standard wheel is tagged `py3-none-win_amd64` (Windows x64 only) and installs dependencies from PyPI. The project also builds
`dist/autoit_flow-<version>+offline-cp310-cp310-win_amd64.whl`, an **offline wheel** containing all third-party dependencies, RapidOCR models, YOLO11n weights, bundled AutoIt (including its Include UDFs), and the Agent skill; it works without network access:

```powershell
python -m pip install --no-index --no-deps dist\autoit_flow-<version>+offline-cp310-cp310-win_amd64.whl
```

The offline wheel requires Python 3.10 x64. To rebuild it (the model defaults to `artifacts\tmp\yolo11n.onnx`):

```powershell
python scripts\build_offline_wheel.py
```

A portable release is also available: it contains an embedded Python, dependencies, AutoIt, the YOLO model, and the Agent skill, and is ready after extraction. See `autoit-flow-portable-*-win64.zip` under `release/`.

## Current status

AutoIt Flow provides the Python Runtime API, the AutoIt executor (windows/screenshots/input/clipboard/processes/controls), permissions, and traces, plus read-only UIA queries, image color sampling, template matching, OCR, YOLO object detection, and ImgL-style semantic layout observation primitives
(`uia.query`, `image.*`, `template.*`, `ocr.*`, `detect.*`, `layout.*`).

- Template matching supports multi-scale FFT normalized cross-correlation, threshold/IoU NMS, `rect` search regions, and `origin` screen-coordinate mapping. Use `af.template.capture(...)` to crop and save a template from a screenshot, then locate it with `af.template.match(...)`.
- OCR uses the bundled RapidOCR model by default (PaddleOCR PP-OCRv4 ONNX, `rapidocr_onnxruntime`, Chinese and English). It supports crop regions, upscaling, grayscale, contrast, sharpening, and threshold preprocessing; returned coordinates always map back to the original image.
- The default detection model is YOLO11n (ONNX Runtime, 80 COCO classes). If the model is missing, the first `detect.find` downloads and verifies it into the `models/` data directory.
- `af.layout.analyze/find` combines RapidOCR with geometric heuristics to output windows/panels and `button`/`iconButton`/`input`/`label`/`text` elements with associated labels, element IDs, and screen coordinates (no new dependencies, no Tesseract). `observe(with_ocr=True, with_layout=True)` returns OCR and semantic elements from a single capture, and `input.click(element_id=...)`/`element=...` can click by element. Roles are heuristic results; verify before clicking.
- The optional hot Runtime starts on demand (`remotefunc` is installed with the package). Run `python -m autoit_flow.remote_daemon --port 5555` once in an interactive desktop session; other scripts can reuse the same Runtime through `from autoit_flow.remote import connect; af = connect()`, including loaded OCR/YOLO models, traces, AutoIt configuration, and the element-ID registry. This is useful when running many short scripts. See [02 API and observation](docs/02-commands/README.md).
- `af.watch` offers three monitoring modes: Python-side polling (OCR/color/template/detection/UIA/windows/processes/files), native WinEvent system events (window creation/destruction, foreground changes, minimize, and so on), and game-frame differences (periodic screenshots plus a pixel-change ratio). It supports change streams via `iter`, condition waits via `wait`, and background callbacks via `start`; see [02 API and observation](docs/02-commands/README.md#38-listening-with-watch).
- You can register custom vision callbacks per `Runtime`: `af.template.register_matcher(...)` extends template matching and `af.watch.register_observer(...)` works with `watch.wait/iter/start("custom", ...)` to extend frame monitoring. AutoIt Flow handles capture, scheduling, result validation, and screen-coordinate mapping; callbacks may use optional dependencies such as OpenCV. See [callback reference](docs/skills/autoit-flow/references/opencv-callbacks.md).
- `examples/decision_loop.py` provides a minimal observe → decide → act → verify loop and a Slay the Spire 2 menu example. `examples/random_game_benchmark.py` runs a reproducible randomized multi-round benchmark that records completion rate, state-recognition accuracy, action success rate, latency, and failure details.

Reusable operations live in Python functions under `automation/` (see `examples/reusable_functions.py` and the Agent skill). Web configuration, MCP integration, and open-vocabulary description detection are not implemented yet.
