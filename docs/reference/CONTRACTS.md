# AutoIt Flow 实现契约（MVP 里程碑）

本文件是各子模块之间的硬接口。**改动契约需先通知 lead**；实现细节在各自模块内决定。
规划见 [PLAN.md](../../PLAN.md)。当前里程碑目标：CLI + daemon + AutoIt 执行器可用，并能用流程完成真实桌面任务。

## 1. 目录所有权（避免并发冲突）

| 目录/文件 | 所有者 | 说明 |
|---|---|---|
| `PLAN.md`, `README.md`, `docs/reference/CONTRACTS.md`, `package.json`, `tsconfig.json`, `.gitignore` | lead | 结构与契约 |
| `src/shared/**`, `src/config.ts` | lead（可提出修改建议） | 共享类型、错误、配置；如需新增字段通知 lead |
| `executor/**`, `src/executor/**`, `tests/executor/**` | executor 子代理 | AutoIt 执行器与 Node 客户端 |
| `src/cli/**`, `src/daemon/**`, `src/server/**`, `src/store/**`, `src/observe/**`, `tests/cli/**`, `tests/core/**` | core 子代理 | CLI、daemon、命令路由、wait、trace、config、最小 observe |
| `src/flow/**`, `src/cli/flow*.ts`（如需要）, `examples/flows/**`, `tests/flow/**` | flow 子代理（第二阶段） | 流程引擎、校验、导入导出、from-trace |
| `docs/README.md`, `docs/0*/**`, `docs/testing/**`, `artifacts/**` | lead | 使用说明、测试记录与测试产物 |

