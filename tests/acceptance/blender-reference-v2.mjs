import test from 'node:test';
import assert from 'node:assert/strict';
import {
  encodeRgbaPng, normalizeReferenceImage, createRoiMapping, mapPointToSource, mapPointFromSource,
} from '../../targets/three-d/spec/reference.js';
import {
  createReferencePyramid, cropReferenceRoi, checkRoiMappingRoundTrip, analyzeReferenceWhiteboxV2,
} from '../../targets/three-d/spec/reference-v2.js';
import { compareReferenceDiff, judgeReferenceDiff } from '../../targets/three-d/spec/reference-diff.js';

const JPEG = Buffer.from('/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAAIAAgBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAAA//EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AJ//Z', 'base64'); // '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAUDBAQEAwUEBAQFBQUGBwwIBwcHBw8LCwkMEQ8SEhEPERETFhwXExQaFRERGCEYGh0dHx8fExciJCIeJBweHx7/2wBDAQUFBQcGBw4ICA4eFBEUHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh7/wAARCAAIAAgDAREAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZ2ZnaWpxdHV2d3h5eoOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDz2vjD+gj/2Q==', 'base64');
const WEBP_LOSSLESS = Buffer.from('UklGRh4AAABXRUJQVlA4TBEAAAAvB8ABAAdQlCLXo/+BiOh/AAA=', 'base64');
const WEBP_LOSSY = Buffer.from('UklGRjwAAABXRUJQVlA4IDAAAAAwAQCdASoIAAgAAUAmJaAAA3AA/vCbQ//+LQ/t5/wa3Nf//uyf//bJ//9sn/uEAAA=', 'base64');
const throwsCode = (fn, code, predicate = () => true) => assert.throws(fn, error => error.code === code && error.effectState === 'none' && predicate(error), code);
function pngChunk(type, data) {
  const label = Buffer.from(type, 'ascii'); const out = Buffer.alloc(data.length + 12); out.writeUInt32BE(data.length, 0); label.copy(out, 4); data.copy(out, 8);
  let crc = 0xffffffff; for (const byte of Buffer.concat([label, data])) { crc ^= byte; for (let i = 0; i < 8; i++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0); }
  out.writeUInt32BE((crc ^ 0xffffffff) >>> 0, data.length + 8); return out;
}
function solidImage(widthPx, heightPx, bg = [255, 255, 255], shape = [20, 10, 80, 90]) {
  const pixels = new Uint8Array(widthPx * heightPx * 4);
  for (let y = 0; y < heightPx; y++) for (let x = 0; x < widthPx; x++) {
    const inside = x >= shape[0] && x < shape[2] && y >= shape[1] && y < shape[3]; const p = (y * widthPx + x) * 4;
    const c = inside ? [20, 35, 60] : bg; pixels[p] = c[0]; pixels[p + 1] = c[1]; pixels[p + 2] = c[2]; pixels[p + 3] = 255;
  }
  return { pixels, widthPx, heightPx };
}

test('PNG strict baseline still rejects truncation, CRC errors, and eXIf chunks', () => {
  const png = encodeRgbaPng(2, 2, new Uint8Array(16).fill(255));
  throwsCode(() => normalizeReferenceImage(png.subarray(0, png.length - 1)), 'DECODE_FAILED');
  const badCrc = Buffer.from(png); badCrc[29] ^= 0x01; throwsCode(() => normalizeReferenceImage(badCrc), 'DECODE_FAILED');
  const exif = pngChunk('eXIf', Buffer.from([0x49, 0x49, 0x2a, 0, 8, 0, 0, 0])); const insertion = png.indexOf(Buffer.from('IDAT')) - 4;
  const withExif = Buffer.concat([png.subarray(0, insertion), exif, png.subarray(insertion)]);
  throwsCode(() => normalizeReferenceImage(withExif), 'ALGORITHM_UNAVAILABLE');
});

test('baseline JPEG sample decodes to controlled RGBA with source hash and decoder metadata', () => {
  const image = normalizeReferenceImage(JPEG);
  assert.deepEqual([image.widthPx, image.heightPx, image.pixels.length, image.mediaType], [8, 8, 8 * 8 * 4, 'image/png']);
  assert.equal(image.sourceSha256.length, 64); assert.equal(image.decoder.name, 'reference-jpeg-baseline');
  assert.equal(image.decoder.algorithm.includes('baseline sequential DCT'), true);
  assert.ok(image.pixels[3] === 255 && image.pixels.at(-1) === 255);
  assert.equal(normalizeReferenceImage(JPEG).sha256, image.sha256);
});

test('actual VP8L WebP fixture decodes while VP8 lossy remains explicitly unavailable', () => {
  const image = normalizeReferenceImage(WEBP_LOSSLESS);
  assert.deepEqual([image.widthPx, image.heightPx, image.pixels.length], [8, 8, 8 * 8 * 4]);
  assert.ok(image.pixels.some(value => value !== 0)); assert.equal(image.decoder.name, 'reference-webp-vp8l');
  throwsCode(() => normalizeReferenceImage(WEBP_LOSSY), 'ALGORITHM_UNAVAILABLE', error => /VP8 lossy decoding.*not implemented/.test(error.details?.reason));
  throwsCode(() => normalizeReferenceImage(Buffer.from('RIFFxxxxWEBP')), 'DECODE_FAILED');
  throwsCode(() => normalizeReferenceImage(Buffer.from('not-a-jpeg-or-webp')), 'ALGORITHM_UNAVAILABLE');
  throwsCode(() => normalizeReferenceImage(Buffer.from([0xff, 0xd8, 0xff, 0xd9])), 'DECODE_FAILED');
});

