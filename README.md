# AutoIt Flow

让 AI / Python 程序通过 **结构化观察 + 受控原子动作 + 可复用 Python 代码** 可靠地操作 Windows 桌面。

这是一个 **Python API 库**，核心不提供 CLI，也没有 YAML 流程引擎（可选的热 Runtime 守护入口 `python -m autoit_flow.remote_daemon` 除外）。`Runtime` 对象直接持有配置、AutoIt 执行器与轨迹；重复操作写成规范的 Python 函数/模块，通过函数参数与返回值传递数据来复用。

## 使用说明

文档入口是 [docs/README.md](docs/README.md)：

- [01 快速开始](docs/01-getting-started/README.md)：安装、首次运行、第一个可复用函数
- [02 API 与观察](docs/02-commands/README.md)：Runtime Python API、窗口/输入命令、颜色、OCR、语义布局与 YOLO 检测观察原语、可选热 Runtime
- [03 代码与函数复用](docs/03-code-reuse/README.md)：函数规范、模块组织、参数传递与函数组合
- [04 Agent 使用](docs/04-agent/README.md)：Agent 工作循环与 skill 使用方式
- [Agent skill](docs/skills/autoit-flow/SKILL.md)：随项目发行的完整 playbook（含编写规范）
- [Skill 说明与打包](docs/skills/autoit-flow/README.md)：skill 功能、自动化子项目 README 标准、校验与 skill 压缩包生成脚本
- [函数配方](docs/skills/autoit-flow/references/function-cookbook.md)：OCR/颜色/YOLO 检测/语义布局/热 Runtime/选区/函数复用配方
- [示例函数](examples/reusable_functions.py)：可直接复制的定位/点击 helper
- [动作函数模板](examples/action_template.py)：用 `watch.wait` 等待状态、避免固定 sleep 的 action 模板
- [实现契约](docs/reference/CONTRACTS.md)：模块接口与协议（开发者参考）
- [测试报告](docs/testing/TEST-REPORT.md)：真实场景验证记录
- [项目规划](PLAN.md)

## 最快上手

```powershell
python -m pip install -e .
```

```python
from autoit_flow import Runtime

with Runtime() as af:
    print(af.windows.list(visible_only=True))
    shot = af.screen.shot()
    print(shot["path"], shot["x"], shot["y"], shot["width"], shot["height"])
    found = af.ocr.find("开始", image=shot["path"], lang="zh-Hans-CN",
                        origin={"x": shot["x"], "y": shot["y"]})
    if found["found"]:
        af.input.click(found["screenX"], found["screenY"])
```