- 不要修改不属于自己的目录；不要提交 `node_modules/`、`dist/`、`artifacts/`。
- 运行时数据一律在数据目录（默认 `%APPDATA%\autoit-flow\`，`AF_HOME` 可覆盖），不能写进仓库。
- 测试临时文件放 `artifacts/tmp/`（已 gitignore）。

## 2. 通用输出契约

stdout 只输出一个 JSON 对象；日志/诊断走 stderr。

```json
{ "ok": true, "data": {}, "meta": { "elapsedMs": 42, "traceId": "..." } }
{ "ok": false, "error": { "code": "TARGET_NOT_FOUND", "message": "...", "hint": "...", "details": {} }, "meta": { "elapsedMs": 42, "traceId": "..." } }
```

- 错误码与退出码见 `src/shared/errors.ts`（与 PLAN §3 一致）：0 成功；1 通用失败；2 用法；3 需审批；4 等待超时；5 目标不存在；6 目标不唯一；7 急停；8 daemon/观察服务不可用。
- 类型见 `src/shared/types.ts`（`Envelope`、`WindowInfo`、`ControlNode`、`ScreenshotResult`、`ProcessInfo`、`ExecutorRequest/Response` 等）。实现可以扩展字段，但不能破坏已有字段。

## 3. AutoIt 执行器协议

调用：`<AutoIt3.exe> executor/dispatch.au3 <request.json> <response.json>`

- 由 Node 写 `request.json`（UTF-8，无 BOM）并清理旧 `response.json`，启动进程等待退出，再读 `response.json`。
- 请求：`{ "id": "...", "command": "window.list", "params": { ... } }`
- 响应：`{ "ok": true, "data": ... }` 或 `{ "ok": false, "error": { "code": "EXECUTOR_ERROR|TARGET_NOT_FOUND|TIMEOUT|USAGE_ERROR", "message": "..." } }`
- 字节/编码统一 UTF-8（注册表 ANSI codepage 不可靠时，可用 64 位 Unicode 方法或让 Node 负责转义）。任何日志不得写入 stdout；如需调试写 stderr。
- 单次调用 = spawn 一次 AutoIt 进程（MVP 不做常驻 session）。daemon 负责超时与杀进程。
- 坐标统一为物理屏幕像素（进程启动时 `SetProcessDPIAware`）；截图、窗口矩形、鼠标坐标使用同一坐标系。
- 参数校验失败返回 `USAGE_ERROR`；窗口不存在返回 `TARGET_NOT_FOUND`；超时返回 `TIMEOUT`（由 Node 侧包装亦可）。

### 3.1 执行器命令（该层只做“桌面原语”）

| command | params | data |
|---|---|---|
| `ping` | `{}` | `{ "pong": true, "version": "..." }` |
| `window.list` | `{ "visibleOnly"?: boolean }` | `{ "windows": WindowInfo[] }`（顶层窗口；含 title/class/process/pid/rect/visible；`active` 表示前台） |
| `window.info` | `{ "hwnd": number }` | `WindowInfo` |
| `window.activate` | `{ "hwnd": number }` | `{ "hwnd": number }` |
| `window.close` | `{ "hwnd": number, "force"?: boolean }` | `{ "closed": boolean }`（`force` 用 ProcessClose 结束该窗口所属进程） |
| `window.show` | `{ "hwnd": number, "state": "maximize"\|"minimize"\|"restore" }` | `{ "hwnd": number }` |
| `window.move` | `{ "hwnd": number, "x": n, "y": n, "width": n, "height": n }` | `{ "hwnd": number }`（x/y/width/height 按 Win32 原始窗口矩形定位，即 WinMove 语义） |
| `window.tree` | `{ "hwnd": number, "depth"?: number, "maxNodes"?: number }` | `{ "controls": ControlNode[] }`（Win32 子控件树；按深度优先嵌套） |
| `screen.capture` | `{ "output": "<abs png>", "hwnd"?: number, "rect"?: {x,y,width,height}, "monitor"?: number }` | `ScreenshotResult`（`path` 为 png 绝对路径；`hwnd` 截窗口矩形；`rect` 屏幕坐标裁剪；`monitor` 1 起始，默认主屏） |
| `screen.info` | `{}` | `{ "monitors": [{ "index": 1, "x": n, "y": n, "width": n, "height": n, "primary": true }] }` |
| `cursor.position` | `{}` | `{ "x": n, "y": n }` |
| `process.list` | `{ "name"?: string }` | `{ "processes": ProcessInfo[] }`（name 为进程名，如 `steam.exe`，不带路径；可选模糊/不区分大小写，按实现说明） |
| `process.start` | `{ "path": string, "args"?: string\|string[], "cwd"?: string, "shell"?: boolean }` | `{ "pid": number }`（`path` 支持 exe 或 `steam://rungameid/<appid>` 之类 URL：shell/ShellExecute 方式启动） |
| `process.kill` | `{ "pid"?: number, "name"?: string }` | `{ "killed": number }`（按 name 时结束所有匹配进程） |
| `input.click` | `{ "x": n, "y": n, "button"?: "left"\|"right"\|"middle", "double"?: boolean, "mods"?: string[] }` | `{ "x": n, "y": n }` |
| `input.move` | `{ "x": n, "y": n, "durationMs"?: number }` | `{ "x": n, "y": n }` |
| `input.drag` | `{ "from": {x,y}, "to": {x,y}, "durationMs"?: number, "steps"?: number, "button"?: "left"\|"right", "mods"?: string[] }` | `{ "from": {...}, "to": {...} }`（平滑插值拖动，默认 durationMs 300、steps 约 20+） |
| `input.key` | `{ "keys": string \| string[] }` | `{ "ok": true }`（如 `"ctrl+s"`、`"enter"`、`"esc"`、`"alt+f4"`、`"space"`、`"f5"`、单字符；数组按顺序发送） |
| `input.type` | `{ "text": string, "delayMs"?: number }` | `{ "ok": true }`（任意文本，含中文；必要时用剪贴板/Unicode 输入） |
| `clipboard.get` | `{}` | `{ "text": string }` |
| `clipboard.set` | `{ "text": string }` | `{ "ok": true }` |
| `control.click` | `{ "hwnd": number, "controlId"?: number, "class"?: string, "text"?: string }` | `{ "ok": true }` |
| `control.settext` | `{ "hwnd": number, "controlId"?: number, "class"?: string, "text"?: string, "value": string }` | `{ "ok": true }` |