test('1x/0.5x/0.25x area pyramid and arbitrary crop retain affine source mapping within 1px', () => {
  const image = solidImage(101, 79); const pyramid = createReferencePyramid(image);
  assert.deepEqual(Object.keys(pyramid.levels), ['1', '0.5', '0.25']);
  assert.deepEqual([pyramid.levels['0.5'].widthPx, pyramid.levels['0.5'].heightPx], [51, 40]);
  assert.deepEqual([pyramid.levels['0.25'].widthPx, pyramid.levels['0.25'].heightPx], [25, 20]);
  const errors = [];
  for (const scale of [0.5, 0.25]) {
    const mapping = createRoiMapping({ widthPx: image.widthPx, heightPx: image.heightPx, rectPx: [11, 7, 61, 43], scale });
    const check = checkRoiMappingRoundTrip(mapping); errors.push(check.maxErrorPx);
    assert.equal(check.withinOnePixel, true); assert.ok(check.integerPixelErrorPx <= 1);
    const src = [41.5, 28.5]; const derived = mapPointFromSource(mapping, src); const roundtrip = mapPointToSource(mapping, derived);
    assert.ok(Math.hypot(roundtrip[0] - src[0], roundtrip[1] - src[1]) <= 1);
  }
  const crop = cropReferenceRoi(image, [11, 7, 61, 43], { scale: 0.25 });
  assert.deepEqual([crop.widthPx, crop.heightPx], [15, 11]);
  console.log(`ROI mapping measured max round-trip errors: ${errors.map(v => `${v}px`).join(', ')}`);
});

test('whitebox_v2 reports mask, Sobel, palette, symmetry, surfaces, honest anchors and rejects invalid anchors', () => {
  const image = solidImage(100, 100); const result = analyzeReferenceWhiteboxV2(image, { anchors: [{ p1: [0.2, 0.1], p2: [0.8, 0.1], lengthMeters: 1.2 }] });
  assert.equal(result.profile, 'whitebox_v2'); assert.equal(result.mask.source, 'cpu-heuristic');
  assert.equal(result.edges.operator, 'Sobel-3x3-on-binary-mask'); assert.ok(result.palette.length >= 3 && result.palette.length <= 5);
  assert.ok(result.symmetryScore.horizontal >= 0 && result.symmetryScore.horizontal <= 1);
  assert.ok(result.symmetryScore.vertical >= 0 && result.symmetryScore.vertical <= 1);
  assert.equal(result.calibration.status, 'calibrated-planar'); assert.ok(result.calibration.metersPerPixel > 0);
  assert.ok(result.calibration.widthMeters > 0 && result.calibration.heightMeters > 0 && result.calibration.uncertaintyMeters > 0);
  const noAnchors = analyzeReferenceWhiteboxV2(image); assert.equal(noAnchors.calibration.status, 'undecidable');
  for (const anchor of [{ p1: [0, 0], p2: [1, 0] }, { p1: [0, 0], p2: [1, 0], lengthMeters: 0 }]) throwsCode(() => analyzeReferenceWhiteboxV2(image, { anchors: [anchor] }), 'INVALID_ANCHOR');
});

test('whitebox_v2 completes one 640x480 CPU analysis in under 500ms', () => {
  const image = solidImage(640, 480, [250, 250, 250], [100, 70, 540, 410]); const start = performance.now();
  const result = analyzeReferenceWhiteboxV2(image, { background: [250, 250, 250] }); const elapsedMs = performance.now() - start;
  assert.equal(result.widthPx, 640); assert.ok(elapsedMs < 500, `${elapsedMs.toFixed(2)}ms exceeded 500ms`);
  console.log(`whitebox_v2 640x480 measured: ${elapsedMs.toFixed(3)}ms`);
});

test('reference_diff self-comparison passes; a 20% vertical compression lowers IoU and changes AR by about 0.2', () => {
  const reference = solidImage(100, 100); const same = compareReferenceDiff(reference, reference);
  assert.ok(same.silhouetteIoU > 0.98); assert.ok(Math.abs(same.aspectRatioDelta) < 1e-12);
  assert.equal(judgeReferenceDiff(same, { minIoU: 0.9, tolerance: 0.1 }).verdict, 'pass');
  const compressed = solidImage(100, 100); compressed.pixels.fill(255);
  for (let y = 10; y < 90; y++) for (let x = 20; x < 80; x++) {
    const dy = Math.round(50 + (y + 0.5 - 50) * 0.8); const p = (dy * 100 + x) * 4;
    compressed.pixels[p] = 20; compressed.pixels[p + 1] = 35; compressed.pixels[p + 2] = 60; compressed.pixels[p + 3] = 255;
  }
  const diff = compareReferenceDiff(reference, compressed);
  assert.ok(diff.silhouetteIoU < same.silhouetteIoU - 0.05);
  assert.ok(Math.abs(diff.aspectRatioDelta - 0.2) < 0.03, `${diff.aspectRatioDelta}`);
  assert.ok(Buffer.isBuffer(diff.comparisonPng) && diff.comparisonPng.subarray(0, 8).equals(Buffer.from([137,80,78,71,13,10,26,10])));
  const [tw, th] = [diff.comparisonImage.widthPx, diff.comparisonImage.heightPx]; assert.deepEqual([tw, th], [576, 192]);
  const samplePanel = (panel, x = 96, y = 96) => [...diff.comparisonImage.pixels.slice((y * tw + panel * 192 + x) * 4, (y * tw + panel * 192 + x) * 4 + 3)];
  assert.deepEqual(samplePanel(0), [24, 24, 28]); assert.deepEqual(samplePanel(1), [24, 24, 28]);
  assert.deepEqual(samplePanel(2), [245, 210, 42]);
  assert.equal(judgeReferenceDiff(diff, { minIoU: 0.9, tolerance: 0.1 }).verdict, 'fail');
});
