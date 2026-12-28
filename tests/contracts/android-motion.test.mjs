import assert from 'node:assert/strict';
import { setTimeout as delay } from 'node:timers/promises';
import test from 'node:test';
import { encodePngRgba, decodePngToRgbaAsync } from '../../vision-t3.js';
import { createAndroidVisual } from '../../targets/android/visual.js';

const ctx = { workspaceKey: 'workspace', sessionId: 'session', actorSessionId: 'agent', targetId: 'tab', generation: 1 };
const region = { x: 1, y: 0, width: 1, height: 2 };
function capture(right = 255) {
  const row = [0, 0, 0, 255, right, right, right, 255];
  return { width: 2, height: 2, png: encodePngRgba({ width: 2, height: 2, rgba: Uint8Array.from([...row, ...row]) }) };
}

async function sample(t, provider, maxFrames) {
  const visual = createAndroidVisual();
  t.after(() => visual.dispose());
  const events = [];
  const { motionSessionId } = await visual.execute('motion.start', { durationMs: 4500, sampleIntervalMs: 200, maxFrames },
    ctx, provider, { emit: (kind, data) => events.push({ kind, data }) });
  const run = (action, args = {}, context = ctx) => visual.execute(`motion.${action}`, { motionSessionId, ...args }, context);
  for (let i = 0; i < 200; i++) {
    const status = await run('status');
    if (status.state === 'stopped') return { ...status, events, run };
    await delay(30);
  }
  assert.fail('sampling did not stop');
}

test('Android motion history restricts frames to a session and returns original or cropped PNG', async t => {
  const { run, frames, events } = await sample(t, () => capture(), 2);
  assert.deepEqual(events.map(e => e.data.frameId), frames.map(f => f.frameId));
  const { frameId, seq, receivedMonoMs } = frames[0];
  assert.deepEqual((await run('observe', { frameId, includeImage: true })).png, capture().png);
  const cropped = await run('observe', { seq, region });
  assert.equal(cropped.frames.length, 1);
  assert.deepEqual([...((await decodePngToRgbaAsync(cropped.png)).rgba)], Array(8).fill(255));
  assert.equal((await run('observe', { window: { fromMs: 0, toMs: Math.ceil(receivedMonoMs) } })).matched, 1);
  await assert.rejects(run('observe', { includeImage: true }), { code: 'INVALID_ARGUMENT' });
  await assert.rejects(run('observe', { seq, frameId: frames[1].frameId, region }), { code: 'EVIDENCE_INCOMPLETE' });
  await assert.rejects(run('observe', { seq }, { ...ctx, generation: 2 }), { code: 'GENERATION_MISMATCH' });
  await assert.rejects(run('observe', { seq }, { ...ctx, sessionId: 'other' }), { code: 'EVIDENCE_INCOMPLETE' });
  await assert.rejects(run('observe', { seq }, { ...ctx, actorSessionId: 'other' }), { code: 'EVIDENCE_INCOMPLETE' });
});

test('Android forwards seven assertion types to shared engine, keeps missing evidence inconclusive', async t => {
  let index = 0;
  const { run } = await sample(t, () => capture(index++ === 1 ? 0 : 255), 4);
  const assertions = [
    { type: 'frame-diff', region, thresholds: { pixelThreshold: 0 } }, { type: 'region-change' }, { type: 'flicker' },
    { type: 'jank', expectedIntervalMs: 200 }, { type: 'transition' },
    { type: 'trajectory', query: { method: 'color', color: [0, 0, 0], minArea: 1 } },
    { type: 'freeze', expectation: { motionExpected: true, sourceEventId: 'unknown', referenceEventIds: ['missing'] } },
  ].map((item, i) => ({ id: `a${i}`, ...item }));
  const report = await run('analyze', { assertions });
  assert.deepEqual(report.results.map(r => r.type), assertions.map(a => a.type));
  assert.equal(report.results.at(-1).verdict, 'INCONCLUSIVE');
  assert.equal(report.results[0].sampleCount, 4);
  assert.notEqual(report.results[0].verdict, 'BLOCKED');
  assert.ok(!report.results[0].reasons.includes('mapping-incompatible'));
  assert.ok(report.limitations.includes('no-device-frame-timing'));
  await assert.rejects(run('analyze', { assertions, region }), { code: 'INVALID_ARGUMENT' });
  await assert.rejects(run('analyze', { assertions: [assertions[0], assertions[0]] }), { code: 'INVALID_ARGUMENT' });
});

test('Android freeze requires disjoint, continuously advancing reference pixels', async t => {
  let i = 0;
  const { run, frames } = await sample(t, () => capture(i++ % 2 ? 255 : 0), 5);
  const assertion = { id: 'freeze', type: 'freeze', region: { ...region, x: 0 },
    expectation: { motionExpected: true, sourceEventId: frames[0].frameId, referenceEventIds: [frames.at(-1).frameId] } };
  const assertions = [assertion];
  const result = await run('analyze', { assertions, referenceRegion: region });
  assert.equal(result.reference.verified, true);
  assert.equal(result.results[0].verdict, 'FAIL');
  assert.equal((await run('analyze', { assertions })).verdict, 'INCONCLUSIVE');
  await assert.rejects(run('analyze', { assertions, referenceRegion: assertion.region }), { code: 'INVALID_ARGUMENT' });
  const still = await run('analyze', { assertions: [{ ...assertion, region }], referenceRegion: assertion.region });
  assert.equal(still.reference.verified, false);
  assert.equal(still.verdict, 'INCONCLUSIVE');
});

test('Android motion does not assert across mapping changes', async t => {
  let geometryVersion = 0;
  const { run } = await sample(t, () => ({ ...capture(), geometryVersion: ++geometryVersion }), 2);
  const report = await run('analyze', { assertions: [{ id: 'change', type: 'frame-diff' }] });
  assert.equal(report.verdict, 'INCONCLUSIVE');
  assert.ok(report.reasons.includes('geometry-changed'));
});
