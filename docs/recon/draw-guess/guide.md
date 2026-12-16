# Draw & Guess（你画我猜）Recon Guide — Steam → Private Room → 茶绘 → Canvas → Close

Recon date: 2026-12-16. Machine: Windows, single primary monitor. Game version: v2.1052S
(game settings dialog), Steam UI language: Simplified Chinese, game language: 简体中文.

**All coordinates in this guide are physical screen pixels** in a `2560×1600` coordinate
space (the game is fullscreen at `0,0,2560,1600`, so screen coordinates == window-relative
coordinates). The desktop is scaled at **150%**: DPI-unaware processes see `1707×1067`.
An AutoIt script MUST call `DllCall("user32.dll","bool","SetProcessDPIAware")` before
reading coordinates / taking screenshots, otherwise both screenshots and mouse coordinates
are in the 1707×1067 logical space and do not match this guide.

The game is a Unity window with no Win32 controls (no usable `window.tree`); all clicks are
coordinate clicks with screenshots for verification.

---

## 1. Launch

### Steam
Steam was not running. Launch:

```
"C:\Program Files (x86)\Steam\steam.exe"
```

- Auto-login to account **Mango** worked; no password / Steam Guard dialog appeared.
- First launch shows a blank "登录 Steam" splash window (~700×440 logical) for a few
  seconds, then the Steam main window. Startup took ~20 s.
- On this run a "2026 年 STEAM 回顾" promo modal appeared on top of the store page. It does
  **not** block launching the game via `-applaunch`. It can be ignored (or closed with its
  `关闭` button).

### Game
Preferred command (what worked):

```
"C:\Program Files (x86)\Steam\steam.exe" -applaunch 1483870
```

(`steam://rungameid/1483870` should be equivalent; not needed here.)

- Wait for a top-level window titled `Draw&Guess` owned by process `Draw&Guess.exe`
  (took < 20 s). Window rect: `0,0,2560,1600`, fullscreen borderless, foreground.
- Do not rely on the window class: the AutoIt probe returned an empty class list for the
  Unity window; match on title `Draw&Guess` and/or process `Draw&Guess.exe`.
- Exe: `D:\SteamLibrary\steamapps\common\Draw & Guess\beta\Draw&Guess.exe`.
- After the window appears, wait ~2–3 s for the main menu to finish loading.

---

## 2. Main menu → Create private room

![main menu](shots/01-main-menu.png)

Main menu shows the title 你画我猜 and two big tiles: 创建房间 (left/top) and 加入游戏.
Labels are in Simplified Chinese.

| Step | Action | Physical coord (x,y) | Notes / wait |
|---|---|---|---|
| 1 | Click **创建房间** (Create Room) | `954, 950` | Tile spans roughly x 711–1197, y 695–1177. Wait ~1.5 s. |
| 2 | Two buttons appear on the left: **公开** (Public) and **私人** (Private) | — | See below. |
| 3 | Click **私人** (Private) | `938, 1013` | 公开 is at `938, 854`; 私人 is at `938, 1013` (x 722–1162). Wait ~2 s. |

![create room panel](shots/02-create-room-panel.png)

After clicking 私人 the room is created and entered immediately. A **游戏模式 (game mode)**
selection dialog pops up over the room (screenshot below). No room code/password is shown;
the room is private (a closed padlock icon is visible in the room top bar), and the mode
line shows the player count (1-16 for 茶绘).

### 2.1 Mode selection dialog (游戏模式)

![mode dialog initial](shots/03-mode-dialog-initial.png)

Mode cards in the top row, each with an icon, Chinese name and supported player count
(observed at 2560×1600; y ≈ 186–380):

| # | Name | Meaning | Players |
|---|---|---|---|
| 1 | 茶绘 | Tea-draw / free shared canvas (TARGET) | 1–16 |
| 2 | 接龙 | Relay / chain drawing | 4–16 |
| 3 | 漫画 | Comic strips | 2–16 |
| 4 | 竞猜 | Guess / quiz | 2–16 |
| 5 | 机器眼 | Robot eye | 1–16 |
| 6 | 大逃杀 | Battle royale | 1–16 |

**Card order is dynamic:** the currently selected mode is always displayed **first** and
highlighted **yellow**, with a thin vertical separator after it; the remaining modes follow
in the fixed order 接龙, 漫画, 竞猜, 机器眼, 茶绘, 大逃杀. So the 茶绘 card position depends
on the current mode:

- If current mode is 漫画 (as in the screenshot above, card order 漫画, 接龙, 竞猜, 机器眼,
  茶绘, 大逃杀): 茶绘 is the **5th** card → click center **`1611, 283`**.
