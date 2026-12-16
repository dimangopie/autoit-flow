/**
 * Template resolution for flow `with`, `when`, `expect` and output values.
 *
 * Supported references:
 *   {{ inputs.<name> }}
 *   {{ steps.<stepId>.<field> }}          (and nested: steps.<stepId>.<field>.<sub>)
 *
 * - A string that is exactly one template keeps the referenced value's type (number, boolean,
 *   object, array...).
 * - Embedded templates (`"hello {{ inputs.name }}"`) interpolate as strings.
 * - In dry-run mode, references to values that do not exist yet (inputs are fully known, but
 *   steps have not run) are kept as placeholders instead of failing.
 */
import { AfError } from '../shared/errors.js';

export interface TemplateContext {
  inputs: Record<string, unknown>;
  /** stepId -> state object (flattened step data + saved values). */
  steps: Record<string, Record<string, unknown>>;
}

export interface ResolveOptions {
  /** Keep unresolved references as placeholders (for dry-run planning). */
  dryRun?: boolean;
  /** Field path used in error messages, e.g. "steps.s2.with.hwnd". */
  path?: string;
}

const WHOLE_RE = /^\s*\{\{\s*([^{}]+?)\s*\}\}\s*$/;
const EMBEDDED_RE = /\{\{\s*([^{}]+?)\s*\}\}/g;
const REF_RE = /^(inputs|steps)(\.[A-Za-z0-9_$-]+)+$/;

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

function parseRef(expr: string): string[] | undefined {
  const trimmed = expr.trim();
  if (!REF_RE.test(trimmed)) return undefined;
  return trimmed.split('.');
}

interface Lookup {
  found: boolean;
  value?: unknown;
}

function stepPart(container: unknown, part: string): Lookup {
  if (Array.isArray(container)) {
    if (!/^\d+$/.test(part)) return { found: false };
    const idx = Number(part);
    return idx < container.length ? { found: true, value: container[idx] } : { found: false };
  }
  if (isPlainObject(container)) {
    if (Object.prototype.hasOwnProperty.call(container, part)) return { found: true, value: container[part] };
    return { found: false };
  }
  return { found: false };
}

/** Resolve a dotted reference path against inputs/steps. */
export function lookupRef(parts: string[], ctx: TemplateContext): Lookup {
  const [root, ...rest] = parts;
  if (root === 'inputs') {
    if (!rest.length) return { found: false };
    let cur: unknown = ctx.inputs;
    for (const part of rest) {
      const step = stepPart(cur, part);
      if (!step.found) return { found: false };
      cur = step.value;
    }
    return { found: true, value: cur };
  }
  if (root === 'steps') {
    if (rest.length < 2) return { found: false };
    const [stepId, ...fieldParts] = rest;
    const state = ctx.steps[stepId];
    if (state === undefined) return { found: false };
    let cur: unknown = state;
    for (const part of fieldParts) {
      const step = stepPart(cur, part);
      if (!step.found) return { found: false };
      cur = step.value;
    }
    return { found: true, value: cur };
  }
  return { found: false };
}

function missingRef(expr: string, opts: ResolveOptions): AfError {
  const path = opts.path ? `${opts.path}: ` : '';
  return new AfError('FLOW_INVALID', `${path}Unknown template reference "{{ ${expr.trim()} }}"`, {
    hint: 'Use {{ inputs.<name> }} or {{ steps.<stepId>.<field> }}; the step must have produced the field before it is referenced.',
    details: { expression: expr.trim(), ...(opts.path ? { path: opts.path } : {}) },
  });
}

function resolveWhole(expr: string, ctx: TemplateContext, opts: ResolveOptions): { display: string; value: unknown } {
  const parts = parseRef(expr);
  if (!parts) {
    throw new AfError('FLOW_INVALID', `${opts.path ? `${opts.path}: ` : ''}Invalid template expression "{{ ${expr.trim()} }}"`, {
      hint: 'Expressions must look like {{ inputs.x }} or {{ steps.<id>.<field> }}.',
      details: { expression: expr.trim(), ...(opts.path ? { path: opts.path } : {}) },
    });
  }
  const hit = lookupRef(parts, ctx);
  if (!hit.found) {
    // Dry-run only defers step references (steps have not run yet). Inputs are always known,
    // so a reference to an undeclared input is an error even in dry-run.
    if (opts.dryRun && parts[0] === 'steps') return { display: `{{ ${expr.trim()} }}`, value: `{{ ${expr.trim()} }}` };
    throw missingRef(expr, opts);
  }
  return { display: expr.trim(), value: hit.value };
}

