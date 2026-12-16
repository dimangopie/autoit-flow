#!/usr/bin/env node
/**
 * Flow unit tests (no daemon needed).
 *
 * Usage:  npx tsx tests/flow/unit.ts
 *
 * Covers: template resolution (whole-string type preservation vs embedded string
 * interpolation, nested values, step refs, save mappings, dry-run placeholders, errors),
 * input coercion/normalization, flow.call input checks, and flow pack validation errors.
 */
import { strict as assert } from 'node:assert';
import { resolveTemplates, getByPath, wrapBareRefs, containsTemplate, type TemplateContext } from '../../src/flow/templates.js';
import { resolveFlowInputs, coerceInputValue, checkCallInputs } from '../../src/flow/inputs.js';
import { validatePackTexts, isValidFlowId, type FlowManifest, type FlowInputDef } from '../../src/flow/manifest.js';
import { AfError } from '../../src/shared/errors.js';

const results: Array<{ name: string; status: 'PASS' | 'FAIL' | 'SKIP'; detail?: string }> = [];
let failures = 0;

function test(name: string, fn: () => void): void {
  try {
    fn();
    results.push({ name, status: 'PASS' });
    console.log(`[PASS] ${name}`);
  } catch (err) {
    failures++;
    const msg = err instanceof Error ? err.message : String(err);
    results.push({ name, status: 'FAIL', detail: msg });
    console.log(`[FAIL] ${name} — ${msg}`);
  }
}

function expectAfError(fn: () => unknown, code: string, includes?: string[]): AfError {
  try {
    fn();
  } catch (err) {
    assert.ok(err instanceof AfError, `expected AfError, got ${(err as Error)?.constructor?.name}: ${(err as Error)?.message}`);
    assert.equal(err.code, code, `expected code ${code}, got ${err.code}: ${err.message}`);
    for (const part of includes ?? []) {
      assert.ok(err.message.includes(part), `expected message to include "${part}", got: ${err.message}`);
    }
    return err;
  }
  assert.fail('expected function to throw');
}

const inputs: Record<string, unknown> = {
  count: 42,
  flag: false,
  name: 'Ada',
  obj: { a: 1, b: [2, 3] },
  nothing: null,
  ratio: 0.5,
};
const tctx: TemplateContext = {
  inputs,
  steps: {
    s1: {
      path: 'C:\\shots\\a.png',
      nested: { hwnd: 123 },
      items: [{ id: 'x' }, { id: 'y' }],
      zero: 0,
    },
  },
};

// --- template resolution: whole-string vs embedded ---------------------------
test('whole-string template preserves number type', () => {
  const out = resolveTemplates({ n: '{{ inputs.count }}' }, tctx) as { n: unknown };
  assert.equal(out.n, 42);
  assert.equal(typeof out.n, 'number');
});

test('whole-string template preserves boolean false', () => {
  const out = resolveTemplates({ flag: '{{ inputs.flag }}', zero: '{{ steps.s1.zero }}' }, tctx) as Record<string, unknown>;
  assert.equal(out.flag, false);
  assert.equal(typeof out.flag, 'boolean');
  assert.equal(out.zero, 0);
  assert.equal(typeof out.zero, 'number');
});

test('whole-string template preserves object and null', () => {
  const out = resolveTemplates({ o: '{{ inputs.obj }}', z: '{{ inputs.nothing }}' }, tctx) as Record<string, unknown>;
  assert.deepEqual(out.o, { a: 1, b: [2, 3] });
  assert.equal(out.z, null);
});

test('whole-string template allows surrounding whitespace', () => {
  const out = resolveTemplates('  {{ inputs.ratio }}  ', tctx);
  assert.equal(out, 0.5);
});

test('embedded templates interpolate as strings', () => {
  const out = resolveTemplates(
    {
      a: 'hello {{ inputs.name }} #{{ inputs.count }}',
      b: 'flag={{ inputs.flag }}',
      c: 'obj={{ inputs.obj }}',
      d: '{{ inputs.name }}/{{ inputs.name }}',
      e: 'no templates here',
    },
    tctx,
  ) as Record<string, unknown>;
  assert.equal(out.a, 'hello Ada #42');
  assert.equal(out.b, 'flag=false');
  assert.equal(out.c, 'obj={"a":1,"b":[2,3]}');
  assert.equal(out.d, 'Ada/Ada');
  assert.equal(out.e, 'no templates here');
});

