import assert from 'node:assert/strict';
import { setTimeout as delay } from 'node:timers/promises';
import test from 'node:test';
import { deflateSync } from 'node:zlib';
import { crc32, PNG_SIGNATURE } from '../../capture-p0.js';
import { validateFrame } from '../../core/p0.js';
import { encodePngRgba } from '../../vision-t3.js';
import { createAndroidVisual } from '../../targets/android/visual.js';

const context = { workspaceKey: 'workspace', sessionId: 'session', targetId: 'target', generation: 1 };
const dark = [0, 0, 0, 255];
const bright = [255, 255, 255, 255];

function rgbaCapture(width, height, pixels) {
  const png = encodePngRgba({ width, height, rgba: Uint8Array.from(pixels.flat()) });
  return { png, width, height, latencyMs: 11, capturedAt: Date.now() };
}

function pngChunk(type, data) {
  const chunk = Buffer.alloc(12 + data.length);
  chunk.writeUInt32BE(data.length);
  chunk.write(type, 4, 'ascii');
  data.copy(chunk, 8);
  chunk.writeUInt32BE(crc32(chunk.subarray(4, 8 + data.length)), 8 + data.length);
  return chunk;
}

function rgbCapture() {
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(2);
  ihdr.writeUInt32BE(1, 4);
  ihdr[8] = 8;
  ihdr[9] = 2;
  // Sub filter encodes [255,255,255], [0,0,0] as the first pixel and then the delta.
  const idat = deflateSync(Buffer.from([1, 255, 255, 255, 1, 1, 1]));
  return {
    png: Buffer.concat([PNG_SIGNATURE, pngChunk('IHDR', ihdr), pngChunk('IDAT', idat), pngChunk('IEND', Buffer.alloc(0))]),
    width: 2, height: 1, latencyMs: 7, capturedAt: new Date().toISOString(),
  };
}

function assertMetadataOnly(value) {
  if (!value || typeof value !== 'object') return;
  assert.equal(ArrayBuffer.isView(value), false);
  assert.equal(Object.hasOwn(value, 'png'), false);
  for (const child of Object.values(value)) assertMetadataOnly(child);
}

test('Android PNG evidence supports filtered RGB, scoped color search and thresholded comparisons', async (t) => {
  const visual = createAndroidVisual();
  t.after(() => visual.dispose());
  const capture = rgbCapture();
  const screenshot = await visual.execute('screenshot', {}, context, async () => capture);
  assert.equal(screenshot.latencyMs, 7);
  assert.equal(screenshot.sourceTimestamp, Date.parse(capture.capturedAt));
  assert.deepEqual(screenshot.png, capture.png);
  assert.equal(screenshot.png === capture.png, false);
  assert.deepEqual(validateFrame({ ...screenshot, encoded: { ...screenshot.encoded, bytes: screenshot.png } }).errors, []);

  screenshot.png.fill(0);
  screenshot.mapping.geometryVersion = 99;
  const frameId = screenshot.frameId;
  const query = { frameId, color: [255, 255, 255], tolerance: 0, minArea: 1 };
  const first = await visual.execute('vision.find', query, context);
  assert.deepEqual(first.candidates[0].region, { x: 0, y: 0, width: 1, height: 1 });
  assert.equal(first.frame.mapping.geometryVersion, 1);
  const empty = await visual.execute('vision.find', { ...query, region: { x: 1, y: 0, width: 1, height: 1 } }, context);
  assert.equal(empty.totalCandidates, 0);
  assert.equal(empty.metrics.pixelComparisons, 1);
  assertMetadataOnly(first);

  const after = await visual.execute('screenshot', {}, context, async () => rgbaCapture(2, 1, [bright, bright]));
  const args = { beforeFrameId: frameId, afterFrameId: after.frameId, threshold: 0, warnRatio: 0.1, failRatio: 0.4 };
  const result = await visual.execute('vision.compare', args, context);
  assert.equal(result.verdict, 'FAIL');
  assert.equal(result.metrics.diffRatio, 0.5);
  assertMetadataOnly(result);
  const tolerated = await visual.execute('vision.compare', { ...args, threshold: 1 }, context);
  assert.equal(tolerated.verdict, 'PASS');
  assert.equal(tolerated.metrics.diffPixels, 0);

  const other = await visual.execute('screenshot', {}, { ...context, targetId: 'other' }, async () => capture);
  await assert.rejects(visual.execute('vision.compare', { ...args, afterFrameId: other.frameId }, context), { code: 'GENERATION_MISMATCH' });
  await assert.rejects(visual.execute('vision.find', query, { ...context, generation: 2 }), { code: 'GENERATION_MISMATCH' });
  await assert.rejects(visual.execute('vision.find', query, { ...context, sessionId: 'stranger' }), { code: 'EVIDENCE_INCOMPLETE' });
  await assert.rejects(visual.execute('vision.find', query, { ...context, workspaceKey: 'stranger' }), { code: 'EVIDENCE_INCOMPLETE' });

  const resized = await visual.execute('screenshot', {}, context, async () => rgbaCapture(1, 1, [dark]));
  await assert.rejects(visual.execute('vision.compare', { ...args, afterFrameId: resized.frameId }, context), { code: 'GENERATION_MISMATCH' });
  const reoriented = await visual.execute('screenshot', {}, context, async () => ({ ...capture, geometryVersion: 2 }));
  await assert.rejects(visual.execute('vision.compare', { ...args, afterFrameId: reoriented.frameId }, context), { code: 'GENERATION_MISMATCH' });
  visual.drop(context.targetId, context.generation);
  await assert.rejects(visual.execute('vision.find', query, context), { code: 'EVIDENCE_INCOMPLETE' });
});

