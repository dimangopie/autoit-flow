import { randomUUID } from 'node:crypto';
import { AfError } from '../shared/errors.js';
import type { Envelope, ErrorCode, ErrorPayload, Meta } from '../shared/types.js';

export function newTraceId(): string {
  return randomUUID();
}

function isErrorCode(v: unknown): v is ErrorCode {
  return typeof v === 'string' && /^[A-Z][A-Z_]*$/.test(v);
}

/** Convert any thrown value into a contract error payload. */
export function toErrorPayload(err: unknown): ErrorPayload {
  if (err instanceof AfError) {
    return err.toPayload() as ErrorPayload;
  }
  if (err && typeof err === 'object' && typeof (err as { code?: unknown }).code === 'string') {
    const e = err as { code?: unknown; message?: unknown; hint?: unknown; details?: unknown };
    if (isErrorCode(e.code)) {
      return {
        code: e.code,
        message: typeof e.message === 'string' && e.message ? e.message : String(err),
        ...(typeof e.hint === 'string' ? { hint: e.hint } : {}),
        ...(e.details !== undefined ? { details: e.details } : {}),
      };
    }
  }
  const message = err instanceof Error ? err.message : String(err);
  return { code: 'INTERNAL_ERROR', message: message || 'Unknown internal error' };
}

export function makeMeta(traceId: string, elapsedMs: number, warnings?: string[]): Meta {
  const meta: Meta = { elapsedMs: Math.max(0, Math.round(elapsedMs)), traceId };
  if (warnings && warnings.length > 0) meta.warnings = warnings;
  return meta;
}

export function makeOkEnvelope<T>(data: T, meta: Meta): Envelope<T> {
  return { ok: true, data, meta };
}

export function makeErrorEnvelope(error: ErrorPayload, meta: Meta): Envelope<never> {
  return { ok: false, error, meta };
}

/** Loose runtime validation of an envelope received over HTTP. */
export function isEnvelope(v: unknown): v is Envelope<unknown> {
  if (!v || typeof v !== 'object') return false;
  const o = v as Record<string, unknown>;
  if (typeof o.ok !== 'boolean') return false;
  const meta = o.meta;
  if (!meta || typeof meta !== 'object') return false;
  const m = meta as Record<string, unknown>;
  if (typeof m.traceId !== 'string' || typeof m.elapsedMs !== 'number') return false;
  if (o.ok === true) return 'data' in o;
  const err = o.error as Record<string, unknown> | undefined;
  return Boolean(err && typeof err.code === 'string' && typeof err.message === 'string');
}

export function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, Math.max(0, ms)));
}

/** Tiny dependency-free argument parser for the daemon entry (`daemon run [--port N]`). */
export function parseFlags(argv: string[]): { positionals: string[]; flags: Record<string, string | boolean> } {
  const positionals: string[] = [];
  const flags: Record<string, string | boolean> = {};
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--') {
      positionals.push(...argv.slice(i + 1));
      break;
    }
    if (a.startsWith('--')) {
      const eq = a.indexOf('=');
      if (eq > 0) {
        flags[a.slice(2, eq)] = a.slice(eq + 1);
      } else {
        const next = argv[i + 1];
        if (next !== undefined && !next.startsWith('-')) {
          flags[a.slice(2)] = next;
          i++;
        } else {
          flags[a.slice(2)] = true;
        }
      }
    } else {
      positionals.push(a);
    }
  }
  return { positionals, flags };
}
