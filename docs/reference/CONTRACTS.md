# AutoIt Flow 实现契约

AutoIt Flow 是对外的 **Python API 库**（`autoit_flow`），核心没有 CLI、HTTP daemon 或内部服务端口。
可选的常驻热 Runtime 通过 `autoit_flow.remote_daemon` 与 `remotefunc` 按需启动，默认不运行。
本文件记录模块边界、数据约定与 AutoIt 执行器协议，供开发者和测试维护者参考。规划见 [PLAN.md](../../PLAN.md)。

## 1. 目录与职责

| 路径 | 职责 |
| --- | --- |
| `src/autoit_flow/runtime.py` | `Runtime` 对象、命名空间 API、生命周期、按需创建 AutoIt 执行器、轨迹记录 |
| `src/autoit_flow/handlers.py` | 窗口/进程/输入/屏幕/等待/UIA 等动作处理函数与公共观察入口 |
| `src/autoit_flow/image.py`、`ocr.py` | 图像信息/取色/连通域查找与 RapidOCR（PaddleOCR ONNX）适配 |
| `src/autoit_flow/detect.py` | YOLO11n ONNX 模型下载/缓存、预处理、推理与 NMS 解码 |
| `src/autoit_flow/layout.py` | ImgL 风格语义布局：在 RapidOCR 之上用边框/对比色块/均匀性等几何启发式分类窗口与按钮/输入框/标签/文本元素，生成元素 ID |
| `src/autoit_flow/remote.py` | 可选热 Runtime 客户端（HTTP/JSON RPC，`RemoteRuntime`/`connect`） |
| `src/autoit_flow/remote_service.py`、`remote_daemon.py` | 热 Runtime 服务端（基于 `remotefunc` 的 `@shared` 与 HTTP 服务器）及 `python -m autoit_flow.remote_daemon` 入口 |
| `src/autoit_flow/selector.py`、`permissions.py` | 选择器解析、窗口匹配、L2 权限白名单 |
| `src/autoit_flow/config.py`、`traces.py`、`errors.py` | 配置、轨迹、`AfError` 错误模型 |
| `src/autoit_flow/executor.py`、`au3/**` | AutoIt 执行器客户端与随包分发的 `.au3` 脚本 |
| `src/autoit_flow/_vcrt.py`、`_vendor/msvcrt/**` | Windows 下预加载随包的 VC++ x64 运行库 DLL（ONNX Runtime 用），避免依赖系统 VC++ Redistributable |
| `tests/python/**` | Python 单元/组件测试（不依赖真实 AutoIt 的用例使用临时数据目录） |

## 2. Runtime 与错误约定

- 入口：`from autoit_flow import Runtime`。`Runtime(data_dir=..., autoit_path=..., config=...)`
  支持 `with` 上下文；退出时关闭执行器并结束等待事件。
- 公共命名空间：`windows`、`process`、`screen`、`cursor`、`input`、`clipboard`、`wait`、
  `uia`、`image`、`ocr`、`detect`、`layout`、`config`、`traces`（别名 `trace`），以及
  `doctor()`、`observe(...)`、`ping()`、`call(action, args)`。
- 所有返回值为可 JSON 序列化的 Python 数据，字段名使用 camelCase：
  `screen.shot` → `{ path, x, y, width, height, ... }`；`ocr.find` → `{ found, x, y, screenX,
  screenY, bbox, matches, ... }`；`ocr.find().matches[]` 每项含 `text`（所在整行）、`lineText`、
  `match`（命中的子串）、`bbox`，有原点时另含 `screenX/screenY/screenBbox`；`image.find` →
  `{ found, imageX, imageY, screenX, screenY, bbox,
  matchedComponent, ... }`；`detect.find` → `{ width, height, model, found, count, detections[] }`。
  `layout.analyze` → `{ id, image, width, height, origin?, windows[], elements[], ocrBoxes[],
  metadata }`；每个元素含 `id`、`type`（`button`/`iconButton`/`input`/`label`/`text`）、`text`、
  `bbox`、`imageX/imageY`、`clickable`、`confidence`、`windowId`，`input` 可带 `label`；有屏幕原点时
  附 `screenX/screenY/screenBbox`，`x/y` 别名优先屏幕坐标。`layout.find` → `{ found, occurrence,
  total, matches[], ... }` 并带最佳元素字段。元素 ID 为 `<traceId 前 8 位>:<type>-<序号>`。
