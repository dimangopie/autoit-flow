# AutoIt Flow 场景测试报告

日期：2026-12-16 · 环境：Windows，2560×1600 主屏，150% DPI。（本报告为改造成 Python API 库前的场景记录；
表中的 `af` 命令等价于现在的 `Runtime` 调用。报告里的 `flow` 命令/`flow.call` 属于已删除的旧流程引擎，
对应的观察与点击步骤现在写成 `examples/reusable_functions.py` 风格的 Python 函数，通过参数传递数据。）

测试目标：验证「观察（截图 / OCR / 颜色）→ 定位 → 动作 → 再观察」的函数传参用法，
以及选区截图（`rect` + `origin`）在真实桌面软件中的可用性。

## 1. 网页（Microsoft Edge，本地测试页）

页面：`artifacts/tests/web-test.html`。窗口移至主屏后，用全屏截图 + OCR 定位按钮。

| 步骤 | 测试调用（等价 Python API） | 结果 |
| --- | --- | --- |
| 文本定位 | `af flow run locate-text --input text=点击我` | `found=true`，中心 (286.5, 434.5) |
| 文本→点击 | `af flow run click-text --input text=点击我` | 点击 (287, 435)，页面计数变为 1 |
| 颜色联动 | `af image color sample ... --x 1050 --y 600` | 色块由 `#e74c3c` 变为 `#2ecc71` |
| 第二按钮 | `af flow run click-text --input text=变蓝` | 点击 (270.5, 536.5)，色块 `#3498db` |
| OCR 复核 | `af ocr find ... --text 色块已变蓝 --origin "0,0"` | `found=true`，位于 (886, 775.5) |
| 选区找色 | `af flow run region-color --input rect=800,450,500,300 --input color=#3498db --input tolerance=4` | `found=true`，屏幕 bbox (807, 485, 482, 240) |
| 选区 OCR | `af flow run region-text --input rect=111,300,600,700 --input text=点击次数 --input lang=zh-Hans-CN` | `found=true`，(279.5, 633.5) |
| 未命中安全返回 | `af flow run region-color ... color=#123456` | `ok=true`，`found=false`，坐标为 `null`（不抛模板错误） |

截图：`artifacts/tests/web-02.png`、`web-03-after-click.png`、`web-04-blue.png`。

## 2. Adobe Photoshop 2023

用测试图 `artifacts/tests/photoshop-input.png`（白底、红/蓝/绿块与 `AUTOIT FLOW` 字样）启动
`C:\Program Files\Adobe\Adobe Photoshop 2023\Photoshop.exe`。

- `af image color find artifacts/tests/photoshop-01.png --color "#ff0000" --tolerance 2 --origin "0,0"`：
  红色区域 bbox `(1143, 702, 350, 300)`，中心 `(1317, 851)`。
- 激活窗口后 `af key "m"` 切矩形选框，`af drag --from "1200,760" --to "1450,980"` 建立选区。
- 第一次 `alt+backspace` 在无选区时填满整层，用 `ctrl+z` 撤销（验证撤销/恢复：中心恢复 `#ff0000`）。
- 正确选区后再次填充：选区中心 (1300,850) 变为 `#ffffff`，选区外 (1170,720) 保持 `#ff0000`。
  截图 `photoshop-07-filled.png`。

限制：继续操作前 Photoshop 弹出 Adobe 授权提示“Adobe 应用程序未获授权，无法继续使用”，
为避免绕过授权未继续；这是许可证问题，不是自动化失败。

## 3. Steam 2D 游戏