function stringifyInterpolated(value: unknown): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean' || typeof value === 'bigint') return String(value);
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

function resolveString(text: string, ctx: TemplateContext, opts: ResolveOptions): unknown {
  const whole = WHOLE_RE.exec(text);
  if (whole) {
    return resolveWhole(whole[1], ctx, opts).value;
  }
  // Reject unclosed "{{" early: it is almost always a typo.
  const openCount = text.split('{{').length - 1;
  let matchCount = 0;
  const replaced = text.replace(EMBEDDED_RE, (_m, expr: string) => {
    matchCount++;
    const parts = parseRef(expr);
    if (!parts) {
      throw new AfError('FLOW_INVALID', `${opts.path ? `${opts.path}: ` : ''}Invalid template expression "{{ ${expr.trim()} }}"`, {
        hint: 'Expressions must look like {{ inputs.x }} or {{ steps.<id>.<field> }}.',
        details: { expression: expr.trim(), ...(opts.path ? { path: opts.path } : {}) },
      });
    }
    const hit = lookupRef(parts, ctx);
    if (!hit.found) {
      if (opts.dryRun && parts[0] === 'steps') return `{{ ${expr.trim()} }}`;
      throw missingRef(expr, opts);
    }
    return stringifyInterpolated(hit.value);
  });
  if (openCount !== matchCount) {
    throw new AfError('FLOW_INVALID', `${opts.path ? `${opts.path}: ` : ''}Unclosed or malformed template expression in "${text}"`, {
      hint: 'Write references as {{ inputs.x }} or {{ steps.<id>.<field> }}; literal "{{" is not supported.',
      details: { value: text, ...(opts.path ? { path: opts.path } : {}) },
    });
  }
  return replaced;
}

/** Recursively resolve templates in any JSON-like value. */
export function resolveTemplates(value: unknown, ctx: TemplateContext, opts: ResolveOptions = {}): unknown {
  if (typeof value === 'string') return resolveString(value, ctx, opts);
  if (Array.isArray(value)) {
    return value.map((item, i) =>
      resolveTemplates(item, ctx, { ...opts, path: `${opts.path ?? 'value'}[${i}]` }),
    );
  }
  if (isPlainObject(value)) {
    const out: Record<string, unknown> = {};
    for (const [key, item] of Object.entries(value)) {
      out[key] = resolveTemplates(item, ctx, { ...opts, path: opts.path ? `${opts.path}.${key}` : key });
    }
    return out;
  }
  return value;
}

/** Return true when a value (recursively) contains a template placeholder. */
export function containsTemplate(value: unknown): boolean {
  if (typeof value === 'string') return value.includes('{{');
  if (Array.isArray(value)) return value.some(containsTemplate);
  if (isPlainObject(value)) return Object.values(value).some(containsTemplate);
  return false;
}

/**
 * Resolve a path like "window.hwnd" or "items.0.id" against a value. Used by `save` mappings.
 */
export function getByPath(root: unknown, dotted: string): { found: boolean; value?: unknown } {
  let cur: unknown = root;
  for (const part of dotted.split('.')) {
    const step = stepPart(cur, part);
    if (!step.found) return { found: false };
    cur = step.value;
  }
  return { found: true, value: cur };
}

const BARE_REF_RE = /^(inputs|steps)(\.[A-Za-z0-9_$-]+)+$/;

/**
 * Output mappings may use either a full template string (`"{{ steps.s1.path }}"`) or a bare
 * reference (`"steps.s1.path"` / `"inputs.x"`). Wrap bare references as templates.
 */
export function wrapBareRefs(value: unknown): unknown {
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (BARE_REF_RE.test(trimmed)) return `{{ ${trimmed} }}`;
    return value;
  }
  if (Array.isArray(value)) return value.map(wrapBareRefs);
  if (isPlainObject(value)) {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value)) out[k] = wrapBareRefs(v);
    return out;
  }
  return value;
}
