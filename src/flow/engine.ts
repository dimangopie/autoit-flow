/**
 * Flow engine: executes steps sequentially in-process via the daemon command registry
 * (same handler code path as POST /api/command, including permission checks) and records
 * a compact step-level trace entry per executed step under the parent flow.run traceId.
 *
 * Step failure semantics:
 *  - default (`onError: "fail"`): stop and throw AfError with details { flowId, failedStep, steps, error }.
 *  - `onError: "continue"`: record the step as ok:false (error payload) and keep going; the flow
 *    still succeeds and `steps.<id>.error` is available to later steps/outputs.
 *  - `retry` repeats transient failures (everything except USAGE_ERROR, NEEDS_APPROVAL,
 *    FLOW_INVALID, FLOW_NOT_FOUND, STOPPED, DAEMON_UNAVAILABLE, CONFIG_ERROR).
 *  - `expect` compares fields of the step result with expected values; a mismatch fails the
 *    step with EXECUTOR_ERROR and details.mismatches (retryable).
 */
import type { RequestContext } from '../daemon/context.js';
import type { CommandRegistry } from '../daemon/registry.js';
import { AfError } from '../shared/errors.js';
import type { ErrorCode, ErrorPayload } from '../shared/types.js';
import { appendTrace, summarizeTraceData, type TraceEntry } from '../store/traces.js';
import { checkCallInputs, resolveFlowInputs } from './inputs.js';
import {
  FLOW_CALL_ACTION,
  isValidFlowId,
  type FlowDocument,
  type FlowManifest,
  type FlowStep,
} from './manifest.js';
import { loadStoredFlow } from './store.js';
import { containsTemplate, getByPath, resolveTemplates, wrapBareRefs, type TemplateContext } from './templates.js';

export const MAX_FLOW_DEPTH = 8;

const NON_RETRYABLE: ReadonlySet<ErrorCode> = new Set<ErrorCode>([
  'USAGE_ERROR',
  'NEEDS_APPROVAL',
  'FLOW_INVALID',
  'FLOW_NOT_FOUND',
  'STOPPED',
  'DAEMON_UNAVAILABLE',
  'CONFIG_ERROR',
]);

export interface FlowPackForRun {
  manifest: FlowManifest;
  flow: FlowDocument;
}

export interface FlowStepResult {
  id: string;
  action: string;
  ok: boolean;
  data?: unknown;
  error?: ErrorPayload;
  /** Present when the step was retried (total attempts, > 1). */
  attempts?: number;
  /** True when `when` evaluated to false and the step was skipped. */
  skipped?: boolean;
  durationMs?: number;
}

export interface FlowRunResult {
  flowId: string;
  ok: true;
  steps: FlowStepResult[];
  outputs?: Record<string, unknown>;
  durationMs: number;
}

export interface DryRunStep {
  id: string;
  action: string;
  with: Record<string, unknown>;
  when?: boolean | string | number;
  /** Evaluated `when` (false => skipped) or "deferred" when it depends on step data. */
  whenResult?: boolean | 'deferred';
  skipped?: boolean;
  save?: Record<string, string>;
  expect?: unknown;
}

export interface DryRunResult {
  flowId: string;
  ok: true;
  dryRun: true;
  inputs: Record<string, unknown>;
  steps: DryRunStep[];
  outputs?: Record<string, unknown>;
  durationMs: number;
}

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

function payloadOf(err: unknown): ErrorPayload {
  if (err instanceof AfError) return err.toPayload();
  if (err instanceof Error) return { code: 'INTERNAL_ERROR', message: err.message };
  return { code: 'INTERNAL_ERROR', message: String(err) };
}

function evaluateWhen(value: unknown): boolean {
  if (typeof value === 'boolean') return value;
  if (typeof value === 'number') return value !== 0;
  if (typeof value === 'string') {
    const v = value.trim().toLowerCase();
    return !(v === '' || v === 'false' || v === '0' || v === 'null' || v === 'undefined' || v === 'no' || v === 'off');
  }
  if (value === null || value === undefined) return false;
  if (Array.isArray(value)) return value.length > 0;
  return true;
}

function fmtValue(v: unknown): string {
  if (v === undefined) return 'undefined';
  try {
    const s = JSON.stringify(v);
    if (s === undefined) return String(v);
    return s.length > 120 ? `${s.slice(0, 117)}...` : s;
  } catch {
    return String(v);
  }
}

