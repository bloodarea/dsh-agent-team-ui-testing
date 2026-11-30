import { encodeRgbaPng } from './reference.js';
import { extractReferenceForeground } from './reference-v2.js';
import { fail } from './json.js';

function validateImage(image) {
  if (!image || !Number.isSafeInteger(image.widthPx) || !Number.isSafeInteger(image.heightPx) || image.widthPx < 1 || image.heightPx < 1 || !(image.pixels instanceof Uint8Array) || image.pixels.length !== image.widthPx * image.heightPx * 4) fail('INVALID_IMAGE', 'reference_diff expects valid RGBA images with widthPx/heightPx.');
}
function geometry(mask, widthPx, heightPx) {
  let left = widthPx; let top = heightPx; let right = -1; let bottom = -1; let sx = 0; let sy = 0; let count = 0;
  for (let y = 0; y < heightPx; y++) for (let x = 0; x < widthPx; x++) if (mask[y * widthPx + x]) { left = Math.min(left, x); top = Math.min(top, y); right = Math.max(right, x); bottom = Math.max(bottom, y); sx += x + 0.5; sy += y + 0.5; count++; }
  if (!count) return { bbox: null, count: 0, centroidPx: null, aspectRatio: null };
  const bbox = { x: left, y: top, width: right - left + 1, height: bottom - top + 1 };
  return { bbox, count, centroidPx: [sx / count, sy / count], aspectRatio: bbox.width / bbox.height };
}
function normalizedMask(mask, widthPx, heightPx, box, size) {
  const output = new Uint8Array(size * size); if (!box) return output;
  const scale = Math.min((size - 4) / box.width, (size - 4) / box.height); const dw = Math.max(1, Math.round(box.width * scale)); const dh = Math.max(1, Math.round(box.height * scale));
  const ox = Math.floor((size - dw) / 2); const oy = Math.floor((size - dh) / 2);
  for (let y = 0; y < dh; y++) for (let x = 0; x < dw; x++) {
    const sx = Math.min(box.width - 1, Math.floor((x + 0.5) * box.width / dw)); const sy = Math.min(box.height - 1, Math.floor((y + 0.5) * box.height / dh));
    if (mask[(box.y + sy) * widthPx + box.x + sx]) output[(oy + y) * size + ox + x] = 255;
  }
  return output;
}
function meanColor(image, mask) {
  const sum = [0, 0, 0]; let n = 0;
  for (let i = 0; i < mask.length; i++) if (mask[i]) { const p = i * 4; sum[0] += image.pixels[p]; sum[1] += image.pixels[p + 1]; sum[2] += image.pixels[p + 2]; n++; }
  return n ? sum.map(v => v / n) : null;
}
function makeTriptych(a, b, size) {
  const widthPx = size * 3; const pixels = new Uint8Array(widthPx * size * 4);
  const put = (panel, index, rgb) => { const x = index % size; const y = Math.floor(index / size); const p = (y * widthPx + panel * size + x) * 4; pixels[p] = rgb[0]; pixels[p + 1] = rgb[1]; pixels[p + 2] = rgb[2]; pixels[p + 3] = 255; };
  for (let i = 0; i < size * size; i++) {
    put(0, i, a[i] ? [24, 24, 28] : [248, 248, 250]);
    put(1, i, b[i] ? [24, 24, 28] : [248, 248, 250]);
    if (a[i] && b[i]) put(2, i, [245, 210, 42]);
    else if (a[i]) put(2, i, [235, 50, 56]);
    else if (b[i]) put(2, i, [30, 190, 90]);
    else put(2, i, [248, 248, 250]);
  }
  return { widthPx, heightPx: size, pixels, bytes: encodeRgbaPng(widthPx, size, pixels) };
}

