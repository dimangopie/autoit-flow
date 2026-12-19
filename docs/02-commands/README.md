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
- 术语约定：面向用户和 Agent 时，**动作（action）** 指一条或多条**指令（command）** 的组合，
  通常对应一个可复用 Python 函数（例如 `click_text` = `find_text` + `input.click`）；
  **指令（command）** 是 Runtime 注册的单条底层能力，**handler** 是该指令的 Python 实现。
  `af.action_names()` 保留现有名称，返回已注册的指令名。
- 每次动作都会写入轨迹；`af.last_trace_id` 保存最近一次 trace id，可用
  `af.traces.recent()`、`af.traces.show(trace_id)` 排查。
- 路径建议使用绝对路径；坐标和截图均为**物理屏幕像素**。
- 选择器通用参数：`hwnd`、`process`/`process_name`、`title`、`class_name`/`class_`、`index`。
  完整方法清单可通过 `af.action_names()` 查看，协议细节见 [实现契约](../reference/CONTRACTS.md)。

## 2. 常用命名空间

| 命名空间 | 示例 | 说明 |
| --- | --- | --- |
| `windows` | `af.windows.list(visible_only=True)` / `af.windows.activate(process="notepad.exe")` | 查窗口、激活、移动、最大化、控件树 |
| `uia` | `af.uia.query(process="notepad.exe", view="control", max_depth=6)` | UI Automation 只读控件查询 |
| `screen` | `af.screen.shot()` / `af.screen.shot(rect={"x": 0, "y": 0, "width": 800, "height": 600})` | 全屏或选区截图 |
| `input` | `af.input.click(500, 300)` / `af.input.key("ctrl+s")` / `af.input.type("你好")` | 鼠标、键盘、文本、拖拽、连续轨迹 |
| `process` | `af.process.start("steam.exe", args=["-applaunch", "1483870"])` | 需要 L2 白名单放行 |
| `wait` | `af.wait.for_(window={"process": "notepad.exe"}, timeout_ms=10000)` | 等待窗口/文件/进程状态 |
| `watch` | `af.watch.wait("ocr", text="开始", where=lambda r: r["found"], window=...)` | 监听变化、等待条件、系统事件与后台回调 |
| `clipboard` | `af.clipboard.set("hello")` / `af.clipboard.get()` | 剪贴板文本 |
| `ocr` | `af.ocr.read(path, scale="auto")` / `af.ocr.find("开始", image=path)` | OCR 文本读取与定位（支持选区/预处理） |
| `template` | `af.template.capture(...)` / `af.template.match("按钮", image=path)` | 模板截图、匹配与屏幕坐标映射 |
| `detect` | `af.detect.find(classes="person")` / `af.detect.models()` | YOLO 目标检测（首次调用自动下载模型） |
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
    af.ocr.read(shot["path"])
    af.ocr.find("开始", image=shot["path"],
                origin={"x": shot["x"], "y": shot["y"]})
    af.ocr.find(pattern="开始|继续", regex=True, image=shot["path"])

    # 小字/低对比度：裁剪区域并放大、预处理
    read = af.ocr.read(shot["path"],
                       rect={"x": 800, "y": 400, "width": 600, "height": 400},
                       scale="auto", grayscale=True, contrast=1.3, sharpen=True)
    af.ocr.find("确认", image=shot["path"], scale=2)