test('Android screenshot rejects malformed PNGs and target drop aborts an in-flight capture', async (t) => {
  const visual = createAndroidVisual();
  t.after(() => visual.dispose());
  const corrupt = rgbCapture();
  corrupt.png[corrupt.png.length - 1] ^= 1;
  await assert.rejects(visual.execute('screenshot', {}, context, async () => corrupt), { code: 'EVIDENCE_INCOMPLETE' });
  await assert.rejects(visual.execute('screenshot', {}, context, async () => ({ ...rgbCapture(), width: 1 })), { code: 'EVIDENCE_INCOMPLETE' });

  let release;
  let captureSignal;
  const inFlight = visual.execute('screenshot', {}, context, (signal) => {
    captureSignal = signal;
    return new Promise((resolve) => { release = resolve; });
  });
  visual.drop(context.targetId, context.generation);
  assert.equal(captureSignal.aborted, true);
  release(rgbCapture());
  await assert.rejects(inFlight, { code: 'TARGET_GONE' });
});

async function awaitStopped(visual, id) {
  for (let attempt = 0; attempt < 100; attempt += 1) {
    const result = await visual.execute('motion.status', { motionSessionId: id }, context);
    if (result.state === 'stopped') return result;
    await delay(25);
  }
  assert.fail('Motion sampling did not stop');
}

test('Android motion gaps break adjacent comparisons and stable observations are inconclusive', async (t) => {
  const visual = createAndroidVisual();
  t.after(() => visual.dispose());
  let calls = 0;
  const capture = async () => {
    calls += 1;
    if (calls === 2) throw new Error('fixture omitted one frame');
    return rgbCapture();
  };
  const started = await visual.execute('motion.start', { maxFrames: 5, durationMs: 2000, sampleIntervalMs: 100 }, context, capture);
  const motionSessionId = started.motionSessionId;
  await assert.rejects(visual.execute('motion.start', {}, context, capture), { code: 'BUSY' });
  const stopped = await awaitStopped(visual, motionSessionId);
  assert.equal(stopped.stopReason, 'max-frames');
  assert.equal(stopped.frames.length, 5);
  assert.equal(stopped.integrity.dropped >= 1, true);
  assert.ok(stopped.gaps.some(({ reason }) => reason === 'capture-failed'));
  assert.equal(stopped.sampling.measured.source, 'received-mono');
  assert.equal(stopped.sampling.measured.intervals.count, 4);
  assert.ok(Number.isFinite(stopped.sampling.measured.effectiveFps));
  assertMetadataOnly(stopped);

  const analysis = await visual.execute('motion.analyze', { motionSessionId, freezeMs: 350 }, context);
  assert.equal(analysis.verdict, 'INCONCLUSIVE');
  assert.ok(analysis.pairs.some(({ kind }) => kind === 'GAP'));
  assert.ok(analysis.pairs.some(({ diffRatio }) => diffRatio === 0));
  assert.equal(analysis.stableRuns.length, 0);
  const coarse = await visual.execute('motion.analyze', { motionSessionId, freezeMs: 50 }, context);
  assert.equal(coarse.verdict, 'INCONCLUSIVE');
  assert.equal(coarse.sampling.measured.sufficient, false);
  assert.equal(coarse.stableRuns.length, 0);
  assertMetadataOnly(analysis);

  await assert.rejects(visual.execute('motion.status', { motionSessionId }, { ...context, generation: 2 }), { code: 'GENERATION_MISMATCH' });
  await assert.rejects(visual.execute('motion.status', { motionSessionId }, { ...context, sessionId: 'stranger' }), { code: 'EVIDENCE_INCOMPLETE' });
});

