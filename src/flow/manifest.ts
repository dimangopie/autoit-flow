/**
 * Flow pack schemas (zod) + validation helpers.
 *
 * Pack layout: <flowsDir>/<id>/manifest.json + flow.yaml (+ optional templates/ + README.md).
 * All validation functions are pure (no I/O) apart from the text parsers, so they can be
 * reused by the daemon handlers, the flow engine and unit tests.
 */
import { parse as parseYaml } from 'yaml';
import { z } from 'zod';
import type { FlowSummary } from '../shared/types.js';

export const FLOW_ID_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/;
export const STEP_ID_RE = /^[A-Za-z0-9][A-Za-z0-9_-]*$/;
export const INPUT_NAME_RE = /^[A-Za-z_][A-Za-z0-9_-]*$/;
export const SAVE_NAME_RE = /^[A-Za-z0-9_$-]+$/;
/** Dot path into a step result / saved value, e.g. "path" or "window.hwnd" or "items.0.id". */
export const FIELD_PATH_RE = /^[A-Za-z0-9_$-]+(?:\.[A-Za-z0-9_$-]+)*$/;
/** The special action that invokes another stored flow. */
export const FLOW_CALL_ACTION = 'flow.call';

/** Windows reserved device names (case-insensitive, with or without extension). */
const WINDOWS_RESERVED_RE = /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$/i;

/** True for safe flow ids: 1-80 chars of letters/digits/._-, starting alphanumeric, no "..". */
export function isValidFlowId(id: unknown): id is string {
  return (
    typeof id === 'string' &&
    FLOW_ID_RE.test(id) &&
    !id.includes('..') &&
    !id.endsWith('.') &&
    !WINDOWS_RESERVED_RE.test(id)
  );
}

export const INPUT_TYPES = ['string', 'number', 'boolean', 'json', 'path'] as const;
export type FlowInputType = (typeof INPUT_TYPES)[number];

export interface FlowIssue {
  /** Where the problem is, e.g. "manifest.id", "flow.steps[2].action", "flow.yaml". */
  path: string;
  message: string;
}

const flowIdSchema = z
  .string()
  .regex(
    FLOW_ID_RE,
    'Flow id must be 1-80 characters of letters, digits, ".", "_" or "-" and start with a letter or digit',
  )
  .refine((v) => !v.includes('..'), 'Flow id must not contain ".."')
  .refine((v) => !v.endsWith('.'), 'Flow id must not end with "."')
  .refine((v) => !WINDOWS_RESERVED_RE.test(v), 'Flow id must not be a reserved Windows device name');

const inputSchema = z.strictObject({
  name: z.string().min(1),
  type: z.enum(INPUT_TYPES).default('string'),
  required: z.boolean().optional(),
  default: z.unknown().optional(),
  description: z.string().optional(),
});

const outputSchema = z.strictObject({
  name: z.string().min(1),
  type: z.string().optional(),
  /** Optional output template (PLAN example style); used when flow.yaml has no top-level outputs. */
  value: z.unknown().optional(),
  description: z.string().optional(),
});

export const manifestSchema = z.looseObject({
  schemaVersion: z.literal(1),
  id: flowIdSchema,
  name: z.string().min(1),
  version: z.string().min(1),
  status: z.enum(['draft', 'active']),
  description: z.string().optional(),
  inputs: z.array(inputSchema).default([]),
  outputs: z.array(outputSchema).default([]),
  permissions: z.array(z.unknown()).optional(),
  tags: z.array(z.string()).default([]),
});

export type FlowManifest = z.infer<typeof manifestSchema>;
export type FlowInputDef = FlowManifest['inputs'][number];
export type FlowOutputDef = FlowManifest['outputs'][number];

export const retrySchema = z.strictObject({
  attempts: z.number().int().min(1).max(100),
  delayMs: z.number().int().min(0).max(600000).default(0),
});

export const stepSchema = z.strictObject({
  id: z.string().min(1),
  action: z.string().min(1),
  with: z.record(z.string(), z.unknown()).default({}),
  save: z.record(z.string(), z.string().min(1)).optional(),
  when: z.union([z.boolean(), z.string(), z.number()]).optional(),
  retry: retrySchema.optional(),
  onError: z.enum(['fail', 'continue']).optional(),
  expect: z.unknown().optional(),
});