```

- 默认且唯一的内置 OCR 引擎是 RapidOCR（`rapidocr_onnxruntime`，随包安装，使用其内置的
  PP-OCRv4 中英文 ONNX 模型，不依赖 Windows OCR 语言包）；`backend="rapidocr"` 或不传均使用它，
  `backend="auto"` 作为兼容别名同样使用它。旧的 `backend="windows"` 已移除。
- `lang` 参数为兼容旧调用保留，RapidOCR 模型会自动处理中英文，当前忽略该参数。
- 中文 OCR 常在字间插入空格，匹配会自动忽略空白；`occurrence=N` 选第 N 处。
- `rect` 限制识别区域；`scale` 为数字或 `"auto"`（小图自动放大，最大边不超过 4096）；
  `grayscale`、`contrast`、`sharpen`、`threshold` 可选。返回的 `lines[]`/`boxes[]` 坐标始终映射回原图。
- `ocr.read` 返回 `lines[]`、`boxes[]`、`text`、`backend`、`preprocess`；`preprocess` 记录实际使用的
  裁剪区域、缩放比例与预处理开关。
- 艺术字体、游戏滤镜、图标场景 OCR 可能识别不出文字，此时改用模板、颜色、视觉或检测模型。

### 3.3 模板匹配

```python
with Runtime() as af:
    shot = af.screen.shot()
    # 从截图或已有图片裁剪并保存模板到数据目录 templates/
    af.template.capture(image=shot["path"], rect={"x": 280, "y": 92, "width": 470, "height": 120},
                        name="确认按钮")
    af.template.list()
    hit = af.template.match("确认按钮", image=shot["path"],
                            rect={"x": 200, "y": 60, "width": 800, "height": 300},
                            origin={"x": shot["x"], "y": shot["y"]},
                            threshold=0.82)
    if hit["found"]:
        af.input.click(hit["screenX"], hit["screenY"])
```

- `template.match(template, image=None, ...)` 用多尺度 FFT 归一化互相关匹配，支持 `threshold`
  （0–1，默认 0.8）、`scales`（如 `[0.8, 1.0, 1.25]`）、`rect` 搜索区、`origin` 屏幕坐标映射、
  `maxResults` 与 `nmsIou`；返回 `found`、`count`、`matches[]`、最佳命中的 `score`、`bbox`、
  `imageX/imageY`，传 `origin` 时还有 `screenX/screenY`、`screenBbox`、`x/y`。
- `template.capture(image=..., rect=..., name=...)` 从已有图片裁剪保存模板（不传 `image` 时按当前窗口/
  屏幕截图创建）；`template.import_template(image, name=...)` 将现成图片导入模板目录；
  `template.list()` 列出模板及尺寸。
- 模板适合图标、固定样式的按钮、游戏元素等 OCR 不稳定的目标；把 `rect` 缩小到目标可能出现的区域可
  显著提速并减少误匹配。匹配结果仍应通过新截图或另一观察原语验证。
- 需要自定义算法（如 OpenCV SIFT/掩膜匹配）时，用 `af.template.register_matcher(name, fn)` 注册回调，
  再调用 `af.template.match(..., matcher=name, matcher_params={...})`；回调接收 `imagePath`、
  `templatePath`、`searchRect` 等上下文，返回整张图像素坐标的 `matches`，坐标映射与参数校验由 `af` 负责。
  异常/非法返回统一为 `CALLBACK_ERROR`；API 见 [SKILL 回调参考](../skills/autoit-flow/references/opencv-callbacks.md)。

### 3.4 UIA 控件查询

```python
with Runtime() as af:
    result = af.uia.query(process="notepad.exe", view="control", max_depth=6,
                          max_nodes=500, timeout_ms=3000)
    # result: { hwnd, view, root, nodeCount, truncated, timedOut, maxDepth, maxNodes, elapsedMs }
    nodes = []
    def walk(node):
        nodes.append(node)
        for child in node.get("children") or []:
            walk(child)
    walk(result["root"])

    # 也可以把 UIA 结果并入观察快照
    snap = af.observe(process="notepad.exe", with_uia=True)
    print(snap["uia"]["root"]["name"])
```

- `uia.query` 是只读查询，不会移动焦点、点击或修改控件。选择器参数与窗口方法相同（`hwnd`、
  `process`、`title`、`class_`、`index` 等），在此之上接受 `view`（`control`/`content`/`raw`，默认
  `control`）、`depth`、`maxNodes`、`timeoutMs`。
- 返回树节点包含 `name`、`controlType`/`controlTypeId`、`localizedControlType`、`automationId`、
  `className`、`x`/`y`/`width`/`height`、`enabled`、`offscreen`、`keyboardFocusable`、
  `hasKeyboardFocus`、`processId`、`depth`，有值时附 `value`，子节点在 `children[]`。
- 节点上限、深度和超时都会截断遍历并置 `truncated`/`timedOut`；`observe(with_uia=True)` 还支持
  `uia_view`、`uia_depth`、`uia_max_nodes`、`uia_timeout_ms`。默认值可在
  `config.observe.uia` 中设置（`enabled`、`view`、`maxDepth`、`maxNodes`、`timeoutMs`）。
- 该实现是跨进程只读查询，不包含缓存请求优化，也不提供 UIA 动作（点击/设值仍用
  `input.*` 或 `control.*`）。

### 3.5 YOLO 目标检测

```python
with Runtime() as af:
    shot = af.screen.shot()
    result = af.detect.find(
        shot["path"],
        classes=["person", "laptop"],   # 省略或 None 表示全部 COCO 类
        conf=0.25,
        origin={"x": shot["x"], "y": shot["y"]},
    )
    if result["found"]:
        best = result["detections"][0]
        af.input.click(best["screenX"], best["screenY"])

    # 没有现成图片时，可直接按窗口/区域截图再检测
    af.detect.find(classes="cup", rect={"x": 0, "y": 0, "width": 800, "height": 600})
    print(af.detect.models())           # 查看模型路径、大小、是否已缓存
