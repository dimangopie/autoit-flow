#!/usr/bin/env node
/**
 * Flow CLI + daemon integration smoke test.
 *
 * Usage:  node tests/flow/smoke.mjs
 *
 * Runs the CLI through tsx with AF_HOME pointed at `artifacts/tmp/flow-afhome` so it never
 * touches the user's real data dir. Test packs live in `artifacts/tmp/flow-packs`.
 * Only read-only commands are executed (window.list, screen.shot, observe, wait.for on files);
 * no keyboard/mouse input, no process start/kill, no window changes.
 */
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { crc32 } from 'node:zlib';

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(here, '..', '..');
const tsxCli = join(repoRoot, 'node_modules', 'tsx', 'dist', 'cli.mjs');
const cliMain = join(repoRoot, 'src', 'cli', 'main.ts');
const afHome = join(repoRoot, 'artifacts', 'tmp', 'flow-afhome');
const packsRoot = join(repoRoot, 'artifacts', 'tmp', 'flow-packs');
const flowsDir = join(afHome, 'flows');

if (!existsSync(tsxCli)) {
  console.error(`tsx not found at ${tsxCli}; cannot run smoke test.`);
  process.exit(1);
}

const results = [];
let failures = 0;

function record(name, status, detail) {
  results.push({ name, status, detail });
  if (status === 'FAIL') failures++;
  console.log(`[${status}] ${name}${detail ? ` — ${detail}` : ''}`);
}

function isEnvelope(env) {
  if (!env || typeof env !== 'object') return false;
  if (typeof env.ok !== 'boolean') return false;
  if (!env.meta || typeof env.meta !== 'object') return false;
  if (typeof env.meta.traceId !== 'string' || env.meta.traceId.length === 0) return false;
  if (typeof env.meta.elapsedMs !== 'number') return false;
  if (env.ok) return 'data' in env;
  return Boolean(env.error && typeof env.error.code === 'string' && typeof env.error.message === 'string');
}

/** Run the CLI and return { code, env, stdout, stderr, parseError }. */
function runAf(args, opts = {}) {
  const res = spawnSync(process.execPath, [tsxCli, cliMain, ...args], {
    cwd: repoRoot,
    env: { ...process.env, AF_HOME: afHome, ...(opts.env ? opts.env : {}) },
    encoding: 'utf8',
    windowsHide: true,
    timeout: opts.timeoutMs ?? 120000,
  });
  const stdout = res.stdout ?? '';
  const stderr = res.stderr ?? '';
  const lines = stdout.split(/\r?\n/).filter((l) => l.trim().length > 0);
  let env;
  let parseError;
  if (lines.length !== 1) {
    parseError = `expected exactly 1 stdout line, got ${lines.length}: ${JSON.stringify(lines.slice(0, 4))} | stderr: ${stderr.slice(0, 400)}`;
  } else {
    try {
      env = JSON.parse(lines[0]);
      if (!isEnvelope(env)) parseError = `invalid envelope shape: ${lines[0].slice(0, 300)}`;
    } catch (err) {
      parseError = `stdout is not JSON: ${err.message}: ${lines[0].slice(0, 300)}`;
    }
  }
  return { code: res.status, env, stdout, stderr, parseError };
}

/** Expect a successful CLI call; returns env or undefined (already recorded). */
function ok(name, args, opts) {
  const r = runAf(args, opts);
  if (r.parseError) {
    record(name, 'FAIL', r.parseError);
    return undefined;
  }
  if (r.code !== 0 || !r.env.ok) {
    record(name, 'FAIL', `exit=${r.code} error=${r.env.ok ? '' : JSON.stringify(r.env.error).slice(0, 400)}`);
    return undefined;
  }
  return r.env;
}

/** Expect a failing CLI call with a specific error code; returns env or undefined. */
function failWith(name, args, code, opts) {
  const r = runAf(args, opts);
  if (r.parseError) {
    record(name, 'FAIL', r.parseError);
    return undefined;
  }
  if (r.env.ok) {
    record(name, 'FAIL', `expected error ${code}, got ok: ${JSON.stringify(r.env.data).slice(0, 300)}`);
    return undefined;
  }
  if (r.env.error.code !== code) {
    record(name, 'FAIL', `expected ${code}, got ${r.env.error.code}: ${r.env.error.message}`);
    return undefined;
  }
  return r.env;
}

function check(name, condition, detail) {
  if (condition) record(name, 'PASS', '');
  else record(name, 'FAIL', detail ?? 'assertion failed');
}