function deepEqual(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (typeof a !== typeof b) return false;
  if (a === null || b === null) return false;
  if (Array.isArray(a) || Array.isArray(b)) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
    return a.every((v, i) => deepEqual(v, b[i]));
  }
  if (typeof a === 'object') {
    const ao = a as Record<string, unknown>;
    const bo = b as Record<string, unknown>;
    const ak = Object.keys(ao);
    const bk = Object.keys(bo);
    if (ak.length !== bk.length) return false;
    return ak.every((k) => Object.prototype.hasOwnProperty.call(bo, k) && deepEqual(ao[k], bo[k]));
  }
  return false;
}

function dataToState(data: unknown): Record<string, unknown> {
  if (isPlainObject(data)) return { ...data };
  if (data === undefined) return {};
  return { value: data };
}

interface StepTraceInfo {
  ctx: RequestContext;
  command: string;
  args: unknown;
  ok: boolean;
  elapsedMs: number;
  error?: ErrorPayload;
  data?: unknown;
  flowId: string;
  parentFlowId?: string;
  stepId: string;
  attempts: number;
  auditStart: number;
  warnStart: number;
}

function appendStepTrace(info: StepTraceInfo): void {
  try {
    const audit = info.ctx.audits.slice(info.auditStart);
    const warnings = info.ctx.warnings.slice(info.warnStart);
    const entry = {
      traceId: info.ctx.traceId,
      ts: new Date().toISOString(),
      command: info.command,
      args: summarizeTraceData(info.args),
      ok: info.ok,
      elapsedMs: info.elapsedMs,
      ...(info.error ? { error: info.error } : {}),
      ...(info.data !== undefined ? { data: summarizeTraceData(info.data) } : {}),
      source: 'flow',
      flowId: info.flowId,
      ...(info.parentFlowId !== undefined ? { parentFlowId: info.parentFlowId } : {}),
      stepId: info.stepId,
      ...(info.attempts > 1 ? { attempts: info.attempts } : {}),
      ...(audit.length ? { audit } : {}),
      ...(warnings.length ? { warnings } : {}),
    };
    appendTrace(entry as unknown as TraceEntry);
  } catch {
    // Tracing must never break flow execution.
  }
}

function failFlow(
  flowId: string,
  step: { id: string; action: string },
  payload: ErrorPayload,
  results: FlowStepResult[],
): never {
  throw new AfError(payload.code, `Flow "${flowId}" failed at step "${step.id}" (${step.action}): ${payload.message}`, {
    ...(payload.hint !== undefined ? { hint: payload.hint } : {}),
    details: { flowId, failedStep: step.id, failedAction: step.action, error: payload, steps: results },
  });
}

function applySaves(
  save: Record<string, string>,
  data: unknown,
  state: Record<string, unknown>,
  where: { flowId: string; stepId: string },
): void {
  const resolved = new Map<string, unknown>();
  for (const [name, path] of Object.entries(save)) {
    const hit = getByPath(data, path);
    if (!hit.found) {
      const available = isPlainObject(data) ? Object.keys(data) : [];
      throw new AfError(
        'FLOW_INVALID',
        `save mapping "${name}" for step "${where.stepId}": path "${path}" was not found in the step result`,
        {
          hint: available.length
            ? `Available top-level fields: ${available.join(', ')}.`
            : 'The step returned no fields to save from.',
          details: { flowId: where.flowId, stepId: where.stepId, save: name, path, available },
        },
      );
    }
    resolved.set(name, hit.value);
  }
  for (const [name, value] of resolved) state[name] = value;
}