export const flowSchema = z.strictObject({
  steps: z.array(stepSchema).min(1),
  outputs: z.record(z.string(), z.unknown()).optional(),
});

export type FlowStep = z.infer<typeof stepSchema>;
export type FlowDocument = z.infer<typeof flowSchema>;

export interface FlowPackContent {
  manifest: FlowManifest;
  flow: FlowDocument;
}

export interface FlowValidation {
  valid: boolean;
  errors: FlowIssue[];
  warnings: FlowIssue[];
}

export interface ParsedManifest extends FlowValidation {
  manifest?: FlowManifest;
}

export interface ParsedFlow extends FlowValidation {
  flow?: FlowDocument;
}

function formatPath(base: string, parts: readonly PropertyKey[]): string {
  let out = base;
  for (const part of parts) {
    if (typeof part === 'number') out += `[${part}]`;
    else if (typeof part === 'symbol') out += `.${part.description ?? String(part)}`;
    else out += out ? `.${part}` : part;
  }
  return out;
}

function collectZodIssues(base: string, err: z.ZodError, errors: FlowIssue[]): void {
  for (const issue of err.issues) {
    const path = formatPath(base, issue.path);
    let message = issue.message;
    if (issue.code === 'unrecognized_keys') {
      const keys = (issue as unknown as { keys?: string[] }).keys;
      if (keys && keys.length) message = `Unrecognized key${keys.length > 1 ? 's' : ''}: ${keys.join(', ')}`;
    }
    errors.push({ path, message });
  }
}

const VALUE_KIND = (v: unknown): string => {
  if (v === null) return 'null';
  if (Array.isArray(v)) return 'array';
  if (typeof v === 'boolean') return 'boolean';
  if (typeof v === 'number') return 'number';
  if (typeof v === 'string') return 'string';
  if (typeof v === 'object') return 'object';
  return typeof v;
};

/** Returns true when `value` is acceptable for the declared manifest input type. */
export function inputValueMatchesType(value: unknown, type: FlowInputType): boolean {
  switch (type) {
    case 'string':
    case 'path':
      return typeof value === 'string';
    case 'number':
      return typeof value === 'number' && Number.isFinite(value);
    case 'boolean':
      return typeof value === 'boolean';
    case 'json':
      return true;
    default:
      return true;
  }
}

/** Parse + schema-validate manifest.json text (does not run cross-field semantic checks). */
export function parseManifestText(text: string): ParsedManifest {
  const errors: FlowIssue[] = [];
  const warnings: FlowIssue[] = [];
  let raw: unknown;
  try {
    raw = JSON.parse(text.replace(/^\uFEFF/, ''));
  } catch (err) {
    errors.push({ path: 'manifest.json', message: `Invalid JSON: ${(err as Error).message}` });
    return { valid: false, errors, warnings };
  }
  const parsed = manifestSchema.safeParse(raw);
  if (!parsed.success) {
    collectZodIssues('manifest', parsed.error, errors);
    return { valid: false, errors, warnings };
  }
  return { valid: errors.length === 0, errors, warnings, manifest: parsed.data };
}

/** Parse + schema-validate flow.yaml text (does not run cross-field semantic checks). */
export function parseFlowText(text: string): ParsedFlow {
  const errors: FlowIssue[] = [];
  const warnings: FlowIssue[] = [];
  let raw: unknown;
  try {
    raw = parseYaml(text.replace(/^\uFEFF/, ''));
  } catch (err) {
    errors.push({ path: 'flow.yaml', message: `Invalid YAML: ${(err as Error).message}` });
    return { valid: false, errors, warnings };
  }
  if (raw === null || raw === undefined) {
    errors.push({ path: 'flow.yaml', message: 'flow.yaml is empty; expected a mapping with a "steps" list' });
    return { valid: false, errors, warnings };
  }
  if (typeof raw !== 'object' || Array.isArray(raw)) {
    errors.push({
      path: 'flow.yaml',
      message: `flow.yaml must be a mapping with a "steps" list, got ${VALUE_KIND(raw)}`,
    });
    return { valid: false, errors, warnings };
  }
  const parsed = flowSchema.safeParse(raw);
  if (!parsed.success) {
    collectZodIssues('flow', parsed.error, errors);
    return { valid: false, errors, warnings };
  }
  return { valid: errors.length === 0, errors, warnings, flow: parsed.data };
}

