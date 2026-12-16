/**
 * Flow command registration. Core's dynamic loader (src/daemon/handlers/index.ts) imports this
 * module and calls `registerFlowCommands(registry)`; alternate export names are also provided
 * because the loader tries `registerFlowCommands ?? registerFlow ?? default`.
 *
 * Commands: flow.list, flow.show, flow.validate, flow.save, flow.import, flow.export,
 *           flow.delete, flow.run, flow.new, and the internal flow.call action.
 */
import { existsSync, readFileSync, statSync } from 'node:fs';
import { join, resolve } from 'node:path';
import type { RequestContext } from '../daemon/context.js';
import type { CommandRegistry, CommandHandler } from '../daemon/registry.js';
import { AfError } from '../shared/errors.js';
import { dryRunFlow, executeFlow } from './engine.js';
import { generateFlowFromTrace } from './from-trace.js';
import { isValidFlowId, summarizeManifest, validatePackTexts, type FlowIssue } from './manifest.js';
import { readFlowpack } from './pack.js';
import {
  deleteStoredFlow,
  exportStoredFlow,
  importFlowpackFile,
  listStoredFlows,
  loadStoredFlow,
  readStoredFlow,
  saveStoredFlowFromDir,
  storedFlowExists,
} from './store.js';

function asString(v: unknown): string | undefined {
  return typeof v === 'string' && v.length > 0 ? v : undefined;
}

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

function requireId(args: Record<string, unknown>, what: string): string {
  const id = asString(args.id) ?? asString(args.flowId);
  if (id === undefined) {
    throw new AfError('USAGE_ERROR', `Missing ${what} id`, {
      hint: `Usage: af flow ${what} <id>`,
    });
  }
  return id;
}

function usableActions(registry: CommandRegistry): string[] {
  return registry.names();
}

function flowDirValidation(dirArg: string, actions: readonly string[]) {
  const dir = resolve(dirArg);
  if (!existsSync(dir)) {
    throw new AfError('FLOW_NOT_FOUND', `Flow directory not found: ${dir}`, { details: { dir } });
  }
  if (!statSync(dir).isDirectory()) {
    throw new AfError('FLOW_INVALID', `Not a directory: ${dir}`, {
      hint: 'Pass a flow pack directory (manifest.json + flow.yaml) or a .flowpack file.',
      details: { dir },
    });
  }
  const manifestText = readMaybe(join(dir, 'manifest.json'));
  const flowText = readMaybe(join(dir, 'flow.yaml')) ?? readMaybe(join(dir, 'flow.yml'));
  const validation = validatePackTexts(manifestText, flowText, actions);
  return {
    dir,
    valid: validation.valid,
    errors: validation.errors,
    warnings: validation.warnings,
    ...(validation.manifest ? { flowId: validation.manifest.id, manifest: validation.manifest } : {}),
  };
}

function readMaybe(file: string): string | undefined {
  try {
    if (!existsSync(file)) return undefined;
    return readFileSync(file, 'utf8');
  } catch {
    return undefined;
  }
}

function collectTags(args: Record<string, unknown>): string[] {
  const out: string[] = [];
  const push = (v: unknown) => {
    if (typeof v === 'string') {
      for (const t of v.split(',')) {
        const s = t.trim();
        if (s) out.push(s);
      }
    } else if (Array.isArray(v)) {
      for (const t of v) if (typeof t === 'string' && t.trim()) out.push(t.trim());
    }
  };
  push(args.tag);
  push(args.tags);
  return out;
}

function mergeRunInputs(args: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  const apply = (value: unknown, source: string): void => {
    if (value === undefined || value === null) return;
    let obj: unknown = value;
    if (typeof value === 'string') {
      const text = value.trim();
      if (text === '') return;
      try {
        obj = JSON.parse(text);
      } catch (err) {
        throw new AfError('FLOW_INVALID', `Cannot parse ${source}: ${(err as Error).message}`, {
          hint: '--input-json must be a JSON object, e.g. \'{"name":"Ada","count":2}\'.',
          details: { source },
        });
      }
    }
    if (!isPlainObject(obj)) {
      throw new AfError('FLOW_INVALID', `${source} must be a JSON object of input name → value`, {
        details: { source },
      });
    }
    for (const [k, v] of Object.entries(obj)) out[k] = v;
  };
  apply(args.inputs, '--inputs/--input');
  apply(args.inputJson, '--input-json');
  apply(args.input, '--input-json');
  return out;
}

function duplicateFlowCallHandler(): CommandHandler {
  return async () => {
    throw new AfError('FLOW_INVALID', 'flow.call can only be used as a step action inside a flow', {
      hint: 'Invoke flows with `af flow run <id>`, or use `action: flow.call` in flow.yaml.',
    });
  };
}

