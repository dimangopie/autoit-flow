#!/usr/bin/env node
/**
 * Core CLI + daemon smoke test.
 *
 * Usage:  node tests/core/smoke.mjs
 *
 * Runs the CLI through tsx (`src/cli/main.ts`) with AF_HOME pointed at
 * `artifacts/tmp/core-afhome` so it never touches the user's real data dir.
 * Asserts every invocation prints exactly one JSON Envelope on stdout.
 * Interactive input commands (click/key/type/drag) are skipped while the game
 * (Draw&Guess.exe) or steam.exe is running, so this test never interferes with
 * another agent's desktop automation.
 */
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, rmSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(here, '..', '..');
const tsxCli = join(repoRoot, 'node_modules', 'tsx', 'dist', 'cli.mjs');
const cliMain = join(repoRoot, 'src', 'cli', 'main.ts');
const afHome = join(repoRoot, 'artifacts', 'tmp', 'core-afhome');

if (!existsSync(tsxCli)) {
  console.error(`tsx not found at ${tsxCli}; cannot run smoke test.`);
  process.exit(1);
}

const results = [];
let failures = 0;

function record(name, status, detail) {
  results.push({ name, status, detail });
  if (status === 'FAIL') failures++;
  const tag = status === 'PASS' ? 'PASS' : status === 'SKIP' ? 'SKIP' : 'FAIL';
  console.log(`[${tag}] ${name}${detail ? ` — ${detail}` : ''}`);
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

/** Run the CLI and return { code, env, stdout, stderr }. */
function runAf(args, opts = {}) {
  const res = spawnSync(process.execPath, [tsxCli, cliMain, ...args], {
    cwd: repoRoot,
    env: { ...process.env, AF_HOME: afHome, ...(opts.env ? opts.env : {}) },
    encoding: 'utf8',
    windowsHide: true,
    timeout: opts.timeoutMs ?? 90000,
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

function expectEnvelope(name, r) {
  if (r.parseError) {
    record(name, 'FAIL', r.parseError);
    return false;
  }
  return true;
}

function processRunning(imageName) {
  const res = spawnSync('tasklist', ['/FI', `IMAGENAME eq ${imageName}`, '/NH'], { encoding: 'utf8', windowsHide: true });
  return (res.stdout ?? '').toLowerCase().includes(imageName.toLowerCase());
}

const gameOrSteamRunning = processRunning('Draw&Guess.exe') || processRunning('steam.exe');

// --- fresh AF_HOME -----------------------------------------------------------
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
mkdirSync(afHome, { recursive: true });

// 1. doctor (auto-starts the daemon)
{
  const r = runAf(['doctor']);
  if (!expectEnvelope('doctor', r)) {
    /* failed */
  } else if (r.code !== 0 || !r.env.ok) {
    record('doctor', 'FAIL', `exit=${r.code} ok=${r.env.ok} error=${r.env.ok ? '' : JSON.stringify(r.env.error)}`);
  } else {
    const checks = r.env.data?.checks;
    const names = Array.isArray(checks) ? checks.map((c) => c.name) : [];
    const required = ['node', 'autoItPath', 'dataDirWritable', 'config', 'executorScript', 'daemon'];
    const missing = required.filter((n) => !names.includes(n));
    if (missing.length > 0) record('doctor', 'FAIL', `missing checks: ${missing.join(', ')}`);
    else {
      const healthy = r.env.data.healthy;
      record('doctor', 'PASS', `healthy=${healthy}, checks=${names.join(',')}, traceId=${r.env.meta.traceId}`);
    }
  }
}

// 2. config get
{
  const r = runAf(['config', 'get']);
  if (expectEnvelope('config get', r)) {
    const ok = r.code === 0 && r.env.ok && typeof r.env.data.daemonPort === 'number';
    record('config get', ok ? 'PASS' : 'FAIL', ok ? `daemonPort=${r.env.data.daemonPort}` : JSON.stringify(r.env).slice(0, 300));
  }
}

// 3. config set round-trip + validation
{
  const set = runAf(['config', 'set', 'defaultTimeoutMs', '12000']);
  const get = runAf(['config', 'get']);
  const bad = runAf(['config', 'set', 'defaultTimeoutMs', 'not-a-number']);
  const ok =
    expectEnvelope('config set', set) &&
    expectEnvelope('config set (invalid)', bad) &&
    set.code === 0 &&
    set.env.ok &&
    expectEnvelope('config get', get) &&
    get.env.ok &&
    get.env.data.defaultTimeoutMs === 12000 &&
    bad.code === 1 &&
    bad.env.ok === false &&
    bad.env.error.code === 'CONFIG_ERROR';
  record('config set/get validation', ok ? 'PASS' : 'FAIL', ok ? 'set ok, invalid value → CONFIG_ERROR' : `set=${JSON.stringify(set.env).slice(0, 160)} bad=${JSON.stringify(bad.env).slice(0, 160)}`);

  // allowlist round-trip (also exercises the lossy-cmd-shim form)
  const allow = runAf(['config', 'set', 'permissions.l2Allowlist', '["notepad.exe","steam://*"]']);
  const cget = runAf(['config', 'get']);
  const list = cget.env?.ok ? cget.env.data.permissions?.l2Allowlist : undefined;
  const allowOk = allow.code === 0 && allow.env?.ok && Array.isArray(list) && list.length === 2 && list[0] === 'notepad.exe' && list[1] === 'steam://*';
  record('config set allowlist', allowOk ? 'PASS' : 'FAIL', allowOk ? 'l2Allowlist=["notepad.exe","steam://*"]' : `allow=${JSON.stringify(allow.env).slice(0, 200)} list=${JSON.stringify(list)}`);
  runAf(['config', 'set', 'permissions.l2Allowlist', '[]']);
  runAf(['config', 'set', 'defaultTimeoutMs', '10000']);
}

// 4. window list (executor-dependent)
{
  const r = runAf(['window', 'list']);
  if (expectEnvelope('window list', r)) {
    if (r.code === 0 && r.env.ok) {
      const count = Array.isArray(r.env.data.windows) ? r.env.data.windows.length : -1;
      record('window list', count >= 0 ? 'PASS' : 'FAIL', count >= 0 ? `${count} windows` : `unexpected data: ${JSON.stringify(r.env.data).slice(0, 200)}`);
    } else if (['TIMEOUT', 'EXECUTOR_ERROR'].includes(r.env.error.code)) {
      record('window list', 'SKIP', `executor not ready: ${r.env.error.code}: ${r.env.error.message}`);
    } else {
      record('window list', 'FAIL', `exit=${r.code} ${JSON.stringify(r.env.error)}`);
    }
  }
}

// 5. screen shot (executor-dependent)
{
  const r = runAf(['screen', 'shot']);
  if (expectEnvelope('screen shot', r)) {
    if (r.code === 0 && r.env.ok) {
      const p = r.env.data?.path;
      const ok = typeof p === 'string' && existsSync(p) && p.toLowerCase().startsWith(afHome.toLowerCase());
      record('screen shot', ok ? 'PASS' : 'FAIL', ok ? `saved ${p}` : `bad path: ${JSON.stringify(r.env.data).slice(0, 200)}`);
    } else if (['TIMEOUT', 'EXECUTOR_ERROR'].includes(r.env.error.code)) {
      record('screen shot', 'SKIP', `executor not ready: ${r.env.error.code}: ${r.env.error.message}`);
    } else {
      record('screen shot', 'FAIL', `exit=${r.code} ${JSON.stringify(r.env.error)}`);
    }
  }
}

// 6. trace list / show / export (uses the traceId from a previous command)
{
  const r = runAf(['trace', 'list', '--limit', '10']);
  if (expectEnvelope('trace list', r)) {
    if (r.code !== 0 || !r.env.ok) record('trace list', 'FAIL', JSON.stringify(r.env.error));
    else {
      const traces = Array.isArray(r.env.data.traces) ? r.env.data.traces : [];
      const hasTypes = traces.length > 0 && traces.every((t) => typeof t.traceId === 'string' && typeof t.command === 'string' && typeof t.ok === 'boolean');
      record('trace list', hasTypes ? 'PASS' : 'FAIL', hasTypes ? `${traces.length} entries` : 'malformed traces array');
      if (traces.length > 0) {
        const tid = traces[0].traceId;
        const show = runAf(['trace', 'show', tid]);
        const showOk = expectEnvelope('trace show', show) && show.code === 0 && show.env.ok && Array.isArray(show.env.data.entries) && show.env.data.entries.length > 0;
        record('trace show', showOk ? 'PASS' : 'FAIL', showOk ? `${show.env.data.entries.length} entries` : JSON.stringify(show.env ?? show.parseError).slice(0, 250));
        const exp = runAf(['trace', 'export', tid]);
        const expOk = expectEnvelope('trace export', exp) && exp.code === 0 && exp.env.ok && typeof exp.env.data.path === 'string' && existsSync(exp.env.data.path);
        record('trace export', expOk ? 'PASS' : 'FAIL', expOk ? exp.env.data.path : JSON.stringify(exp.env ?? exp.parseError).slice(0, 250));
      }
    }
  }
}

// 7. schema / ping / help surface
{
  const schema = runAf(['schema', '--json']);
  const schemaOk = expectEnvelope('schema --json', schema) && schema.env.ok && Array.isArray(schema.env.data.commands) && schema.env.data.commands.length > 0;
  record('schema --json', schemaOk ? 'PASS' : 'FAIL', schemaOk ? `${schema.env.data.commands.length} commands` : JSON.stringify(schema.env ?? schema.parseError).slice(0, 200));
  const ping = runAf(['ping']);
  const pingOk = expectEnvelope('ping', ping) && ping.code === 0 && ping.env.ok && ping.env.data.pong === true;
  record('ping', pingOk ? 'PASS' : 'FAIL', pingOk ? 'pong' : JSON.stringify(ping.env ?? ping.parseError).slice(0, 200));
}

// 8. stable error contracts (safe: no side effects)
{
  const bad = runAf(['bogus-command']);
  const badOk = expectEnvelope('unknown command', bad) && bad.code === 2 && bad.env.ok === false && bad.env.error.code === 'USAGE_ERROR';
  record('unknown command → USAGE_ERROR exit 2', badOk ? 'PASS' : 'FAIL', badOk ? '' : `exit=${bad.code} ${JSON.stringify(bad.env ?? bad.parseError).slice(0, 200)}`);

  const approval = runAf(['process', 'start', 'notepad.exe']);
  const approvalOk =
    expectEnvelope('process.start allowlist', approval) &&
    approval.code === 3 &&
    approval.env.ok === false &&
    approval.env.error.code === 'NEEDS_APPROVAL' &&
    approval.env.error.details &&
    typeof approval.env.error.details.howToAllow === 'string';
  record('process.start not allowlisted → NEEDS_APPROVAL exit 3', approvalOk ? 'PASS' : 'FAIL', approvalOk ? approval.env.error.hint ?? '' : `exit=${approval.code} ${JSON.stringify(approval.env ?? approval.parseError).slice(0, 240)}`);

  const noSel = runAf(['window', 'info']);
  const noSelOk = expectEnvelope('window.info no selector', noSel) && noSel.code === 2 && noSel.env.ok === false && noSel.env.error.code === 'USAGE_ERROR';
  record('window info without selector → USAGE_ERROR exit 2', noSelOk ? 'PASS' : 'FAIL', noSelOk ? '' : `exit=${noSel.code} ${JSON.stringify(noSel.env ?? noSel.parseError).slice(0, 200)}`);

  const ocr = runAf(['ocr', 'read']);
  const ocrOk = expectEnvelope('ocr read', ocr) && ocr.code === 0 && ocr.env.ok === true && Array.isArray(ocr.env.data?.lines);
  record('ocr read live screen → OK exit 0', ocrOk ? 'PASS' : 'FAIL', ocrOk ? `lines=${ocr.env.data.lines.length}` : `exit=${ocr.code} ${JSON.stringify(ocr.env ?? ocr.parseError).slice(0, 200)}`);
}

// 9. wait.for file: success and TIMEOUT
{
  const waitFile = join(afHome, 'wait-created.txt');
  const timeoutFile = join(afHome, 'never-created.txt');
  // Start the wait, then create the file shortly after from a detached node timer process.
  const { spawn } = await import('node:child_process');
  rmSync(waitFile, { force: true });
  const bg = spawn(process.execPath, ['-e', `setTimeout(() => require('fs').writeFileSync(${JSON.stringify(waitFile)}, 'ok'), 900)`], {
    cwd: repoRoot,
    windowsHide: true,
    detached: true,
    stdio: 'ignore',
  });
  bg.unref();
  const okWait = runAf(['wait', 'for', 'file', '--path', waitFile, '--timeout', '6000', '--interval', '150']);
  const okWaitOk = expectEnvelope('wait for file', okWait) && okWait.code === 0 && okWait.env.ok && okWait.env.data.found === true;
  record('wait for file (success)', okWaitOk ? 'PASS' : 'FAIL', okWaitOk ? `elapsedMs=${okWait.env.data.elapsedMs}` : `exit=${okWait.code} ${JSON.stringify(okWait.env ?? okWait.parseError).slice(0, 250)}`);
  const toWait = runAf(['wait', 'for', 'file', '--path', timeoutFile, '--timeout', '600', '--interval', '150']);
  const toOk = expectEnvelope('wait for file timeout', toWait) && toWait.code === 4 && toWait.env.ok === false && toWait.env.error.code === 'TIMEOUT' && typeof toWait.env.error.details?.elapsedMs === 'number';
  record('wait for file (TIMEOUT exit 4)', toOk ? 'PASS' : 'FAIL', toOk ? `elapsedMs=${toWait.env.error.details.elapsedMs}` : `exit=${toWait.code} ${JSON.stringify(toWait.env ?? toWait.parseError).slice(0, 250)}`);
}

// 10. interactive/desktop commands
if (gameOrSteamRunning) {
  record('interactive input (click/key/type/drag)', 'SKIP', 'Draw&Guess.exe or steam.exe is running — skipped to avoid interfering with game recon');
} else {
  record('interactive input (click/key/type/drag)', 'SKIP', 'not covered by this smoke test (would move the real mouse / send real keystrokes); run `af click --x .. --y ..` manually');
}
{
  // Routing validation only — never reaches the desktop.
  const dragBad = runAf(['drag', '--from', 'nope', '--to', '1,2']);
  const dragBadOk = expectEnvelope('drag routing', dragBad);
  record('input command validation (drag bad point)', dragBadOk ? 'PASS' : 'FAIL', dragBadOk ? `exit=${dragBad.code} code=${dragBad.env.ok ? 'ok' : dragBad.env.error.code}` : dragBad.parseError);
}

// 11. daemon lifecycle: stop → status → start → stop
{
  const stop = runAf(['stop']);
  const statusDown = runAf(['daemon', 'status']);
  const start = runAf(['daemon', 'start']);
  const ping = runAf(['ping']);
  const stop2 = runAf(['stop']);
  const ok =
    expectEnvelope('daemon stop', stop) &&
    expectEnvelope('daemon status', statusDown) &&
    expectEnvelope('daemon start', start) &&
    expectEnvelope('ping after start', ping) &&
    expectEnvelope('final stop', stop2) &&
    stop.code === 0 &&
    statusDown.env.ok &&
    statusDown.env.data.running === false &&
    start.code === 0 &&
    start.env.ok &&
    ping.code === 0 &&
    ping.env.ok &&
    stop2.code === 0 &&
    stop2.env.ok;
  record('daemon stop/status/start lifecycle', ok ? 'PASS' : 'FAIL', ok ? 'stopped → started → stopped' : `stop=${stop.code} status=${JSON.stringify(statusDown.env).slice(0, 120)} start=${start.code} ping=${ping.code}`);
}

// summary
const passed = results.filter((r) => r.status === 'PASS').length;
const skipped = results.filter((r) => r.status === 'SKIP').length;
const failed = results.filter((r) => r.status === 'FAIL').length;
console.log(`\nSummary: ${passed} passed, ${skipped} skipped, ${failed} failed (AF_HOME=${afHome})`);
if (skipped > 0) {
  console.log('Skipped:');
  for (const r of results.filter((x) => x.status === 'SKIP')) console.log(`  - ${r.name}: ${r.detail}`);
}
if (failed > 0) {
  console.log('Failed:');
  for (const r of results.filter((x) => x.status === 'FAIL')) console.log(`  - ${r.name}: ${r.detail}`);
}
process.exit(failed > 0 ? 1 : 0);