/**
 * Cross-field validation that zod cannot express: unique step ids, known actions,
 * save mappings, manifest input/output names, defaults and template-friendly ids.
 * Returns the accumulated issues (does not throw).
 */
export function checkSemantics(
  manifest: FlowManifest,
  flow: FlowDocument,
  actions: readonly string[],
): { errors: FlowIssue[]; warnings: FlowIssue[] } {
  const errors: FlowIssue[] = [];
  const warnings: FlowIssue[] = [];
  const known = new Set<string>([...actions, FLOW_CALL_ACTION]);

  // Manifest inputs.
  const inputNames = new Set<string>();
  manifest.inputs.forEach((input, i) => {
    const p = `manifest.inputs[${i}]`;
    if (!INPUT_NAME_RE.test(input.name)) {
      errors.push({
        path: `${p}.name`,
        message: `Input name "${input.name}" must start with a letter or "_" and use only letters, digits, "_" or "-" (no dots)`,
      });
    }
    if (inputNames.has(input.name)) errors.push({ path: `${p}.name`, message: `Duplicate input name "${input.name}"` });
    inputNames.add(input.name);
    if (input.default !== undefined && !inputValueMatchesType(input.default, input.type)) {
      errors.push({
        path: `${p}.default`,
        message: `Default value for input "${input.name}" must be a ${input.type} (got ${VALUE_KIND(input.default)})`,
      });
    }
  });

  // Manifest outputs (declaration names must be unique).
  const outputNames = new Set<string>();
  manifest.outputs.forEach((output, i) => {
    if (outputNames.has(output.name)) {
      errors.push({ path: `manifest.outputs[${i}].name`, message: `Duplicate output name "${output.name}"` });
    }
    outputNames.add(output.name);
  });

  // Steps.
  const stepIds = new Map<string, number>();
  flow.steps.forEach((step, i) => {
    const sp = `flow.steps[${i}]`;
    const first = stepIds.get(step.id);
    if (first !== undefined) {
      errors.push({ path: `${sp}.id`, message: `Duplicate step id "${step.id}" (also used by flow.steps[${first}])` });
    } else {
      stepIds.set(step.id, i);
    }
    if (!STEP_ID_RE.test(step.id)) {
      errors.push({
        path: `${sp}.id`,
        message: `Step id "${step.id}" must start with a letter or digit and use only letters, digits, "_" or "-" (no dots or spaces)`,
      });
    }
    if (!known.has(step.action)) {
      errors.push({
        path: `${sp}.action`,
        message: `Unknown action "${step.action}". Actions must be daemon command names such as window.list, screen.shot, observe or flow.call (see \`af schema --json\`)`,
      });
    }
    if (step.action === FLOW_CALL_ACTION) {
      const w = step.with;
      if (!('flowId' in w) && !('flow' in w) && !('id' in w)) {
        errors.push({
          path: `${sp}.with`,
          message: 'flow.call steps require a target: with.flowId (or with.flow / with.id)',
        });
      }
    }
    if (step.save) {
      for (const [name, ref] of Object.entries(step.save)) {
        if (!SAVE_NAME_RE.test(name)) {
          errors.push({
            path: `${sp}.save`,
            message: `Save name "${name}" must use only letters, digits, "_", "$" or "-" (no dots)`,
          });
        }
        if (!FIELD_PATH_RE.test(ref)) {
          errors.push({
            path: `${sp}.save.${name}`,
            message: `Save path "${ref}" must be a dotted field path such as "path" or "window.hwnd"`,
          });
        }
      }
    }
    if (step.expect !== undefined && !(typeof step.expect === 'object' && step.expect !== null && !Array.isArray(step.expect))) {
      errors.push({ path: `${sp}.expect`, message: `expect must be a mapping of field name to expected value (got ${VALUE_KIND(step.expect)})` });
    }
  });

  // Top-level outputs keys.
  if (flow.outputs) {
    for (const key of Object.keys(flow.outputs)) {
      if (!SAVE_NAME_RE.test(key)) {
        errors.push({
          path: `flow.outputs`,
          message: `Output name "${key}" must use only letters, digits, "_", "$" or "-"`,
        });
      }
    }
  }

  // Warnings: declared inputs that are never referenced; draft status.
  const flowText = JSON.stringify({ flow, manifestOutputs: flow.outputs ? undefined : manifest.outputs });
  for (const input of manifest.inputs) {
    if (!flowText.includes(`inputs.${input.name}`)) {
      warnings.push({
        path: `manifest.inputs`,
        message: `Input "${input.name}" is declared in the manifest but never referenced in flow.yaml or output templates`,
      });
    }
  }
  if (flow.steps.some((s) => s.onError === 'continue')) {
    warnings.push({
      path: 'flow.steps',
      message: 'One or more steps use onError: "continue"; the flow still succeeds when those steps fail and outputs may reference their error entries',
    });
  }
  return { errors, warnings };
}