function makeHandlers(registry: CommandRegistry): Record<string, CommandHandler> {
  const actions = (): string[] => usableActions(registry);

  const list: CommandHandler = async (args) => {
    const statusRaw = asString(args.status);
    if (statusRaw !== undefined && statusRaw !== 'draft' && statusRaw !== 'active') {
      throw new AfError('USAGE_ERROR', `Invalid --status "${statusRaw}"; expected "draft" or "active"`, {
        details: { status: statusRaw },
      });
    }
    const tags = collectTags(args);
    const flows = listStoredFlows(actions(), {
      ...(statusRaw !== undefined ? { status: statusRaw } : {}),
      ...(tags.length > 0 ? { tags } : {}),
    });
    return { flows, count: flows.length };
  };

  const show: CommandHandler = async (args) => {
    const id = requireId(args, 'show');
    if (!storedFlowExists(id)) {
      throw new AfError('FLOW_NOT_FOUND', `Flow not found: ${id}`, {
        hint: 'Run `af flow list` to see stored flows.',
        details: { id },
      });
    }
    const stored = readStoredFlow(id, actions());
    return {
      flowId: stored.id,
      id: stored.id,
      path: stored.dir,
      ...(stored.manifest ? { summary: summarizeManifest(stored.manifest) } : {}),
      valid: stored.valid,
      errors: stored.errors,
      warnings: stored.warnings,
      manifest: stored.manifest ?? null,
      flow: stored.flow ?? null,
      manifestJson: stored.manifestText ?? null,
      flowYaml: stored.flowText ?? null,
      files: stored.files,
      templates: stored.templates,
      availableActions: actions(),
    };
  };

  const validate: CommandHandler = async (args) => {
    const target = asString(args.path) ?? asString(args.dir) ?? asString(args.file) ?? asString(args.id);
    if (target === undefined) {
      throw new AfError('USAGE_ERROR', 'Missing flow id or path to validate', {
        hint: 'Usage: af flow validate <id | path/to/flowpack | path/to/dir>',
      });
    }
    // An existing stored id wins over path interpretation.
    if (isValidFlowId(target) && storedFlowExists(target)) {
      const stored = readStoredFlow(target, actions());
      return {
        target,
        kind: 'stored' as const,
        flowId: stored.id,
        path: stored.dir,
        valid: stored.valid,
        errors: stored.errors,
        warnings: stored.warnings,
        ...(stored.manifest ? { summary: summarizeManifest(stored.manifest) } : {}),
        files: stored.files,
      };
    }
    const abs = resolve(target);
    if (existsSync(abs) && statSync(abs).isDirectory()) {
      const dirVal = flowDirValidation(abs, actions());
      return {
        target,
        kind: 'directory' as const,
        path: abs,
        valid: dirVal.valid,
        errors: dirVal.errors,
        warnings: dirVal.warnings,
        ...(dirVal.flowId ? { flowId: dirVal.flowId } : {}),
      };
    }
    if (existsSync(abs) && /\.flowpack$/i.test(abs)) {
      const archive = readFlowpack(abs, actions());
      return {
        target,
        kind: 'flowpack' as const,
        path: abs,
        valid: archive.valid,
        errors: archive.errors,
        warnings: archive.warnings,
        ...(archive.id ? { flowId: archive.id } : {}),
        files: archive.files,
      };
    }
    if (existsSync(abs) && statSync(abs).isFile()) {
      const archive = readFlowpack(abs, actions());
      return {
        target,
        kind: 'flowpack' as const,
        path: abs,
        valid: archive.valid,
        errors: archive.errors,
        warnings: archive.warnings,
        ...(archive.id ? { flowId: archive.id } : {}),
        files: archive.files,
      };
    }
    throw new AfError('FLOW_NOT_FOUND', `Flow "${target}" is neither a stored flow nor an existing path`, {
      hint: 'Run `af flow list` for stored flows, or pass a pack directory / .flowpack file path.',
      details: { target },
    });
  };

  const save: CommandHandler = async (args) => {
    const dirArg = asString(args.dir) ?? asString(args.path) ?? asString(args.source);
    if (dirArg === undefined) {
      throw new AfError('USAGE_ERROR', 'Missing flow pack directory', {
        hint: 'Usage: af flow save <dir> [--force]',
      });
    }
    const result = saveStoredFlowFromDir(dirArg, {
      ...(args.force === true ? { force: true } : {}),
      ...(args.draft === true ? { draft: true } : {}),
      actions: actions(),
    });
    return {
      flowId: result.id,
      id: result.id,
      saved: true,
      path: result.path,
      overwritten: result.overwritten,
      files: result.files,
      summary: summarizeManifest(result.manifest),
    };
  };

  const importCmd: CommandHandler = async (args) => {
    const fileArg = asString(args.file) ?? asString(args.path) ?? asString(args.source);
    if (fileArg === undefined) {
      throw new AfError('USAGE_ERROR', 'Missing .flowpack file', {
        hint: 'Usage: af flow import <file.flowpack> [--force]',
      });
    }
    const result = importFlowpackFile(fileArg, {
      ...(args.force === true ? { force: true } : {}),
      actions: actions(),
    });
    return {
      flowId: result.id,
      id: result.id,
      imported: true,
      path: result.path,
      overwritten: result.overwritten,
      files: result.files,
      summary: summarizeManifest(result.manifest),
    };
  };

  const exportCmd: CommandHandler = async (args) => {
    const id = requireId(args, 'export');
    const output = asString(args.output) ?? asString(args.out) ?? asString(args.file);
    const result = exportStoredFlow(id, output, actions());
    return {
      flowId: result.id,
      id: result.id,
      exported: true,
      path: result.path,
      bytes: result.bytes,
      files: result.files,
    };
  };

  const del: CommandHandler = async (args) => {
    const id = requireId(args, 'delete');
    const result = deleteStoredFlow(id);
    return { flowId: result.id, id: result.id, deleted: true, path: result.path };
  };

  const run: CommandHandler = async (args, ctx) => {
    const rawId = asString(args.id) ?? asString(args.flowId) ?? asString(args.flow);
    if (rawId === undefined) {
      throw new AfError('USAGE_ERROR', 'Missing flow id to run', {
        hint: 'Usage: af flow run <id> [--input k=v ...] [--input-json \'{...}\'] [--dry-run]',
      });
    }
    const flowId = rawId;
    const pack = loadStoredFlow(flowId, actions());
    if (!pack.manifest || !pack.flow) {
      throw new AfError('FLOW_INVALID', `Flow "${flowId}" is invalid`, { details: { id: flowId, errors: pack.errors } });
    }
    const rawInputs = mergeRunInputs(args);
    // Imported lazily to keep the handler table lean and avoid a cycle with inputs/engine.
    const { resolveFlowInputs } = await import('./inputs.js');
    const { inputs, warnings } = resolveFlowInputs(pack.manifest, rawInputs, { flowId });
    for (const w of warnings) ctx.warn(w);
    if (args.dryRun === true) {
      return dryRunFlow({ registry, pack: { manifest: pack.manifest, flow: pack.flow }, flowId, inputs });
    }
    return executeFlow({
      registry,
      ctx,
      pack: { manifest: pack.manifest, flow: pack.flow },
      flowId,
      inputs,
    });
  };

  const newCmd: CommandHandler = async (args) => {
    const traceId = asString(args.fromTrace) ?? asString(args.fromTraceId) ?? asString(args.traceId);
    if (traceId === undefined) {
      throw new AfError('USAGE_ERROR', 'Missing trace id', {
        hint: 'Usage: af flow new --from-trace <traceId> [--id <id>] [--name <name>] [--force]',
      });
    }
    const id = asString(args.id);
    const name = asString(args.name);
    const description = asString(args.description);
    const result = generateFlowFromTrace({
      traceId,
      ...(id !== undefined ? { id } : {}),
      ...(name !== undefined ? { name } : {}),
      ...(description !== undefined ? { description } : {}),
      ...(args.force === true ? { force: true } : {}),
    });
    return {
      ...result,
      summary: {
        id: result.flowId,
        name: result.name,
        status: 'draft' as const,
        stepCount: result.stepCount,
        steps: result.steps,
      },
    };
  };

  return {
    'flow.list': list,
    'flow.show': show,
    'flow.validate': validate,
    'flow.save': save,
    'flow.import': importCmd,
    'flow.export': exportCmd,
    'flow.delete': del,
    'flow.run': run,
    'flow.new': newCmd,
    'flow.call': duplicateFlowCallHandler(),
  };
}

