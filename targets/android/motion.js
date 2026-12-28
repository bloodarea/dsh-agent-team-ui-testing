import { createHash } from 'node:crypto';
import { AdapterError } from '../../core/errors.js';
import { MOTION_ASSERTION_SCHEMA, runMotionAssertionsAsync, validateMotionAssertions } from '../../dynamic-t4.js';
import { cropImageAsync, encodePngRgbaAsync } from '../../vision-t3.js';

export function tools(h) {
  const { object, array, string, integer, number, enumeration, page, host, read, target, motionSessionId, frameId, region, ratio, boolean } = h;
  const window = object({ fromMs: integer(0, 30000), toMs: integer(0, 30000) }, ['fromMs', 'toMs']);
  const fields = {
    id: string(64), region, masks: array(region, 0, 64),
    expectedIntervalMs: { type: 'number', exclusiveMinimum: 0 },
    query: object({ method: enumeration('color'), color: array(integer(0, 255), 3, 3), tolerance: integer(0, 255),
      minArea: integer(1, 16000000), maxResults: integer(1, 20) }, ['method', 'color']),
    expectation: object({ motionExpected: { type: 'boolean', const: true }, sourceEventId: string(128),
      referenceEventIds: array(string(128), 1, 16) }, ['motionExpected', 'sourceEventId', 'referenceEventIds']),
  };
  const oneOf = Object.entries(MOTION_ASSERTION_SCHEMA.byType).map(([type, spec]) => {
    const thresholds = object(Object.fromEntries(Object.entries(spec.thresholds.fields).map(([key, f]) =>
      [key, (f.integer ? integer : number)(f.min, f.max)])));
    const properties = { ...fields, thresholds, type: enumeration(type) };
    return object(Object.fromEntries(spec.allowed.map(key => [key, properties[key]])), [...spec.required]);
  });
  const base = { ...target, motionSessionId, window, region };
  return {
    android_motion_session: ['启动、停止或查询当前目标的有界动态采帧。', {
      start: page('motion.start', { ...target, durationMs: integer(100, 30000), sampleIntervalMs: integer(100, 5000),
        maxFrames: integer(1, 120), maxBytes: integer(1, 33554432) }),
      stop: host('motion.stop', { ...target, motionSessionId }), status: read('motion.status', { ...target, motionSessionId }),
    }],
    android_motion_observe: ['按帧 ID、序号或相对时间窗查询历史帧和缺口。includeImage 或 region 需唯一匹配，返回原始 PNG 或像素裁剪。',
      read('motion.observe', { ...base, frameId, seq: integer(1, 300), includeImage: boolean })],
    android_motion_analyze: ['按相对时间窗分析变化与稳定区间。可指定 assertions 使用七类断言，区域和阈值写入每个断言。jank 仅指截图采样节奏。',
      read('motion.analyze', { ...base, threshold: ratio, freezeMs: integer(1, 30000),
        referenceRegion: { ...region, description: '冻结参考区域，与目标区域不相交。expectation 中 sourceEventId 填窗口首帧 ID，referenceEventIds 填仅含末帧 ID 的数组。' },
        assertions: array({ oneOf }, 1, MOTION_ASSERTION_SCHEMA.maxAssertions) })],
  };
}

function invalid(message) { throw new AdapterError('INVALID_ARGUMENT', message); }

export async function observeMotion(snapshot, selected, args, { decode, imageRegion, frames, signal }) {
  const matches = selected.filter(frame => (args.seq === undefined || args.seq === frame.seq)
    && (args.frameId === undefined || args.frameId === frame.frameId));
  const result = { ...snapshot, frames: matches, matched: matches.length, window: args.window ?? null };
  if (!args.includeImage && args.region === undefined) return result;
  if (matches.length > 1) invalid('Select one frame with frameId, seq or a narrower window');
  const sample = matches[0];
  const source = frames.get(sample?.frameId)?.frame;
  if (!source) throw new AdapterError('EVIDENCE_INCOMPLETE', 'The selected Android frame is missing or evicted');
  const region = imageRegion(args.region, sample.width, sample.height);
  let png = Buffer.from(source.encoded.bytes);
  if (args.region) {
    const image = await decode(png, signal);
    const cropped = await cropImageAsync(image, region, { signal });
    png = Buffer.from(await encodePngRgbaAsync(cropped, { signal }));
  }
  signal.throwIfAborted();
  return { ...result, frameId: sample.frameId, region, width: region.width, height: region.height,
    product: args.region ? 'crop' : 'original', sha256: createHash('sha256').update(png).digest('hex'), png };
}

