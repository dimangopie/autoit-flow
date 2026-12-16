import { appendFileSync, existsSync, mkdirSync, readFileSync } from 'node:fs';
import { dirname } from 'node:path';

export type LogLevel = 'debug' | 'info' | 'warn' | 'error';

/**
 * Daemon logger: timestamped lines go to stderr (diagnostics only, never stdout)
 * and are appended to `<dataDir>/logs/daemon.log`.
 */
export class DaemonLogger {
  constructor(private readonly file: string) {
    try {
      mkdirSync(dirname(file), { recursive: true });
    } catch {
      /* ignore */
    }
  }

  get logFile(): string {
    return this.file;
  }

  log(level: LogLevel, message: string, extra?: unknown): void {
    const ts = new Date().toISOString();
    let suffix = '';
    if (extra !== undefined) {
      try {
        suffix = ' ' + (extra instanceof Error ? `${extra.name}: ${extra.message}\n${extra.stack ?? ''}` : JSON.stringify(extra));
      } catch {
        suffix = ' ' + String(extra);
      }
    }
    const line = `[${ts}] [${level}] ${message}${suffix}`;
    try {
      process.stderr.write(line + '\n');
    } catch {
      /* ignore */
    }
    try {
      appendFileSync(this.file, line + '\n', 'utf8');
    } catch {
      /* logging must never crash the daemon */
    }
  }

  info(message: string, extra?: unknown): void {
    this.log('info', message, extra);
  }
  warn(message: string, extra?: unknown): void {
    this.log('warn', message, extra);
  }
  error(message: string, extra?: unknown): void {
    this.log('error', message, extra);
  }
  debug(message: string, extra?: unknown): void {
    if (process.env.AF_DEBUG) this.log('debug', message, extra);
  }
}

/** Read the last `lines` lines of a text file (for `af daemon logs`). */
export function tailFile(file: string, lines: number): string[] {
  try {
    if (!existsSync(file)) return [];
    const text = readFileSync(file, 'utf8');
    const all = text.split(/\r?\n/);
    if (all.length > 0 && all[all.length - 1] === '') all.pop();
    return all.slice(-Math.max(1, lines));
  } catch {
    return [];
  }
}
