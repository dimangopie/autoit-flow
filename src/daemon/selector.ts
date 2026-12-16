import type { WindowInfo, WindowSelector } from '../shared/types.js';
import { AfError } from '../shared/errors.js';
import type { RequestContext } from './context.js';
import { wildcardMatch } from './permissions.js';

export interface WindowCandidate {
  hwnd: number;
  title: string;
  process: string;
  class: string;
}

export function summarizeWindow(w: WindowInfo): WindowCandidate {
  return { hwnd: w.hwnd, title: w.title ?? '', process: w.process ?? '', class: w.class ?? '' };
}

function isObj(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

/** Numeric parse that accepts `123`, `"123"` and `"0x1A2B"`. */
export function parseHwndValue(v: unknown): number | undefined {
  if (typeof v === 'number' && Number.isFinite(v)) return v;
  if (typeof v === 'string') {
    const s = v.trim();
    if (!s) return undefined;
    const n = /^0x[0-9a-f]+$/i.test(s) ? parseInt(s, 16) : Number(s);
    if (Number.isFinite(n)) return n;
  }
  return undefined;
}

/**
 * Build a normalized WindowSelector from loose command args.
 * Recognized sources: `args.hwnd`, objects under `fields` (selector/window/match/...),
 * and direct `process` / `class` / `titleRegex` / `index` fields.
 */
export function selectorFromArgs(args: Record<string, unknown>, fields: string[] = ['selector', 'window', 'match']): WindowSelector | undefined {
  const sel: WindowSelector = {};
  const hwnd = parseHwndValue(args.hwnd);
  if (hwnd !== undefined) sel.hwnd = hwnd;
  for (const f of fields) {
    const obj = args[f];
    if (!isObj(obj)) continue;
    const sub = selectorFromArgs(obj, []);
    Object.assign(sel, sub);
  }
  const directHwnd = parseHwndValue(args.targetHwnd);
  if (directHwnd !== undefined && sel.hwnd === undefined) sel.hwnd = directHwnd;
  if (typeof args.process === 'string' && args.process) sel.process = args.process;
  if (typeof args.class === 'string' && args.class) sel.class = args.class;
  if (typeof args.titleRegex === 'string' && args.titleRegex) sel.titleRegex = args.titleRegex;
  if (typeof args.title === 'string' && args.title) sel.titleRegex = sel.titleRegex ?? args.title;
  if (args.index !== undefined && args.index !== null && args.index !== '') {
    const idx = Number(args.index);
    if (!Number.isFinite(idx)) {
      throw new AfError('USAGE_ERROR', `Invalid window index: ${String(args.index)}`, {
        hint: '--index is a zero-based integer.',
      });
    }
    sel.index = Math.trunc(idx);
  }
  // Clean undefined/empty fields.
  const out: WindowSelector = {};
  if (sel.hwnd !== undefined) out.hwnd = sel.hwnd;
  if (sel.process) out.process = sel.process;
  if (sel.class) out.class = sel.class;
  if (sel.titleRegex) out.titleRegex = sel.titleRegex;
  if (sel.index !== undefined) out.index = sel.index;
  return Object.keys(out).length > 0 ? out : undefined;
}

function matchProcess(windowProcess: string, pattern: string): boolean {
  const wp = (windowProcess ?? '').toLowerCase();
  const pat = pattern.toLowerCase();
  const wNoExt = wp.endsWith('.exe') ? wp.slice(0, -4) : wp;
  const pNoExt = pat.endsWith('.exe') ? pat.slice(0, -4) : pat;
  return (
    wildcardMatch(pat, wp) ||
    wildcardMatch(pat, wNoExt) ||
    wildcardMatch(pNoExt.endsWith('.exe') ? pNoExt : pNoExt + '.exe', wp) ||
    wildcardMatch(pNoExt, wp) ||
    wp === pNoExt
  );
}

/** Filter a window list by selector fields (ignores `index`; see resolveWindow). */
export function filterWindows(windows: WindowInfo[], sel: WindowSelector): WindowInfo[] {
  let titleRe: RegExp | undefined;
  if (sel.titleRegex !== undefined) {
    try {
      titleRe = new RegExp(sel.titleRegex, 'i');
    } catch (err) {
      throw new AfError('USAGE_ERROR', `Invalid --title regex: ${sel.titleRegex}`, {
        hint: `Regex error: ${(err as Error).message}`,
        details: { titleRegex: sel.titleRegex },
      });
    }
  }
  return windows.filter((w) => {
    if (sel.hwnd !== undefined && Number(w.hwnd) !== Number(sel.hwnd)) return false;
    if (sel.process !== undefined && !matchProcess(w.process ?? '', sel.process)) return false;
    if (sel.class !== undefined && !wildcardMatch(sel.class, w.class ?? '')) return false;
    if (titleRe && !titleRe.test(w.title ?? '')) return false;
    return true;
  });
}

function hasFiltersWithoutHwnd(sel: WindowSelector): boolean {
  return sel.process !== undefined || sel.class !== undefined || sel.titleRegex !== undefined;
}

/** Fetch windows from the executor. */
export async function listWindows(ctx: RequestContext, visibleOnly = false): Promise<WindowInfo[]> {
  const data = await ctx.exec<{ windows?: WindowInfo[] }>('window.list', { visibleOnly });
  return Array.isArray(data?.windows) ? data.windows : [];
}

/** Candidate windows to show when a selector fails: partial matches first, then visible windows. */
function candidatesFor(windows: WindowInfo[], sel: WindowSelector): WindowCandidate[] {
  const visible = windows.filter((w) => w.visible !== false);
  const pool: WindowInfo[] = [];
  const seen = new Set<number>();
  const add = (w: WindowInfo): void => {
    if (seen.has(w.hwnd)) return;
    seen.add(w.hwnd);
    pool.push(w);
  };
  // Partial matches on the most selective single field.
  for (const field of ['process', 'class', 'titleRegex'] as const) {
    const value = sel[field];
    if (value === undefined) continue;
    try {
      for (const w of windows) {
        if (filterWindows([w], { [field]: value }).length > 0) add(w);
      }
    } catch {
      /* invalid regex already reported by filterWindows */
    }
  }
  // Prefix matches for process names (e.g. "note" → notepad.exe) are useful too.
  if (sel.process) {
    const q = sel.process.replace(/\.exe$/i, '').toLowerCase();
    for (const w of windows) {
      if ((w.process ?? '').toLowerCase().includes(q)) add(w);
    }
  }
  for (const w of visible) {
    if (w.active) add(w);
  }
  for (const w of visible) add(w);
  return pool.slice(0, 12).map(summarizeWindow);
}

export interface FindWindowsResult {
  selector: WindowSelector;
  matches: WindowInfo[];
  all: WindowInfo[];
}

/** List windows and apply all selector fields (index is NOT applied here). */
export async function findWindows(ctx: RequestContext, sel: WindowSelector, visibleOnly = false): Promise<FindWindowsResult> {
  const all = await listWindows(ctx, visibleOnly);
  return { selector: sel, matches: filterWindows(all, sel), all };
}

function describeSelector(sel: WindowSelector): string {
  const parts: string[] = [];
  if (sel.hwnd !== undefined) parts.push(`hwnd=${sel.hwnd}`);
  if (sel.process !== undefined) parts.push(`process=${sel.process}`);
  if (sel.class !== undefined) parts.push(`class=${sel.class}`);
  if (sel.titleRegex !== undefined) parts.push(`title=/${sel.titleRegex}/`);
  if (sel.index !== undefined) parts.push(`index=${sel.index}`);
  return parts.join(' ');
}

/**
 * Resolve the window selector in `args` to exactly one window.
 * 0 matches → TARGET_NOT_FOUND with candidate windows; >1 → TARGET_NOT_UNIQUE with candidates.
 */
export async function resolveWindow(ctx: RequestContext, args: Record<string, unknown>, fields?: string[]): Promise<WindowInfo> {
  const sel = selectorFromArgs(args, fields);
  if (!sel) {
    throw new AfError('USAGE_ERROR', 'A window target is required', {
      hint: 'Provide --hwnd <hwnd>, or a selector: --process <name> | --title <regex> | --class <class> [--index N].',
    });
  }

  // Explicit hwnd: verify it exists (and grab the info) via the executor.
  if (sel.hwnd !== undefined && !hasFiltersWithoutHwnd(sel)) {
    const hwnd = Number(sel.hwnd);
    try {
      return await ctx.exec<WindowInfo>('window.info', { hwnd });
    } catch (err) {
      if (err instanceof AfError && err.code === 'TARGET_NOT_FOUND') {
        let candidates: WindowCandidate[] = [];
        try {
          candidates = (await listWindows(ctx, false)).slice(0, 12).map(summarizeWindow);
        } catch {
          /* executor unreachable; keep the original error */
        }
        throw new AfError('TARGET_NOT_FOUND', `No window with hwnd ${hwnd}`, {
          hint: 'The window may have closed. Run `af window list` to see current windows.',
          details: { selector: sel, candidates },
        });
      }
      throw err;
    }
  }

  // Need the window list for selectors (and for hwnd + extra filters).
  const visibleOnly = args.visibleOnly === true;
  let all: WindowInfo[];
  try {
    all = await listWindows(ctx, visibleOnly);
  } catch (err) {
    throw err;
  }
  const matches = filterWindows(all, sel);
  const index = sel.index;
  const described = describeSelector(sel);

  if (matches.length === 0) {
    throw new AfError('TARGET_NOT_FOUND', `No window matches selector: ${described}`, {
      hint: 'Run `af window list` to see available windows, or broaden --process/--title.',
      details: { selector: sel, candidates: candidatesFor(all, sel) },
    });
  }
  if (index !== undefined) {
    if (index < 0 || index >= matches.length) {
      throw new AfError(
        'TARGET_NOT_FOUND',
        `Window index ${index} out of range for selector: ${described} (${matches.length} match${matches.length === 1 ? '' : 'es'})`,
        {
          hint: `Use --index between 0 and ${matches.length - 1}, or narrow the selector.`,
          details: { selector: sel, count: matches.length, candidates: matches.slice(0, 12).map(summarizeWindow) },
        },
      );
    }
    return matches[index];
  }
  if (matches.length > 1) {
    // Many processes own helper/IME windows (e.g. "MSCTFIME UI", "IME", tiny
    // zero-sized owned windows). Without an explicit --index, prefer the single
    // visible, non-minimized, non-empty window when that is unambiguous.
    const primary = matches.filter((w) => w.visible !== false && !w.minimized && (w.width ?? 0) > 0 && (w.height ?? 0) > 0);
    if (primary.length === 1) return primary[0];
    if (primary.length > 1) matches.splice(0, matches.length, ...primary);
    throw new AfError('TARGET_NOT_UNIQUE', `${matches.length} windows match selector: ${described}`, {
      hint: 'Add --index N to pick one, use --hwnd, or narrow --process/--title/--class.',
      details: { selector: sel, count: matches.length, candidates: matches.slice(0, 12).map(summarizeWindow) },
    });
  }
  return matches[0];
}
