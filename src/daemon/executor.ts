import { existsSync, mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { detectAutoItPath, getDataDir, getPaths, type AfConfig } from '../config.js';
import { AfError } from '../shared/errors.js';
import { createExecutorClient, type ExecutorClient } from '../executor/client.js';

/** Repository root (parent of src/ or dist/). */
export function repoRoot(): string {
  return fileURLToPath(new URL('../../', import.meta.url));
}

/** Absolute path of the AutoIt dispatch script. */
export function dispatchScriptPath(): string {
  return join(repoRoot(), 'executor', 'dispatch.au3');
}

/**
 * Owns the ExecutorClient. The client is (re)created when the AutoIt path or the
 * default timeout changes via `config set`, so config edits apply without a restart.
 */
export class ExecutorManager {
  private client?: ExecutorClient;
  private signature = '';

  private resolveAutoIt(cfg: AfConfig): string {
    const p = cfg.autoItPath || detectAutoItPath();
    if (!p) {
      throw new AfError('EXECUTOR_ERROR', 'AutoIt3.exe not found', {
        hint: 'Run `af doctor`, set `af config set autoItPath "<path>\\AutoIt3.exe"` or set env AF_AUTOIT.',
      });
    }
    if (!existsSync(p)) {
      throw new AfError('EXECUTOR_ERROR', `AutoIt3.exe not found at configured path: ${p}`, {
        hint: 'Run `af doctor` or fix `autoItPath` via `af config set autoItPath "<path>"`.',
      });
    }
    return p;
  }

  private getClient(cfg: AfConfig, timeoutMs?: number): ExecutorClient {
    const autoItPath = this.resolveAutoIt(cfg);
    const dispatch = dispatchScriptPath();
    if (!existsSync(dispatch)) {
      throw new AfError('EXECUTOR_ERROR', `Executor dispatch script not found: ${dispatch}`, {
        hint: 'The AutoIt executor (executor/dispatch.au3) is missing from this installation.',
      });
    }
    const tmpDir = join(getDataDir(), 'tmp');
    mkdirSync(tmpDir, { recursive: true });
    const effectiveTimeout = timeoutMs ?? Math.max(cfg.defaultTimeoutMs, 15000);
    const signature = `${autoItPath}|${dispatch}|${tmpDir}|${effectiveTimeout}`;
    if (!this.client || this.signature !== signature) {
      try {
        void this.client?.close();
      } catch {
        /* ignore */
      }
      this.client = createExecutorClient({
        autoItPath,
        dispatchScript: dispatch,
        tmpDir,
        timeoutMs: effectiveTimeout,
      });
      this.signature = signature;
    }
    return this.client;
  }

  async call<T = unknown>(
    command: string,
    params: Record<string, unknown> = {},
    opts: { cfg?: AfConfig; timeoutMs?: number } = {},
  ): Promise<T> {
    const cfg = opts.cfg ?? loadConfigForExecutor();
    const client = this.getClient(cfg, opts.timeoutMs);
    return client.call<T>(command, params, opts.timeoutMs !== undefined ? { timeoutMs: opts.timeoutMs } : undefined);
  }

  async close(): Promise<void> {
    const c = this.client;
    this.client = undefined;
    this.signature = '';
    try {
      await c?.close();
    } catch {
      /* ignore */
    }
  }
}

import { loadConfig } from '../config.js';

function loadConfigForExecutor(): AfConfig {
  try {
    return loadConfig();
  } catch (err) {
    throw new AfError('CONFIG_ERROR', `Failed to load config: ${(err as Error).message}`, {
      hint: 'Fix or delete `<dataDir>/config.json`; run `af doctor`.',
    });
  }
}

/** Paths helper used by doctor / daemon. */
export function pathsForDoctor(): ReturnType<typeof getPaths> {
  return getPaths();
}
