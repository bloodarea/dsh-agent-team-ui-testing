import test from 'node:test';
import assert from 'node:assert/strict';
import { encodeRgbaPng, normalizeReferenceImage } from '../../targets/three-d/spec/reference.js';
import { decodeReferenceWebp } from '../../targets/three-d/spec/reference-codecs.js';

// Genuine lossless WebP files generated from known RGBA patterns by Pillow 13.0.0
// (linked against libwebp; lossless=True, method=0, exact=True). The fixtures are
// embedded so the acceptance test has no image-library or network dependency.
const WEBP_SOLID = Buffer.from('UklGRh4AAABXRUJQVlA4TBEAAAAvB8ABAAfQrUZ0uf+BiOh/AAA=', 'base64');
const WEBP_CHECKER = Buffer.from('UklGRiwAAABXRUJQVlA4TB8AAAAvB8ABEA8Q87///wMMBwKBhHLJOIeI6D/BJE21HZMdAA==', 'base64');
const JPEG = Buffer.from('/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAAIAAgBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAAA//EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AJ//Z', 'base64');
const throwsCode = (fn, code, predicate = () => true) => assert.throws(fn, error => error.code === code && error.effectState === 'none' && predicate(error), `expected ${code}`);
function webpChunk(type, payload) {
  const header = Buffer.alloc(8); header.write(type, 0, 4, 'ascii'); header.writeUInt32LE(payload.length, 4);
  return Buffer.concat([header, payload, payload.length & 1 ? Buffer.alloc(1) : Buffer.alloc(0)]);
}
function webp(chunks) {
  const body = Buffer.concat([Buffer.from('WEBP'), ...chunks]); const header = Buffer.alloc(8); header.write('RIFF', 0, 4, 'ascii'); header.writeUInt32LE(body.length, 4); return Buffer.concat([header, body]);
}
function pngChunk(type, payload) {
  const label = Buffer.from(type, 'ascii'); const out = Buffer.alloc(payload.length + 12); out.writeUInt32BE(payload.length, 0); label.copy(out, 4); payload.copy(out, 8);
  let crc = 0xffffffff; for (const byte of Buffer.concat([label, payload])) { crc ^= byte; for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0); }
  out.writeUInt32BE((crc ^ 0xffffffff) >>> 0, payload.length + 8); return out;
}

 test('real VP8L solid-color sample decodes to exact 8x8 RGBA pixels', () => {
  const decoded = decodeReferenceWebp(WEBP_SOLID);
  assert.deepEqual([decoded.widthPx, decoded.heightPx, decoded.mediaType], [8, 8, 'image/webp']);
  assert.equal(decoded.decoder.name, 'reference-webp-vp8l'); assert.equal(decoded.sourceSha256.length, 64);
  for (let p = 0; p < decoded.pixels.length; p += 4) assert.deepEqual([...decoded.pixels.subarray(p, p + 4)], [17, 91, 203, 255]);
  assert.ok(decoded.pixels.some(value => value !== 0));
  const normalized = normalizeReferenceImage(WEBP_SOLID);
  assert.deepEqual([normalized.widthPx, normalized.heightPx, normalized.transparentPixels, normalized.configSha256.length], [8, 8, 0, 64]);
});

test('real VP8L checkerboard preserves exact colors and alpha through normalization', () => {
  const decoded = decodeReferenceWebp(WEBP_CHECKER);
  assert.deepEqual([decoded.widthPx, decoded.heightPx], [8, 8]);
  for (let y = 0; y < 8; y++) for (let x = 0; x < 8; x++) {
    const p = (y * 8 + x) * 4; const expected = (x + y) % 2 === 0 ? [255, 0, 0, 255] : [0, 0, 255, 128];
    assert.deepEqual([...decoded.pixels.subarray(p, p + 4)], expected, `pixel (${x},${y})`);
  }
  const normalized = normalizeReferenceImage(WEBP_CHECKER);
  assert.equal(normalized.transparentPixels, 32); assert.equal(normalized.configSha256.length, 64);
  assert.ok(normalized.pixels.some(value => value !== 0));
});

