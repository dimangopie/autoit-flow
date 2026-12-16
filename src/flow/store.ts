/**
 * Flow pack store: <flowsDir>/<id>/ (manifest.json + flow.yaml + optional templates/, README.md).
 * Handles load/validate, list, save-from-dir, import/export .flowpack, and delete.
 */
import {
  copyFileSync,
  existsSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  rmSync,
  statSync,
  writeFileSync,
} from 'node:fs';
import { dirname, isAbsolute, join, relative, resolve, sep } from 'node:path';
import { ensureDataDirs, getPaths } from '../config.js';
import { AfError } from '../shared/errors.js';
import type { FlowSummary } from '../shared/types.js';
import {
  isValidFlowId,
  validatePackTexts,
  type FlowDocument,
  type FlowIssue,
  type FlowManifest,
} from './manifest.js';
import { extractFlowpack, listFilesRecursive, readFlowpack, writeFlowpackDir } from './pack.js';

export interface StoredFlow {
  id: string;
  dir: string;
  valid: boolean;
  errors: FlowIssue[];
  warnings: FlowIssue[];
  manifest?: FlowManifest;
  flow?: FlowDocument;
  manifestText?: string;
  flowText?: string;
  /** All files in the pack directory (relative, "/"-separated, sorted). */
  files: string[];
  /** Files under templates/ (relative, "/"-separated, sorted). */
  templates: string[];
}

export interface ValidStoredFlow extends StoredFlow {
  manifest: FlowManifest;
  flow: FlowDocument;
}

export interface StoredFlowListEntry extends FlowSummary {
  valid: boolean;
  errorCount: number;
  errors: FlowIssue[];
  warnings: FlowIssue[];
}

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

/** Absolute directory for a stored flow id; throws FLOW_INVALID for unsafe ids. */
export function flowDirFor(id: unknown): string {
  if (!isValidFlowId(id)) {
    throw new AfError('FLOW_INVALID', `Invalid flow id ${JSON.stringify(id)}`, {
      hint: 'Flow ids are 1-80 characters of letters, digits, ".", "_" or "-", start with a letter or digit, and must not contain "..".',
      details: { id },
    });
  }
  return join(getPaths().flowsDir, id);
}

export function storedFlowExists(id: string): boolean {
  if (!isValidFlowId(id)) return false;
  try {
    return existsSync(flowDirFor(id));
  } catch {
    return false;
  }
}

function readTextIfExists(file: string): string | undefined {
  try {
    if (!existsSync(file)) return undefined;
    return readFileSync(file, 'utf8');
  } catch {
    return undefined;
  }
}

/** Read + validate a stored flow directory. Does not throw for missing/invalid content (except bad ids). */
export function readStoredFlow(id: string, actions: readonly string[]): StoredFlow {
  const dir = flowDirFor(id);
  const manifestText = readTextIfExists(join(dir, 'manifest.json'));
  const flowText = readTextIfExists(join(dir, 'flow.yaml')) ?? readTextIfExists(join(dir, 'flow.yml'));
  const validation = validatePackTexts(manifestText, flowText, actions, { expectedId: id });
  const files = existsSync(dir) ? listFilesRecursive(dir) : [];
  return {
    id,
    dir,
    valid: validation.valid,
    errors: validation.errors,
    warnings: validation.warnings,
    ...(validation.manifest ? { manifest: validation.manifest } : {}),
    ...(validation.flow ? { flow: validation.flow } : {}),
    ...(manifestText !== undefined ? { manifestText } : {}),
    ...(flowText !== undefined ? { flowText } : {}),
    files,
    templates: files.filter((f) => f.startsWith('templates/')),
  };
}

function issueSummary(errors: FlowIssue[]): string {
  const first = errors[0];
  if (!first) return 'unknown validation error';
  return `${first.path}: ${first.message}`;
}

/** Load a stored flow; throws FLOW_NOT_FOUND / FLOW_INVALID with structured details. */
export function loadStoredFlow(id: string, actions: readonly string[]): ValidStoredFlow {
  const dir = flowDirFor(id);
  if (!existsSync(dir)) {
    throw new AfError('FLOW_NOT_FOUND', `Flow not found: ${id}`, {
      hint: 'Run `af flow list` to see stored flows, or `af flow save <dir>` to add one.',
      details: { id, path: dir },
    });
  }
  const stored = readStoredFlow(id, actions);
  if (!stored.valid || !stored.manifest || !stored.flow) {
    throw new AfError(
      'FLOW_INVALID',
      `Flow "${id}" is invalid: ${issueSummary(stored.errors)}${stored.errors.length > 1 ? ` (+${stored.errors.length - 1} more)` : ''}`,
      {
        hint: `Run \`af flow show ${id}\` or \`af flow validate ${id}\` for the full list of errors.`,
        details: { id, path: dir, errors: stored.errors, warnings: stored.warnings },
      },
    );
  }
  return stored as ValidStoredFlow;
}