test('resolveTemplates recurses through nested objects and arrays', () => {
  const out = resolveTemplates(
    {
      nested: { n: '{{ inputs.count }}', arr: ['{{ inputs.count }}', 'v={{ inputs.name }}', 5, null, true] },
      list: [{ deep: ['{{ steps.s1.nested.hwnd }}', '{{ inputs.obj }}'] }],
    },
    tctx,
  ) as Record<string, unknown>;
  assert.deepEqual(out, {
    nested: { n: 42, arr: [42, 'v=Ada', 5, null, true] },
    list: [{ deep: [123, { a: 1, b: [2, 3] }] }],
  });
});

test('step references support nested fields and array indexes', () => {
  const out = resolveTemplates(
    {
      p: '{{ steps.s1.path }}',
      hwnd: '{{ steps.s1.nested.hwnd }}',
      item: '{{ steps.s1.items.1.id }}',
      url: 'file://{{ steps.s1.path }}?n={{ inputs.count }}',
    },
    tctx,
  ) as Record<string, unknown>;
  assert.equal(out.p, 'C:\\shots\\a.png');
  assert.equal(out.hwnd, 123);
  assert.equal(typeof out.hwnd, 'number');
  assert.equal(out.item, 'y');
  assert.equal(out.url, 'file://C:\\shots\\a.png?n=42');
});

test('template keys survive with dots in object keys (non-template values untouched)', () => {
  const out = resolveTemplates({ 'weird key': '{{ inputs.name }}', 'a.b': { 'c d': '{{ inputs.count }}' } }, tctx) as Record<string, unknown>;
  assert.equal(out['weird key'], 'Ada');
  assert.deepEqual(out['a.b'], { 'c d': 42 });
});

// --- save mapping -----------------------------------------------------------
test('getByPath resolves dotted save paths', () => {
  const data = { window: { hwnd: 7, title: 'A' }, items: [{ id: 'a' }, { id: 'b' }], path: 'C:\\x.png', zero: 0, n: null };
  assert.deepEqual(getByPath(data, 'window.hwnd'), { found: true, value: 7 });
  assert.deepEqual(getByPath(data, 'window'), { found: true, value: { hwnd: 7, title: 'A' } });
  assert.deepEqual(getByPath(data, 'items.0.id'), { found: true, value: 'a' });
  assert.deepEqual(getByPath(data, 'path'), { found: true, value: 'C:\\x.png' });
  assert.deepEqual(getByPath(data, 'zero'), { found: true, value: 0 });
  assert.deepEqual(getByPath(data, 'n'), { found: true, value: null });
  assert.equal(getByPath(data, 'missing').found, false);
  assert.equal(getByPath(data, 'window.nope').found, false);
  assert.equal(getByPath(data, 'items.5.id').found, false);
  assert.equal(getByPath(undefined, 'x').found, false);
  assert.equal(getByPath('str', '0').found, false);
});

test('save mapping stores a renamed value under steps.<id>.<newName>', () => {
  // Mirrors engine.applySaves: read data by dotted path, write under the save name,
  // then reference it from a later step's `with` via {{ steps.<id>.<newName> }}.
  const data = { window: { hwnd: 4242 }, path: 'C:\\out.png' };
  const state: Record<string, unknown> = {};
  const save = { target: 'window.hwnd', shotPath: 'path' };
  for (const [name, dotted] of Object.entries(save)) {
    const hit = getByPath(data, dotted);
    assert.equal(hit.found, true);
    state[name] = hit.value;
  }
  const out = resolveTemplates(
    { hwnd: '{{ steps.s2.target }}', retarget: '{{ steps.s2.target }}', shot: '{{ steps.s2.shotPath }}' },
    { inputs, steps: { s2: state } },
  ) as Record<string, unknown>;
  assert.equal(out.hwnd, 4242);
  assert.equal(typeof out.hwnd, 'number');
  assert.equal(out.retarget, 4242);
  assert.equal(out.shot, 'C:\\out.png');
});

