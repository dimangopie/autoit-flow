#!/usr/bin/env node
/**
 * Vision/pipeline primitive smoke test: image color sample/find + Windows OCR read/find.
 *
 * Usage: node tests/vision/smoke.mjs
 * Uses an isolated AF_HOME (artifacts/tmp/vision-afhome) and synthetic PNGs.
 */
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { PNG } from 'pngjs';

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(here, '..', '..');
const tsxCli = join(repoRoot, 'node_modules', 'tsx', 'dist', 'cli.mjs');
const cliMain = join(repoRoot, 'src', 'cli', 'main.ts');
const afHome = join(repoRoot, 'artifacts', 'tmp', 'vision-afhome');
const work = join(repoRoot, 'artifacts', 'tmp', 'vision-work');

if (!existsSync(tsxCli)) {
  console.error(`tsx not found at ${tsxCli}; cannot run smoke test.`);
  process.exit(1);
}
rmSync(afHome, { recursive: true, force: true });
rmSync(work, { recursive: true, force: true });
mkdirSync(work, { recursive: true });

let failures = 0;
function record(name, status, detail) {
  if (status === 'FAIL') failures++;
  console.log(`[${status}] ${name}${detail ? ` -- ${detail}` : ''}`);
}
function runAf(args, timeoutMs = 90000) {
  const res = spawnSync(process.execPath, [tsxCli, cliMain, ...args], {
    cwd: repoRoot,
    env: { ...process.env, AF_HOME: afHome },
    encoding: 'utf8',
    windowsHide: true,
    timeout: timeoutMs,
  });
  let env;
  try {
    env = JSON.parse((res.stdout ?? '').trim().split(/\r?\n/).filter(Boolean).pop() ?? '');
  } catch {
    env = undefined;
  }
  return { code: res.status, env, stdout: res.stdout ?? '', stderr: res.stderr ?? '' };
}
function makePng(file, width, height, bg, rects) {
  const png = new PNG({ width, height });
  fillBackground(png, width, height, bg ?? [250, 250, 250]);
  for (const r of rects ?? []) rect(png, width, r);
  writeFileSync(file, PNG.sync.write(png));
}
function fillBackground(png, w, h, c) {
  for (let i = 0; i < w * h; i++) {
    png.data[i * 4] = c[0];
    png.data[i * 4 + 1] = c[1];
    png.data[i * 4 + 2] = c[2];
    png.data[i * 4 + 3] = 255;
  }
}
function rect(png, w, r) {
  for (let y = r.y; y < r.y + r.h; y++) {
    for (let x = r.x; x < r.x + r.w; x++) {
      const i = (y * w + x) * 4;
      png.data[i] = r.c[0];
      png.data[i + 1] = r.c[1];
      png.data[i + 2] = r.c[2];
      png.data[i + 3] = 255;
    }
  }
}

const img = join(work, 'colors.png');
makePng(img, 240, 160, null, [
  { x: 20, y: 30, w: 50, h: 25, c: [255, 136, 0] },
  { x: 150, y: 90, w: 40, h: 20, c: [0, 170, 255] },
  { x: 100, y: 20, w: 10, h: 10, c: [255, 136, 0] },
]);

// image.info
{
  const r = runAf(['image', 'info', img]);
  const ok = r.env?.ok && r.env.data.width === 240 && r.env.data.height === 160;
  record('image info', ok ? 'PASS' : 'FAIL', ok ? '240x160' : JSON.stringify(r.env).slice(0, 200));
}

// image.color.sample point
{
  const r = runAf(['image', 'color', 'sample', img, '--x', '25', '--y', '35']);
  const ok = r.env?.ok && r.env.data.color.hex === '#ff8800';
  record('color sample point', ok ? 'PASS' : 'FAIL', ok ? '#ff8800' : JSON.stringify(r.env).slice(0, 200));
}

// image.color.sample average over rect
{
  const r = runAf(['image', 'color', 'sample', img, '--mode', 'average', '--rect', '20,30,50,25']);
  const ok = r.env?.ok && r.env.data.color.hex === '#ff8800';
  record('color sample average rect', ok ? 'PASS' : 'FAIL', ok ? '#ff8800' : JSON.stringify(r.env).slice(0, 200));
}