```

- `detect.find(image=None, *, classes=None, model=None, conf=None, iou=None, max_results=None, rect=None, origin=None, ...)`：
  默认使用 `yolo11n`（YOLO11n ONNX，COCO 80 类），在 `onnxruntime` CPU 上推理；`classes` 可传类名、类 id、
  逗号分隔字符串或列表，未知类名抛 `USAGE_ERROR`。
- 首次使用且 `models/` 下没有模型时，会从模型清单地址自动下载到 `<数据目录>/models/yolo11n.onnx`，
  校验 SHA-256 与大小后原子写入；首次调用需要等待下载（约 10.9 MB，网络慢时可能较久），之后命中本地缓存。
  `model` 也可传本机已有的 `.onnx` 路径（当前按 COCO 标签解码）。
- 返回 `width`、`height`、`model`、`found`、`count`、`detections[]`；每个检测项包含 `classId`、`label`、`score`、
  `imageX/imageY`、`bbox`。传 `origin` 后还会补 `screenX/screenY`、`screenBbox`、`x/y`，可直接传给点击/拖拽。
- `detect.all(...)` 等价于不限制 `classes` 的 `detect.find(...)`；`detect.models()` 列出已知模型及本地缓存状态，
  不会触发下载。默认阈值可在 `config.detect` 中设置（`model`、`conf`、`iou`、`maxResults`）。
- 默认模型是通用目标检测模型，擅长 COCO 物体（人、车、杯子、电脑等）；按钮/图标类通用 UI 识别仍应优先用窗口/控件树、
  OCR、颜色匹配或 Agent 自身看截图。`af.observe(withDetect=True)` 可把检测结果并入观察快照。
- 未检测到目标时 `found=false`、`detections=[]`，不会抛错；模型下载失败抛 `MODEL_DOWNLOAD_ERROR`，推理失败抛 `DETECT_ERROR`。

### 3.6 选区截图与参数传递

三种采集方式使用同一套参数规则，`screen.shot`、`observe(with_screenshot=True)`，以及不传 `image`
而实时采集的 `ocr.*`、`image.*`、`template.capture/match`、`detect.find`、`watch.*` 都复用这套逻辑：

```python
with Runtime() as af:
    # 1) rect：虚拟桌面上的绝对坐标区域（可为负，支持多屏）
    shot = af.screen.shot(rect={"x": 800, "y": 450, "width": 500, "height": 300})

    # 2) window + rect：rect 相对目标窗口可见区域的左上角，超出窗口的部分会被裁剪
    panel = af.screen.shot(window={"process": "notepad.exe"},
                           rect={"x": 0, "y": 0, "width": 400, "height": 200})

    # 3) monitor：整块显示器
    full = af.screen.shot(monitor=2)

    # observe 同样支持 rect / monitor / window+rect，并与上面的截图结果一致
    snap = af.observe(rect={"x": 800, "y": 450, "width": 500, "height": 300},
                      with_screenshot=True)
    snap_win = af.observe(window={"title": "*Notepad*"},
                          rect={"x": 0, "y": 0, "width": 400, "height": 200},
                          with_screenshot=True)

    # 实时采集时可直接把选区交给观察 API，无需先手动截图
    hit = af.ocr.find("确定", window={"process": "notepad.exe"},
                      rect={"x": 0, "y": 0, "width": 400, "height": 200})