async function freezeEvidence(args, samples, imageRegion, motionDifference, signal) {
  if (!args.referenceRegion || samples.length < 3) return [];
  const first = samples[0];
  const last = samples.at(-1);
  const { width, height } = first.image;
  const ref = imageRegion(args.referenceRegion, width, height);
  for (const assertion of args.assertions.filter(a => a.type === 'freeze')) {
    const target = imageRegion(assertion.region, width, height);
    if (target.x < ref.x + ref.width && ref.x < target.x + target.width
      && target.y < ref.y + ref.height && ref.y < target.y + target.height) invalid('Freeze target and reference regions must be disjoint');
    const { sourceEventId, referenceEventIds } = assertion.expectation;
    if (sourceEventId !== first.frameId || referenceEventIds.length !== 1 || referenceEventIds[0] !== last.frameId) return [];
  }
  // Require sustained advancement, not a single input or a timestamp change.
  for (let i = 1; i < samples.length; i++) {
    const changed = await motionDifference(samples[i - 1].image, samples[i].image, ref, 0.1, signal);
    if (changed < 0.01 * ref.width * ref.height) return [];
  }
  return [first, last].map(({ frameId }, i) => ({ eventId: frameId, domain: 'marker',
    kind: i ? 'reference-region-advanced' : 'sample-start',
    provenance: { producer: 'android.screencap', sourceKind: 'adapter', trust: 'host-observed', evidenceIds: [frameId] } }));
}

export async function assertMotion(snapshot, selected, args, { decode, frames, signal, measured, imageRegion, motionDifference }) {
  if (args.region !== undefined || args.threshold !== undefined || args.freezeMs !== undefined) {
    invalid('Use per-assertion region and thresholds with assertions');
  }
  try { validateMotionAssertions(args.assertions); } catch (err) { invalid(err.message); }
  if (args.referenceRegion && !args.assertions.some(a => a.type === 'freeze')) invalid('referenceRegion requires a freeze assertion');
  const base = { motionSessionId: snapshot.motionSessionId, targetId: snapshot.targetId, generation: snapshot.generation,
    window: args.window ?? null, source: snapshot.source, frameCount: selected.length, gaps: snapshot.gaps,
    sampling: { ...snapshot.sampling, measured }, integrity: snapshot.integrity,
    limitations: ['samples-only', 'no-device-frame-timing', 'jank-measures-screenshot-receipt'] };
  const reasons = [];
  if (!selected.length) reasons.push('no-frames');
  if (selected.some(f => !f.available)) reasons.push('frame-evicted');
  if (selected.some((f, i) => i && f.seq !== selected[i - 1].seq + 1)) reasons.push('missing-intermediate-sample');
  if (selected.some(f => f.width !== selected[0].width || f.height !== selected[0].height
    || f.mapping.geometryVersion !== selected[0].mapping.geometryVersion)) reasons.push('geometry-changed');
  // The shared engine retains all decoded frames during the run. Bound live RGBA to 96 MiB.
  const needPixels = args.assertions.some(a => a.type !== 'jank');
  if (needPixels && selected.reduce((n, f) => n + f.width * f.height, 0) > 24 * 1024 * 1024) reasons.push('pixel-work-limit');
  if (reasons.length) return { ...base, ok: false, verdict: 'INCONCLUSIVE', reasons, results: [] };
  const retained = selected.map(f => frames.get(f.frameId).frame);
  const samples = [];
  // Android frame dimensions and geometryVersion were checked above. The Web
  // engine's optional CSS mapping has no meaning for physical pixel captures.
  for (const [i, { frameId, seq, receivedMonoMs }] of selected.entries()) {
    signal.throwIfAborted();
    const sample = { frameId, seq, receivedMonoMs, timelineMs: receivedMonoMs, encoding: 'png' };
    if (needPixels) {
      const { width, height, rgba } = await decode(retained[i].encoded.bytes, signal);
      sample.image = { width, height, rgba };
    }
    samples.push(sample);
  }
  const { incomplete, dropped, evicted, total } = snapshot.integrity;
  const integrity = { complete: !incomplete, dropped, evicted, captured: total, retained: total - evicted,
    gaps: snapshot.gaps, truncated: false, ackFailures: 0 };
  const events = await freezeEvidence(args, samples, imageRegion, motionDifference, signal);
  if (args.referenceRegion) base.reference = { region: args.referenceRegion, verified: events.length > 0,
    eventIds: events.map(event => event.eventId), pixelThreshold: 0.1, minChangedRatio: 0.01 };
  let report;
  try {
    report = await runMotionAssertionsAsync({ frames: samples, assertions: args.assertions, events, integrity, signal });
  } catch (err) {
    signal.throwIfAborted();
    if (err.code === 'INVALID_ARGUMENT') invalid(err.message);
    throw err;
  }
  signal.throwIfAborted();
  for (const item of report.results) {
    if (item.ok && item.metrics.sampling?.sufficient === false) {
      report.summary[item.verdict.toLowerCase()]--;
      report.summary.inconclusive++;
      Object.assign(item, { verdict: 'INCONCLUSIVE', status: 'inconclusive', ok: false });
      item.reasons.push('insufficient-sampling');
      if (report.ok) Object.assign(report, { ok: false, verdict: 'INCONCLUSIVE', exitCode: 2 });
    }
  }
  if (incomplete) reasons.push('incomplete-session');
  if (snapshot.state === 'running') reasons.push('sampling-in-progress');
  if (reasons.length) return { ...base, verdict: 'INCONCLUSIVE', ok: false, reasons, observations: report.results };
  return { ...report, ...base };
}