- `window.tree` 的 control 坐标用屏幕坐标（与 click 一致）。
- `screen.capture` 目录不存在时由调用方保证；文件名由调用方给出。
- `input.click` 前是否先激活窗口由上层（daemon/flow）决定，执行器不隐式换焦点。
- `window.info`/`window.list`/`screen.capture` 的窗口矩形使用 DWM 可见边框（排除 Win10/11 不可见调整边框），而 `window.move` 使用 Win32 原始矩形；对非最大化的普通窗口应用，两者可能相差 1–8 px（不可见边框），这是 Windows 行为，属正常现象；全屏/最大化窗口无差异。
- 可选加分（不阻塞 MVP）：`uia.query`、`window.find`、`control.gettext`。若实现，写入本文件。

### 3.2 Node 客户端接口（`src/executor/client.ts`，executor 子代理实现）

```ts
export interface ExecutorClientOptions {
  autoItPath: string;
  dispatchScript: string; // 默认 <repo>/executor/dispatch.au3
  tmpDir: string;         // 默认 <dataDir>/tmp
  timeoutMs?: number;     // 默认 15000
}
export interface ExecutorClient {
  call<T = unknown>(command: string, params?: Record<string, unknown>, opts?: { timeoutMs?: number }): Promise<T>;
  close(): Promise<void> | void;
}
export function createExecutorClient(opts: ExecutorClientOptions): ExecutorClient;
```

- 失败抛 `AfError`（`src/shared/errors.ts`）：无响应/超时 `TIMEOUT`，执行器 `ok:false` 按其 `error.code`（未知→`EXECUTOR_ERROR`），进程启动失败 `EXECUTOR_ERROR`。
- 并发调用必须安全：每次调用独立临时文件名（含 uuid）。
- 提供独立冒烟脚本 `tests/executor/smoke.mjs`（不依赖 daemon）：ping、window.list、screen.capture、cursor.position、clipboard set/get。

## 4. daemon 与 CLI

### 4.1 数据目录（`src/config.ts`）

`getDataDir()`：`AF_HOME` 或 `%APPDATA%\autoit-flow`。`getPaths()` 给出 config.json、daemon.json、traces/、flows/、templates/、models/、logs/、screenshots/。

`daemon.json`：`{ "port": number, "pid": number, "token": string, "startedAt": string, "version": string }`。
端口默认 config.daemonPort=4123；被占用则递增顺延。单实例：已有健康 daemon 时直接复用。

### 4.2 HTTP API（只绑 127.0.0.1）

- `GET /api/health` → `Envelope<{ status: "ok", pid, version, uptimeMs }>`（无 token 也可，便于 CLI 探活）
- `POST /api/command`，header `x-af-token: <token>`，body `{ "command": "window.list", "args": {...} }` → `Envelope<data>`。命令错误也以 `ok:false` 返回（HTTP 200）；鉴权失败 401。
- SSE 可选（执行记录页），MVP 可跳过。

### 4.3 CLI 调用 daemon

- 读取 `daemon.json` 发请求；无 daemon/连接失败则自动拉起：
  `node <repo>/dist/cli/main.js daemon run`（开发态 `tsx`）以 detached 方式启动，轮询 health 至就绪（≤10s），再执行命令。
- 命令失败时按 `error.code` 设退出码；stdout 始终是一个 `Envelope` JSON。
- 全局参数：`--json`（默认，可忽略）、`--timeout <ms>`（等待类命令透传）。`af doctor` 在本机检查 Node/AutoIt/数据目录/daemon 并输出结构化结果。

### 4.4 daemon 高层命令（命令路由表，CLI 子命令映射到这里）