test('wrapBareRefs wraps bare output refs and leaves literals/templates alone', () => {
  const out = wrapBareRefs({
    a: 'steps.s1.path',
    b: '{{ steps.s1.path }}',
    c: 'inputs.name',
    d: 'literal text',
    e: ['steps.s1.x', 'inputs.y', 3, { f: 'steps.s1.z' }],
  });
  assert.deepEqual(out, {
    a: '{{ steps.s1.path }}',
    b: '{{ steps.s1.path }}',
    c: '{{ inputs.name }}',
    d: 'literal text',
    e: ['{{ steps.s1.x }}', '{{ inputs.y }}', 3, { f: '{{ steps.s1.z }}' }],
  });
});

// --- template errors + dry-run ----------------------------------------------
test('unknown template reference throws FLOW_INVALID with path and expression', () => {
  const err = expectAfError(
    () => resolveTemplates({ a: '{{ steps.s2.x }}' }, tctx, { path: 'steps.s3.with' }),
    'FLOW_INVALID',
    ['steps.s3.with', 'steps.s2.x'],
  );
  assert.deepEqual(err.toPayload().details, { expression: 'steps.s2.x', path: 'steps.s3.with.a' });
});

test('unknown input reference throws FLOW_INVALID', () => {
  expectAfError(() => resolveTemplates('{{ inputs.nope }}', tctx, { path: 'steps.s1.with.x' }), 'FLOW_INVALID', ['nope']);
  expectAfError(() => resolveTemplates('pre-{{ inputs.nope }}', tctx), 'FLOW_INVALID', ['nope']);
});

test('malformed / unclosed template expressions throw FLOW_INVALID', () => {
  expectAfError(() => resolveTemplates('{{ inputs. }}', tctx), 'FLOW_INVALID', ['Invalid template expression']);
  expectAfError(() => resolveTemplates('{{ inputs.name', tctx), 'FLOW_INVALID', ['Unclosed']);
  expectAfError(() => resolveTemplates('{{ foo.bar }}', tctx), 'FLOW_INVALID', ['Invalid template expression']);
  expectAfError(() => resolveTemplates('a {{ inputs.name }} b {{ oops', tctx), 'FLOW_INVALID', ['Unclosed']);
});

test('dry-run keeps unresolved step refs as placeholders and resolves known inputs', () => {
  const out = resolveTemplates(
    {
      p: '{{ steps.s1.path }}',
      n: '{{ inputs.count }}',
      m: 'x-{{ steps.s1.path }}-{{ inputs.count }}',
      whole: '{{ steps.s1.nested.hwnd }}',
    },
    { inputs, steps: {} },
    { dryRun: true, path: 'steps.s1.with' },
  ) as Record<string, unknown>;
  assert.equal(out.p, '{{ steps.s1.path }}');
  assert.equal(out.n, 42);
  assert.equal(typeof out.n, 'number');
  assert.equal(out.m, 'x-{{ steps.s1.path }}-42');
  assert.equal(out.whole, '{{ steps.s1.nested.hwnd }}');
});

test('dry-run still fails on unknown input references', () => {
  expectAfError(
    () => resolveTemplates('{{ inputs.nope }}', { inputs, steps: {} }, { dryRun: true, path: 'x' }),
    'FLOW_INVALID',
    ['nope'],
  );
});

test('containsTemplate detects placeholders recursively', () => {
  assert.equal(containsTemplate('a {{ inputs.x }}'), true);
  assert.equal(containsTemplate({ a: ['x', { b: '{{ y }}' }] }), true);
  assert.equal(containsTemplate({ a: ['x', 1, null, { b: 'plain' }] }), false);
});

// --- inputs -----------------------------------------------------------------
const inputDef = (name: string, type: string, extra: Partial<FlowInputDef> = {}): FlowInputDef =>
  ({ name, type, ...extra }) as unknown as FlowInputDef;