```

- 返回值中的 `x/y` 永远是采集结果左上角在**虚拟桌面**中的物理像素坐标；`rect` 模式下就是传入的
  `x/y`，`window + rect` 模式下是窗口可见区域原点加上相对偏移。
- `window`/`selector` 可以与 `rect` 组合，但不能与 `monitor` 同时使用；没有 window 时 `rect` 与
  `monitor` 互斥。冲突参数会抛 `USAGE_ERROR`，不会静默忽略某一个。
- `observe` 未传 `rect`/`monitor` 时保持原行为：采集当前活动窗口（或指定窗口）的完整可见区域；
  传入 `rect` 或 `monitor` 时按虚拟桌面/显示器采集，但仍可同时指定窗口用于 `with_uia` 等窗口观察项。
- 图像坐标与屏幕坐标的衔接仍通过 `origin={"x": shot["x"], "y": shot["y"]}` 完成：

```python
with Runtime() as af:
    shot = af.screen.shot(rect={"x": 800, "y": 450, "width": 500, "height": 300})
    hit = af.image.find(shot["path"], "#3498db", tolerance=4,
                        origin={"x": shot["x"], "y": shot["y"]})
    if hit["found"]:
        af.input.click(hit["screenX"], hit["screenY"])
```

把这两段封装为可复用函数即可：定位函数返回命中结果（含 `screenX/screenY`），调用方将其作为参数传给点击函数，例如
`examples/reusable_functions.py` 提供的 `find_color` / `click_color`、`find_text` / `click_text`、`find_detection`；
`autoit-flow/automation/` 下的函数应使用语义参数，通过参数与返回值组合调用。

### 3.7 拖拽、连续轨迹与多屏坐标

```python
with Runtime() as af:
    # 两点拖拽：直线，speed 单位为物理像素/秒
    af.input.drag(from_=(100, 100), to=(400, 300), speed=800)

    # 一笔连续轨迹：沿折线插值，全程只按下/抬起鼠标一次
    af.input.stroke(
        points=[(100, 100), (300, 100), (300, 250), (120, 250)],
        speed=400,
        steps=120,
    )

    # 多屏：直接使用物理屏幕坐标；副屏可能位于负 y 或主屏右侧
    info = af.screen.info()
    print(info["monitors"])          # [{index, x, y, width, height, primary}, ...]
    shot = af.screen.shot(monitor=2) # 返回该屏原始物理像素及 x/y
