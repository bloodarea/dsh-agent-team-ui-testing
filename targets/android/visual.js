import { createHash, randomUUID } from 'node:crypto';
import { performance } from 'node:perf_hooks';
import { setImmediate } from 'node:timers/promises';
import { AdapterError } from '../../core/errors.js';
import { assertCompatibleMapping, createTransform } from '../../core/geometry.js';
import { createFrame } from '../../core/p0.js';
import { computeFrameSampling } from '../../dynamic-t4.js';
import {
  decodePngToRgbaAsync, diffImagesAsync, findInImageAsync, ratioVerdict,
  validateDiffOptions, validatePixelRect, validateQuery, validateThresholds,
} from '../../vision-t3.js';

const MI_B = 1024 * 1024;
const SOURCE = 'android.screencap';
const LIMITS = Object.freeze({
  frameBytes: 8 * MI_B,
  framePixels: 4 * MI_B,
  storeBytes: 64 * MI_B,
  storeFrames: 192,
  captureInFlight: 4,
  activeSessions: 4,
  storedSessions: 16,
  motionPixelWork: 64 * MI_B,
  retentionMs: 10 * 60 * 1000,
});

function error(code, message, details) {
  return new AdapterError(code, message, { details });
}

function integer(value, field, minimum, maximum, fallback) {
  if (value === undefined) return fallback;
  if (!Number.isSafeInteger(value) || value < minimum || value > maximum) {
    throw error('INVALID_ARGUMENT', `${field} must be an integer between ${minimum} and ${maximum}`, { field });
  }
  return value;
}

function isId(value) {
  return typeof value === 'string' && value.length > 0;
}

function contextIdentity(context) {
  const { workspaceKey, sessionId, targetId, generation, configRevision } = context;
  if (![workspaceKey, sessionId, targetId].every(isId) || !Number.isSafeInteger(generation) || generation < 1) {
    throw error('TARGET_NOT_BOUND', 'Android capture requires a workspace, session, target and generation');
  }
  return {
    workspaceKey, sessionId, targetId, generation,
    configRevision: Number.isSafeInteger(configRevision) ? configRevision : 0,
  };
}

function sameOwner(left, right) {
  return left.workspaceKey === right.workspaceKey && left.sessionId === right.sessionId;
}

function sameTarget(left, right) {
  return left.targetId === right.targetId && left.generation === right.generation;
}

function readScoped(store, id, scope, kind) {
  if (!isId(id)) throw error('INVALID_ARGUMENT', `${kind} ID is required`);
  const entry = store.get(id);
  if (!entry || !sameOwner(entry.scope, scope)) {
    throw error('EVIDENCE_INCOMPLETE', `Android ${kind} is unavailable`, { reason: 'unknown-or-expired' });
  }
  if (!sameTarget(entry.scope, scope)) {
    throw error('GENERATION_MISMATCH', `Android ${kind} belongs to a different target or generation`);
  }
  return entry;
}

function validate(action, operation) {
  try {
    return operation();
  } catch (cause) {
    throw error('INVALID_ARGUMENT', cause.message, { action });
  }
}

function imageRegion(region, width, height) {
  if (region === undefined) return { x: 0, y: 0, width, height };
  const rect = validate('region', () => validatePixelRect(region));
  if (rect.x + rect.width > width || rect.y + rect.height > height) {
    throw error('INVALID_ARGUMENT', 'region must be within the frame');
  }
  return rect;
}

function captureMetadata(frame) {
  const { encoded, rgba, evidence } = frame;
  return structuredClone({
    ...frame,
    encoded: { format: encoded.format, byteLength: encoded.byteLength, sha256: encoded.sha256 },
    width: rgba.width, height: rgba.height, bytes: encoded.byteLength, sha256: encoded.sha256,
    source: evidence.source, capturedAt: evidence.capturedAt,
  });
}

function differenceGeometry(left, right) {
  return left.width !== right.width || left.height !== right.height
    || left.mapping.geometryVersion !== right.mapping.geometryVersion;
}

function sourceTime(value) {
  const epoch = typeof value === 'string' ? Date.parse(value) : value;
  return Number.isFinite(epoch) ? epoch : null;
}

