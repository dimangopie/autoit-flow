# AutoIt Flow

让 AI Agent 通过 **结构化观察 + 受控原子动作 + 可沉淀流程** 可靠地操作 Windows 桌面。

- 规划：[PLAN.md](PLAN.md)
- 模块契约：[docs/CONTRACTS.md](docs/CONTRACTS.md)

## 架构速览

```
AI Agent
   └─ af <command> --json                 # CLI（薄客户端，单 JSON 输出）
        └─ HTTP 127.0.0.1 + token         # daemon.json
             └─ afd (Node/TS, 常驻)       # 命令路由 / 流程引擎 / 权限 / 轨迹 / 配置
                  ├─ observe: OCR / YOLO / 模板 / 截图处理与融合
                  └─ AutoIt3.exe dispatch.au3  # Win32 / UIA / 输入 / 截图 / 进程
```

- 所有桌面感知与操作由 AutoIt 完成；Node 侧只做编排、推理（OCR/YOLO）与持久化。
- 运行时数据在 `%APPDATA%\autoit-flow\`（可用 `AF_HOME` 覆盖）：`config.json`、`daemon.json`、`traces/`、`flows/`、`templates/`、`models/`、`screenshots/`、`logs/`。
- 模型（OCR / YOLO / 文本编码器）随安装包自动下载到 `models/`，不提交仓库。

## 开发

```powershell
npm install
npm run build
node dist/cli/main.js doctor
node dist/cli/main.js window list
```

环境要求：Windows、Node >= 22、AutoIt v3（默认探测 `%LOCALAPPDATA%\Programs\AutoIt3\AutoIt3.exe` 与 `C:\Program Files (x86)\AutoIt3\AutoIt3.exe`，可用 `AF_AUTOIT` 或 `config.autoItPath` 覆盖）。

## 目录

```
src/
  cli/          # af 命令行入口
  daemon/       # daemon 生命周期、HTTP 服务、命令路由
  server/       # REST 路由
  shared/       # 契约类型与错误码
  executor/     # AutoIt 进程调用客户端
  observe/      # OCR / YOLO 检测 / 模板匹配 / 观察融合
  engine/ flow/ # 流程引擎与流程包
  store/        # 配置 / 流程 / 轨迹 / 模板持久化
executor/       # AutoIt 侧（dispatch.au3 + 库 + 命令）
examples/flows/ # 示例流程包
schemas/        # flowpack 等 schema
tests/          # 测试与冒烟脚本
docs/           # 文档与契约
```
