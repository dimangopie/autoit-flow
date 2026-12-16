import { existsSync, mkdirSync } from 'node:fs';
import { dirname, isAbsolute, join, resolve } from 'node:path';
import { ensureDataDirs, getDataDir, getPaths, type AfConfig } from '../../config.js';
import { AfError } from '../../shared/errors.js';
import type { ControlNode, ObserveSnapshot, ScreenshotResult, WindowInfo, WindowSelector } from '../../shared/types.js';
import type { RequestContext } from '../context.js';
import { buildDoctorReport, collectLocalFacts } from '../doctor.js';
import {
  checkL2Allowlist,
  processKillCandidates,
  processStartCandidates,
  requireL2,
  wildcardMatch,
} from '../permissions.js';
import type { CommandRegistry } from '../registry.js';
import { filterWindows, listWindows, resolveWindow, selectorFromArgs } from '../selector.js';
import { updateConfig, patchFromPath } from '../../store/config-store.js';
import { exportTrace, findTrace, recentTraces } from '../../store/traces.js';

type Args = Record<string, unknown>;

function isObj(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

function optString(v: unknown, name: string): string | undefined {
  if (v === undefined || v === null) return undefined;
  if (typeof v !== 'string') throw new AfError('USAGE_ERROR', `${name} must be a string`);
  return v;
}

function reqString(args: Args, key: string, hint?: string): string {
  const v = args[key];
  if (typeof v !== 'string' || v.length === 0) {
    throw new AfError('USAGE_ERROR', `Missing required argument "${key}"`, hint ? { hint } : {});
  }
  return v;
}

function optNumber(v: unknown, name: string): number | undefined {
  if (v === undefined || v === null || v === '') return undefined;
  const n = typeof v === 'number' ? v : Number(v);
  if (!Number.isFinite(n)) throw new AfError('USAGE_ERROR', `${name} must be a number, got: ${String(v)}`);
  return n;
}

function reqNumber(args: Args, key: string, hint?: string): number {
  const n = optNumber(args[key], key);
  if (n === undefined) {
    throw new AfError('USAGE_ERROR', `Missing required argument "${key}"`, hint ? { hint } : {});
  }
  return n;
}

function optBoolean(v: unknown): boolean | undefined {
  if (v === undefined || v === null) return undefined;
  if (typeof v === 'boolean') return v;
  if (v === 'true' || v === '1') return true;
  if (v === 'false' || v === '0') return false;
  return Boolean(v);
}

function parseMods(v: unknown): string[] | undefined {
  if (v === undefined || v === null) return undefined;
  if (Array.isArray(v)) return v.map((x) => String(x));
  if (typeof v === 'string') {
    const parts = v.split(',').map((s) => s.trim()).filter(Boolean);
    return parts.length ? parts : undefined;
  }
  throw new AfError('USAGE_ERROR', 'mods must be an array of strings or a comma-separated string');
}

function parsePoint(v: unknown, name: string): { x: number; y: number } {
  if (isObj(v)) {
    const x = optNumber(v.x, `${name}.x`);
    const y = optNumber(v.y, `${name}.y`);
    if (x === undefined || y === undefined) throw new AfError('USAGE_ERROR', `${name} requires numeric x and y`);
    return { x, y };
  }
  if (typeof v === 'string') {
    const parts = v.split(',').map((s) => Number(s.trim()));
    if (parts.length === 2 && parts.every(Number.isFinite)) return { x: parts[0], y: parts[1] };
  }
  throw new AfError('USAGE_ERROR', `${name} must be {x,y} or "x,y"`);
}

function parseRect(v: unknown): { x: number; y: number; width: number; height: number } {
  if (isObj(v)) {
    const x = optNumber(v.x, 'rect.x');
    const y = optNumber(v.y, 'rect.y');
    const width = optNumber(v.width, 'rect.width');
    const height = optNumber(v.height, 'rect.height');
    if (x === undefined || y === undefined || width === undefined || height === undefined) {
      throw new AfError('USAGE_ERROR', 'rect requires x, y, width, height');
    }
    if (width < 0 || height < 0) throw new AfError('USAGE_ERROR', 'rect width/height must be >= 0');
    return { x, y, width, height };
  }
  if (typeof v === 'string') {
    const parts = v.split(',').map((s) => Number(s.trim()));
    if (parts.length === 4 && parts.every(Number.isFinite)) {
      return { x: parts[0], y: parts[1], width: parts[2], height: parts[3] };
    }
  }
  throw new AfError('USAGE_ERROR', 'rect must be {x,y,width,height} or "x,y,w,h"');
}

function resolveOutputPath(output: unknown, fallbackName: string): string {
  const dir = getPaths().screenshotsDir;
  if (typeof output === 'string' && output.length > 0) {
    return isAbsolute(output) ? output : resolve(getDataDir(), output);
  }
  return join(dir, fallbackName);
}

/** Activate the window named by `window` / `selector` / `hwnd` args when present. */
async function activateIfRequested(ctx: RequestContext, args: Args): Promise<WindowInfo | undefined> {
  const sel = selectorFromArgs(args, ['window', 'selector', 'match']);
  if (!sel) return undefined;
  const w = await resolveWindow(ctx, args, ['window', 'selector', 'match']);
  await ctx.exec('window.activate', { hwnd: w.hwnd });
  return w;
}

// ---------------------------------------------------------------------------
// system.*
// ---------------------------------------------------------------------------

async function systemDoctor(_args: Args, ctx: RequestContext): Promise<unknown> {
  const facts = collectLocalFacts();
  const daemon = {
    ok: true,
    message: `daemon running (pid ${process.pid}, port ${ctx.runtime.port})`,
    details: {
      pid: process.pid,
      port: ctx.runtime.port,
      version: ctx.runtime.version,
      uptimeMs: Date.now() - ctx.runtime.startedAt,
      logFile: ctx.runtime.logger.logFile,
    },
  };
  return buildDoctorReport(facts, daemon, ctx.runtime.version);
}

// ---------------------------------------------------------------------------
// config.*
// ---------------------------------------------------------------------------

async function configSet(args: Args, ctx: RequestContext): Promise<unknown> {
  let patch: Record<string, unknown>;
  if (isObj(args.patch)) {
    patch = args.patch;
  } else if (typeof args.key === 'string' && args.key.length > 0) {
    patch = patchFromPath(args.key, args.value);
  } else if (Object.keys(args).length > 0 && !('key' in args) && !('patch' in args)) {
    // Allow passing the patch fields directly (e.g. { permissions: { l2Allowlist: [...] } }).
    patch = args;
  } else {
    throw new AfError('USAGE_ERROR', 'config.set requires { patch } or { key, value }', {
      hint: `Example: af config set permissions.l2Allowlist '["steam.exe","steam://*"]'`,
    });
  }
  const updated = updateConfig(patch);
  if ('daemonPort' in patch) {
    ctx.warn('daemonPort changes take effect after the daemon is restarted (af daemon stop; then any command auto-starts it).');
  }
  return updated;
}

// ---------------------------------------------------------------------------
// window.*
// ---------------------------------------------------------------------------

async function windowList(args: Args, ctx: RequestContext): Promise<unknown> {
  const visibleOnly = optBoolean(args.visibleOnly) ?? false;
  const data = await ctx.exec<{ windows?: WindowInfo[] }>('window.list', { visibleOnly });
  return { windows: Array.isArray(data?.windows) ? data.windows : [] };
}

async function windowInfo(args: Args, ctx: RequestContext): Promise<unknown> {
  return resolveWindow(ctx, args);
}

async function windowActivate(args: Args, ctx: RequestContext): Promise<unknown> {
  const w = await resolveWindow(ctx, args);
  await ctx.exec('window.activate', { hwnd: w.hwnd });
  return { hwnd: w.hwnd, window: w };
}

async function windowClose(args: Args, ctx: RequestContext): Promise<unknown> {
  const w = await resolveWindow(ctx, args);
  const force = optBoolean(args.force) ?? false;
  const data = await ctx.exec<{ closed?: boolean }>('window.close', { hwnd: w.hwnd, force });
  return { hwnd: w.hwnd, closed: data?.closed ?? true, window: w };
}

async function windowShow(args: Args, ctx: RequestContext): Promise<unknown> {
  const state = String(args.state ?? '').toLowerCase();
  if (!['maximize', 'minimize', 'restore'].includes(state)) {
    throw new AfError('USAGE_ERROR', `window.show requires state: maximize | minimize | restore (got "${state || 'none'}")`);
  }
  const w = await resolveWindow(ctx, args);
  await ctx.exec('window.show', { hwnd: w.hwnd, state });
  return { hwnd: w.hwnd, state, window: w };
}

async function windowMove(args: Args, ctx: RequestContext): Promise<unknown> {
  const x = reqNumber(args, 'x');
  const y = reqNumber(args, 'y');
  const width = reqNumber(args, 'width');
  const height = reqNumber(args, 'height');
  const w = await resolveWindow(ctx, args);
  await ctx.exec('window.move', { hwnd: w.hwnd, x, y, width, height });
  return { hwnd: w.hwnd, x, y, width, height, window: w };
}

async function windowTree(args: Args, ctx: RequestContext): Promise<unknown> {
  const w = await resolveWindow(ctx, args);
  const depth = optNumber(args.depth, 'depth');
  const maxNodes = optNumber(args.maxNodes, 'maxNodes');
  const params: Record<string, unknown> = { hwnd: w.hwnd };
  if (depth !== undefined) params.depth = depth;
  if (maxNodes !== undefined) params.maxNodes = maxNodes;
  const data = await ctx.exec<{ controls?: ControlNode[] }>('window.tree', params);
  return { hwnd: w.hwnd, window: w, controls: Array.isArray(data?.controls) ? data.controls : [] };
}

// ---------------------------------------------------------------------------
// process.* (L2)
// ---------------------------------------------------------------------------

async function processList(args: Args, ctx: RequestContext): Promise<unknown> {
  const name = optString(args.name, 'name');
  const params: Record<string, unknown> = {};
  if (name) params.name = name;
  const data = await ctx.exec<{ processes?: unknown[] }>('process.list', params);
  return { processes: Array.isArray(data?.processes) ? data.processes : [] };
}

async function processStart(args: Args, ctx: RequestContext): Promise<unknown> {
  const target = reqString(args, 'path', 'Example: af process start steam://rungameid/1483870');
  const cfg = ctx.config();
  requireL2(ctx, cfg, {
    action: 'process.start',
    target,
    candidates: processStartCandidates(target),
  });
  const params: Record<string, unknown> = { path: target };
  if (args.args !== undefined) {
    if (typeof args.args === 'string' || Array.isArray(args.args)) params.args = args.args;
    else throw new AfError('USAGE_ERROR', 'args must be a string or an array of strings');
  }
  if (typeof args.cwd === 'string') params.cwd = args.cwd;
  if (optBoolean(args.shell) !== undefined) params.shell = optBoolean(args.shell);
  const data = await ctx.exec<{ pid?: number }>('process.start', params);
  return { pid: data?.pid ?? null, path: target };
}

async function processKill(args: Args, ctx: RequestContext): Promise<unknown> {
  const cfg = ctx.config();
  const pid = optNumber(args.pid, 'pid');
  const name = optString(args.name, 'name');
  if (pid === undefined && !name) {
    throw new AfError('USAGE_ERROR', 'process.kill requires --pid <n> or --name <name>', {
      hint: 'Example: af process kill --name notepad.exe',
    });
  }
  if (pid !== undefined) {
    // Resolve the pid's process name so the allowlist is keyed by exe name.
    const data = await ctx.exec<{ processes?: Array<{ pid: number; name: string }> }>('process.list', {});
    const found = (data?.processes ?? []).find((p) => Number(p.pid) === Number(pid));
    if (!found) {
      throw new AfError('TARGET_NOT_FOUND', `No process with pid ${pid}`, {
        hint: 'Run `af process list` to see running processes.',
        details: { pid },
      });
    }
    requireL2(ctx, cfg, {
      action: 'process.kill',
      target: found.name,
      candidates: processKillCandidates(found.name),
      details: { pid },
    });
    const res = await ctx.exec<{ killed?: number }>('process.kill', { pid });
    return { pid, name: found.name, killed: res?.killed ?? 0 };
  }
  const procName = name as string;
  requireL2(ctx, cfg, {
    action: 'process.kill',
    target: procName,
    candidates: processKillCandidates(procName),
  });
  const res = await ctx.exec<{ killed?: number }>('process.kill', { name: procName });
  return { name: procName, killed: res?.killed ?? 0 };
}

// ---------------------------------------------------------------------------
// screen.* / cursor.*
// ---------------------------------------------------------------------------

async function screenShot(args: Args, ctx: RequestContext): Promise<unknown> {
  const paths = ensureDataDirs();
  const output = resolveOutputPath(args.output, `${ctx.traceId}.png`);
  mkdirSync(dirname(output), { recursive: true });
  const params: Record<string, unknown> = { output };
  const sel = selectorFromArgs(args, ['selector', 'window']);
  if (sel) {
    const w = await resolveWindow(ctx, args, ['selector', 'window']);
    params.hwnd = w.hwnd;
  }
  if (args.rect !== undefined && args.rect !== null) params.rect = parseRect(args.rect);
  const monitor = optNumber(args.monitor, 'monitor');
  if (monitor !== undefined) params.monitor = monitor;
  void paths;
  const data = await ctx.exec<ScreenshotResult>('screen.capture', params);
  return { ...data, path: data?.path ?? output };
}

async function screenInfo(_args: Args, ctx: RequestContext): Promise<unknown> {
  return ctx.exec('screen.info', {});
}

async function cursorPosition(_args: Args, ctx: RequestContext): Promise<unknown> {
  return ctx.exec('cursor.position', {});
}

// ---------------------------------------------------------------------------
// input.* / clipboard.*
// ---------------------------------------------------------------------------

async function inputClick(args: Args, ctx: RequestContext): Promise<unknown> {
  let x = optNumber(args.x, 'x');
  let y = optNumber(args.y, 'y');
  if ((x === undefined || y === undefined) && isObj(args.target)) {
    x = optNumber(args.target.x, 'target.x') ?? x;
    y = optNumber(args.target.y, 'target.y') ?? y;
  }
  if (x === undefined || y === undefined) {
    throw new AfError('USAGE_ERROR', 'input.click requires x and y', { hint: 'Example: af click --x 100 --y 200 [--button left] [--double]' });
  }
  const button = (optString(args.button, 'button') ?? 'left').toLowerCase();
  if (!['left', 'right', 'middle'].includes(button)) {
    throw new AfError('USAGE_ERROR', `button must be left | right | middle (got "${button}")`);
  }
  const w = await activateIfRequested(ctx, args);
  const params: Record<string, unknown> = { x, y, button };
  if (optBoolean(args.double)) params.double = true;
  const mods = parseMods(args.mods);
  if (mods) params.mods = mods;
  const data = await ctx.exec<{ x?: number; y?: number }>('input.click', params);
  return { x: data?.x ?? x, y: data?.y ?? y, button, ...(params.double ? { double: true } : {}), ...(mods ? { mods } : {}), ...(w ? { window: w } : {}) };
}

async function inputMove(args: Args, ctx: RequestContext): Promise<unknown> {
  const x = reqNumber(args, 'x');
  const y = reqNumber(args, 'y');
  const params: Record<string, unknown> = { x, y };
  const durationMs = optNumber(args.durationMs, 'durationMs');
  if (durationMs !== undefined) params.durationMs = durationMs;
  const data = await ctx.exec<{ x?: number; y?: number }>('input.move', params);
  return { x: data?.x ?? x, y: data?.y ?? y };
}

async function inputDrag(args: Args, ctx: RequestContext): Promise<unknown> {
  if (args.from === undefined || args.to === undefined) {
    throw new AfError('USAGE_ERROR', 'input.drag requires --from x,y and --to x,y', {
      hint: 'Example: af drag --from 100,100 --to 300,200 [--duration 300] [--steps 20] [--button left]',
    });
  }
  const from = parsePoint(args.from, 'from');
  const to = parsePoint(args.to, 'to');
  const params: Record<string, unknown> = { from, to };
  const durationMs = optNumber(args.durationMs, 'durationMs');
  if (durationMs !== undefined) params.durationMs = durationMs;
  const steps = optNumber(args.steps, 'steps');
  if (steps !== undefined) params.steps = steps;
  const button = optString(args.button, 'button');
  if (button) {
    if (!['left', 'right'].includes(button)) throw new AfError('USAGE_ERROR', 'drag button must be left | right');
    params.button = button;
  }
  const mods = parseMods(args.mods);
  if (mods) params.mods = mods;
  const data = await ctx.exec('input.drag', params);
  return data ?? { from, to };
}

async function inputKey(args: Args, ctx: RequestContext): Promise<unknown> {
  const keys = args.keys;
  if (!(typeof keys === 'string' && keys.length > 0) && !(Array.isArray(keys) && keys.length > 0 && keys.every((k) => typeof k === 'string'))) {
    throw new AfError('USAGE_ERROR', 'input.key requires keys (string like "ctrl+s" or an array of strings)', {
      hint: 'Example: af key ctrl+s',
    });
  }
  const w = await activateIfRequested(ctx, args);
  const data = await ctx.exec('input.key', { keys });
  return { ok: true, ...(isObj(data) ? data : {}), ...(w ? { window: w } : {}) };
}

async function inputType(args: Args, ctx: RequestContext): Promise<unknown> {
  if (typeof args.text !== 'string') {
    throw new AfError('USAGE_ERROR', 'input.type requires text', { hint: 'Example: af type "hello" or af type --text "hello"' });
  }
  const params: Record<string, unknown> = { text: args.text };
  const delayMs = optNumber(args.delayMs, 'delayMs');
  if (delayMs !== undefined) params.delayMs = delayMs;
  const w = await activateIfRequested(ctx, args);
  const data = await ctx.exec('input.type', params);
  return { ok: true, ...(isObj(data) ? data : {}), ...(w ? { window: w } : {}) };
}

/**
 * input.settext:
 *  - with a control target (controlId or control class/text) → control.settext;
 *  - otherwise → clipboard paste (set clipboard, optionally activate window, send ctrl+v).
 * MVP does not restore the previous clipboard contents.
 */
async function inputSetText(args: Args, ctx: RequestContext): Promise<unknown> {
  const target: Record<string, unknown> = isObj(args.target) ? args.target : {};
  const textRaw = args.text ?? target.value ?? target.text;
  if (typeof textRaw !== 'string') {
    throw new AfError('USAGE_ERROR', 'input.settext requires text', { hint: 'Example: af set-text --text "hello" [--hwnd <hwnd>]' });
  }
  const text = textRaw;
  const combined: Args = {
    hwnd: args.hwnd ?? target.hwnd,
    selector: args.selector,
    window: args.window ?? target.window,
    process: args.process ?? target.process,
    title: args.title ?? target.title,
    titleRegex: args.titleRegex ?? target.titleRegex,
    index: args.index ?? target.index,
  };
  const controlId = optNumber(args.controlId ?? target.controlId, 'controlId');
  const controlClass = optString(args.class ?? target.class, 'class');
  const controlText = optString(args.controlText ?? target.controlText, 'controlText');
  const hasControlTarget = controlId !== undefined || controlClass !== undefined || controlText !== undefined;

  let hwnd: number | undefined;
  let window: WindowInfo | undefined;
  const sel = selectorFromArgs(combined, ['selector', 'window']);
  if (sel) {
    window = await resolveWindow(ctx, combined, ['selector', 'window']);
    hwnd = window.hwnd;
  }
  if (hasControlTarget) {
    if (hwnd === undefined) {
      throw new AfError('USAGE_ERROR', 'A control target requires a window (--hwnd or selector)', {
        hint: 'Example: af set-text --text "hello" --hwnd 12345 --control-id 1001',
      });
    }
    const params: Record<string, unknown> = { hwnd, value: text };
    if (controlId !== undefined) params.controlId = controlId;
    if (controlClass !== undefined) params.class = controlClass;
    if (controlText !== undefined) params.text = controlText;
    const data = await ctx.exec('control.settext', params);
    return { ok: true, method: 'control', hwnd, ...(window ? { window } : {}), ...(isObj(data) ? data : {}) };
  }
  await ctx.exec('clipboard.set', { text });
  if (hwnd !== undefined) await ctx.exec('window.activate', { hwnd });
  await ctx.exec('input.key', { keys: 'ctrl+v' });
  return { ok: true, method: 'clipboard', textLength: text.length, ...(hwnd !== undefined ? { hwnd } : {}), ...(window ? { window } : {}) };
}

async function clipboardGet(_args: Args, ctx: RequestContext): Promise<unknown> {
  const data = await ctx.exec<{ text?: string }>('clipboard.get', {});
  return { text: data?.text ?? '' };
}

async function clipboardSet(args: Args, ctx: RequestContext): Promise<unknown> {
  if (typeof args.text !== 'string') {
    throw new AfError('USAGE_ERROR', 'clipboard.set requires text', { hint: 'Example: af clipboard set "hello"' });
  }
  await ctx.exec('clipboard.set', { text: args.text });
  return { ok: true };
}

// ---------------------------------------------------------------------------
// wait.for
// ---------------------------------------------------------------------------

function processNameMatches(actual: string | undefined, wanted: string): boolean {
  const a = (actual ?? '').toLowerCase();
  const w = wanted.toLowerCase();
  if (wildcardMatch(w, a)) return true;
  const strip = (s: string): string => (s.endsWith('.exe') ? s.slice(0, -4) : s);
  return strip(a) === strip(w);
}

async function waitFor(args: Args, ctx: RequestContext): Promise<unknown> {
  const kind = String(args.for ?? args.kind ?? '').toLowerCase();
  if (!['window', 'process', 'process-exit', 'file', 'file-exists'].includes(kind)) {
    throw new AfError('USAGE_ERROR', `wait.for requires "for": window | process | process-exit | file (got "${kind || 'none'}")`, {
      hint: 'Example: af wait for window --process notepad.exe --timeout 5000',
    });
  }
  const cfg = ctx.config();
  const timeoutMs = optNumber(args.timeoutMs ?? args.timeout, 'timeoutMs') ?? cfg.defaultTimeoutMs;
  const intervalMs = Math.max(25, optNumber(args.intervalMs ?? args.interval, 'intervalMs') ?? 200);
  const startedAt = Date.now();
  const deadline = startedAt + timeoutMs;

  // Validate / prepare the condition once so bad args fail fast (USAGE_ERROR), not on timeout.
  let selector: WindowSelector | undefined;
  let wantedName: string | undefined;
  let wantedPid: number | undefined;
  let wantedPath: string | undefined;
  if (kind === 'window') {
    selector = selectorFromArgs(
      {
        match: args.match,
        selector: args.selector,
        hwnd: args.hwnd,
        process: args.process,
        class: args.class,
        title: args.title,
        titleRegex: args.titleRegex,
        index: args.index,
      },
      ['match', 'selector'],
    );
    if (!selector) {
      throw new AfError('USAGE_ERROR', 'wait.for window requires a selector', {
        hint: 'Provide --process <name>, --title <regex>, --class <class> or --hwnd <h> (plus optional --index N).',
      });
    }
    // Validate regex early.
    if (selector.titleRegex !== undefined) {
      try {
        new RegExp(selector.titleRegex, 'i');
      } catch (err) {
        throw new AfError('USAGE_ERROR', `Invalid --title regex: ${selector.titleRegex}`, {
          hint: (err as Error).message,
        });
      }
    }
  } else if (kind === 'process' || kind === 'process-exit') {
    wantedName = optString(args.name, 'name');
    wantedPid = optNumber(args.pid, 'pid');
    if (!wantedName && wantedPid === undefined) {
      throw new AfError('USAGE_ERROR', `wait.for ${kind} requires --name <process> or --pid <n>`);
    }
  } else {
    wantedPath = optString(args.path, 'path');
    if (!wantedPath) {
      throw new AfError('USAGE_ERROR', 'wait.for file requires --path <path>');
    }
  }

  const conditionSummary = (): Record<string, unknown> => {
    if (kind === 'window') return { selector };
    if (kind === 'file' || kind === 'file-exists') return { path: wantedPath };
    return { name: wantedName, pid: wantedPid };
  };

  const check = async (): Promise<{ matched: boolean; result?: unknown }> => {
    if (kind === 'window') {
      const windows = await listWindows(ctx, true);
      const matches = filterWindows(windows, selector as WindowSelector);
      // Prefer visible, non-empty windows when there is no explicit --index, so
      // hidden helper windows (e.g. the AutoIt executor itself) do not satisfy
      // the wait prematurely.
      if (selector?.index === undefined && matches.length > 1) {
        const primary = matches.filter((w) => w.visible !== false && !w.minimized && (w.width ?? 0) > 0 && (w.height ?? 0) > 0);
        if (primary.length > 0) matches.splice(0, matches.length, ...primary);
      }
      const index = selector?.index ?? 0;
      if (matches.length > index) {
        const w = matches[index];
        return { matched: true, result: { found: true, hwnd: w.hwnd, window: w } };
      }
      return { matched: false };
    }
    if (kind === 'file' || kind === 'file-exists') {
      if (existsSync(wantedPath as string)) return { matched: true, result: { found: true, path: wantedPath } };
      return { matched: false };
    }
    // process / process-exit
    const params: Record<string, unknown> = {};
    if (wantedName) params.name = wantedName;
    const data = await ctx.exec<{ processes?: Array<{ pid: number; name: string }> }>('process.list', params);
    let procs = Array.isArray(data?.processes) ? data.processes : [];
    if (wantedPid !== undefined) procs = procs.filter((p) => Number(p.pid) === Number(wantedPid));
    if (wantedName) procs = procs.filter((p) => processNameMatches(p.name, wantedName as string));
    const running = procs.length > 0;
    if (kind === 'process' && running) {
      return { matched: true, result: { found: true, processes: procs } };
    }
    if (kind === 'process-exit' && !running) {
      return { matched: true, result: { exited: true, name: wantedName, pid: wantedPid, processes: [] } };
    }
    return { matched: false };
  };

  for (;;) {
    if (ctx.stopped) {
      throw new AfError('STOPPED', 'Operation stopped while waiting', {
        details: { for: kind, elapsedMs: Date.now() - startedAt, ...conditionSummary() },
      });
    }
    const r = await check();
    if (r.matched) {
      return { ...(isObj(r.result) ? r.result : {}), elapsedMs: Date.now() - startedAt };
    }
    const remaining = deadline - Date.now();
    if (remaining <= 0) break;
    await ctx.wait(Math.min(intervalMs, remaining));
  }

  const elapsedMs = Date.now() - startedAt;
  throw new AfError('TIMEOUT', `Timed out after ${elapsedMs}ms waiting for ${kind}`, {
    hint: 'Increase --timeout, or check the target condition (e.g. run `af window list` / `af process list`).',
    details: { for: kind, elapsedMs, timeoutMs, ...conditionSummary() },
  });
}

// ---------------------------------------------------------------------------
// observe + observation stubs
// ---------------------------------------------------------------------------

async function observe(args: Args, ctx: RequestContext): Promise<unknown> {
  const cfg = ctx.config();
  const snapshot: ObserveSnapshot & { controls?: ControlNode[] } = { capturedAt: new Date().toISOString() };

  const sel = selectorFromArgs(args, ['selector', 'window']);
  let window: WindowInfo | undefined;
  if (sel) {
    window = await resolveWindow(ctx, args, ['selector', 'window']);
  } else {
    // No explicit target: use the foreground (active) window if one is reported.
    try {
      const windows = await listWindows(ctx, true);
      window = windows.find((w) => w.active === true);
    } catch (err) {
      ctx.warn(`Could not determine active window: ${(err as Error).message}`);
    }
  }
  if (window) snapshot.window = window;

  if (optBoolean(args.withTree)) {
    if (!window) {
      ctx.warn('withTree requested but no target window was resolved; controls omitted.');
    } else {
      const params: Record<string, unknown> = { hwnd: window.hwnd };
      const depth = optNumber(args.depth, 'depth');
      const maxNodes = optNumber(args.maxNodes, 'maxNodes');
      if (depth !== undefined) params.depth = depth;
      if (maxNodes !== undefined) params.maxNodes = maxNodes;
      try {
        const data = await ctx.exec<{ controls?: ControlNode[] }>('window.tree', params);
        snapshot.controls = Array.isArray(data?.controls) ? data.controls : [];
      } catch (err) {
        ctx.warn(`window.tree failed: ${(err as Error).message}`);
      }
    }
  }

  const wantScreenshot = Boolean(optBoolean(args.withScreenshot) || optBoolean(args.screen) || optBoolean(args.screenshot));
  if (wantScreenshot) {
    const outputArg = args.output ?? args.screenshotOutput;
    const output = resolveOutputPath(outputArg, `${ctx.traceId}.png`);
    mkdirSync(dirname(output), { recursive: true });
    const params: Record<string, unknown> = { output };
    if (window) params.hwnd = window.hwnd;
    const shot = await ctx.exec<ScreenshotResult>('screen.capture', params);
    snapshot.screenshot = { ...shot, path: shot?.path ?? output };
  }

  if (optBoolean(args.withUia)) {
    ctx.warn(`UIA observation is not implemented in this build${cfg.observe.uia.enabled ? '' : ' (and disabled in config)'}; uia field omitted.`);
  }
  if (optBoolean(args.withOcr)) {
    ctx.warn('OCR is not available in this build; ocr field omitted.');
  }
  if (optBoolean(args.withDetect) || args.detectDesc) {
    ctx.warn('YOLO detection is not available in this build; elements field omitted.');
  }
  const tpl = args.withTemplates;
  if ((typeof tpl === 'string' && tpl.length > 0) || (Array.isArray(tpl) && tpl.length > 0)) {
    ctx.warn('Template matching is not available in this build; templates field omitted.');
  }
  return snapshot;
}

function observeUnavailable(command: string): never {
  throw new AfError('OBSERVE_UNAVAILABLE', `${command} is not available: observation service not enabled/implemented`, {
    hint: 'This MVP build supports window tree, screen shot and basic observe only. Use `af observe --with-tree --screenshot` for now.',
    details: { command },
  });
}

// ---------------------------------------------------------------------------
// trace.*
// ---------------------------------------------------------------------------

async function traceList(args: Args, ctx: RequestContext): Promise<unknown> {
  const limitRaw = optNumber(args.limit, 'limit') ?? 20;
  const limit = Math.min(500, Math.max(1, Math.trunc(limitRaw)));
  const traces = recentTraces(limit);
  return { traces, count: traces.length, limit };
}

async function traceShow(args: Args, ctx: RequestContext): Promise<unknown> {
  const traceId = reqString(args, 'traceId', 'Example: af trace show <traceId>');
  const entries = findTrace(traceId);
  if (entries.length === 0) {
    throw new AfError('TARGET_NOT_FOUND', `Trace not found: ${traceId}`, {
      hint: 'Run `af trace list` to see recent trace IDs.',
      details: { traceId },
    });
  }
  return { traceId, count: entries.length, entries };
}

async function traceExport(args: Args, ctx: RequestContext): Promise<unknown> {
  const traceId = reqString(args, 'traceId', 'Example: af trace export <traceId> -o trace.json');
  const output = optString(args.output, 'output');
  return exportTrace(traceId, output ? resolve(output) : undefined);
}

// ---------------------------------------------------------------------------
// registration
// ---------------------------------------------------------------------------

/** Register all core daemon commands. Flow commands are added by `handlers/index.ts`. */
export function registerCoreCommands(registry: CommandRegistry): void {
  registry
    .register('system.ping', 'Ping the daemon', async (_args, ctx) => ({
      pong: true,
      version: ctx.runtime.version,
      pid: process.pid,
      port: ctx.runtime.port,
      uptimeMs: Date.now() - ctx.runtime.startedAt,
    }))
    .register('system.doctor', 'Run local health checks', systemDoctor)
    .register('system.stop', 'Stop the daemon and cancel waiting commands', async (_args, ctx) => {
      ctx.audit({ level: 'L0', action: 'system.stop', allowed: true });
      ctx.requestShutdown();
      return { stopped: true };
    })
    .register('config.get', 'Get current config', async (_args, ctx) => ctx.config())
    .register('config.set', 'Validate and save a config patch or dotted key/value', configSet)
    .register('window.list', 'List top-level windows', windowList)
    .register('window.info', 'Get info for one window (selector resolved)', windowInfo)
    .register('window.activate', 'Activate a window (selector resolved)', windowActivate)
    .register('window.close', 'Close a window (selector resolved)', windowClose)
    .register('window.show', 'Minimize/maximize/restore a window', windowShow)
    .register('window.move', 'Move/resize a window', windowMove)
    .register('window.tree', 'Win32 control tree of a window', windowTree)
    .register('process.list', 'List processes', processList)
    .register('process.start', 'Start a process/URI (L2 allowlist)', processStart)
    .register('process.kill', 'Kill a process by pid/name (L2 allowlist)', processKill)
    .register('screen.shot', 'Capture a screenshot PNG', screenShot)
    .register('screen.info', 'List monitors', screenInfo)
    .register('cursor.position', 'Get cursor position', cursorPosition)
    .register('input.click', 'Click at screen coordinates', inputClick)
    .register('input.move', 'Move the mouse', inputMove)
    .register('input.drag', 'Drag from one point to another', inputDrag)
    .register('input.key', 'Send key(s)', inputKey)
    .register('input.type', 'Type text', inputType)
    .register('input.settext', 'Set text via control or clipboard paste', inputSetText)
    .register('clipboard.get', 'Read clipboard text', clipboardGet)
    .register('clipboard.set', 'Write clipboard text', clipboardSet)
    .register('wait.for', 'Wait for window/process/process-exit/file', waitFor)
    .register('observe', 'Take an observation snapshot', observe)
    .register('ocr.read', 'OCR read (not implemented in MVP)', async () => observeUnavailable('ocr.read'))
    .register('detect.all', 'YOLO full detection (not implemented in MVP)', async () => observeUnavailable('detect.all'))
    .register('detect.desc', 'YOLO open-vocabulary detection (not implemented in MVP)', async () => observeUnavailable('detect.desc'))
    .register('template.list', 'List templates (not implemented in MVP)', async () => observeUnavailable('template.list'))
    .register('template.capture', 'Capture a template (not implemented in MVP)', async () => observeUnavailable('template.capture'))
    .register('template.match', 'Match a template (not implemented in MVP)', async () => observeUnavailable('template.match'))
    .register('template.import', 'Import a template (not implemented in MVP)', async () => observeUnavailable('template.import'))
    .register('trace.list', 'List recent trace entries', traceList)
    .register('trace.show', 'Show all trace entries for a traceId', traceShow)
    .register('trace.export', 'Export a trace to JSON', traceExport);
}

// Re-export helpers useful to the flow engine.
export { checkL2Allowlist };