function checkExpect(
  expect: unknown,
  data: unknown,
  tctx: TemplateContext,
  where: { flowId: string; stepId: string; action: string },
): void {
  if (!isPlainObject(expect)) {
    throw new AfError('FLOW_INVALID', `expect for step "${where.stepId}" must be a mapping of field → expected value`, {
      details: { flowId: where.flowId, stepId: where.stepId },
    });
  }
  const resolved = resolveTemplates(expect, tctx, { path: `steps.${where.stepId}.expect` }) as Record<string, unknown>;
  const mismatches: Array<{ field: string; expected: unknown; actual: unknown }> = [];
  for (const [field, expected] of Object.entries(resolved)) {
    let actual: unknown;
    let found: boolean;
    if (field === 'ok') {
      // `ok` is the step's success flag unless the step data itself has an `ok` field.
      if (isPlainObject(data) && Object.prototype.hasOwnProperty.call(data, 'ok')) {
        actual = data.ok;
        found = true;
      } else {
        actual = true;
        found = true;
      }
    } else {
      const hit = getByPath(data, field);
      actual = hit.value;
      found = hit.found;
    }
    if (!found || !deepEqual(actual, expected)) {
      mismatches.push({ field, expected, actual: found ? actual : undefined });
    }
  }
  if (mismatches.length > 0) {
    const first = mismatches[0];
    throw new AfError(
      'EXECUTOR_ERROR',
      `Expectation failed for step "${where.stepId}" (${where.action}): field "${first.field}" expected ${fmtValue(first.expected)}, got ${fmtValue(first.actual)}`,
      {
        hint: 'Fix the step\'s `expect` mapping or the step arguments; field paths are dotted paths into the step data.',
        details: { flowId: where.flowId, stepId: where.stepId, action: where.action, mismatches },
      },
    );
  }
}

/** Resolve top-level outputs: flow.yaml `outputs` first, else manifest `outputs[].value` templates. */
function computeOutputs(
  pack: FlowPackForRun,
  tctx: TemplateContext,
  opts: { dryRun?: boolean } = {},
): Record<string, unknown> | undefined {
  let mapping: Record<string, unknown> | undefined;
  if (pack.flow.outputs !== undefined) {
    mapping = wrapBareRefs(pack.flow.outputs) as Record<string, unknown>;
  } else if (pack.manifest.outputs.length > 0) {
    const m: Record<string, unknown> = {};
    for (const output of pack.manifest.outputs) {
      if (output.value !== undefined) m[output.name] = wrapBareRefs(output.value);
    }
    if (Object.keys(m).length > 0) mapping = m;
  }
  if (!mapping) return undefined;
  return resolveTemplates(mapping, tctx, { path: 'outputs', ...(opts.dryRun ? { dryRun: true } : {}) }) as Record<
    string,
    unknown
  >;
}

interface FlowCallParams {
  registry: CommandRegistry;
  ctx: RequestContext;
  step: FlowStep;
  resolvedWith: Record<string, unknown>;
  flowId: string;
  stack: string[];
  depth: number;
}

async function runFlowCall(params: FlowCallParams): Promise<FlowRunResult> {
  const { registry, ctx, step, resolvedWith, flowId, stack, depth } = params;
  const targetRaw = resolvedWith.flowId ?? resolvedWith.flow ?? resolvedWith.id;
  if (typeof targetRaw !== 'string' || !isValidFlowId(targetRaw)) {
    throw new AfError(
      'FLOW_INVALID',
      `flow.call step "${step.id}" requires with.flowId (a valid flow id), got ${fmtValue(targetRaw)}`,
      { details: { flowId, stepId: step.id, with: resolvedWith } },
    );
  }
  const targetId = targetRaw;
  if (stack.includes(targetId)) {
    throw new AfError('FLOW_INVALID', `Flow call cycle detected: ${[...stack, targetId].join(' -> ')}`, {
      hint: 'A flow must not call itself directly or indirectly.',
      details: { flowId, stepId: step.id, stack: [...stack, targetId] },
    });
  }
  if (depth >= MAX_FLOW_DEPTH) {
    throw new AfError('FLOW_INVALID', `Flow call depth limit (${MAX_FLOW_DEPTH}) exceeded calling "${targetId}"`, {
      details: { flowId, stepId: step.id, depth, stack: [...stack, targetId] },
    });
  }
  const callee = loadStoredFlow(targetId, registry.names());
  const rawInputs = resolvedWith.inputs ?? {};
  if (!isPlainObject(rawInputs)) {
    throw new AfError('FLOW_INVALID', `flow.call step "${step.id}" inputs must be an object`, {
      details: { flowId, stepId: step.id, targetFlowId: targetId },
    });
  }
  const { inputs: calleeInputs } = resolveFlowInputs(callee.manifest, rawInputs, { flowId: targetId });
  return executeFlow({
    registry,
    ctx,
    pack: callee,
    flowId: targetId,
    inputs: calleeInputs,
    stack: [...stack, targetId],
    depth: depth + 1,
    parentFlowId: flowId,
  });
}

