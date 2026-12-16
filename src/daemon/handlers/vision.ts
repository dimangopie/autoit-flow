import { mkdirSync } from 'node:fs';
import { dirname, isAbsolute, join, resolve } from 'node:path';

import { getDataDir, getPaths } from '../../config.js';
import { AfError } from '../../shared/errors.js';
import type { ScreenshotResult } from '../../shared/types.js';
import type { RequestContext } from '../context.js';
import { findColor, loadImage, sampleColor } from '../image.js';
import { findOcrMatches, readImageText, type OcrReadResult } from '../ocr.js';
import type { CommandRegistry } from '../registry.js';

type Args = Record<string, unknown>;

function str(v: unknown): string | undefined {
  return typeof v === 'string' && v.length > 0 ? v : undefined;
}

function num(v: unknown): number | undefined {
  if (typeof v === 'number' && Number.isFinite(v)) return v;
  if (typeof v === 'string' && v.trim() !== '' && Number.isFinite(Number(v))) return Number(v);
  return undefined;
}

function bool(v: unknown): boolean | undefined {
  if (typeof v === 'boolean') return v;
  if (typeof v === 'string') {
    if (['true', '1', 'yes'].includes(v.toLowerCase())) return true;
    if (['false', '0', 'no'].includes(v.toLowerCase())) return false;
  }
  return undefined;
}

function imagePathArg(args: Args): string {
  const image = str(args.image) ?? str(args.path);
  if (!image) {
    throw new AfError('USAGE_ERROR', 'image path is required', {
      hint: 'Example: af image color sample shot.png --x 10 --y 20',
    });
  }
  return isAbsolute(image) ? image : resolve(getDataDir(), image);
}

function outputPath(output: unknown, fallbackName: string): string {
  if (typeof output === 'string' && output.length > 0) {
    return isAbsolute(output) ? output : resolve(output);
  }
  return join(getPaths().screenshotsDir, fallbackName);
}

/** Capture a live screen/window region when no image path was given. */
async function captureIfNeeded(
  args: Args,
  ctx: RequestContext,
): Promise<{ image: string; origin?: { x: number; y: number } }> {
  const given = str(args.image) ?? str(args.path);
  if (given) {
    return { image: isAbsolute(given) ? given : resolve(getDataDir(), given), origin: undefined };
  }
  const output = outputPath(args.output, `${ctx.traceId}.png`);
  mkdirSync(dirname(output), { recursive: true });
  const params: Record<string, unknown> = { output };
  if (args.hwnd !== undefined) params.hwnd = args.hwnd;
  if (args.window !== undefined) params.window = args.window;
  if (args.selector !== undefined) params.selector = args.selector;
  if (args.rect !== undefined) params.rect = args.rect;
  if (args.monitor !== undefined) params.monitor = args.monitor;
  const shot = await ctx.exec<ScreenshotResult>('screen.capture', params);
  return { image: shot.path, origin: { x: shot.x, y: shot.y } };
}

function originArg(args: Args): { x: number; y: number } | undefined {
  const raw = args.origin;
  if (raw === undefined || raw === null) return undefined;
  if (Array.isArray(raw) && raw.length >= 2) return { x: Number(raw[0]), y: Number(raw[1]) };
  if (raw && typeof raw === 'object') {
    const o = raw as Record<string, unknown>;
    return { x: Number(o.x), y: Number(o.y) };
  }
  if (typeof raw === 'string') {
    const parts = raw.split(',').map((s) => Number(s.trim()));
    if (parts.length === 2 && parts.every((n) => Number.isFinite(n))) return { x: parts[0], y: parts[1] };
  }
  throw new AfError('USAGE_ERROR', 'origin must be {x,y}, [x,y], or "x,y"');
}

async function imageInfo(args: Args): Promise<unknown> {
  const img = loadImage(imagePathArg(args));
  return { image: img.path, width: img.width, height: img.height };
}

async function imageColorSample(args: Args): Promise<unknown> {
  const img = loadImage(imagePathArg(args));
  const mode = str(args.mode);
  if (mode && !['point', 'center', 'average', 'dominant'].includes(mode.toLowerCase())) {
    throw new AfError('USAGE_ERROR', `unknown sample mode "${mode}"`, { hint: 'Use point | center | average | dominant.' });
  }
  return sampleColor(img, { x: num(args.x), y: num(args.y), mode, rect: args.rect });
}