/**
 * Build a zip buffer with *raw* entry names (stored, no compression) so that
 * traversal names such as "../escape.txt" survive; adm-zip's addFile() canonicalizes names.
 */
function makeRawZip(entries) {
  const chunks = [];
  const central = [];
  let offset = 0;
  for (const { name, data } of entries) {
    const nameBuf = Buffer.from(name, 'utf8');
    const dataBuf = Buffer.from(data, 'utf8');
    const crc = crc32(dataBuf);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt16LE(20, 4);
    local.writeUInt16LE(0, 6);
    local.writeUInt16LE(0, 8);
    local.writeUInt32LE(crc, 14);
    local.writeUInt32LE(dataBuf.length, 18);
    local.writeUInt32LE(dataBuf.length, 22);
    local.writeUInt16LE(nameBuf.length, 26);
    chunks.push(local, nameBuf, dataBuf);
    const cen = Buffer.alloc(46);
    cen.writeUInt32LE(0x02014b50, 0);
    cen.writeUInt16LE(20, 4);
    cen.writeUInt16LE(20, 6);
    cen.writeUInt32LE(crc, 16);
    cen.writeUInt32LE(dataBuf.length, 20);
    cen.writeUInt32LE(dataBuf.length, 24);
    cen.writeUInt16LE(nameBuf.length, 28);
    cen.writeUInt32LE(offset, 42);
    central.push(cen, nameBuf);
    offset += local.length + nameBuf.length + dataBuf.length;
  }
  const centralBuf = Buffer.concat(central);
  const eocd = Buffer.alloc(22);
  eocd.writeUInt32LE(0x06054b50, 0);
  eocd.writeUInt16LE(entries.length, 8);
  eocd.writeUInt16LE(entries.length, 10);
  eocd.writeUInt32LE(centralBuf.length, 12);
  eocd.writeUInt32LE(offset, 16);
  return Buffer.concat([...chunks, centralBuf, eocd]);
}

// --- pack helpers ------------------------------------------------------------
function writePack(dirName, manifest, flowYaml, extraFiles = {}) {
  const dir = join(packsRoot, dirName);
  mkdirSync(dir, { recursive: true });
  writeFileSync(join(dir, 'manifest.json'), JSON.stringify(manifest, null, 2), 'utf8');
  writeFileSync(join(dir, 'flow.yaml'), flowYaml, 'utf8');
  for (const [rel, content] of Object.entries(extraFiles)) {
    const target = join(dir, rel);
    mkdirSync(dirname(target), { recursive: true });
    writeFileSync(target, content, 'utf8');
  }
  return dir;
}

const baseManifest = (id, extra = {}) => ({
  schemaVersion: 1,
  id,
  name: `Test ${id}`,
  version: '0.1.0',
  status: 'active',
  ...extra,
});

// --- fresh AF_HOME + packs dir ------------------------------------------------
try {
  spawnSync(process.execPath, [tsxCli, cliMain, 'stop'], {
    cwd: repoRoot,
    env: { ...process.env, AF_HOME: afHome },
    encoding: 'utf8',
    windowsHide: true,
    timeout: 20000,
  });
} catch {
  /* best effort */
}
rmSync(afHome, { recursive: true, force: true });
rmSync(packsRoot, { recursive: true, force: true });
mkdirSync(afHome, { recursive: true });
mkdirSync(packsRoot, { recursive: true });

// 1. doctor (auto-starts the temp daemon) ---------------------------------------
{
  const env = ok('doctor (auto-start temp daemon)', ['doctor']);
  if (env) record('doctor (auto-start temp daemon)', 'PASS', '');
}

// 2. empty store ----------------------------------------------------------------
{
  const env = ok('flow list on empty store', ['flow', 'list']);
  if (env) {
    check('flow list on empty store', env.data.count === 0 && Array.isArray(env.data.flows), JSON.stringify(env.data).slice(0, 200));
  }
}

// 3. validate example packs (repo dirs) ----------------------------------------
{
  const env = ok('flow validate examples/flows/desktop-check', ['flow', 'validate', 'examples/flows/desktop-check']);
  if (env) {
    check(
      'flow validate examples/flows/desktop-check',
      env.data.valid === true && env.data.flowId === 'desktop-check' && env.data.kind === 'directory' && Array.isArray(env.data.errors) && env.data.errors.length === 0,
      JSON.stringify(env.data).slice(0, 400),
    );
  }
  const env2 = ok('flow validate examples/flows/draw-guess-pig', ['flow', 'validate', 'examples/flows/draw-guess-pig']);
  if (env2) {
    check(
      'flow validate examples/flows/draw-guess-pig',
      env2.data.valid === true && env2.data.flowId === 'draw-guess-pig' && env2.data.warnings?.some((w) => /draft/i.test(w.message)),
      JSON.stringify(env2.data).slice(0, 400),
    );
  }
  failWith('flow validate unknown id', ['flow', 'validate', 'no-such-flow'], 'FLOW_NOT_FOUND');
}