test('coerceInputValue coerces strings for number/boolean/json inputs', () => {
  assert.equal(coerceInputValue(inputDef('count', 'number'), '5', 'f'), 5);
  assert.equal(coerceInputValue(inputDef('count', 'number'), ' 2.5 ', 'f'), 2.5);
  assert.equal(coerceInputValue(inputDef('count', 'number'), 7, 'f'), 7);
  assert.equal(coerceInputValue(inputDef('flag', 'boolean'), 'true', 'f'), true);
  assert.equal(coerceInputValue(inputDef('flag', 'boolean'), 'false', 'f'), false);
  assert.equal(coerceInputValue(inputDef('flag', 'boolean'), '1', 'f'), true);
  assert.equal(coerceInputValue(inputDef('flag', 'boolean'), '0', 'f'), false);
  assert.equal(coerceInputValue(inputDef('flag', 'boolean'), true, 'f'), true);
  assert.deepEqual(coerceInputValue(inputDef('obj', 'json'), '{"a":1}', 'f'), { a: 1 });
  assert.equal(coerceInputValue(inputDef('label', 'string'), 'hi', 'f'), 'hi');
  assert.equal(coerceInputValue(inputDef('p', 'path'), 'C:\\x', 'f'), 'C:\\x');
});

test('coerceInputValue rejects wrong types with FLOW_INVALID details', () => {
  const err = expectAfError(() => coerceInputValue(inputDef('count', 'number'), 'abc', 'demo'), 'FLOW_INVALID', ['count', 'demo']);
  assert.equal((err.toPayload().details as Record<string, unknown>).input, 'count');
  expectAfError(() => coerceInputValue(inputDef('flag', 'boolean'), 'maybe', 'demo'), 'FLOW_INVALID');
  expectAfError(() => coerceInputValue(inputDef('label', 'string'), 5, 'demo'), 'FLOW_INVALID');
  expectAfError(() => coerceInputValue(inputDef('obj', 'json'), '{bad', 'demo'), 'FLOW_INVALID');
});

test('resolveFlowInputs applies defaults, required checks and unknown-key rejection', () => {
  const manifest = {
    id: 'f',
    inputs: [
      { name: 'count', type: 'number', required: true },
      { name: 'flag', type: 'boolean', default: false },
      { name: 'label', type: 'string' },
    ],
  } as unknown as FlowManifest;
  const res = resolveFlowInputs(manifest, { count: '7', label: 'hi' }, { flowId: 'f' });
  assert.deepEqual(res.inputs, { count: 7, flag: false, label: 'hi' });
  assert.deepEqual(res.warnings, []);

  const errMissing = expectAfError(() => resolveFlowInputs(manifest, {}, { flowId: 'f' }), 'FLOW_INVALID', ['required', 'count']);
  assert.deepEqual((errMissing.toPayload().details as Record<string, unknown>).missing, ['count']);

  const errUnknown = expectAfError(
    () => resolveFlowInputs(manifest, { count: 1, nope: 'x' }, { flowId: 'f' }),
    'FLOW_INVALID',
    ['unknown', 'nope'],
  );
  assert.deepEqual((errUnknown.toPayload().details as Record<string, unknown>).unknown, ['nope']);

  // Explicit value overrides default; explicit false counts as present.
  const res2 = resolveFlowInputs(manifest, { count: '3', flag: 'true' }, { flowId: 'f' });
  assert.deepEqual(res2.inputs, { count: 3, flag: true });
});

test('checkCallInputs validates flow.call inputs (unknown/missing/type) and accepts placeholders', () => {
  const manifest = {
    id: 'callee',
    inputs: [
      { name: 'count', type: 'number', required: true },
      { name: 'flag', type: 'boolean', default: true },
    ],
  } as unknown as FlowManifest;
  checkCallInputs(manifest, { count: 3, flag: 'false' }, { flowId: 'caller', stepId: 's1' });
  checkCallInputs(manifest, { count: '{{ inputs.n }}' }, { flowId: 'caller', stepId: 's1' });
  expectAfError(() => checkCallInputs(manifest, { count: 'abc' }, { flowId: 'caller', stepId: 's1' }), 'FLOW_INVALID', ['count', 'number']);
  expectAfError(() => checkCallInputs(manifest, { flag: true }, { flowId: 'caller', stepId: 's1' }), 'FLOW_INVALID', ['missing', 'count']);
  expectAfError(() => checkCallInputs(manifest, { count: 1, extra: 2 }, { flowId: 'caller', stepId: 's1' }), 'FLOW_INVALID', ['extra']);
});