| 游戏 | 操作与结果 |
| --- | --- |
| **Slay the Spire 2**（Steam 2868840） | 窗口标题 `Slay the Spire 2`，OCR 主菜单识别出「单人模式 / 多人模式 / 时间线 / 设置 / 百科大全 / 退出」。`af flow run click-text --input text=单人模式` 点击 (1026,1013)，OCR 复核进入模式选择页（「标准模式」「每日」「极速」「自定模式」）。trace `95d833d5-b2ad-40de-8fa8-1f1e734f77d5`。截图 `spire2-01.png`、`spire2-02-single.png`。 |
| **Cuphead**（Steam 268910） | CRT 风格标题与菜单。旧版 Windows OCR 在标题界面返回 0 行；按 Enter 后菜单（开始/设置/DLC/退出）OCR 仍为 0 行，说明 OCR 对艺术字体/滤镜较弱；用代理自身视觉定位 (1193,620) 点击，再按 `z` 进入存档页，OCR 识别出「新游」等片段。当前默认已切换为 RapidOCR，可重新验证艺术字体场景。截图 `cuphead-01.png` ~ `cuphead-04.png`。 |
| **Balatro**（Steam 2379780） | 通过 Steam 启动后一直停在加载进度条（>60s），OCR 0 行；超时后结束进程。属于游戏启动环境问题，未进入可测试界面。 |
| **Brotato**（Steam 1942280） | Steam `-applaunch` 未拉起进程；直接启动 `Brotato.exe` 后短暂出现 1284×767 窗口随后退出，未能完成界面测试。 |

## 4. 自动化测试

当前库的自动化测试（不依赖真实 AutoIt 的用例使用临时数据目录）：

```powershell
$env:PYTHONPATH="src"
python -m unittest discover -s tests/python -v   # 34 passed
```

覆盖：配置与轨迹 API、Runtime 不暴露流程 API/动作、合成 PNG 的图像信息/取色/连通域查找，
以及 YOLO11n 的模型下载校验、预处理、NMS/融合输出解码和本地模型真实推理（`test_detection.py`）。
真实桌面场景（网页、Photoshop、Steam 游戏）的验证结果保留在
上文，后续可在交互式会话中用 Python Runtime 重跑。

## 5. YOLO 检测模型验证（2026-12-17）

- 默认模型：`https://github.com/ultralytics/assets/releases/download/v8.3.0/yolo11n.onnx`，
  大小 10,930,182 字节，SHA-256 `634279b40c07c6391472c51ad45b81ebc48706a9a1fe72dd3396322acd0c053b`。
- 真实推理：`Runtime.detect.find("artifacts/tmp/bus.jpg", classes=["person", "bus"], conf=0.25)`
  返回 5 个检测（bus 0.9399，bbox 16,228,782×506；person 4 个），`found=true`。
- 首次自动下载：在空数据目录调用 `detect.find(... classes="bus", conf=0.5)`，首次用 124.8 秒下载并校验成功
  （`model.downloaded=true`），第二次命中缓存（`downloaded=false`）。
- 自动化测试：`test_detection.py` 覆盖本地 HTTP 下载与哈希失败清理、letterbox 预处理、标准/融合输出解码与
  class-aware NMS、模型清单不触发下载；集成测试使用本地缓存的 `yolo11n.onnx` 验证 `detect.find` 检出 bus/person。
- 限制：当前默认模型是 COCO 80 类通用目标检测，不是 UI 元素专项权重，不支持文本提示/开放词表描述检测
  （`detect.desc` 会返回 `OBSERVE_UNAVAILABLE`）；真实桌面场景中的检测效果仍可补充测试。

## 6. 连续轨迹、速度参数与多屏验证（2026-12-17）

环境：本机实际为双屏，150% DPI。`af.screen.info()` 返回主屏 `(0,0) 2560×1600` 和副屏
`(2560,-326) 1080×1920`，副屏原点在负 y。