test('real VP8L predictor, color and subtract-green transform samples match known rasters', () => {
  const cases = [
    { bytes: Buffer.from('UklGRioAAABXRUJQVlA4TB4AAAAvB8ABALmM6H/sIqL/ASEBYYn/QzUHJmMYYgKAWzc=', 'base64'), width: 8, pixel: (x, y) => [x * 25, y * 30, (x + y) * 12, 255] },
    { bytes: Buffer.from('UklGRiYAAABXRUJQVlA4TBkAAAAvB8ABAM1VIKL/ATIBi6GC/ml9CkRE0s0NAA==', 'base64'), width: 8, pixel: (x, y) => { const value = x * 20 + y * 3; return [value, value, value, 255]; } },
    { bytes: Buffer.from('UklGRi4AAABXRUJQVlA4TCIAAAAvH8AHAM1lRP8DSts2YDr/v7u4ZPoVAgiAgiYmwDfWxb0B', 'base64'), width: 32, pixel: (x, y) => { const value = (x * 3 + y * 5) & 255; return [value, (value + 3) & 255, (value + 6) & 255, 255]; } },
  ];
  for (const { bytes, width, pixel } of cases) {
    const decoded = decodeReferenceWebp(bytes); assert.deepEqual([decoded.widthPx, decoded.heightPx], [width, width]);
    for (let y = 0; y < width; y++) for (let x = 0; x < width; x++) { const offset = (y * width + x) * 4; assert.deepEqual([...decoded.pixels.subarray(offset, offset + 4)], pixel(x, y), `pixel (${x},${y})`); }
  }
});

test('extended VP8X container is recognized and dimensions are cross-checked', () => {
  const payload = WEBP_SOLID.subarray(20, 20 + WEBP_SOLID.readUInt32LE(16)); const canvas = Buffer.alloc(10); canvas.writeUIntLE(7, 4, 3); canvas.writeUIntLE(7, 7, 3);
  const extended = webp([webpChunk('VP8X', canvas), webpChunk('VP8L', payload)]); const decoded = decodeReferenceWebp(extended);
  assert.deepEqual([decoded.widthPx, decoded.heightPx], [8, 8]);
  const mismatched = Buffer.from(canvas); mismatched.writeUIntLE(6, 4, 3); const bad = webp([webpChunk('VP8X', mismatched), webpChunk('VP8L', payload)]);
  throwsCode(() => decodeReferenceWebp(bad), 'DECODE_FAILED', error => /canvas dimensions/.test(error.message));
});

test('RIFF truncation and chunk extent overflow fail closed', () => {
  throwsCode(() => normalizeReferenceImage(WEBP_SOLID.subarray(0, WEBP_SOLID.length - 1)), 'DECODE_FAILED');
  const oversized = Buffer.from(WEBP_SOLID); oversized.writeUInt32LE(0xffffffff, 16);
  throwsCode(() => normalizeReferenceImage(oversized), 'DECODE_FAILED', error => /chunk length exceeds/.test(error.message));
});

test('unsupported VP8 lossy and nonstandard VP8L version return explicit reasons', () => {
  const lossy = webp([webpChunk('VP8 ', Buffer.alloc(10))]);
  throwsCode(() => normalizeReferenceImage(lossy), 'ALGORITHM_UNAVAILABLE', error => /VP8 lossy decoding.*not implemented/.test(error.details?.reason));
  const version = Buffer.from(WEBP_SOLID); version[24] |= 0x20;
  throwsCode(() => normalizeReferenceImage(version), 'ALGORITHM_UNAVAILABLE', error => /VP8L version field is 1/.test(error.details?.reason));
});

test('ICCP-bearing WebP is refused without silently assuming sRGB', () => {
  const payload = WEBP_SOLID.subarray(20, 20 + WEBP_SOLID.readUInt32LE(16));
  const tagged = webp([webpChunk('ICCP', Buffer.from('non-sRGB profile placeholder')), webpChunk('VP8L', payload)]);
  throwsCode(() => normalizeReferenceImage(tagged), 'ALGORITHM_UNAVAILABLE', error => /ICCP is present/.test(error.details?.reason));
});

test('baseline JPEG remains accepted and strict PNG integrity/feature rejections remain unchanged', () => {
  const jpeg = normalizeReferenceImage(JPEG);
  assert.deepEqual([jpeg.widthPx, jpeg.heightPx, jpeg.decoder.name, jpeg.transparentPixels], [8, 8, 'reference-jpeg-baseline', 0]);
  const png = encodeRgbaPng(2, 2, new Uint8Array(16).fill(255));
  assert.deepEqual([normalizeReferenceImage(png).widthPx, normalizeReferenceImage(png).heightPx], [2, 2]);
  throwsCode(() => normalizeReferenceImage(png.subarray(0, png.length - 1)), 'DECODE_FAILED');
  const insertion = png.indexOf(Buffer.from('IDAT')) - 4; const withExif = Buffer.concat([png.subarray(0, insertion), pngChunk('eXIf', Buffer.from([0x49, 0x49, 0x2a, 0, 8, 0, 0, 0])), png.subarray(insertion)]);
  throwsCode(() => normalizeReferenceImage(withExif), 'ALGORITHM_UNAVAILABLE');
});
