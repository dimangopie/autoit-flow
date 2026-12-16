import { execFile } from 'node:child_process';
import { existsSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

import { AfError } from '../shared/errors.js';

const execFileAsync = promisify(execFile);

export interface OcrWord {
  text: string;
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface OcrLine {
  text: string;
  words: OcrWord[];
}

export interface OcrReadResult {
  lang: string;
  width: number;
  height: number;
  lines: OcrLine[];
  /** Lines with a computed bounding box (useful for clicking). */
  boxes: OcrBox[];
}

export interface OcrBox {
  text: string;
  normalized: string;
  x: number;
  y: number;
  width: number;
  height: number;
  words: OcrWord[];
}

export interface OcrMatch {
  match: string;
  index: number;
  lineText: string;
  normalizedLine: string;
  x: number;
  y: number;
  width: number;
  height: number;
  centerX: number;
  centerY: number;
}

function ocrScriptPath(): string {
  // src/daemon/ocr.ts (or dist/daemon/ocr.js) -> repo root is two levels up.
  const here = dirname(fileURLToPath(import.meta.url));
  return resolve(here, '..', '..', 'resources', 'ocr', 'windows-ocr.ps1');
}

function parseJsonOutput(stdout: string): unknown {
  const text = stdout.replace(/^\uFEFF/, '').trim();
  if (!text) throw new Error('empty OCR output');
  // PowerShell may emit warnings before the JSON; find the first { and take the rest.
  const start = text.indexOf('{');
  if (start < 0) throw new Error(`OCR output is not JSON: ${text.slice(0, 200)}`);
  return JSON.parse(text.slice(start));
}

function boxesFromLines(lines: OcrLine[]): OcrBox[] {
  return lines
    .map((line) => {
      const words = Array.isArray(line.words) ? line.words : [];
      if (words.length === 0) return undefined;
      const x = Math.min(...words.map((w) => w.x));
      const y = Math.min(...words.map((w) => w.y));
      const width = Math.max(...words.map((w) => w.x + w.width)) - x;
      const height = Math.max(...words.map((w) => w.y + w.height)) - y;
      return { text: line.text, normalized: normalizeOcrText(line.text), x, y, width, height, words };
    })
    .filter((b): b is OcrBox => Boolean(b));
}

/** Collapse whitespace: Windows OCR inserts spaces between CJK characters. */
export function normalizeOcrText(text: string): string {
  return text.replace(/\s+/g, '');
}

/** Run Windows.Media.Ocr through Windows PowerShell 5.1. */
export async function readImageText(image: string, lang?: string): Promise<OcrReadResult> {
  if (!image || !existsSync(image)) {
    throw new AfError('TARGET_NOT_FOUND', `image file not found: ${image}`, {
      hint: 'Pass an existing PNG path. Use `af screen shot` to capture one first.',
    });
  }
  const script = ocrScriptPath();
  if (!existsSync(script)) {
    throw new AfError('OBSERVE_UNAVAILABLE', `OCR helper script is missing: ${script}`);
  }
  const powershell = process.env.AF_POWERSHELL ?? 'powershell.exe';
  const args = ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', script, '-Path', image];
  if (lang) args.push('-Lang', lang);
  let stdout: string;
  let stderr = '';
  try {
    const out = await execFileAsync(powershell, args, {
      encoding: 'utf8',
      maxBuffer: 16 * 1024 * 1024,
      windowsHide: true,
      timeout: 30000,
    });
    stdout = out.stdout;
    stderr = out.stderr;
  } catch (err) {
    const e = err as { stdout?: string; stderr?: string; message?: string };
    stdout = e.stdout ?? '';
    stderr = e.stderr ?? '';
    const detail = (stderr || e.message || 'OCR failed').replace(/\r/g, '').trim();
    throw new AfError('OBSERVE_UNAVAILABLE', `Windows OCR failed: ${detail.slice(0, 800)}`, {
      hint: 'Windows.Media.Ocr requires at least one OCR language pack (Settings > Time & language > Language).',
      details: { stderr: detail.slice(0, 2000) },
    });
  }
  let parsed: unknown;
  try {
    parsed = parseJsonOutput(stdout);
  } catch (err) {
    throw new AfError('EXECUTOR_ERROR', `could not parse OCR output: ${(err as Error).message}`, {
      details: { stderr: stderr.slice(0, 1000), stdout: stdout.slice(0, 1000) },
    });
  }
  const p = parsed as Partial<OcrReadResult>;
  if (!Array.isArray(p.lines)) {
    throw new AfError('EXECUTOR_ERROR', 'OCR output is missing "lines"');
  }
  const lines: OcrLine[] = p.lines.map((l) => ({
    text: String((l as OcrLine).text ?? ''),
    words: Array.isArray((l as OcrLine).words)
      ? (l as OcrLine).words.map((w) => ({
          text: String(w.text ?? ''),
          x: Number(w.x) || 0,
          y: Number(w.y) || 0,
          width: Number(w.width) || 0,
          height: Number(w.height) || 0,
        }))
      : [],
  }));
  return {
    lang: String(p.lang ?? lang ?? ''),
    width: Number(p.width) || 0,
    height: Number(p.height) || 0,
    lines,
    boxes: boxesFromLines(lines),
  };
}

interface CharBox {
  ch: string;
  x: number;
  y: number;
  width: number;
  height: number;
}

/** Build per-character boxes by splitting each word box evenly across its characters. */
function charBoxes(line: OcrLine): CharBox[] {
  const out: CharBox[] = [];
  for (const w of line.words) {
    const chars = [...w.text.replace(/\s+/g, '')];
    if (chars.length === 0) continue;
    const cw = w.width / chars.length;
    chars.forEach((ch, i) => {
      out.push({ ch, x: w.x + cw * i, y: w.y, width: cw, height: w.height });
    });
  }
  return out;
}

/**
 * Find matches of `pattern` (substring, case-insensitive unless `regex` is true)
 * in OCR lines. Coordinates are image pixels; matching ignores whitespace that
 * OCR inserts between CJK characters, and the bbox covers the matched characters.
 */
export function findOcrMatches(
  result: OcrReadResult,
  pattern: string,
  opts: { regex?: boolean; caseSensitive?: boolean; occurrence?: number; max?: number } = {},
): OcrMatch[] {
  const occurrence = opts.occurrence ?? 1;
  const caseSensitive = opts.caseSensitive ?? false;
  const matches: OcrMatch[] = [];
  let re: RegExp | undefined;
  if (opts.regex) {
    try {
      re = new RegExp(pattern, caseSensitive ? 'g' : 'gi');
    } catch (err) {
      throw new AfError('USAGE_ERROR', `invalid regex: ${(err as Error).message}`);
    }
  }
  for (const line of result.lines) {
    const chars = charBoxes(line);
    const normalized = chars.map((c) => c.ch).join('');
    const needle = normalizeOcrText(pattern);
    if (!normalized) continue;
    const hay = caseSensitive ? normalized : normalized.toLowerCase();
    const targets: number[] = [];
    if (re) {
      let m: RegExpExecArray | null;
      re.lastIndex = 0;
      while ((m = re.exec(normalized)) !== null) {
        if (m[0].length === 0) {
          re.lastIndex += 1;
          continue;
        }
        // A regex over raw normalized text may include whitespace; use its first char span.
        const prefix = normalized.slice(0, m.index);
        targets.push([...prefix].length, [...prefix + m[0]].length);
      }
    } else {
      const q = caseSensitive ? needle : needle.toLowerCase();
      let from = 0;
      for (;;) {
        const idx = hay.indexOf(q, from);
        if (idx < 0) break;
        const start = [...hay.slice(0, idx)].length;
        const end = start + [...q].length;
        targets.push(start, end);
        from = idx + Math.max(1, q.length);
      }
    }
    for (let i = 0; i < targets.length; i += 2) {
      const start = targets[i];
      const end = targets[i + 1];
      const span = chars.slice(start, end);
      if (span.length === 0) continue;
      const x = Math.min(...span.map((c) => c.x));
      const y = Math.min(...span.map((c) => c.y));
      const right = Math.max(...span.map((c) => c.x + c.width));
      const bottom = Math.max(...span.map((c) => c.y + c.height));
      const matchText = normalized.slice(start, end);
      matches.push({
        match: matchText,
        index: start,
        lineText: line.text,
        normalizedLine: normalized,
        x,
        y,
        width: right - x,
        height: bottom - y,
        centerX: (x + right) / 2,
        centerY: (y + bottom) / 2,
      });
    }
  }
  const filtered = occurrence > 1 ? matches.slice(occurrence - 1) : matches;
  return opts.max !== undefined ? filtered.slice(0, opts.max) : filtered;
}
