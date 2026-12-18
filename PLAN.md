# AutoIt Flow 规划（v6）

> 说明：以下为历史规划存档。当前实现已改为 **Python API 库**（无 CLI、无常驻 daemon），
> 并且**流程引擎已移除**：重复操作改为在 Agent skill 引导下编写可复用的 Python 函数/模块，
> 不再使用 flow pack / `flow.run` / `flow.call`。以 [docs/README.md](docs/README.md) 和
> [docs/skills/autoit-flow/SKILL.md](docs/skills/autoit-flow/SKILL.md) 为准。

## 0. 已定决策

- **通用 CLI 优先**：不绑定 MCP 客户端；任何能执行 shell 的 AI 都能用。
- **只使用 AutoIt**：所有桌面感知与操作全部由 AutoIt 脚本完成（窗口枚举、Win32 控件树、**UIA 通过 AutoIt COM / UIAutomation UDF 调用 UIAutomationCore**、发送消息、键鼠、截图），不用 pywinauto / PowerShell / Node 直调 Win32。
- **常驻 daemon**：负责跑 OCR / YOLO 目标检测 / 模板匹配 / 截图处理与结果融合、跑 Web 与本地 API、管理流程/权限/轨迹；AutoIt 执行器按需 spawn。
- **不针对特定应用**：核心只做通用能力，应用经验沉淀在流程包里。
- **MCP Server 用 TypeScript**；CLI、daemon、Web 也用 TypeScript（Node）。
- **Web 配置**：本地 Web UI 管理设置、权限、流程、执行记录、观察服务。
- **流程包（Flow Pack）**：AI 在实际使用中总结「流程」，统一格式动态复用。
- **不内置视觉理解模型**：观察能力只有 Win32/UIA 结构、OCR、YOLO 目标检测、模板匹配、截图；需要语义级视觉判断时，把截图交给用户 Agent 自己的视觉能力分析。
- **检测模型用 YOLO 系列**：支持两种检测模式——**全量检测**（标准 YOLO 返回画面全部 UI 元素/目标）与**指定描述检测**（开放词表 YOLO-World / YOLOE，按描述如「红色的球」定位目标）；daemon 内以 ONNX 运行。
- **模型随安装包自动下载**：安装阶段或首次运行时按清单自动拉取 OCR/YOLO/文本编码器权重到数据目录 `models/`（带版本、SHA-256 校验与重试），不手工放置。
- **数据目录**：默认 `%APPDATA%\autoit-flow\`（模型 `models/`、流程 `flows/`、模板 `templates/`、轨迹等），可用环境变量 `AF_HOME` 覆盖。
- **模板由 AI 随流程包沉淀**：模板主要由 AI 在探索/生成流程时从截图截取，写入流程包 `templates/` 并随 `.flowpack` 分发；Web/手工维护只作辅助。

## 1. 定位与核心闭环

让 AI 通过 结构化观察 + 受控原子动作 + 可沉淀流程，可靠、可审计地操作 Windows 桌面。

```
① 观察/操作（CLI 原子命令）
        ↓ 自动记录轨迹（trace）
② AI 总结：把成功轨迹提炼成流程包（flow pack）
        ↓ 校验 + 启用
③ 复用：af flow run <id> --input ...
        ↓ 失败时给结构化失败信息
④ AI 修复/修订流程包（新版本），回到 ③
```

三条原则：
1. **结构化优先，截图兜底**：结构化 = Win32 窗口/控件树 + UIA 元素树 + OCR 文本框 + UI 检测框 + 模板匹配；需要语义或疑难判断时返回截图，由 Agent 自身视觉分析。
2. **动作可验证**：每个动作后等待条件确认；建议减少固定 sleep，优先观察/监听状态。
3. **探索一次、回放多次**：流程包可版本化、可导入导出、可组合。

## 2. 架构

```
AI Agent（DSH / Claude / 任意能跑 shell 的）
   │  shell：af <command> ... --json
CLI `af`（薄客户端）
   │  本地 HTTP（127.0.0.1，带 token）
