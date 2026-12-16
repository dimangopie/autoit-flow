// Executor smoke test. Run with: npx tsx tests/executor/smoke.mjs
// Non-interactive checks always run. Keyboard/mouse/notepad checks run only
// when no Draw & Guess or Steam processes are active (desktop coordination).
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, rmSync, statSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { createExecutorClient } from '../../src/executor/client.ts';
import { AfError } from '../../src/shared/errors.ts';

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(here, '..', '..');
const artifacts = join(repoRoot, 'artifacts', 'executor-tmp');
mkdirSync(artifacts, { recursive: true });

function findAutoIt() {
  if (process.env.AF_AUTOIT && existsSync(process.env.AF_AUTOIT)) return process.env.AF_AUTOIT;
  const local = process.env.LOCALAPPDATA || join(process.env.USERPROFILE || '', 'AppData', 'Local');
  const candidates = [
    join(local, 'Programs', 'AutoIt3', 'AutoIt3.exe'),
    'C:\\Program Files (x86)\\AutoIt3\\AutoIt3.exe',
    'C:\\Program Files\\AutoIt3\\AutoIt3.exe',
  ];
  const found = candidates.find((c) => existsSync(c));
  if (!found) throw new Error('AutoIt3.exe not found; set AF_AUTOIT');
  return found;
}

function gameOrSteamRunning() {
  try {
    const out = execFileSync(
      'powershell.exe',
      [
        '-NoProfile',
        '-Command',
        "Get-Process 'Draw&Guess','steam' -ErrorAction SilentlyContinue | Select-Object -ExpandProperty ProcessName",
      ],
      { encoding: 'utf8' },
    );
    return out.trim().length > 0;
  } catch {
    return false;
  }
}

let passed = 0;
let failed = 0;
const failures = [];
async function check(name, fn) {
  try {
    const info = await fn();
    passed++;
    console.log(`PASS ${name}${info !== undefined ? ' — ' + info : ''}`);
  } catch (err) {
    failed++;
    failures.push(name);
    console.log(`FAIL ${name}: ${err instanceof Error ? err.stack || err.message : String(err)}`);
  }
}

function assert(cond, msg) {
  if (!cond) throw new Error(msg);
}

async function expectCode(code, fn) {
  try {
    await fn();
  } catch (err) {
    if (err instanceof AfError && err.code === code) return;
    throw new Error(`expected AfError ${code}, got ${err instanceof Error ? err.name + ':' + err.message : String(err)}`);
  }
  throw new Error(`expected AfError ${code}, but call succeeded`);
}

const autoItPath = findAutoIt();
const client = createExecutorClient({
  autoItPath,
  dispatchScript: join(repoRoot, 'executor', 'dispatch.au3'),
  tmpDir: join(artifacts, 'client-tmp'),
  timeoutMs: 20000,
});

const interactive = !gameOrSteamRunning();
console.log(`AutoIt: ${autoItPath}`);
console.log(`Interactive (input/notepad) tests: ${interactive ? 'ON' : 'SKIPPED (Draw&Guess/steam running)'}`);

const cleanup = [];

await check('ping', async () => {
  const r = await client.call('ping');
  assert(r.pong === true, 'pong !== true');
  return JSON.stringify(r);
});

await check('window.list', async () => {
  const r = await client.call('window.list');
  assert(Array.isArray(r.windows), 'windows not array');
  assert(r.windows.length > 0, 'no windows listed');
  const w = r.windows[0];
  for (const k of ['hwnd', 'title', 'class', 'process', 'pid', 'x', 'y', 'width', 'height', 'visible', 'minimized', 'active']) {
    assert(k in w, `window entry missing ${k}`);
  }
  const unicode = r.windows.filter((x) => /[^\x00-\x7f]/.test(x.title || ''));
  return `${r.windows.length} windows; sample: ${JSON.stringify({ hwnd: w.hwnd, title: w.title, class: w.class, process: w.process, pid: w.pid })}; unicode titles: ${unicode.length}`;
});

await check('screen.info', async () => {
  const r = await client.call('screen.info');
  assert(Array.isArray(r.monitors) && r.monitors.length > 0, 'no monitors');
  return JSON.stringify(r.monitors);
});

await check('screen.capture monitor', async () => {
  const out = join(artifacts, 'capture-monitor.png');
  rmSync(out, { force: true });
  const r = await client.call('screen.capture', { output: out, monitor: 1 });
  assert(existsSync(out), 'file not created');
  assert(statSync(out).size > 1000, 'png too small');
  assert(r.width > 0 && r.height > 0, 'bad dimensions');
  assert(r.dpi && r.dpi.x > 0, 'missing dpi');
  return `${r.width}x${r.height} at (${r.x},${r.y}) dpi=${r.dpi.x}x${r.dpi.y} bytes=${statSync(out).size}`;
});