async function decode(bytes, signal) {
  const image = await runVision(() => decodePngToRgbaAsync(bytes, { signal }), signal);
  signal?.throwIfAborted();
  if (!image.ok) {
    throw error('EVIDENCE_INCOMPLETE', image.message, { reason: image.code });
  }
  return image;
}

async function runVision(operation, signal) {
  try {
    return await operation();
  } catch (cause) {
    signal?.throwIfAborted();
    if (cause?.code === 'VISION_TIMEOUT') throw error('OPERATION_TIMEOUT', cause.message);
    if (cause?.code === 'VISION_LIMIT_EXCEEDED') throw error('OUTPUT_LIMIT', cause.message);
    throw cause;
  }
}

// Max absolute RGBA channel delta. The static YIQ comparator also produces an
// annotated PNG, which a potentially long metadata-only motion run does not need.
async function motionDifference(before, after, region, threshold, signal) {
  let changed = 0;
  for (let y = 0; y < region.height; y += 1) {
    if (y % 64 === 0) {
      signal?.throwIfAborted();
      await setImmediate();
    }
    const start = ((y + region.y) * before.width + region.x) * 4;
    const end = start + region.width * 4;
    for (let offset = start; offset < end; offset += 4) {
      const delta = Math.max(
        Math.abs(before.rgba[offset] - after.rgba[offset]),
        Math.abs(before.rgba[offset + 1] - after.rgba[offset + 1]),
        Math.abs(before.rgba[offset + 2] - after.rgba[offset + 2]),
        Math.abs(before.rgba[offset + 3] - after.rgba[offset + 3]),
      );
      if (delta > threshold * 255) changed += 1;
    }
  }
  return changed;
}

function motionConfig(args) {
  return {
    durationMs: integer(args.durationMs, 'durationMs', 100, 30000, 3000),
    sampleIntervalMs: integer(args.sampleIntervalMs, 'sampleIntervalMs', 100, 5000, 250),
    maxFrames: integer(args.maxFrames, 'maxFrames', 1, 120, 24),
    maxBytes: integer(args.maxBytes, 'maxBytes', 1, 32 * MI_B, 16 * MI_B),
  };
}

function recordGap(session, fromSeq, toSeq, reason) {
  session.gaps.push({ kind: 'GAP', fromSeq, toSeq, reason });
}

function sampleTimes(samples) {
  // The shared estimator expects device sourceTimestamp in seconds when
  // present. Android's capture callback supplies a host epoch timestamp.
  return samples.map(({ seq, receivedMonoMs }) => ({ seq, receivedMonoMs }));
}

function motionSnapshot(session, frames) {
  const samples = session.samples.map((sample) => ({ ...structuredClone(sample), available: frames.has(sample.frameId) }));
  const gaps = session.gaps.map((gap) => ({ ...gap }));
  for (const sample of samples) {
    if (!sample.available) gaps.push({ kind: 'GAP', fromSeq: sample.seq, toSeq: sample.seq, reason: 'frame-evicted' });
  }
  gaps.sort((a, b) => a.fromSeq - b.fromSeq);
  const evicted = samples.filter((sample) => !sample.available).length;
  const dropped = session.gaps.reduce((total, gap) => total + gap.toSeq - gap.fromSeq + 1, 0);
  const integrity = {
    total: samples.length, complete: samples.length - evicted, evicted, dropped,
    incomplete: evicted + dropped, state: evicted + dropped > 0 ? 'incomplete' : 'complete',
  };
  return {
    motionSessionId: session.id,
    targetId: session.scope.targetId, generation: session.scope.generation,
    state: session.finishedAt === null ? 'running' : 'stopped',
    startedAt: session.startedAt, stoppedAt: session.finishedAt, stopReason: session.stopReason,
    source: SOURCE, bytes: session.bytes, frames: samples, gaps, integrity,
    sampling: {
      mechanism: 'screenshot-loop', clock: 'host-monotonic-receipt',
      requested: { ...session.config }, measured: computeFrameSampling(sampleTimes(samples)),
    },
  };
}