- `system.ping` → `{ pong, version }`；`system.doctor` → 检查项；`system.stop` → `{ stopped: true }`（daemon 写入停止并退出）。
- `config.get` → AfConfig；`config.set` args `{ patch: Partial<AfConfig> }` → 保存后返回新配置（合法性由 zod 校验）。
- 窗口：`window.list`、`window.info`、`window.activate`、`window.close`、`window.show`、`window.move`、`window.tree`。args 支持 `{ hwnd?: number, selector?: WindowSelector }`；由 daemon 解析 selector（按 process/class/titleRegex/index 匹配窗口列表，0 个→TARGET_NOT_FOUND，多个→TARGET_NOT_UNIQUE）。未指定 `index` 且同一 selector 命中多个窗口时，若其中恰有一个可见、非最小化且尺寸非零的窗口（忽略 IME/helper 等隐藏窗口），自动选择它；否则报 TARGET_NOT_UNIQUE 并列出候选。
- 进程：`process.list`、`process.start`、`process.kill`。L2：默认拒绝并返回 `NEEDS_APPROVAL`，除非在 `config.permissions.l2Allowlist`（进程名/exe 名/`steam://*` 等）中；错误 details 说明如何通过 `af config set permissions.l2Allowlist '[...]'` 或 Web 白名单授权。**本测试需要 Steam 启动游戏**：`steam://rungameid/1483870` 与 `steam.exe` 需可由用户配置白名单；测试子代理可自行配置 config 加白名单（这是用户明确授权的测试动作）。
- 屏幕：`screen.shot` args `{ hwnd?, rect?, monitor?, output? }` → 保存到 `<dataDir>/screenshots/<traceId>.png`（或指定 output；CLI 会把相对路径按调用者当前目录解析为绝对路径）并返回 ScreenshotResult。监视器截图使用完整显示器矩形（含任务栏），不含 work-area 裁剪。
- 输入：`input.click`（args 支持 `{x,y,...}` 或 `{ window?: selector, target?: {x,y} }`；MVP 以屏幕坐标 `x,y` 为准）、`input.move`、`input.drag`、`input.key`、`input.type`、`input.settext`（`{ target?: {hwnd, controlId?}, text }`，长文本走剪贴板）、`clipboard.get`、`clipboard.set`。
- `wait.for` args：`{ "for": "window" | "process" | "file" | "process-exit", "match"?: {...}, "path"?: string, "name"?: string, "pid"?: number, "timeoutMs"?: number, "intervalMs"?: number }`。
  - window：`match` 为 WindowSelector；出现即成功。
  - process：`name` 或 `pid`，出现即成功；`process-exit`：消失即成功。
  - file：`path` 存在即成功。
  - 超时返回 `TIMEOUT`（退出码 4），并带 `details.elapsedMs`。
- `observe` args `{ hwnd?, screen?, withUia?, withOcr?, withDetect?, detectDesc?, withTemplates?, withScreenshot?, withTree? }` → `ObserveSnapshot`（MVP：window + 可选 controls 树 + 可选 screenshot 路径；UIA/OCR/YOLO 按能力就绪度实现，缺能力时字段省略并在 meta.warnings 提示，不阻塞）。`observe` 至少支持 `--hwnd` + `--screenshot`。
- 观察子命令（可返回 OBSERVE_UNAVAILABLE 直到实现）：`ocr.read`、`detect.all`、`detect.desc`、`template.list|capture|match|import`。
- 轨迹：每次 `/api/command` 生成 `traceId`，追加 JSONL 到 `<dataDir>/traces/<YYYY-MM-DD>.jsonl`（字段：traceId, ts, command, args, ok, elapsedMs, error?, data 可截断/摘要）。`trace.list` 返回最近记录；`trace.show <traceId>` 取全部；`trace.export <traceId>` 输出文件路径（可后续完善）。
- 流程：`flow.list`、`flow.show`、`flow.validate`、`flow.save`、`flow.import`、`flow.export`、`flow.delete`、`flow.run`、`flow.new`（`flow.new --from-trace`）。实现见 §5（第二阶段由 flow 子代理接入；core 可先返回 FLOW_NOT_FOUND/占位，不得阻塞 MVP 其他命令）。
- `system.stop`：设置停止标记并优雅退出；正在等待的命令尽快返回 `STOPPED`。

### 4.5 CLI 语法（MVP 必须可用）

