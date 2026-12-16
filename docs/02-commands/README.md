# 02 命令与观察

本章说明常用 CLI 命令、观察原语与“观察 → 坐标 → 动作”的管道写法。

## 1. 输出与约定

每条 `af` 命令都输出一个 JSON 信封：

```json
{ "ok": true, "data": {}, "meta": { "traceId": "...", "elapsedMs": 12 } }
```

失败时 `ok=false`，并包含 `error.code`、`error.message` 和 `error.hint`；`meta.traceId` 可用于
`af trace show <traceId>` 排查。路径建议使用绝对路径；坐标和截图均为**物理屏幕像素**。

选择器通用写法：`--hwnd <数字>`、`--process <进程名>`、`--title <正则>`、`--class <类名>`、
`--index <序号>`。完整命令列表见 `af schema --json`，协议细节见 [实现契约](../reference/CONTRACTS.md)。

## 2. 常用命令

| 类别 | 命令示例 | 说明 |
| --- | --- | --- |
| 窗口 | `af window list --visible` / `af window activate --process notepad.exe` | 查窗口、激活、移动、最大化 |
| 截图 | `af screen shot -o shot.png` / `af screen shot --rect 0,0,800,600` | 全屏或选区截图 |
| 输入 | `af click --x 500 --y 300` / `af key "ctrl+s"` / `af type "你好"` | 鼠标、键盘、文本 |
| 进程 | `af process start steam.exe -applaunch 1483870` | 需要 L2 白名单放行 |
| 等待 | `af wait for window --process notepad.exe --timeout 10000` | 等待窗口/文件/进程状态 |
| 轨迹 | `af trace list` / `af trace show <traceId>` / `af trace last` | 查看执行历史 |
| 配置 | `af config get` | 查看 daemon、权限与观察配置 |

## 3. 观察原语

### 3.1 图像与颜色

```powershell
af image info shot.png
af image color sample shot.png --x 20 --y 20
af image color sample shot.png --mode average --rect 0,0,100,50
af image color sample shot.png --mode dominant --rect 0,0,100,50
af image color find shot.png --color "#ff8800" --tolerance 12 --origin "0,0"
```

- `sample` 支持 `point`（默认）、`center`、`average`、`dominant`。
- `find` 按每通道差值 `tolerance`（0–255，默认 12）匹配，找 4 邻域连通区域并按面积降序，
  `--occurrence N` 取第 N 大块。
- 传入截图 origin 后返回 `screenX/screenY`（也作为 `x/y`）；未传时只返回图像内坐标。
- 未找到时 `found=false`，坐标字段为 `null`，流程不会因为模板引用而崩溃。

### 3.2 OCR 文本

```powershell
af ocr read shot.png --lang zh-Hans-CN
af ocr find --image shot.png --text "开始" --origin "0,0" --lang zh-Hans-CN
af ocr find --image shot.png --text "开始" --regex
```

- 使用 Windows OCR，`--lang` 可用 `zh-Hans-CN`、`en-US` 等；省略时使用用户配置。
- 中文 OCR 常在字间插入空格，匹配会自动忽略空白；`--occurrence N` 选第 N 处。
- `ocr.read` 返回 `lines[]` 与 `boxes[]`（每行文本框），可以据此计算相对偏移。
- 艺术字体、游戏滤镜、图标场景 OCR 可能识别不出文字，此时改用颜色、视觉或检测模型。

### 3.3 选区管道（用户强调的用法）

```powershell
$shot = af screen shot --rect 800,450,500,300 -o C:\tmp\panel.png | ConvertFrom-Json
$hit = af image color find $shot.data.path --color "#3498db" --tolerance 4 `
  --origin "$($shot.data.x),$($shot.data.y)" | ConvertFrom-Json
if ($hit.data.found) { af click --x $hit.data.screenX --y $hit.data.screenY }
```

等价流程：`region-color` 做“选区截图 → 颜色查找”，`region-text` 做“选区截图 → OCR 查找”，
`locate-*` / `click-*` 是整屏版本与点击组合。示例流程已放在 `examples/flows/`。

## 4. 观察优先，坐标兜底

不要凭目测或上一轮截图硬编码坐标。先让观察原语（窗口/控件、OCR、颜色、后续的 YOLO/模板检测）
在运行时给出 `screenX/screenY`，再传给点击/拖拽。这样窗口移动、分辨率或 DPI 变化时流程仍然可用；
只有确实无法被观察识别的目标（例如唯一的自绘游戏按钮）才使用坐标兜底，并把坐标限制在最小原子流程中。
完整规范见 [Agent skill](../skills/autoit-flow/SKILL.md)。

下一步：[03 流程](<../03-flows/README.md>)。
