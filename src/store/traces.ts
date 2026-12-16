import { appendFileSync, existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { getPaths } from '../config.js';
import { AfError } from '../shared/errors.js';
import type { ErrorPayload, TraceStep } from '../shared/types.js';

/** One audit record (permission decision) attached to a trace entry. */
export interface AuditRecord {
  level: 'L0' | 'L1' | 'L2';
  action: string;
  target?: string;
  allowed: boolean;
  detail?: string;
}

/** A trace entry as persisted in `<dataDir>/traces/<YYYY-MM-DD>.jsonl`. */
export interface TraceEntry extends TraceStep {
  warnings?: string[];
  audit?: AuditRecord[];
  source?: string;
}

const MAX_TRACE_DATA_CHARS = 4000;

/** Local calendar date used for the daily trace file name. */
export function localDateString(d: Date = new Date()): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

/** Trace files sorted oldest → newest. */
export function listTraceFiles(): string[] {
  const dir = getPaths().tracesDir;
  try {
    if (!existsSync(dir)) return [];
    return readdirSync(dir)
      .filter((f) => /^\d{4}-\d{2}-\d{2}\.jsonl$/.test(f))
      .sort()
      .map((f) => join(dir, f));
  } catch {
    return [];
  }
}

/** Shrink large handler results before they hit disk (trace is an audit aid, not storage). */
export function summarizeTraceData(data: unknown, maxChars: number = MAX_TRACE_DATA_CHARS): unknown {
  if (data === undefined) return undefined;
  let text: string;
  try {
    text = JSON.stringify(data);
  } catch {
    return { _truncated: true, preview: String(data).slice(0, 500) };
  }
  if (text === undefined) return undefined;
  if (text.length <= maxChars) return data;
  return {
    _truncated: true,
    chars: text.length,
    preview: text.slice(0, Math.max(200, maxChars - 200)),
  };
}

export function traceFilePath(d: Date = new Date()): string {
  return join(getPaths().tracesDir, `${localDateString(d)}.jsonl`);
}

export function appendTrace(entry: TraceEntry): void {
  const file = traceFilePath(new Date(entry.ts));
  mkdirSync(dirname(file), { recursive: true });
  appendFileSync(file, JSON.stringify(entry) + '\n', 'utf8');
}

/** Read every trace entry from all daily files. Corrupt lines are skipped. */
export function readAllTraces(): TraceEntry[] {
  const entries: TraceEntry[] = [];
  for (const file of listTraceFiles()) {
    let text: string;
    try {
      text = readFileSync(file, 'utf8');
    } catch {
      continue;
    }
    for (const line of text.split(/\r?\n/)) {
      const trimmed = line.trim();
      if (!trimmed) continue;
      try {
        const parsed = JSON.parse(trimmed) as TraceEntry;
        if (parsed && typeof parsed.traceId === 'string') entries.push(parsed);
      } catch {
        /* skip corrupt line */
      }
    }
  }
  return entries;
}

/** Most recent `limit` entries (newest first). */
export function recentTraces(limit = 20): TraceEntry[] {
  const all = readAllTraces();
  // Files are chronological; sort defensively by ts then reverse.
  all.sort((a, b) => (a.ts < b.ts ? -1 : a.ts > b.ts ? 1 : 0));
  const n = Math.max(0, Math.floor(limit));
  return all.slice(-n).reverse();
}

/** All entries sharing one traceId, in chronological order. */
export function findTrace(traceId: string): TraceEntry[] {
  return readAllTraces()
    .filter((e) => e.traceId === traceId)
    .sort((a, b) => (a.ts < b.ts ? -1 : a.ts > b.ts ? 1 : 0));
}

export interface TraceExportResult {
  traceId: string;
  path: string;
  entries: number;
  exportedAt: string;
}

/** Write all entries for `traceId` to a JSON file (default `<tracesDir>/exports/<traceId>.json`). */
export function exportTrace(traceId: string, output?: string): TraceExportResult {
  const entries = findTrace(traceId);
  if (entries.length === 0) {
    throw new AfError('TARGET_NOT_FOUND', `Trace not found: ${traceId}`, {
      hint: 'Run `af trace list` to see recent trace IDs.',
      details: { traceId },
    });
  }
  const target = output || join(getPaths().tracesDir, 'exports', `${traceId}.json`);
  mkdirSync(dirname(target), { recursive: true });
  const exportedAt = new Date().toISOString();
  writeFileSync(target, JSON.stringify({ traceId, exportedAt, entries }, null, 2), 'utf8');
  return { traceId, path: target, entries: entries.length, exportedAt };
}

export function errorPayloadOf(err: unknown): ErrorPayload {
  return err as ErrorPayload;
}