await check('screen.capture rect', async () => {
  const out = join(artifacts, 'capture rect with spaces.png');
  rmSync(out, { force: true });
  const r = await client.call('screen.capture', { output: out, rect: { x: 0, y: 0, width: 200, height: 120 } });
  assert(existsSync(out), 'file not created');
  assert(r.width === 200 && r.height === 120, 'unexpected dimensions');
  return `200x120 at (${r.x},${r.y})`;
});

await check('screen.capture window (first listed window)', async () => {
  const list = await client.call('window.list');
  const target = list.windows.find((w) => !w.minimized && w.width > 50 && w.height > 50 && w.title);
  if (!target) return 'no suitable window; skipped';
  const out = join(artifacts, 'capture-window.png');
  rmSync(out, { force: true });
  const r = await client.call('screen.capture', { output: out, hwnd: target.hwnd });
  assert(existsSync(out), 'file not created');
  assert(r.width === target.width && r.height === target.height, `rect mismatch ${r.width}x${r.height} vs ${target.width}x${target.height}`);
  return `hwnd ${target.hwnd} "${target.title}" ${r.width}x${r.height}`;
});

await check('window.info + window.tree', async () => {
  const list = await client.call('window.list');
  const target = list.windows.find((w) => w.title && w.width > 50) || list.windows[0];
  const info = await client.call('window.info', { hwnd: target.hwnd });
  assert(info.hwnd === target.hwnd, 'hwnd mismatch');
  const tree = await client.call('window.tree', { hwnd: target.hwnd, depth: 3, maxNodes: 50 });
  assert(Array.isArray(tree.controls), 'controls not array');
  return `hwnd ${target.hwnd} "${target.title}" controls=${tree.controls.length}`;
});

await check('cursor.position', async () => {
  const r = await client.call('cursor.position');
  assert(typeof r.x === 'number' && typeof r.y === 'number', 'bad cursor position');
  return `${r.x},${r.y}`;
});

await check('clipboard set/get with Unicode', async () => {
  const previous = await client.call('clipboard.get');
  const text = 'autoit-flow 测试 ✓ 中文路径';
  await client.call('clipboard.set', { text });
  const r = await client.call('clipboard.get');
  await client.call('clipboard.set', { text: previous.text ?? '' });
  assert(r.text === text, `roundtrip mismatch: ${JSON.stringify(r.text)}`);
  return `roundtrip ok: ${r.text}`;
});

await check('process.list', async () => {
  const r = await client.call('process.list');
  assert(Array.isArray(r.processes) && r.processes.length > 0, 'no processes');
  const me = r.processes.find((p) => p.name.toLowerCase() === 'powershell.exe' || p.name.toLowerCase() === 'explorer.exe');
  return `${r.processes.length} processes; sample: ${JSON.stringify(me)}`;
});

await check('error: unknown command -> USAGE_ERROR', async () => {
  await expectCode('USAGE_ERROR', () => client.call('no.such.command'));
});

await check('error: invalid window hwnd -> TARGET_NOT_FOUND', async () => {
  await expectCode('TARGET_NOT_FOUND', () => client.call('window.info', { hwnd: 999999999 }));
});

await check('error: window.move missing params -> USAGE_ERROR', async () => {
  const list = await client.call('window.list');
  await expectCode('USAGE_ERROR', () => client.call('window.move', { hwnd: list.windows[0].hwnd }));
});

await check('error: control.click without selector -> USAGE_ERROR', async () => {
  const list = await client.call('window.list');
  await expectCode('USAGE_ERROR', () => client.call('control.click', { hwnd: list.windows[0].hwnd }));
});

await check('error: control.click unknown control -> TARGET_NOT_FOUND', async () => {
  const list = await client.call('window.list');
  await expectCode('TARGET_NOT_FOUND', () =>
    client.call('control.click', { hwnd: list.windows[0].hwnd, class: 'NoSuchControlClass' }),
  );
});

await check('error: process.kill missing pid/name -> USAGE_ERROR', async () => {
  await expectCode('USAGE_ERROR', () => client.call('process.kill', {}));
});

await check('error: client timeout -> TIMEOUT', async () => {
  const probe = join(repoRoot, 'executor', 'dispatch.au3');
  const script = join(artifacts, 'hang.au3');
  // Minimal AutoIt script that never writes a response.
  await import('node:fs').then((fs) => fs.writeFileSync(script, 'Sleep(10000)\nExit(0)\n', 'ascii'));
  const c2 = createExecutorClient({
    autoItPath,
    dispatchScript: script,
    tmpDir: join(artifacts, 'client-tmp'),
    timeoutMs: 1500,
  });
  const t0 = Date.now();
  try {
    await expectCode('TIMEOUT', () => c2.call('ping'));
  } finally {
    await c2.close();
    rmSync(script, { force: true });
  }
  const elapsed = Date.now() - t0;
  assert(elapsed < 5000, `timeout took too long: ${elapsed}ms`);
  return `timed out in ~${elapsed}ms`;
});