| 验证项 | 结果 |
| --- | --- |
| 副屏整屏截图 | `screen.shot(monitor=2)` 返回 `x=2560, y=-326, width=1080, height=1920`，截图内容为竖屏桌面 |
| 负坐标选区截图 | `screen.shot(rect={"x":2800,"y":-150,"width":100,"height":100})` 返回同样负 y 的 origin |
| 负坐标颜色映射 | 上句截图 `image.sample(...).color` 为 `#ebf0f5`；`image.find(..., origin={"x":2800,"y":-150})` 命中屏幕中心 `(2849,-101)`，负坐标映射正确 |
| 副屏窗口捕获 | WinForms 测试窗口位于 `(2709,-250)`，`screen.shot(window=...)` 返回 `(2709,-250) 384×287` |
| 跨屏光标移动 | `input.move` 到 `(3000,-100)`、`(3200,500)`、`(2800,-150)` 后 `cursor.position()` 在 ±1px 内一致 |
| 拖拽速度 | `drag((2790,-150)→(3050,-50), speed=500)`：路径 278.4px，`durationMs=557.1`；测试窗口收到 1 次 down、60 次 move、1 次 up，down→up 实测约 638ms（含按下/抬起固定开销） |
| 连续轨迹 | `stroke` 经过 3 段折线（总长 430px，`speed=300`，`steps=90`）：`durationMs=1433.3`；窗口收到 1 次 down、90 次 move、1 次 up；两个折点均在 2px 内到达，实测 down→up 约 1524ms |
| 自动化单测 | `test_input_api.py` 4 项覆盖拖拽/轨迹 `speed` 换算、折线总长度、`durationMs`/`speed` 互斥及参数校验 |

复现脚本：`artifacts/tmp/test_monitor_e2e.py`（测试用 WinForms 窗口由 `artifacts/tmp/monitor_form.ps1` 启动）。
说明：`durationMs` 只计算插值移动阶段；实际 down→up 时长还会多出约 70–90ms 的鼠标按下、抬起和固定
Sleep 开销，脚本中对这部分留有独立容差。

## 7. 监听 watch

日期：2026-12-18。目标：验证三层监听（Python 轮询、原生 WinEvent 系统事件、游戏画面差异）可用。

| 验证项 | 结果 |
| --- | --- |
| 轮询单测 `tests/python/test_watch.py` | 7 项通过：OCR 变化流（含 `found=false` 变化）、颜色等待与捕获 origin 映射、文件回调与 stop、frame 像素差异、TIMEOUT、系统事件名校验 |
| 真实窗口轮询 | 用 WinForms `AF Watch Live` 窗口实测 `rt.watch.wait("window", title="AF Watch Live", where=..., timeout_ms=8000)`，收到事件 `found=true` |
| 原生系统事件 | `watch_system_probe.py` 启动 `AF Watch Probe` WinForms 窗口，实测收到 `create` / `foreground` / `destroy`，窗口标题和进程 `powershell.exe` 正确 |
| 全量 Python 单测 | `python -m unittest discover -s tests/python -v`：41 tests，36.5s，全部通过（含现有 UIA/模板/OCR/检测/输入/多屏测试） |

复现测试脚本：`artifacts/tmp/watch_form_live.ps1`、`artifacts/tmp/watch_form.ps1`、
`artifacts/tmp/watch_system_probe.py`。
语义说明：`watch.wait/iter` 产出统一事件对象（`event["value"]` 为观察快照）；`mode="change"` 默认
对任何指纹变化产出事件，只有显式传入 `where` 才过滤；`mode="match"` 可使用默认谓词（如
`found`/`detections`）。回调在监听线程运行，需通过 `stop()`/`close()` 停止并检查 `handle.error`。

发布验证：已重新构建 `autoit_flow-0.5.0-py3-none-win_amd64.whl` 和
`release/autoit-flow-portable-0.5.0-win64.zip`；便携包自检输出
`healthy: True version: 0.5.0`、`OCR backend: rapidocr lines: 6`、`YOLO detections: 2`，
并确认 `rt.watch.iter`、`rt.watch.system` 可用（包含 0.4.4 已有的 `input.stroke` 能力）。

## 8. 离线 wheel 打包验证（2026-12-18）

目标：生成一个 wheel，内置全部第三方依赖、RapidOCR/YOLO 模型权重、AutoIt 与 Agent skill，
在无网络环境下安装后可直接使用。

