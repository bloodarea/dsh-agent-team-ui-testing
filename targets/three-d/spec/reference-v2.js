import { fail } from './json.js';
import { createRoiMapping, mapPointFromSource, mapPointToSource } from './reference.js';

const clampByte = value => Math.max(0, Math.min(255, Math.floor(value + 0.5)));
const dimensions = (widthPx, heightPx) => {
  if (!Number.isSafeInteger(widthPx) || !Number.isSafeInteger(heightPx) || widthPx < 1 || heightPx < 1 || widthPx > 8192 || heightPx > 8192 || widthPx * heightPx > 24 * 1024 * 1024) fail('RESOURCE_LIMIT', 'Reference dimensions exceed CPU analysis limits.');
};
function validateImage(image) {
  if (!image || !Number.isSafeInteger(image.widthPx) || !Number.isSafeInteger(image.heightPx)) fail('INVALID_IMAGE', 'Expected an RGBA image with integer widthPx and heightPx.');
  dimensions(image.widthPx, image.heightPx);
  if (!(image.pixels instanceof Uint8Array) || image.pixels.length !== image.widthPx * image.heightPx * 4) fail('INVALID_IMAGE', 'RGBA byte count does not match image dimensions.');
}

/** Deterministic box-filter (area-average) resize in encoded sRGB byte space. */
export function resizeReferenceArea(image, widthPx, heightPx) {
  validateImage(image); dimensions(widthPx, heightPx);
  const { pixels, widthPx: sw, heightPx: sh } = image; const output = new Uint8Array(widthPx * heightPx * 4);
  for (let y = 0; y < heightPx; y++) {
    const y0 = y * sh / heightPx; const y1 = (y + 1) * sh / heightPx;
    const firstY = Math.floor(y0); const lastY = Math.ceil(y1);
    for (let x = 0; x < widthPx; x++) {
      const x0 = x * sw / widthPx; const x1 = (x + 1) * sw / widthPx;
      const firstX = Math.floor(x0); const lastX = Math.ceil(x1); const sums = [0, 0, 0, 0]; let weight = 0;
      for (let sy = firstY; sy < lastY; sy++) {
        const wy = Math.max(0, Math.min(y1, sy + 1) - Math.max(y0, sy));
        for (let sx = firstX; sx < lastX; sx++) {
          const wx = Math.max(0, Math.min(x1, sx + 1) - Math.max(x0, sx)); const w = wx * wy; const p = (sy * sw + sx) * 4;
          for (let c = 0; c < 4; c++) sums[c] += pixels[p + c] * w; weight += w;
        }
      }
      const q = (y * widthPx + x) * 4; for (let c = 0; c < 4; c++) output[q + c] = clampByte(sums[c] / weight);
    }
  }
  return { pixels: output, widthPx, heightPx };
}

/** Build fixed 1x/0.5x/0.25x levels using area-average downsampling. */
export function createReferencePyramid(image) {
  validateImage(image); const levels = {};
  for (const scale of [1, 0.5, 0.25]) {
    const widthPx = Math.max(1, Math.round(image.widthPx * scale)); const heightPx = Math.max(1, Math.round(image.heightPx * scale));
    const level = scale === 1 ? { pixels: new Uint8Array(image.pixels), widthPx, heightPx } : resizeReferenceArea(image, widthPx, heightPx);
    const mapping = createRoiMapping({ widthPx: image.widthPx, heightPx: image.heightPx, rectPx: [0, 0, image.widthPx, image.heightPx], scale, outputWidth: widthPx, outputHeight: heightPx });
    levels[String(scale)] = { ...level, scale, mapping };
  }
  return { sourceWidthPx: image.widthPx, sourceHeightPx: image.heightPx, levels };
}

