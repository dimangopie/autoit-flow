import { existsSync, readFileSync } from 'node:fs';
import { PNG } from 'pngjs';

import { AfError } from '../shared/errors.js';

export interface Rgb {
  r: number;
  g: number;
  b: number;
}

export interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface LoadedImage {
  path: string;
  width: number;
  height: number;
  data: Buffer;
}

export function loadImage(path: string): LoadedImage {
  if (!path || !existsSync(path)) {
    throw new AfError('TARGET_NOT_FOUND', `image file not found: ${path}`, {
      hint: 'Pass an existing PNG path (for example the output path from `af screen shot`).',
    });
  }
  let png: PNG;
  try {
    png = PNG.sync.read(readFileSync(path));
  } catch (err) {
    throw new AfError('USAGE_ERROR', `cannot decode PNG image "${path}": ${(err as Error).message}`, {
      hint: 'image.* commands currently support PNG files. Convert other formats to PNG first.',
    });
  }
  return { path, width: png.width, height: png.height, data: Buffer.from(png.data) };
}

export function rgbToHex(c: Rgb): string {
  const h = (n: number) => Math.max(0, Math.min(255, Math.round(n))).toString(16).padStart(2, '0');
  return `#${h(c.r)}${h(c.g)}${h(c.b)}`;
}