const SUMMARIES: Record<string, string> = {
  'flow.list': 'List stored flow packs (optional --status, --tag)',
  'flow.show': 'Show a flow pack: manifest, parsed flow, raw YAML, validation status',
  'flow.validate': 'Validate a flow id, pack directory or .flowpack file',
  'flow.save': 'Validate a flow pack directory and save it to the flow store (--force to overwrite)',
  'flow.import': 'Import a .flowpack archive into the flow store (--force to overwrite)',
  'flow.export': 'Export a stored flow as a .flowpack archive (-o/--output)',
  'flow.delete': 'Delete a stored flow pack',
  'flow.run': 'Run a stored flow (--input/--input-json, --dry-run to plan without executing)',
  'flow.new': 'Create a draft flow pack from a recorded trace (--from-trace)',
  'flow.call': 'Internal action used by flow.yaml to invoke another flow',
};

/**
 * Register flow commands on the daemon registry. Existing registrations are left alone
 * (registerIfAbsent) so core stubs or another extension can take precedence.
 */
export function registerFlowCommands(registry: CommandRegistry): void {
  const handlers = makeHandlers(registry);
  for (const [name, handler] of Object.entries(handlers)) {
    registry.registerIfAbsent(name, SUMMARIES[name] ?? name, handler);
  }
}

export const registerFlow = registerFlowCommands;
export default registerFlowCommands;

export type { FlowIssue };