// --- pack validation --------------------------------------------------------
const ACTIONS = ['window.list', 'window.info', 'wait.for', 'screen.shot'];
const manifestText = JSON.stringify({
  schemaVersion: 1,
  id: 'bad-flow',
  name: 'Bad flow',
  version: '1.0.0',
  status: 'draft',
});
const badFlowYaml = [
  'steps:',
  '  - id: s1',
  '    action: window.list',
  '    save:',
  '      okValue: "window.hwnd"',
  '  - id: s1',
  '    action: no.such.action',
  '  - id: s2',
  '    action: flow.call',
  '    with: {}',
  '  - id: s3',
  '    action: window.list',
  '    save:',
  '      bad: "a..b"',
  '  - id: "bad id!"',
  '    action: screen.shot',
  '    expect: "not-a-mapping"',
  '  - id: s4',
  '    action: wait.for',
  '    with:',
  '      for: file',
  '      path: "{{ inputs.missing }}"',
  'outputs:',
  '  "bad key": "{{ steps.s1.window }}"',
  '',
].join('\n');

test('validatePackTexts reports duplicate step ids, unknown actions, flow.call target, save names, expect, ids', () => {
  const v = validatePackTexts(manifestText, badFlowYaml, ACTIONS);
  assert.equal(v.valid, false);
  const byPath = new Map(v.errors.map((e) => [e.path, e.message]));
  assert.ok(v.errors.some((e) => e.path === 'flow.steps[1].id' && /Duplicate step id "s1"/.test(e.message)), 'duplicate step id error');
  assert.ok(v.errors.some((e) => e.path === 'flow.steps[1].action' && e.message.includes('no.such.action')), 'unknown action error');
  assert.ok(v.errors.some((e) => e.path === 'flow.steps[2].with' && e.message.includes('flowId')), 'flow.call target error');
  assert.ok(v.errors.some((e) => e.path === 'flow.steps[3].save.bad'), 'bad save path error');
  assert.ok(v.errors.some((e) => e.path === 'flow.steps[4].id'), 'bad step id error');
  assert.ok(v.errors.some((e) => e.path === 'flow.steps[4].expect'), 'expect mapping error');
  assert.ok(v.errors.some((e) => e.path === 'flow.outputs'), 'bad output key error');
  assert.ok(v.errors.length >= 7, `expected at least 7 errors, got ${v.errors.length}: ${JSON.stringify(v.errors)}`);
  assert.ok(byPath.size > 0);
  // Draft status produces a warning, not an error; the unknown input reference in `with` is a runtime/template concern.
  assert.ok(v.warnings.some((w) => w.message.toLowerCase().includes('draft')), 'draft warning');
});

test('validatePackTexts rejects bad manifest ids, schema fields and malformed JSON/YAML', () => {
  const badManifest = JSON.stringify({ schemaVersion: 1, id: 'Bad Flow', name: 'x', version: '1', status: 'draft' });
  const v1 = validatePackTexts(badManifest, 'steps:\n  - id: s1\n    action: window.list\n    with: {}\n', ACTIONS);
  assert.equal(v1.valid, false);
  assert.ok(v1.errors.some((e) => e.path === 'manifest.id'), JSON.stringify(v1.errors));

  const v2 = validatePackTexts('{not json', 'steps:\n  - id: s1\n    action: window.list\n    with: {}\n', ACTIONS);
  assert.equal(v2.valid, false);
  assert.ok(v2.errors.some((e) => e.path.startsWith('manifest.json')), JSON.stringify(v2.errors));

  const v3 = validatePackTexts(manifestText, 'steps: [unclosed', ACTIONS);
  assert.equal(v3.valid, false);
  assert.ok(v3.errors.some((e) => e.path.startsWith('flow.yaml')), JSON.stringify(v3.errors));

  const v4 = validatePackTexts(manifestText, 'steps: []\n', ACTIONS);
  assert.equal(v4.valid, false);
  assert.ok(v4.errors.length > 0, 'empty steps must be rejected');

  const v5 = validatePackTexts(manifestText, badFlowYaml, ACTIONS, { expectedId: 'other-id' });
  assert.ok(
    v5.errors.some((e) => e.path === 'manifest.id' && /other-id/.test(e.message)),
    'expectedId mismatch error: ' + JSON.stringify(v5.errors.filter((e) => e.path === 'manifest.id')),
  );
});

