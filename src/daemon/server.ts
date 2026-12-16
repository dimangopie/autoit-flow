import { createHash, timingSafeEqual } from 'node:crypto';
import type { AddressInfo } from 'node:net';
import type { Server } from 'node:http';
import express, { type NextFunction, type Request, type Response } from 'express';
import { getDataDir, getPaths } from '../config.js';
import type { Envelope, ErrorPayload } from '../shared/types.js';
import { RequestContext, StopController, type Runtime } from './context.js';
import { makeErrorEnvelope, makeMeta, makeOkEnvelope, newTraceId, toErrorPayload } from './envelope.js';
import type { DaemonLogger } from './logger.js';
import type { ExecutorManager } from './executor.js';
import type { CommandRegistry } from './registry.js';
import { clearDaemonState } from '../store/daemon-state.js';
import { appendTrace, summarizeTraceData } from '../store/traces.js';

export interface DaemonServerOptions {
  version: string;
  logger: DaemonLogger;
  executor: ExecutorManager;
  registry: CommandRegistry;
  /** Auth token clients must send in x-af-token. */
  token: string;
  /** Preferred port (config.daemonPort); incremented when busy. */
  basePort: number;
  maxPortAttempts?: number;
  stop?: StopController;
  /** Health-check environment check: `af` CLI uses this to reject a daemon from another AF_HOME. */
  dataDir?: string;
  /** Delay before shutting down after system.stop so the HTTP response can flush. */
  shutdownDelayMs?: number;
  /** Called once after the server/executor are closed and daemon.json removed (daemon main exits here). */
  onClosed?: () => void;
}

export interface DaemonServer {
  readonly port: number;
  readonly runtime: Runtime;
  close(): Promise<void>;
}