- 构建脚本：`scripts/build_offline_wheel.py`。使用系统 Python 构建时若缺 `wheel` 会自动选择
  `.venv` 或可用的构建解释器；通过 `setuptools`/`wheel` 构建基础 wheel，再用 `zipfile` 注入
  `autoit_flow/_vendor/site-packages/` 下的依赖，并同步重写 `RECORD` 哈希，避免 Windows 长路径问题。
- 产物：
  - `dist/autoit_flow-0.6.0-py3-none-win_amd64.whl`（约 10.6 MB，含模型、skill、内置 AutoIt 与 VC 运行库，依赖由 pip 解析）
  - `dist/autoit_flow-0.6.0+offline-cp310-cp310-win_amd64.whl`（约 112.4 MB，全部依赖内嵌，METADATA 无 Requires-Dist）
- 离线安装验证：新建干净 venv 后执行
  `pip install --no-index --no-deps dist\autoit_flow-0.6.0+offline-cp310-cp310-win_amd64.whl`，成功。
  安装后 `pip list` 仅含 autoit-flow==0.6.0+offline、pip、setuptools，目标环境无网络、无项目源码路径也无需额外依赖。
- 离线 venv 自检：
  - `autoit_flow.__version__ == "0.6.0"`，`bundled_skill_dir()/SKILL.md` 存在，`bundled_model_path("yolo11n")` 存在（10,930,182 字节），`bundled_autoit_path()` 存在（AutoIt3.exe，980,064 字节）
  - `detect.find("artifacts/tmp/bus.jpg", classes="person")`：`found=true`、4 个检测、`model.bundled=true`
  - `ocr.read("artifacts/tests/spire2-01.png")`：backend `rapidocr`、16 行、中文与英文文本正常（约 9s）
  - `process.list()` 成功返回 318 个进程（执行器由内置 AutoIt3.exe 驱动）
- 修复：`config.detect_autoit_path()` 原先按“系统 AutoIt > 内置 AutoIt”顺序探测，导致 doctor 的
  `autoItPath` 仍标注 detected 系统路径；现改为“`AF_AUTOIT`/配置 override > 内置 > 系统探测路径”，
  `Runtime.doctor()` 会在使用内置 AutoIt 时报告 `source: "bundled"`。
- 自动化测试：新增 `tests/python/test_assets.py`（4 项）覆盖资源路径定位、内置 AutoIt 优先、
  环境变量覆盖与 `Runtime.skill_dir()`；全量测试通过 45 项。

## 9. 自定义回调与 OpenCV 接口（2026-12-19）

- 目标：让使用方通过 `af` 的回调注册接口扩展模板匹配和画面监听算法，而不是把 OpenCV 算法放进库核心。
- 新增 API：`af.template.register_matcher(name, fn)` / `unregister_matcher` / `matchers`、
  `af.template.match(..., matcher=name, matcher_params={...})`；
  `af.watch.register_observer(name, fn)` / `unregister_observer` / `observers` 以及
  `af.watch.wait/iter/start("custom", observer=name, params={...}, ...)`。
- 自动化测试：新增 `tests/python/test_callbacks.py`（5 项），覆盖回调注册/替换/注销与错误校验、
  自定义模板结果的整图像素坐标归一化与 `origin` 屏幕映射、合法/非法返回与异常处理、
  `custom` 监听的截图上下文与参数透传、以及 OpenCV `matchTemplate` 真实回调（环境无 cv2 时自动跳过）。
- 全量结果：`PYTHONPATH=src python -m unittest discover -s tests\python -p 'test_*.py' -v`
  共 **50 项通过**（约 32 秒）。
- 说明：`opencv-python` 不是 `autoit_flow` 的运行时依赖，只在用户自己的回调项目环境中安装。
  回调用例可先按“观察 → 调用注册的 matcher/observer → 取整图坐标或返回 dict → 再观察验证”闭环开发；
  未做真实游戏画面中的 OpenCV 匹配精度/耗时测试，接入时应按游戏分辨率与 DPI 做参数化。
