#!/usr/bin/env node
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { getDataDir } from '../config.js';
import { buildDoctorReport, collectLocalFacts } from '../daemon/doctor.js';
import { makeErrorEnvelope, makeMeta, makeOkEnvelope, newTraceId, sleep, toErrorPayload } from '../daemon/envelope.js';
import { tailFile } from '../daemon/logger.js';
import { runDaemon } from '../daemon/main.js';
import { exitCodeFor } from '../shared/errors.js';
import type { Envelope, ErrorPayload } from '../shared/types.js';
import { clearDaemonState, isPidAlive, readDaemonState, type DaemonState } from '../store/daemon-state.js';
import { CliUsageError, flagNumber, parseArgs, type Flags } from './args.js';
import { mapRemoteCommand } from './commands.js';
import { callDaemonCommand, describeRunningDaemon, ensureDaemon, probeDaemonHealth } from './daemon-client.js';
import { buildSchema, helpText } from './usage.js';

const VERSION = (() => {
  try {
    const pkg = JSON.parse(readFileSync(fileURLToPath(new URL('../../package.json', import.meta.url)), 'utf8')) as { version?: string };
    return typeof pkg.version === 'string' ? pkg.version : '0.0.0';
  } catch {
    return '0.0.0';
  }
})();

interface CliContext {
  traceId: string;
  startedAt: number;
}

/** Diagnostics go to stderr only; stdout is reserved for the single JSON envelope. */
const cliLogger = {
  info(msg: string): void {
    if (process.env.AF_DEBUG) process.stderr.write(`[af] ${msg}\n`);
  },
  warn(msg: string): void {
    process.stderr.write(`[af] ${msg}\n`);
  },
};

function metaFor(ctx: CliContext, warnings?: string[]): ReturnType<typeof makeMeta> {
  return makeMeta(ctx.traceId, Date.now() - ctx.startedAt, warnings);
}

function writeOut(text: string): Promise<void> {
  return new Promise((resolve) => {
    try {
      process.stdout.write(text, () => resolve());
    } catch {
      resolve();
    }
  });
}

function extractGlobals(argv: string[]): { rest: string[]; timeoutMs?: number } {
  const rest: string[] = [];
  let timeoutMs: number | undefined;
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--') {
      rest.push(...argv.slice(i));
      break;
    }
    if (a === '--json') continue;
    if (a === '--timeout') {
      const v = argv[i + 1];
      if (v === undefined) throw new CliUsageError('--timeout requires a value in milliseconds');
      timeoutMs = parseTimeout(v);
      i++;
      continue;
    }
    if (a.startsWith('--timeout=')) {
      timeoutMs = parseTimeout(a.slice('--timeout='.length));
      continue;
    }
    rest.push(a);
  }
  return { rest, timeoutMs };
}

function parseTimeout(v: string): number {
  const n = Number(v);
  if (!Number.isFinite(n) || n <= 0) throw new CliUsageError(`--timeout must be a positive number of milliseconds, got "${v}"`);
  return n;
}

function requestTimeoutMs(globalTimeout: number | undefined): number {
  if (globalTimeout === undefined) return 180000;
  return Math.max(30000, globalTimeout + 15000);
}

// ---------------------------------------------------------------------------
// local commands
// ---------------------------------------------------------------------------

async function cmdDoctor(ctx: CliContext): Promise<Envelope<unknown>> {
  let state: DaemonState | undefined;
  let daemonError: string | undefined;
  try {
    state = await ensureDaemon(cliLogger);
  } catch (err) {
    daemonError = (err as Error).message;
  }
  if (state) {
    try {
      const env = await callDaemonCommand(state, 'system.doctor', {}, ctx.traceId, { timeoutMs: 20000 });
      if (env.ok) return env;
      daemonError = env.error.message;
    } catch (err) {
      daemonError = (err as Error).message;
    }
  }
  const facts = collectLocalFacts();
  const report = buildDoctorReport(
    facts,
    {
      ok: false,
      message: `daemon not reachable: ${daemonError ?? 'failed to start or connect'}`,
      details: { dataDir: getDataDir(), hint: 'Run `af daemon logs` for details. Local checks still ran; fixes to AutoIt/config may resolve daemon startup too.' },
    },
    VERSION,
  );
  return makeOkEnvelope(report, metaFor(ctx));
}

async function cmdDaemonStart(ctx: CliContext): Promise<Envelope<unknown>> {
  const before = await describeRunningDaemon();
  const state = await ensureDaemon(cliLogger);
  const health = await probeDaemonHealth(state.port);
  return makeOkEnvelope(
    {
      started: !before,
      alreadyRunning: Boolean(before),
      port: state.port,
      pid: state.pid,
      version: health.version ?? state.version,
      startedAt: state.startedAt,
      dataDir: getDataDir(),
    },
    metaFor(ctx),
  );
}

async function cmdStop(ctx: CliContext): Promise<Envelope<unknown>> {
  const state = readDaemonState();
  if (!state) {
    return makeOkEnvelope({ stopped: false, message: 'daemon was not running' }, metaFor(ctx));
  }
  const health = await probeDaemonHealth(state.port, 1200);
  if (!health.ok) {
    if (!isPidAlive(state.pid)) {
      clearDaemonState(state.pid);
      return makeOkEnvelope(
        { stopped: false, cleanedStaleState: true, message: 'daemon was not running (removed stale daemon.json)' },
        metaFor(ctx),
      );
    }
    throw new (await import('../shared/errors.js')).AfError(
      'DAEMON_UNAVAILABLE',
      `Daemon pid ${state.pid} is alive but not responding on port ${state.port}`,
      {
        hint: 'Wait a few seconds and retry, or end that process and delete daemon.json.',
        details: { pid: state.pid, port: state.port },
      },
    );
  }
  const res = await callDaemonCommand(state, 'system.stop', {}, ctx.traceId, { timeoutMs: 15000 });
  if (!res.ok) return res;
  // Wait (best effort) for the daemon to actually stop so callers can rely on it.
  const deadline = Date.now() + 5000;
  let stopped = false;
  while (Date.now() < deadline) {
    const h = await probeDaemonHealth(state.port, 500);
    if (!h.ok) {
      stopped = true;
      break;
    }
    await sleep(100);
  }
  return makeOkEnvelope({ stopped, pid: state.pid, port: state.port }, metaFor(ctx));
}