function isObj(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

function tokenMatches(provided: unknown, expected: string): boolean {
  if (typeof provided !== 'string' || provided.length === 0) return false;
  const a = createHash('sha256').update(provided, 'utf8').digest();
  const b = createHash('sha256').update(expected, 'utf8').digest();
  return a.length === b.length && timingSafeEqual(a, b);
}

/** Start the HTTP server and return its runtime + actual port. */
export async function startDaemonServer(opts: DaemonServerOptions): Promise<DaemonServer> {
  const { version, logger, executor, registry } = opts;
  const tokenValue = opts.token;
  const stop = opts.stop ?? new StopController();
  const shutdownDelayMs = opts.shutdownDelayMs ?? 200;
  const startedAt = Date.now();
  const dataDir = opts.dataDir ?? getDataDir();
  let port = 0;
  let shuttingDown = false;
  let closed = false;
  let server: Server | undefined;
  let shutdownTimer: NodeJS.Timeout | undefined;

  const doClose = async (): Promise<void> => {
    if (closed) return;
    closed = true;
    if (shutdownTimer) clearTimeout(shutdownTimer);
    try {
      server?.closeAllConnections?.();
      await new Promise<void>((resolve) => {
        if (!server) return resolve();
        server.close(() => resolve());
        const t = setTimeout(resolve, 1500);
        t.unref?.();
      });
    } catch {
      /* ignore */
    }
    try {
      await executor.close();
    } catch {
      /* ignore */
    }
    clearDaemonState(process.pid);
    logger.info('Daemon stopped');
    try {
      opts.onClosed?.();
    } catch {
      /* ignore */
    }
  };

  const runtime: Runtime = {
    version,
    startedAt,
    logger,
    stop,
    executor,
    port: 0,
    requestShutdown(reason: string) {
      if (shuttingDown) return;
      shuttingDown = true;
      logger.info(`Shutdown requested (${reason}); pid ${process.pid}`);
      // Wake any in-flight timer/waiter (wait.for etc.) so handlers can throw STOPPED.
      stop.stop();
      shutdownTimer = setTimeout(() => {
        void doClose();
      }, shutdownDelayMs);
    },
    isShuttingDown() {
      return shuttingDown;
    },
  };

  const app = express();
  app.disable('x-powered-by');
  app.use(express.json({ limit: '4mb' }));

  app.get('/api/health', (_req: Request, res: Response) => {
    const env: Envelope<Record<string, unknown>> = makeOkEnvelope(
      {
        status: 'ok',
        pid: process.pid,
        version,
        uptimeMs: Date.now() - startedAt,
        dataDir,
      },
      makeMeta(newTraceId(), 0),
    );
    res.status(200).json(env);
  });

  app.post('/api/command', async (req: Request, res: Response) => {
    const token = req.header('x-af-token');
    if (!tokenMatches(token, tokenValue)) {
      logger.warn('Rejected /api/command with invalid or missing token');
      const env = makeErrorEnvelope(
        {
          code: 'USAGE_ERROR',
          message: 'Invalid or missing x-af-token',
          hint: `The CLI reads the token from ${getPaths().daemonFile}; run \`af doctor\` or delete a stale daemon.json.`,
        },
        makeMeta(newTraceId(), 0),
      );
      res.status(401).json(env);
      return;
    }
    const body = isObj(req.body) ? req.body : {};
    const command = typeof body.command === 'string' ? body.command : '';
    const args = isObj(body.args) ? body.args : {};
    const traceId = typeof body.traceId === 'string' && body.traceId.length > 0 ? body.traceId : newTraceId();
    const source = typeof body.source === 'string' ? body.source : undefined;
    if (!command) {
      const env = makeErrorEnvelope(
        { code: 'USAGE_ERROR', message: 'Request body must include a non-empty "command" string' },
        makeMeta(traceId, 0),
      );
      res.status(400).json(env);
      return;
    }
    const started = Date.now();
    const ts = new Date(started).toISOString();
    const ctx = new RequestContext(runtime, traceId);
    // system.stop waits for the response to flush; keep the request handler alive until then.
    const wasShutdownTrigger = command === 'system.stop';
    let envelope: Envelope<unknown>;
    let ok = false;
    let errorPayload: ErrorPayload | undefined;
    let data: unknown;
    try {
      data = await registry.execute(command, args, ctx);
      ok = true;
      envelope = makeOkEnvelope(data, makeMeta(traceId, Date.now() - started, ctx.warnings));
    } catch (err) {
      const payload = toErrorPayload(err);
      errorPayload = payload;
      if (payload.code === 'INTERNAL_ERROR') {
        logger.error(`Command ${command} failed: ${payload.message}`, err instanceof Error ? err.stack : undefined);
      }
      envelope = makeErrorEnvelope(payload, makeMeta(traceId, Date.now() - started, ctx.warnings));
    }
    const elapsedMs = Math.max(0, Math.round(Date.now() - started));
    try {
      appendTrace({
        traceId,
        ts,
        command,
        args: summarizeTraceData(args),
        ok,
        elapsedMs,
        ...(errorPayload && !ok ? { error: errorPayload } : {}),
        ...(ok ? { data: summarizeTraceData(data) } : {}),
        ...(ctx.warnings.length > 0 ? { warnings: ctx.warnings } : {}),
        ...(ctx.audits.length > 0 ? { audit: ctx.audits } : {}),
        ...(source ? { source } : {}),
      });
    } catch (err) {
      logger.warn('Failed to append trace entry', (err as Error).message);
    }
    logger.info(`${traceId} ${command} ${ok ? 'ok' : `error:${errorPayload?.code ?? 'INTERNAL_ERROR'}`} ${elapsedMs}ms`);
    if (!wasShutdownTrigger) {
      res.status(200).json(envelope);
      return;
    }
    // Ensure the response is flushed before our delayed shutdown timer closes the server.
    res.status(200).json(envelope);
  });

  app.use((err: unknown, _req: Request, res: Response, next: NextFunction) => {
    // JSON parse errors and similar middleware failures → envelope instead of HTML.
    if (res.headersSent) return next(err);
    const env = makeErrorEnvelope(
      {
        code: 'USAGE_ERROR',
        message: `Invalid request: ${(err as Error)?.message ?? String(err)}`,
        hint: 'POST a JSON body: {"command":"system.ping","args":{},"traceId":"<uuid>"}.',
      },
      makeMeta(newTraceId(), 0),
    );
    res.status(400).json(env);
  });

  await listenWithPortIncrement(app, opts.basePort, opts.maxPortAttempts ?? 25, logger);
  const address = server!.address() as AddressInfo | null;
  port = address?.port ?? 0;
  runtime.port = port;

  const close = async (): Promise<void> => {
    runtime.requestShutdown('close');
    await doClose();
  };

  return { port, runtime, close };

  // -------------------------------------------------------------------------
  // helpers bound through function declarations below
  // -------------------------------------------------------------------------
  async function listenWithPortIncrement(
    application: express.Express,
    basePort: number,
    attempts: number,
    log: DaemonLogger,
  ): Promise<void> {
    let lastErr: unknown;
    for (let i = 0; i < attempts; i++) {
      const candidate = basePort + i;
      if (candidate > 65535 || candidate < 1) break;
      try {
        const s = await new Promise<Server>((resolve, reject) => {
          const srv = application.listen({ port: candidate, host: '127.0.0.1' });
          srv.once('listening', () => resolve(srv));
          srv.once('error', (err) => {
            try {
              srv.close();
            } catch {
              /* ignore */
            }
            reject(err);
          });
        });
        server = s;
        if (i > 0) log.info(`Port ${basePort} busy; daemon listening on ${candidate} instead`);
        return;
      } catch (err) {
        lastErr = err;
        const code = (err as NodeJS.ErrnoException).code;
        if (code === 'EADDRINUSE' || code === 'EACCES') continue;
        throw err;
      }
    }
    throw new Error(`Could not bind a port in range ${basePort}..${basePort + attempts - 1}: ${(lastErr as Error)?.message ?? 'no free port'}`);
  }
}
