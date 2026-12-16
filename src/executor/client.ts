import { spawn, type ChildProcess } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { getDataDir } from '../config.js';
import { AfError } from '../shared/errors.js';
import type { ErrorCode } from '../shared/types.js';

export interface ExecutorClientOptions {
  /** Absolute path to AutoIt3.exe. */
  autoItPath: string;
  /** Absolute path to executor/dispatch.au3. */
  dispatchScript: string;
  /** Directory for per-call temporary request/response JSON files. */
  tmpDir: string;
  /** Per-call timeout; defaults to 15000 ms. */
  timeoutMs?: number;
}

export interface ExecutorCallOptions {
  timeoutMs?: number;
}

export interface ExecutorClient {
  call<T = unknown>(command: string, params?: Record<string, unknown>, opts?: ExecutorCallOptions): Promise<T>;
  close(): Promise<void> | void;
}

interface ExecutorErrorPayload {
  code?: unknown;
  message?: unknown;
}

interface ExecutorResponse {
  ok?: unknown;
  data?: unknown;
  error?: ExecutorErrorPayload;
}

const DEFAULT_TIMEOUT_MS = 15000;
const KNOWN_CODES: ReadonlySet<string> = new Set<ErrorCode>([
  'USAGE_ERROR',
  'NEEDS_APPROVAL',
  'TIMEOUT',
  'TARGET_NOT_FOUND',
  'TARGET_NOT_UNIQUE',
  'STOPPED',
  'DAEMON_UNAVAILABLE',
  'OBSERVE_UNAVAILABLE',
  'INTERNAL_ERROR',
  'EXECUTOR_ERROR',
  'FLOW_INVALID',
  'FLOW_NOT_FOUND',
  'CONFIG_ERROR',
]);

function defaultDispatchScript(): string {
  // src/executor/client.ts -> repo root is two levels up (works from dist/executor too).
  const here = dirname(fileURLToPath(import.meta.url));
  const candidate = resolve(here, '..', '..', 'executor', 'dispatch.au3');
  return candidate;
}

/**
 * AutoIt reads the request as UTF-8, but escaping every non-ASCII character to
 * a \uXXXX sequence makes the transport purely ASCII and immune to how the
 * script happens to open the file.
 */
function asciiJson(value: unknown): string {
  return JSON.stringify(value).replace(/[\u007f-\uffff]/g, (ch) => {
    return '\\u' + ch.charCodeAt(0).toString(16).padStart(4, '0');
  });
}

function safeRemove(path: string): void {
  try {
    rmSync(path, { force: true });
  } catch {
    // best effort cleanup
  }
}

function sleep(ms: number): Promise<void> {
  return new Promise((r) => setTimeout(r, ms));
}

export class DefaultExecutorClient implements ExecutorClient {
  private readonly autoItPath: string;
  private readonly dispatchScript: string;
  private readonly tmpDir: string;
  private readonly timeoutMs: number;
  private readonly active = new Set<ChildProcess>();
  private closed = false;

  constructor(opts: ExecutorClientOptions) {
    if (!opts || typeof opts.autoItPath !== 'string' || opts.autoItPath.trim() === '') {
      throw new AfError('EXECUTOR_ERROR', 'createExecutorClient: autoItPath is required');
    }
    if (typeof opts.dispatchScript !== 'string' || opts.dispatchScript.trim() === '') {
      throw new AfError('EXECUTOR_ERROR', 'createExecutorClient: dispatchScript is required');
    }
    if (typeof opts.tmpDir !== 'string' || opts.tmpDir.trim() === '') {
      throw new AfError('EXECUTOR_ERROR', 'createExecutorClient: tmpDir is required');
    }
    this.autoItPath = opts.autoItPath;
    this.dispatchScript = opts.dispatchScript;
    this.tmpDir = opts.tmpDir;
    this.timeoutMs = opts.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  }