test('isValidFlowId accepts safe ids and rejects traversal / separators', () => {
  for (const ok of ['desktop-check', 'a', 'flow_1', 'Flow.v2', 'x-9']) assert.equal(isValidFlowId(ok), true, ok);
  for (const bad of ['', '..', '../x', 'a/b', 'a\\b', 'a b', 'a..b', '.hidden', 'CON', 'con.flow', 'nul', 'com1', 'LPT9', 'trail.', 'x'.repeat(200), 123, null, undefined]) {
    assert.equal(isValidFlowId(bad), false, String(bad));
  }
});

test('validatePackTexts accepts a minimal valid pack and errors on unknown action list mismatch', () => {
  const goodManifest = JSON.stringify({
    schemaVersion: 1,
    id: 'good-flow',
    name: 'Good',
    version: '1.0.0',
    status: 'active',
    inputs: [{ name: 'label', type: 'string', required: false, default: 'x' }],
  });
  const goodYaml = [
    'steps:',
    '  - id: s1',
    '    action: window.list',
    '    with:',
    '      visibleOnly: true',
    '    save:',
    '      count: windows',
    '    retry:',
    '      attempts: 3',
    '      delayMs: 50',
    '    expect:',
    '      ok: true',
    '    when: true',
    '    onError: continue',
    '  - id: s2',
    '    action: screen.shot',
    '    with:',
    '      note: "{{ inputs.label }}"',
    'outputs:',
    '  first: "{{ steps.s1.count }}"',
    '',
  ].join('\n');
  const v = validatePackTexts(goodManifest, goodYaml, ACTIONS);
  assert.equal(v.valid, true, JSON.stringify(v.errors));
  assert.deepEqual(v.errors, []);
  assert.equal(v.manifest?.id, 'good-flow');
  assert.equal(v.flow?.steps.length, 2);
  assert.equal(v.flow?.steps[0]?.retry?.attempts, 3);
  assert.equal(v.flow?.steps[0]?.onError, 'continue');
  assert.ok(!v.warnings.some((w) => w.message.includes('never referenced')), 'used input should not warn: ' + JSON.stringify(v.warnings));

  const unused = validatePackTexts(
    goodManifest,
    'steps:\n  - id: s1\n    action: window.list\n    with: {}\n',
    ACTIONS,
  );
  assert.equal(unused.valid, true, JSON.stringify(unused.errors));
  assert.ok(unused.warnings.some((w) => w.message.includes('never referenced')), JSON.stringify(unused.warnings));
});

test('validatePackTexts flags unknown actions against the provided action list but accepts flow.call', () => {
  const yaml = [
    'steps:',
    '  - id: a',
    '    action: flow.call',
    '    with:',
    '      flowId: child',
    '  - id: b',
    '    action: screen.shot',
    '    with: {}',
    '',
  ].join('\n');
  const v = validatePackTexts(manifestText, yaml, ['window.list']);
  assert.equal(v.valid, false);
  assert.ok(v.errors.some((e) => e.path === 'flow.steps[1].action' && e.message.includes('screen.shot')), JSON.stringify(v.errors));
  assert.ok(!v.errors.some((e) => e.path === 'flow.steps[0].action'), 'flow.call must be allowed: ' + JSON.stringify(v.errors));
});

// summary
const passed = results.filter((r) => r.status === 'PASS').length;
const failed = results.filter((r) => r.status === 'FAIL').length;
console.log(`\nSummary: ${passed} passed, ${failed} failed`);
if (failed > 0) {
  for (const r of results.filter((x) => x.status === 'FAIL')) console.log(`  - ${r.name}: ${r.detail}`);
}
process.exit(failed > 0 ? 1 : 0);
