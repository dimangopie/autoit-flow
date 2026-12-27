# AutoIt Flow Portable Release Package __VERSION__ (Windows x64)

Extract it to any directory and use it immediately; no Python, AutoIt, VC++ runtime or OCR model
installation is required.

## Quick Start

1. Run `run.cmd example.py` (equivalent to `python\python.exe example.py`).
2. Write your own script:

   ```python
   from autoit_flow import Runtime

   with Runtime() as af:
       shot = af.screen.shot()
       print(af.ocr.read(image=shot["path"])["text"])
   ```

3. Run it with `run.cmd your_script.py`.

## Package Contents

- `python\`: embedded Python __PYVERSION__ x64 + the project and all dependencies
- `autoit\AutoIt3.exe` and `autoit\Include\`: the AutoIt v3 interpreter and standard UDF library
- `data\models\yolo11n.onnx`: bundled YOLO model
- `skill\autoit-flow\`: the Agent skill (`SKILL.md` and reference manuals)
- `docs\`, `README.md`, `README.zh.md`: complete offline documentation (English, with a Chinese root README)
- `examples\`: decision-loop, randomized-test and reusable-function examples
- `wheel\`: the Windows x64 wheel for this project

## Environment Conventions

On startup, `sitecustomize.py` automatically sets:

- `AF_HOME=%portable directory%\data`
- `AF_AUTOIT=%portable directory%\autoit\AutoIt3.exe`

If the same environment variables are already set externally, the external values are kept. Data,
templates, screenshots, logs and traces are all stored under `data\`; delete that directory to reset.

## Capabilities

- OCR: RapidOCR (PaddleOCR PP-OCRv4 Chinese/English models, bundled with the rapidocr package and
  available offline).
- Detection: YOLO11n by default, with the model bundled; other models are downloaded on demand to
  `data\models` on first use.
- UIA: calls IUIAutomation directly through AutoIt COM; no extra installation is needed.
- Screen/window/keyboard-mouse/process/window-query/template matching: ready to use out of the box.
- Semantic layout: `af.layout.analyze/find` (based on RapidOCR + geometric heuristics; no extra
  model needed).
- Hot Runtime: start once with `run.cmd -m autoit_flow.remote_daemon`, and other scripts share the
  same Runtime via `from autoit_flow.remote import connect`.

## Permissions

L2 actions such as `process.start` must be allowed in the configuration (see the Safety section of
`docs\skills\autoit-flow\SKILL.md` and the permissions section of
`docs\reference\CONTRACTS.md`; configure with `af.config.allow_l2(...)`).

## Troubleshooting

- If Windows blocks running after downloading from the network, right-click the archive -> Properties
  -> Unblock, then extract.
- The portable package supports Windows 10/11 x64 only; do not move it to a 32-bit system or ARM
  device.
- If antivirus software blocks AutoIt, add the extracted directory to the allowlist; AutoIt itself is
  the official AutoIt v3 interpreter (see `autoit\NOTICE.txt`).
- If the self-check fails, run `run.cmd example.py` or check `data\logs`.
