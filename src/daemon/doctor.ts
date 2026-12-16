import { existsSync, mkdirSync, readFileSync, unlinkSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { defaultConfig, detectAutoItPath, getDataDir, getPaths, loadConfig, type AfConfig } from '../config.js';

export interface DoctorCheck {
  name: string;
  ok: boolean;
  message: string;
  details?: unknown;
}

export interface DoctorDaemonInfo {
  ok: boolean;
  message: string;
  details?: unknown;
}

export interface DoctorReport {
  healthy: boolean;
  checks: DoctorCheck[];
  summary: {
    nodeVersion: string;
    autoItPath?: string;
    dataDir: string;
    configPath: string;
    daemon: DoctorDaemonInfo;
    executorScript: string;
    version?: string;
  };
}

export interface LocalFacts {
  nodeVersion: string;
  autoItPath?: string;
  autoItSource?: 'config' | 'detected' | 'none';
  dataDir: string;
  dataDirWritable: boolean;
  dataDirError?: string;
  configPath: string;
  configExists: boolean;
  configError?: string;
  config: AfConfig;
  executorScript: string;
  executorScriptExists: boolean;
}

/** Dispatch script path derived without importing the executor runtime. */
export function executorScriptPath(): string {
  return fileURLToPath(new URL('../../executor/dispatch.au3', import.meta.url));
}

function probeWritable(dir: string): { ok: boolean; error?: string } {
  const probe = join(dir, `.doctor-${process.pid}-${Date.now()}.tmp`);
  try {
    mkdirSync(dir, { recursive: true });
    writeFileSync(probe, 'ok', 'utf8');
    readFileSync(probe, 'utf8');
    unlinkSync(probe);
    return { ok: true };
  } catch (err) {
    try {
      if (existsSync(probe)) unlinkSync(probe);
    } catch {
      /* ignore */
    }
    return { ok: false, error: (err as Error).message };
  }
}

/** Collect everything doctor can inspect without a daemon (also used by the CLI fallback). */
export function collectLocalFacts(): LocalFacts {
  const paths = getPaths();
  let cfg: AfConfig;
  let configError: string | undefined;
  let configExists = false;
  try {
    configExists = existsSync(paths.configFile);
    cfg = loadConfig();
  } catch (err) {
    configError = (err as Error).message;
    cfg = defaultConfig();
    configExists = existsSync(paths.configFile);
  }
  const configuredAutoIt = cfg.autoItPath;
  const detected = configuredAutoIt || detectAutoItPath();
  let autoItSource: LocalFacts['autoItSource'] = 'none';
  if (configuredAutoIt) autoItSource = 'config';
  else if (detected) autoItSource = 'detected';
  const dataDir = getDataDir();
  const writable = probeWritable(dataDir);
  const script = executorScriptPath();
  return {
    nodeVersion: process.versions.node,
    autoItPath: detected,
    autoItSource,
    dataDir,
    dataDirWritable: writable.ok,
    dataDirError: writable.error,
    configPath: paths.configFile,
    configExists,
    configError,
    config: cfg,
    executorScript: script,
    executorScriptExists: existsSync(script),
  };
}

/** Turn local facts + daemon status into the structured doctor report. */
export function buildDoctorReport(facts: LocalFacts, daemon: DoctorDaemonInfo, version?: string): DoctorReport {
  const checks: DoctorCheck[] = [];

  const nodeMajor = Number(String(facts.nodeVersion).split('.')[0]);
  checks.push({
    name: 'node',
    ok: Number.isFinite(nodeMajor) && nodeMajor >= 22,
    message: `Node v${facts.nodeVersion}${Number.isFinite(nodeMajor) && nodeMajor >= 22 ? '' : ' (requires >= 22)'}`,
    details: { version: facts.nodeVersion, required: '>=22' },
  });

  checks.push({
    name: 'autoItPath',
    ok: Boolean(facts.autoItPath && existsSync(facts.autoItPath)),
    message: facts.autoItPath
      ? existsSync(facts.autoItPath)
        ? `AutoIt3.exe found (${facts.autoItSource}): ${facts.autoItPath}`
        : `AutoIt3.exe not found at: ${facts.autoItPath}`
      : 'AutoIt3.exe not found; set config autoItPath or env AF_AUTOIT',
    details: { path: facts.autoItPath ?? null, source: facts.autoItSource ?? 'none' },
  });

  checks.push({
    name: 'dataDirWritable',
    ok: facts.dataDirWritable,
    message: facts.dataDirWritable ? `Data directory writable: ${facts.dataDir}` : `Data directory not writable: ${facts.dataDir}`,
    details: { path: facts.dataDir, ...(facts.dataDirError ? { error: facts.dataDirError } : {}) },
  });

  checks.push({
    name: 'config',
    ok: !facts.configError,
    message: facts.configError
      ? `config.json is invalid: ${facts.configError}`
      : facts.configExists
        ? `config.json readable: ${facts.configPath}`
        : `config.json not present (defaults in use): ${facts.configPath}`,
    details: { path: facts.configPath, exists: facts.configExists, ...(facts.configError ? { error: facts.configError } : {}) },
  });

  checks.push({
    name: 'executorScript',
    ok: facts.executorScriptExists,
    message: facts.executorScriptExists
      ? `Executor script present: ${facts.executorScript}`
      : `Executor script missing: ${facts.executorScript}`,
    details: { path: facts.executorScript },
  });

  checks.push({
    name: 'daemon',
    ok: daemon.ok,
    message: daemon.message,
    ...(daemon.details !== undefined ? { details: daemon.details } : {}),
  });

  return {
    healthy: checks.every((c) => c.ok),
    checks,
    summary: {
      nodeVersion: facts.nodeVersion,
      autoItPath: facts.autoItPath,
      dataDir: facts.dataDir,
      configPath: facts.configPath,
      daemon,
      executorScript: facts.executorScript,
      ...(version ? { version } : {}),
    },
  };
}