/** Deterministic silhouette/color-layout comparison for two aligned-view RGBA inputs. */
export function compareReferenceDiff(referenceImage, captureImage, { background, thresholds = [8, 16, 24, 32, 48, 64], previewSize = 192 } = {}) {
  validateImage(referenceImage); validateImage(captureImage);
  if (!Number.isSafeInteger(previewSize) || previewSize < 16 || previewSize > 512) fail('INVALID_IMAGE', 'previewSize must be an integer in 16..512.');
  const refBg = Array.isArray(background) ? background : background?.reference;
  const capBg = Array.isArray(background) ? background : background?.capture;
  const referenceForeground = extractReferenceForeground(referenceImage, { background: refBg, thresholds });
  const captureForeground = extractReferenceForeground(captureImage, { background: capBg, thresholds });
  const rg = geometry(referenceForeground.mask, referenceImage.widthPx, referenceImage.heightPx);
  const cg = geometry(captureForeground.mask, captureImage.widthPx, captureImage.heightPx);
  const rm = normalizedMask(referenceForeground.mask, referenceImage.widthPx, referenceImage.heightPx, rg.bbox, previewSize);
  const cm = normalizedMask(captureForeground.mask, captureImage.widthPx, captureImage.heightPx, cg.bbox, previewSize);
  let intersection = 0; let union = 0; let refOnly = 0; let captureOnly = 0; const directional = { left: 0, right: 0, top: 0, bottom: 0 };
  for (let y = 0; y < previewSize; y++) for (let x = 0; x < previewSize; x++) {
    const i = y * previewSize + x; const ar = !!rm[i]; const br = !!cm[i]; if (ar || br) union++; if (ar && br) intersection++;
    if (ar && !br) { refOnly++; directional[x < previewSize / 2 ? 'left' : 'right']++; directional[y < previewSize / 2 ? 'top' : 'bottom']++; }
    if (br && !ar) captureOnly++;
  }
  const silhouetteIoU = union ? intersection / union : 0;
  const aspectRatioDelta = rg.aspectRatio && cg.aspectRatio ? Math.abs(cg.aspectRatio - rg.aspectRatio) / Math.max(rg.aspectRatio, cg.aspectRatio) : (rg.aspectRatio === cg.aspectRatio ? 0 : 1);
  const refCenter = rg.centroidPx ? [rg.centroidPx[0] / referenceImage.widthPx, rg.centroidPx[1] / referenceImage.heightPx] : [0, 0];
  const capCenter = cg.centroidPx ? [cg.centroidPx[0] / captureImage.widthPx, cg.centroidPx[1] / captureImage.heightPx] : [0, 0];
  const centroidShift = [capCenter[0] - refCenter[0], capCenter[1] - refCenter[1]];
  const refColor = meanColor(referenceImage, referenceForeground.mask); const capColor = meanColor(captureImage, captureForeground.mask);
  const paletteDistance = refColor && capColor ? Math.hypot(...refColor.map((v, i) => v - capColor[i])) / Math.sqrt(3 * 255 * 255) : null;
  const triptych = makeTriptych(rm, cm, previewSize);
  return { silhouetteIoU, aspectRatioDelta, centroidShift, paletteDistance, referenceAspectRatio: rg.aspectRatio, captureAspectRatio: cg.aspectRatio, referenceCentroidPx: rg.centroidPx, captureCentroidPx: cg.centroidPx, directionalDifference: { referenceOnlyPixels: refOnly, captureOnlyPixels: captureOnly, ...directional }, masks: { reference: referenceForeground.mask, capture: captureForeground.mask, widthPx: previewSize, heightPx: previewSize }, comparisonPng: triptych.bytes, comparisonImage: { widthPx: triptych.widthPx, heightPx: triptych.heightPx, pixels: triptych.pixels }, diffArtifactId: null, source: 'cpu-heuristic' };
}

/** Apply min-IoU plus relative aspect-ratio tolerance and explain likely direction. */
export function judgeReferenceDiff(diff, { minIoU = 0.9, tolerance = 0.1 } = {}) {
  if (!diff || !Number.isFinite(diff.silhouetteIoU) || !Number.isFinite(diff.aspectRatioDelta) || !Array.isArray(diff.centroidShift) || diff.centroidShift.length !== 2) fail('INVALID_EXPECTATION', 'A complete reference_diff result is required.');
  if (!Number.isFinite(minIoU) || minIoU < 0 || minIoU > 1 || !Number.isFinite(tolerance) || tolerance < 0) fail('INVALID_EXPECTATION', 'minIoU must be in 0..1 and tolerance must be finite/nonnegative.');
  const pass = diff.silhouetteIoU >= minIoU && diff.aspectRatioDelta <= tolerance; const deviations = [];
  if (diff.aspectRatioDelta > tolerance) deviations.push(diff.captureAspectRatio > diff.referenceAspectRatio ? '高度偏矮或横向过宽' : '高度偏高或横向过窄');
  if (diff.silhouetteIoU < minIoU) {
    const d = diff.directionalDifference ?? {}; const left = d.left ?? 0; const right = d.right ?? 0; const top = d.top ?? 0; const bottom = d.bottom ?? 0;
    const sides = [['左侧', left], ['右侧', right], ['上侧', top], ['下侧', bottom]].sort((a, b) => b[1] - a[1]);
    if (sides[0]?.[1] > 0 && sides[0][1] >= sides[1][1] * 1.25) deviations.push(`${sides[0][0]}缺失突出部件`); else deviations.push('剪影轮廓存在明显差异');
  }
  return { verdict: pass ? 'pass' : 'fail', pass, minIoU, tolerance, deviationDirection: pass ? '未发现超出阈值的剪影或宽高比偏差' : deviations.join('；'), deviations, source: 'cpu-heuristic' };
}

export function referenceDiff(referenceImage, captureImage, options = {}) {
  const { expected = {}, ...comparisonOptions } = options;
  const comparison = compareReferenceDiff(referenceImage, captureImage, comparisonOptions);
  return { ...comparison, judgment: judgeReferenceDiff(comparison, expected) };
}
