/** Minimal, dependency-free argument parser tailored to the `af` CLI syntax. */

export type FlagValue = string | boolean | string[];
export type Flags = Record<string, FlagValue>;

export interface ParsedArgs {
  positionals: string[];
  flags: Flags;
}

/** Flags that never consume the following token as a value. */
export const BOOLEAN_FLAGS: ReadonlySet<string> = new Set([
  'json',
  'double',
  'force',
  'shell',
  'visible',
  'screenshot',
  'screen',
  'with-tree',
  'with-uia',
  'with-ocr',
  'with-detect',
  'with-screenshot',
  'with-templates',
  'dry-run',
  'help',
  'version',
]);

const SHORT_ALIASES: Record<string, string> = {
  o: 'output',
  h: 'help',
  v: 'version',
};

export class CliUsageError extends Error {
  readonly hint?: string;
  constructor(message: string, hint?: string) {
    super(message);
    this.name = 'CliUsageError';
    this.hint = hint;
  }
}

function setFlag(flags: Flags, key: string, value: string | boolean): void {
  const prev = flags[key];
  if (prev === undefined) {
    flags[key] = value;
  } else if (Array.isArray(prev)) {
    prev.push(typeof value === 'string' ? value : String(value));
  } else {
    flags[key] = [String(prev), typeof value === 'string' ? value : String(value)];
  }
}

/**
 * Parse `--flag value`, `--flag=value`, `--flag` (boolean), `-o value` and positionals.
 * `--` ends flag parsing. Numeric negative values (`-5`) are treated as values.
 */
export function parseArgs(argv: string[], booleanFlags: ReadonlySet<string> = BOOLEAN_FLAGS): ParsedArgs {
  const positionals: string[] = [];
  const flags: Flags = {};
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--') {
      positionals.push(...argv.slice(i + 1));
      break;
    }
    if (a.startsWith('--') && a.length > 2) {
      const eq = a.indexOf('=');
      if (eq > 2) {
        setFlag(flags, a.slice(2, eq), a.slice(eq + 1));
        continue;
      }
      const key = a.slice(2);
      if (booleanFlags.has(key)) {
        setFlag(flags, key, true);
        continue;
      }
      const next = argv[i + 1];
      const looksLikeValue = next !== undefined && (!next.startsWith('-') || /^-\d/.test(next) || /^-\.\d/.test(next));
      if (looksLikeValue) {
        setFlag(flags, key, next);
        i++;
      } else {
        setFlag(flags, key, true);
      }
      continue;
    }
    if (/^-[A-Za-z]$/.test(a)) {
      const mapped = SHORT_ALIASES[a.slice(1)];
      if (mapped) {
        if (booleanFlags.has(mapped)) {
          setFlag(flags, mapped, true);
        } else {
          const next = argv[i + 1];
          if (next !== undefined && (!next.startsWith('-') || /^-\d/.test(next))) {
            setFlag(flags, mapped, next);
            i++;
          } else {
            setFlag(flags, mapped, true);
          }
        }
        continue;
      }
      // Unknown short flag: treat as boolean key like `-x`.
      setFlag(flags, a.slice(1), true);
      continue;
    }
    positionals.push(a);
  }
  return { positionals, flags };
}

export function hasFlag(flags: Flags, name: string): boolean {
  const v = flags[name];
  return v === true || v === 'true';
}

export function flagString(flags: Flags, name: string): string | undefined {
  const v = flags[name];
  if (typeof v === 'string') return v;
  if (Array.isArray(v)) return v[v.length - 1];
  return undefined;
}

export function flagStrings(flags: Flags, name: string): string[] | undefined {
  const v = flags[name];
  if (typeof v === 'string') return [v];
  if (Array.isArray(v)) return v;
  return undefined;
}

export function flagRequired(flags: Flags, name: string, what?: string): string {
  const v = flagString(flags, name);
  if (v === undefined || v === '') {
    throw new CliUsageError(`Missing required flag --${name}${what ? ` (${what})` : ''}`);
  }
  return v;
}

export function flagNumber(flags: Flags, name: string): number | undefined {
  const v = flagString(flags, name);
  if (v === undefined || v === '') return undefined;
  const n = Number(v);
  if (!Number.isFinite(n)) throw new CliUsageError(`--${name} must be a number, got "${v}"`);
  return n;
}

export function flagRequiredNumber(flags: Flags, name: string): number {
  const n = flagNumber(flags, name);
  if (n === undefined) throw new CliUsageError(`Missing required flag --${name}`);
  return n;
}

/** Convert kebab-case keys to camelCase (used for generic pass-through, e.g. flow). */
export function toCamel(name: string): string {
  return name.replace(/-([a-z0-9])/g, (_m, c: string) => c.toUpperCase());
}

/** Build a WindowSelector args object from the common selector flags. */
export function selectorArgs(flags: Flags): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  const hwnd = flagString(flags, 'hwnd');
  if (hwnd !== undefined) out.hwnd = hwnd;
  const process = flagString(flags, 'process') ?? flagString(flags, 'window-process');
  if (process !== undefined) out.process = process;
  const title = flagString(flags, 'title') ?? flagString(flags, 'title-regex');
  if (title !== undefined) out.title = title;
  if (flagString(flags, 'title-regex') !== undefined && title === flagString(flags, 'title-regex')) {
    out.titleRegex = title;
  }
  const cls = flagString(flags, 'class');
  if (cls !== undefined) out.class = cls;
  if (flagString(flags, 'index') !== undefined) out.index = flagNumber(flags, 'index');
  return out;
}

export function hasSelectorFlags(flags: Flags): boolean {
  return Object.keys(selectorArgs(flags)).length > 0;
}
