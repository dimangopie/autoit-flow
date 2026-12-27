# 01 快速开始

本章带你在 Windows 上用 Python API 把 AutoIt Flow 跑起来，并完成第一次“看 → 动 → 再验证”的操作。

## 1. 准备环境

- Windows 10/11
- Python 3.10–3.12（仅支持 Windows x64；上限来自 `rapidocr-onnxruntime` 的 `<3.13` 限制）
AutoIt v3 已内置在发布 wheel 中并优先使用，无需另行安装；如需使用系统中的 AutoIt，可以用
`AF_AUTOIT` 或配置项 `config.autoItPath` 指定（优先级：显式配置/环境变量 > 内置 > 系统探测路径）。

## 2. 安装

在项目根目录执行：

```powershell
python -m pip install -e .
```

依赖为 Pillow、numpy、onnxruntime、rapidocr-onnxruntime；AutoIt 脚本、内置 AutoIt3.exe、YOLO11n 模型与
Agent skill 随发布 wheel 一起安装，
RapidOCR 的 PP-OCRv4 ONNX 模型已包含在 `rapidocr-onnxruntime` 包内，无需额外下载 Windows OCR 语言包，
无需单独构建。
wheel 已随包携带 Microsoft Visual C++ 2015-2022 x64 运行库（vcruntime140/msvcp140 系列 DLL），
导入库时自动以 app-local 方式加载，因此目标机器不需要预装 VC++ Redistributable。
数据目录默认是 `%APPDATA%\autoit-flow\`，可用环境变量 `AF_HOME` 覆盖。目录中包含 `config.json`、
`traces/`、`templates/`、`models/`、`screenshots/`、`logs/`。

### 离线 wheel（无网络环境）

`dist\autoit_flow-<version>+offline-cp310-cp310-win_amd64.whl` 是自包含的离线安装包，包含：

- 全部第三方依赖（Pillow、numpy、onnxruntime、rapidocr-onnxruntime 及其传递依赖）
- RapidOCR 的 PP-OCRv4 ONNX 模型（随依赖包提供）
- YOLO11n 模型权重（`yolo11n.onnx`）
- 内置 AutoIt v3（`AutoIt3.exe` 与 `Include\` 标准 UDF）
- Agent skill（`docs/skills/autoit-flow/` 的内容，作为包资源）
- Microsoft Visual C++ 运行库 DLL

在目标机器上使用 Python 3.10 x64 安装，全程不需要网络：

```powershell
python -m pip install --no-index --no-deps dist\autoit_flow-<version>+offline-cp310-cp310-win_amd64.whl
```

安装完成后可直接使用，不再需要首次运行下载模型，也不需要目标机器预装 AutoIt。
需要重新构建时运行：

```powershell
python scripts\build_offline_wheel.py
```

脚本会同时生成普通依赖 wheel（`py3-none-win_amd64`）和离线 wheel（`cp310-cp310-win_amd64`）；
模型默认读取 `artifacts\tmp\yolo11n.onnx`，AutoIt 默认自动探测本机安装路径。

### 便携发布包（可选）

没有预装 Python/AutoIt/模型时，可解压 `release/autoit-flow-portable-<version>-win64.zip` 到任意目录，
使用包内 `python\python.exe` 运行脚本（`run.cmd your_script.py` 等价）。包内已包含：

- 嵌入式 Python 3.10 x64 与全部第三方依赖
- `autoit\AutoIt3.exe` 与 `autoit\Include\` 标准 UDF 库
- `data\models\yolo11n.onnx`
- `skill\autoit-flow\` Agent skill
- 启动时自动设置 `AF_HOME` 到便携目录、`AF_AUTOIT` 到包内 AutoIt 的 `sitecustomize.py`

详情见压缩包内 `PORTABLE-README.md`。
需要重新构建时，在 Windows 上安装 Python 3.10 x64 与 AutoIt v3，确保
`artifacts\tmp\yolo11n.onnx` 存在后运行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_portable.ps1
```

脚本会把 wheel、嵌入式 Python、全部依赖、AutoIt（含 Include）、YOLO 模型、文档、
skill 和示例打包到 `release\autoit-flow-portable-<version>-win64.zip`。

## 3. 第一次操作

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

- `Runtime()` 按需创建 AutoIt 执行器；`with` 退出时自动关闭，不会留下后台服务。
- `windows.list(visible_only=True)` 返回可见窗口（标题、进程、位置、大小）。
- `screen.shot()` 返回 PNG 路径和截图在屏幕上的 origin（`x,y`），坐标均为物理像素（150% DPI 时通常是 1.5 倍）。
- `image.info` 读取图片尺寸；`ocr.read` 用内置 RapidOCR 模型识别中英文文字，没有文字也返回正常结果。
- `detect.find` 用本地 YOLO11n（ONNX Runtime，COCO 80 类）做目标检测；首次调用若 `models/` 下没有模型会自动下载约
  10.9 MB 的权重并校验，之后复用本地缓存。默认模型不擅长识别通用 UI 按钮，按钮/文本仍优先用控件树、OCR、颜色。
- `layout.analyze(shot["path"], origin=...)` 在 RapidOCR 之上给出窗口与 `button`/`input`/`label`/`text`
  语义元素、元素 ID 和屏幕坐标，适合 UIA 稀疏的 Electron/Chrome 界面；角色为启发式候选，操作前需复核。

## 4. 第一次动作与函数复用

观察结果不要手写成坐标，先让观察原语返回屏幕坐标，再执行动作：

```python
from autoit_flow import Runtime

with Runtime() as af:
    shot = af.screen.shot()
    hit = af.ocr.find("开始", image=shot["path"],
                      origin={"x": shot["x"], "y": shot["y"]})
    if hit["found"]:
        af.input.click(hit["screenX"], hit["screenY"])
```

重复使用时，把“截图 → 定位 → 点击”封装成函数：定位函数返回命中结果，调用方把它作为参数传给点击函数（完整示例见 `examples/reusable_functions.py`）：

```python
from autoit_flow import Runtime
from examples.reusable_functions import click_text

with Runtime() as af:
    hit = click_text(af, "开始")
    print(hit["screenX"], hit["screenY"])
```

也可以直接执行原子动作：

```python
with Runtime() as af:
    af.input.click(500, 300)
    af.input.key("ctrl+s")
    af.input.type("hello")
    af.input.drag(from_={"x": 100, "y": 100}, to={"x": 400, "y": 300})
```

每次操作后都要重新截图/OCR 验证，不要假设动作已经生效。`process.start`/`process.kill`
属于高风险 L2 操作，需要先在 `permissions.l2Allowlist` 中放行目标程序，或调用
`af.config.allow_l2("notepad.exe")`（仅在用户要求时）。

## 5. 常见问题

- **ImportError: autoit_flow**：确认用 `pip install -e .` 安装，或把 `src` 加入 `PYTHONPATH`。
- **找不到 AutoIt**：检查 AutoIt v3 安装路径，或设置 `AF_AUTOIT` / `config.autoItPath`。
- **点击位置偏了**：检查截图 origin 与 DPI；所有坐标都是物理像素，全屏截图通常是 `0,0,2560,1600`。
- **OCR 找不到游戏文字**：艺术字体/滤镜场景 OCR 仍可能失效，改用颜色定位、模板匹配或视觉兜底（见第 02、04 章）。
- **首次检测调用很慢**：首次 `detect.find` 需要下载模型；可用 `af.detect.models()` 查看缓存状态，或手动传入已有 `.onnx` 路径。

下一步：[02 API 与观察](<../02-commands/README.md>)。
