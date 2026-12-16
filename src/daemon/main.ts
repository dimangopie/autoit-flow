import { randomBytes } from 'node:crypto';
import { existsSync, readFileSync, unlinkSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { defaultConfig, ensureDataDirs, getPaths, loadConfig, type AfConfig } from '../config.js';
import { clearDaemonState, isPidAlive, readDaemonState, writeDaemonState, type DaemonState } from '../store/daemon-state.js';
import { parseFlags } from './envelope.js';
import { ExecutorManager } from './executor.js';
import { DaemonLogger } from './logger.js';
import { initRegistry } from './registry.js';
import { startDaemonServer, type DaemonServer } from './server.js';

/** Package version read from the repo's package.json (parent of src/ or dist/). */
export function readVersion(): string {
  try {
    const file = fileURLToPath(new URL('../../package.json', import.meta.url));
    const pkg = JSON.parse(readFileSync(file, 'utf8')) as { version?: string };
    return typeof pkg.version === 'string' ? pkg.version : '0.0.0';
  } catch {
    return '0.0.0';
  }
}

async function probeHealth(port: number, timeoutMs: number): Promise<boolean> {
  try {
    const res = await fetch(`http://127.0.0.1:${port}/api/health`, { signal: AbortSignal.timeout(timeoutMs) });
    if (!res.ok) return false;
    const body = (await res.json()) as { ok?: boolean; data?: { status?: string } };
    return body?.ok === true && body?.data?.status === 'ok';
  } catch {
    return false;
  }
}

interface HeldLock {
  file: string;
  release(): void;
}

function acquireLock(dataDir: string, logger: DaemonLogger): HeldLock | undefined {
  const file = join(dataDir, 'daemon.lock');
  const tryCreate = (): boolean => {
    try {
      writeFileSync(file, JSON.stringify({ pid: process.pid, ts: new Date().toISOString() }), { encoding: 'utf8', flag: 'wx' });
      return true;
    } catch {
      return false;
    }
  };
  for (let attempt = 0; attempt < 2; attempt++) {
    if (tryCreate()) {
      const release = (): void => {
        try {
          const cur = JSON.parse(readFileSync(file, 'utf8')) as { pid?: number };
          if (cur.pid === process.pid) unlinkSync(file);
        } catch {
          /* ignore */
        }
      };
      return { file, release };
    }
    // Lock exists: stale?
    let holder: number | undefined;
    try {
      holder = (JSON.parse(readFileSync(file, 'utf8')) as { pid?: number }).pid;
    } catch {
      holder = undefined;
    }
    if (holder !== undefined && isPidAlive(holder)) {
      logger.info(`Daemon lock held by live pid ${holder}; not starting another daemon.`);
      return undefined;
    }
    try {
      unlinkSync(file);
    } catch {
      /* ignore */
    }
  }
  logger.warn('Could not acquire daemon.lock; not starting.');
  return undefined;
}

/**
 * `af daemon run` entry. Runs in-process; resolves only after the server starts
 * (the HTTP server keeps the event loop alive until shutdown).
 */
export async function runDaemon(argv: string[] = process.argv.slice(2)): Promise<void> {
  const { flags } = parseFlags(argv);
  const paths = ensureDataDirs();
  const version = readVersion();
  const logger = new DaemonLogger(join(paths.logsDir, 'daemon.log'));
  logger.info(`daemon run starting (pid ${process.pid}, version ${version}, dataDir ${paths.dataDir})`);

  // Already healthy? Do not start a second instance.
  const existing = readDaemonState();
  if (existing && isPidAlive(existing.pid)) {
    if (await probeHealth(existing.port, 800)) {
      logger.info(`Daemon already running (pid ${existing.pid}, port ${existing.port}); exiting.`);
      return;
    }
  }

  const lock = acquireLock(paths.dataDir, logger);
  if (!lock) return;

  let exitCode = 0;
  const cleanupAndExit = (code: number): void => {
    exitCode = code;
    lock.release();
    // Give async writes a tick, then make sure no stray handle keeps the daemon alive.
    setTimeout(() => process.exit(exitCode), 20).unref?.();
  };

  let server: DaemonServer | undefined;
  try {
    // Re-check after acquiring the lock (another daemon may have finished starting).
    const state = readDaemonState();
    if (state && state.pid !== process.pid && isPidAlive(state.pid) && (await probeHealth(state.port, 800))) {
      logger.info(`Daemon already running (pid ${state.pid}, port ${state.port}); releasing lock and exiting.`);
      lock.release();
      return;
    }

    let cfg: AfConfig;
    try {
      cfg = loadConfig();
    } catch (err) {
      logger.warn(`config.json invalid, using defaults for daemon startup: ${(err as Error).message}`);
      cfg = defaultConfig();
    }
    const portFlag = flags.port !== undefined && flags.port !== true ? Number(flags.port) : undefined;
    const basePort = Number.isFinite(portFlag) ? (portFlag as number) : cfg.daemonPort || 4123;

    const registry = await initRegistry(logger);
    const executor = new ExecutorManager();
    const token = randomBytes(32).toString('hex');

    server = await startDaemonServer({
      version,
      logger,
      executor,
      registry,
      token,
      basePort,
      dataDir: paths.dataDir,
      onClosed: () => {
        shutdownDone = true;
        lock.release();
        setTimeout(() => process.exit(0), 20).unref?.();
      },
    });

    const daemonState: DaemonState = {
      port: server.port,
      pid: process.pid,
      token,
      startedAt: new Date(server.runtime.startedAt).toISOString(),
      version,
    };
    writeDaemonState(daemonState);
    logger.info(`Daemon listening on http://127.0.0.1:${server.port} (pid ${process.pid}); token written to daemon.json`);

    const onSignal = (signal: string): void => {
      logger.info(`Received ${signal}`);
      server?.runtime.requestShutdown(signal);
      // If graceful shutdown stalls (active socket etc.), force exit shortly after.
      setTimeout(() => {
        if (!shutdownDone) {
          try {
            lock.release();
            clearDaemonState(process.pid);
          } catch {
            /* ignore */
          }
          process.exit(0);
        }
      }, 4000).unref?.();
    };
    process.on('SIGINT', () => onSignal('SIGINT'));
    process.on('SIGTERM', () => onSignal('SIGTERM'));
  } catch (err) {
    logger.error('Daemon failed to start', err instanceof Error ? `${err.message}\n${err.stack ?? ''}` : err);
    if (server) {
      try {
        await server.close();
      } catch {
        /* ignore */
      }
    }
    lock.release();
    clearDaemonState(process.pid);
    cleanupAndExit(1);
    throw err;
  }
}

let shutdownDone = false;

// Allow running directly: `node dist/daemon/main.js daemon run` / `tsx src/daemon/main.ts`.
const invokedDirectly = (() => {
  try {
    const entry = process.argv[1];
    if (!entry) return false;
    const self = fileURLToPath(import.meta.url);
    const norm = (p: string): string => p.replace(/\\/g, '/').toLowerCase();
    return norm(entry) === norm(self);
  } catch {
    return false;
  }
})();

if (invokedDirectly) {
  const positional = process.argv.slice(2).filter((a) => !a.startsWith('-'));
  const isRun = positional[0] === 'daemon' && positional[1] === 'run';
  if (!isRun) {
    process.stderr.write('Usage: node dist/daemon/main.js daemon run [--port N]\n');
    process.exitCode = 2;
  } else {
    runDaemon(process.argv.slice(3)).catch((err) => {
      process.stderr.write(`Fatal: ${(err as Error).stack ?? String(err)}\n`);
      process.exit(1);
    });
  }
}
