import {
  CliUsageError,
  flagNumber,
  flagRequired,
  flagRequiredNumber,
  flagString,
  flagStrings,
  hasFlag,
  selectorArgs,
  toCamel,
  type Flags,
} from './args.js';
import { isAbsolute, resolve } from 'node:path';

export interface RemoteInvocation {
  command: string;
  args: Record<string, unknown>;
}

function parseJsonLoose(raw: string): unknown {
  const text = raw.replace(/^\uFEFF/, '');
  try {
    return JSON.parse(text);
  } catch {
    // Allow shell-quoted strings like "C:\Program Files\AutoIt3\AutoIt3.exe" without JSON escaping.
    if (text.length >= 2 && text.startsWith('"') && text.endsWith('"')) {
      return text.slice(1, -1);
    }
    return text;
  }
}

/**
 * Config values are JSON, but Windows `.cmd` shims strip inner double quotes from
 * arguments, turning `'["steam.exe","steam://*"]'` into `[steam.exe,steam://*]`.
 * Accept that lossy form for simple arrays of strings and re-quote the items.
 */
function parseConfigValue(raw: string): unknown {
  const text = raw.trim();
  const parsed = parseJsonLoose(text);
  if (typeof parsed === 'string' && /^\[.*\]$/s.test(text) && !/^\[\s*\]$/.test(text)) {
    const inner = text.slice(1, -1);
    const items = inner.split(',').map((s) => s.trim()).filter(Boolean);
    if (items.length > 0 && items.every((s) => !/^["'{[].*$/.test(s) || /^["'][\s\S]*["']$/.test(s))) {
      return items.map((s) => s.replace(/^["']|["']$/g, ''));
    }
  }
  return parsed;
}

function parseMods(v: string | undefined): string[] | undefined {
  if (!v) return undefined;
  const parts = v
    .split(/[,+]/)
    .map((s) => s.trim())
    .filter(Boolean);
  return parts.length ? parts : undefined;
}

function compact(obj: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(obj)) {
    if (v !== undefined) out[k] = v;
  }
  return out;
}

function requireSub(group: string, sub: string | undefined, subcommands: string[]): string {
  if (!sub) {
    throw new CliUsageError(`Missing subcommand for "af ${group}"`, `Usage: af ${group} <${subcommands.join('|')}> ...`);
  }
  return sub;
}

function unexpectedSub(group: string, sub: string, subcommands: string[]): never {
  throw new CliUsageError(`Unknown subcommand "${group} ${sub}"`, `Expected one of: ${subcommands.join(', ')}`);
}

/** Selector args, accepting a leading positional hwnd (e.g. `af window activate 12345`). */
function selectorWithPositional(flags: Flags, positionalHwnd: string | undefined): Record<string, unknown> {
  const sel = selectorArgs(flags);
  if (positionalHwnd !== undefined && sel.hwnd === undefined) {
    sel.hwnd = positionalHwnd;
  }
  return sel;
}

function camelFlags(flags: Flags): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(flags)) {
    if (k === 'help' || k === 'version') continue;
    out[toCamel(k)] = v;
  }
  return out;
}

