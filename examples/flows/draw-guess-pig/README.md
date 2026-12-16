# draw-guess-pig — draft example flow

**Status: draft.** This flow is a skeleton for an end-to-end Draw & Guess session. It was
built from earlier manual UI exploration; it has only been validated structurally
(`flow.validate` / `--dry-run`), not executed end-to-end.

## What it does

1. Starts Steam with `-applaunch 1483870` and waits for the `Draw&Guess` window
   (`Draw&Guess.exe`).
2. Activates the game window and clicks through the main menu: 创建房间 → 私人 →
   mode card → 茶绘 → 确认.
3. Opens the 茶绘 tab, selects a brush and a colour swatch, then draws a rough pig with a
   few `input.drag` strokes and clicks.
4. Takes a screenshot (`steps.snapshot-canvas.path`, exposed as the `canvasShot` output),
   clicks undo, backs out of the room and exits the game.
5. Runs `steam.exe -shutdown` and waits for Steam's process to disappear.

## Coordinates

All `x`/`y` and `from`/`to` values are **absolute screen pixels** on a 2560×1600 desktop at
150% DPI scaling. The game is fullscreen at `0,0,2560,1600`, so screen coordinates equal
window-relative coordinates. The targets below were measured during earlier manual UI exploration:

| UI element | x | y |
| --- | --- | --- |
| 创建房间 | 954 | 950 |
| 私人 | 938 | 1013 |
| mode card | 1717 | 445 |
| 茶绘 (mode) | 1611 | 283 |
| 确认 (room) | 1480 | 1397 |
| 茶绘 tab | 563 | 180 |
| brush | 256 | 475 |
| colour swatch | 256 | 1163 |
| canvas area | 330–2380 | 260–1300 |
| undo | 2205 | 1340 |
| back | 120 | 178 |
| confirm back | 1145 | 865 |
| 退出 | 2365 | 204 |

The drawing stroke coordinates are **placeholders** inside the canvas area — replace them
with calibrated strokes before relying on the resulting picture.

## Known limitations (tune before real use)

- **No settle delay.** The engine has no sleep step; earlier observations recommend ~2–3 s after
  the game window appears for the main menu to finish loading. Add a `wait.for` step or
  handle retries on the target machine.
- **Missed clicks.** Earlier observations report that the first synthetic click after another
  process/screenshot may not register; re-activating the game window or retrying helps.
- The game is a Unity window with no Win32 controls, so this flow clicks coordinates
  rather than selecting controls by name.

## Running

```powershell
af flow validate examples/flows/draw-guess-pig
af flow run draw-guess-pig --dry-run --input steamExe="C:\Program Files (x86)\Steam\steam.exe"
```

`process.start` needs `process.start` permission in the daemon config (see
`docs/reference/CONTRACTS.md`).