/** Crop in source pixel-boundary coordinates and resample the crop at `scale`. */
export function cropReferenceRoi(image, rectPx, { scale = 1 } = {}) {
  validateImage(image);
  if (!Array.isArray(rectPx) || rectPx.length !== 4 || !rectPx.every(Number.isInteger) || rectPx[0] < 0 || rectPx[1] < 0 || rectPx[2] < 1 || rectPx[3] < 1 || rectPx[0] + rectPx[2] > image.widthPx || rectPx[1] + rectPx[3] > image.heightPx || !Number.isFinite(scale) || scale <= 0) fail('INVALID_ROI', 'ROI must be an integer source rectangle with a finite positive scale.');
  const [x, y, w, h] = rectPx; const outputWidth = Math.max(1, Math.round(w * scale)); const outputHeight = Math.max(1, Math.round(h * scale));
  const crop = { pixels: new Uint8Array(w * h * 4), widthPx: w, heightPx: h };
  for (let row = 0; row < h; row++) crop.pixels.set(image.pixels.subarray(((y + row) * image.widthPx + x) * 4, ((y + row) * image.widthPx + x + w) * 4), row * w * 4);
  const raster = outputWidth === w && outputHeight === h ? crop : resizeReferenceArea(crop, outputWidth, outputHeight);
  const mapping = createRoiMapping({ widthPx: image.widthPx, heightPx: image.heightPx, rectPx: [...rectPx], scale, outputWidth, outputHeight });
  return { ...raster, rectPx: [...rectPx], scale, mapping, sourceWidthPx: image.widthPx, sourceHeightPx: image.heightPx };
}

/** Round-trip check for an ROI affine map; integer crop bounds may differ by at most one pixel. */
export function checkRoiMappingRoundTrip(mapping) {
  const [x, y, w, h] = mapping.rectPx; const inset = Math.min(0.001, w / 4, h / 4);
  const points = [[x + inset, y + inset], [x + w / 2, y + h / 2], [x + w - inset, y + h - inset]];
  let maxErrorPx = 0;
  for (const source of points) { const derived = mapPointFromSource(mapping, source); const back = mapPointToSource(mapping, derived); maxErrorPx = Math.max(maxErrorPx, Math.hypot(back[0] - source[0], back[1] - source[1])); }
  const integerPixelErrorPx = Math.ceil(maxErrorPx);
  return { maxErrorPx, integerPixelErrorPx, withinOnePixel: integerPixelErrorPx <= 1, samples: points.length };
}

function cornerBackground(image) {
  const { pixels, widthPx: w, heightPx: h } = image;
  const coords = [[0, 0], [w - 1, 0], [0, h - 1], [w - 1, h - 1]];
  const samples = coords.map(([x, y]) => { const p = (y * w + x) * 4; return [pixels[p], pixels[p + 1], pixels[p + 2]]; });
  const color = [0, 1, 2].map(c => { const sorted = samples.map(sample => sample[c]).sort((a, b) => a - b); return (sorted[1] + sorted[2]) / 2; });
  const variance = samples.reduce((sum, sample) => sum + Math.hypot(sample[0] - color[0], sample[1] - color[1], sample[2] - color[2]), 0) / samples.length;
  return { color, agreement: Math.max(0, 1 - variance / 128) };
}

function compositionBackground(image, sampled) {
  const { pixels, widthPx: w, heightPx: h } = image;
  const corners = [0, w - 1, (h - 1) * w, w * h - 1].filter(i => pixels[i * 4 + 3] >= 128);
  if (corners.length === 4) return sampled;
  if (corners.length) {
    const samples = new Uint8Array(16);
    for (let i = 0; i < 4; i++) samples.set(pixels.subarray(corners[i % corners.length] * 4, corners[i % corners.length] * 4 + 4), i * 4);
    return cornerBackground({ pixels: samples, widthPx: 2, heightPx: 2 });
  }
  const colors = new Map(); let bestColor = null; let bestCount = 0;
  for (let p = 0; p < pixels.length; p += 4) if (pixels[p + 3] >= 128) {
    const key = (pixels[p] << 16) | (pixels[p + 1] << 8) | pixels[p + 2]; const count = (colors.get(key) ?? 0) + 1; colors.set(key, count);
    if (count > bestCount) { bestCount = count; bestColor = [pixels[p], pixels[p + 1], pixels[p + 2]]; }
  }
  return bestColor ? { color: bestColor, agreement: 1 } : sampled;
}