/** Generic `af flow <sub> ...` → `flow.<sub>` mapping used unless `src/cli/flow-cli.ts` overrides it. */
function mapFlowCommand(positionals: string[], flags: Flags): RemoteInvocation {
  const sub = requireSub('flow', positionals[1], ['list', 'show', 'validate', 'save', 'import', 'export', 'delete', 'new', 'run', 'history']);
  const p = positionals.slice(2);
  const common = camelFlags(flags);
  delete common.input;
  delete common.inputJson;
  delete common.dryRun;
  switch (sub) {
    case 'list':
    case 'history':
      return { command: `flow.${sub}`, args: compact({ ...common }) };
    case 'show':
    case 'validate':
    case 'delete': {
      if (!p[0]) throw new CliUsageError(`af flow ${sub} requires an id`, `Example: af flow ${sub} my-flow`);
      return { command: `flow.${sub}`, args: compact({ ...common, id: p[0] }) };
    }
    case 'save': {
      if (!p[0]) throw new CliUsageError('af flow save requires a directory containing manifest.json + flow.yaml', 'Example: af flow save ./examples/flows/demo');
      return { command: 'flow.save', args: compact({ ...common, dir: p[0], path: p[0] }) };
    }
    case 'import': {
      if (!p[0]) throw new CliUsageError('af flow import requires a .flowpack file', 'Example: af flow import ./demo.flowpack');
      return { command: 'flow.import', args: compact({ ...common, file: p[0], path: p[0] }) };
    }
    case 'export': {
      if (!p[0]) throw new CliUsageError('af flow export requires an id', 'Example: af flow export my-flow -o my-flow.flowpack');
      return { command: 'flow.export', args: compact({ ...common, id: p[0] }) };
    }
    case 'new': {
      const fromTrace = flagString(flags, 'from-trace');
      return {
        command: 'flow.new',
        args: compact({
          ...common,
          fromTrace,
          fromTraceId: fromTrace,
          id: flagString(flags, 'id'),
          name: flagString(flags, 'name'),
          traceId: fromTrace,
        }),
      };
    }
    case 'run': {
      if (!p[0]) throw new CliUsageError('af flow run requires an id', 'Example: af flow run my-flow --input count=3');
      const inputs: Record<string, string | number | boolean | null> = {};
      for (const item of flagStrings(flags, 'input') ?? []) {
        const eq = item.indexOf('=');
        if (eq <= 0) throw new CliUsageError(`--input must be key=value, got "${item}"`);
        const key = item.slice(0, eq);
        const value = parseJsonLoose(item.slice(eq + 1));
        inputs[key] = value as string | number | boolean | null;
      }
      const inputJsonRaw = flagString(flags, 'input-json');
      let inputJson: unknown;
      if (inputJsonRaw !== undefined) {
        try {
          inputJson = JSON.parse(inputJsonRaw);
        } catch (err) {
          throw new CliUsageError(`--input-json is not valid JSON: ${(err as Error).message}`);
        }
      }
      return {
        command: 'flow.run',
        args: compact({
          ...common,
          id: p[0],
          ...(Object.keys(inputs).length ? { inputs } : {}),
          ...(inputJson !== undefined ? { inputJson, input: inputJson } : {}),
          dryRun: hasFlag(flags, 'dry-run') ? true : undefined,
        }),
      };
    }
    default:
      return unexpectedSub('flow', sub, ['list', 'show', 'validate', 'save', 'import', 'export', 'delete', 'new', 'run']);
  }
}

/** Optional flow CLI override: `src/cli/flow-cli.ts` exporting `mapFlowCommand(positionals, flags)`. */
async function tryFlowCliOverride(positionals: string[], flags: Flags): Promise<RemoteInvocation | undefined> {
  const spec = ['./flow-cli.js'].join('');
  let mod: Record<string, unknown>;
  try {
    mod = (await import(spec)) as Record<string, unknown>;
  } catch {
    return undefined;
  }
  const fn = mod.mapFlowCommand ?? mod.buildFlowCommand ?? mod.default;
  if (typeof fn !== 'function') return undefined;
  const res = (fn as (p: string[], f: Flags) => unknown)(positionals, flags);
  if (res && typeof res === 'object' && typeof (res as RemoteInvocation).command === 'string') {
    return {
      command: (res as RemoteInvocation).command,
      args: (res as RemoteInvocation).args ?? {},
    };
  }
  return undefined;
}

/**
 * Map parsed CLI args (after global flags were extracted) to a daemon command.
 * `timeoutMs` is the global `--timeout` value, used as the default wait timeout.
 */
