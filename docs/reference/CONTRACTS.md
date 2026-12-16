# AutoIt Flow 实现契约

AutoIt Flow 是对外的 **Python API 库**（`autoit_flow`），没有 CLI、HTTP daemon 或内部服务端口。
本文件记录模块边界、数据约定与 AutoIt 执行器协议，供开发者和测试维护者参考。规划见 [PLAN.md](../../PLAN.md)。

## 1. 目录与职责

| 路径 | 职责 |
| --- | --- |
| `src/autoit_flow/runtime.py` | `Runtime` 对象、命名空间 API、生命周期、按需创建 AutoIt 执行器、轨迹记录 |
| `src/autoit_flow/handlers.py` | 窗口/进程/输入/屏幕/等待等动作处理函数与公共观察入口 |
| `src/autoit_flow/flows.py` | 流程模板、输入转换、校验、流程存储/导入导出、执行引擎 |
| `src/autoit_flow/image.py`、`ocr.py` | 图像信息/取色/连通域查找与 Windows OCR 适配 |
| `src/autoit_flow/selector.py`、`permissions.py` | 选择器解析、窗口匹配、L2 权限白名单 |
| `src/autoit_flow/config.py`、`traces.py`、`errors.py` | 配置、轨迹、`AfError` 错误模型 |
| `src/autoit_flow/executor.py`、`au3/**` | AutoIt 执行器客户端与随包分发的 `.au3` 脚本 |
| `src/autoit_flow/resources/ocr/windows-ocr.ps1` | Windows OCR 脚本 |
| `tests/python/**` | Python 单元/组件测试（不依赖真实 AutoIt 的用例使用临时数据目录） |

## 2. Runtime 与错误约定

- 入口：`from autoit_flow import Runtime`。`Runtime(data_dir=..., autoit_path=..., config=...)`
  支持 `with` 上下文；退出时关闭执行器并结束等待事件。
- 公共命名空间：`windows`、`process`、`screen`、`cursor`、`input`、`clipboard`、`wait`、
  `image`、`ocr`、`config`、`flows`（别名 `flow`）、`traces`（别名 `trace`），以及
  `doctor()`、`observe(...)`、`ping()`、`call(action, args)`。
- 所有返回值为可 JSON 序列化的 Python 数据，字段名使用 camelCase（与流程模板一致）：
  `screen.shot` → `{ path, x, y, width, height, ... }`；`ocr.find` → `{ found, x, y, screenX,
  screenY, bbox, matches, ... }`；`image.find` → `{ found, imageX, imageY, screenX, screenY, bbox,
  matchedComponent, ... }`。
- 错误统一抛出 `AfError(code, message, hint?, details?)`。错误码：`USAGE_ERROR`、
  `TARGET_NOT_FOUND`、`TARGET_NOT_UNIQUE`、`TIMEOUT`、`NEEDS_APPROVAL`、`FLOW_INVALID`、
  `CONFIG_ERROR`、`EXECUTOR_ERROR`、`OBSERVE_UNAVAILABLE`、`INTERNAL_ERROR`。
- 每个动作写入 `<数据目录>/traces/`；`Runtime.last_trace_id` 指向最近一次调用，
  `traces.recent(limit)` 与 `traces.show(trace_id)` 读取。

## 3. 数据目录

数据目录由 `AF_HOME` 决定，缺省 `%APPDATA%\autoit-flow`。包含：

- `config.json`：用户配置（超时、AutoIt 路径、OCR 语言、权限白名单等）。
- `flows/<id>/`：已保存的流程包（`manifest.json`、`flow.yaml` 等）。
- `traces/`、`screenshots/`、`logs/`、`templates/`、`models/`：运行产物与预留目录。

## 4. AutoIt 执行器协议

- Python 客户端在 `<tmpDir>` 下写 `request.json`（UTF-8，无 BOM），调用
  `<autoit.exe> /ErrorStdOut <dispatch.au3> request.json`，等待进程退出后读取 `response.json`，
  并受超时控制（超时会结束进程并返回 `TIMEOUT`）。
- 单次调用 = 一个 AutoIt 子进程（不维持常驻会话）。请求/响应字段与旧版保持一致：
  `{ id, command, params }` → `{ id, ok, data?, error? }`。
- 编码统一 UTF-8；日志不得写入 stdout；参数校验失败返回 `USAGE_ERROR`，目标不存在返回
  `TARGET_NOT_FOUND`，执行失败返回 `EXECUTOR_ERROR`。
- 命令包括：`ping`、`window.list/info/activate/close/show/move/tree`、`screen.capture`、
  `cursor.position`、`input.click/move/drag/key/type`、`input.settext`、`clipboard.get/set`、
  `process.list/start/kill`、`wait.for`、`window.capture` 等；对应客户端封装在
  `handlers.py` 与 `Runtime` 命名空间中。

## 5. 权限与安全

- `process.start` / `process.kill` 属于 L2：目标进程名/可执行路径必须在
  `config.permissions.l2Allowlist` 中，否则抛出 `NEEDS_APPROVAL`。
- `Runtime.config.allow_l2(*entries)` 是显式授权入口；其余 `config.set(...)` 校验配置键。
- 流程导入（`.flowpack` zip）必须拒绝路径穿越、非法流程 id 与不合法 manifest；流程 id
  只允许字母数字、`-`、`_`、`.`，并拒绝 Windows 保留名。

## 6. 流程契约

- 流程包目录含 `manifest.json`（`schemaVersion=1`、`id`、`name`、`version`、`status`、
  `inputs`）与 `flow.yaml`（`steps`、`outputs`）。步骤字段：`id`、`action`、`with`、`save`、
  `when`、`retry`、`expect`、`onError`。
- 模板：`{{ inputs.<name> }}`、`{{ steps.<id>.<field> }}`，整串模板保持原类型，嵌入字符串
  转换文本；支持字典/列表递归解析与数组索引。`dry_run` 只解析输入与模板不执行动作。
- 执行：按顺序执行步骤，支持 `when` 跳过、`retry`、`expect`、`onError: continue`；`flow.call`
  以 `{ flowId, inputs }` 调用子流程并检测循环引用。
- 流程存储：`flows.save/validate/list/show/delete/export/import_pack`；
  `export` 生成 zip `.flowpack`，`import_pack` 校验并写入数据目录。

## 7. 测试与构建

- 安装：`python -m pip install -e .`；构建与包数据由 `pyproject.toml` 管理
  （`au3/**/*.au3` 与 `resources/**/*` 随包分发）。
- 测试：`$env:PYTHONPATH="src"; python -m unittest discover -s tests/python -v`。
- 真实桌面验证需在交互式 Windows 会话中运行，并允许用测试脚本启动/关闭目标应用；
  历史测试报告见 [测试报告](../testing/TEST-REPORT.md)。