// 4. save / duplicate / force ----------------------------------------------------
{
  failWith('flow show before save', ['flow', 'show', 'desktop-check'], 'FLOW_NOT_FOUND');
  const env = ok('flow save desktop-check', ['flow', 'save', 'examples/flows/desktop-check']);
  if (env) {
    check(
      'flow save desktop-check',
      env.data.saved === true && env.data.id === 'desktop-check' && env.data.path === join(flowsDir, 'desktop-check'),
      JSON.stringify(env.data).slice(0, 400),
    );
  }
  failWith('flow save desktop-check duplicate', ['flow', 'save', 'examples/flows/desktop-check'], 'USAGE_ERROR');
  const env2 = ok('flow save desktop-check --force', ['flow', 'save', 'examples/flows/desktop-check', '--force']);
  if (env2) check('flow save desktop-check --force', env2.data.overwritten === true, JSON.stringify(env2.data).slice(0, 300));

  const list = ok('flow list after save', ['flow', 'list']);
  if (list) {
    check(
      'flow list after save',
      list.data.count === 1 && list.data.flows[0]?.id === 'desktop-check' && list.data.flows[0]?.status === 'active',
      JSON.stringify(list.data).slice(0, 400),
    );
  }
  const active = ok('flow list --status active', ['flow', 'list', '--status', 'active']);
  if (active) check('flow list --status active', active.data.count === 1, JSON.stringify(active.data).slice(0, 300));
  const drafts = ok('flow list --status draft', ['flow', 'list', '--status', 'draft']);
  if (drafts) check('flow list --status draft', drafts.data.count === 0, JSON.stringify(drafts.data).slice(0, 300));

  const show = ok('flow show desktop-check', ['flow', 'show', 'desktop-check']);
  if (show) {
    check(
      'flow show desktop-check',
      show.data.valid === true &&
        typeof show.data.flowYaml === 'string' &&
        show.data.flowYaml.includes('window.list') &&
        Array.isArray(show.data.flow?.steps) &&
        show.data.flow.steps.length === 3 &&
        show.data.manifest?.id === 'desktop-check' &&
        Array.isArray(show.data.errors) &&
        show.data.errors.length === 0,
      JSON.stringify({ keys: Object.keys(show.data ?? {}) }).slice(0, 300),
    );
  }
}

// 5. dry-run + input typing ------------------------------------------------------
{
  const env = ok('flow run desktop-check --dry-run', ['flow', 'run', 'desktop-check', '--dry-run']);
  if (env) {
    const d = env.data;
    check(
      'flow run desktop-check --dry-run',
      d.dryRun === true && d.steps?.length === 3 && d.steps[0].with?.visibleOnly === true && typeof d.steps[0].with?.visibleOnly === 'boolean',
      JSON.stringify(d).slice(0, 500),
    );
    check(
      'dry-run keeps unresolved step placeholders in outputs',
      d.outputs?.windows === '{{ steps.list-windows.windows }}' && d.outputs?.screenshot === '{{ steps.screenshot.path }}',
      JSON.stringify(d.outputs).slice(0, 300),
    );
  }
  const env2 = ok('flow run desktop-check --dry-run --input visibleOnly=false --input withTree=false', [
    'flow',
    'run',
    'desktop-check',
    '--dry-run',
    '--input',
    'visibleOnly=false',
    '--input',
    'withTree=false',
  ]);
  if (env2) {
    check(
      'flow run --input coercion visibleOnly=false',
      env2.data.steps?.[0]?.with?.visibleOnly === false,
      JSON.stringify(env2.data.steps?.[0]).slice(0, 300),
    );
  }
  const env3 = ok('flow run --input-json', ['flow', 'run', 'desktop-check', '--dry-run', '--input-json', '{"visibleOnly":false,"withTree":true}']);
  if (env3) {
    check(
      'flow run --input-json',
      env3.data.steps?.[0]?.with?.visibleOnly === false && env3.data.steps?.[2]?.with?.withTree === true,
      JSON.stringify(env3.data.steps?.map((s) => s.with)).slice(0, 300),
    );
  }
  failWith('flow run unknown input', ['flow', 'run', 'desktop-check', '--dry-run', '--input', 'nope=1'], 'FLOW_INVALID');
  failWith('flow run unknown flow', ['flow', 'run', 'no-such-flow'], 'FLOW_NOT_FOUND');
}

