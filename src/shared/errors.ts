import type { ErrorCode } from './types.js';

/** Exit codes are part of the CLI contract (PLAN.md §3). */
export const EXIT_CODES: Record<ErrorCode, number> = {
  USAGE_ERROR: 2,
  NEEDS_APPROVAL: 3,
  TIMEOUT: 4,
  TARGET_NOT_FOUND: 5,
  TARGET_NOT_UNIQUE: 6,
  STOPPED: 7,
  DAEMON_UNAVAILABLE: 8,
  OBSERVE_UNAVAILABLE: 8,
  INTERNAL_ERROR: 1,
  EXECUTOR_ERROR: 1,
  FLOW_INVALID: 1,
  FLOW_NOT_FOUND: 5,
  CONFIG_ERROR: 1,
};

export class AfError extends Error {
  readonly code: ErrorCode;
  readonly hint?: string;
  readonly details?: unknown;

  constructor(code: ErrorCode, message: string, opts: { hint?: string; details?: unknown } = {}) {
    super(message);
    this.name = 'AfError';
    this.code = code;
    this.hint = opts.hint;
    this.details = opts.details;
  }

  toPayload(): { code: ErrorCode; message: string; hint?: string; details?: unknown } {
    return {
      code: this.code,
      message: this.message,
      ...(this.hint !== undefined ? { hint: this.hint } : {}),
      ...(this.details !== undefined ? { details: this.details } : {}),
    };
  }
}

export function exitCodeFor(code: ErrorCode): number {
  return EXIT_CODES[code] ?? 1;
}
