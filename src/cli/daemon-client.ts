import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { getDataDir, getPaths } from '../config.js';
import { AfError } from '../shared/errors.js';
import type { Envelope } from '../shared/types.js';
import { isEnvelope, sleep } from '../daemon/envelope.js';
import type { DaemonLogger } from '../daemon/logger.js';
import type { DaemonState } from '../store/daemon-state.js';
import { readDaemonState } from '../store/daemon-state.js';

export interface HealthInfo {
  ok: boolean;
  pid?: number;
  version?: string;
  uptimeMs?: number;
  port?: number;
}

/** GET /api/health (no token required). Never throws. */
export async function probeDaemonHealth(port: number, timeoutMs = 1200): Promise<HealthInfo> {
  try {
    const res = await fetch(`http://127.0.0.1:${port}/api/health`, { signal: AbortSignal.timeout(timeoutMs) });
    if (!res.ok) return { ok: false };
    const body = (await res.json()) as Partial<Envelope<Record<string, unknown>>>;
    const data = (body as { data?: Record<string, unknown> } | undefined)?.data;
    if (body?.ok !== true || !data || data.status !== 'ok') return { ok: false };
    return {
      ok: true,
      pid: typeof data.pid === 'number' ? data.pid : undefined,
      version: typeof data.version === 'string' ? data.version : undefined,
      uptimeMs: typeof data.uptimeMs === 'number' ? data.uptimeMs : undefined,
      port,
    };
  } catch {
    return { ok: false };
  }
}

/** True when daemon.json exists, the pid is alive and /api/health answers. */
export async function describeRunningDaemon(): Promise<{ state: DaemonState; health: HealthInfo } | undefined> {
  const state = readDaemonState();
  if (!state) return undefined;
  const health = await probeDaemonHealth(state.port);
  if (!health.ok) return undefined;
  return { state, health };
}

/**
 * Resolve the command that starts the daemon in the background:
 * dev (`tsx src/cli/main.ts`) → `node <tsx cli> src/cli/main.ts daemon run`;
 * built (`node dist/cli/main.js`) → `node dist/cli/main.js daemon run`.
 */
export function resolveDaemonSpawn(): { command: string; args: string[]; description: string } {
  const selfPath = fileURLToPath(new URL('./main.js', import.meta.url));
  const entry = process.argv[1] ?? '';
  const isDev = /\.(ts|mts|cts)$/i.test(entry);
  if (isDev) {
    const tsMain = selfPath.replace(/\.js$/, '.ts');
    const tsxCli = fileURLToPath(new URL('../../node_modules/tsx/dist/cli.mjs', import.meta.url));
    if (existsSync(tsxCli) && existsSync(tsMain)) {
      return { command: process.execPath, args: [tsxCli, tsMain, 'daemon', 'run'], description: `node ${tsxCli} ${tsMain} daemon run` };
    }
  }
  if (!existsSync(selfPath)) {
    throw new AfError('DAEMON_UNAVAILABLE', `Cannot locate the CLI entry to start the daemon: ${selfPath}`, {
      hint: 'Run `npm run build` (or use `npx tsx src/cli/main.ts ...` in dev) and retry.',
    });
  }
  return { command: process.execPath, args: [selfPath, 'daemon', 'run'], description: `node ${selfPath} daemon run` };
}

/** Start the daemon process detached (no wait). */
export function spawnDaemonDetached(logger?: Pick<DaemonLogger, 'info' | 'warn'>): void {
  const spawnSpec = resolveDaemonSpawn();
  const dataDir = getDataDir();
  logger?.info(`Starting daemon in background: ${spawnSpec.description} (AF_HOME=${dataDir})`);
  const child = spawn(spawnSpec.command, spawnSpec.args, {
    detached: true,
    stdio: 'ignore',
    windowsHide: true,
    env: { ...process.env, AF_HOME: dataDir },
  });
  child.on('error', (err) => {
    logger?.warn(`Failed to spawn daemon process: ${err.message}`);
  });
  child.unref();
}

/**
 * Ensure a daemon is reachable: reuse a healthy one, otherwise auto-start it detached
 * and wait for /api/health (up to `timeoutMs`, default 10s).
 */
export async function ensureDaemon(
  logger?: Pick<DaemonLogger, 'info' | 'warn'>,
  timeoutMs = 10000,
): Promise<DaemonState> {
  const dataDir = getDataDir();
  const existing = await describeRunningDaemon();
  if (existing) {
    // Guard against a daemon from a different AF_HOME sharing the port via a stale daemon.json:
    // daemon.json lives in this dataDir, so a healthy answer is ours unless the pid file is stale.
    return existing.state;
  }
  spawnDaemonDetached(logger);
  const deadline = Date.now() + timeoutMs;
  let lastSpawnError: string | undefined;
  while (Date.now() < deadline) {
    await sleep(150);
    const state = readDaemonState();
    if (!state) continue;
    const health = await probeDaemonHealth(state.port, 800);
    if (health.ok) return state;
  }
  const logFile = `${getPaths().logsDir}\\daemon.log`;
  throw new AfError('DAEMON_UNAVAILABLE', `Daemon did not become healthy within ${timeoutMs}ms${lastSpawnError ? `: ${lastSpawnError}` : ''}`, {
    hint: `Check \`af daemon logs\` or ${logFile}. You can also run the daemon in the foreground: \`af daemon run\`.`,
    details: { dataDir, logFile, timeoutMs },
  });
}

export interface CallOptions {
  timeoutMs?: number;
  source?: string;
}

/** POST /api/command with the auth token and return the envelope (throws AfError on transport/auth failures). */
export async function callDaemonCommand(
  state: DaemonState,
  command: string,
  args: Record<string, unknown>,
  traceId: string,
  opts: CallOptions = {},
): Promise<Envelope<unknown>> {
  const timeoutMs = opts.timeoutMs ?? 120000;
  let res: Response;
  try {
    res = await fetch(`http://127.0.0.1:${state.port}/api/command`, {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-af-token': state.token },
      body: JSON.stringify({ command, args, traceId, source: opts.source ?? 'cli' }),
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (err) {
    const e = err as Error;
    if (e.name === 'TimeoutError' || e.name === 'AbortError') {
      throw new AfError('TIMEOUT', `Daemon request timed out after ${timeoutMs}ms`, {
        hint: `The daemon is at http://127.0.0.1:${state.port}. Check \`af daemon logs\`; pass --timeout for longer waits.`,
        details: { elapsedMs: timeoutMs, timeoutMs, command },
      });
    }
    throw new AfError('DAEMON_UNAVAILABLE', `Could not reach the daemon at http://127.0.0.1:${state.port}: ${e.message}`, {
      hint: 'Run `af doctor` or `af daemon start`.',
    });
  }
  let body: unknown;
  try {
    body = await res.json();
  } catch {
    throw new AfError('DAEMON_UNAVAILABLE', `Daemon returned a non-JSON response (HTTP ${res.status})`, {
      hint: 'Check that the port in daemon.json belongs to the autoit-flow daemon (`af doctor`).',
    });
  }
  if (res.status === 401) {
    throw new AfError('DAEMON_UNAVAILABLE', 'Daemon rejected the auth token (stale daemon.json?)', {
      hint: 'Run `af daemon stop` then `af doctor` to restart the daemon, or delete daemon.json and retry.',
      details: { port: state.port },
    });
  }
  if (!isEnvelope(body)) {
    throw new AfError('DAEMON_UNAVAILABLE', `Daemon returned an unexpected response (HTTP ${res.status})`);
  }
  return body;
}