// 6. real execution of the safe example flow --------------------------------------
let flowTraceId;
{
  const r = runAf(['flow', 'run', 'desktop-check']);
  if (r.parseError) record('flow run desktop-check', 'FAIL', r.parseError);
  else if (!r.env.ok) record('flow run desktop-check', 'FAIL', JSON.stringify(r.env.error).slice(0, 500));
  else {
    const d = r.env.data;
    flowTraceId = r.env.meta.traceId;
    const okAll = d.ok === true && Array.isArray(d.steps) && d.steps.length === 3 && d.steps.every((s) => s.ok === true);
    const out = d.outputs ?? {};
    const okOut = Array.isArray(out.windows) && typeof out.screenshot === 'string' && out.screenshot.length > 0;
    check(
      'flow run desktop-check (live)',
      okAll && okOut && typeof d.durationMs === 'number' && d.flowId === 'desktop-check',
      JSON.stringify({ steps: d.steps?.map((s) => ({ id: s.id, ok: s.ok, attempts: s.attempts })), outputs: Object.keys(out), durationMs: d.durationMs }).slice(0, 500),
    );
    if (!okAll || !okOut) {
      console.log('    detail:', JSON.stringify(d).slice(0, 900));
    }
  }
}

// trace.show should include step-level entries with source 'flow'
if (flowTraceId) {
  const env = ok('trace show includes flow step entries', ['trace', 'show', flowTraceId]);
  if (env) {
    const entries = env.data.entries ?? [];
    const flowSteps = entries.filter((e) => e.source === 'flow');
    check(
      'trace show includes flow step entries',
      flowSteps.length === 3 &&
        flowSteps.every((e) => e.traceId === flowTraceId && e.flowId === 'desktop-check' && typeof e.stepId === 'string') &&
        flowSteps.map((e) => e.stepId).join(',') === 'list-windows,screenshot,observe',
      JSON.stringify(entries.map((e) => ({ command: e.command, source: e.source, stepId: e.stepId }))).slice(0, 500),
    );
  }
}

// 7. custom packs: templates + save + when + expect + retry + onError + flow.call -----
const targetFile = join(packsRoot, 'target.txt');
writeFileSync(targetFile, 'hello flow\n', 'utf8');
const missingFile = join(packsRoot, 'does-not-exist.txt');

{
  const dir = writePack(
    'tpl-save',
    baseManifest('tpl-save', {
      inputs: [
        { name: 'target', type: 'path', required: true },
        { name: 'note', type: 'string', default: 'hello' },
        { name: 'timeoutMs', type: 'number', default: 5000 },
      ],
    }),
    [
      'steps:',
      '  - id: wait1',
      '    action: wait.for',
      '    with:',
      '      for: file',
      '      path: "{{ inputs.target }}"',
      '      timeoutMs: "{{ inputs.timeoutMs }}"',
      '    save:',
      '      foundPath: path',
      '      isFound: found',
      '      elapsed: elapsedMs',
      '  - id: wait2',
      '    action: wait.for',
      '    with:',
      '      for: file',
      '      path: "{{ steps.wait1.foundPath }}"',
      '      timeoutMs: 1000',
      '    when: "{{ steps.wait1.isFound }}"',
      '    save:',
      '      isFound: found',
      '    expect:',
      '      found: true',
      'outputs:',
      '  foundPath: "{{ steps.wait1.foundPath }}"',
      '  waited: "{{ steps.wait1.elapsed }}"',
      '  note: "{{ inputs.note }}"',
      '',
    ].join('\n'),
  );
  const saved = ok('save tpl-save pack', ['flow', 'save', dir]);
  if (saved) check('save tpl-save pack', saved.data.id === 'tpl-save', JSON.stringify(saved.data).slice(0, 300));

  // dry-run: defaults + declared input types resolved
  const dry = ok('tpl-save dry-run defaults', ['flow', 'run', 'tpl-save', '--dry-run', '--input', 'target=' + targetFile]);
  if (dry) {
    const s0 = dry.data.steps?.[0];
    check(
      'tpl-save dry-run defaults',
      s0?.with?.timeoutMs === 5000 && typeof s0?.with?.timeoutMs === 'number' && s0?.with?.path === targetFile,
      JSON.stringify(s0).slice(0, 400),
    );
    check(
      'tpl-save dry-run step placeholder',
      dry.data.steps?.[1]?.with?.path === '{{ steps.wait1.foundPath }}' && dry.data.steps?.[1]?.whenResult === 'deferred',
      JSON.stringify(dry.data.steps?.[1]).slice(0, 400),
    );
  }
  failWith('tpl-save missing required input', ['flow', 'run', 'tpl-save'], 'FLOW_INVALID');

  const run = ok('tpl-save live run', ['flow', 'run', 'tpl-save', '--input', 'target=' + targetFile, '--input', 'timeoutMs=4321', '--input', 'note=Hi']);
  if (run) {
    const d = run.data;
    check(
      'tpl-save live run',
      d.ok === true &&
        d.steps?.length === 2 &&
        d.steps.every((s) => s.ok) &&
        d.steps[1].skipped !== true &&
        d.outputs?.foundPath === targetFile &&
        typeof d.outputs?.waited === 'number' &&
        d.outputs?.note === 'Hi',
      JSON.stringify(d).slice(0, 700),
    );
  }
}