常驻 daemon `afd`（Node/TS，单实例）
   ├─ Web UI + REST/SSE（同端口）
   ├─ 命令路由 / 流程引擎 / 权限 / 轨迹 / 配置
   ├─ 观察服务：截图处理、OCR、UI 元素检测、模板匹配、各来源结果融合
   └─ AutoIt 执行器：按需 spawn AutoIt3.exe ── Win32 API / UIA COM / SendInput / GDI+
```

### daemon 生命周期

- `af daemon start|stop|status|logs`；CLI 发现 daemon 未运行时自动拉起；单实例锁；端口写 `daemon.json`（默认 4123，冲突自动换端口）。
- 常驻直到显式停止或系统关机；是否开机自启后续再定。
- `af stop` 由 daemon 写入停止标记并取消当前轨迹；AutoIt 在循环/等待中检查标记。

### AutoIt 执行

- 桌面相关代码全部在 `executor/*.au3`：窗口枚举（`WinList` / `EnumWindows`）、Win32 控件树（`EnumChildWindows` + class / 控件 ID / 文本 / 矩形 / 可见可用）、UIA 树（COM `IUIAutomation`，或内置 UIAutomation UDF，查询 name / controlType / automationId / bbox / enabled）、`ControlClick` / `ControlSetText` / `ControlGetText` / `WinWait`、`Send` / `SendInput`、`MouseClick`、`ClipGet` / `ClipPut`、`_ScreenCapture_Capture`（或多屏 GDI+ 截图）。
- Node 只通过 `child_process` 调 `AutoIt3.exe`，不直接调用 Win32。
- 通信：请求 JSON / 响应 JSON 通过 UTF-8 临时文件交换（避免控制台代码页问题）；stdout 仅输出最终 JSON，日志走 stderr。
- 两种模式：单条命令 = spawn 一次执行后退出；`flow run` = 一次会话内复用一个 AutoIt 进程，流程结束退出。

## 3. CLI 设计

可执行名 `af`（包名 `autoit-flow`）。

**输出契约**（所有命令统一）：

```json
{ "ok": true, "data": { }, "meta": { "elapsedMs": 42, "traceId": "..." } }
{ "ok": false, "error": { "code": "TARGET_NOT_FOUND", "message": "...", "hint": "...", "details": {} }, "meta": {} }
```

- stdout = 单个 JSON 对象，诊断走 stderr。
- 退出码：0 成功；1 通用失败；2 用法/校验错误；3 权限不足或需确认；4 等待超时；5 目标不存在；6 目标不唯一；7 被急停；8 daemon/观察服务不可用。
- AI 发现能力：`af help`、`af schema --json`、`af doctor`（AutoIt/观察服务/daemon 自检）、`af guide`。

**命令清单**

观察
- `af observe [--hwnd <h>] [--screen] [--with-uia] [--with-ocr] [--with-detect] [--detect-desc <描述>] [--with-templates <id,id>]`：一次返回结构化快照（窗口列表/Win32 控件树 + 可选 UIA 元素树、OCR 文本、全量检测元素、指定描述检测结果、模板命中，统一坐标 ID）
- `af ui query --hwnd <h> [--name <regex>] [--controlType <t>] [--automationId <id>] [--depth N] [--view control|raw]`
- `af screen shot [--hwnd <h> | --rect x,y,w,h] [--monitor N] [-o path]`：返回截图文件路径；需要语义判断时 AI 自行查看图片
- `af ocr read [--hwnd <h> | --rect ...] [--lang zh,en]`
- `af detect all [--hwnd <h> | --rect ...] [--minConf 0.3] [--max N] [--classes button,input,...]`：全量检测（标准 YOLO），返回画面全部 UI 元素/目标
- `af detect desc "<描述>" [--hwnd <h> | --rect ...] [--minConf] [--max N] [--model yolo-world|yoloe]`：指定描述检测（开放词表 YOLO + 文本编码器），按描述定位目标，如 `af detect desc "红色的球"`
- `af template list [--flow <id>]` / `af template capture --flow <id> --name <n> [--hwnd <h>|--rect ...]`（AI 截取并写入流程包 `templates/`）/ `af template match --name <n> [--flow <id>] [--hwnd <h>|--rect ...] [--threshold 0.85] [--scale auto]` / `af template import <name> <png> [--flow <id>]`（手工辅助）
- `af window list` / `af window info --hwnd <h>` / `af window tree --hwnd <h> [--depth N]`
- `af wait for --window|--control|--text|--process|--file|--uia|--ocr|--detect <描述>|--template ... [--timeout ms]`
- `af clipboard get|set`、`af process list`

动作
- `af window activate|close|move|resize|maximize|minimize --hwnd <h>`
- `af click --control <h> | --uia "保存" | --ocr "保存" | --detect "红色的球" | --element <id> | --template <name> | --x --y [--button] [--double] [--mods]`
- `af set-text --hwnd <h> --text <s>`（长文本自动走剪贴板粘贴）
- `af type --text <s>`、`af key ctrl+s`、`af drag`（后续）
- `af process start <exe> [args]` / `af process kill <pid|name>`（L2）

流程与轨迹
- `af trace list` / `af trace show <id> [--steps]` / `af trace export <id> -o file.json`
- `af flow list [--status active|draft] [--tag]` / `af flow show <id>`
- `af flow validate <dir|file.flowpack>`
- `af flow save <dir> [--draft]` / `af flow import <file.flowpack>` / `af flow export <id> -o file.flowpack` / `af flow delete <id>`
- `af flow run <id> --input k=v ... [--dry-run]`
- `af flow new --from-trace <traceId>`：生成草稿骨架（步骤转写，待 AI 参数化）

系统
- `af daemon start|stop|status|logs`
- `af serve`（等价 `daemon start --open`）
- `af config get|set`、`af doctor`、`af stop`

## 4. 通用观察模型（Win32 + UIA + 视觉）

- **窗口选择器**：`{ "hwnd": "..." }` 或 `{ "process", "class", "titleRegex", "index" }`。
- **控件选择器**：`{ "window": <窗口选择器>, "hwnd": "..." }` 或 `{ "class", "textRegex", "controlId", "index" }`。
- **UIA 目标**：`--uia "保存"` / `{ "nameRegex": "保存", "controlType": "Button", "automationId": "...", "occurrence": 0 }`。UIA 元素引用是「选择器」而非跨进程句柄：每次解析都重新查询；同一 AutoIt 会话（`flow run`）内可按 `runtimeId` 缓存。
- **OCR 目标**：`--ocr "保存"` / `{ "textRegex": "保存", "occurrence": 0, "window": ... }`，坐标取 OCR 框中心，支持 DPI 换算。
- **检测元素目标**：`af observe --with-detect` / `af detect all` / `af detect desc` 返回的 `id`（类别/描述 + 矩形 + 置信度），供后续点击/输入引用。
- **描述检测目标**：`--detect "红色的球"` / `{ "detect": { "prompt": "红色的球", "minConf": 0.4, "occurrence": 0 } }`，内联解析等价于 `af detect desc`，坐标取命中框中心；适合按颜色/形状/物体描述定位非文本元素。
- **模板目标**：`--template <name>` / `{ "name": "save-btn", "threshold": 0.85, "occurrence": 0 }`，坐标取匹配框中心。
- **坐标目标**：`--x --y`（屏幕坐标，或相对窗口）。
- 解析失败时错误带 `details.candidates`（邻近可点击控件 / UIA 元素 / OCR 框 / 全量检测框 / 描述检测框 / 模板命中摘要），方便 AI 修复。
- 观察优先级：Win32 窗口/控件树 + UIA 元素树（结构化语义）→ OCR（任意渲染文本）→ YOLO 全量检测（图标/无文本按钮/自绘界面）→ YOLO 描述检测（按描述找任意目标，如「红色的球」）→ 模板匹配（已知稳定视觉锚点）→ 截图（交给 Agent 自身视觉）。都不默认每一步都跑，按命令参数或流程需要启用。
- **融合与去重**：UIA 元素与 Win32 控件常指向同一实际控件（可按矩形/父子关系/名称对齐），统一元素模型标 `sources: ["win32","uia"]`，不重复返回；动作仍走 AutoIt 输入（UIA 目前只做观察与定位，后续再评估 UIA Pattern 动作）。
- **不做应用特化**：不内置应用命令；应用经验进流程包。

## 5. 观察服务（daemon 内：OCR / 检测 / 模板 / 截图，UIA 由 AutoIt 执行）

- **截图**：由 AutoIt 捕获（`_ScreenCapture_Capture` / 多屏 GDI+，支持窗口矩形与区域裁剪），保存 PNG 到数据目录或指定路径，返回路径 + 原始坐标 + DPI。daemon 不做视觉推理，只负责裁切/缩放等轻量处理，Agent 需要时自行读图分析。
- **OCR**：本地 ONNX 模型（默认 RapidOCR / PP-OCR 系列：det + rec + cls），返回文本 + 矩形 + 置信度；支持中文/英文；模型热常驻，首次加载后不再等待。
- **目标检测（YOLO 系列）**：本地 ONNX，导出后用 `onnxruntime-node` 推理，用于无 Win32 控件或控件树稀疏的界面（Chrome/Electron/游戏）以及任意屏幕目标。两种模式：
  - **全量检测**：标准 YOLO（YOLOv8/v11 等，默认 UI 元素专项权重，可换通用目标检测权重）输出画面全部目标（button / input / icon / text / checkbox 等类别 + 矩形 + 置信度），经 NMS、类别白名单、阈值、最大数量过滤；高分屏/多屏用分块（tiling）+ 坐标还原，避免缩放丢小控件。
  - **指定描述检测**：开放词表 YOLO（YOLO-World / YOLOE）ONNX + 文本编码器（CLIP 文本塔）在 daemon 内编码提示词，支持任意描述提示（如「红色的球」「保存按钮」「红色圆点」）；提示词 embedding 做 LRU 缓存（同一描述只编码一次），也支持预置词表/prompt-free 模式省编码开销。返回按置信度排序的命中框，无匹配时返回空列表，不猜测。细粒度属性（颜色）不稳时，可用全量检测框裁剪 + 属性分析，或交 Agent 看截图兜底。
  - 统一参数：minConf、NMS IoU、最大命中数、模型选择（全量/描述分别配置权重）；置信度与坐标随结果返回；可限定窗口/区域裁剪。
- **UIA 查询**：由 AutoIt 执行器通过 COM（`IUIAutomation`，或 UIAutomation UDF）完成，daemon 负责参数校验、超时、结果裁剪（深度/数量上限）与融合。默认 ControlView，可选 RawView；返回 name、controlType、automationId、className、bbox、isEnabled、isOffscreen、可用 Pattern。注意：跨进程 COM 调用有延迟与超时风险，需设节点上限与超时；Chrome/Electron 需开启 accessibility 才暴露完整树；提权窗口无法从普通权限进程查询。`af doctor` 检查 UIAutomationCore 可用性。
- **模板匹配**：PNG 模板对截图做归一化互相关（金字塔多尺度，`TM_CCOEFF_NORMED`，默认阈值 0.85、可选 0.75–1.25 缩放范围、区域限定、返回前 N 个命中）。模板以流程包 `templates/` 为主（AI 在探索/生成流程时截取，导出时随 `.flowpack` 携带）；数据目录 `templates/` 仅放流程包外的临时/共享模板。支持 `af template capture --flow <id>` 从当前截图截取写入流程包。实现放 daemon（OpenCV JS/WASM 或纯 TS 向量化），不涉及 Win32。
- **运行时**：OCR/检测用 `onnxruntime-node`（CPU 或 DirectML GPU），模型文件放数据目录 `models/`，不提交仓库；**模型随安装包自动下载**——安装脚本或首次运行执行下载器，按 `models/manifest.json`（模型名、版本、URL、SHA-256、大小、许可证）拉取并校验后原子落位，失败可重试/断点；离线时提示并降级（OCR/描述检测不可用，其余照常）；Web 可配置路径/模型、启用/禁用、阈值、设备、预加载，显示下载状态/进度并可重试；提供状态（未加载/加载中/就绪/失败）与「截图 + 提示词」测试入口；文本编码器与检测器分开管理，缺任一时描述检测不可用但不影响全量检测与 OCR。
- 观察服务未就绪或失败时，`af` 返回明确错误码与提示，并优雅降级（截图/控件树/UIA 仍可用）。
- 坐标统一：截图、OCR、检测、模板结果统一到物理像素坐标，记录 DPI 与缩放，点击时换算。

## 6. 流程包（核心）

流程包 = 可版本化、可导入导出、可被 AI 阅读生成的自包含目录；分发为 `.flowpack`（zip）。

```
<id>/
  manifest.json     # 元数据、输入/输出 schema、权限、标签
  flow.yaml         # 步骤（人可读、可编辑）
  templates/        # AI 从截图截取并随流程沉淀的模板 PNG（被 flow 内 target.template 引用）
  assets/           # 可选：模板文本、图片等（v1 不执行自定义代码）
  README.md
```

**manifest.json 示例**

```json
{
  "schemaVersion": 1,
  "id": "examples.save-text-file",
  "name": "把一段文本保存为文件",
  "version": "1.0.0",
  "status": "active",
  "description": "打开记事本，写入文本内容，另存到指定路径。",
  "inputs": [
    { "name": "text", "type": "string", "required": true, "description": "要保存的内容" },
    { "name": "path", "type": "string", "required": true, "description": "目标完整路径" }
  ],
  "outputs": [
    { "name": "file", "type": "path", "value": "{{ inputs.path }}" }
  ],
  "permissions": ["L1", { "level": "L2", "action": "process.start", "target": "notepad.exe" }],
  "tags": ["file", "notepad"],
  "requires": { "os": ">=10" }
}
```

**flow.yaml 示例（步骤 DSL）**

```yaml
steps:
  - id: open
    action: process.start
    with: { path: notepad.exe }
  - id: win
    action: wait.for
    with:
      for: window
      match: { process: notepad.exe, titleRegex: "记事本|Notepad" }
      timeoutMs: 8000
    save: { windowId: hwnd }
  - id: write
    action: set-text
    with:
      target: { window: "{{ steps.win.windowId }}" }
      text: "{{ inputs.text }}"
  - id: save
    action: key
    with: { target: "{{ steps.win.windowId }}", keys: ctrl+s }
  - id: dlg
    action: wait.for
    with:
      for: window
      match: { titleRegex: "另存为|Save As" }
      timeoutMs: 8000
    save: { windowId: hwnd }
  - id: filename
    action: set-text
    with:
      target:
        window: "{{ steps.dlg.windowId }}"
        control: { class: Edit, index: 0 }
      text: "{{ inputs.path }}"
  - id: confirm
    action: click
    with:
      target:
        window: "{{ steps.dlg.windowId }}"
        control: { class: Button, textRegex: "保存|Save" }
  - id: done
    action: wait.for
    with: { for: file-exists, path: "{{ inputs.path }}", timeoutMs: 5000 }
```

**DSL 约定**
- `action` 与 CLI 原语同名，引擎直接复用原语实现，不经过 shell。
- 目标也可用 OCR / 检测 / 描述检测 / 模板：
  - `target: { ocr: { textRegex: "保存" } }`
  - `target: { element: { id: "{{ steps.obs.elements.3.id }}" } }`（`obs` 为前面的 `observe` 步骤）
  - `target: { template: { name: "save-btn", threshold: 0.85 } }`
  - `target: { detect: { prompt: "红色的球", minConf: 0.4, occurrence: 0 } }`（指定描述检测）
- 变量：`{{ inputs.<name> }}`、`{{ steps.<id>.<field> }}`；不做任意表达式求值。
- 每步字段：`id`、`action`、`with`、`when`、`retry: {attempts, delayMs}`、`onError: fail|continue`、`save`、`expect`（内联断言）。
- 目标也可用 UIA：`target: { uia: { nameRegex: "保存", controlType: "Button" } }`；`expect` 可断言 UIA 状态。
- 组合：`action: flow.call`。
- 权限：流程包声明的 `permissions` 是所需上界，运行时仍受本机配置约束。
- 存储：默认 `%APPDATA%\autoit-flow\flows\<id>\`；可用环境变量 `AF_HOME` 改数据目录。版本递增保留历史。

**AI 动态复用闭环**
1. `af flow list --status active` 查可用流程；有则 `af flow show` 看输入后 `af flow run`。
2. 没有流程就用原子命令完成，轨迹自动落盘。
3. 成功后 `af flow new --from-trace <id>` 生成草稿；AI 把写死内容换成 `inputs`、补等待与断言、写清名称/描述/标签；需要视觉锚点时用 `af template capture --flow <id>` 截取模板放入流程包 `templates/`；`af flow validate` 通过后 `af flow save`。
4. 失败时 `af flow run` 返回失败步骤、错误码、候选目标与上下文；AI 可修复并保存新版本，或回退到原子命令。
5. 用户在 Web 审阅草稿、启用/停用/编辑；状态区分 `draft` 与 `active`。

## 7. Web 配置（daemon 内置）

- 绑定 `127.0.0.1`，启动/首次访问带 token（写入数据目录）；REST API 与 CLI 共用同一套实现。
- 页面：
  - **总览**：daemon 状态、AutoIt 版本/路径、UIAutomationCore 可用性、观察服务加载状态、最近执行。
  - **设置**：AutoIt 路径、数据目录、默认超时、输出格式、daemon 端口。
  - **权限**：L0/L1/L2 默认策略、白名单（命令/流程/程序）、需确认动作列表。
  - **观察服务**：UIA 配置（启用、视图 control/raw、最大深度、最大节点、超时），OCR 配置，YOLO 检测配置（全量检测权重、开放词表 YOLO-World/YOLOE 权重 + 文本编码器；路径、启用、阈值、NMS、设备、预加载；全量/描述两种测试入口），模板库（以流程包为主：按流程浏览/替换/测试匹配，手工上传/截取为辅助），状态与截图 + 提示词测试。
  - **流程库**：列表、状态、查看/编辑 flow.yaml、验证、带输入运行、导入导出 `.flowpack`、删除、版本历史，以及流程内模板管理。
  - **执行记录**：时间线、每步请求/响应/耗时/截图/OCR 与检测结果、失败定位、导出轨迹供 AI 总结；SSE 实时刷新。
  - **急停**：等价 `af stop`。
- 第一版不做可视化流程编辑器（表单化后续）。

## 8. 安全与权限

- **L0 只读**：枚举、读文本、UIA 查询、截图、OCR/检测/模板查询、等待。
- **L1 窗口内输入**：激活/点击/输入/按键，需解析到明确目标窗口（坐标点击需声明窗口或标记为屏幕级）；可配置为需确认。
- **L2 系统级**：启动/结束进程、后续脚本执行 —— 默认拒绝并返回 `NEEDS_APPROVAL`（退出码 3），只能通过 Web 白名单或 `af approve` 授权，AI 不能自我批准。
- 每次调用写审计轨迹（JSONL，含参数、结果、耗时、traceId、截图引用）。
- `af stop` 急停；每个动作带超时；daemon 崩溃后 CLI 自动重启。

## 9. 里程碑

- **P0 技术验证（1–2 天）**：AutoIt 窗口/Win32 控件树质量（Notepad / 资源管理器 / 自绘应用对照）；AutoIt 调 UIA COM 查询 WPF/Chrome/Electron 的覆盖率与延迟（含超时/节点上限）；AutoIt 截图（多屏/DPI）→ Node；RapidOCR ONNX、YOLO 检测（全量 + 指定描述，含文本编码与延迟）、模板匹配在 Windows 跑通并测延迟；daemon 骨架 + CLI→daemon HTTP + AutoIt spawn 延迟。
- **P1 daemon + CLI 骨架**：daemon 生命周期与 API、输出契约、错误码、`help/schema/guide/doctor`、config、trace；L0/L1 命令。
- **P2 观察与可靠性**：`af observe` 快照、选择器解析与候选提示、重试/超时、`af stop`、长文本剪贴板、截图、权限执行；OCR 接入（`af ocr read` / `wait for --ocr`）。
- **P3 观察服务完善**：UIA 查询接入与 Win32/UIA 融合去重（`af ui query`、`af observe --with-uia`）、YOLO 全量/描述检测接入（`af detect all|desc`、分块与坐标还原、提示词 embedding 缓存）、模板匹配（`af template *`）、模板库与流程包模板、管理 API/Web 页、降级策略、坐标/DPI 统一。
- **P4 流程包 v1**：schema 与校验器、导入导出 `.flowpack`、`flow list/show/run`、流程引擎（变量、save、retry、onError、flow.call、dry-run、UIA/OCR/检测/模板目标）、`flow new --from-trace`。
- **P5 Web 配置**：总览/设置/权限/观察服务/流程库/执行记录/急停，SSE。
- **P6 闭环打磨与发布**：AI 使用指南、评测集、文档、npm 打包（含 Web 静态资源与模型自动下载清单/脚本）、可选 MCP 适配层。

## 10. 仓库结构（建议）

```
autoit-flow/
  PLAN.md
  package.json / tsconfig.json
  src/
    cli/            # 命令定义、参数解析、输出
    daemon/         # HTTP API、生命周期、单实例、SSE、路由
    schema/         # zod：参数、流程包
    executor/       # spawn/session AutoIt、请求响应、编码
    engine/         # 流程执行器、变量、重试、停止
    observe/        # 截图处理、OCR、YOLO 检测（全量/指定描述）、模板匹配、UIA 结果融合、加载/管理
    store/          # config / flows / traces / templates / daemon 状态
    server/         # REST 路由
    web/            # React SPA
  executor/         # AutoIt 侧（全部桌面能力）
    dispatch.au3
    lib/            # json.au3、截图/多屏、通用工具
    commands/       # window / control / uia / input / screen / process
  schemas/          # flowpack.schema.json 等
  examples/flows/
  tests/
  docs/
```

## 11. 评测

- 任务集：15–30 个通用桌面任务（文件/对话框/表单/浏览器窗口等，作为测试夹具）。
- 指标：首次成功率、流程回放成功率、修复后成功率、步数、token、端到端耗时、OCR/检测/模板调用占比、截图返回次数、人工干预次数。
- 对比：纯坐标操作 vs 本项目「控件树 + OCR/检测/模板」结构化观察；每次 AI 操作 vs 流程包回放。

## 12. 风险

- 自绘应用控件树稀疏 → UIA（若开启 accessibility）+ OCR + 检测 + 模板兜底；语义判断依赖 Agent 自己看截图，需控制截图返回大小/次数以省 token。
- **UIA 的代价**：跨进程 COM 查询慢、可能卡死，需超时与节点上限；Chrome/Electron 默认不暴露完整无障碍树（需启动参数/设置）；提权窗口不可查；UIA/Win32 元素可能重复 → 需融合去重与降级。
- Win32 控件定位更依赖 class/ID/文本，跨版本/跨语言更易漂移 → 候选提示、流程版本化、UIA/OCR/模板兜底。
- 模板对主题/缩放/DPI 敏感 → 阈值、多尺度、区域限定、重复匹配；流程可存多个候选模板；版本变化时由 AI 重新截取模板并随流程包更新。
- 模型体积与推理速度（CPU 慢）→ 模型常驻、按需加载、DirectML、阈值与区域裁剪。
- YOLO 全量检测在 4K/多屏下延迟与误检 → 区域裁剪/分块、阈值与类别过滤、结果上限、按需调用。
- YOLO 许可证（Ultralytics 系为 AGPL）与权重来源 → 选型与分发前确认许可，自动下载不改变许可义务；记录模型来源/版本/SHA-256，可换同架构权重或 YOLOX/RT-DETR 等替代。
- 模型自动下载依赖网络与托管源 → 校验 SHA-256、失败重试/断点、离线降级提示、下载器可重复执行；模型清单与代码同版本发布。
- 指定描述检测的歧义与细粒度属性（颜色/形状）稳定性 → 清晰提示词、阈值与 top-N 候选、embedding 缓存；仍不稳时回退全量检测 + 属性分析或 Agent 看截图；无匹配明确返回空。
- AutoIt 编译 exe 易被 AV 误报 → 分发解释器 + 源码，检测本机 AutoIt。
- daemon 单点故障 → CLI 自动拉起 + 健康检查 + 结构化错误。
- 提示注入与误操作 → 权限分级、白名单、草稿态、审计。
- 流程包由 AI 生成可能有隐蔽错误 → validate + 草稿审阅 + 评测集。

## 13. 已确认（v6 收尾）

1. 数据目录默认 `%APPDATA%\autoit-flow\`（模型 `models/`、流程 `flows/`、模板 `templates/`、轨迹等），可用 `AF_HOME` 覆盖。
2. 模板由 AI 在探索/生成流程时从截图截取，随流程包 `templates/` 沉淀并随 `.flowpack` 分发；Web/手工维护作为辅助。