- If 茶绘 is already the selected mode it is the **1st** card → center `791, 283`.
- In general: identify 茶绘 by its label text (the card with the cat painting on paper and
  "1 - 16"); do not hard-code an index. Card centers in the 6-column row:
  `791, 283` (1st), `1029, 283` (2nd), `1224, 283` (3rd), `1417, 283` (4th),
  `1611, 283` (5th), `1803, 283` (6th).

Below the cards is a 主题 (theme) section with 名称 (name) text field (empty, optional in
our run) and the two dialog buttons:

- **确认** (Confirm, green): **`1480, 1397`** (x 1371–1593, y 1361–1431)
- **取消** (Cancel, red): `1740, 1397`

Clicking a mode card moves it to the first slot and turns it yellow. The screenshot below
shows the dialog after reopening it from the room (current mode 漫画): 茶绘 is the 5th card
at `1611, 283`; after clicking it, it snaps to the first slot and becomes yellow:

![mode dialog reopened](shots/04-mode-dialog-reopened.png)
![chahui selected](shots/05-mode-chahui-selected.png)

**Mode-switch procedure that was verified end-to-end** (this is the reliable path):

1. In the room lobby open the **房间** tab (`331, 180`).
2. Click the big blue **mode info card** on the right side of the clipboard area (shows the
   current mode icon + name). The card spans roughly x 1574–2377, y 353–557; a click at
   **`1717, 445`** worked.
3. The 游戏模式 dialog opens. Click the **茶绘** card (in our run, 5th card at `1611, 283`).
   It moves to the first position and is highlighted yellow.
4. Click **确认** at `1480, 1397`. Wait ~1 s.
5. Verify in the 房间 tab: the right-hand info card now shows the 茶绘 icon + label 茶绘, and
   the player-count pill in the top bar changes to **1-16**. In chat you will see
   "游戏模式已更改！ 词库列表已更改！".

> Pitfall observed: right after room creation the dialog already showed 茶绘 yellow/first,
> but clicking that first card and 确认 landed in **漫画** mode (lobby panel showed 漫画,
> 2-16). Either the initially highlighted card was not what got applied or clicking the
> preselected card is unreliable. Always verify the lobby's mode card; if wrong, reopen the
> dialog via the mode card and follow steps 2–5 above (which did produce 茶绘).

---

## 3. Room lobby (茶绘) & switching to the canvas

![room lobby chahui](shots/06-room-lobby-chahui.png)

The room has two tabs at the top-left:

| Element | Physical coord | Notes |
|---|---|---|
| Back arrow (leave room) | `120, 178` | Opens "您真的要离开房间吗？" confirm (see §6) |
| 房间 tab (room, players + chat + mode card) | `331, 180` | Yellow when active |
| 茶绘 tab (the drawing canvas) | `563, 180` | Yellow when active; click to open the canvas |
| Mode info card (opens 游戏模式 dialog) | `1717, 445` | Only on 房间 tab |

Top bar icons (canvas and room tab, left→right):
invite/people-add `1081, 184`, save/export image `1216, 184`, lock `1480, 159`,
flag `1614, 159`, player-count pill (here `1-16`) `1765, 159`, `ISRG` (theme/word list)
`1988, 159`, people `2245, 159`, alert `2345, 159`, gear (settings) `2444, 159`.

**茶绘 has no 准备就绪 / Ready / Submit button.** In 房间 tab the lobby shows only the player
card (DiMango, crown = host), the mode info card and the chat panel with a send (paper
plane) button. (In other modes, e.g. 漫画, a green 准备就绪 button appears at the bottom of
the chat panel around `2258, 1244` and the lobby shows mode parameters; in 茶绘 it is
absent.) Drawing in 茶绘 is live/shared on the canvas; there is no per-turn submit or finish
step. The only "commit-like" actions are the canvas save/export icon (top bar `1216, 184`)
and leaving the room.

Click the **茶绘** tab at `563, 180` and wait ~1 s to open the canvas.

---

## 4. Canvas and tools

![canvas empty](shots/07-canvas-empty.png)

### Canvas area
- The white drawing page occupies roughly **x 226–2440, y 242–1387** (≈ 2214×1145 px) on
  the 2560×1600 screen. The left tool column (x < ~310), the top tab strip (y < ~210), the
  bottom-right mini controls (x > ~2180, y > ~1310) and the right chat tab (x > ~2410)
  overlay the page, so use an inset safe area for drawing, e.g. **x 330–2380, y 260–1300**.
- Verified: a drag from `(400,300)` to `(2300,1350)` (brush selected) drew across the page.
- Strokes are rendered with "high line smoothness" (高线条流畅度, enabled by default in
  settings), so the rendered stroke lags and can end short of the final mouse position
  (our test ended ~`2206,1288` for a release at `2300,1350`). Pause briefly at the end of
  a drag before MouseUp, and/or extend the drag past the intended endpoint.
