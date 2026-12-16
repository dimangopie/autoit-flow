import type { CommandRegistry } from '../registry.js';
import { registerCoreCommands } from './core.js';

export interface RegistryLogger {
  warn(message: string, extra?: unknown): void;
}

/**
 * Module specifier of the optional flow extension. The flow agent owns
 * `src/flow/register.ts` and must export one of:
 *   `export function registerFlowCommands(registry: CommandRegistry): void | Promise<void>`
 *   `export function registerFlow(registry: CommandRegistry): void | Promise<void>`
 *   `export default function (registry: CommandRegistry): void | Promise<void>`
 * The file is optional: when absent, core commands still register and flow.* commands
 * are unknown (USAGE_ERROR). It must NOT be imported statically here so the core
 * daemon keeps working before the flow module exists.
 */
export const FLOW_REGISTER_SPECIFIER = '../../flow/register.js';

/** Register the core commands only. */
export function registerCore(registry: CommandRegistry): void {
  registerCoreCommands(registry);
}

/**
 * Try to load the flow extension and let it register its commands.
 * Returns true when the flow module was found and its registration function ran.
 * The flow module may call `registry.register(...)` or `registerIfAbsent(...)` (the latter
 * lets it replace core stubs).
 */
export async function tryRegisterFlow(registry: CommandRegistry, logger?: RegistryLogger): Promise<boolean> {
  let mod: Record<string, unknown>;
  try {
    mod = (await import(FLOW_REGISTER_SPECIFIER)) as Record<string, unknown>;
  } catch (err) {
    const code = (err as NodeJS.ErrnoException).code;
    const msg = (err as Error).message ?? '';
    const missingFlow =
      code === 'ERR_MODULE_NOT_FOUND' && (msg.includes('flow/register') || msg.includes('flow\\register'));
    if (!missingFlow) {
      logger?.warn(`Flow extension failed to load; flow commands unavailable: ${msg}`);
      // eslint-disable-next-line no-console
      if (process.env.AF_DEBUG) console.error(err);
    }
    return false;
  }
  const fn = mod.registerFlowCommands ?? mod.registerFlow ?? mod.default;
  if (typeof fn !== 'function') {
    logger?.warn('Flow extension (src/flow/register.ts) does not export registerFlowCommands/registerFlow/default; flow commands unavailable.');
    return false;
  }
  try {
    await (fn as (registry: CommandRegistry) => unknown)(registry);
    return true;
  } catch (err) {
    logger?.warn(`Flow extension registration failed: ${(err as Error).message}`);
    if (process.env.AF_DEBUG) console.error(err);
    return false;
  }
}

/** Entry point used by `initRegistry()`: core first, then the optional flow extension. */
export async function registerAll(registry: CommandRegistry, logger?: RegistryLogger): Promise<void> {
  registerCore(registry);
  await tryRegisterFlow(registry, logger);
}