// expect failure -> EXECUTOR_ERROR with details.failedStep
{
  const dir = writePack(
    'expect-fail',
    baseManifest('expect-fail'),
    ['steps:', '  - id: s1', '    action: window.list', '    with: {}', '    expect:', '      count: -1', ''].join('\n'),
  );
  ok('save expect-fail pack', ['flow', 'save', dir]);
  const env = failWith('expect failure is EXECUTOR_ERROR', ['flow', 'run', 'expect-fail'], 'EXECUTOR_ERROR');
  if (env) {
    const err = env.error;
    check(
      'expect failure details',
      err.details?.flowId === 'expect-fail' && err.details?.failedStep === 's1' && Array.isArray(err.details?.steps) && err.details.steps[0]?.ok === false,
      JSON.stringify(err).slice(0, 600),
    );
  }
}

// retry: failing wait.for with retry.attempts=2 should report attempts 2
{
  const dir = writePack(
    'retry-fail',
    baseManifest('retry-fail'),
    [
      'steps:',
      '  - id: s1',
      '    action: wait.for',
      '    with:',
      '      for: file',
      `      path: ${JSON.stringify(missingFile)}`,
      '      timeoutMs: 30',
      '    retry:',
      '      attempts: 2',
      '      delayMs: 10',
      '',
    ].join('\n'),
  );
  ok('save retry-fail pack', ['flow', 'save', dir]);
  const r = runAf(['flow', 'run', 'retry-fail']);
  if (r.parseError) record('retry-fail attempts', 'FAIL', r.parseError);
  else if (r.env.ok) record('retry-fail attempts', 'FAIL', 'expected failure');
  else {
    const e = r.env.error;
    const step = e.details?.steps?.[0];
    check(
      'retry-fail attempts',
      e.details?.failedStep === 's1' && step?.ok === false && step?.attempts === 2,
      JSON.stringify(e).slice(0, 700),
    );
  }
}

// onError: continue -> flow ok, failed step recorded
{
  const dir = writePack(
    'continue-flow',
    baseManifest('continue-flow'),
    [
      'steps:',
      '  - id: s1',
      '    action: wait.for',
      '    with:',
      '      for: file',
      `      path: ${JSON.stringify(missingFile)}`,
      '      timeoutMs: 30',
      '    onError: continue',
      '  - id: s2',
      '    action: window.list',
      '    with: {}',
      '    when: true',
      '',
    ].join('\n'),
  );
  ok('save continue-flow pack', ['flow', 'save', dir]);
  const env = ok('onError continue', ['flow', 'run', 'continue-flow']);
  if (env) {
    const d = env.data;
    check(
      'onError continue',
      d.ok === true && d.steps?.[0]?.ok === false && typeof d.steps?.[0]?.error?.code === 'string' && d.steps?.[1]?.ok === true,
      JSON.stringify(d).slice(0, 700),
    );
  }
}

// when: false skips the step
{
  const dir = writePack(
    'when-skip',
    baseManifest('when-skip'),
    [
      'steps:',
      '  - id: s1',
      '    action: wait.for',
      '    with:',
      '      for: file',
      `      path: ${JSON.stringify(missingFile)}`,
      '      timeoutMs: 30',
      '    when: false',
      '  - id: s2',
      '    action: window.list',
      '    with: {}',
      '',
    ].join('\n'),
  );
  ok('save when-skip pack', ['flow', 'save', dir]);
  const env = ok('when false skips step', ['flow', 'run', 'when-skip']);
  if (env) {
    const d = env.data;
    check(
      'when false skips step',
      d.ok === true && d.steps?.[0]?.skipped === true && d.steps?.[0]?.ok === true && d.steps?.[1]?.ok === true,
      JSON.stringify(d.steps).slice(0, 500),
    );
  }
}

