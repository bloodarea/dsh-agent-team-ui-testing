import test from 'node:test';
import assert from 'node:assert/strict';
import { extractReferenceForeground, analyzeReferenceWhiteboxV2 } from '../../targets/three-d/spec/reference-v2.js';
import { compareReferenceDiff } from '../../targets/three-d/spec/reference-diff.js';
import { validateToolInput } from '../../tools/blender/schema.js';

const WHITE = [255, 255, 255];
const MODEL = [20, 35, 60];
function rectangleImage(widthPx, heightPx, [left, top, right, bottom], backgroundAlpha = 255) {
  const pixels = new Uint8Array(widthPx * heightPx * 4);
  for (let y = 0; y < heightPx; y++) for (let x = 0; x < widthPx; x++) {
    const inside = x >= left && x < right && y >= top && y < bottom;
    const p = (y * widthPx + x) * 4;
    pixels.set(inside ? MODEL : WHITE, p);
    pixels[p + 3] = inside ? 255 : backgroundAlpha;
  }
  return { pixels, widthPx, heightPx };
}
function withCornerAlpha(image, alpha = 100) {
  const copy = { ...image, pixels: new Uint8Array(image.pixels) };
  for (const index of [0, image.widthPx - 1, (image.heightPx - 1) * image.widthPx, image.widthPx * image.heightPx - 1]) copy.pixels[index * 4 + 3] = alpha;
  return copy;
}

// The rectangle is 10 columns by 12 rows; all other pixels are white.
test('opaque images retain background-distance masks with exactly 120 foreground pixels', () => {
  const image = rectangleImage(20, 20, [5, 4, 15, 16]);
  for (const options of [{}, { background: WHITE, thresholds: [16, 32] }]) {
    const result = extractReferenceForeground(image, options);
    assert.equal(result.threshold.type, 'background-distance');
    assert.equal(result.foregroundPixels, 10 * 12);
    assert.equal(result.coverageRatio, 120 / 400);
    assert.equal(result.transparentRatio, 0);
    assert.equal(result.degradedReason, undefined);
    for (let y = 0; y < 20; y++) for (let x = 0; x < 20; x++) {
      assert.equal(result.mask[y * 20 + x], x >= 5 && x < 15 && y >= 4 && y < 16 ? 255 : 0);
    }
  }
});

test('four semitransparent corner pixels below 2% preserve opaque background masks', () => {
  const opaque = rectangleImage(20, 20, [5, 4, 15, 16]);
  const corners = withCornerAlpha(opaque);
  for (const options of [{}, { background: WHITE, thresholds: [16, 32] }]) {
    const baseline = extractReferenceForeground(opaque, options);
    const result = extractReferenceForeground(corners, options);
    assert.equal(result.degradedReason, 'alpha-branch-below-floor');
    assert.equal(result.transparentRatio, 4 / 400);
    assert.equal(result.threshold.type, 'background-distance');
    assert.equal(result.foregroundPixels, 120);
    assert.deepEqual(result.mask, baseline.mask);
    assert.deepEqual(result.threshold, baseline.threshold);
    assert.equal(result.maskConfidence, baseline.maskConfidence);
    assert.equal(result.coverageRatio, baseline.coverageRatio);
    assert.deepEqual(result.background, baseline.background);
  }
});

test('four transparent black corners are composited without expanding the model bbox', () => {
  const rectangle = [290, 60, 350, 300];
  const opaque = rectangleImage(640, 360, rectangle);
  const capture = withCornerAlpha(opaque, 0);
  for (const index of [0, 639, 359 * 640, 640 * 360 - 1]) capture.pixels.fill(0, index * 4, index * 4 + 3);
  const original = new Uint8Array(capture.pixels);
  for (const options of [{}, { background: WHITE, thresholds: [16, 32] }]) {
    const baseline = extractReferenceForeground(opaque, options);
    const result = extractReferenceForeground(capture, options);
    assert.equal(result.degradedReason, 'alpha-branch-below-floor');
    assert.equal(result.threshold.type, 'background-distance');
    assert.equal(result.compositedTransparentPixels, 4);
    assert.deepEqual(result.background, WHITE);
    assert.equal(result.foregroundPixels, 60 * 240);
    assert.equal(result.foregroundPixels, baseline.foregroundPixels);
    assert.deepEqual(result.mask, baseline.mask);
    const analysis = analyzeReferenceWhiteboxV2(capture, options);
    assert.deepEqual(analysis.bbox, { x: 290, y: 60, width: 60, height: 240 });
    assert.equal(analysis.bbox.x + analysis.bbox.width, rectangle[2]);
    assert.equal(analysis.bbox.y + analysis.bbox.height, rectangle[3]);
    assert.equal(compareReferenceDiff(opaque, capture, options).silhouetteIoU, 1);
  }
  assert.deepEqual(capture.pixels, original, 'compositing must not mutate the caller image');
});

test('real transparent backgrounds use alpha >= 128 and exclude alpha 100 and 127', () => {
  const image = rectangleImage(10, 10, [4, 4, 6, 6], 0);
  for (const [index, alpha] of [100, 200, 127, 128].entries()) image.pixels[index * 4 + 3] = alpha;
  const result = extractReferenceForeground(image);
  assert.deepEqual(result.threshold, { type: 'alpha', value: 128 });
  assert.equal(result.transparentRatio, 0.96);
  assert.ok(result.transparentRatio >= 0.5);
  assert.equal(result.background, null);
  assert.equal(result.degradedReason, undefined);
  assert.deepEqual([...result.mask.slice(0, 4)], [0, 255, 0, 255]);
  assert.equal(result.foregroundPixels, 4 + 2);
});