export interface ExecuteFlowOptions {
  registry: CommandRegistry;
  ctx: RequestContext;
  pack: FlowPackForRun;
  flowId: string;
  inputs: Record<string, unknown>;
  /** Call stack for cycle detection (defaults to [flowId]). */
  stack?: string[];
  /** Nesting depth (0 for the top-level flow). */
  depth?: number;
  /** Set for nested flows so step traces can reference the caller. */
  parentFlowId?: string;
}

/** Execute a validated flow pack. Throws AfError on the first failing step unless onError: "continue". */
export async function executeFlow(opts: ExecuteFlowOptions): Promise<FlowRunResult> {
  const { registry, ctx, pack, flowId, inputs } = opts;
  const stack = opts.stack ?? [flowId];
  const depth = opts.depth ?? 0;
  const startedAt = Date.now();
  const stepsState: Record<string, Record<string, unknown>> = {};
  const results: FlowStepResult[] = [];

  for (const step of pack.flow.steps) {
    const tctx: TemplateContext = { inputs, steps: stepsState };
    const stepPath = `steps.${step.id}`;
    const t0 = Date.now();

    // --- when ---
    let shouldRun = true;
    if (step.when !== undefined) {
      let whenValue: unknown;
      if (typeof step.when === 'boolean' || typeof step.when === 'number') {
        whenValue = step.when;
      } else {
        try {
          whenValue = resolveTemplates(step.when, tctx, { path: `${stepPath}.when` });
        } catch (err) {
          const payload = payloadOf(err);
          results.push({ id: step.id, action: step.action, ok: false, error: payload, durationMs: Date.now() - t0 });
          failFlow(flowId, step, payload, results);
        }
      }
      shouldRun = evaluateWhen(whenValue);
    }
    if (!shouldRun) {
      results.push({ id: step.id, action: step.action, ok: true, skipped: true, durationMs: Date.now() - t0 });
      continue;
    }

    // --- resolve with ---
    let resolvedWith: Record<string, unknown>;
    try {
      resolvedWith = resolveTemplates(step.with, tctx, { path: `${stepPath}.with` }) as Record<string, unknown>;
    } catch (err) {
      const payload = payloadOf(err);
      results.push({ id: step.id, action: step.action, ok: false, error: payload, durationMs: Date.now() - t0 });
      failFlow(flowId, step, payload, results);
    }

    // --- execute with retry ---
    const maxAttempts = step.retry?.attempts ?? 1;
    const retryDelayMs = step.retry?.delayMs ?? 0;
    const auditStart = ctx.audits.length;
    const warnStart = ctx.warnings.length;
    let attempts = 0;
    let data: unknown;
    let failure: ErrorPayload | undefined;
    let success = false;

    for (let attempt = 1; attempt <= maxAttempts; attempt++) {
      attempts = attempt;
      if (ctx.stopped) {
        failure = { code: 'STOPPED', message: 'Stop requested before step execution' };
        break;
      }
      try {
        if (step.action === FLOW_CALL_ACTION) {
          data = await runFlowCall({ registry, ctx, step, resolvedWith, flowId, stack, depth });
        } else {
          data = await registry.execute(step.action, resolvedWith, ctx);
        }
        success = true;
        failure = undefined;
        break;
      } catch (err) {
        failure = payloadOf(err);
        if (attempt >= maxAttempts || ctx.stopped || NON_RETRYABLE.has(failure.code)) break;
        if (retryDelayMs > 0) await ctx.wait(retryDelayMs);
      }
    }

    // --- save + expect (only on success) ---
    let state: Record<string, unknown> | undefined;
    if (success) {
      try {
        state = dataToState(data);
        if (step.save) applySaves(step.save, data, state, { flowId, stepId: step.id });
        if (step.expect !== undefined) {
          const expectCtx: TemplateContext = { inputs, steps: { ...stepsState, [step.id]: state } };
          checkExpect(step.expect, data, expectCtx, { flowId, stepId: step.id, action: step.action });
        }
      } catch (err) {
        success = false;
        state = undefined;
        failure = payloadOf(err);
      }
    }
    const elapsedMs = Date.now() - t0;

    if (success) {
      stepsState[step.id] = state ?? {};
      const result: FlowStepResult = {
        id: step.id,
        action: step.action,
        ok: true,
        ...(data !== undefined ? { data } : {}),
        ...(attempts > 1 ? { attempts } : {}),
        durationMs: elapsedMs,
      };
      results.push(result);
      appendStepTrace({
        ctx,
        command: step.action,
        args: resolvedWith,
        ok: true,
        elapsedMs,
        data,
        flowId,
        ...(opts.parentFlowId !== undefined ? { parentFlowId: opts.parentFlowId } : {}),
        stepId: step.id,
        attempts,
        auditStart,
        warnStart,
      });
      continue;
    }

    const payload = failure ?? { code: 'INTERNAL_ERROR', message: 'Step failed without an error payload' };
    results.push({
      id: step.id,
      action: step.action,
      ok: false,
      error: payload,
      ...(attempts > 1 || maxAttempts > 1 ? { attempts } : {}),
      durationMs: elapsedMs,
    });
    appendStepTrace({
      ctx,
      command: step.action,
      args: resolvedWith,
      ok: false,
      elapsedMs,
      error: payload,
      flowId,
      ...(opts.parentFlowId !== undefined ? { parentFlowId: opts.parentFlowId } : {}),
      stepId: step.id,
      attempts,
      auditStart,
      warnStart,
    });

    if (step.onError === 'continue') {
      stepsState[step.id] = { error: payload };
      continue;
    }
    failFlow(flowId, step, payload, results);
  }

  // --- outputs ---
  let outputs: Record<string, unknown> | undefined;
  try {
    outputs = computeOutputs(pack, { inputs, steps: stepsState });
  } catch (err) {
    const payload = payloadOf(err);
    throw new AfError(payload.code, `Flow "${flowId}" failed while resolving outputs: ${payload.message}`, {
      ...(payload.hint !== undefined ? { hint: payload.hint } : {}),
      details: { flowId, failedStage: 'outputs', error: payload, steps: results },
    });
  }

  return {
    flowId,
    ok: true,
    steps: results,
    ...(outputs && Object.keys(outputs).length > 0 ? { outputs } : {}),
    durationMs: Date.now() - startedAt,
  };
}

