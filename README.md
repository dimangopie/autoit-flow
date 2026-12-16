# AutoIt Flow

让 AI Agent 通过 **结构化观察 + 受控原子动作 + 可沉淀流程** 可靠地操作 Windows 桌面。

## 使用说明

文档按文件夹组织成使用说明目录，入口是 [docs/README.md](docs/README.md)：

- [01 快速开始](docs/01-getting-started/README.md)：安装、首次运行、第一个流程
- [02 命令与观察](docs/02-commands/README.md)：CLI 约定、窗口/输入命令、颜色与 OCR 观察原语
- [03 流程](docs/03-flows/README.md)：流程包结构、`flow.call` 复用、示例流程
- [04 Agent 使用](docs/04-agent/README.md)：Agent 工作循环与 skill 使用方式
- [Agent skill](docs/skills/autoit-flow/SKILL.md)：随项目发行的完整 playbook
- [管道配方](docs/skills/autoit-flow/references/pipeline-cookbook.md)：OCR/颜色/选区/复用配方
- [实现契约](docs/reference/CONTRACTS.md)：模块接口与协议（开发者参考）
- [测试报告](docs/testing/TEST-REPORT.md)：真实场景验证记录
- [项目规划](PLAN.md)

## 最快上手

```powershell
npm install
npm run build
npm link
af doctor
af window list --visible
af screen shot -o "$env:APPDATA\autoit-flow\screenshots\first.png"
af ocr read "$env:APPDATA\autoit-flow\screenshots\first.png" --lang zh-Hans-CN
```

环境要求：Windows、Node >= 22、AutoIt v3（默认探测 `%LOCALAPPDATA%\Programs\AutoIt3\AutoIt3.exe`
与 `C:\Program Files (x86)\AutoIt3\AutoIt3.exe`，可用 `AF_AUTOIT` 或 `config.autoItPath` 覆盖）。
运行时数据在 `%APPDATA%\autoit-flow\`（可用 `AF_HOME` 覆盖）。

## 当前状态

已实现 `af` CLI、常驻 daemon、AutoIt 执行器（窗口/截图/输入/剪贴板/进程/控件）、权限与轨迹、流程包执行与复用，
以及图像颜色与 Windows OCR 观察原语（`image.*`、`ocr.*`）。YOLO/模板检测、UIA 查询、Web 配置与 MCP 接入尚在规划中。
