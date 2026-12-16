/**
 * Flow input normalization: required/default handling, unknown keys and type coercion
 * (string values arriving from `--input k=v` or `--input-json` are coerced to the manifest
 * type when they are unambiguous).
 */
import { AfError } from '../shared/errors.js';
import { inputValueMatchesType, type FlowInputDef, type FlowManifest, type FlowInputType } from './manifest.js';
import { containsTemplate } from './templates.js';

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

function describeValue(value: unknown): string {
  if (typeof value === 'string') return `string ${JSON.stringify(value.length > 60 ? `${value.slice(0, 57)}...` : value)}`;
  if (value === null) return 'null';
  if (Array.isArray(value)) return 'array';
  return typeof value;
}

export interface ResolveFlowInputsResult {
  inputs: Record<string, unknown>;
  warnings: string[];
}

/** Coerce one raw input value to the declared type. Throws AfError('FLOW_INVALID'). */
export function coerceInputValue(def: FlowInputDef, value: unknown, flowId: string): unknown {
  const type: FlowInputType = def.type ?? 'string';
  const fail = (expected: string): never => {
    throw new AfError('FLOW_INVALID', `Invalid value for input "${def.name}" of flow "${flowId}": expected ${expected}, got ${describeValue(value)}`, {
      details: { flowId, input: def.name, expected: type, received: describeValue(value) },
    });
  };
  switch (type) {
    case 'string':
    case 'path': {
      if (typeof value === 'string') return value;
      return fail('a string');
    }
    case 'number': {
      if (typeof value === 'number' && Number.isFinite(value)) return value;
      if (typeof value === 'string' && value.trim() !== '' && Number.isFinite(Number(value))) return Number(value);
      return fail('a number');
    }
    case 'boolean': {
      if (typeof value === 'boolean') return value;
      if (typeof value === 'string') {
        const v = value.trim().toLowerCase();
        if (v === 'true' || v === '1') return true;
        if (v === 'false' || v === '0') return false;
      }
      return fail('a boolean (true/false)');
    }
    case 'json': {
      if (typeof value === 'string') {
        try {
          return JSON.parse(value.replace(/^\uFEFF/, ''));
        } catch {
          return fail('valid JSON (or pass a JSON value via --input-json)');
        }
      }
      return value;
    }
    default:
      return value;
  }
}

/** Coerce + fill defaults for a flow's declared inputs. Throws FLOW_INVALID on problems. */
export function resolveFlowInputs(
  manifest: FlowManifest,
  raw: Record<string, unknown>,
  opts: { flowId?: string } = {},
): ResolveFlowInputsResult {
  const flowId = opts.flowId ?? manifest.id;
  const warnings: string[] = [];
  const defs = manifest.inputs;
  const declared = new Map(defs.map((d) => [d.name, d]));

  if (!isPlainObject(raw)) {
    throw new AfError('FLOW_INVALID', `Inputs for flow "${flowId}" must be an object of name → value`, {
      details: { flowId },
    });
  }

  const unknown = Object.keys(raw).filter((k) => !declared.has(k));
  if (unknown.length > 0) {
    const names = defs.map((d) => d.name);
    throw new AfError(
      'FLOW_INVALID',
      `Flow "${flowId}" received unknown input${unknown.length > 1 ? 's' : ''}: ${unknown.join(', ')}`,
      {
        hint: names.length
          ? `Declared inputs: ${names.join(', ')}.`
          : 'This flow declares no inputs; pass none.',
        details: { flowId, unknown, declared: names },
      },
    );
  }

  const missing = defs
    .filter((d) => d.required === true && d.default === undefined && !Object.prototype.hasOwnProperty.call(raw, d.name))
    .map((d) => d.name);
  if (missing.length > 0) {
    throw new AfError(
      'FLOW_INVALID',
      `Flow "${flowId}" is missing required input${missing.length > 1 ? 's' : ''}: ${missing.join(', ')}`,
      { hint: 'Pass values with --input name=value or --input-json \'{"name": ...}\'.', details: { flowId, missing } },
    );
  }

  const inputs: Record<string, unknown> = {};
  for (const def of defs) {
    const has = Object.prototype.hasOwnProperty.call(raw, def.name) && raw[def.name] !== undefined;
    if (!has) {
      if (def.default !== undefined) inputs[def.name] = def.default;
      continue;
    }
    inputs[def.name] = coerceInputValue(def, raw[def.name], flowId);
  }
  return { inputs, warnings };
}

/**
 * Validate inputs for a `flow.call` target during dry-run: names, required inputs and type
 * compatibility for concrete values (template placeholders are accepted as-is).
 */
export function checkCallInputs(
  manifest: FlowManifest,
  raw: Record<string, unknown>,
  where: { flowId: string; stepId: string },
): void {
  const defs = manifest.inputs;
  const declared = new Map(defs.map((d) => [d.name, d]));
  const unknown = Object.keys(raw).filter((k) => !declared.has(k));
  if (unknown.length > 0) {
    const names = defs.map((d) => d.name);
    throw new AfError(
      'FLOW_INVALID',
      `Step "${where.stepId}" calls flow "${manifest.id}" with unknown input${unknown.length > 1 ? 's' : ''}: ${unknown.join(', ')}`,
      { details: { flowId: where.flowId, stepId: where.stepId, targetFlowId: manifest.id, unknown, declared: names } },
    );
  }
  for (const def of defs) {
    const value = raw[def.name];
    if (value === undefined) {
      if (def.required === true && def.default === undefined) {
        throw new AfError(
          'FLOW_INVALID',
          `Step "${where.stepId}" calls flow "${manifest.id}" but is missing required input "${def.name}"`,
          { details: { flowId: where.flowId, stepId: where.stepId, targetFlowId: manifest.id, missing: [def.name] } },
        );
      }
      continue;
    }
    if (containsTemplate(value)) continue; // cannot know the value until run time
    const type: FlowInputType = def.type ?? 'string';
    // Allow the same coercions as resolveFlowInputs (string "3" for number etc.).
    let candidate: unknown = value;
    if (type === 'number' && typeof value === 'string' && value.trim() !== '' && Number.isFinite(Number(value))) candidate = Number(value);
    else if (type === 'boolean' && typeof value === 'string' && ['true', 'false', '1', '0'].includes(value.trim().toLowerCase())) {
      candidate = ['true', '1'].includes(value.trim().toLowerCase());
    } else if (type === 'json' && typeof value === 'string') {
      try {
        candidate = JSON.parse(value);
      } catch {
        candidate = undefined;
      }
    }
    if (!inputValueMatchesType(candidate, type)) {
      throw new AfError(
        'FLOW_INVALID',
        `Step "${where.stepId}" passes ${describeValue(value)} for input "${def.name}" of flow "${manifest.id}", which expects ${type}`,
        { details: { flowId: where.flowId, stepId: where.stepId, targetFlowId: manifest.id, input: def.name, expected: type } },
      );
    }
  }
}