// flow.call parent/child + cycle detection
{
  const childDir = writePack(
    'child-flow',
    baseManifest('child-flow', { inputs: [{ name: 'target', type: 'path', required: true }], outputs: [{ name: 'found', value: '{{ steps.s1.found }}' }] }),
    [
      'steps:',
      '  - id: s1',
      '    action: wait.for',
      '    with:',
      '      for: file',
      '      path: "{{ inputs.target }}"',
      '      timeoutMs: 1000',
      'outputs:',
      '  found: "{{ steps.s1.found }}"',
      '',
    ].join('\n'),
  );
  ok('save child-flow', ['flow', 'save', childDir]);
  const parentDir = writePack(
    'parent-flow',
    baseManifest('parent-flow', { inputs: [{ name: 'target', type: 'path', required: true }] }),
    [
      'steps:',
      '  - id: call',
      '    action: flow.call',
      '    with:',
      '      flowId: child-flow',
      '      inputs:',
      '        target: "{{ inputs.target }}"',
      'outputs:',
      '  childFound: "{{ steps.call.outputs.found }}"',
      '',
    ].join('\n'),
  );
  ok('save parent-flow', ['flow', 'save', parentDir]);
  const env = ok('flow.call parent/child', ['flow', 'run', 'parent-flow', '--input', 'target=' + targetFile]);
  if (env) {
    check(
      'flow.call parent/child',
      env.data.ok === true && env.data.steps?.[0]?.ok === true && env.data.outputs?.childFound === true,
      JSON.stringify(env.data).slice(0, 600),
    );
  }
  const dry = ok('flow.call dry-run', ['flow', 'run', 'parent-flow', '--dry-run', '--input', 'target=' + targetFile]);
  if (dry) {
    check('flow.call dry-run', dry.data.dryRun === true && dry.data.steps?.[0]?.action === 'flow.call', JSON.stringify(dry.data).slice(0, 400));
  }
  failWith('flow.call missing callee input', ['flow', 'run', 'parent-flow', '--dry-run'], 'FLOW_INVALID');

  const aDir = writePack(
    'cycle-a',
    baseManifest('cycle-a'),
    ['steps:', '  - id: call', '    action: flow.call', '    with:', '      flowId: cycle-b', ''].join('\n'),
  );
  ok('save cycle-a', ['flow', 'save', aDir]);
  const bDir = writePack(
    'cycle-b',
    baseManifest('cycle-b'),
    ['steps:', '  - id: call', '    action: flow.call', '    with:', '      flowId: cycle-a', ''].join('\n'),
  );
  ok('save cycle-b', ['flow', 'save', bDir]);
  const cyc = failWith('flow.call cycle detected', ['flow', 'run', 'cycle-a'], 'FLOW_INVALID');
  if (cyc) check('flow.call cycle message', /cycle/i.test(cyc.error.message), cyc.error.message);
}

// 8. invalid pack validate path --------------------------------------------------
{
  const dir = writePack(
    'bad-pack',
    baseManifest('bad-pack'),
    [
      'steps:',
      '  - id: s1',
      '    action: window.list',
      '  - id: s1',
      '    action: no.such.command',
      '    save:',
      '      x: "a..b"',
      '',
    ].join('\n'),
  );
  const env = ok('flow validate bad dir', ['flow', 'validate', dir]);
  if (env) {
    check(
      'flow validate bad dir',
      env.data.valid === false && Array.isArray(env.data.errors) && env.data.errors.length >= 3,
      JSON.stringify(env.data).slice(0, 500),
    );
  }
  failWith('flow save invalid pack', ['flow', 'save', dir], 'FLOW_INVALID');
}