/** Extract a deterministic foreground mask. Opaque inputs use explicit corner/background color deltas. */
export function extractReferenceForeground(image, { background, thresholds = [8, 16, 24, 32, 48, 64] } = {}) {
  validateImage(image);
  const total = image.widthPx * image.heightPx; let transparent = 0;
  for (let p = 3; p < image.pixels.length; p += 4) if (image.pixels[p] < 250) transparent++;
  const transparentRatio = transparent / total;
  if (transparentRatio >= 0.02) {
    const threshold = 128; const mask = new Uint8Array(total); let foregroundPixels = 0;
    for (let i = 0; i < total; i++) if (image.pixels[i * 4 + 3] >= threshold) { mask[i] = 255; foregroundPixels++; }
    return { mask, foregroundPixels, coverageRatio: foregroundPixels / total, threshold: { type: 'alpha', value: threshold }, maskConfidence: Math.min(1, 0.8 + transparent / total * 0.2), background: null, source: 'cpu-heuristic', transparentRatio };
  }
  let sampled;
  if (background !== undefined) {
    if (!Array.isArray(background) || background.length !== 3 || !background.every(value => Number.isFinite(value) && value >= 0 && value <= 255)) fail('INVALID_PREDICATE', 'Background must be an sRGB [r,g,b] triple.');
    sampled = { color: [...background], agreement: 1 };
  } else sampled = cornerBackground(image);
  let compositedTransparentPixels = 0;
  if (transparent > 0) {
    for (let p = 3; p < image.pixels.length; p += 4) if (image.pixels[p] < 128) compositedTransparentPixels++;
    if (compositedTransparentPixels) {
      if (background === undefined) sampled = compositionBackground(image, sampled);
      const pixels = new Uint8Array(image.pixels);
      for (let p = 0; p < pixels.length; p += 4) if (pixels[p + 3] < 128) { pixels.set(sampled.color, p); pixels[p + 3] = 255; }
      image = { ...image, pixels };
    }
  }
  const candidates = [];
  for (const tolerance of thresholds) {
    if (!Number.isFinite(tolerance) || tolerance < 0) fail('INVALID_PREDICATE', 'Background thresholds must be finite and nonnegative.');
    const mask = new Uint8Array(total); let foregroundPixels = 0;
    for (let i = 0; i < total; i++) { const p = i * 4; const distance = Math.hypot(image.pixels[p] - sampled.color[0], image.pixels[p + 1] - sampled.color[1], image.pixels[p + 2] - sampled.color[2]); if (distance > tolerance) { mask[i] = 255; foregroundPixels++; } }
    const coverage = foregroundPixels / total; const plausible = coverage >= 0.005 && coverage <= 0.95;
    const balance = plausible ? 1 - Math.abs(coverage - 0.45) / 0.95 : 0;
    candidates.push({ tolerance, mask, foregroundPixels, coverage, score: balance });
  }
  candidates.sort((a, b) => b.score - a.score || a.tolerance - b.tolerance);
  const best = candidates[0] ?? { tolerance: 0, mask: new Uint8Array(total), foregroundPixels: 0, coverage: 0, score: 0 };
  const confidence = Math.max(0.1, Math.min(0.95, best.score * 0.7 + sampled.agreement * 0.3));
  return { mask: best.mask, foregroundPixels: best.foregroundPixels, coverageRatio: best.coverage, threshold: { type: 'background-distance', color: sampled.color, value: best.tolerance }, maskConfidence: confidence, background: sampled.color, source: 'cpu-heuristic', transparentRatio, compositedTransparentPixels, ...(transparent > 0 ? { degradedReason: 'alpha-branch-below-floor' } : {}) };
}