- `uia.query` → `{ hwnd, view, root, nodeCount, truncated, timedOut, maxDepth, maxNodes, elapsedMs }`；
  `root` 为只读 UIA 节点树（`name`、`controlType`、`controlTypeId`、`localizedControlType`、
  `automationId`、`className`、`x`/`y`/`width`/`height`、`enabled`、`offscreen`、`keyboardFocusable`、
  `hasKeyboardFocus`、`processId`、`depth`，有值时附 `value`，子节点在 `children[]`）。
  `observe(with_uia=True)` 会把同一结果写入快照的 `uia` 字段。
  `observe(with_ocr=True)` 把 `ocr.read` 结果写入 `ocr` 字段；`observe(with_layout=True)` 把布局场景写入
  `layout` 字段、把元素列表写入 `elements` 字段，并登记元素 ID（快照带 `snapshotId`）。两者共用一次截图。
  `input.click(element=<元素>)` 或 `input.click(element_id="<id>")` 按元素的 `screenX/screenY` 点击；
  未登记 ID 抛 `TARGET_NOT_FOUND`，元素缺少屏幕坐标抛 `USAGE_ERROR`。
  `windows.list/info` 的窗口记录含 `x/y/width/height/rect`、`pid/class/title/visible/active`；
  `process` 在低完整性进程查询更高完整性窗口时可能为空，应回退到 `title/class/pid/hwnd`。
- 错误统一抛出 `AfError(code, message, hint?, details?)`。错误码：`USAGE_ERROR`、
   `TARGET_NOT_FOUND`、`TARGET_NOT_UNIQUE`、`TIMEOUT`、`NEEDS_APPROVAL`、
   `CONFIG_ERROR`、`EXECUTOR_ERROR`、`OBSERVE_UNAVAILABLE`、`MODEL_DOWNLOAD_ERROR`、
   `DETECT_ERROR`、`DEPENDENCY_ERROR`、`INTERNAL_ERROR`、`UIPI_BLOCKED`、`REMOTE_UNAVAILABLE`、
   `REMOTE_ERROR`、`REMOTE_UNSUPPORTED`。
- `input.click/move/key/type` 会预检目标窗口与 Runtime 的完整性级别；目标更高时抛
  `UIPI_BLOCKED`，不会静默发送失败。需要在正常（Medium 或更高）交互式桌面会话中启动热 Runtime
  daemon，或被沙箱降为 Low 的进程只能驱动同为 Low 的窗口。
- 每个动作写入 `<数据目录>/traces/`；`Runtime.last_trace_id` 指向最近一次调用，
  `traces.recent(limit)` 与 `traces.show(trace_id)` 读取。

## 3. 数据目录

数据目录由 `AF_HOME` 决定，缺省 `%APPDATA%\autoit-flow`。包含：

- `config.json`：用户配置（超时、AutoIt 路径、权限白名单等）。
- `traces/`、`screenshots/`、`logs/`、`templates/`、`models/`：运行产物与预留目录；
  `models/` 缓存自动下载的 YOLO ONNX 权重（下载时先写 `.part` 临时文件，校验后原子替换）。

## 4. AutoIt 执行器协议

- Python 客户端在 `<tmpDir>` 下写 `request.json`（UTF-8，无 BOM），调用
  `<autoit.exe> /ErrorStdOut <dispatch.au3> request.json`，等待进程退出后读取 `response.json`，
  并受超时控制（超时会结束进程并返回 `TIMEOUT`）。
- 单次调用 = 一个 AutoIt 子进程（不维持常驻会话）。请求/响应字段与旧版保持一致：
  `{ id, command, params }` → `{ id, ok, data?, error? }`。
- 编码统一 UTF-8；日志不得写入 stdout；参数校验失败返回 `USAGE_ERROR`，目标不存在返回
  `TARGET_NOT_FOUND`，执行失败返回 `EXECUTOR_ERROR`。
- 命令包括：`ping`、`window.list/info/activate/close/show/move/tree`、`uia.query`、`screen.capture`、
  `cursor.position`、`input.click/move/drag/key/type`、`input.settext`、`clipboard.get/set`、
  `process.list/start/kill`、`wait.for`、`window.capture` 等；对应客户端封装在
  `handlers.py` 与 `Runtime` 命名空间中。
- Python 侧的观察命令（不经 AutoIt 执行器）：`ocr.read/find`、`image.*`、`template.*`、`detect.*`、
  `layout.analyze/find`、`observe` 等。