// 9. export / delete / import roundtrip -----------------------------------------
{
  const packFile = join(packsRoot, 'tpl-save.flowpack');
  const exp = ok('flow export tpl-save', ['flow', 'export', 'tpl-save', '-o', packFile]);
  if (exp) check('flow export tpl-save', exp.data.path === packFile && existsSync(packFile) && exp.data.bytes > 0, JSON.stringify(exp.data).slice(0, 300));
  const expDefault = ok('flow export default path', ['flow', 'export', 'desktop-check']);
  if (expDefault) {
    check('flow export default path', expDefault.data.path === join(flowsDir, 'desktop-check.flowpack') && existsSync(expDefault.data.path), JSON.stringify(expDefault.data).slice(0, 300));
  }
  const del = ok('flow delete tpl-save', ['flow', 'delete', 'tpl-save']);
  if (del) check('flow delete tpl-save', del.data.deleted === true && !existsSync(join(flowsDir, 'tpl-save')), JSON.stringify(del.data).slice(0, 300));
  failWith('flow delete missing', ['flow', 'delete', 'tpl-save'], 'FLOW_NOT_FOUND');
  failWith('flow export deleted', ['flow', 'export', 'tpl-save'], 'FLOW_NOT_FOUND');
  const imp = ok('flow import tpl-save.flowpack', ['flow', 'import', packFile]);
  if (imp) check('flow import tpl-save.flowpack', imp.data.imported === true && imp.data.id === 'tpl-save' && existsSync(join(flowsDir, 'tpl-save', 'flow.yaml')), JSON.stringify(imp.data).slice(0, 300));
  failWith('flow import duplicate without force', ['flow', 'import', packFile], 'USAGE_ERROR');
  const imp2 = ok('flow import --force', ['flow', 'import', packFile, '--force']);
  if (imp2) check('flow import --force', imp2.data.overwritten === true, JSON.stringify(imp2.data).slice(0, 300));
  const rerun = ok('imported flow runs', ['flow', 'run', 'tpl-save', '--input', 'target=' + targetFile]);
  if (rerun) check('imported flow runs', rerun.data.ok === true && rerun.data.outputs?.note === 'hello', JSON.stringify(rerun.data).slice(0, 400));

  // zip-slip archive (raw entry name with "..") must be rejected and must not write outside flowsDir
  const evilPath = join(packsRoot, 'evil.flowpack');
  writeFileSync(
    evilPath,
    makeRawZip([
      { name: 'escape-flow/manifest.json', data: JSON.stringify(baseManifest('escape-flow')) },
      { name: 'escape-flow/flow.yaml', data: 'steps:\n  - id: s1\n    action: window.list\n    with: {}\n' },
      { name: '../escape-marker.txt', data: 'escaped' },
    ]),
  );
  const r = runAf(['flow', 'import', evilPath]);
  const rejected = !r.parseError && r.env && r.env.ok === false;
  const marker = join(afHome, 'escape-marker.txt');
  const escaped = existsSync(marker) || existsSync(join(flowsDir, '..', 'escape-marker.txt')) || existsSync(join(flowsDir, 'escape-flow'));
  check(
    'zip-slip archive rejected',
    rejected && !escaped,
    rejected ? `unexpectedly extracted files (escaped=${escaped})` : JSON.stringify(r.env ?? r.parseError).slice(0, 400),
  );
  if (rejected) console.log(`    import error: ${r.env.error.code}: ${r.env.error.message}`);

  // absolute-path entry name is also rejected
  const absPath = join(packsRoot, 'abs-evil.flowpack');
  writeFileSync(
    absPath,
    makeRawZip([
      { name: 'manifest.json', data: JSON.stringify(baseManifest('abs-flow')) },
      { name: 'flow.yaml', data: 'steps:\n  - id: s1\n    action: window.list\n    with: {}\n' },
      { name: 'C:/Windows/Temp/escape-abs.txt', data: 'escaped' },
    ]),
  );
  const r2 = runAf(['flow', 'import', absPath]);
  check(
    'absolute-path zip entry rejected',
    !r2.parseError && r2.env && r2.env.ok === false,
    JSON.stringify(r2.env ?? r2.parseError).slice(0, 300),
  );
  if (!r2.parseError && r2.env && r2.env.ok === false) console.log(`    import error: ${r2.env.error.code}: ${r2.env.error.message}`);
}