function maskGeometry(mask, widthPx, heightPx) {
  let left = widthPx; let top = heightPx; let right = -1; let bottom = -1; let sumX = 0; let sumY = 0; let count = 0;
  for (let y = 0; y < heightPx; y++) for (let x = 0; x < widthPx; x++) if (mask[y * widthPx + x]) { left = Math.min(left, x); top = Math.min(top, y); right = Math.max(right, x); bottom = Math.max(bottom, y); sumX += x + 0.5; sumY += y + 0.5; count++; }
  if (!count) return { bbox: null, aspectRatio: null, centroidPx: null, foregroundPixels: 0 };
  const bbox = { x: left, y: top, width: right + 1 - left, height: bottom + 1 - top };
  return { bbox, aspectRatio: bbox.width / bbox.height, centroidPx: [sumX / count, sumY / count], foregroundPixels: count };
}
function sobelMask(mask, widthPx, heightPx) {
  const edges = new Uint8Array(mask.length);
  for (let y = 1; y < heightPx - 1; y++) for (let x = 1; x < widthPx - 1; x++) {
    const at = (xx, yy) => mask[yy * widthPx + xx] ? 1 : 0;
    const gx = -at(x - 1, y - 1) + at(x + 1, y - 1) - 2 * at(x - 1, y) + 2 * at(x + 1, y) - at(x - 1, y + 1) + at(x + 1, y + 1);
    const gy = -at(x - 1, y - 1) - 2 * at(x, y - 1) - at(x + 1, y - 1) + at(x - 1, y + 1) + 2 * at(x, y + 1) + at(x + 1, y + 1);
    if (gx || gy) edges[y * widthPx + x] = 255;
  }
  return edges;
}
function symmetry(mask, widthPx, heightPx, bbox, axis) {
  if (!bbox) return 0; let compared = 0; let same = 0;
  if (axis === 'vertical') {
    for (let y = bbox.y; y < bbox.y + bbox.height; y++) for (let dx = 0; dx < Math.floor(bbox.width / 2); dx++) { const a = y * widthPx + bbox.x + dx; const b = y * widthPx + bbox.x + bbox.width - 1 - dx; compared++; if (mask[a] === mask[b]) same++; }
  } else {
    for (let dy = 0; dy < Math.floor(bbox.height / 2); dy++) for (let x = bbox.x; x < bbox.x + bbox.width; x++) { const a = (bbox.y + dy) * widthPx + x; const b = (bbox.y + bbox.height - 1 - dy) * widthPx + x; compared++; if (mask[a] === mask[b]) same++; }
  }
  return compared ? same / compared : 1;
}
function paletteAndSpecular(image, mask, bbox) {
  const bins = new Map(); let specular = 0; let foreground = 0;
  for (let i = 0; i < mask.length; i++) if (mask[i]) {
    const p = i * 4; const rgb = [image.pixels[p], image.pixels[p + 1], image.pixels[p + 2]]; const key = rgb.map(v => v >> 4).join(','); const bin = bins.get(key) ?? { count: 0, sums: [0, 0, 0] }; bin.count++; for (let c = 0; c < 3; c++) bin.sums[c] += rgb[c]; bins.set(key, bin);
    const max = Math.max(...rgb); const min = Math.min(...rgb); const lum = 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]; if (lum >= 245 && max - min <= 36) specular++; foreground++;
  }
  const sorted = [...bins.values()].sort((a, b) => b.count - a.count || a.sums[0] - b.sums[0]);
  const count = Math.max(3, Math.min(5, sorted.length || 3)); const colors = [];
  for (let i = 0; i < count; i++) { const b = sorted[Math.min(i, sorted.length - 1)] ?? { count: 0, sums: [0, 0, 0] }; colors.push({ rgb: b.count ? b.sums.map(v => clampByte(v / b.count)) : [0, 0, 0], weight: foreground ? b.count / foreground : 0, source: 'cpu-heuristic' }); }
  return { palette: colors, specularRatio: foreground ? specular / foreground : 0 };
}
function calibrateAnchors(anchors, bbox, widthPx, heightPx) {
  const undecidable = ['透视畸变未校准', '纵深、背面和真实三维厚度不可由单幅平面参考图测得', '绝对材质参数不可由像素值可靠反推'];
  if (anchors === undefined || anchors === null || anchors.length === 0) return { status: 'undecidable', metersPerPixel: null, sizeMeters: null, uncertaintyMeters: null, undecidable };
  if (!Array.isArray(anchors)) fail('INVALID_ANCHOR', 'anchors must be an array of same-plane anchor pairs.');
  const ratios = [];
  for (const anchor of anchors) {
    const validPoint = point => Array.isArray(point) && point.length === 2 && point.every(value => Number.isFinite(value) && value >= 0 && value <= 1);
    if (!anchor || !validPoint(anchor.p1) || !validPoint(anchor.p2) || !Number.isFinite(anchor.lengthMeters) || anchor.lengthMeters <= 0) fail('INVALID_ANCHOR', 'Each anchor needs normalized p1/p2 coordinates and lengthMeters > 0.');
    const pixelLength = Math.hypot((anchor.p2[0] - anchor.p1[0]) * widthPx, (anchor.p2[1] - anchor.p1[1]) * heightPx);
    if (pixelLength <= 0) fail('INVALID_ANCHOR', 'Anchor endpoints must be distinct.'); ratios.push(anchor.lengthMeters / pixelLength);
  }
  const metersPerPixel = ratios.reduce((sum, value) => sum + value, 0) / ratios.length; const spread = Math.sqrt(ratios.reduce((sum, value) => sum + (value - metersPerPixel) ** 2, 0) / ratios.length);
  const discretization = metersPerPixel * Math.SQRT1_2; const uncertaintyMeters = discretization + spread;
  const widthMeters = bbox ? bbox.width * metersPerPixel : null; const heightMeters = bbox ? bbox.height * metersPerPixel : null;
  return { status: 'calibrated-planar', metersPerPixel, widthMeters, heightMeters, sizeMeters: bbox ? [widthMeters, heightMeters] : null, uncertaintyMeters, anchorCount: ratios.length, perspective: 'uncalibrated', undecidable };
}

