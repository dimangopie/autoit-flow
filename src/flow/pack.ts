/**
 * `.flowpack` archives (zip via adm-zip): reading, zip-slip hardening, validation and creation.
 * A flowpack contains manifest.json + flow.yaml at the archive root and may also carry
 * templates/, README.md and other pack files. A single top-level wrapper directory is accepted.
 */
import AdmZip from 'adm-zip';
import { existsSync, mkdirSync, readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { AfError } from '../shared/errors.js';
import {
  validatePackTexts,
  type FlowDocument,
  type FlowIssue,
  type FlowManifest,
} from './manifest.js';

export interface FlowpackEntry {
  /** Normalized relative path using "/" separators (never absolute, never contains ".."). */
  name: string;
  data: Buffer;
}

export interface FlowpackArchive {
  path: string;
  /** Wrapper directory stripped from entry names (empty when manifest.json is at the root). */
  prefix: string;
  entries: FlowpackEntry[];
  files: string[];
  valid: boolean;
  errors: FlowIssue[];
  warnings: FlowIssue[];
  manifest?: FlowManifest;
  flow?: FlowDocument;
  id?: string;
}

/**
 * Normalize a zip entry name; returns undefined for unsafe names (absolute paths, drive
 * letters, ".." segments, NUL bytes). "." segments and empty segments are dropped so that
 * "./manifest.json" and "a//b" are safe and canonical.
 */
export function normalizeZipEntryName(name: string): string | undefined {
  if (!name || name.includes('\0')) return undefined;
  const n = name.replace(/\\/g, '/');
  if (n.startsWith('/') || /^[A-Za-z]:/.test(n)) return undefined;
  const parts: string[] = [];
  for (const part of n.split('/')) {
    if (part === '' || part === '.') continue;
    if (part === '..') return undefined;
    parts.push(part);
  }
  return parts.length ? parts.join('/') : undefined;
}

/** Read and validate a .flowpack archive without extracting it. */
export function readFlowpack(file: string, actions: readonly string[]): FlowpackArchive {
  if (!existsSync(file)) {
    throw new AfError('FLOW_NOT_FOUND', `Flowpack file not found: ${file}`, {
      hint: 'Pass the path to a .flowpack archive, e.g. `af flow import ./demo.flowpack`.',
      details: { path: file },
    });
  }
  if (statSync(file).isDirectory()) {
    throw new AfError('FLOW_INVALID', `Expected a .flowpack file but got a directory: ${file}`, {
      hint: 'Use `af flow save <dir>` to save a flow pack directory.',
      details: { path: file },
    });
  }
  let zip: AdmZip;
  try {
    zip = new AdmZip(file);
  } catch (err) {
    throw new AfError('FLOW_INVALID', `Cannot read .flowpack archive ${file}: ${(err as Error).message}`, {
      details: { path: file },
    });
  }
  let rawEntries: AdmZip.IZipEntry[];
  try {
    rawEntries = zip.getEntries();
  } catch (err) {
    throw new AfError('FLOW_INVALID', `Cannot list .flowpack archive entries: ${(err as Error).message}`, {
      details: { path: file },
    });
  }

  const errors: FlowIssue[] = [];
  const all: FlowpackEntry[] = [];
  for (const entry of rawEntries) {
    if (entry.isDirectory) continue;
    const normalized = normalizeZipEntryName(entry.entryName);
    if (normalized === undefined) {
      errors.push({
        path: 'flowpack',
        message: `Unsafe zip entry "${entry.entryName}" (absolute path, drive letter or ".." traversal)`,
      });
      continue;
    }
    let data: Buffer;
    try {
      data = entry.getData();
    } catch (err) {
      errors.push({ path: 'flowpack', message: `Cannot read zip entry "${entry.entryName}": ${(err as Error).message}` });
      continue;
    }
    all.push({ name: normalized, data });
  }

  // If manifest.json is not at the root but every entry shares one top-level directory,
  // strip that wrapper directory (common when someone zipped the pack folder itself).
  let prefix = '';
  const names = all.map((e) => e.name);
  if (!names.includes('manifest.json')) {
    const segs = new Set(names.map((n) => n.split('/')[0]));
    if (segs.size === 1) {
      const only = [...segs][0];
      if (names.some((n) => n.startsWith(`${only}/`))) prefix = `${only}/`;
    }
  }
  const entries = prefix ? all.filter((e) => e.name.startsWith(prefix)).map((e) => ({ name: e.name.slice(prefix.length), data: e.data })) : all;

  const manifestEntry = entries.find((e) => e.name === 'manifest.json');
  const flowEntry = entries.find((e) => e.name === 'flow.yaml' || e.name === 'flow.yml');
  const validation = validatePackTexts(
    manifestEntry?.data.toString('utf8'),
    flowEntry?.data.toString('utf8'),
    actions,
  );
  errors.push(...validation.errors);

  return {
    path: file,
    prefix,
    entries,
    files: entries.map((e) => e.name),
    valid: errors.length === 0,
    errors,
    warnings: validation.warnings,
    ...(validation.manifest ? { manifest: validation.manifest } : {}),
    ...(validation.flow ? { flow: validation.flow } : {}),
    ...(validation.manifest ? { id: validation.manifest.id } : {}),
  };
}

/** Zip a pack directory into `outputFile`. Returns the files added and output size. */
export function writeFlowpackDir(
  sourceDir: string,
  outputFile: string,
): { path: string; bytes: number; files: string[] } {
  const files = listFilesRecursive(sourceDir);
  if (files.length === 0) {
    throw new AfError('FLOW_INVALID', `Cannot export an empty flow directory: ${sourceDir}`);
  }
  const zip = new AdmZip();
  for (const rel of files) {
    zip.addFile(rel, readFileSync(join(sourceDir, ...rel.split('/'))));
  }
  mkdirSync(dirname(outputFile), { recursive: true });
  zip.writeZip(outputFile);
  const bytes = statSync(outputFile).size;
  return { path: outputFile, bytes, files };
}

/** All regular files under `dir`, as sorted "/"-separated paths relative to `dir`. */
export function listFilesRecursive(dir: string): string[] {
  const out: string[] = [];
  const walk = (current: string): void => {
    let names: string[];
    try {
      names = readdirSync(current);
    } catch {
      return;
    }
    for (const name of names) {
      const full = join(current, name);
      let st;
      try {
        st = statSync(full);
      } catch {
        continue;
      }
      if (st.isDirectory()) walk(full);
      else if (st.isFile()) out.push(relative(dir, full).replace(/\\/g, '/'));
    }
  };
  walk(dir);
  return out.sort();
}

/** Extract validated entries into `destDir` (which must already exist / be empty), guarding zip-slip. */
export function extractFlowpack(entries: FlowpackEntry[], destDir: string): string[] {
  const destRoot = resolve(destDir);
  const written: string[] = [];
  for (const entry of entries) {
    const target = resolve(destRoot, ...entry.name.split('/'));
    if (target !== destRoot && !target.startsWith(destRoot + '\\') && !target.startsWith(destRoot + '/')) {
      throw new AfError('FLOW_INVALID', `Refusing to extract zip entry outside the flow directory: "${entry.name}"`, {
        details: { entry: entry.name },
      });
    }
    mkdirSync(dirname(target), { recursive: true });
    writeFileSync(target, entry.data);
    written.push(entry.name);
  }
  return written;
}