async function imageColorFind(args: Args): Promise<unknown> {
  const img = loadImage(imagePathArg(args));
  const color = args.color ?? args.hex;
  if (color === undefined || color === null) {
    throw new AfError('USAGE_ERROR', 'color is required', { hint: 'Example: af image color find shot.png --color "#ff8800" --tolerance 12' });
  }
  const origin = originArg(args);
  const res = findColor(img, {
    color,
    tolerance: num(args.tolerance),
    rect: args.rect,
    occurrence: num(args.occurrence),
    origin,
    maxComponents: num(args.maxComponents),
  });
  const out: Record<string, unknown> = { ...res };
  if (res.found) {
    out.x = res.screenX ?? res.imageX;
    out.y = res.screenY ?? res.imageY;
  } else {
    // Keep placement fields present (as null) so reusable flows can reference them safely.
    out.x = null;
    out.y = null;
    out.imageX = null;
    out.imageY = null;
    out.screenX = null;
    out.screenY = null;
    out.bbox = null;
    out.screenBbox = null;
  }
  return out;
}

async function ocrRead(args: Args, ctx: RequestContext): Promise<unknown> {
  const cap = await captureIfNeeded(args, ctx);
  const result: OcrReadResult = await readImageText(cap.image, str(args.lang));
  return {
    image: cap.image,
    ...(cap.origin ? { origin: cap.origin } : {}),
    lang: result.lang,
    width: result.width,
    height: result.height,
    lines: result.lines,
    boxes: result.boxes,
  };
}

async function ocrFind(args: Args, ctx: RequestContext): Promise<unknown> {
  const pattern = str(args.text) ?? str(args.pattern);
  if (!pattern) {
    throw new AfError('USAGE_ERROR', 'text is required', { hint: 'Example: af ocr find shot.png --text "开始" [--origin x,y] [--occurrence 1]' });
  }
  const cap = await captureIfNeeded(args, ctx);
  const result = await readImageText(cap.image, str(args.lang));
  const origin = originArg(args) ?? cap.origin;
  const matches = findOcrMatches(result, pattern, {
    regex: bool(args.regex),
    caseSensitive: bool(args.caseSensitive),
    occurrence: 1,
    max: 200,
  });
  const occurrence = Math.max(1, Math.floor(num(args.occurrence) ?? 1));
  const match = matches[occurrence - 1];
  const base: Record<string, unknown> = {
    image: cap.image,
    ...(origin ? { origin } : {}),
    found: Boolean(match),
    occurrence,
    total: matches.length,
    matches,
  };
  if (match) {
    base.imageX = match.centerX;
    base.imageY = match.centerY;
    base.bbox = { x: match.x, y: match.y, width: match.width, height: match.height };
    if (origin) {
      base.screenX = origin.x + match.centerX;
      base.screenY = origin.y + match.centerY;
      base.screenBbox = { x: origin.x + match.x, y: origin.y + match.y, width: match.width, height: match.height };
    }
    base.x = base.screenX ?? base.imageX;
    base.y = base.screenY ?? base.imageY;
  } else {
    // Keep placement fields present (as null) so reusable flows can reference them safely.
    base.imageX = null;
    base.imageY = null;
    base.screenX = null;
    base.screenY = null;
    base.bbox = null;
    base.screenBbox = null;
    base.x = null;
    base.y = null;
  }
  return base;
}

export function registerVisionCommands(registry: CommandRegistry): void {
  registry
    .register('image.info', 'Read PNG image dimensions', imageInfo)
    .register('image.color.sample', 'Sample a pixel/region color from a PNG image', imageColorSample)
    .register('image.color.find', 'Find the largest/next region matching a color in a PNG image', imageColorFind)
    .register('ocr.read', 'OCR text from a PNG image or a fresh screen capture (Windows OCR)', ocrRead)
    .register('ocr.find', 'Find text in a PNG image or a fresh screen capture and return click coordinates', ocrFind);
}