export async function mapRemoteCommand(positionals: string[], flags: Flags, timeoutMs?: number): Promise<RemoteInvocation> {
  const group = positionals[0];
  const sub = positionals[1];
  switch (group) {
    case 'ping':
      return { command: 'system.ping', args: {} };

    case 'config': {
      const s = requireSub('config', sub, ['get', 'set']);
      if (s === 'get') return { command: 'config.get', args: {} };
      if (s === 'set') {
        const key = positionals[2];
        const rawValue = positionals[3] ?? flagString(flags, 'value');
        if (!key) {
          throw new CliUsageError('af config set requires a key and value', 'Example: af config set permissions.l2Allowlist \'["steam.exe","steam://*"]\'');
        }
        if (rawValue === undefined) {
          const parsed = parseJsonLoose(key);
          if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
            return { command: 'config.set', args: { patch: parsed } };
          }
          throw new CliUsageError('af config set requires a value', 'Example: af config set defaultTimeoutMs 15000');
        }
        return { command: 'config.set', args: { key, value: parseConfigValue(rawValue) } };
      }
      return unexpectedSub('config', s, ['get', 'set']);
    }

    case 'window': {
      const s = requireSub('window', sub, ['list', 'info', 'activate', 'close', 'maximize', 'minimize', 'restore', 'tree', 'move']);
      if (s === 'list') {
        const args: Record<string, unknown> = {};
        if (hasFlag(flags, 'visible')) args.visibleOnly = true;
        return { command: 'window.list', args };
      }
      const selector = selectorWithPositional(flags, positionals[2]);
      switch (s) {
        case 'info':
          return { command: 'window.info', args: selector };
        case 'activate':
          return { command: 'window.activate', args: selector };
        case 'close':
          return { command: 'window.close', args: compact({ ...selector, ...(hasFlag(flags, 'force') ? { force: true } : {}) }) };
        case 'maximize':
        case 'minimize':
        case 'restore':
          return { command: 'window.show', args: compact({ ...selector, state: s }) };
        case 'move':
          return {
            command: 'window.move',
            args: compact({
              ...selector,
              x: flagRequiredNumber(flags, 'x'),
              y: flagRequiredNumber(flags, 'y'),
              width: flagRequiredNumber(flags, 'width'),
              height: flagRequiredNumber(flags, 'height'),
            }),
          };
        case 'tree':
          return {
            command: 'window.tree',
            args: compact({ ...selector, depth: flagNumber(flags, 'depth'), maxNodes: flagNumber(flags, 'max-nodes') ?? flagNumber(flags, 'maxNodes') }),
          };
        default:
          return unexpectedSub('window', s, []);
      }
    }

    case 'screen': {
      const s = requireSub('screen', sub, ['shot', 'info']);
      if (s === 'info') return { command: 'screen.info', args: {} };
      if (s === 'shot') {
        const rawOutput = flagString(flags, 'output');
        const output = rawOutput && !isAbsolute(rawOutput) ? resolve(rawOutput) : rawOutput;
        return {
          command: 'screen.shot',
          args: compact({
            ...selectorArgs(flags),
            output,
            rect: flagString(flags, 'rect'),
            monitor: flagNumber(flags, 'monitor'),
          }),
        };
      }
      return unexpectedSub('screen', s, ['shot', 'info']);
    }

    case 'image': {
      const s = requireSub('image', sub, ['info', 'color']);
      if (s === 'info') {
        const rawImage = positionals[2] ?? flagString(flags, 'image');
        if (!rawImage) throw new CliUsageError('af image info requires an image path', 'Example: af image info shot.png');
        const image = isAbsolute(rawImage) ? rawImage : resolve(rawImage);
        return { command: 'image.info', args: { image } };
      }
      const colorSub = requireSub('image color', positionals[2], ['sample', 'find']);
      const rawImage = positionals[3] ?? flagString(flags, 'image');
      const image = rawImage && !isAbsolute(rawImage) ? resolve(rawImage) : rawImage;
      if (colorSub === 'sample') {
        if (!image) throw new CliUsageError('af image color sample requires an image path', 'Example: af image color sample shot.png --x 10 --y 20');
        const mode = hasFlag(flags, 'center') ? 'center' : flagString(flags, 'mode');
        return {
          command: 'image.color.sample',
          args: compact({
            image,
            x: flagNumber(flags, 'x'),
            y: flagNumber(flags, 'y'),
            mode,
            rect: flagString(flags, 'rect'),
          }),
        };
      }
      if (colorSub === 'find') {
        if (!image) throw new CliUsageError('af image color find requires an image path', 'Example: af image color find shot.png --color "#ff8800"');
        const color = flagString(flags, 'color') ?? flagString(flags, 'hex');
        if (!color) throw new CliUsageError('af image color find requires --color', 'Example: af image color find shot.png --color "#ff8800" --tolerance 12');
        return {
          command: 'image.color.find',
          args: compact({
            image,
            color,
            tolerance: flagNumber(flags, 'tolerance'),
            occurrence: flagNumber(flags, 'occurrence'),
            rect: flagString(flags, 'rect'),
            origin: flagString(flags, 'origin'),
          }),
        };
      }
      return unexpectedSub('image color', colorSub, ['sample', 'find']);
    }

    case 'ocr': {
      const s = requireSub('ocr', sub, ['read', 'find']);
      const captureArgs = {
        ...selectorArgs(flags),
        rect: flagString(flags, 'rect'),
        monitor: flagNumber(flags, 'monitor'),
        output: flagString(flags, 'output'),
      };
      if (s === 'read') {
        const rawImage = flagString(flags, 'image') ?? (positionals[2] && !positionals[2].startsWith('-') ? positionals[2] : undefined);
        const image = rawImage && !isAbsolute(rawImage) ? resolve(rawImage) : rawImage;
        return {
          command: 'ocr.read',
          args: compact({ ...captureArgs, image, lang: flagString(flags, 'lang') }),
        };
      }
      if (s === 'find') {
        const text = flagString(flags, 'text') ?? positionals[2];
        if (!text) throw new CliUsageError('af ocr find requires text', 'Example: af ocr find shot.png --text "开始"');
        const rawImage = flagString(flags, 'image');
        const image = rawImage && !isAbsolute(rawImage) ? resolve(rawImage) : rawImage;
        return {
          command: 'ocr.find',
          args: compact({
            ...captureArgs,
            image,
            text,
            lang: flagString(flags, 'lang'),
            regex: hasFlag(flags, 'regex') ? true : undefined,
            caseSensitive: hasFlag(flags, 'case-sensitive') ? true : undefined,
            occurrence: flagNumber(flags, 'occurrence'),
            origin: flagString(flags, 'origin'),
          }),
        };
      }
      return unexpectedSub('ocr', s, ['read', 'find']);
    }

    case 'cursor': {
      const s = requireSub('cursor', sub, ['position']);
      if (s === 'position') return { command: 'cursor.position', args: {} };
      return unexpectedSub('cursor', s, ['position']);
    }

    case 'process': {
      const s = requireSub('process', sub, ['list', 'start', 'kill']);
      if (s === 'list') return { command: 'process.list', args: compact({ name: flagString(flags, 'name') }) };
      if (s === 'start') {
        const target = positionals[2];
        if (!target) {
          throw new CliUsageError('af process start requires a path or URI', 'Example: af process start notepad.exe  or  af process start "steam://rungameid/1483870"');
        }
        const extra = positionals.slice(3);
        const argsFlag = flagStrings(flags, 'args');
        return {
          command: 'process.start',
          args: compact({
            path: target,
            args: argsFlag && argsFlag.length ? argsFlag : extra.length ? extra : undefined,
            cwd: flagString(flags, 'cwd'),
            shell: hasFlag(flags, 'shell') ? true : undefined,
          }),
        };
      }
      if (s === 'kill') {
        return {
          command: 'process.kill',
          args: compact({ pid: flagNumber(flags, 'pid'), name: flagString(flags, 'name') }),
        };
      }
      return unexpectedSub('process', s, ['list', 'start', 'kill']);
    }

    case 'click': {
      return {
        command: 'input.click',
        args: compact({
          ...selectorArgs(flags),
          x: flagRequiredNumber(flags, 'x'),
          y: flagRequiredNumber(flags, 'y'),
          button: flagString(flags, 'button'),
          double: hasFlag(flags, 'double') ? true : undefined,
          mods: parseMods(flagString(flags, 'mods')),
        }),
      };
    }

    case 'move': {
      return {
        command: 'input.move',
        args: compact({
          x: flagRequiredNumber(flags, 'x'),
          y: flagRequiredNumber(flags, 'y'),
          durationMs: flagNumber(flags, 'duration') ?? flagNumber(flags, 'duration-ms'),
        }),
      };
    }

    case 'drag': {
      return {
        command: 'input.drag',
        args: compact({
          from: flagRequired(flags, 'from', 'x,y'),
          to: flagRequired(flags, 'to', 'x,y'),
          durationMs: flagNumber(flags, 'duration') ?? flagNumber(flags, 'duration-ms'),
          steps: flagNumber(flags, 'steps'),
          button: flagString(flags, 'button'),
          mods: parseMods(flagString(flags, 'mods')),
        }),
      };
    }

    case 'key': {
      const keys = positionals.slice(1);
      if (keys.length === 0) {
        throw new CliUsageError('af key requires a key or chord', 'Example: af key ctrl+s');
      }
      return {
        command: 'input.key',
        args: compact({
          ...selectorArgs(flags),
          keys: keys.length === 1 ? keys[0] : keys,
        }),
      };
    }

    case 'type': {
      const text = flagString(flags, 'text') ?? (positionals.length > 1 ? positionals.slice(1).join(' ') : undefined);
      if (text === undefined) {
        throw new CliUsageError('af type requires text', 'Example: af type "hello world"  or  af type --text "hello world"');
      }
      return {
        command: 'input.type',
        args: compact({
          ...selectorArgs(flags),
          text,
          delayMs: flagNumber(flags, 'delay') ?? flagNumber(flags, 'delay-ms'),
        }),
      };
    }

    case 'set-text': {
      const text = flagString(flags, 'text') ?? (positionals.length > 1 ? positionals.slice(1).join(' ') : undefined);
      if (text === undefined) {
        throw new CliUsageError('af set-text requires --text <text>', 'Example: af set-text --text "hello" --hwnd 12345');
      }
      return {
        command: 'input.settext',
        args: compact({
          ...selectorArgs(flags),
          text,
          controlId: flagNumber(flags, 'control-id') ?? flagNumber(flags, 'controlId'),
          class: flagString(flags, 'class'),
          controlText: flagString(flags, 'control-text'),
        }),
      };
    }

    case 'clipboard': {
      const s = requireSub('clipboard', sub, ['get', 'set']);
      if (s === 'get') return { command: 'clipboard.get', args: {} };
      if (s === 'set') {
        const text = flagString(flags, 'text') ?? (positionals.length > 2 ? positionals.slice(2).join(' ') : undefined);
        if (text === undefined) {
          throw new CliUsageError('af clipboard set requires text', 'Example: af clipboard set "hello"');
        }
        return { command: 'clipboard.set', args: { text } };
      }
      return unexpectedSub('clipboard', s, ['get', 'set']);
    }

    case 'wait': {
      if (sub !== 'for') {
        throw new CliUsageError(`Unknown "wait" form "${sub ?? ''}"`, 'Usage: af wait for <window|process|process-exit|file> ...');
      }
      const kind = positionals[2];
      if (!kind) {
        throw new CliUsageError('af wait for requires a kind', 'Kinds: window | process | process-exit | file');
      }
      return {
        command: 'wait.for',
        args: compact({
          ...selectorArgs(flags),
          for: kind,
          name: flagString(flags, 'name'),
          pid: flagNumber(flags, 'pid'),
          path: flagString(flags, 'path'),
          timeoutMs: flagNumber(flags, 'timeout') ?? timeoutMs,
          intervalMs: flagNumber(flags, 'interval') ?? flagNumber(flags, 'interval-ms'),
        }),
      };
    }

    case 'observe': {
      const detectDesc = flagString(flags, 'detect-desc');
      return {
        command: 'observe',
        args: compact({
          ...selectorArgs(flags),
          withTree: hasFlag(flags, 'with-tree') ? true : undefined,
          withScreenshot: hasFlag(flags, 'screenshot') || hasFlag(flags, 'with-screenshot') || hasFlag(flags, 'screen') ? true : undefined,
          withUia: hasFlag(flags, 'with-uia') ? true : undefined,
          withOcr: hasFlag(flags, 'with-ocr') ? true : undefined,
          withDetect: hasFlag(flags, 'with-detect') || detectDesc !== undefined ? true : undefined,
          detectDesc,
          depth: flagNumber(flags, 'depth'),
          maxNodes: flagNumber(flags, 'max-nodes') ?? flagNumber(flags, 'maxNodes'),
          output: flagString(flags, 'output'),
        }),
      };
    }

    case 'trace': {
      const s = requireSub('trace', sub, ['list', 'show', 'export']);
      if (s === 'list') {
        return { command: 'trace.list', args: compact({ limit: flagNumber(flags, 'limit') }) };
      }
      const traceId = positionals[2];
      if (!traceId) {
        throw new CliUsageError(`af trace ${s} requires a traceId`, `Example: af trace ${s} <traceId>`);
      }
      if (s === 'show') return { command: 'trace.show', args: { traceId } };
      if (s === 'export') return { command: 'trace.export', args: compact({ traceId, output: flagString(flags, 'output') }) };
      return unexpectedSub('trace', s, ['list', 'show', 'export']);
    }

    case 'flow': {
      const override = await tryFlowCliOverride(positionals, flags);
      return override ?? mapFlowCommand(positionals, flags);
    }

    case 'ocr': {
      const s = requireSub('ocr', sub, ['read']);
      if (s === 'read') return { command: 'ocr.read', args: selectorWithPositional(flags, positionals[2]) };
      return unexpectedSub('ocr', s, ['read']);
    }

    case 'detect': {
      const s = requireSub('detect', sub, ['all', 'desc']);
      const desc = positionals[2];
      return {
        command: s === 'all' ? 'detect.all' : 'detect.desc',
        args: compact({ ...selectorWithPositional(flags, undefined), ...(desc !== undefined ? { text: desc } : {}) }),
      };
    }

    case 'template': {
      const s = requireSub('template', sub, ['list', 'capture', 'match', 'import']);
      return {
        command: `template.${s}`,
        args: compact({
          ...selectorArgs(flags),
          positionals: positionals.slice(2),
          ...camelFlags(flags),
        }),
      };
    }

    default:
      throw new CliUsageError(`Unknown command: ${group}`, 'Run `af help` to list commands.');
  }
}
