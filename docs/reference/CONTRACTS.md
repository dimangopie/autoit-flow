# AutoIt Flow 实现契约

AutoIt Flow 是对外的 **Python API 库**（`autoit_flow`），没有 CLI、HTTP daemon 或内部服务端口。
本文件记录模块边界、数据约定与 AutoIt 执行器协议，供开发者和测试维护者参考。规划见 [PLAN.md](../../PLAN.md)。

## 1. 目录与职责

| 路径 | 职责 |
| --- | --- |
| `src/autoit_flow/runtime.py` | `Runtime` 对象、命名空间 API、生命周期、按需创建 AutoIt 执行器、轨迹记录 |
| `src/autoit_flow/handlers.py` | 窗口/进程/输入/屏幕/等待/UIA 等动作处理函数与公共观察入口 |
| `src/autoit_flow/image.py`、`ocr.py` | 图像信息/取色/连通域查找与 RapidOCR（PaddleOCR ONNX）适配 |
| `src/autoit_flow/detect.py` | YOLO11n ONNX 模型下载/缓存、预处理、推理与 NMS 解码 |
| `src/autoit_flow/selector.py`、`permissions.py` | 选择器解析、窗口匹配、L2 权限白名单 |
| `src/autoit_flow/config.py`、`traces.py`、`errors.py` | 配置、轨迹、`AfError` 错误模型 |
| `src/autoit_flow/executor.py`、`au3/**` | AutoIt 执行器客户端与随包分发的 `.au3` 脚本 |
| `src/autoit_flow/_vcrt.py`、`_vendor/msvcrt/**` | Windows 下预加载随包的 VC++ x64 运行库 DLL（ONNX Runtime 用），避免依赖系统 VC++ Redistributable |
| `tests/python/**` | Python 单元/组件测试（不依赖真实 AutoIt 的用例使用临时数据目录） |

## 2. Runtime 与错误约定

- 入口：`from autoit_flow import Runtime`。`Runtime(data_dir=..., autoit_path=..., config=...)`
  支持 `with` 上下文；退出时关闭执行器并结束等待事件。
- 公共命名空间：`windows`、`process`、`screen`、`cursor`、`input`、`clipboard`、`wait`、
  `uia`、`image`、`ocr`、`detect`、`config`、`traces`（别名 `trace`），以及
  `doctor()`、`observe(...)`、`ping()`、`call(action, args)`。
- 所有返回值为可 JSON 序列化的 Python 数据，字段名使用 camelCase：
  `screen.shot` → `{ path, x, y, width, height, ... }`；`ocr.find` → `{ found, x, y, screenX,
  screenY, bbox, matches, ... }`；`image.find` → `{ found, imageX, imageY, screenX, screenY, bbox,
  matchedComponent, ... }`；`detect.find` → `{ width, height, model, found, count, detections[] }`。
- `uia.query` → `{ hwnd, view, root, nodeCount, truncated, timedOut, maxDepth, maxNodes, elapsedMs }`；
  `root` 为只读 UIA 节点树（`name`、`controlType`、`controlTypeId`、`localizedControlType`、
  `automationId`、`className`、`x`/`y`/`width`/`height`、`enabled`、`offscreen`、`keyboardFocusable`、
  `hasKeyboardFocus`、`processId`、`depth`，有值时附 `value`，子节点在 `children[]`）。
  `observe(with_uia=True)` 会把同一结果写入快照的 `uia` 字段。
- 错误统一抛出 `AfError(code, message, hint?, details?)`。错误码：`USAGE_ERROR`、
   `TARGET_NOT_FOUND`、`TARGET_NOT_UNIQUE`、`TIMEOUT`、`NEEDS_APPROVAL`、
   `CONFIG_ERROR`、`EXECUTOR_ERROR`、`OBSERVE_UNAVAILABLE`、`MODEL_DOWNLOAD_ERROR`、
   `DETECT_ERROR`、`DEPENDENCY_ERROR`、`INTERNAL_ERROR`。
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
- UIA 查询直接使用 `IUIAutomation` COM 接口（`ControlViewWalker`/`ContentViewWalker`/`RawViewWalker`），
  不使用缓存请求；遍历受 `depth`/`maxNodes`/`timeoutMs` 限制，返回 `truncated`/`timedOut` 标记。

## 5. 权限与安全

- `process.start` / `process.kill` 属于 L2：目标进程名/可执行路径必须在
  `config.permissions.l2Allowlist` 中，否则抛出 `NEEDS_APPROVAL`。
- `Runtime.config.allow_l2(*entries)` 是显式授权入口；其余 `config.set(...)` 校验配置键。

## 6. 代码复用约定

- 库本身不提供流程引擎、YAML/JSON flow pack、`Runtime.flows` 或 `flow.*` 动作。
- 重复操作由使用方写成 Python 函数/模块（建议放在主项目的固定子项目目录
  `autoit-flow/automation/`，模板、脚本、文档分别放在 `autoit-flow/templates/`、
  `autoit-flow/scripts/`、`autoit-flow/docs/`），规范见
  [Agent skill](../skills/autoit-flow/SKILL.md) 与 `examples/reusable_functions.py`：
  单职责、`af: Runtime` 首参、语义参数、超时重试、结构化返回、组合复用。
- 函数之间只通过参数与返回值传递数据，不提供隐式数据链或独立运行器。

## 7. 测试与构建

- 安装：`python -m pip install -e .`；构建与包数据由 `pyproject.toml` 管理
  （`au3/**/*.au3` 与 `resources/**/*` 随包分发）。
- 测试：`$env:PYTHONPATH="src"; python -m unittest discover -s tests/python -v`。
- 真实桌面验证需在交互式 Windows 会话中运行，并允许用测试脚本启动/关闭目标应用；
  历史测试报告见 [测试报告](../testing/TEST-REPORT.md)。