- Rendering of a stroke can take a fraction of a second to a second; wait ≥ 1 s before
  taking the verification screenshot.

### Selecting a tool (important)
On a freshly opened canvas **no tool is selected** and drags do nothing. Click the brush
tool first, or press `b` (verified: `b`/brush click highlights the tool with a dark rounded
square; pressing `e` switches to the eraser and un-highlights the brush).

Tool column (x ≈ 256 for all, physical y):

| Tool | Physical coord | Shortcut (from 键盘快捷键 tab) | Notes |
|---|---|---|---|
| Tool-set button (diamond "2") | `256, 320` | — | Unclear; not needed |
| Brush size (circle w/ dot) | `256, 399` | Mouse wheel up/down | 增大/缩小笔刷 |
| **Brush / pen** | **`256, 475`** | `b` | Must be selected to draw; verified |
| Eraser (single line) | `256, 587` | `e` | |
| Eraser (multi, grayed) | `256, 657` | `r` | |
| Eraser (filled, grayed) | `256, 730` | — | |
| Fill bucket | `256, 840` | `f` | |
| Polygon tool | `256, 919` | `s` | |
| Eyedropper | `256, 1027` | `space` | |
| Color picker (rainbow) | `256, 1092` | `a` = set background color | opens color UI (not tested) |
| **Color swatch 1 (ochre)** | **`256, 1163`** | `0`–`9` palette colors | verified: selected color turns the stroke ochre |
| Color swatch 2 (dark navy) | `256, 1213` | | |
| Color swatch 3 (dark purple) | `256, 1264` | | |
| Palette / more colors | `256, 1344` | | opens palette (not tested) |

### Undo / redo / clear controls (bottom-right of the page)
- Undo (curved left arrow): **`2205, 1340`** — verified: removes the last stroke per click
  (used twice to clear both test strokes).
- Redo (curved right arrow): `2275, 1340`.
- Clear/trash (red trash can): `2391, 1340`. **Did not clear anything in our tests**
  (single and double click had no visible effect). The 键盘快捷键 tab documents
  `清空画布 = delete`, but sending `Delete` via AutoIt also had no visible effect on this
  screen. Recommended reliable way to clear: click **Undo** repeatedly (or `ctrl+z`).

### Drawing test that worked
1. Click brush `256, 475` (or key `b`).
2. Drag e.g. `(800,600) → (1300,800)` with ~20–30 interpolated mouse-move steps and
   ~15 ms between them, then wait ~1 s and screenshot → a black stroke is drawn.
3. Click color swatch `256, 1163`, drag `(900,1000) → (1400,1100)` → ochre stroke.
4. Clear via Undo `2205, 1340` (twice) → canvas blank again.

![brush selected](shots/09-brush-selected.png)
![stroke drawn](shots/10-stroke-drawn.png)
![color and stroke](shots/11-color-and-stroke.png)
![undo](shots/12-undo.png)

### Settings & keyboard shortcuts
Gear at `2444, 159` opens 设置 / 键盘快捷键 / 账号. Click the 键盘快捷键 tab at
`1132, 324`; the 取消 button of that dialog is at `1749, 1309` (确认 at `1463, 1309`).

![shortcuts](shots/08-shortcuts.png)

Documented shortcuts: 笔刷 `b`; 增大笔刷 wheel-up; 缩小笔刷 wheel-down; 清空画布 `delete`;
单线条橡皮 `e`; 设置背景颜色 `a`; 多线条橡皮 `r`; 填充工具 `f`; 多边形工具 `s`;
拾色吸管 `space`; 像素艺术直线工具 `x`; 撤销 `ctrl+z`; 重画 `ctrl+y`; 聊天 `enter`;
内容审核 `m`; 调色板颜色 `0`–`9`.

Settings shown: 语言 简体中文, 服务器地区 全球, 全屏 checked, 分辨率 dropdown `2560×1440`,
最大 FPS 120; 高线条流畅度 checked. (Despite the dropdown, the actual window covers the full
2560×1600 screen.)

### Chat side panel
- Closed state: blue chat tab at **`2457, 741`** (right edge of the page). Click opens a
  pink clipboard panel covering the right part of the canvas (including the undo/redo/trash
  buttons at y=1340).
- Open state: the tab moves to **`1608, 744`**; click it there to collapse the panel. Do not
  click `2457, 741` while open — that hits the panel body and does nothing.

![chat panel](shots/13-chat-panel.png)

---

## 5. Submit / ready / finish

