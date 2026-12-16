import type { RequestContext } from './context.js';

/**
 * A daemon command handler. Throws `AfError` for expected failures; returns `data`
 * (the `data` field of the success envelope) on success. Add non-fatal notes via
 * `ctx.warn(...)` and permission decisions via `ctx.audit(...)`.
 */
export type CommandHandler = (args: Record<string, unknown>, ctx: RequestContext) => Promise<unknown>;

export interface CommandDefinition {
  name: string;
  summary: string;
  handler: CommandHandler;
}

/**
 * Command registry shared by the HTTP server, the flow engine (which can invoke
 * handlers directly without HTTP), and the CLI schema output.
 */
export class CommandRegistry {
  private readonly commands = new Map<string, CommandDefinition>();

  register(name: string, summary: string, handler: CommandHandler): this {
    if (!name || typeof handler !== 'function') {
      throw new Error(`Invalid command registration: ${name}`);
    }
    if (this.commands.has(name)) {
      throw new Error(`Duplicate command registration: ${name}`);
    }
    this.commands.set(name, { name, summary, handler });
    return this;
  }

  /** Register only if no handler exists yet (lets extensions override stubs). */
  registerIfAbsent(name: string, summary: string, handler: CommandHandler): this {
    if (!this.commands.has(name)) this.register(name, summary, handler);
    return this;
  }

  has(name: string): boolean {
    return this.commands.has(name);
  }

  get(name: string): CommandDefinition | undefined {
    return this.commands.get(name);
  }

  names(): string[] {
    return [...this.commands.keys()];
  }

  list(): Array<{ name: string; summary: string }> {
    return [...this.commands.values()].map((c) => ({ name: c.name, summary: c.summary }));
  }

  async execute(name: string, args: Record<string, unknown>, ctx: RequestContext): Promise<unknown> {
    const def = this.commands.get(name);
    if (!def) {
      const { AfError } = await import('../shared/errors.js');
      throw new AfError('USAGE_ERROR', `Unknown command: ${name}`, {
        hint: 'Run `af schema --json` or `af help` to list available commands.',
      });
    }
    return def.handler(args, ctx);
  }
}

let singleton: CommandRegistry | undefined;
let initialized = false;

/** Process-wide registry (may be empty until `initRegistry()` completes). */
export function getRegistry(): CommandRegistry {
  if (!singleton) singleton = new CommandRegistry();
  return singleton;
}

/**
 * Create the registry and register every command (core now; flow extension via
 * `src/daemon/handlers/index.ts`). Safe to call more than once.
 */
export async function initRegistry(logger?: { warn: (msg: string, extra?: unknown) => void }): Promise<CommandRegistry> {
  const registry = getRegistry();
  if (initialized) return registry;
  const { registerAll } = await import('./handlers/index.js');
  await registerAll(registry, logger);
  initialized = true;
  return registry;
}
