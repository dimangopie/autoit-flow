import { basename } from 'node:path';
import type { AfConfig } from '../config.js';
import { AfError } from '../shared/errors.js';
import type { RequestContext } from './context.js';

/** Case-insensitive glob matching: `*` = any run of chars, `?` = one char. */
export function wildcardMatch(pattern: string, value: string): boolean {
  const p = pattern.toLowerCase();
  const v = value.toLowerCase();
  // Convert glob to RegExp, escaping everything else.
  const re = new RegExp(
    '^' +
      p
        .split('')
        .map((ch) => {
          if (ch === '*') return '.*';
          if (ch === '?') return '.';
          return ch.replace(/[.+^${}()|[\]\\]/g, '\\$&');
        })
        .join('') +
      '$',
  );
  return re.test(v);
}

/** Strip directory and lowercase; keeps the `.exe` suffix. */
export function normalizeExeName(p: string): string {
  const base = basename(p.replace(/\//g, '\\'));
  return base.toLowerCase();
}

/** Is `value` a URL/URI with a scheme (e.g. `steam://rungameid/1483870`)? */
export function isUri(value: string): boolean {
  return /^[a-z][a-z0-9+.-]*:\/\//i.test(value);
}

/**
 * Candidate identities for an allowlist check.
 * For process.start: the raw target (URI or path), the basename, and basename without `.exe`.
 */
export function processStartCandidates(target: string): string[] {
  const out = new Set<string>();
  const raw = target.trim();
  if (!raw) return [];
  out.add(raw);
  if (!isUri(raw)) {
    const exe = normalizeExeName(raw);
    out.add(exe);
    if (exe.endsWith('.exe')) out.add(exe.slice(0, -4));
  }
  return [...out];
}

/** Candidate identities for process.kill. */
export function processKillCandidates(nameOrPath: string): string[] {
  const raw = nameOrPath.trim();
  const out = new Set<string>();
  if (!raw) return [...out];
  out.add(raw);
  const exe = normalizeExeName(raw);
  out.add(exe);
  if (exe.endsWith('.exe')) out.add(exe.slice(0, -4));
  return [...out];
}

export interface AllowlistMatch {
  allowed: boolean;
  matched?: string;
  candidates: string[];
}

/** Single helper for all L2 allowlist checks (process.start / process.kill). */
export function checkL2Allowlist(cfg: AfConfig, candidates: string[]): AllowlistMatch {
  const list = cfg.permissions?.l2Allowlist ?? [];
  for (const entry of list) {
    const e = entry.trim();
    if (!e) continue;
    for (const cand of candidates) {
      if (wildcardMatch(e, cand)) return { allowed: true, matched: e, candidates };
    }
  }
  return { allowed: false, candidates };
}

/** What the user should put in the allowlist for this target (best single suggestion). */
export function suggestedAllowEntry(target: string): string {
  const raw = target.trim();
  if (isUri(raw)) return raw;
  const exe = normalizeExeName(raw);
  return exe || raw;
}

export interface L2Request {
  action: 'process.start' | 'process.kill';
  target: string;
  candidates: string[];
  /** Extra details merged into error details. */
  details?: Record<string, unknown>;
}

/**
 * Enforce L2: allowed only when the target matches `config.permissions.l2Allowlist`.
 * Records the decision in the request audit trail; throws NEEDS_APPROVAL (exit 3) otherwise.
 */
export function requireL2(ctx: RequestContext, cfg: AfConfig, req: L2Request): void {
  const match = checkL2Allowlist(cfg, req.candidates);
  ctx.audit({ level: 'L2', action: req.action, target: req.target, allowed: match.allowed, detail: match.matched ? `matched "${match.matched}"` : 'not in allowlist' });
  if (match.allowed) return;

  const suggestion = suggestedAllowEntry(req.target);
  const howToAllow = `af config set permissions.l2Allowlist '["${suggestion.replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"]'`;
  throw new AfError(
    'NEEDS_APPROVAL',
    `Action "${req.action}" on "${req.target}" requires approval (L2 allowlist)`,
    {
      hint:
        `Add "${suggestion}" to the allowlist: ${howToAllow} (add to the existing array rather than replacing other entries), ` +
        'or edit Permissions in the Web UI. AI agents may not self-approve; a human configures the allowlist.',
      details: {
        howToAllow,
        suggestion,
        target: req.target,
        candidates: req.candidates,
        currentAllowlist: cfg.permissions?.l2Allowlist ?? [],
        ...(req.details ?? {}),
      },
    },
  );
}