function haltMotion(session, reason) {
  if (session.finishedAt !== null) return;
  if (session.inFlightSeq !== null) {
    recordGap(session, session.inFlightSeq, session.inFlightSeq, 'capture-cancelled');
    session.inFlightSeq = null;
  }
  session.finishedAt = Date.now();
  session.stopReason = reason;
  clearTimeout(session.timer);
  clearTimeout(session.deadline);
  session.detach();
  session.controller.abort(error('CAPABILITY_UNAVAILABLE', 'Android motion sampling stopped', { reason }));
}

export function createAndroidVisual() {
  const frames = new Map();
  const sessions = new Map();
  const captures = new Set();
  let frameBytes = 0;
  let analysis = null;
  let disposed = false;

  function removeFrame(id) {
    frameBytes -= frames.get(id).frame.encoded.byteLength;
    frames.delete(id);
  }

  function prune() {
    const expiry = Date.now() - LIMITS.retentionMs;
    for (const [id, entry] of frames) {
      if (entry.frame.receivedAt <= expiry) removeFrame(id);
    }
    for (const [id, session] of sessions) {
      if (session.finishedAt !== null && session.finishedAt <= expiry) sessions.delete(id);
    }
  }

  function storeFrame(scope, frame) {
    const bytes = frame.encoded.byteLength;
    while (frames.size >= LIMITS.storeFrames || frameBytes + bytes > LIMITS.storeBytes) {
      removeFrame(frames.keys().next().value);
    }
    frames.set(frame.frameId, { scope, frame });
    frameBytes += bytes;
  }

  async function takeCapture(scope, sourceSignal, capture, operation, consume) {
    if (typeof capture !== 'function') throw error('CAPABILITY_UNAVAILABLE', 'Android screenshot source is unavailable');
    if (captures.size >= LIMITS.captureInFlight) throw error('BUSY', 'Android screenshot capture limit reached');
    const ticket = { scope, controller: new AbortController() };
    const signal = sourceSignal ? AbortSignal.any([sourceSignal, ticket.controller.signal]) : ticket.controller.signal;
    signal.throwIfAborted();
    captures.add(ticket);
    try {
      const beginMonoMs = performance.now();
      const result = await capture(signal);
      const endMonoMs = performance.now();
      const receivedAt = Date.now();
      signal.throwIfAborted();
      if (!Buffer.isBuffer(result?.png)) throw error('EVIDENCE_INCOMPLETE', 'Android screenshot PNG is missing');
      if (result.png.length > LIMITS.frameBytes) throw error('OUTPUT_LIMIT', 'Android screenshot exceeds the PNG byte limit');
      if (result.png.length < 33) throw error('EVIDENCE_INCOMPLETE', 'Android screenshot PNG is truncated');
      if (result.png.readUInt32BE(16) * result.png.readUInt32BE(20) > LIMITS.framePixels) {
        throw error('OUTPUT_LIMIT', 'Android screenshot exceeds the pixel limit');
      }
      const bytes = Buffer.from(result.png);
      const image = await decode(bytes, signal);
      signal.throwIfAborted();
      if (image.width !== result.width || image.height !== result.height) {
        throw error('EVIDENCE_INCOMPLETE', 'Android screenshot dimensions differ from the PNG');
      }
      const sha256 = createHash('sha256').update(bytes).digest('hex');
      const sourceTimestamp = sourceTime(result.capturedAt);
      const frame = createFrame({
        frameId: `android-frame-${randomUUID()}`, sessionId: scope.sessionId, targetId: scope.targetId,
        generation: scope.generation, sourceTimestamp, receivedAt,
        encoded: { format: 'png', bytes, byteLength: bytes.length, sha256 },
        rgba: { width: image.width, height: image.height, sha256: null },
        mapping: createTransform({
          from: 'image-px', to: 'image-px',
          geometryVersion: Number.isSafeInteger(result.geometryVersion) && result.geometryVersion >= 0
            ? result.geometryVersion : 1,
        }),
        integrity: { state: 'complete', dropped: 0, evicted: 0, incomplete: 0, reason: null },
        evidence: {
          version: 1, scope: scope.workspaceKey, session: scope.sessionId, target: scope.targetId,
          generation: scope.generation, configRevision: scope.configRevision, operation, source: SOURCE,
          capturedAt: sourceTimestamp ?? receivedAt,
        },
      });
      const latencyMs = Number.isFinite(result.latencyMs) && result.latencyMs >= 0
        ? result.latencyMs : endMonoMs - beginMonoMs;
      return consume({ frame, beginMonoMs, endMonoMs, latencyMs });
    } finally {
      captures.delete(ticket);
    }
  }

  function startMotion(scope, args, signal, capture) {
    const config = motionConfig(args);
    if (typeof capture !== 'function') throw error('CAPABILITY_UNAVAILABLE', 'Android screenshot source is unavailable');
    const active = [...sessions.values()].filter((session) => session.finishedAt === null);
    if (active.length >= LIMITS.activeSessions || active.some((session) => sameTarget(session.scope, scope))) {
      throw error('BUSY', 'Android motion sampling is at capacity or active for this target');
    }
    while (sessions.size >= LIMITS.storedSessions) {
      const finished = [...sessions.values()].find((session) => session.finishedAt !== null);
      sessions.delete(finished.id);
    }
    const session = {
      id: `android-motion-${randomUUID()}`, scope, config,
      startedAt: Date.now(), beginMs: performance.now(), finishedAt: null, stopReason: null,
      controller: new AbortController(), timer: null, deadline: null, detach: null,
      nextSeq: 1, inFlightSeq: null, samples: [], gaps: [], bytes: 0,
    };
    const cancel = () => haltMotion(session, 'aborted');
    session.detach = () => signal?.removeEventListener('abort', cancel);
    signal?.addEventListener('abort', cancel, { once: true });
    sessions.set(session.id, session);

    const schedule = () => {
      if (session.finishedAt !== null) return;
      const elapsed = performance.now() - session.beginMs;
      const lastSlot = Math.ceil(config.durationMs / config.sampleIntervalMs);
      const nextSeq = Math.min(lastSlot + 1, Math.floor(elapsed / config.sampleIntervalMs) + 1);
      if (nextSeq > session.nextSeq) {
        recordGap(session, session.nextSeq, nextSeq - 1, 'sampling-overrun');
        session.nextSeq = nextSeq;
      }
      if (elapsed >= config.durationMs || session.nextSeq > lastSlot) {
        haltMotion(session, 'duration');
        return;
      }
      const delayMs = Math.max(0, (session.nextSeq - 1) * config.sampleIntervalMs - elapsed);
      session.timer = setTimeout(sample, delayMs);
      session.timer.unref();
    };

    const sample = async () => {
      const elapsed = performance.now() - session.beginMs;
      if (elapsed >= config.durationMs) {
        schedule();
        return;
      }
      const dueSeq = Math.floor(elapsed / config.sampleIntervalMs) + 1;
      if (dueSeq > session.nextSeq) {
        recordGap(session, session.nextSeq, dueSeq - 1, 'sampling-overrun');
        session.nextSeq = dueSeq;
      }
      const seq = session.nextSeq++;
      session.inFlightSeq = seq;
      try {
        await takeCapture(scope, session.controller.signal, capture, 'motion.start', (captured) => {
          session.inFlightSeq = null;
          if (captured.endMonoMs - session.beginMs >= config.durationMs) {
            recordGap(session, seq, seq, 'capture-overran-duration');
            haltMotion(session, 'duration');
            return;
          }
          const { frame } = captured;
          if (session.bytes + frame.encoded.byteLength > config.maxBytes) {
            recordGap(session, seq, seq, 'byte-limit');
            haltMotion(session, 'max-bytes');
            return;
          }
          storeFrame(scope, frame);
          session.bytes += frame.encoded.byteLength;
          session.samples.push({
            ...captureMetadata(frame), seq, latencyMs: captured.latencyMs,
            beginMonoMs: captured.beginMonoMs - session.beginMs,
            receivedMonoMs: captured.endMonoMs - session.beginMs,
          });
          if (session.samples.length >= config.maxFrames) haltMotion(session, 'max-frames');
        });
      } catch (cause) {
        if (session.finishedAt !== null) return;
        session.inFlightSeq = null;
        recordGap(session, seq, seq, cause?.code ?? 'capture-failed');
        if (['ABORTED', 'CONFIG_STALE', 'GENERATION_MISMATCH', 'TARGET_GONE', 'TARGET_NOT_BOUND', 'FORBIDDEN', 'AUTHORIZATION_REQUIRED',
          'GRANT_INVALID', 'GRANT_EXPIRED', 'GRANT_SCOPE_MISMATCH', 'CAPABILITY_UNAVAILABLE', 'ADAPTER_DISABLED',
        ].includes(cause?.code)) {
          haltMotion(session, 'target-unavailable');
          return;
        }
      }
      schedule();
    };

    session.deadline = setTimeout(() => {
      const lastSlot = Math.ceil(config.durationMs / config.sampleIntervalMs);
      const lastSample = session.samples.at(-1)?.seq ?? 0;
      const lastGap = session.gaps.at(-1)?.toSeq ?? 0;
      const missingFrom = Math.max(lastSample, lastGap) + 1;
      if (missingFrom <= lastSlot) recordGap(session, missingFrom, lastSlot, 'duration-ended-before-sample');
      session.inFlightSeq = null;
      haltMotion(session, 'duration');
    }, config.durationMs);
    session.deadline.unref();
    schedule();
    return motionSnapshot(session, frames);
  }

  function readMotion(args, scope) {
    if (args.motionSessionId !== undefined) return readScoped(sessions, args.motionSessionId, scope, 'motion session');
    return [...sessions.values()].findLast((session) => sameOwner(session.scope, scope) && sameTarget(session.scope, scope));
  }

  async function analyzeMotion(session, args, signal) {
    const snapshot = motionSnapshot(session, frames);
    if (args.window !== undefined && (!args.window || typeof args.window !== 'object' || Array.isArray(args.window))) {
      throw error('INVALID_ARGUMENT', 'window must contain fromMs and toMs');
    }
    const fromMs = integer(args.window?.fromMs, 'window.fromMs', 0, session.config.durationMs, 0);
    const toMs = integer(args.window?.toMs, 'window.toMs', fromMs, session.config.durationMs, session.config.durationMs);
    const { threshold } = validate('threshold', () => validateDiffOptions({ threshold: args.threshold === undefined ? 0 : args.threshold }));
    const freezeMs = integer(args.freezeMs, 'freezeMs', 1, 30000, 1000);
    const selected = snapshot.frames.filter((frame) => frame.receivedMonoMs >= fromMs && frame.receivedMonoMs <= toMs);
    const retained = new Map(selected.map(({ frameId }) => [frameId, frames.get(frameId)?.frame]));
    const measured = computeFrameSampling(sampleTimes(selected), {
      assertionWindowMs: freezeMs / 2,
    });
    const pairs = [];
    const stableRuns = [];
    let run = [];
    let previousImage;
    let previousId;
    let pixelWork = 0;
    let truncated = false;
    const finishRun = () => {
      const first = run[0];
      const last = run.at(-1);
      const durationMs = last?.receivedMonoMs - first?.receivedMonoMs;
      if (run.length >= 3 && durationMs >= freezeMs) {
        stableRuns.push({
          kind: 'observed-pixel-stability', fromFrameId: first.frameId, toFrameId: last.frameId,
          fromMs: first.receivedMonoMs, toMs: last.receivedMonoMs, durationMs, sampleCount: run.length,
        });
      }
      run = [];
    };

    const region = selected.length ? imageRegion(args.region, selected[0].width, selected[0].height) : args.region;
    if (selected.length === 0 && region !== undefined) validate('region', () => validatePixelRect(region));
    const maxStableIntervalMs = Math.min(freezeMs / 2, session.config.sampleIntervalMs * 2);
    for (let index = 1; index < selected.length; index += 1) {
      signal?.throwIfAborted();
      const before = selected[index - 1];
      const after = selected[index];
      const pair = {
        fromFrameId: before.frameId, toFrameId: after.frameId,
        intervalMs: after.receivedMonoMs - before.receivedMonoMs,
      };
      const left = retained.get(before.frameId);
      const right = retained.get(after.frameId);
      let gapReason = null;
      if (after.seq !== before.seq + 1) gapReason = 'missing-intermediate-sample';
      else if (!left || !right) gapReason = 'frame-evicted';
      else if (differenceGeometry(before, after)) gapReason = 'geometry-changed';
      else if (args.region && (region.x + region.width > before.width || region.y + region.height > before.height)) {
        gapReason = 'region-outside-frame';
      }
      if (gapReason) {
        pairs.push({ ...pair, kind: 'GAP', reason: gapReason });
        finishRun();
        previousImage = undefined;
        previousId = undefined;
        continue;
      }
      const roi = args.region ? region : imageRegion(undefined, before.width, before.height);
      const comparedPixels = roi.width * roi.height;
      const work = after.width * after.height + comparedPixels
        + (previousId === before.frameId ? 0 : before.width * before.height);
      if (pixelWork + work > LIMITS.motionPixelWork) {
        truncated = true;
        break;
      }
      pixelWork += work;
      const firstImage = previousId === before.frameId ? previousImage : await decode(left.encoded.bytes, signal);
      previousImage = await decode(right.encoded.bytes, signal);
      previousId = after.frameId;
      const diffPixels = await motionDifference(firstImage, previousImage, roi, threshold, signal);
      const cadenceSufficient = pair.intervalMs <= maxStableIntervalMs;
      pairs.push({ ...pair, kind: 'comparison', diffPixels, comparedPixels, diffRatio: diffPixels / comparedPixels, cadenceSufficient });
      if (diffPixels === 0 && cadenceSufficient) {
        if (run.length === 0) run.push(before);
        run.push(after);
      } else finishRun();
    }
    finishRun();
    signal?.throwIfAborted();
    return {
      motionSessionId: session.id, targetId: session.scope.targetId, generation: session.scope.generation,
      source: SOURCE, window: { fromMs, toMs }, frameCount: selected.length, region: region ?? null,
      sampling: { ...snapshot.sampling, measured }, gaps: snapshot.gaps, integrity: snapshot.integrity,
      algorithm: 'max-rgba-channel-delta-v1', threshold, freezeMs, maxStableIntervalMs,
      pairs, stableRuns, truncated, verdict: 'INCONCLUSIVE',
      limitations: [
        'samples-only', 'no-independent-advancing-signal', 'no-device-frame-timing',
        ...(selected.length < 2 ? ['insufficient-samples'] : []),
        ...(selected.length >= 2 && !measured.sufficient ? [measured.insufficientReason] : []),
        ...(truncated ? ['pixel-work-limit'] : []),
      ],
    };
  }

  async function execute(action, args = {}, context = {}, capture) {
    if (disposed) throw error('CAPABILITY_UNAVAILABLE', 'Android visual store is disposed');
    if (!args || typeof args !== 'object' || Array.isArray(args)) throw error('INVALID_ARGUMENT', 'Android visual arguments must be an object');
    const { signal: callerSignal } = context;
    callerSignal?.throwIfAborted();
    const scope = contextIdentity(context);
    prune();
    if (action === 'screenshot') {
      return takeCapture(scope, callerSignal, capture, action, ({ frame, latencyMs }) => {
        storeFrame(scope, frame);
        return { ...captureMetadata(frame), latencyMs, png: Buffer.from(frame.encoded.bytes) };
      });
    }
    if (action === 'motion.start') return startMotion(scope, args, callerSignal, capture);
    if (action === 'motion.status' || action === 'motion.stop') {
      const session = readMotion(args, scope);
      if (!session) return { state: 'idle', motionSessionId: null };
      if (action === 'motion.stop') haltMotion(session, 'requested');
      return motionSnapshot(session, frames);
    }
    if (!['vision.find', 'vision.compare', 'motion.analyze'].includes(action)) {
      throw error('CAPABILITY_UNSUPPORTED', `Unknown Android visual operation ${action}`);
    }
    if (analysis) throw error('BUSY', 'Android image analysis is already running');
    analysis = { scope, controller: new AbortController() };
    const signal = callerSignal ? AbortSignal.any([callerSignal, analysis.controller.signal]) : analysis.controller.signal;
    try {
      if (action === 'motion.analyze') {
        const session = readMotion(args, scope);
        if (!session) throw error('EVIDENCE_INCOMPLETE', 'Android motion session is unavailable');
        return await analyzeMotion(session, args, signal);
      }
      if (action === 'vision.find') {
        const { frame } = readScoped(frames, args.frameId, scope, 'frame');
        const metadata = captureMetadata(frame);
        const region = imageRegion(args.region, metadata.width, metadata.height);
        const query = validate('color', () => validateQuery({
          method: 'color', color: args.color,
          ...(args.tolerance === undefined ? {} : { tolerance: args.tolerance }),
          ...(args.minArea === undefined ? {} : { minArea: args.minArea }),
          ...(args.maxResults === undefined ? {} : { maxResults: args.maxResults }),
        }));
        const decoded = await decode(frame.encoded.bytes, signal);
        const result = await runVision(() => findInImageAsync(decoded, query, { roi: region, signal }), signal);
        signal?.throwIfAborted();
        return { frame: metadata, region, coordinateSpace: 'image-px', query, ...result };
      }
      const { frame: before } = readScoped(frames, args.beforeFrameId, scope, 'frame');
      const { frame: after } = readScoped(frames, args.afterFrameId, scope, 'frame');
      assertCompatibleMapping(before.mapping, after.mapping);
      const left = captureMetadata(before);
      const right = captureMetadata(after);
      if (differenceGeometry(left, right)) {
        throw error('GENERATION_MISMATCH', 'Android frame dimensions or mapping changed', { reason: 'mapping-incompatible' });
      }
      const region = imageRegion(args.region, left.width, left.height);
      const options = validate('threshold', () => validateDiffOptions(args.threshold === undefined ? {} : { threshold: args.threshold }));
      const thresholds = validate('thresholds', () => validateThresholds({
        ...(args.warnRatio === undefined ? {} : { warnRatio: args.warnRatio }),
        ...(args.failRatio === undefined ? {} : { failRatio: args.failRatio }),
      }));
      const decodedBefore = await decode(before.encoded.bytes, signal);
      const decodedAfter = await decode(after.encoded.bytes, signal);
      const { metrics, regions, regionCount, regionsTruncated } = await runVision(
        () => diffImagesAsync(decodedBefore, decodedAfter, { region, options, signal }), signal,
      );
      signal?.throwIfAborted();
      return {
        before: left, after: right, region, coordinateSpace: 'image-px', options, thresholds,
        algorithm: 'yiq-v1', metrics, regions, regionCount, regionsTruncated,
        verdict: ratioVerdict(metrics.diffRatio, thresholds),
      };
    } finally {
      analysis = null;
    }
  }

  function drop(targetId, generation) {
    const matches = (scope) => scope.targetId === targetId && (generation === undefined || scope.generation === generation);
    if (analysis && matches(analysis.scope)) analysis.controller.abort(error('TARGET_GONE', 'Android analysis target closed'));
    for (const ticket of captures) {
      if (matches(ticket.scope)) ticket.controller.abort(error('TARGET_GONE', 'Android capture target closed'));
    }
    for (const [id, session] of sessions) {
      if (!matches(session.scope)) continue;
      haltMotion(session, 'target-dropped');
      sessions.delete(id);
    }
    for (const [id, entry] of frames) {
      if (matches(entry.scope)) removeFrame(id);
    }
  }

  function dispose() {
    disposed = true;
    analysis?.controller.abort(error('CAPABILITY_UNAVAILABLE', 'Android visual store is disposed'));
    for (const ticket of captures) ticket.controller.abort(error('CAPABILITY_UNAVAILABLE', 'Android visual store is disposed'));
    for (const session of sessions.values()) haltMotion(session, 'disposed');
    sessions.clear();
    frames.clear();
    frameBytes = 0;
  }

  return { execute, dispose, drop };
}