function checkCallForDryRun(
  registry: CommandRegistry,
  flowId: string,
  stepId: string,
  withObj: Record<string, unknown>,
  stack: string[],
  depth: number,
): void {
  const targetRaw = withObj.flowId ?? withObj.flow ?? withObj.id;
  if (targetRaw === undefined) {
    throw new AfError('FLOW_INVALID', `flow.call step "${stepId}" requires with.flowId (or with.flow / with.id)`, {
      details: { flowId, stepId },
    });
  }
  if (typeof targetRaw !== 'string') {
    throw new AfError('FLOW_INVALID', `flow.call step "${stepId}" requires a string target flow id`, {
      details: { flowId, stepId, target: targetRaw },
    });
  }
  if (targetRaw.includes('{{')) return; // dynamic target: cannot resolve at plan time
  if (!isValidFlowId(targetRaw)) {
    throw new AfError('FLOW_INVALID', `flow.call step "${stepId}" has invalid target flow id "${targetRaw}"`, {
      details: { flowId, stepId, target: targetRaw },
    });
  }
  if (stack.includes(targetRaw)) {
    throw new AfError('FLOW_INVALID', `Flow call cycle detected: ${[...stack, targetRaw].join(' -> ')}`, {
      details: { flowId, stepId, stack: [...stack, targetRaw] },
    });
  }
  if (depth >= MAX_FLOW_DEPTH) {
    throw new AfError('FLOW_INVALID', `Flow call depth limit (${MAX_FLOW_DEPTH}) exceeded calling "${targetRaw}"`, {
      details: { flowId, stepId, depth },
    });
  }
  let callee;
  try {
    callee = loadStoredFlow(targetRaw, registry.names());
  } catch (err) {
    const p = payloadOf(err);
    throw new AfError(p.code, `flow.call step "${stepId}" in flow "${flowId}" cannot load target flow "${targetRaw}": ${p.message}`, {
      ...(p.hint !== undefined ? { hint: p.hint } : {}),
      details: { flowId, stepId, targetFlowId: targetRaw, error: p },
    });
  }
  let rawInputs: Record<string, unknown> = {};
  if (withObj.inputs !== undefined) {
    if (!isPlainObject(withObj.inputs)) {
      if (containsTemplate(withObj.inputs)) return; // whole inputs value deferred to run time
      throw new AfError('FLOW_INVALID', `flow.call step "${stepId}" inputs must be an object`, {
        details: { flowId, stepId, targetFlowId: targetRaw },
      });
    }
    rawInputs = withObj.inputs;
  }
  checkCallInputs(callee.manifest, rawInputs, { flowId, stepId });
}