test('alpha branch starts at the inclusive 2% floor', () => {
  const image = rectangleImage(10, 10, [4, 4, 6, 6]);
  image.pixels[3] = 0;
  const below = extractReferenceForeground(image);
  assert.equal(below.transparentRatio, 0.01);
  assert.equal(below.threshold.type, 'background-distance');
  assert.equal(below.degradedReason, 'alpha-branch-below-floor');
  image.pixels[7] = 0;
  const atFloor = extractReferenceForeground(image);
  assert.equal(atFloor.transparentRatio, 0.02);
  assert.deepEqual(atFloor.threshold, { type: 'alpha', value: 128 });
  assert.equal(atFloor.foregroundPixels, 98);
  assert.equal(atFloor.degradedReason, undefined);
});

test('640x360 viewport corners recover matching silhouettes while 20% compression remains measurable', () => {
  const reference = rectangleImage(640, 360, [290, 60, 350, 300]);
  const capture = withCornerAlpha(rectangleImage(640, 360, [290, 60, 350, 300]));
  const options = { background: WHITE, thresholds: [16, 32] };
  const same = compareReferenceDiff(reference, capture, options);
  const inferred = compareReferenceDiff(reference, capture);
  assert.ok(same.silhouetteIoU > 0.95, `${same.silhouetteIoU}`);
  assert.equal(same.silhouetteIoU, 1);
  assert.equal(inferred.silhouetteIoU, same.silhouetteIoU);
  assert.equal(same.aspectRatioDelta, 0);
  assert.deepEqual(same.centroidShift, [0, 0]);
  assert.deepEqual(same.masks.reference, same.masks.capture);

  // 240 * 0.8 = 192 rows, centered on the same point.
  const compressed = withCornerAlpha(rectangleImage(640, 360, [290, 84, 350, 276]));
  const squashed = compareReferenceDiff(reference, compressed, options);
  assert.ok(squashed.silhouetteIoU < same.silhouetteIoU - 0.15, `${squashed.silhouetteIoU}`);
  assert.ok(Math.abs(squashed.aspectRatioDelta - 0.2) < 1e-12, `${squashed.aspectRatioDelta}`);

  // The old alpha>=1 path produced an all-foreground capture mask. An opaque
  // full-canvas dark rectangle produces that exact mask with explicit white bg.
  const oldMaskSurrogate = rectangleImage(640, 360, [0, 0, 640, 360]);
  const old = compareReferenceDiff(reference, oldMaskSurrogate, options);
  assert.ok(old.masks.capture.every(value => value === 255));
  assert.ok(old.silhouetteIoU < 0.25, `${old.silhouetteIoU}`);
  console.log(`Synthetic 640x360: old full-canvas-mask IoU=${old.silhouetteIoU.toFixed(6)}, corrected IoU=${same.silhouetteIoU.toFixed(6)}, compressed IoU=${squashed.silhouetteIoU.toFixed(6)}, aspectRatioDelta=${squashed.aspectRatioDelta.toFixed(6)}`);
});

test('Ajv accepts reference_diff background/thresholds and keeps required fields and bounds closed', () => {
  // validateToolInput uses the repository's Ajv 8 Draft 2020-12 validator.
  const expected = { minIoU: 0.8, tolerance: 0.1, background: WHITE, thresholds: [16, 32] };
  const request = candidate => ({ action: 'verify', source: 'artifact', assertions: [{
    id: 'foreground', kind: 'reference_diff', subject: 'model',
    referenceArtifactId: 'art_reference', captureArtifactId: 'art_capture', mode: 'silhouette', expected: candidate,
  }] });
  const validate = candidate => validateToolInput('blender_verify', request(candidate));
  const accepted = validate(expected);
  assert.equal(accepted.valid, true, JSON.stringify(accepted.errors));
  assert.equal(validate({ minIoU: 0.8, tolerance: 0.1 }).valid, true);
  assert.equal(validate({ ...expected, background: [0, 128, 255], thresholds: [0, 0.5, 1, 2, 3, 4, 5, 6] }).valid, true);
  for (const field of ['minIoU', 'tolerance']) {
    const missing = { ...expected }; delete missing[field];
    const result = validate(missing);
    assert.equal(result.valid, false, `missing ${field}`);
    assert.ok(result.errors.some(error => error.keyword === 'required' && error.params.missingProperty === field));
  }
  for (const background of [[], [255, 255], [255, 255, 255, 255], [-1, 0, 0], [0, 0, 256], [0, 0.5, 0], 'white']) {
    assert.equal(validate({ ...expected, background }).valid, false, `background ${JSON.stringify(background)}`);
  }
  for (const thresholds of [[], [-1], [1, '2'], new Array(9).fill(16)]) {
    assert.equal(validate({ ...expected, thresholds }).valid, false, `thresholds ${JSON.stringify(thresholds)}`);
  }
  assert.equal(validate({ ...expected, unknown: true }).valid, false);
});