// 10. flow.new --from-trace ------------------------------------------------------
{
  // Synthetic trace written directly to the daily trace file (same format as appendTrace).
  const traceId = 'trace-flow-new-test';
  const now = new Date();
  const pad = (n) => String(n).padStart(2, '0');
  const date = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  mkdirSync(join(afHome, 'traces'), { recursive: true });
  const entries = [
    { traceId, ts: new Date(now.getTime() - 5000).toISOString(), command: 'process.start', args: { path: 'C:\\Windows\\System32\\notepad.exe', args: ['a.txt'] }, ok: true, elapsedMs: 12 },
    { traceId, ts: new Date(now.getTime() - 4000).toISOString(), command: 'input.click', args: { x: 100, y: 200 }, ok: true, elapsedMs: 5 },
    { traceId, ts: new Date(now.getTime() - 3000).toISOString(), command: 'input.drag', args: { from: { x: 1, y: 2 }, to: { x: 3, y: 4 }, durationMs: 300 }, ok: true, elapsedMs: 9 },
    { traceId, ts: new Date(now.getTime() - 2000).toISOString(), command: 'screen.shot', args: {}, ok: true, elapsedMs: 30 },
    { traceId, ts: new Date(now.getTime() - 1500).toISOString(), command: 'trace.show', args: { traceId: 'x' }, ok: true, elapsedMs: 2 },
    { traceId, ts: new Date(now.getTime() - 1000).toISOString(), command: 'input.key', args: { key: 'a' }, ok: false, elapsedMs: 3 },
    { traceId, ts: new Date(now.getTime() - 500).toISOString(), command: 'window.list', args: {}, ok: true, elapsedMs: 4 },
  ];
  writeFileSync(join(afHome, 'traces', `${date}.jsonl`), entries.map((e) => JSON.stringify(e)).join('\n') + '\n', 'utf8');

  const env = ok('flow new --from-trace', ['flow', 'new', '--from-trace', traceId, '--id', 'traced-flow', '--name', 'Traced flow']);
  if (env) {
    const d = env.data;
    check(
      'flow new --from-trace',
      d.flowId === 'traced-flow' &&
        d.stepCount === 4 &&
        Array.isArray(d.steps) &&
        d.steps.map((s) => s.action).join(',') === 'process.start,input.click,input.drag,screen.shot' &&
        d.steps.map((s) => s.id).join(',') === 's1,s2,s3,s4' &&
        Array.isArray(d.skipped) &&
        d.skipped.some((s) => s.command === 'trace.show') &&
        d.skipped.some((s) => s.command === 'window.list') &&
        d.skipped.some((s) => s.command === 'input.key'),
      JSON.stringify(d).slice(0, 800),
    );
    check('flow new writes pack', existsSync(join(flowsDir, 'traced-flow', 'manifest.json')) && existsSync(join(flowsDir, 'traced-flow', 'flow.yaml')), 'missing files');
  }
  const show = ok('flow show traced-flow', ['flow', 'show', 'traced-flow']);
  if (show) {
    check(
      'flow new draft manifest + parsed steps',
      show.data.valid === true && show.data.manifest?.status === 'draft' && show.data.flow?.steps?.[1]?.action === 'input.click' && show.data.flow.steps[1].with?.x === 100,
      JSON.stringify({ valid: show.data.valid, status: show.data.manifest?.status, steps: show.data.flow?.steps }).slice(0, 500),
    );
  }
  failWith('flow new duplicate id', ['flow', 'new', '--from-trace', traceId, '--id', 'traced-flow'], 'USAGE_ERROR');
  failWith('flow new unknown trace', ['flow', 'new', '--from-trace', 'no-such-trace'], 'FLOW_NOT_FOUND');

  // derived id (no --id)
  const env2 = ok('flow new derived id', ['flow', 'new', '--from-trace', traceId]);
  if (env2) {
    check('flow new derived id', typeof env2.data.flowId === 'string' && /^[A-Za-z0-9][A-Za-z0-9._-]*$/.test(env2.data.flowId) && existsSync(join(flowsDir, env2.data.flowId, 'manifest.json')), JSON.stringify(env2.data).slice(0, 300));
  }
}

// --- cleanup: stop the temp daemon ------------------------------------------------
{
  const stop = runAf(['stop']);
  record('cleanup: stop temp daemon', stop.parseError ? 'FAIL' : stop.env?.ok ? 'PASS' : 'FAIL', stop.parseError ?? (stop.env?.ok ? '' : JSON.stringify(stop.env?.error).slice(0, 200)));
}

const passed = results.filter((r) => r.status === 'PASS').length;
const failed = results.filter((r) => r.status === 'FAIL').length;
const skipped = results.filter((r) => r.status === 'SKIP').length;
console.log(`\nSummary: ${passed} passed, ${failed} failed, ${skipped} skipped (AF_HOME=${afHome})`);
if (failed > 0) {
  for (const r of results.filter((x) => x.status === 'FAIL')) console.log(`  - ${r.name}: ${r.detail}`);
}
process.exit(failed > 0 ? 1 : 0);