export interface DryRunOptions {
  registry: CommandRegistry;
  pack: FlowPackForRun;
  flowId: string;
  inputs: Record<string, unknown>;
}

/**
 * Validate + resolve templates without executing steps. Step results are not available, so
 * references to them remain as "{{ ... }}" placeholders; flow.call targets/inputs that are
 * statically known are checked (one level; nested targets are checked when they run).
 */
export function dryRunFlow(opts: DryRunOptions): DryRunResult {
  const { registry, pack, flowId, inputs } = opts;
  const startedAt = Date.now();
  const tctx: TemplateContext = { inputs, steps: {} };
  const steps: DryRunStep[] = [];

  for (const step of pack.flow.steps) {
    const stepPath = `steps.${step.id}`;
    let whenResult: boolean | 'deferred' = true;
    if (step.when !== undefined) {
      if (typeof step.when === 'boolean') whenResult = step.when;
      else if (typeof step.when === 'number') whenResult = step.when !== 0;
      else {
        try {
          const resolved = resolveTemplates(step.when, tctx, { dryRun: true, path: `${stepPath}.when` });
          if (typeof resolved === 'boolean') whenResult = resolved;
          else if (typeof resolved === 'number') whenResult = resolved !== 0;
          else if (typeof resolved === 'string') whenResult = containsTemplate(resolved) ? 'deferred' : evaluateWhen(resolved);
          else whenResult = 'deferred';
        } catch (err) {
          const p = payloadOf(err);
          throw new AfError(p.code, `Flow "${flowId}" dry-run failed at step "${step.id}" when: ${p.message}`, {
            ...(p.hint !== undefined ? { hint: p.hint } : {}),
            details: { flowId, failedStep: step.id, error: p },
          });
        }
      }
    }
    let resolvedWith: Record<string, unknown>;
    try {
      resolvedWith = resolveTemplates(step.with, tctx, { dryRun: true, path: `${stepPath}.with` }) as Record<
        string,
        unknown
      >;
    } catch (err) {
      const p = payloadOf(err);
      throw new AfError(p.code, `Flow "${flowId}" dry-run failed at step "${step.id}" with: ${p.message}`, {
        ...(p.hint !== undefined ? { hint: p.hint } : {}),
        details: { flowId, failedStep: step.id, error: p },
      });
    }
    const skipped = whenResult === false;
    if (!skipped && step.action === FLOW_CALL_ACTION) {
      try {
        checkCallForDryRun(registry, flowId, step.id, resolvedWith, [flowId], 0);
      } catch (err) {
        const p = payloadOf(err);
        if (err instanceof AfError && err.message.includes('flow.call step')) throw err;
        throw new AfError(p.code, `Flow "${flowId}" dry-run failed at step "${step.id}": ${p.message}`, {
          ...(p.hint !== undefined ? { hint: p.hint } : {}),
          details: p.details ?? { flowId, failedStep: step.id, error: p },
        });
      }
    }
    steps.push({
      id: step.id,
      action: step.action,
      with: resolvedWith,
      ...(step.when !== undefined ? { when: step.when, whenResult } : {}),
      ...(skipped ? { skipped: true } : {}),
      ...(step.save ? { save: step.save } : {}),
      ...(step.expect !== undefined ? { expect: step.expect } : {}),
    });
  }

  let outputs: Record<string, unknown> | undefined;
  try {
    outputs = computeOutputs(pack, tctx, { dryRun: true });
  } catch (err) {
    const p = payloadOf(err);
    throw new AfError(p.code, `Flow "${flowId}" dry-run failed while resolving outputs: ${p.message}`, {
      ...(p.hint !== undefined ? { hint: p.hint } : {}),
      details: { flowId, failedStage: 'outputs', error: p },
    });
  }

  return {
    flowId,
    ok: true,
    dryRun: true,
    inputs,
    steps,
    ...(outputs && Object.keys(outputs).length > 0 ? { outputs } : {}),
    durationMs: Date.now() - startedAt,
  };
}
