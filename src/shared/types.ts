/**
 * Shared contracts for AutoIt Flow.
 * Owner: lead (interfaces only). Implementations live in cli/daemon/executor/engine/observe.
 */

export type ErrorCode =
  | 'USAGE_ERROR'
  | 'INTERNAL_ERROR'
  | 'EXECUTOR_ERROR'
  | 'TARGET_NOT_FOUND'
  | 'TARGET_NOT_UNIQUE'
  | 'TIMEOUT'
  | 'NEEDS_APPROVAL'
  | 'STOPPED'
  | 'DAEMON_UNAVAILABLE'
  | 'OBSERVE_UNAVAILABLE'
  | 'FLOW_INVALID'
  | 'FLOW_NOT_FOUND'
  | 'CONFIG_ERROR';

export interface Meta {
  elapsedMs: number;
  traceId: string;
  warnings?: string[];
}

export interface OkEnvelope<T> {
  ok: true;
  data: T;
  meta: Meta;
}

export interface ErrorPayload {
  code: ErrorCode;
  message: string;
  hint?: string;
  details?: unknown;
}

export interface ErrorEnvelope {
  ok: false;
  error: ErrorPayload;
  meta: Meta;
}

export type Envelope<T> = OkEnvelope<T> | ErrorEnvelope;

/** Window selectors accepted by target resolution commands. */
export interface WindowSelector {
  hwnd?: number | string;
  process?: string;
  class?: string;
  titleRegex?: string;
  index?: number;
}

export interface WindowInfo {
  hwnd: number;
  title: string;
  class: string;
  process: string;
  pid: number;
  x: number;
  y: number;
  width: number;
  height: number;
  visible: boolean;
  minimized?: boolean;
  active?: boolean;
}

export interface ControlNode {
  hwnd: number;
  class: string;
  text: string;
  controlId: number;
  x: number;
  y: number;
  width: number;
  height: number;
  visible: boolean;
  enabled: boolean;
  depth: number;
  children?: ControlNode[];
}

export interface ScreenshotResult {
  path: string;
  x: number;
  y: number;
  width: number;
  height: number;
  monitor?: number;
  dpi?: { x: number; y: number };
}

export interface ProcessInfo {
  pid: number;
  name: string;
  path?: string;
}

export interface OcrItem {
  text: string;
  x: number;
  y: number;
  width: number;
  height: number;
  confidence: number;
}

export interface DetectItem {
  id: string;
  label: string;
  x: number;
  y: number;
  width: number;
  height: number;
  confidence: number;
  source: 'yolo' | 'yolo-world' | 'template';
}

export interface ObserveSnapshot {
  capturedAt: string;
  window?: WindowInfo;
  uia?: unknown[];
  ocr?: OcrItem[];
  elements?: DetectItem[];
  templates?: DetectItem[];
  screenshot?: ScreenshotResult;
}

export interface FlowSummary {
  id: string;
  name: string;
  version: string;
  status: 'active' | 'draft';
  description?: string;
  tags?: string[];
}

export interface TraceStep {
  traceId: string;
  ts: string;
  command: string;
  args: unknown;
  ok: boolean;
  elapsedMs: number;
  error?: ErrorPayload;
  data?: unknown;
}

/** Input handed to the AutoIt executor via request file. */
export interface ExecutorRequest {
  id: string;
  command: string;
  params: Record<string, unknown>;
}

export interface ExecutorResponse {
  ok: boolean;
  data?: unknown;
  error?: { code?: string; message: string };
}