- In **茶绘** mode there is **no submit, ready or finish button** on the canvas or lobby.
  The canvas is shared live between players (1–16). What you draw appears immediately for
  everyone; leave/exit is the only way to end.
- If a flow needs a "ready"-style action, that exists only in other modes (e.g. 漫画): the
  green **准备就绪** button at the bottom of the chat panel (observed around `2258, 1244`),
  which is not present after switching to 茶绘.

---

## 6. Closing

1. **Leave the room (optional but clean)**: in the canvas or room tab click the back arrow
   `120, 178`. A confirm dialog appears: "您真的要离开房间吗？" with
   **确认** (green) at **`1145, 865`** and 取消 (red) at `1411, 865`. Click 确认 (in our run
   the first click did not register; a second click at the same place worked). Wait ~1 s →
   back at the main menu (你画我猜, 创建房间 / 加入游戏).

   ![leave room confirm](shots/14-leave-room-confirm.png)

2. **Exit the game from the main menu**: click the red **退出** button at top-right,
   **`2365, 204`**. In our run it required a second click (first click produced no
   reaction); after the effective click the process exited within ~1.5 s. Verify
   `Draw&Guess.exe` is gone.
   - `Send("%{F4}")` (Alt+F4) did **not** close the game (game ignored it / no effect).
     Prefer the 退出 button; `WinClose`/WM_CLOSE was not tested.
3. **Exit Steam**: run `"C:\Program Files (x86)\Steam\steam.exe" -shutdown` and wait ~8 s.
   Verify no process names matching `steam` (steam.exe, steamwebhelper.exe, SteamService.exe)
   remain. (Closing Steam's window with X only minimizes to the tray; use `-shutdown`.)

After this recon, `Get-Process | Where-Object { $_.ProcessName -match 'Draw|Guess|steam' }`
returned nothing.

---

## 7. Pitfalls / uncertainties summary

1. **DPI**: 150% scaling — always `SetProcessDPIAware`; use the 2560×1600 physical coords
   above. Without it AutoIt sees 1707×1067.
2. **First click sometimes swallowed**: several times (main-menu 退出, leave-room 确认) the
   first synthetic click after another process/screenshot did not register; a repeat click
   worked. Re-activate the window (`WinActivate("Draw&Guess")`) and/or retry the click if
   the expected screen change is not visible. Other agents' AutoIt error dialogs on the
   shared desktop can also steal foreground mid-flow (during recon, dialogs from another
   agent's `executor/commands/window.au3` popped up repeatedly; dismissed by clicking their
   确定 button). Check that the game is foreground before clicking.
3. **Mode card ordering changes** (selected mode first) — identify 茶绘 by its label, not a
   fixed index. Verify the lobby mode card says 茶绘 and the pill says 1-16; if not, reopen
   the mode dialog via the mode card (`1717, 445`) and pick 茶绘 explicitly.
4. **No tool selected on fresh canvas** — drags do nothing until brush `b` / `256, 475`.
5. **Brush smoothing** makes strokes lag/short; wait ≥ 1 s before screenshots and pause at
   drag end.
6. **Clear/Delete unreliable** — use Undo (`2205, 1340`) repeatedly.
7. **Chat panel covers canvas and undo/trash buttons** when open; toggle it via `1608, 744`
   while open, `2457, 741` while closed.
8. Game labels are Simplified Chinese; if the game language is changed to English the
   labels become "Create Room", "Private", "Tea Draw" (translation guess) — the recon was
   done in Chinese only. 茶绘 is the only mode with a dedicated shared-canvas tab and 1-16
   players; that is how it is recognized.
9. The game/Steam startup waits (~20 s game, ~20 s Steam) should be replaced by waiting for
   process/window existence with a timeout rather than fixed sleeps.

---

## 8. Raw recon scripts (throwaway)

Kept under `artifacts/recon/` (not part of docs):
- `act.au3` — generic action helper: `info` (screen size, cursor, window list),
  `shot <path> [x y w h]`, `click x y`, `dclick x y`, `rclick`, `move`, `drag x1 y1 x2 y2 [steps]`,
  `key <Send string>`, `type`, `activate <title-substr>`, `sleep`. Calls `SetProcessDPIAware`.
- `launch_steam.au3` — `Run` Steam exe.
- `dismiss_errors.au3` — closes stray `AutoIt Error` dialogs (for the shared-desktop noise
  encountered during recon).
- `analyze.ps1`, `stroke_bbox.ps1` — pixel analysis helpers used to measure the white
  canvas bounds and stroke endpoints.
- `shots/` — full-resolution raw screenshots (2560×1600); the resized (1280×800) curated
  copies live in `docs/recon/draw-guess/shots/`.
