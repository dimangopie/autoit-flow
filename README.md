# AutoIt Flow

让 AI / Python 程序通过 **结构化观察 + 受控原子动作 + 可沉淀流程** 可靠地操作 Windows 桌面。

这是一个 **Python API 库**，对外不提供 CLI。`Runtime` 对象直接持有配置、AutoIt 执行器、轨迹与流程库，没有常驻 daemon、HTTP 服务或命令行进程。

## 使用说明

文档入口是 [docs/README.md](docs/README.md)：

- [01 快速开始](docs/01-getting-started/README.md)：安装、首次运行、第一个流程
- [02 API 与观察](docs/02-commands/README.md)：Runtime Python API、窗口/输入命令、颜色与 OCR 观察原语
- [03 流程](docs/03-flows/README.md)：流程包结构、`flow.call` 复用、示例流程
- [04 Agent 使用](docs/04-agent/README.md)：Agent 工作循环与 skill 使用方式
- [Agent skill](docs/skills/autoit-flow/SKILL.md)：随项目发行的完整 playbook
- [管道配方](docs/skills/autoit-flow/references/pipeline-cookbook.md)：OCR/颜色/选区/复用配方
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
        af.input.click(found["x"], found["y"])
```

环境要求：Windows、Python >= 3.10、AutoIt v3（默认探测 `%LOCALAPPDATA%\Programs\AutoIt3\AutoIt3.exe`
与 `C:\Program Files (x86)\AutoIt3\AutoIt3.exe`，可用 `AF_AUTOIT` 或配置项 `config.autoItPath` 覆盖）。
运行时数据在 `%APPDATA%\autoit-flow\`（可用 `AF_HOME` 覆盖）。

## 当前状态

已实现 Python Runtime API、AutoIt 执行器（窗口/截图/输入/剪贴板/进程/控件）、权限与轨迹、流程包执行与复用，
以及图像颜色与 Windows OCR 观察原语（`image.*`、`ocr.*`）。YOLO/模板检测、UIA 查询、Web 配置与 MCP 接入尚在规划中。
