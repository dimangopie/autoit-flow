import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';

/** Resolve the data directory. `AF_HOME` overrides the default `%APPDATA%\autoit-flow`. */
export function getDataDir(): string {
  if (process.env.AF_HOME) return process.env.AF_HOME;
  const appData = process.env.APPDATA || join(homedir(), 'AppData', 'Roaming');
  return join(appData, 'autoit-flow');
}

export interface AfPaths {
  dataDir: string;
  configFile: string;
  daemonFile: string;
  tracesDir: string;
  flowsDir: string;
  templatesDir: string;
  modelsDir: string;
  logsDir: string;
  screenshotsDir: string;
}

export function getPaths(): AfPaths {
  const dataDir = getDataDir();
  return {
    dataDir,
    configFile: join(dataDir, 'config.json'),
    daemonFile: join(dataDir, 'daemon.json'),
    tracesDir: join(dataDir, 'traces'),
    flowsDir: join(dataDir, 'flows'),
    templatesDir: join(dataDir, 'templates'),
    modelsDir: join(dataDir, 'models'),
    logsDir: join(dataDir, 'logs'),
    screenshotsDir: join(dataDir, 'screenshots'),
  };
}

export function ensureDataDirs(): AfPaths {
  const p = getPaths();
  for (const d of [p.dataDir, p.tracesDir, p.flowsDir, p.templatesDir, p.modelsDir, p.logsDir, p.screenshotsDir]) {
    mkdirSync(d, { recursive: true });
  }
  return p;
}

/** Locate AutoIt3.exe: env override, then common install paths. */
export function detectAutoItPath(): string | undefined {
  if (process.env.AF_AUTOIT) return process.env.AF_AUTOIT;
  const local = process.env.LOCALAPPDATA || join(homedir(), 'AppData', 'Local');
  const candidates = [
    join(local, 'Programs', 'AutoIt3', 'AutoIt3.exe'),
    'C:\\Program Files (x86)\\AutoIt3\\AutoIt3.exe',
    'C:\\Program Files\\AutoIt3\\AutoIt3.exe',
  ];
  return candidates.find((c) => existsSync(c));
}

export interface AfConfig {
  autoItPath?: string;
  daemonPort?: number;
  defaultTimeoutMs: number;
  permissions: {
    l2Allowlist: string[];
  };
  observe: {
    uia: { enabled: boolean; view: 'control' | 'raw'; maxDepth: number; maxNodes: number; timeoutMs: number };
    ocr: { enabled: boolean };
    detect: { enabled: boolean; minConf: number; nmsIou: number; maxResults: number };
  };
}

export function defaultConfig(): AfConfig {
  return {
    daemonPort: 4123,
    defaultTimeoutMs: 10000,
    permissions: { l2Allowlist: [] },
    observe: {
      uia: { enabled: true, view: 'control', maxDepth: 8, maxNodes: 500, timeoutMs: 3000 },
      ocr: { enabled: false },
      detect: { enabled: false, minConf: 0.3, nmsIou: 0.45, maxResults: 50 },
    },
  };
}

export function loadConfig(): AfConfig {
  const p = ensureDataDirs();
  if (!existsSync(p.configFile)) return defaultConfig();
  const raw = JSON.parse(readFileSync(p.configFile, 'utf8')) as Partial<AfConfig>;
  const def = defaultConfig();
  return {
    ...def,
    ...raw,
    permissions: { ...def.permissions, ...(raw.permissions ?? {}) },
    observe: {
      uia: { ...def.observe.uia, ...(raw.observe?.uia ?? {}) },
      ocr: { ...def.observe.ocr, ...(raw.observe?.ocr ?? {}) },
      detect: { ...def.observe.detect, ...(raw.observe?.detect ?? {}) },
    },
  };
}

export function saveConfig(cfg: AfConfig): void {
  const p = ensureDataDirs();
  writeFileSync(p.configFile, JSON.stringify(cfg, null, 2), 'utf8');
}

export function resolveAutoItPath(cfg: AfConfig): string {
  const p = cfg.autoItPath || detectAutoItPath();
  if (!p) throw new Error('AutoIt3.exe not found; set config.autoItPath or env AF_AUTOIT');
  return p;
}