export interface ListFlowsOptions {
  status?: 'active' | 'draft';
  tags?: string[];
}

/** List stored flows; invalid packs are still listed (with valid: false) unless filtered out by status. */
export function listStoredFlows(actions: readonly string[], opts: ListFlowsOptions = {}): StoredFlowListEntry[] {
  const flowsDir = getPaths().flowsDir;
  if (!existsSync(flowsDir)) return [];
  let names: string[];
  try {
    names = readdirSync(flowsDir);
  } catch {
    return [];
  }
  const wantedTags = opts.tags ?? [];
  const out: StoredFlowListEntry[] = [];
  for (const name of names) {
    if (!isValidFlowId(name)) continue;
    const full = join(flowsDir, name);
    try {
      if (!statSync(full).isDirectory()) continue;
    } catch {
      continue;
    }
    const stored = readStoredFlow(name, actions);
    const manifest = stored.manifest;
    if (opts.status !== undefined) {
      if (manifest?.status !== opts.status) continue;
    }
    if (wantedTags.length > 0) {
      const tags = manifest?.tags ?? [];
      if (!wantedTags.every((t) => tags.includes(t))) continue;
    }
    const summary: FlowSummary = manifest
      ? {
          id: manifest.id,
          name: manifest.name,
          version: manifest.version,
          status: manifest.status,
          ...(manifest.description !== undefined ? { description: manifest.description } : {}),
          ...(manifest.tags.length ? { tags: manifest.tags } : {}),
        }
      : {
          // Unreadable/invalid manifest: fall back to the directory name so it still shows up.
          id: name,
          name: name,
          version: '0.0.0',
          status: 'draft',
        };
    out.push({
      ...summary,
      valid: stored.valid,
      errorCount: stored.errors.length,
      errors: stored.errors,
      warnings: stored.warnings,
    });
  }
  return out.sort((a, b) => a.id.localeCompare(b.id));
}

function isSameOrInside(parent: string, child: string): boolean {
  const rel = relative(parent, child);
  return rel === '' || (!rel.startsWith('..') && !isAbsolute(rel));
}

export interface SaveFlowResult {
  id: string;
  path: string;
  files: string[];
  overwritten: boolean;
  manifest: FlowManifest;
}

/** Validate a pack directory and copy it into the store as <flowsDir>/<id>/. */
export function saveStoredFlowFromDir(
  sourceDir: string,
  opts: { force?: boolean; draft?: boolean; actions: readonly string[] },
): SaveFlowResult {
  const src = resolve(sourceDir);
  if (!existsSync(src)) {
    throw new AfError('FLOW_INVALID', `Flow source directory not found: ${src}`, {
      hint: 'Pass a directory containing manifest.json and flow.yaml, e.g. `af flow save ./examples/flows/demo`.',
      details: { dir: src },
    });
  }
  if (!statSync(src).isDirectory()) {
    throw new AfError('FLOW_INVALID', `Flow source path is not a directory: ${src}`, {
      hint: 'Use `af flow import <file.flowpack>` for a .flowpack archive.',
      details: { dir: src },
    });
  }
  const manifestText = readTextIfExists(join(src, 'manifest.json'));
  const flowText = readTextIfExists(join(src, 'flow.yaml')) ?? readTextIfExists(join(src, 'flow.yml'));
  const validation = validatePackTexts(manifestText, flowText, opts.actions);
  if (!validation.valid || !validation.manifest) {
    throw new AfError(
      'FLOW_INVALID',
      `Flow pack validation failed: ${issueSummary(validation.errors)}${validation.errors.length > 1 ? ` (+${validation.errors.length - 1} more)` : ''}`,
      {
        hint: `Run \`af flow validate ${src}\` for the full list of errors.`,
        details: { dir: src, errors: validation.errors, warnings: validation.warnings },
      },
    );
  }
  const manifest = validation.manifest;
  const id = manifest.id;
  const dest = flowDirFor(id);
  const destExists = existsSync(dest);
  if (destExists && opts.force !== true) {
    throw new AfError('USAGE_ERROR', `Flow "${id}" already exists in the store`, {
      hint: `Use --force to overwrite it, or \`af flow delete ${id}\` first.`,
      details: { id, path: dest },
    });
  }
  if (isSameOrInside(src, dest) || isSameOrInside(dest, src)) {
    throw new AfError('USAGE_ERROR', `Refusing to save flow "${id}": source directory and destination overlap`, {
      hint: 'The source directory must not be (or contain) the destination under <dataDir>/flows.',
      details: { id, dir: src, path: dest },
    });
  }

  const files = listFilesRecursive(src);
  if (destExists) rmSync(dest, { recursive: true, force: true });
  mkdirSync(dest, { recursive: true });
  for (const rel of files) {
    const target = join(dest, ...rel.split('/'));
    mkdirSync(dirname(target), { recursive: true });
    copyFileSync(join(src, ...rel.split('/')), target);
  }

  const savedManifest: FlowManifest = opts.draft === true ? { ...manifest, status: 'draft' } : manifest;
  if (opts.draft === true && manifest.status !== 'draft') {
    writeFileSync(join(dest, 'manifest.json'), `${JSON.stringify(savedManifest, null, 2)}\n`, 'utf8');
  }
  return { id, path: dest, files, overwritten: destExists, manifest: savedManifest };
}