// image.color.find largest region + origin → screen coords
{
  const r = runAf(['image', 'color', 'find', img, '--color', '#ff8800', '--tolerance', '8', '--origin', '100,200']);
  const d = r.env?.data;
  const ok =
    r.env?.ok &&
    d.found === true &&
    d.components >= 2 &&
    d.screenX >= 120 &&
    d.screenX <= 169 &&
    d.screenY >= 230 &&
    d.screenY <= 254 &&
    d.screenBbox.x >= 120;
  record('color find with origin mapping', ok ? 'PASS' : 'FAIL', ok ? `screen=(${d.screenX},${d.screenY}) area=${d.matchedComponent.area}` : JSON.stringify(r.env).slice(0, 260));
}

// image.color.find occurrence picks the smaller second component
{
  const r = runAf(['image', 'color', 'find', img, '--color', '#ff8800', '--tolerance', '8', '--occurrence', '2']);
  const d = r.env?.data;
  const ok = r.env?.ok && d.found === true && d.bbox.x === 100 && d.bbox.y === 20 && d.bbox.width === 10;
  record('color find occurrence=2', ok ? 'PASS' : 'FAIL', ok ? 'second component bbox' : JSON.stringify(r.env).slice(0, 220));
}

// missing color
{
  const r = runAf(['image', 'color', 'find', img, '--color', '#123456', '--tolerance', '0']);
  const ok = r.env?.ok && r.env.data.found === false;
  record('color find not found', ok ? 'PASS' : 'FAIL', ok ? 'found=false' : JSON.stringify(r.env).slice(0, 220));
}

// OCR fixture via System.Drawing (English text, large font)
const ocrImg = join(work, 'ocr.png');
const ps = `
Add-Type -AssemblyName System.Drawing
$bmp = New-Object System.Drawing.Bitmap 640, 160
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.Clear([System.Drawing.Color]::White)
$font = New-Object System.Drawing.Font('Arial', 40, [System.Drawing.FontStyle]::Bold)
$brush = [System.Drawing.Brushes]::Black
$g.DrawString('AUTOIT FLOW', $font, $brush, 20, 40)
$bmp.Save('${ocrImg.replace(/'/g, "''")}', [System.Drawing.Imaging.ImageFormat]::Png)
$g.Dispose(); $bmp.Dispose()`;
const gen = spawnSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', ps], { encoding: 'utf8', timeout: 30000 });
if (gen.status !== 0 || !existsSync(ocrImg)) {
  record('generate OCR fixture', 'FAIL', (gen.stderr || 'powershell failed').slice(0, 200));
} else {
  const r = runAf(['ocr', 'read', ocrImg, '--lang', 'en-US'], 120000);
  if (!r.env?.ok && r.env?.error?.code === 'OBSERVE_UNAVAILABLE') {
    record('ocr read', 'SKIP', r.env.error.message.slice(0, 120));
  } else {
    const text = (r.env?.data?.lines ?? []).map((l) => l.text).join(' ');
    const ok = r.env?.ok && /AUTOIT/i.test(text) && r.env.data.width === 640;
    record('ocr read', ok ? 'PASS' : 'FAIL', ok ? text : JSON.stringify(r.env).slice(0, 260));
  }
  // OCR is available in this environment; verify find when read succeeded.
  const r2 = runAf(['ocr', 'find', '--image', ocrImg, '--text', 'AUTOIT', '--origin', '0,0', '--lang', 'en-US'], 120000);
  if (!r2.env?.ok && r2.env?.error?.code === 'OBSERVE_UNAVAILABLE') {
    record('ocr find', 'SKIP', r2.env.error.message.slice(0, 120));
  } else {
    const d = r2.env?.data;
    const ok = r2.env?.ok && d.found === true && d.total >= 1 && d.bbox.x >= 0 && d.bbox.width > 0 && d.screenX === d.imageX;
    record('ocr find', ok ? 'PASS' : 'FAIL', ok ? `center=(${d.x},${d.y}) bbox=${JSON.stringify(d.bbox)}` : JSON.stringify(r2.env).slice(0, 260));
  }
}

// cleanup daemon
runAf(['stop']);
console.log(failures > 0 ? `\nFAILED: ${failures}` : '\nAll vision smoke tests passed.');
process.exit(failures > 0 ? 1 : 0);