export function parseColor(value: unknown): Rgb {
  if (typeof value === 'string') {
    const s = value.trim().replace(/^0x/i, '').replace(/^#/, '');
    if (/^[0-9a-fA-F]{3}$/.test(s)) {
      return {
        r: parseInt(s[0] + s[0], 16),
        g: parseInt(s[1] + s[1], 16),
        b: parseInt(s[2] + s[2], 16),
      };
    }
    if (/^[0-9a-fA-F]{6}$/.test(s)) {
      return { r: parseInt(s.slice(0, 2), 16), g: parseInt(s.slice(2, 4), 16), b: parseInt(s.slice(4, 6), 16) };
    }
    throw new AfError('USAGE_ERROR', `invalid color "${value}"`, { hint: 'Use hex like #ff8800 or #f80.' });
  }
  if (Array.isArray(value) && value.length >= 3) {
    return parseColor({ r: value[0], g: value[1], b: value[2] });
  }
  if (value && typeof value === 'object') {
    const o = value as Record<string, unknown>;
    const nums = [o.r, o.g, o.b].map((n) => Number(n));
    if (nums.every((n) => Number.isFinite(n))) return { r: nums[0], g: nums[1], b: nums[2] };
  }
  throw new AfError('USAGE_ERROR', `invalid color value: ${JSON.stringify(value)}`);
}

function parseRectInput(value: unknown): Rect | undefined {
  if (value === undefined || value === null) return undefined;
  let obj: Record<string, unknown> | undefined;
  if (typeof value === 'string') {
    const parts = value.split(',').map((s) => Number(s.trim()));
    if (parts.length !== 4 || parts.some((n) => !Number.isFinite(n))) {
      throw new AfError('USAGE_ERROR', `rect must be "x,y,w,h" (got "${value}")`);
    }
    obj = { x: parts[0], y: parts[1], width: parts[2], height: parts[3] };
  } else if (Array.isArray(value) && value.length === 4) {
    obj = { x: value[0], y: value[1], width: value[2], height: value[3] };
  } else if (value && typeof value === 'object') {
    obj = value as Record<string, unknown>;
  }
  if (!obj) throw new AfError('USAGE_ERROR', 'rect must be {x,y,width,height} or [x,y,width,height]');
  const x = Number(obj.x);
  const y = Number(obj.y);
  const width = Number(obj.width);
  const height = Number(obj.height);
  if (![x, y, width, height].every((n) => Number.isFinite(n)) || width <= 0 || height <= 0) {
    throw new AfError('USAGE_ERROR', 'rect requires numeric x, y, width > 0, height > 0');
  }
  return { x: Math.round(x), y: Math.round(y), width: Math.round(width), height: Math.round(height) };
}

function clampRect(img: LoadedImage, rect: Rect): Rect {
  const x = Math.max(0, Math.min(img.width, rect.x));
  const y = Math.max(0, Math.min(img.height, rect.y));
  const right = Math.max(x, Math.min(img.width, rect.x + rect.width));
  const bottom = Math.max(y, Math.min(img.height, rect.y + rect.height));
  if (right <= x || bottom <= y) {
    throw new AfError('USAGE_ERROR', `rect ${rect.x},${rect.y},${rect.width},${rect.height} is outside the image (${img.width}x${img.height})`);
  }
  return { x, y, width: right - x, height: bottom - y };
}

function pixelAt(img: LoadedImage, x: number, y: number): { color: Rgb; alpha: number } {
  const i = (y * img.width + x) * 4;
  return {
    color: { r: img.data[i], g: img.data[i + 1], b: img.data[i + 2] },
    alpha: img.data[i + 3],
  };
}

function validatePoint(img: LoadedImage, x: number, y: number): void {
  if (!Number.isFinite(x) || !Number.isFinite(y) || x < 0 || y < 0 || x >= img.width || y >= img.height) {
    throw new AfError('USAGE_ERROR', `point (${x},${y}) is outside the image (${img.width}x${img.height})`);
  }
}

export interface ColorSampleResult {
  image: { path: string; width: number; height: number };
  mode: string;
  sample: { x: number; y: number; width: number; height: number };
  color: { hex: string; rgb: Rgb; alpha: number };
}

/** Sample a color: point (x,y), center, average over a rect, or dominant color over a rect. */
export function sampleColor(
  img: LoadedImage,
  opts: { x?: number; y?: number; mode?: string; rect?: unknown },
): ColorSampleResult {
  const mode = (opts.mode ?? (opts.rect !== undefined ? 'average' : 'point')).toLowerCase();
  const image = { path: img.path, width: img.width, height: img.height };
  if (mode === 'point' || mode === 'center') {
    const x = mode === 'center' ? Math.floor(img.width / 2) : opts.x !== undefined ? Math.round(opts.x) : Math.floor(img.width / 2);
    const y = mode === 'center' ? Math.floor(img.height / 2) : opts.y !== undefined ? Math.round(opts.y) : Math.floor(img.height / 2);
    if (mode === 'center' && !Number.isFinite(x)) throw new AfError('USAGE_ERROR', 'empty image');
    validatePoint(img, x, y);
    const p = pixelAt(img, x, y);
    return { image, mode, sample: { x, y, width: 1, height: 1 }, color: { hex: rgbToHex(p.color), rgb: p.color, alpha: p.alpha } };
  }
  if (mode !== 'average' && mode !== 'dominant') {
    throw new AfError('USAGE_ERROR', `unknown color sample mode "${opts.mode}"`, { hint: 'Use point | center | average | dominant.' });
  }
  const rect = opts.rect !== undefined ? clampRect(img, parseRectInput(opts.rect)!) : { x: 0, y: 0, width: img.width, height: img.height };
  if (mode === 'average') {
    let r = 0;
    let g = 0;
    let b = 0;
    let a = 0;
    let n = 0;
    for (let y = rect.y; y < rect.y + rect.height; y++) {
      for (let x = rect.x; x < rect.x + rect.width; x++) {
        const p = pixelAt(img, x, y);
        r += p.color.r;
        g += p.color.g;
        b += p.color.b;
        a += p.alpha;
        n++;
      }
    }
    const rgb = { r: Math.round(r / n), g: Math.round(g / n), b: Math.round(b / n) };
    return { image, mode, sample: rect, color: { hex: rgbToHex(rgb), rgb, alpha: Math.round(a / n) } };
  }
  const counts = new Map<number, { count: number; alpha: number }>();
  let bestKey = 0;
  let bestCount = 0;
  for (let y = rect.y; y < rect.y + rect.height; y++) {
    for (let x = rect.x; x < rect.x + rect.width; x++) {
      const i = (y * img.width + x) * 4;
      const key = (img.data[i] << 16) | (img.data[i + 1] << 8) | img.data[i + 2];
      const cur = counts.get(key);
      const next = (cur?.count ?? 0) + 1;
      counts.set(key, { count: next, alpha: img.data[i + 3] });
      if (next > bestCount) {
        bestCount = next;
        bestKey = key;
      }
    }
  }
  const rgb = { r: (bestKey >> 16) & 0xff, g: (bestKey >> 8) & 0xff, b: bestKey & 0xff };
  return { image, mode, sample: rect, color: { hex: rgbToHex(rgb), rgb, alpha: counts.get(bestKey)?.alpha ?? 255 } };
}

export interface ColorComponent {
  x: number;
  y: number;
  width: number;
  height: number;
  area: number;
  centroid: { x: number; y: number };
}

export interface ColorFindResult {
  image: { path: string; width: number; height: number };
  target: { hex: string; rgb: Rgb };
  tolerance: number;
  found: boolean;
  components: number;
  occurrence: number;
  matchedComponent?: ColorComponent;
  imageX?: number;
  imageY?: number;
  bbox?: Rect;
  screenX?: number;
  screenY?: number;
  screenBbox?: Rect;
}

function parseOrigin(value: unknown): { x: number; y: number } | undefined {
  if (value === undefined || value === null) return undefined;
  if (Array.isArray(value) && value.length >= 2) return { x: Number(value[0]), y: Number(value[1]) };
  if (typeof value === 'object') {
    const o = value as Record<string, unknown>;
    const x = Number(o.x);
    const y = Number(o.y);
    if (Number.isFinite(x) && Number.isFinite(y)) return { x, y };
  }
  throw new AfError('USAGE_ERROR', 'origin must be {x,y} or [x,y]');
}

/**
 * Find connected regions whose pixel color is within `tolerance` (max per-channel
 * difference) of `color`. Components are ordered by area descending; `occurrence`
 * picks 1-based. Coordinates are image pixels; when `origin` (the screenshot's
 * screen x/y) is given, screen coordinates are also returned.
 */
export function findColor(
  img: LoadedImage,
  opts: { color: unknown; tolerance?: number; rect?: unknown; occurrence?: number; origin?: unknown; maxComponents?: number },
): ColorFindResult {
  const target = parseColor(opts.color);
  const tolerance = opts.tolerance ?? 12;
  if (!Number.isFinite(tolerance) || tolerance < 0 || tolerance > 255) {
    throw new AfError('USAGE_ERROR', 'tolerance must be between 0 and 255');
  }
  const occurrence = Math.max(1, Math.floor(opts.occurrence ?? 1));
  const maxComponents = Math.max(1, Math.floor(opts.maxComponents ?? 50));
  const region = opts.rect !== undefined ? clampRect(img, parseRectInput(opts.rect)!) : { x: 0, y: 0, width: img.width, height: img.height };
  const origin = parseOrigin(opts.origin);
  const rw = region.width;
  const rh = region.height;
  const labels = new Int32Array(rw * rh).fill(-1);
  const matches: boolean[] = new Array(rw * rh).fill(false);
  for (let y = 0; y < rh; y++) {
    for (let x = 0; x < rw; x++) {
      const sx = region.x + x;
      const sy = region.y + y;
      const i = (sy * img.width + sx) * 4;
      const dr = Math.abs(img.data[i] - target.r);
      const dg = Math.abs(img.data[i + 1] - target.g);
      const db = Math.abs(img.data[i + 2] - target.b);
      if (dr <= tolerance && dg <= tolerance && db <= tolerance) matches[y * rw + x] = true;
    }
  }
  const comps: Array<ColorComponent & { sumX: number; sumY: number }> = [];
  const stack: number[] = [];
  const add = (px: number) => {
    const idx = px;
    if (idx < 0 || idx >= matches.length) return;
    if (!matches[idx] || labels[idx] !== -1) return;
    labels[idx] = comps.length;
    stack.push(idx);
  };
  for (let start = 0; start < matches.length; start++) {
    if (!matches[start] || labels[start] !== -1) continue;
    const id = comps.length;
    if (comps.length >= maxComponents) break;
    let minX = rw;
    let minY = rh;
    let maxX = -1;
    let maxY = -1;
    let area = 0;
    let sumX = 0;
    let sumY = 0;
    add(start);
    while (stack.length > 0) {
      const idx = stack.pop()!;
      const x = idx % rw;
      const y = Math.floor(idx / rw);
      area++;
      sumX += x;
      sumY += y;
      if (x < minX) minX = x;
      if (y < minY) minY = y;
      if (x > maxX) maxX = x;
      if (y > maxY) maxY = y;
      if (x > 0) add(idx - 1);
      if (x < rw - 1) add(idx + 1);
      if (y > 0) add(idx - rw);
      if (y < rh - 1) add(idx + rw);
    }
    comps.push({
      x: region.x + minX,
      y: region.y + minY,
      width: maxX - minX + 1,
      height: maxY - minY + 1,
      area,
      centroid: { x: region.x + sumX / area, y: region.y + sumY / area },
      sumX,
      sumY,
    });
  }
  comps.sort((a, b) => b.area - a.area || a.y - b.y || a.x - b.x);
  const base: ColorFindResult = {
    image: { path: img.path, width: img.width, height: img.height },
    target: { hex: rgbToHex(target), rgb: target },
    tolerance,
    found: comps.length >= occurrence,
    components: comps.length,
    occurrence,
  };
  if (!base.found) return base;
  const c = comps[occurrence - 1];
  const cx = c.x + c.width / 2;
  const cy = c.y + c.height / 2;
  // Pick the matching pixel closest to the bounding-box center so a click lands on the color.
  const id = comps.indexOf(c);
  let bestX = Math.round(cx);
  let bestY = Math.round(cy);
  let bestD = Infinity;
  for (let py = c.y; py < c.y + c.height; py++) {
    for (let px = c.x; px < c.x + c.width; px++) {
      if (labels[(py - region.y) * rw + (px - region.x)] !== id) continue;
      const d = (px + 0.5 - cx) ** 2 + (py + 0.5 - cy) ** 2;
      if (d < bestD) {
        bestD = d;
        bestX = px;
        bestY = py;
      }
    }
  }
  const bbox = { x: c.x, y: c.y, width: c.width, height: c.height };
  base.matchedComponent = bbox ? { ...bbox, area: c.area, centroid: c.centroid } : undefined;
  base.imageX = bestX;
  base.imageY = bestY;
  base.bbox = bbox;
  if (origin) {
    base.screenX = origin.x + bestX;
    base.screenY = origin.y + bestY;
    base.screenBbox = { x: origin.x + bbox.x, y: origin.y + bbox.y, width: bbox.width, height: bbox.height };
  }
  return base;
}
