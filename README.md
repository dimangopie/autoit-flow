# AutoIt Flow

让 AI Agent 通过 **结构化观察 + 受控原子动作 + 可沉淀流程** 可靠地操作 Windows 桌面。

- 规划：[PLAN.md](PLAN.md)
- 模块契约：[docs/CONTRACTS.md](docs/CONTRACTS.md)
- Agent 使用手册（skill）：[.dsh/skills/autoit-flow/SKILL.md](.dsh/skills/autoit-flow/SKILL.md)
- 场景测试报告：[docs/TEST-REPORT.md](docs/TEST-REPORT.md)
- Draw & Guess 勘察记录：[docs/recon/draw-guess/guide.md](docs/recon/draw-guess/guide.md)

## 架构速览

```
AI Agent
   └─ af <command> --json                 # CLI（薄客户端，单 JSON 输出）
        └─ HTTP 127.0.0.1 + token         # daemon.json
             └─ afd (Node/TS, 常驻)       # 命令路由 / 流程引擎 / 权限 / 轨迹 / 配置
                  ├─ observe: 截图 / 图像颜色 / Windows OCR（已实现）；YOLO / 模板 / 检测（规划中）
                  └─ AutoIt3.exe dispatch.au3  # Win32 / 输入 / 截图 / 进程
```

- 桌面操作与截图由 AutoIt 执行器完成；Node 侧做编排、流程、权限、持久化、图像与 OCR 处理（Windows OCR，无需下载模型）。YOLO/模板检测尚未实现。
- 运行时数据在 `%APPDATA%\autoit-flow\`（可用 `AF_HOME` 覆盖）：`config.json`、`daemon.json`、`traces/`、`flows/`、`templates/`、`models/`、`screenshots/`、`logs/`。
- 后续检测模型（YOLO / 模板）计划随安装包自动下载到 `models/`，不提交仓库。

## 快速开始

```powershell
npm install
npm run build
npm link                      # 提供全局 af 命令；也可直接用 node dist/cli/main.js
af doctor
af window list
af screen shot -o "$env:APPDATA\autoit-flow\screenshots\screen.png"
```

环境要求：Windows、Node >= 22、AutoIt v3（默认探测 `%LOCALAPPDATA%\Programs\AutoIt3\AutoIt3.exe` 与 `C:\Program Files (x86)\AutoIt3\AutoIt3.exe`，可用 `AF_AUTOIT` 或 `config.autoItPath` 覆盖）。

常用命令（完整列表见 `af schema --json`，参数风格见 `docs/CONTRACTS.md`）：

```powershell
af window list --visible
af window info --hwnd 12345
af window activate --hwnd 12345
af process start steam.exe -applaunch 1483870   # 需在 permissions.l2Allowlist 放行 steam.exe
af input click --x 954 --y 950
af input type --text "你好"
af wait for window --process "Draw&Guess.exe" --timeout 180000
af trace last
af flow validate examples/flows/desktop-check
af flow save examples/flows/desktop-check
af flow run desktop-check --dry-run
af flow run desktop-check

# 管道原语：颜色 / 文本 / OCR
af image info shot.png
af image color sample shot.png --x 20 --y 20
af image color find shot.png --color "#ff8800" --tolerance 12 --origin 0,0
af ocr read shot.png --lang zh-Hans-CN
af ocr find --image shot.png --text "开始" --origin 0,0
```

`flow run` 接受已保存到数据目录（或内置示例）的 flowId；对磁盘上的流程包目录，先 `af flow validate <dir>`、`af flow save <dir>`，再用 `--dry-run` 预演。

流程包示例见 `examples/flows/`：`desktop-check` 可直接运行；`draw-guess-pig` 为草稿；
管道示例 `locate-text` / `locate-color` / `click-text` / `click-color`（全屏）与
`region-color` / `region-text`（选区截图 + 颜色/文本定位）可保存后通过 `flow.call` 复用。
`af flow new --trace <file>` 可从轨迹生成草稿流程。

## 测试

```powershell
npm run typecheck
npm run build
npx tsx tests/executor/smoke.mjs     # 需要桌面会话与 AutoIt（会启动/关闭记事本）
node tests/core/smoke.mjs
npx tsx tests/flow/unit.ts
node tests/flow/smoke.mjs
npx tsx tests/vision/smoke.mjs       # 合成图片测试图像颜色与 OCR 管道
```

## 目录

```
src/
  cli/          # af 命令行入口
  daemon/       # daemon 生命周期、HTTP 服务、命令路由与权限
  shared/       # 契约类型与错误码
  executor/     # AutoIt 进程调用客户端
  flow/         # 流程包、模板、存储与执行引擎
  store/        # 配置 / 轨迹 / daemon 状态持久化
executor/       # AutoIt 侧（dispatch.au3 + 库 + 命令）
resources/ocr/  # Windows OCR PowerShell 适配器
.dsh/skills/    # Agent 使用手册（autoit-flow skill 与管道配方）
examples/flows/ # 示例流程包
tests/          # 测试与冒烟脚本
docs/           # 文档、契约与勘察记录
```

## 当前状态（MVP 1 + 观测原语）

已实现：`af` CLI、常驻 daemon、AutoIt 执行器（窗口/截图/输入/剪贴板/进程/控件）、权限（L2 白名单）、轨迹 JSONL、流程包（校验/导入导出/执行/从轨迹生成草稿）、`window.*`/`process.*`/`input.*`/`screen.*`/`clipboard.*`/`control.*`/`wait.for`/`observe`，以及 `image.info`/`image.color.sample`/`image.color.find`/`ocr.read`/`ocr.find` 观测原语和 agent skill。

未实现 / 后续：YOLO/模板检测与匹配、UIA 查询、Web 配置界面、MCP 接入、安装包与模型自动下载、流程录制与更多示例。
