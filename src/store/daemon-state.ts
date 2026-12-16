import { existsSync, mkdirSync, readFileSync, renameSync, unlinkSync, writeFileSync } from 'node:fs';
import { dirname } from 'node:path';
import { getPaths } from '../config.js';

/** Contents of `<dataDir>/daemon.json` (docs/reference/CONTRACTS.md §4.1). */
export interface DaemonState {
  port: number;
  pid: number;
  token: string;
  startedAt: string;
  version: string;
}

export function readDaemonState(): DaemonState | undefined {
  const file = getPaths().daemonFile;
  try {
    if (!existsSync(file)) return undefined;
    const raw = JSON.parse(readFileSync(file, 'utf8')) as Partial<DaemonState>;
    if (
      typeof raw.port !== 'number' ||
      typeof raw.pid !== 'number' ||
      typeof raw.token !== 'string' ||
      raw.token.length === 0
    ) {
      return undefined;
    }
    return {
      port: raw.port,
      pid: raw.pid,
      token: raw.token,
      startedAt: typeof raw.startedAt === 'string' ? raw.startedAt : new Date(0).toISOString(),
      version: typeof raw.version === 'string' ? raw.version : '0.0.0',
    };
  } catch {
    return undefined;
  }
}

export function writeDaemonState(state: DaemonState): void {
  const file = getPaths().daemonFile;
  mkdirSync(dirname(file), { recursive: true });
  // Timestamped temp name avoids clashes when two daemons race to write.
  const tmp = `${file}.${process.pid}.${Date.now()}.tmp`;
  writeFileSync(tmp, JSON.stringify(state, null, 2), 'utf8');
  try {
    // renameSync overwrites atomically on Windows for files in the same directory.
    renameSync(tmp, file);
  } catch {
    try {
      writeFileSync(file, JSON.stringify(state, null, 2), 'utf8');
    } finally {
      try {
        unlinkSync(tmp);
      } catch {
        /* ignore */
      }
    }
  }
}

/** Remove daemon.json only when it still belongs to `pid` (or when pid is omitted). */
export function clearDaemonState(pid?: number): void {
  const file = getPaths().daemonFile;
  try {
    if (!existsSync(file)) return;
    if (pid !== undefined) {
      const state = readDaemonState();
      if (state && state.pid !== pid) return;
    }
    unlinkSync(file);
  } catch {
    /* ignore */
  }
}

/** Best-effort liveness probe for a PID. */
export function isPidAlive(pid: number): boolean {
  if (!Number.isInteger(pid) || pid <= 0) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch (err) {
    const code = (err as NodeJS.ErrnoException).code;
    // EPERM means the process exists but belongs to someone else.
    return code === 'EPERM';
  }
}