```

- `drag(from_, to, duration_ms=None, speed=None, steps=None, button="left", mods=None)`：
  从起点到终点的两点线性移动；不传 `duration_ms`/`speed` 时默认约 300ms。
- `stroke(points, duration_ms=None, speed=None, steps=None, button="left", mods=None)`：
  `points` 为至少两个点（`{x,y}`、`[x,y]` 或 `"x,y"`），按住鼠标沿折线匀速移动，途中不松开；
  结束后返回 `pointCount`、`durationMs`、`steps`、`button`、`start`、`end`。
- 两种绘制方法都支持速度参数 `speed`（物理像素/秒），按总路径长度换算移动时长；
  `speed` 与 `duration_ms` 互斥，同时传入会抛 `USAGE_ERROR`。`steps` 为插值步数（默认约 `duration_ms/8`，
  最少 20，最多 2000），`speed` 越大耗时越短。实际返回值里的 `durationMs` 是移动插值时长，不包含
  按下/抬起鼠标和等待的固定开销。
- 鼠标坐标始终使用物理屏幕像素。多屏虚拟桌面可能是负坐标（例如副屏原点 `(2560,-326)`）；
  `input.*` 已使用虚拟桌面绝对坐标，`screen.shot(rect=...)` 返回的 `x/y` 可为负，配合 `origin` 的
  颜色/文本/模板定位结果也会得到正确的 `screenX/screenY`。`screen.shot(monitor=N)` 的 `N` 来自
  `screen.info()["monitors"]` 的 `index`（从 1 开始，主屏在前）。

### 3.8 监听 watch

`af.watch` 在 Python 进程内完成监听，不启动额外服务。它提供三类方式：

时间间隔只作为建议：优先用 `watch.wait` / `watch.iter` 观察真实状态，减少用固定 `sleep`
猜测 UI 就绪；轮询退避、动画时序等确需等待固定时间的场景仍可使用 `sleep`，并不强制禁止。
可直接使用 `examples/action_template.py` 中的动作函数模板（`wait_text` / `click_text`）。

| 方式 | 用法 | 适用场景 |
| --- | --- | --- |
| 轮询监听 | `af.watch.wait/iter/start(kind, ...)` | 循环调用窗口、OCR、颜色、模板、检测、UIA、进程或文件观察，并与上次快照比较 |
| 系统事件 | `af.watch.system(...)` | 原生 WinEvent Hook 监听窗口创建/销毁、前台切换、焦点、显示/隐藏、最小化等，响应快且不轮询 |
| 画面监听 | `af.watch.*("frame", ...)` | 周期截取窗口/区域画面，做像素变化比例分析，适合游戏等自绘 UI |

所有轮询监听都支持 `kind`：`window`、`process`、`file`、`ocr`、`color`、`template`、`detect`、
`frame`、`uia`。观察参数与对应 API 同名，例如 `text`、`color`、`template`、`classes`、`image`、
`window`、`rect`、`origin`；不传 `image`/`window` 时实时截取整屏。

```python
with Runtime() as af:
    # 等待文字出现；超时抛 TIMEOUT，可捕获后重试或返回失败
    hit = af.watch.wait("ocr", text="开始", window={"title": "*My Game*"},
                        where=lambda r: r["found"], timeout_ms=10000)

    # 颜色匹配/变化（where 过滤满足条件的快照）
    red = af.watch.wait("color", color="#e74c3c", tolerance=8, window="...",
                        where=lambda r: r["found"], timeout_ms=5000)

    # 变化流：每次指纹变化产生一个事件，直到 timeout/max_events
    for event in af.watch.iter("ocr", text="开始", window="...",
                               interval_ms=200, max_events=3, timeout_ms=20000):
        print(event["changed"], event["value"]["found"])

    # 游戏画面：每 150ms 截窗口，变化比例超过 2% 才产出事件
    for event in af.watch.iter("frame", window={"title": "*Slay the Spire 2*"},
                               interval_ms=150, change_threshold=0.02,
                               pixel_threshold=25, max_events=5):
        print(event["value"]["changeRatio"])

    # 后台回调：在监听线程运行；回调抛错会记入 handle.error 并停止
    handle = af.watch.start(
        "template", template="确认按钮", window="...", mode="match",
        where=lambda r: r["found"], interval_ms=250,
        callback=lambda event: print("find confirm", event["value"]["center"]),
    )
    try:
        handle.join(timeout_ms=30000)
        if handle.error:
            print("callback error", handle.error)
    finally:
        handle.stop()

    # 原生系统事件：事件名 foreground/create/destroy/show/hide/focus/
    # namechange/movesize/locationchange/minimize/minimizeend
    with af.watch.system(events=["foreground", "create", "destroy"],
                         window_only=True) as sys_watch:
        for event in sys_watch.iter(timeout_ms=5000, max_events=5):
            print(event["event"], event["window"]["title"], event["window"]["pid"])
