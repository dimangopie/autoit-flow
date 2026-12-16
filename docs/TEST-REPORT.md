# AutoIt Flow 场景测试报告

日期：2026-12-16 · 环境：Windows，2560×1600 主屏，150% DPI，`af` daemon `127.0.0.1:4123`。

测试目标：验证「观察（截图 / OCR / 颜色）→ 定位 → 动作 → 再观察」的管道式用法，
以及 `flow.call` 复用和选区截图（`rect` + `origin`）在真实桌面软件中的可用性。

## 1. 网页（Microsoft Edge，本地测试页）

页面：`artifacts/tests/web-test.html`。窗口移至主屏后，用全屏截图 + OCR 定位按钮。

| 步骤 | 命令/流程 | 结果 |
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
| **Cuphead**（Steam 268910） | CRT 风格标题与菜单。`af ocr read` 在标题界面返回 0 行；按 Enter 后菜单（开始/设置/DLC/退出）OCR 仍为 0 行，说明 Windows OCR 对艺术字体/滤镜较弱；用代理自身视觉定位 (1193,620) 点击，再按 `z` 进入存档页，OCR 识别出「新游」等片段。截图 `cuphead-01.png` ~ `cuphead-04.png`。 |
| **Balatro**（Steam 2379780） | 通过 Steam 启动后一直停在加载进度条（>60s），OCR 0 行；超时后结束进程。属于游戏启动环境问题，未进入可测试界面。 |
| **Brotato**（Steam 1942280） | Steam `-applaunch` 未拉起进程；直接启动 `Brotato.exe` 后短暂出现 1284×767 窗口随后退出，未能完成界面测试。 |

## 4. 自动化测试

```powershell
npm run typecheck
npm run build
npx tsx tests/vision/smoke.mjs      # 8 passed
node tests/core/smoke.mjs           # 19 passed, 1 skipped (interactive input skipped while Steam/game running)
npx tsx tests/flow/unit.ts          # 26 passed
node tests/flow/smoke.mjs           # 41 passed
npx tsx tests/executor/smoke.mjs    # 19 passed
```

`tests/core/smoke.mjs` 中的 `ocr read` 断言已从“应返回 OBSERVE_UNAVAILABLE”改为“实时截屏 OCR 成功”。

## 结论与观察

- 截图 → OCR/颜色定位 → 返回屏幕坐标 → 点击 → 再验证 的管道在网页与 Slay the Spire 2 上闭环成功；
  `region-color` / `region-text` 验证了“选区截图 + 颜色/文本”这条用户强调的路径。
- `flow.call` 复用（`click-text` 调 `locate-text`、`click-color` 调 `locate-color`）和 `flow.call` 的
  `save: { hit: outputs }` 均可用。
- 当前限制：Windows OCR 对游戏艺术字体/滤镜识别较弱，需要代理视觉、模板匹配或 YOLO 检测兜底；
  游戏中定制渲染 UI 不一定能通过 OCR 文本命中。
- 后续建议：模板匹配/检测模型、OCR 预处理（放大/阈值）、按窗口捕获与重试等待；测试时注意 DPI 与
  窗口位置（物理像素坐标、截图 origin）。