- 发布包更新（0.7.0）：重新构建 `dist/` 与 `release/` 制品。标准/离线 wheel 均包含
  `autoit_flow/callbacks.py` 与更新后的 `opencv-callbacks.md`；便携包
  `release/autoit-flow-portable-0.7.0-win64.zip`（157.2 MB）启动自检通过：版本 `0.7.0`、
  可注册 `template_matcher` 回调、内置 skill 含回调参考文档。

## 10. 统一截图采集参数验证（2026-12-19）

- 目标：把 `rect`（虚拟桌面绝对区域）、`window/selector + rect`（窗口可见区域相对区域）、
  `monitor`（整屏）三种方式统一到同一套采集参数，并让 `observe`、实时 OCR/颜色/模板/检测复用。
- 实现：`handlers._capture_params/_run_capture` 集中处理参数解析与冲突校验；`screen.au3` 对
  window+rect 做窗口内裁剪，冲突组合返回 `USAGE_ERROR`；`observe` 增加 `rect`/`monitor` 支持，
  不传选区时仍保持捕获活动窗口的旧行为。
- 自动化测试：新增 `tests/python/test_capture_api.py`（10 项），覆盖绝对区域、窗口相对区域、
  monitor、冲突参数、`observe` 的 rect/monitor/window+rect/默认活动窗口，以及 OCR/检测共享采集逻辑；
  `test_uia_query.py` 增加真实 AutoIt 窗口集成测试，验证相对区域截图尺寸、桌面 origin、
  `observe(rect=...)` 与窗口+rect 的坐标换算。
- 全量结果：`PYTHONPATH=src python -m unittest discover -s tests\python -p "test_*.py" -v`
  共 **61 项通过**（约 36 秒）。
- 文档同步：`docs/02-commands/README.md` §3.6、`docs/skills/autoit-flow/SKILL.md`、
  `docs/skills/autoit-flow/references/function-cookbook.md`。

## 11. 页面 UI 结构分析器文档与发布包更新（0.7.1）

- 目标：强调 Agent 在页面布局探索后编写页面 UI 结构分析器，并让模板按页面分组以降低匹配开销。
- 文档：`SKILL.md` 新增模板分组示例（目录按 app/page 分组，自动扫描当前页面组的模板并返回 Python 字典）；
  精简冗余章节后，`SKILL.md` 约 14 KB / 237 行 / 约 3.5k token（原约 32.5 KB / 537 行 / 约 8.2k token），
  详细 API 与 OpenCV 内容保留在 references 和 docs 中按需读取。
- 发布包更新（0.7.1）：重新构建 `dist/` 与 `release/` 制品，包含统一截图采集参数、精简后的 skill 与页面 UI 分析器示例：
  `autoit_flow-0.7.1-py3-none-win_amd64.whl`（10.6 MB）、
  `autoit_flow-0.7.1+offline-cp310-cp310-win_amd64.whl`（112.4 MB）、
  `autoit-flow-portable-0.7.1-win64.zip`（157.2 MB）。
  便携包解压自检通过：版本 `0.7.1`、`doctor().healthy=True`、自动使用便携包内置 AutoIt，
  截图 2560x1600、RapidOCR 识别 87 行、YOLO 检测 2 个目标；标准 wheel 含 199 个文件，
  内置 skill（约 14 KB / 237 行）、YOLO 模型与 UIA 模块。旧版 0.7.0 制品保留不覆盖。

## 12. 语义布局、热 Runtime 与 0.8.0 发布（2026-12-26）

- 新增 ImgL 风格语义布局：`af.layout.analyze/find` 复用现有 RapidOCR + Pillow/numpy 几何启发式，
  输出窗口/面板、`button`/`iconButton`/`input`/`label`/`text` 元素、关联 label、元素 ID 与屏幕坐标；
  `observe(with_ocr=True, with_layout=True)` 一次截图同时得到 OCR 与元素，`input.click(element_id=...)`
  可按登记的元素 ID 点击。真实全屏截图（2560x1528）分析约 17–27 秒（主要耗时在 OCR）。新增
  `tests/python/test_layout_api.py` 7 项，覆盖角色/标签/ID/坐标/查找/observe/点击。
