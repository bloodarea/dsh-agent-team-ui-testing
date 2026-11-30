import test from 'node:test';
import assert from 'node:assert/strict';
import { deflateSync } from 'node:zlib';
import { normalizeCaptureImage, normalizeReferenceImage, encodeRgbaPng } from '../../targets/three-d/spec/reference.js';
import { referenceDiff } from '../../targets/three-d/spec/reference-diff.js';

function crc32(bytes) {
  let crc = 0xffffffff;
  for (const value of bytes) { crc ^= value; for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0); }
  return (crc ^ 0xffffffff) >>> 0;
}
function pngChunk(type, data) {
  const label = Buffer.from(type, 'ascii'); const chunk = Buffer.alloc(data.length + 12);
  chunk.writeUInt32BE(data.length, 0); label.copy(chunk, 4); data.copy(chunk, 8);
  chunk.writeUInt32BE(crc32(Buffer.concat([label, data])), data.length + 8);
  return chunk;
}
function addBeforeSrgb(png, ...chunks) {
  const bytes = Buffer.from(png); const ihdrEnd = 8 + 12 + bytes.readUInt32BE(8);
  return Buffer.concat([bytes.subarray(0, ihdrEnd), ...chunks, bytes.subarray(ihdrEnd)]);
}
function image(width = 4, height = 3) {
  const pixels = Buffer.alloc(width * height * 4);
  for (let i = 0; i < width * height; i++) pixels.set(i % width >= 1 && i % width < width - 1 ? [24, 35, 46, 255] : [255, 255, 255, 255], i * 4);
  return { width, height, pixels, png: encodeRgbaPng(width, height, pixels) };
}

test('capture PNG accepts gAMA and sRGB without changing decoded pixel bytes', () => {
  const source = image(); const gamma = Buffer.alloc(4); gamma.writeUInt32BE(45455);
  const capture = normalizeCaptureImage(addBeforeSrgb(source.png, pngChunk('gAMA', gamma)));
  const plain = normalizeCaptureImage(source.png);
  assert.deepEqual(capture.pixels, plain.pixels);
  assert.equal(capture.metadata.gamma, 0.45455);
  assert.equal(capture.metadata.iCCP, false);
});

test('capture PNG records iCCP and preserves encoded pixels without a color transform', () => {
  const source = image();
  const profile = Buffer.concat([Buffer.from('Any Valid Name\0\0'), deflateSync(Buffer.from('profile data'))]);
  const capture = normalizeCaptureImage(addBeforeSrgb(source.png, pngChunk('iCCP', profile)));
  assert.equal(capture.metadata.iCCP, true);
  assert.equal(capture.metadata.gamma, null);
  assert.deepEqual(capture.pixels, source.pixels);
});

test('capture PNG rejects non-default EXIF orientation with a specific reason', () => {
  const exif = Buffer.alloc(26);
  exif.write('II', 0, 'ascii'); exif.writeUInt16LE(42, 2); exif.writeUInt32LE(8, 4);
  exif.writeUInt16LE(1, 8); exif.writeUInt16LE(0x0112, 10); exif.writeUInt16LE(3, 12);
  exif.writeUInt32LE(1, 14); exif.writeUInt16LE(6, 18); exif.writeUInt32LE(0, 22);
  assert.throws(() => normalizeCaptureImage(addBeforeSrgb(image().png, pngChunk('eXIf', exif))), error => {
    assert.equal(error.code, 'ALGORITHM_UNAVAILABLE');
    assert.equal(error.details.reason, 'PNG_EXIF_ORIENTATION_UNSUPPORTED');
    return true;
  });
});

test('capture PNG keeps truncation and bad CRC failures as DECODE_FAILED', () => {
  const source = image().png;
  assert.throws(() => normalizeCaptureImage(source.subarray(0, source.length - 5)), { code: 'DECODE_FAILED' });
  const badCrc = Buffer.from(source); badCrc[badCrc.length - 5] ^= 0xff;
  assert.throws(() => normalizeCaptureImage(badCrc), { code: 'DECODE_FAILED' });
});

test('reference PNG path remains strict for iCCP while capture path accepts it', () => {
  const source = image();
  const profile = Buffer.concat([Buffer.from('Test\0\0'), deflateSync(Buffer.from('icc'))]);
  const tagged = addBeforeSrgb(source.png, pngChunk('iCCP', profile));
  assert.throws(() => normalizeReferenceImage(tagged), error => error.code === 'ALGORITHM_UNAVAILABLE' && /iCCP/.test(error.message));
  assert.deepEqual(normalizeCaptureImage(tagged).pixels, source.pixels);
});

test('referenceDiff accepts raw RGBA from a rendered PNG containing gAMA', () => {
  const source = image(); const gamma = Buffer.alloc(4); gamma.writeUInt32BE(45455);
  const rendered = normalizeCaptureImage(addBeforeSrgb(source.png, pngChunk('gAMA', gamma)));
  const reference = normalizeReferenceImage(source.png);
  const diff = referenceDiff(reference, rendered, { expected: { minIoU: 0.9, tolerance: 0.1 } });
  assert.equal(diff.silhouetteIoU, 1);
  assert.equal(diff.judgment.verdict, 'pass');
});
