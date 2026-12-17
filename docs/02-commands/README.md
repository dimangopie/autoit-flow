# 02 API 与观察

本章说明 Python Runtime 的命名空间、观察原语与“观察 → 坐标 → 动作”的函数传参写法。
项目只提供 Python API，没有 CLI；所有调用都在当前 Python 进程内完成，执行经临时 AutoIt 子进程完成。

## 1. 基本约定

```python
from autoit_flow import Runtime, AfError, __version__

with Runtime() as af:
    result = af.windows.list(visible_only=True)
```

- 方法返回 `dict`/`list` 数据（失败时抛出 `autoit_flow.AfError`，含 `code`、`message`、`hint`、`details`）。
- 每次动作都会写入轨迹；`af.last_trace_id` 保存最近一次 trace id，可用
  `af.traces.recent()`、`af.traces.show(trace_id)` 排查。
- 路径建议使用绝对路径；坐标和截图均为**物理屏幕像素**。
- 选择器通用参数：`hwnd`、`process`/`process_name`、`title`、`class_name`/`class_`、`index`。
  完整方法清单可通过 `af.action_names()` 查看（共 50 个动作），协议细节见 [实现契约](../reference/CONTRACTS.md)。

## 2. 常用命名空间

| 命名空间 | 示例 | 说明 |
| --- | --- | --- |
| `windows` | `af.windows.list(visible_only=True)` / `af.windows.activate(process="notepad.exe")` | 查窗口、激活、移动、最大化、控件树 |
| `screen` | `af.screen.shot()` / `af.screen.shot(rect={"x": 0, "y": 0, "width": 800, "height": 600})` | 全屏或选区截图 |
| `input` | `af.input.click(500, 300)` / `af.input.key("ctrl+s")` / `af.input.type("你好")` | 鼠标、键盘、文本、拖拽 |
| `process` | `af.process.start("steam.exe", args=["-applaunch", "1483870"])` | 需要 L2 白名单放行 |
| `wait` | `af.wait.for_(window={"process": "notepad.exe"}, timeout_ms=10000)` | 等待窗口/文件/进程状态 |
| `clipboard` | `af.clipboard.set("hello")` / `af.clipboard.get()` | 剪贴板文本 |
| `traces` | `af.traces.recent()` / `af.traces.show("...")` | 查看执行历史 |
| `config` | `af.config.get()` / `af.config.set({"defaultTimeoutMs": 5000})` | 查看/修改配置与权限 |

## 3. 观察原语

### 3.1 图像与颜色

```python
with Runtime() as af:
    shot = af.screen.shot()
    af.image.info(shot["path"])
    af.image.sample(shot["path"], x=20, y=20)
    af.image.sample(shot["path"], mode="average", rect={"x": 0, "y": 0, "width": 100, "height": 50})
    af.image.sample(shot["path"], mode="dominant", rect={"x": 0, "y": 0, "width": 100, "height": 50})
    hit = af.image.find(shot["path"], "#ff8800", tolerance=12,
                        origin={"x": shot["x"], "y": shot["y"]})
    if hit["found"]:
        af.input.click(hit["x"], hit["y"])
```

- `sample` 支持 `point`（默认）、`center`、`average`、`dominant`。
- `find` 按每通道差值 `tolerance`（0–255，默认 12）匹配，找 4 邻域连通区域并按面积降序，
  `occurrence=N` 取第 N 大块。
- 传入截图 origin 后返回 `screenX/screenY`（也作为 `x/y`）；未传时只返回图像内坐标。
- 未找到时 `found=false`，坐标字段为 `None`；调用方自行判断，不会因未命中而崩溃。

### 3.2 OCR 文本

```python
with Runtime() as af:
    shot = af.screen.shot()
    af.ocr.read(shot["path"], lang="zh-Hans-CN")
    af.ocr.find("开始", image=shot["path"], lang="zh-Hans-CN",
                origin={"x": shot["x"], "y": shot["y"]})
    af.ocr.find(pattern="开始|继续", regex=True, image=shot["path"])
```

- 使用 Windows OCR，`lang` 可用 `zh-Hans-CN`、`en-US` 等；省略时使用用户配置。
- 中文 OCR 常在字间插入空格，匹配会自动忽略空白；`occurrence=N` 选第 N 处。
- `ocr.read` 返回 `lines[]` 与 `boxes[]`（每行文本框），可以据此计算相对偏移。
- 艺术字体、游戏滤镜、图标场景 OCR 可能识别不出文字，此时改用颜色、视觉或检测模型。

### 3.3 选区截图与参数传递

```python
with Runtime() as af:
    shot = af.screen.shot(rect={"x": 800, "y": 450, "width": 500, "height": 300})
    hit = af.image.find(shot["path"], "#3498db", tolerance=4,
                        origin={"x": shot["x"], "y": shot["y"]})
    if hit["found"]:
        af.input.click(hit["screenX"], hit["screenY"])
```

把这两段封装为可复用函数即可：定位函数返回命中结果（含 `screenX/screenY`），调用方将其作为参数传给点击函数，例如
`examples/reusable_functions.py` 提供的 `find_color` / `click_color`、`find_text` / `click_text`；
`automation/` 下的函数应使用语义参数，通过参数与返回值组合调用。

## 4. 观察优先，坐标兜底

不要凭目测或上一轮截图硬编码坐标。先让观察原语（窗口/控件、OCR、颜色、后续的 YOLO/模板检测）
在运行时给出 `screenX/screenY`，再传给点击/拖拽。这样窗口移动、分辨率或 DPI 变化时函数仍然可用；
只有确实无法被观察识别的目标（例如唯一的自绘游戏按钮）才使用坐标兜底，并把坐标限制在最小的辅助函数中。
完整规范见 [Agent skill](../skills/autoit-flow/SKILL.md)。

下一步：[03 代码与函数复用](<../03-code-reuse/README.md>)。