```
af doctor
af daemon start|stop|status|logs [--lines N]
af config get | af config set <key> <jsonValue>     # key 用点路径，如 permissions.l2Allowlist
af window list
af window info --hwnd <h> | --process <name> | --title <regex> [--class <c>] [--index N]
af window activate|close|maximize|minimize|restore --hwnd <h> | --process <name> | --title <regex> ...
af window tree --hwnd <h> [--depth N]
af screen shot [--hwnd <h>] [--rect x,y,w,h] [--monitor N] [-o <path>]
af process list [--name <n>]
af process start <path> [args...]
af process kill (--pid <n> | --name <n>)
af click --x <n> --y <n> [--button left|right|middle] [--double] [--mods ctrl,shift]
af move --x <n> --y <n>
af drag --from x,y --to x,y [--duration ms] [--steps N] [--button left|right]
af key <keys>                       # 如 ctrl+s、alt+f4、enter
af type <text>                      # 支持 --text "<text>" 也可
af set-text --text <s> [--hwnd <h>]
af clipboard get | af clipboard set <text>
af wait for <window|process|process-exit|file> [--process <name> | --window-process <name> | --title <regex> | --path <p> | --name <n> | --pid <n>] [--timeout ms]
af observe [--hwnd <h>] [--screenshot] [--with-tree] [--with-uia] [--with-ocr] [--with-detect] [--detect-desc <desc>]
af trace list [--limit N] | af trace show <traceId>
af flow list|show|validate|save|import|export|delete|new|run ...
af stop
```

- 未识别命令/缺参数 → `USAGE_ERROR`（退出码 2），并给出 `hint`。
- `af help` / `af schema --json` 可简单实现（列出命令与参数；MVP 可用文本/JSON 说明）。
- `af stop` 等价 `af daemon stop`（发送 system.stop），确保等待中的动作尽快结束。

## 5. 流程（第二阶段）

- 流程包目录：`<flowsDir>/<id>/`（manifest.json + flow.yaml + 可选 templates/ + README.md）；`flow.save <dir>` 校验并复制；`flow.export <id> -o file.flowpack` zip；`flow.import <file.flowpack>` 解压到 flows/；`flow.delete <id>`。
- manifest：`{ schemaVersion: 1, id, name, version, status: "draft"|"active", description?, inputs?: [{name,type,required?,description?}], outputs?, permissions?, tags? }`。
- flow.yaml：`steps: [{ id, action, with, save?, when?, retry?: {attempts, delayMs}, onError?: "fail"|"continue", expect? }]`。
- action 与 daemon 命令同名（`process.start`、`window.activate`、`window.close`、`input.click`、`input.move`、`input.drag`、`input.key`、`input.type`、`screen.shot`、`wait.for`、`observe`、`flow.call` 等）。`with` 中递归替换字符串：`{{ inputs.x }}`、`{{ steps.<id>.<name> }}`。`save: { newName: "dot.path" }` 从该步 `data` 取值存到 `steps.<id>.newName`（`steps.<id>.<field>` 也可直接引用 data 字段，不强制 save）。
- `flow.run <id> --input k=v`（字符串/数字/布尔解析；也支持 `--input-json`）返回 `{ flowId, steps: [{id, ok, data?, error?}], outputs? }`；任何步骤失败默认整个 flow 失败，错误包含 `failedStep` 与候选/上下文；`dryRun` 只校验不执行。`flow.run` 内部直接调用 daemon 命令处理器（不经 HTTP），轨迹记录 flow 及其步骤。
- `flow.new --from-trace <traceId> [--id <id>] [--name <name>]`：把轨迹里可映射的命令（process.start、window.*、input.*、screen.shot、wait.for）转成步骤草稿存入 `<flowsDir>/<id>/`，status=draft。
- 模板：`target.template` 解析在 daemon 侧（若未实现模板匹配则返回 OBSERVE_UNAVAILABLE）。

## 6. 里程碑验收

1. `npm run build` 通过；`af doctor` 能检查出 AutoIt 路径正常。
2. 无 daemon 时任意命令自动拉起 daemon，输出单个 JSON。
3. 冒烟：`af window list`、`af screen shot`、`af click`/`af drag` 在本机可用且坐标一致。
4. `af flow validate` / `flow run` 可执行一个含 `process.start → wait.for window → input.click/drag → screen.shot → window.close` 的流程。
5. 由**新 subagent** 仅通过 `af` 完成：Steam 打开 Draw & Guess → 创建私人房间 → 切换模式为茶绘 → 画 🐖 → 截图验证 → 关闭应用。