/** CPU-only whitebox_v2 summary. No result is presented as physical ground truth. */
export function analyzeReferenceWhiteboxV2(image, { background, thresholds, anchors } = {}) {
  validateImage(image); const started = performance.now();
  const foreground = extractReferenceForeground(image, { background, thresholds }); const geometry = maskGeometry(foreground.mask, image.widthPx, image.heightPx);
  const edges = sobelMask(foreground.mask, image.widthPx, image.heightPx); const colors = paletteAndSpecular(image, foreground.mask, geometry.bbox);
  const calibration = calibrateAnchors(anchors, geometry.bbox, image.widthPx, image.heightPx);
  const surface = colors.specularRatio > 0.08 ? 'glossy-or-specular-highlight' : colors.specularRatio > 0.02 ? 'mixed-matte-and-highlight' : 'matte-or-diffuse';
  return {
    profile: 'whitebox_v2', status: 'ok', widthPx: image.widthPx, heightPx: image.heightPx,
    mask: { bytes: foreground.mask, foregroundPixels: foreground.foregroundPixels, coverageRatio: foreground.coverageRatio, threshold: foreground.threshold, maskConfidence: foreground.maskConfidence, source: foreground.source },
    edges: { bytes: edges, operator: 'Sobel-3x3-on-binary-mask', edgePixels: edges.reduce((sum, value) => sum + (value ? 1 : 0), 0), source: 'cpu-heuristic' },
    bbox: geometry.bbox, aspectRatio: geometry.aspectRatio, centroidPx: geometry.centroidPx,
    symmetryScore: { horizontal: symmetry(foreground.mask, image.widthPx, image.heightPx, geometry.bbox, 'horizontal'), vertical: symmetry(foreground.mask, image.widthPx, image.heightPx, geometry.bbox, 'vertical'), source: 'cpu-heuristic' },
    palette: colors.palette, specularRatio: colors.specularRatio,
    surfaceSuggestion: { label: surface, confidence: Math.max(0.25, Math.min(0.8, foreground.maskConfidence * 0.65)), source: 'cpu-heuristic', caveat: 'Heuristic visual cue; not a physical material measurement.' },
    calibration, undecidable: calibration.undecidable, source: 'cpu-heuristic', elapsedMs: performance.now() - started,
  };
}

export const whiteboxV2 = analyzeReferenceWhiteboxV2;