  async call<T = unknown>(
    command: string,
    params: Record<string, unknown> = {},
    opts: ExecutorCallOptions = {},
  ): Promise<T> {
    if (this.closed) {
      throw new AfError('EXECUTOR_ERROR', 'executor client is closed');
    }
    if (!existsSync(this.autoItPath)) {
      throw new AfError('EXECUTOR_ERROR', `AutoIt3.exe not found at ${this.autoItPath}`, {
        hint: 'Set config.autoItPath or env AF_AUTOIT to the AutoIt3.exe location.',
      });
    }
    if (!existsSync(this.dispatchScript)) {
      throw new AfError('EXECUTOR_ERROR', `executor dispatch script not found at ${this.dispatchScript}`);
    }
    mkdirSync(this.tmpDir, { recursive: true });

    const id = randomUUID();
    const reqFile = join(this.tmpDir, `af-req-${id}.json`);
    const resFile = join(this.tmpDir, `af-res-${id}.json`);
    const requestBody = asciiJson({ id, command, params: params ?? {} });
    writeFileSync(reqFile, requestBody, 'utf8');
    safeRemove(resFile);

    const timeout = opts.timeoutMs ?? this.timeoutMs;
    let child: ChildProcess | undefined;
    let stderr = '';
    let stdout = '';
    let timedOut = false;

    try {
      const exit = await new Promise<{ code: number | null; error?: Error }>((resolveExit) => {
        let settled = false;
        const finish = (v: { code: number | null; error?: Error }): void => {
          if (settled) return;
          settled = true;
          clearTimeout(timer);
          resolveExit(v);
        };
        child = spawn(this.autoItPath, ['/ErrorStdOut', this.dispatchScript, reqFile, resFile], {
          windowsHide: true,
          stdio: ['ignore', 'pipe', 'pipe'],
        });
        this.active.add(child);
        const timer = setTimeout(() => {
          timedOut = true;
          try {
            child?.kill();
          } catch {
            // ignore
          }
          // If the process does not die promptly, resolve anyway so the caller is not stuck.
          setTimeout(() => finish({ code: null }), 500);
        }, timeout);
        child.on('error', (err) => finish({ code: null, error: err }));
        child.stderr?.on('data', (chunk: Buffer | string) => {
          stderr += typeof chunk === 'string' ? chunk : chunk.toString('utf8');
          if (stderr.length > 8192) stderr = stderr.slice(-8192);
        });
        // /ErrorStdOut sends AutoIt compile/runtime errors to stdout, not stderr.
        child.stdout?.on('data', (chunk: Buffer | string) => {
          stdout += typeof chunk === 'string' ? chunk : chunk.toString('utf8');
          if (stdout.length > 8192) stdout = stdout.slice(-8192);
        });
        child.on('close', (code) => finish({ code }));
      }).catch((err: unknown) => {
        return { code: null, error: err instanceof Error ? err : new Error(String(err)) };
      });

      if (child) this.active.delete(child);

      if (timedOut) {
        throw new AfError('TIMEOUT', `executor command '${command}' timed out after ${timeout} ms`);
      }
      if (exit.error) {
        throw new AfError('EXECUTOR_ERROR', `failed to spawn AutoIt executor: ${exit.error.message}`, {
          details: { command },
        });
      }
      if (exit.code !== 0) {
        const diag = [stderr.trim(), stdout.trim()].filter((s) => s.length > 0).join(' | ');
        throw new AfError(
          'EXECUTOR_ERROR',
          `AutoIt executor exited with code ${exit.code}${diag ? `: ${diag}` : ''}`,
          { details: { command, exitCode: exit.code, stderr: stderr.slice(0, 2000), stdout: stdout.slice(0, 2000) } },
        );
      }
      if (!existsSync(resFile)) {
        throw new AfError('EXECUTOR_ERROR', `AutoIt executor produced no response file for '${command}'`, {
          details: { stderr: stderr.slice(0, 2000) },
        });
      }
      const raw = readFileSync(resFile, 'utf8');
      let parsed: ExecutorResponse;
      try {
        parsed = JSON.parse(raw) as ExecutorResponse;
      } catch (err) {
        throw new AfError('EXECUTOR_ERROR', `invalid JSON in executor response for '${command}': ${String(err)}`, {
          details: { responseHead: raw.slice(0, 500) },
        });
      }
      if (!parsed || typeof parsed !== 'object') {
        throw new AfError('EXECUTOR_ERROR', `malformed executor response for '${command}'`);
      }
      if (parsed.ok === true) return parsed.data as T;
      const errCodeRaw = typeof parsed.error?.code === 'string' ? parsed.error.code : 'EXECUTOR_ERROR';
      const code: ErrorCode = KNOWN_CODES.has(errCodeRaw) ? (errCodeRaw as ErrorCode) : 'EXECUTOR_ERROR';
      const message = typeof parsed.error?.message === 'string' && parsed.error.message
        ? parsed.error.message
        : `executor command '${command}' failed`;
      throw new AfError(code, message, { details: { command } });
    } finally {
      if (child) this.active.delete(child);
      safeRemove(reqFile);
      safeRemove(resFile);
    }
  }

  async close(): Promise<void> {
    this.closed = true;
    const children = [...this.active];
    for (const child of children) {
      try {
        child.kill();
      } catch {
        // ignore
      }
    }
    this.active.clear();
    if (children.length > 0) await sleep(0);
  }
}

/**
 * Create an AutoIt executor client per docs/reference/CONTRACTS.md §3.2.
 * `dispatchScript` and `tmpDir` may be omitted to use repository/data defaults,
 * but callers normally pass explicit values from config.
 */
export function createExecutorClient(
  opts: Partial<ExecutorClientOptions> & Pick<ExecutorClientOptions, 'autoItPath'>,
): ExecutorClient {
  return new DefaultExecutorClient({
    autoItPath: opts.autoItPath,
    dispatchScript: opts.dispatchScript ?? defaultDispatchScript(),
    tmpDir: opts.tmpDir ?? join(getDataDir(), 'tmp'),
    ...(opts.timeoutMs !== undefined ? { timeoutMs: opts.timeoutMs } : {}),
  });
}