/** Full validation of already-parsed manifest + flow. */
export function validateParsedPack(
  manifest: FlowManifest,
  flow: FlowDocument,
  actions: readonly string[],
): FlowValidation {
  const sem = checkSemantics(manifest, flow, actions);
  const errors = [...sem.errors];
  if (manifest.status === 'draft') {
    sem.warnings.unshift({ path: 'manifest.status', message: 'Flow status is "draft"; it can still be run with flow.run' });
  }
  return { valid: errors.length === 0, errors, warnings: sem.warnings };
}

/**
 * Parse + fully validate a pack from raw text. The manifest id is checked against `expectedId`
 * (the directory / requested id) when provided.
 */
export function validatePackTexts(
  manifestText: string | undefined,
  flowText: string | undefined,
  actions: readonly string[],
  opts: { expectedId?: string } = {},
): FlowValidation & { manifest?: FlowManifest; flow?: FlowDocument } {
  const errors: FlowIssue[] = [];
  const warnings: FlowIssue[] = [];
  let manifest: FlowManifest | undefined;
  let flow: FlowDocument | undefined;
  if (manifestText === undefined) {
    errors.push({ path: 'manifest.json', message: 'Missing manifest.json' });
  } else {
    const pm = parseManifestText(manifestText);
    errors.push(...pm.errors);
    warnings.push(...pm.warnings);
    manifest = pm.manifest;
  }
  if (flowText === undefined) {
    errors.push({ path: 'flow.yaml', message: 'Missing flow.yaml' });
  } else {
    const pf = parseFlowText(flowText);
    errors.push(...pf.errors);
    warnings.push(...pf.warnings);
    flow = pf.flow;
  }
  if (manifest && opts.expectedId !== undefined && manifest.id !== opts.expectedId) {
    errors.push({
      path: 'manifest.id',
      message: `manifest.json declares id "${manifest.id}" but the flow is stored/requested as "${opts.expectedId}"`,
    });
  }
  if (manifest && flow) {
    const full = validateParsedPack(manifest, flow, actions);
    errors.push(...full.errors);
    warnings.push(...full.warnings);
  }
  return { valid: errors.length === 0, errors, warnings, ...(manifest ? { manifest } : {}), ...(flow ? { flow } : {}) };
}

export function summarizeManifest(manifest: FlowManifest): FlowSummary {
  return {
    id: manifest.id,
    name: manifest.name,
    version: manifest.version,
    status: manifest.status,
    ...(manifest.description !== undefined ? { description: manifest.description } : {}),
    ...(manifest.tags.length ? { tags: manifest.tags } : {}),
  };
}

/** Turn an arbitrary YAML value (e.g. flow.yaml outputs) into a plain object or throw FLOW_INVALID. */
export function asRecord(value: unknown, what: string): Record<string, unknown> {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) {
    throw new Error(`${what} must be a mapping`);
  }
  return value as Record<string, unknown>;
}
