import type { AfConfig } from '../config.js';
import type { DaemonLogger } from './logger.js';
import type { ExecutorManager } from './executor.js';
import type { AuditRecord } from '../store/traces.js';

/** Cooperative stop signal shared by every in-flight command (af stop / SIGINT). */
export class StopController {
  private _stopped = false;
  private readonly listeners = new Set<() => void>();

  get stopped(): boolean {
    return this._stopped;
  }

  /** Mark stopped and wake all waiters. Idempotent. */
  stop(): void {
    if (this._stopped) return;
    this._stopped = true;
    const ls = [...this.listeners];
    this.listeners.clear();
    for (const l of ls) {
      try {
        l();
      } catch {
        /* ignore listener failure */
      }
    }
  }

  onStop(cb: () => void): () => void {
    if (this._stopped) {
      cb();
      return () => {};
    }
    this.listeners.add(cb);
    return () => {
      this.listeners.delete(cb);
    };
  }

  /** Sleep up to `ms`; resolves early if stop() is called. */
  wait(ms: number): Promise<void> {
    return new Promise((resolve) => {
      if (this._stopped) {
        resolve();
        return;
      }
      let done = false;
      const finish = (): void => {
        if (done) return;
        done = true;
        clearTimeout(timer);
        off();
        resolve();
      };
      const timer = setTimeout(finish, Math.max(0, ms));
      const off = this.onStop(finish);
    });
  }
}

/** Shared daemon-level services, available on every request context. */
export interface Runtime {
  readonly version: string;
  readonly startedAt: number;
  readonly logger: DaemonLogger;
  readonly stop: StopController;
  readonly executor: ExecutorManager;
  port: number;
  requestShutdown(reason: string): void;
  isShuttingDown(): boolean;
}

/** Per-request context handed to command handlers. */
export class RequestContext {
  readonly warnings: string[] = [];
  readonly audits: AuditRecord[] = [];

  constructor(
    readonly runtime: Runtime,
    readonly traceId: string,
  ) {}

  get logger(): DaemonLogger {
    return this.runtime.logger;
  }

  get stopped(): boolean {
    return this.runtime.stop.stopped;
  }

  /** Add a non-fatal warning to the envelope meta (deduplicated, order preserved). */
  warn(message: string): void {
    if (!this.warnings.includes(message)) this.warnings.push(message);
  }

  audit(record: AuditRecord): void {
    this.audits.push(record);
  }

  config(): AfConfig {
    // Read fresh each time so `config set` takes effect without restarting the daemon.
    return loadConfigSafe(this.runtime);
  }

  /** Call the AutoIt executor with the current config. */
  exec<T = unknown>(command: string, params: Record<string, unknown> = {}, opts?: { timeoutMs?: number }): Promise<T> {
    return this.runtime.executor.call<T>(command, params, { cfg: this.config(), ...(opts ?? {}) });
  }

  /** Sleep, waking early when stop is requested. */
  wait(ms: number): Promise<void> {
    return this.runtime.stop.wait(ms);
  }

  requestShutdown(): void {
    this.runtime.requestShutdown('system.stop');
  }
}

// Kept in a helper so a corrupt config.json surfaces as a structured error from handlers
// that actually need config, not from context construction. Imported lazily via static cycle-free import.
import { loadConfig } from '../config.js';
import { AfError } from '../shared/errors.js';

function loadConfigSafe(runtime: Runtime): AfConfig {
  try {
    return loadConfig();
  } catch (err) {
    runtime.logger.error('Failed to load config.json', err);
    throw new AfError('CONFIG_ERROR', `Failed to load config: ${(err as Error).message}`, {
      hint: 'Fix or delete `<dataDir>/config.json`, or run `af doctor`.',
    });
  }
}