export interface ImportFlowResult {
  id: string;
  path: string;
  files: string[];
  overwritten: boolean;
  manifest: FlowManifest;
}

/** Validate a .flowpack archive and extract it into the store as <flowsDir>/<id>/. */
export function importFlowpackFile(
  file: string,
  opts: { force?: boolean; actions: readonly string[] },
): ImportFlowResult {
  const archive = readFlowpack(resolve(file), opts.actions);
  if (!archive.valid || !archive.id || !archive.manifest) {
    throw new AfError(
      'FLOW_INVALID',
      `Flowpack validation failed: ${issueSummary(archive.errors)}${archive.errors.length > 1 ? ` (+${archive.errors.length - 1} more)` : ''}`,
      {
        hint: `Run \`af flow validate ${resolve(file)}\` for the full list of errors.`,
        details: { file: resolve(file), errors: archive.errors, warnings: archive.warnings },
      },
    );
  }
  const id = archive.id;
  const dest = flowDirFor(id);
  const destExists = existsSync(dest);
  if (destExists && opts.force !== true) {
    throw new AfError('USAGE_ERROR', `Flow "${id}" already exists in the store`, {
      hint: `Use --force to overwrite it, or \`af flow delete ${id}\` first.`,
      details: { id, path: dest },
    });
  }
  if (destExists) rmSync(dest, { recursive: true, force: true });
  ensureDataDirs();
  mkdirSync(dest, { recursive: true });
  const written = extractFlowpack(archive.entries, dest);
  return {
    id,
    path: dest,
    files: written,
    overwritten: destExists,
    manifest: archive.manifest,
  };
}

export interface ExportFlowResult {
  id: string;
  path: string;
  bytes: number;
  files: string[];
}

/** Zip a stored flow pack. Default output: <flowsDir>/<id>.flowpack. */
export function exportStoredFlow(
  id: string,
  output: string | undefined,
  actions: readonly string[],
): ExportFlowResult {
  const stored = loadStoredFlow(id, actions);
  const outputFile = output !== undefined ? resolve(output) : join(getPaths().flowsDir, `${id}.flowpack`);
  const res = writeFlowpackDir(stored.dir, outputFile);
  return { id, path: res.path, bytes: res.bytes, files: res.files };
}

export function deleteStoredFlow(id: string): { id: string; path: string; deleted: true } {
  const dir = flowDirFor(id);
  if (!existsSync(dir)) {
    throw new AfError('FLOW_NOT_FOUND', `Flow not found: ${id}`, { details: { id, path: dir } });
  }
  rmSync(dir, { recursive: true, force: true });
  return { id, path: dir, deleted: true };
}

/** Resolve a user-supplied path from the daemon's working directory (helper for handlers). */
export function toAbsPath(p: string): string {
  return isAbsolute(p) ? resolve(p) : resolve(process.cwd(), p);
}

export { sep as PATH_SEP };
