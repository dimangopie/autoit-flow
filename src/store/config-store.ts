import { z } from 'zod';
import { defaultConfig, loadConfig, saveConfig, type AfConfig } from '../config.js';
import { AfError } from '../shared/errors.js';

/** Zod schema mirroring `AfConfig` (src/config.ts). Extra keys are rejected on set. */
export const afConfigSchema = z
  .object({
    autoItPath: z.string().min(1).optional(),
    daemonPort: z.number().int().min(1).max(65535).optional(),
    defaultTimeoutMs: z.number().int().min(50).max(600000),
    permissions: z
      .object({
        l2Allowlist: z.array(z.string().min(1)),
      })
      .strict(),
    observe: z
      .object({
        uia: z
          .object({
            enabled: z.boolean(),
            view: z.enum(['control', 'raw']),
            maxDepth: z.number().int().min(0).max(64),
            maxNodes: z.number().int().min(1).max(100000),
            timeoutMs: z.number().int().min(50).max(600000),
          })
          .strict(),
        ocr: z.object({ enabled: z.boolean() }).strict(),
        detect: z
          .object({
            enabled: z.boolean(),
            minConf: z.number().min(0).max(1),
            nmsIou: z.number().min(0).max(1),
            maxResults: z.number().int().min(1).max(10000),
          })
          .strict(),
      })
      .strict(),
  })
  .strict();

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

/** Deep merge `patch` onto `base`; arrays and primitives replace, plain objects merge. */
export function deepMerge(base: unknown, patch: unknown): unknown {
  if (!isPlainObject(base) || !isPlainObject(patch)) return patch === undefined ? base : patch;
  const out: Record<string, unknown> = { ...base };
  for (const [k, v] of Object.entries(patch)) {
    if (v === undefined) continue;
    out[k] = isPlainObject(v) && isPlainObject(base[k]) ? deepMerge(base[k], v) : v;
  }
  return out;
}

/** Validate a patch object against the shape of the default config (reject unknown keys). */
function assertKnownKeys(patch: unknown, template: unknown, prefix = ''): void {
  if (!isPlainObject(patch)) return;
  if (!isPlainObject(template)) {
    throw new AfError('CONFIG_ERROR', `Config key "${prefix}" is not an object`, {
      hint: 'Use `af config get` to inspect the current config.',
    });
  }
  for (const [k, v] of Object.entries(patch)) {
    const p = prefix ? `${prefix}.${k}` : k;
    if (!(k in template)) {
      const valid = Object.keys(template).join(', ');
      throw new AfError('CONFIG_ERROR', `Unknown config key "${p}"`, {
        hint: prefix ? `Valid keys under "${prefix}": ${valid}` : `Valid top-level keys: ${valid}`,
        details: { key: p },
      });
    }
    if (isPlainObject(v)) assertKnownKeys(v, template[k], p);
  }
}

/** Build a nested patch from a dotted key path (`permissions.l2Allowlist`) and a value. */
export function patchFromPath(key: string, value: unknown): Record<string, unknown> {
  const parts = key.split('.').filter((s) => s.length > 0);
  if (parts.length === 0) {
    throw new AfError('USAGE_ERROR', 'Config key must not be empty', {
      hint: 'Example: af config set permissions.l2Allowlist \'["steam.exe","steam://*"]\'',
    });
  }
  const root: Record<string, unknown> = {};
  let cur = root;
  for (let i = 0; i < parts.length - 1; i++) {
    const next: Record<string, unknown> = {};
    cur[parts[i]] = next;
    cur = next;
  }
  cur[parts[parts.length - 1]] = value;
  return root;
}

function configErrorFromZod(err: z.ZodError): AfError {
  const issues = err.issues.map((i) => ({ path: i.path.join('.'), message: i.message }));
  const first = issues[0];
  return new AfError(
    'CONFIG_ERROR',
    first ? `Invalid config value at "${first.path || '(root)'}": ${first.message}` : 'Invalid config',
    {
      hint: 'Run `af config get` to see the current config and fix the offending field.',
      details: { issues },
    },
  );
}

/** Validate and persist a full config object. */
export function saveValidatedConfig(cfg: unknown): AfConfig {
  const parsed = afConfigSchema.safeParse(cfg);
  if (!parsed.success) throw configErrorFromZod(parsed.error);
  const out = parsed.data as AfConfig;
  saveConfig(out);
  return out;
}

/** Apply a partial config patch (or a dotted key/value) and persist the merged result. */
export function updateConfig(patch: Record<string, unknown>): AfConfig {
  assertKnownKeys(patch, { ...defaultConfig(), autoItPath: '' });
  const current = loadConfig();
  const merged = deepMerge(current, patch);
  return saveValidatedConfig(merged);
}

/** Current config (defaults merged, as loaded from disk). */
export function getConfig(): AfConfig {
  return loadConfig();
}

/** Remove an optional key (e.g. autoItPath) — implemented by deleting from the stored file. */
export function resetConfigKey(key: string): AfConfig {
  const current = loadConfig() as unknown as Record<string, unknown>;
  const parts = key.split('.').filter((s) => s.length > 0);
  if (parts.length === 0) throw new AfError('USAGE_ERROR', 'Config key must not be empty');
  let cur: Record<string, unknown> | undefined = current;
  for (let i = 0; i < parts.length - 1; i++) {
    const next: unknown = cur[parts[i]];
    cur = isPlainObject(next) ? next : undefined;
    if (!cur) break;
  }
  if (cur) delete cur[parts[parts.length - 1]];
  return saveValidatedConfig(current);
}