async function cmdDaemonStatus(ctx: CliContext): Promise<Envelope<unknown>> {
  const state = readDaemonState();
  if (!state) return makeOkEnvelope({ running: false }, metaFor(ctx));
  const health = await probeDaemonHealth(state.port);
  if (health.ok) {
    return makeOkEnvelope(
      {
        running: true,
        port: state.port,
        pid: state.pid,
        version: health.version ?? state.version,
        startedAt: state.startedAt,
        uptimeMs: health.uptimeMs,
        dataDir: getDataDir(),
      },
      metaFor(ctx),
    );
  }
  return makeOkEnvelope(
    {
      running: false,
      stale: true,
      port: state.port,
      pid: state.pid,
      pidAlive: isPidAlive(state.pid),
      message: 'daemon.json exists but the daemon is not answering /api/health',
    },
    metaFor(ctx),
  );
}

async function cmdDaemonLogs(flags: Flags, ctx: CliContext): Promise<Envelope<unknown>> {
  const nRaw = flagNumber(flags, 'lines') ?? 50;
  const lines = Math.min(5000, Math.max(1, Math.trunc(nRaw)));
  const file = `${getDataDir()}/logs/daemon.log`;
  const tail = tailFile(file, lines);
  return makeOkEnvelope({ path: file, lines: tail, count: tail.length }, metaFor(ctx));
}

// ---------------------------------------------------------------------------
// dispatch
// ---------------------------------------------------------------------------

async function execute(rest: string[], timeoutMs: number | undefined, ctx: CliContext): Promise<Envelope<unknown>> {
  const group = rest[0];
  if (group === 'schema') {
    return makeOkEnvelope(buildSchema(VERSION), metaFor(ctx));
  }
  if (group === 'doctor') {
    return cmdDoctor(ctx);
  }
  if (group === 'stop') {
    return cmdStop(ctx);
  }
  if (group === 'daemon') {
    const sub = rest[1];
    if (!sub) throw new CliUsageError('Missing subcommand for "af daemon"', 'Usage: af daemon start|stop|status|logs|run');
    if (sub === 'start') return cmdDaemonStart(ctx);
    if (sub === 'stop') return cmdStop(ctx);
    if (sub === 'status') return cmdDaemonStatus(ctx);
    if (sub === 'logs') return cmdDaemonLogs(parseArgs(rest.slice(2)).flags, ctx);
    throw new CliUsageError(`Unknown subcommand "daemon ${sub}"`, 'Usage: af daemon start|stop|status|logs|run');
  }

  // Everything else maps to a daemon command. Parse the args (flags may appear anywhere).
  const { positionals, flags } = parseArgs(rest);
  const invocation = await mapRemoteCommand(positionals, flags, timeoutMs);

  let state = await ensureDaemon(cliLogger);
  const call = (): Promise<Envelope<unknown>> =>
    callDaemonCommand(state, invocation.command, invocation.args, ctx.traceId, { timeoutMs: requestTimeoutMs(timeoutMs) });
  try {
    return await call();
  } catch (err) {
    // A daemon may have just been restarted/stopped between ensureDaemon and the request: retry once.
    const code = (err as { code?: string }).code;
    if (code === 'DAEMON_UNAVAILABLE') {
      cliLogger.warn('Daemon not reachable; trying to restart it...');
      state = await ensureDaemon(cliLogger);
      return await call();
    }
    throw err;
  }
}

async function main(): Promise<number | undefined> {
  const traceId = newTraceId();
  const startedAt = Date.now();
  const ctx: CliContext = { traceId, startedAt };
  try {
    const { rest, timeoutMs } = extractGlobals(process.argv.slice(2));

    if (rest.length === 0 || rest[0] === 'help' || rest[0] === '--help' || rest[0] === '-h') {
      await writeOut(helpText());
      return 0;
    }
    if (rest[0] === 'version' || rest[0] === '--version' || rest[0] === '-v') {
      await writeOut(`autoit-flow ${VERSION}\n`);
      return 0;
    }
    if (rest[0] === 'daemon' && rest[1] === 'run') {
      await runDaemon(rest.slice(2));
      // Foreground daemon: the event loop stays alive; never return an exit code here.
      return undefined;
    }

    const envelope = await execute(rest, timeoutMs, ctx);
    await writeOut(JSON.stringify(envelope) + '\n');
    return envelope.ok ? 0 : exitCodeFor(envelope.error.code);
  } catch (err) {
    let payload: ErrorPayload;
    if (err instanceof CliUsageError) {
      payload = { code: 'USAGE_ERROR', message: err.message, ...(err.hint ? { hint: err.hint } : {}) };
    } else {
      payload = toErrorPayload(err);
    }
    const envelope = makeErrorEnvelope(payload, makeMeta(traceId, Date.now() - startedAt));
    await writeOut(JSON.stringify(envelope) + '\n');
    return exitCodeFor(payload.code);
  }
}

main()
  .then((code) => {
    if (code === undefined) return;
    process.exit(code);
  })
  .catch((err) => {
    process.stderr.write(`[af] fatal: ${(err as Error)?.stack ?? String(err)}\n`);
    process.exit(1);
  });