- 新增热 Runtime：`python -m autoit_flow.remote_daemon` 用 remotefunc 0.1.0 的 `@shared` + HTTP
  暴露单个 Runtime，`autoit_flow.remote.connect()` 供其他脚本复用（模型缓存、轨迹、元素 ID
  注册表）；客户端使用同协议的 JSON 调用并采用 120 秒可配超时，服务端串行执行并保留
  `AfError` 字段。限制：回调/生成器/watch 句柄不可跨进程，loopback 无认证，守护进程须运行在
  交互式桌面会话。新增 `tests/python/test_remote_api.py` 11 项（含真实守护进程端到端）。
- 重写 `docs/skills/autoit-flow/SKILL.md`（212 行 / 16.5 KB）：显式列出 Observation-model priority
  与 Locator priority，补充 layout、元素 ID 点击、watch 无 layout kind、热 Runtime 及限制；
  README、02/04 文档、function-cookbook、CONTRACTS 同步。`remotefunc` 纳入常规依赖，离线 wheel
  内置；`build_portable.ps1` 优先用离线 wheel 安装便携依赖，避免构建时联网下载。
- 自动化：79 项（新增 layout 7、remote 11）；除 3 项既有 UIA 执行器超时/快照失败外，其余通过（76 项）。
- 发布制品（0.8.0）：`dist/` 与 `release/` 下标准 wheel（10.6 MB）、离线 wheel（112.5 MB，
  含 vendored `remotefunc==0.1.0`）、便携包 `autoit-flow-portable-0.8.0-win64.zip`（157.5 MB）。
  便携包自检：版本 0.8.0、`doctor().healthy=True`、截图 2560x1600，OCR 与 YOLO 均正常返回；
  另用便携包内嵌 Python 启动热 Runtime，并从另一进程完成 health/ping/layout/OCR/shutdown。
  旧版 0.7.x 制品保留不覆盖。

## 13. Skill 示例强化与 0.8.1 发布（2026-12-26）

- 反馈：热 Runtime 示例没有演示健康检查与状态等待，Agent 实际脚本采用了 `time.sleep(25)`、固定
  `hwnd` 与裸 `next(...)`；并要求用示例引导而不是强制清单。
- 更新 `SKILL.md` 与 `function-cookbook.md`：用正反对照示例展示 `af.health()`、`wait.for_`/
  `watch.wait`、截止轮询与语义选择器，说明 `connect()` 惰性、`close()` 只断开客户端、截图坐标需带
  `origin`；整体改为示例引导，不列强制清单。
- 发布制品（0.8.1）：重新构建标准 wheel（10.6 MB）、离线 wheel（112.5 MB，含 vendored
  `remotefunc==0.1.0`）与便携包 `autoit-flow-portable-0.8.1-win64.zip`（157.5 MB），包内 skill
  与仓库一致。便携包与离线 wheel 自检通过（版本 0.8.1、`doctor().healthy=True`、OCR/YOLO 正常）。
  0.8.0 制品保留不覆盖。

## 14. Skill A/B 实机测试与反馈修复（0.8.1 后续，2026-12-26）

- 统一任务：八爪鱼采集器免费版采集微博热搜（新建任务 → 本地采集 → 导出 → 删除任务）。A 使用
  0.8.0 wheel 内置 skill，B 使用当前 skill；两侧使用同一 0.8.0 库、同一份由评测方检索的参考教程。
  两个 agent 均成功采集 51 行并删除各自的任务；A 首次因 DSH 子进程为 Low 完整性被 Windows UIPI
  拦截，改由 Medium 完整性热 Runtime daemon 驱动后完成。完整对比报告和材料在 gitignored 的
  `artifacts/tmp/skill-eval/`。