```

- `iter(kind, where=None, mode="change", interval_ms=200, timeout_ms=None, max_events=None,
  include_initial=False, fingerprint=None, errors="raise", **options)`：生成器。默认只在快照指纹变化时产出
  事件；`mode="match"` 只在 `where` 命中时产出；`where` 为接收快照/窗口信息/画面差异的 Python 谓词，
  返回真即命中。`include_initial=True` 先产出首次快照。`errors="skip"` 忽略单次观察失败，默认直接抛错。
- `wait(kind, where=None, mode="match", timeout_ms=None, **options)`：阻塞到命中并返回事件对象
  （与 `iter` 相同，`event["value"]` 是命中时的快照）；超时抛 `TIMEOUT`。适合“等按钮出现再说”
  的脚本，推荐优先用它代替手写 `sleep` 轮询。
- `start(kind, callback=None, **options)`：后台线程监听并返回 `WatchHandle`，`stop()`/`close()` 停止，
  `join(timeout_ms)` 等待，`last_event`/`events`/`error` 可查看状态。回调抛错会保存到 `error`。
- `event` 统一结构：`kind`、`changed`、`matched`、`value`、`fingerprint`、`previous`、`at`、`elapsedMs`；
  系统事件额外有 `event` 名称和 `window` 信息。`watch.wait("window", where=lambda w: w.get("found"), ...)`
  的 `value` 是窗口结果，`watch.wait("ocr", ...)` 的 `value` 是完整 OCR 结果（含 `found`/`matches`）。
- `mode="change"` 默认不套用“命中”谓词，任何变化（包括 `found` 从真变假）都会产出；需要过滤时传
  `where`。`frame` 的变化由 `change_threshold`（0–1，默认 0.01）和 `pixel_threshold`（0–255，默认 20）
  控制，同时可通过 `timeout_ms`、`max_events` 限制运行时间。
- `af.watch.system(...)` 使用原生 WinEvent Hook（`SetWinEventHook`），由独立线程接收并派发事件；
  `window_only=True` 默认过滤掉非窗口/不可见事件，`include_children` 控制子窗口。系统事件监听目前为
  Windows 实现，停止时记得 `stop()` 或使用 `with`。
- 回调运行在监听线程，不要在回调里做长时间阻塞操作；需要串联后续动作时，可在回调中设置 `Event`
  或把事件放入队列，由主线程执行输入动作。
- 自定义画面观察：`af.watch.register_observer(name, fn)`，再用
  `af.watch.wait/iter/start("custom", observer=name, params={...}, window=...)`；每轮先按 `image=`/
  `window=`/`rect=`/`monitor=` 截图，回调从上下文读取 `imagePath`/`params` 并返回 JSON 兼容 dict。
  `mode="change"` 按返回值的指纹变化触发，`mode="match"` 按 `where(value)` 触发；默认谓词依次看
  `changed`、`found`、真值。

### 3.9 稳态监听（Steady-state watch）

监听不要只等“目标出现”：加载动画、过渡效果、延迟弹窗、列表刷新都可能让条件暂时为真，但界面
尚未稳定。**稳态监听**是在满足目标条件后，继续观察并要求目标/画面在连续采样中保持不变达到一段
稳定时间（例如 `stable_ms=500`），才认为可以安全操作；期间任何指纹变化、目标消失或几何变化都会
重置计时，并始终设置总超时。它和固定 `sleep` 的区别是：等待结束是因为“观察到了稳定状态”，不是
因为猜了一段时间。

目前没有内置的 `mode="stable"`，可以用 `watch.iter(mode="match", where=lambda _v: True)` 读取每轮
`event["fingerprint"]` 自己实现；游戏画面也可以用 `kind="frame"` 的 `changeRatio` 判断连续多帧
低于阈值。示例：

```python
import time

def wait_stable(af, kind, condition=None, stable_ms=500, timeout_ms=5000, **options):
    last_fp, stable_since = None, None
    for event in af.watch.iter(
        kind, mode="match", where=lambda _v: True,
        interval_ms=options.pop("interval_ms", 100),
        timeout_ms=timeout_ms, include_initial=True, **options,
    ):
        now = time.monotonic()
        ok = condition is None or condition(event["value"])
        if not ok or event["fingerprint"] != last_fp:
            last_fp, stable_since = event["fingerprint"], now
        elif (now - stable_since) * 1000 >= stable_ms:
            return event
    raise TimeoutError("UI did not reach a stable state")
```

使用时把 `condition` 设为目标谓词（如 `lambda v: v["found"]`），并在调用 `wait_stable` 后再次用新
截图验证操作结果。

## 4. 观察优先，坐标兜底

不要凭目测或上一轮截图硬编码坐标。先让观察原语（窗口/控件、OCR、颜色、模板匹配、YOLO 检测）
在运行时给出 `screenX/screenY`，再传给点击/拖拽。这样窗口移动、分辨率或 DPI 变化时函数仍然可用；
只有确实无法被观察识别的目标（例如唯一的自绘游戏按钮）才使用坐标兜底，并把坐标限制在最小的辅助函数中。
完整规范见 [Agent skill](../skills/autoit-flow/SKILL.md)。

下一步：[03 代码与函数复用](<../03-code-reuse/README.md>)。
