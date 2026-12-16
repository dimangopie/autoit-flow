# 01 快速开始

本章带你在 Windows 上把 AutoIt Flow 跑起来，并完成第一次“看 → 动 → 再验证”的操作。

## 1. 准备环境

- Windows 10/11
- Node.js >= 22
- AutoIt v3（默认探测 `%LOCALAPPDATA%\Programs\AutoIt3\AutoIt3.exe` 和
  `C:\Program Files (x86)\AutoIt3\AutoIt3.exe`；也可以用 `AF_AUTOIT` 或配置项 `config.autoItPath` 指定）
- PowerShell（用于 Windows OCR 适配器）

## 2. 安装与构建

在项目根目录执行：

```powershell
npm install
npm run build
npm link          # 注册全局 af 命令；不想全局安装可用 node dist/cli/main.js 代替 af
af doctor
af daemon status
```

`af` 命令启动时会自动按需启动本地 daemon（`af daemon start` 也可手动启动）。数据目录默认是
`%APPDATA%\autoit-flow\`，可用环境变量 `AF_HOME` 覆盖。目录中包含 `config.json`、`daemon.json`、
`traces/`、`flows/`、`templates/`、`models/`、`screenshots/`、`logs/`。

## 3. 第一次操作

先确认能观察桌面：

```powershell
af window list --visible
$shot = "$env:APPDATA\autoit-flow\screenshots\first.png"
af screen shot -o $shot
af image info $shot
af ocr read $shot --lang zh-Hans-CN
```

- `window list` 返回可见窗口（标题、进程、位置、大小）。
- `screen shot` 输出 PNG 路径和截图在屏幕上的 origin（`x,y`），坐标均为物理像素（150% DPI 时通常是 1.5 倍）。
- `image info` 读取图片尺寸；`ocr read` 用 Windows OCR 识别文字，没有文字也返回正常 JSON。

再验证一次安全的只读流程：

```powershell
af flow validate examples/flows/desktop-check
af flow save examples/flows/desktop-check
af flow run desktop-check --dry-run
af flow run desktop-check
```

`desktop-check` 只列出窗口、截图并提供 observe 快照，不会发送输入、不会启动或关闭进程。

## 4. 第一次动作与管道

观察结果不要手写成坐标，先让观察原语返回屏幕坐标，再执行动作：

```powershell
af flow save examples/flows/locate-text
af flow run locate-text --input text=开始 --lang zh-Hans-CN
# 返回中找到的 screenX/screenY、bbox 与 screenshot 路径
```

在确认目标文字正确后，可以调用组合流程点击它（`click-text` 内部用 `flow.call` 复用 `locate-text`）：

```powershell
af flow save examples/flows/click-text
af flow run click-text --input text=开始 --lang zh-Hans-CN
```

也可以直接执行原子命令：

```powershell
af click --x 500 --y 300
af key "ctrl+s"
af type "hello"
af drag --from "100,100" --to "400,300"
```

每次操作后都要重新截图/OCR 验证，不要假设动作已经生效。`process start`/`process kill`
属于高风险 L2 操作，需要先在 `permissions.l2Allowlist` 中放行目标程序。

## 5. 常见问题

- **`af` 不是内部或外部命令**：重新打开终端，或直接用 `node dist/cli/main.js`。
- **daemon 没启动 / 端口冲突**：执行 `af daemon status`，必要时 `af daemon stop` 后重试。
- **点击位置偏了**：检查截图 origin 与 DPI；所有坐标都是物理像素，全屏截图通常是 `0,0,2560,1600`。
- **OCR 找不到游戏文字**：艺术字体/滤镜场景 OCR 可能失效，改用颜色定位或视觉兜底（见第 02、04 章）。

下一步：[02 命令与观察](<../02-commands/README.md>)。
