# 01 快速开始

本章带你在 Windows 上用 Python API 把 AutoIt Flow 跑起来，并完成第一次“看 → 动 → 再验证”的操作。

## 1. 准备环境

- Windows 10/11
- Python >= 3.10
- AutoIt v3（默认探测 `%LOCALAPPDATA%\Programs\AutoIt3\AutoIt3.exe` 和
  `C:\Program Files (x86)\AutoIt3\AutoIt3.exe`；也可以用 `AF_AUTOIT` 或配置项 `config.autoItPath` 指定）

## 2. 安装

在项目根目录执行：

```powershell
python -m pip install -e .
```

依赖为 Pillow、numpy、onnxruntime、rapidocr-onnxruntime；AutoIt 脚本随 Python 包一起安装，
RapidOCR 的 PP-OCRv4 ONNX 模型已包含在 `rapidocr-onnxruntime` 包内，无需额外下载 Windows OCR 语言包，
无需单独构建。
wheel 已随包携带 Microsoft Visual C++ 2015-2022 x64 运行库（vcruntime140/msvcp140 系列 DLL），
导入库时自动以 app-local 方式加载，因此目标机器不需要预装 VC++ Redistributable。
数据目录默认是 `%APPDATA%\autoit-flow\`，可用环境变量 `AF_HOME` 覆盖。目录中包含 `config.json`、
`traces/`、`templates/`、`models/`、`screenshots/`、`logs/`。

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
