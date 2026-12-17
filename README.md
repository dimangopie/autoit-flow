# AutoIt Flow

让 AI / Python 程序通过 **结构化观察 + 受控原子动作 + 可复用 Python 代码** 可靠地操作 Windows 桌面。

这是一个 **Python API 库**，对外不提供 CLI，也没有 YAML 流程引擎。`Runtime` 对象直接持有配置、AutoIt 执行器与轨迹；重复操作写成规范的 Python 函数/模块，通过函数参数与返回值传递数据来复用。

## 使用说明

文档入口是 [docs/README.md](docs/README.md)：

- [01 快速开始](docs/01-getting-started/README.md)：安装、首次运行、第一个可复用函数
- [02 API 与观察](docs/02-commands/README.md)：Runtime Python API、窗口/输入命令、颜色、OCR 与 YOLO 检测观察原语
- [03 代码与函数复用](docs/03-code-reuse/README.md)：函数规范、模块组织、参数传递与函数组合
- [04 Agent 使用](docs/04-agent/README.md)：Agent 工作循环与 skill 使用方式
- [Agent skill](docs/skills/autoit-flow/SKILL.md)：随项目发行的完整 playbook（含编写规范）
- [函数配方](docs/skills/autoit-flow/references/function-cookbook.md)：OCR/颜色/YOLO 检测/选区/函数复用配方
- [示例函数](examples/reusable_functions.py)：可直接复制的定位/点击 helper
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

环境要求：Windows、Python >= 3.10、AutoIt v3（默认探测 `%LOCALAPPDATA%\Programs\AutoIt3\AutoIt3.exe`
与 `C:\Program Files (x86)\AutoIt3\AutoIt3.exe`，可用 `AF_AUTOIT` 或配置项 `config.autoItPath` 覆盖）。
运行时数据在 `%APPDATA%\autoit-flow\`（可用 `AF_HOME` 覆盖）。

## 当前状态

已实现 Python Runtime API、AutoIt 执行器（窗口/截图/输入/剪贴板/进程/控件）、权限与轨迹，
以及图像颜色、Windows OCR 和 YOLO 目标检测观察原语（`image.*`、`ocr.*`、`detect.*`）。
默认检测模型为 YOLO11n（ONNX Runtime，COCO 80 类），没有模型时首次 `detect.find` 自动下载并校验到数据目录 `models/`。
重复操作通过 `automation/` 下的 Python 函数复用（见 `examples/reusable_functions.py` 与 Agent skill）。
流程引擎已移除，函数之间仅通过参数与返回值传递数据。
模板检测、UIA 查询、Web 配置、MCP 接入和尚在规划中的开放词表描述检测暂未实现。