环境要求：Windows 10/11 x64（仅支持 Windows）、Python 3.10–3.12（依赖 `rapidocr-onnxruntime` 限制 `<3.13`）。
AutoIt v3 已内置在发布 wheel 中并优先使用；如需使用其他安装，可用 `AF_AUTOIT` 或配置项 `config.autoItPath` 覆盖。
运行时数据在 `%APPDATA%\autoit-flow\`（可用 `AF_HOME` 覆盖）。
发布 wheel 随包携带 Microsoft Visual C++ 2015-2022 x64 运行库 DLL（`vcruntime140` / `msvcp140` 系列），
导入 `autoit_flow` 时自动从包内加载，目标机器无需额外安装 VC++ Redistributable；Windows 10/11 自带 UCRT。
普通 wheel 标记为 `py3-none-win_amd64`（Windows x64 专用），依赖从 PyPI 安装；另构建
`dist/autoit_flow-<version>+offline-cp310-cp310-win_amd64.whl` **离线 wheel**，内含全部第三方依赖、RapidOCR
模型、YOLO11n 模型权重、内置 AutoIt（含 Include）与 Agent skill，安装后无需网络即可使用：

```powershell
python -m pip install --no-index --no-deps dist\autoit_flow-<version>+offline-cp310-cp310-win_amd64.whl
```

离线 wheel 需要 Python 3.10 x64。需要重新构建时（模型默认读取 `artifacts\tmp\yolo11n.onnx`）：

```powershell
python scripts\build_offline_wheel.py
```

另提供便携发布包，内含嵌入式 Python、依赖、AutoIt、YOLO 模型与 Agent skill，解压即可使用，
见 `release/` 下的 `autoit-flow-portable-*-win64.zip`。

## 当前状态

已实现 Python Runtime API、AutoIt 执行器（窗口/截图/输入/剪贴板/进程/控件）、权限与轨迹，
以及 UIA 只读控件查询、图像颜色、模板匹配、OCR、YOLO 目标检测与 ImgL 风格语义布局观察原语
（`uia.query`、`image.*`、`template.*`、`ocr.*`、`detect.*`、`layout.*`）。
- 模板匹配支持多尺度 FFT 归一化互相关、阈值/IoU NMS、`rect` 搜索区域和 `origin` 屏幕坐标映射；
  可用 `af.template.capture(...)` 从截图中裁剪保存模板，再用 `af.template.match(...)` 定位。
- OCR 默认使用随包模型 RapidOCR（PaddleOCR PP-OCRv4 ONNX，`rapidocr_onnxruntime`，中英文），
  支持选区裁剪、放大、灰度、对比度、锐化和二值化预处理，返回坐标始终映射回原图；
  不再依赖 Windows OCR 语言包或 PowerShell 脚本。
- 默认检测模型为 YOLO11n（ONNX Runtime，COCO 80 类），没有模型时首次 `detect.find` 自动下载并校验到数据目录 `models/`。
- `af.layout.analyze/find` 在 RapidOCR 之上复用几何启发式，输出窗口/面板、`button`/`iconButton`/`input`/`label`/`text`
  元素及其关联标签、元素 ID 与屏幕坐标（不新增依赖、不需要 Tesseract）；`observe(with_ocr=True, with_layout=True)`
  可一次截图同时得到 OCR 与语义元素，`input.click(element_id=...)`/`element=...` 可按元素点击。角色为启发式结果，点击前需复核。
- 可选热 Runtime（按需启动；`remotefunc` 已随包安装）：在交互式桌面会话运行一次 `python -m autoit_flow.remote_daemon --port 5555`，
  其他脚本通过 `from autoit_flow.remote import connect; af = connect()` 复用同一个 Runtime（已加载的 OCR/YOLO 模型、
  轨迹、AutoIt 配置与元素 ID 注册表），适合反复执行很多短脚本的场景。见 [02 API 与观察](docs/02-commands/README.md)。
- `af.watch` 提供三种监听方式：Python 侧轮询（OCR/颜色/模板/检测/UIA/窗口/进程/文件）、
  原生 WinEvent 系统事件（窗口创建/销毁/前台切换/最小化等）和游戏画面差异监听（周期截图 + 像素变化比例）。
  支持变化流 `iter`、条件等待 `wait` 和后台回调 `start`，详见 [02 API 与观察](docs/02-commands/README.md#38-监听-watch)。
- 支持按 `Runtime` 注册自定义视觉回调：`af.template.register_matcher(...)` 扩展模板匹配算法，
  `af.watch.register_observer(...)` 配合 `watch.wait/iter/start("custom", ...)` 扩展画面监听；
  AutoIt Flow 负责截图、调度、返回校验和屏幕坐标映射，算法可在回调中使用 OpenCV 等可选依赖，
  详见 [回调参考](docs/skills/autoit-flow/references/opencv-callbacks.md)。
- `examples/decision_loop.py` 提供最小“观察→决策→执行→验证”循环和 Slay the Spire 2 菜单示例；
  `examples/random_game_benchmark.py` 可运行可复现的随机多局基准，记录完成率、状态识别准确率、
  动作成功率、延迟与失败明细。
重复操作通过 `automation/` 下的 Python 函数复用（见 `examples/reusable_functions.py` 与 Agent skill）。
流程引擎已移除，函数之间仅通过参数与返回值传递数据。
Web 配置、MCP 接入和开放词表描述检测暂未实现。