if (interactive) {
  await check('input: launch notepad, type Chinese+ASCII, close', async () => {
    const started = await client.call('process.start', { path: 'notepad.exe' });
    assert(started.pid > 0, 'notepad pid not returned');
    let hwnd = 0;
    try {
      for (let i = 0; i < 40 && !hwnd; i++) {
        await new Promise((r) => setTimeout(r, 150));
        const list = await client.call('window.list');
        const w = list.windows.find((x) => x.pid === started.pid || (x.process || '').toLowerCase() === 'notepad.exe');
        if (w) hwnd = w.hwnd;
      }
      assert(hwnd, 'notepad window not found');
      await client.call('window.activate', { hwnd });
      // Windows 11 Notepad restores the previous session; clear any content first.
      await client.call('input.key', { keys: 'ctrl+a' });
      await client.call('input.key', { keys: 'delete' });
      await new Promise((r) => setTimeout(r, 150));
      const text = 'Hello autoit-flow 你好 world';
      await client.call('input.type', { text });
      await new Promise((r) => setTimeout(r, 300));
      // Verify through clipboard: select all + copy, compare.
      await client.call('input.key', { keys: 'ctrl+a' });
      await client.call('input.key', { keys: 'ctrl+c' });
      await new Promise((r) => setTimeout(r, 200));
      const got = await client.call('clipboard.get');
      assert(got.text === text, `typed text mismatch: ${JSON.stringify(got.text)}`);
      return `typed+verified: ${JSON.stringify(got.text)}`;
    } finally {
      if (hwnd) {
        try { await client.call('window.close', { hwnd, force: true }); } catch { /* ignore */ }
      } else {
        try { await client.call('process.kill', { pid: started.pid }); } catch { /* ignore */ }
      }
    }
  });

  await check('input: click/move/drag on notepad', async () => {
    const started = await client.call('process.start', { path: 'notepad.exe' });
    let hwnd = 0;
    let win = null;
    try {
      for (let i = 0; i < 40 && !hwnd; i++) {
        await new Promise((r) => setTimeout(r, 150));
        const list = await client.call('window.list');
        win = list.windows.find((x) => x.pid === started.pid || (x.process || '').toLowerCase() === 'notepad.exe');
        if (win) hwnd = win.hwnd;
      }
      assert(hwnd, 'notepad window not found');
      await client.call('window.activate', { hwnd });
      await client.call('window.show', { hwnd, state: 'minimize' });
      await new Promise((r) => setTimeout(r, 250));
      const minimizedInfo = await client.call('window.info', { hwnd });
      assert(minimizedInfo.minimized === true, 'window not minimized after window.show minimize');
      await client.call('window.show', { hwnd, state: 'restore' });
      await new Promise((r) => setTimeout(r, 250));
      const restoredInfo = await client.call('window.info', { hwnd });
      assert(restoredInfo.minimized === false, 'window still minimized after window.show restore');
      await client.call('window.activate', { hwnd });
      await client.call('window.move', { hwnd, x: 100, y: 100, width: 800, height: 600 });
      win = await client.call('window.info', { hwnd });
      // WinMove uses the raw Win32 rect while window.info reports the DWM visible
      // frame; the invisible Win11/10 border can be 1-8 px per side.
      assert(Math.abs(win.x - 100) <= 16 && Math.abs(win.y - 100) <= 16, `move position mismatch: ${win.x},${win.y}`);
      assert(Math.abs(win.width - 800) <= 16 && Math.abs(win.height - 600) <= 16, `move size mismatch: ${win.width}x${win.height}`);
      const cx = win.x + Math.round(win.width / 2);
      const cy = win.y + Math.round(win.height / 2);
      const m = await client.call('input.move', { x: cx, y: cy, durationMs: 150 });
      assert(m.x === cx && m.y === cy, 'move result mismatch');
      await client.call('input.click', { x: cx, y: cy });
      await client.call('input.drag', { from: { x: cx, y: cy }, to: { x: cx + 40, y: cy + 20 }, durationMs: 200 });
      const pos = await client.call('cursor.position');
      assert(
        Math.abs(pos.x - (cx + 40)) <= 2 && Math.abs(pos.y - (cy + 20)) <= 2,
        `cursor ended at ${pos.x},${pos.y}, expected ~${cx + 40},${cy + 20} (window ${win.x},${win.y},${win.width}x${win.height})`,
      );
      return `move/click/drag ok, cursor ${pos.x},${pos.y}`;
    } finally {
      if (hwnd) {
        try { await client.call('window.close', { hwnd, force: true }); } catch { /* ignore */ }
      }
    }
  });
} else {
  console.log('SKIP interactive input/notepad tests (Draw&Guess or steam is running)');
}

await client.close();
for (const f of cleanup) rmSync(f, { force: true });
console.log(`\n${passed} passed, ${failed} failed${failed ? ' — ' + failures.join(', ') : ''}`);
process.exitCode = failed ? 1 : 0;