- UIA 查询直接使用 `IUIAutomation` COM 接口（`ControlViewWalker`/`ContentViewWalker`/`RawViewWalker`），
  不使用缓存请求；遍历受 `depth`/`maxNodes`/`timeoutMs` 限制，返回 `truncated`/`timedOut` 标记。
  对 `Chrome_WidgetWin*` 窗口，执行器等待上限为 8 秒；若执行器超时，`uia.query` 返回
  `root=None`、`nodeCount=0`、`truncated=true`、`timedOut=true` 和 `error`/`hint` 的空结果，
  不抛 `TIMEOUT`；其他窗口超时仍按原协议抛错。

## 5. 可选热 Runtime（remotefunc）

- 核心库仍是无 daemon 的 Python API。可选模块 `remote.py`/`remote_service.py`/`remote_daemon.py` 提供
  `python -m autoit_flow.remote_daemon [--port N] [--data-dir PATH] [--autoit PATH]` 守护进程，在进程内持有
  一个 `Runtime`；必须以交互式桌面会话运行。服务端用 `remotefunc` 的 `@shared` 注册并启动 HTTP 服务器
  （仅 loopback），对外只暴露 `autoit_flow.remote_service.rpc_invoke`。
- 客户端 `autoit_flow.remote.connect(host=..., port=..., timeout=...)` 使用同一 HTTP/JSON 协议，发送
  `{function: "autoit_flow.remote_service.rpc_invoke", args: [namespace, method, args, kwargs], kwargs: {}}`，
  服务端返回 `{ok: true, result}` 或 `{ok: false, error: {code, message?, hint?, details?}}`。客户端单次超时
  默认 120 秒，可配；不依赖 `remotefunc` 的客户端（其固定 30 秒超时不足）。`function` 名称在
  `remote_service.RPC_FUNCTION` 与客户端常量间保持一致。
- 客户端命名空间方法与本地 `Runtime` 相同（由服务端执行真实 API 方法），`__runtime__` 代理 Runtime 级方法、
  属性，`__remote__` 提供 `health`/`shutdown`；`close()`/`with` 只断开客户端，`shutdown()` 才停止守护进程。
  服务端用锁串行执行调用；长调用阻塞其他客户端。
- 仅支持 JSON 可序列化的参数/返回值：回调参数在客户端 JSON 序列化失败时抛 `USAGE_ERROR`；返回生成器、
  `WatchHandle` 等不可序列化结果时服务端返回 `REMOTE_UNSUPPORTED`。
- 传输失败返回 `REMOTE_UNAVAILABLE`，客户端超时返回 `TIMEOUT`；依赖缺失时 `serve()` 抛
  `DEPENDENCY_ERROR`。`remotefunc` 无认证且协议接受 pickle 回退，只应在本机可信环境使用，不得暴露端口。

## 6. 权限与安全

- `process.start` / `process.kill` 属于 L2：目标进程名/可执行路径必须在
  `config.permissions.l2Allowlist` 中，否则抛出 `NEEDS_APPROVAL`。
- `Runtime.config.allow_l2(*entries)` 是显式授权入口；其余 `config.set(...)` 校验配置键。

## 7. 代码复用约定

- 库本身不提供流程引擎、YAML/JSON flow pack、`Runtime.flows` 或 `flow.*` 动作。
- 重复操作由使用方写成 Python 函数/模块（建议放在主项目的固定子项目目录
  `autoit-flow/automation/`，模板、脚本、文档分别放在 `autoit-flow/templates/`、
  `autoit-flow/scripts/`、`autoit-flow/docs/`），规范见
  [Agent skill](../skills/autoit-flow/SKILL.md) 与 `examples/reusable_functions.py`：
  单职责、`af: Runtime` 首参、语义参数、超时重试、结构化返回、组合复用。
- 函数之间只通过参数与返回值传递数据，不提供隐式数据链或独立运行器。

## 8. 测试与构建

- 安装：`python -m pip install -e .`（热 Runtime 的 `remotefunc` 已是常规依赖）。构建与包数据由 `pyproject.toml` 管理
  （`au3/**/*.au3` 与 `resources/**/*` 随包分发）。
- 测试：`$env:PYTHONPATH="src"; python -m unittest discover -s tests/python -v`。
  未安装 `remotefunc` 时，依赖真实 `remotefunc` 服务端的测试自动跳过；客户端协议测试不依赖它。
- 真实桌面验证需在交互式 Windows 会话中运行，并允许用测试脚本启动/关闭目标应用；
  历史测试报告见 [测试报告](../testing/TEST-REPORT.md)。
