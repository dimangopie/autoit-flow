# 01 快速开始

本章带你在 Windows 上用 Python API 把 AutoIt Flow 跑起来，并完成第一次“看 → 动 → 再验证”的操作。

## 1. 准备环境

- Windows 10/11
- Python >= 3.10
- AutoIt v3（默认探测 `%LOCALAPPDATA%\Programs\AutoIt3\AutoIt3.exe` 和
  `C:\Program Files (x86)\AutoIt3\AutoIt3.exe`；也可以用 `AF_AUTOIT` 或配置项 `config.autoItPath` 指定）
- PowerShell（用于 Windows OCR 适配器）

## 2. 安装

在项目根目录执行：

```powershell
python -m pip install -e .
```

依赖只有 Pillow 与 PyYAML；AutoIt 脚本与 OCR 脚本随 Python 包一起安装，无需单独构建。
数据目录默认是 `%APPDATA%\autoit-flow\`，可用环境变量 `AF_HOME` 覆盖。目录中包含 `config.json`、
`traces/`、`flows/`、`templates/`、`models/`、`screenshots/`、`logs/`。

## 3. 第一次操作

```python
from autoit_flow import Runtime

with Runtime() as af:
    print(af.doctor()["healthy"])
    print(af.windows.list(visible_only=True))
    shot = af.screen.shot()
    print(shot["path"], shot["x"], shot["y"])
    print(af.image.info(shot["path"]))
    print(af.ocr.read(shot["path"], lang="zh-Hans-CN"))
```

- `Runtime()` 按需创建 AutoIt 执行器；`with` 退出时自动关闭，不会留下后台服务。
- `windows.list(visible_only=True)` 返回可见窗口（标题、进程、位置、大小）。
- `screen.shot()` 返回 PNG 路径和截图在屏幕上的 origin（`x,y`），坐标均为物理像素（150% DPI 时通常是 1.5 倍）。
- `image.info` 读取图片尺寸；`ocr.read` 用 Windows OCR 识别文字，没有文字也返回正常结果。

再验证一次安全的只读流程：

```python
from autoit_flow import Runtime

with Runtime() as af:
    print(af.flows.validate("examples/flows/desktop-check"))
    print(af.flows.save("examples/flows/desktop-check", force=True))
    print(af.flows.dry_run("desktop-check"))
    print(af.flows.run("desktop-check"))["outputs"]
```

`desktop-check` 只列出窗口、截图并提供 observe 快照，不会发送输入、不会启动或关闭进程。

## 4. 第一次动作与管道

观察结果不要手写成坐标，先让观察原语返回屏幕坐标，再执行动作：

```python
from autoit_flow import Runtime

with Runtime() as af:
    print(af.flows.save("examples/flows/locate-text", force=True))
    hit = af.flows.run("locate-text", {"text": "开始", "lang": "zh-Hans-CN"})["outputs"]
    print(hit["screenX"], hit["screenY"], hit["shotPath"])
```

在确认目标文字正确后，可以运行组合流程点击它（`click-text` 内部用 `flow.call` 复用 `locate-text`）：

```python
with Runtime() as af:
    af.flows.save("examples/flows/click-text", force=True)
    result = af.flows.run("click-text", {"text": "开始", "lang": "zh-Hans-CN"})
    print(result["outputs"])
```

也可以直接执行原子动作：

```python
with Runtime() as af:
    af.input.click(500, 300)
    af.input.key("ctrl+s")
    af.input.type("hello")
    af.input.drag(from_={"x": 100, "y": 100}, to={"x": 400, "y": 300})
```

每次操作后都要重新截图/OCR 验证，不要假设动作已经生效。`process.start`/`process.kill`
属于高风险 L2 操作，需要先在 `permissions.l2Allowlist` 中放行目标程序，或调用
`af.config.allow_l2("notepad.exe")`。

## 5. 常见问题

- **ImportError: autoit_flow**：确认用 `pip install -e .` 安装，或把 `src` 加入 `PYTHONPATH`。
- **找不到 AutoIt**：检查 AutoIt v3 安装路径，或设置 `AF_AUTOIT` / `config.autoItPath`。
- **点击位置偏了**：检查截图 origin 与 DPI；所有坐标都是物理像素，全屏截图通常是 `0,0,2560,1600`。
- **OCR 找不到游戏文字**：艺术字体/滤镜场景 OCR 可能失效，改用颜色定位或视觉兜底（见第 02、04 章）。

下一步：[02 API 与观察](<../02-commands/README.md>)。