test('Android motion caps bytes and cancels pending capture on caller abort', async (t) => {
  const visual = createAndroidVisual();
  t.after(() => visual.dispose());
  await visual.execute('motion.start', { maxBytes: 1 }, context, async () => rgbCapture());
  const capped = await awaitStopped(visual);
  assert.equal(capped.stopReason, 'max-bytes');
  assert.equal(capped.frames.length, 0);
  assert.equal(capped.gaps[0].reason, 'byte-limit');

  const controller = new AbortController();
  let captureSignal;
  let entered;
  const captureStarted = new Promise((resolve) => { entered = resolve; });
  const holding = await visual.execute('motion.start', {}, { ...context, signal: controller.signal }, (signal) => {
    captureSignal = signal;
    entered();
    return new Promise((resolve) => signal.addEventListener('abort', () => resolve(rgbCapture()), { once: true }));
  });
  const waitTimeout = new AbortController();
  try {
    await Promise.race([captureStarted, delay(1000, undefined, { signal: waitTimeout.signal })]);
  } finally {
    waitTimeout.abort();
  }
  assert.ok(captureSignal);
  controller.abort();
  assert.equal(captureSignal.aborted, true);
  const stopped = await visual.execute('motion.stop', { motionSessionId: holding.motionSessionId }, context);
  assert.equal(stopped.stopReason, 'aborted');
  assert.equal(stopped.frames.length, 0);
  assert.equal(stopped.gaps[0].reason, 'capture-cancelled');
  visual.dispose();
  await assert.rejects(visual.execute('motion.status', {}, context), { code: 'CAPABILITY_UNAVAILABLE' });
});

test('Android motion duration aborts its capture and accounts for unobserved slots', async (t) => {
  const visual = createAndroidVisual();
  t.after(() => visual.dispose());
  let firstSignal;
  await visual.execute('motion.start', { durationMs: 300, sampleIntervalMs: 100 }, context, (signal) => {
    firstSignal ??= signal;
    return new Promise((resolve) => signal.addEventListener('abort', () => resolve(rgbCapture()), { once: true }));
  });
  const result = await awaitStopped(visual);
  assert.equal(result.stopReason, 'duration');
  assert.equal(firstSignal.aborted, true);
  assert.equal(result.frames.length, 0);
  assert.equal(result.integrity.dropped, 3);
});

test('Android frame retention reports or rejects evicted evidence', async (t) => {
  const visual = createAndroidVisual();
  t.after(() => visual.dispose());
  const capture = async () => rgbCapture();
  await visual.execute('motion.start', { maxFrames: 1 }, context, capture);
  const motion = await awaitStopped(visual);
  const [sample] = motion.frames;
  for (let index = 0; index < 192; index += 1) {
    await visual.execute('screenshot', {}, context, capture);
  }
  const after = await visual.execute('motion.status', { motionSessionId: motion.motionSessionId }, context);
  assert.equal(after.frames[0].available, false);
  assert.equal(after.integrity.evicted, 1);
  assert.equal(after.gaps[0].reason, 'frame-evicted');
  await assert.rejects(visual.execute('vision.find', { frameId: sample.frameId, color: [0, 0, 0] }, context), { code: 'EVIDENCE_INCOMPLETE' });
});