- 根据两个 agent 的反馈修复：
  - `ocr.find().matches[]` 统一补充 `text`（整行）、`lineText`、`match`、`bbox` 和可得的
    `screenX/screenY/screenBbox`；
  - `window.info/list` 增加 `rect`，并明确低完整性下 `process` 为空时使用 title/class/pid/hwnd；
  - `input.click/move/key/type` 在 AutoIt 执行前比较 Runtime 与目标窗口的完整性，目标更高时抛
    `UIPI_BLOCKED`（新增错误码），提示从正常交互式桌面会话启动热 Runtime；
  - 对 Chromium/Electron 窗口的 `uia.query` 执行器等待上限收紧到 8 秒，执行器超时返回带
    `timedOut` 的空结果而不是中断脚本；
  - skill 增补：不熟悉的软件先查教程；1 秒循环稳态监听（像素变化率或 OCR 文本变化率 10%，二选一）、
    命中即点击、Chromium UIA、原生 #32770 对话框、完整性和远程方法签名等示例。
- 自动化：`PYTHONPATH=src python -m unittest discover -s tests\python -p "test_*.py" -v`：
  **81 tests，OK（skipped=4）**。新增 `tests/python/test_robustness.py` 2 项，补充 OCR match
  字段断言。未重新打包，`dist/`/`release/` 中的 0.8.1 制品仍包含本次修改前的 skill。

## 15. 自动化子项目 README 标准与 skill 打包（2026-12-27）

- 将 SKILL.md 中自动化子项目的目录结构块改为 tree 风格，加入 `README.md` 与
  `release/skill-<name>-<version>.zip`（后者为生成物）。
- 新增 skill 自述 [README.md](../skills/autoit-flow/README.md)，其中定义自动化子项目
  README 标准：YAML front matter 必填 `name`（DSH kebab-case）、`version`、`description`、
  `entry`；固定章节 `功能`、`环境与依赖`、`脚本清单`、`使用示例`、`输入输出`、`安全与权限`、
  `限制`，并要求 `version` 存在。
- 新增 `docs/skills/autoit-flow/scripts/validate_skill.py`：检查 `automation/`、`scripts/`、
  `templates/`、`docs/apps/`、`docs/scripts/`、`tests/`、README 格式和入口脚本。
  新增 `build_skill.py`：校验后生成 `<project>/release/skill-<name>-<version>.zip`；压缩包根目录为
  自动生成的 SKILL.md、README.md、automation/、scripts/、templates/、docs/，排除 tests/ 与 release/。
- 自动化：**91 tests，OK（skipped=4）**；新增 `tests/python/test_skill_packaging.py` 10 项。

## 结论与观察

- 截图 → OCR/颜色定位 → 返回屏幕坐标 → 参数传给点击函数 → 再验证的操作链路在网页与 Slay the Spire 2 上闭环成功；
  `region-color` / `region-text` 验证了“选区截图 + 颜色/文本”这条用户强调的路径。
- 上表中的“选区截图 + 颜色/文本”路径即 `examples/reusable_functions.py` 中 `find_color` /
  `find_text` 等函数的原型；复用方式改为 Python 函数组合。
- 当前限制：OCR（无论 Windows OCR 还是 RapidOCR）对游戏艺术字体/滤镜都可能识别较弱，需要代理视觉、模板匹配或 YOLO 检测兜底；
  游戏中定制渲染 UI 不一定能通过 OCR 文本命中。
- 后续建议：模板匹配/检测模型、OCR 预处理（放大/阈值）、按窗口捕获与重试等待；测试时注意 DPI 与
  窗口位置（物理像素坐标、截图 origin）。
- 监听能力：常驻轮询会持续占用 CPU/CPU 推理（尤其 OCR/YOLO/frame），应按需选择 `interval_ms`、
  `timeout_ms` 并优先使用窗口/文件/系统事件；对游戏自绘画面可用 `frame` 差异做低开销触发，再在
  触发时调用 OCR/模板/检测确认。当前不提供 UIA 事件订阅，`uia` 监听为轮询实现。
