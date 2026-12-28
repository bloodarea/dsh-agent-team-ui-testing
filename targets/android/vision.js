import { createHash, randomUUID } from 'node:crypto';
import { assertCompatibleMapping } from '../../core/geometry.js';
import {
  analyzeImageAsync, annotateImageAsync, cropImageAsync, diffImagesAsync, encodePngRgbaAsync,
  findInImageAsync, preprocessImageAsync, ratioVerdict, resizeImageAsync, validateAnnotations,
  validateDiffOptions, validateMasks, validatePreprocess, validateQuery, validateThresholds,
} from '../../vision-t3.js';

export function tools(h) {
  const { target, writable, frameId, region, pixel, ratio, integer, number, boolean, string,
    enumeration, array, object, read, host, page } = h;
  const byte = integer(0, 255);
  const rgb = array(byte, 3, 3);
  const point = object({ x: pixel, y: pixel }, ['x', 'y']);
  const source = { ...target, frameId, region };
  const locate = { method: enumeration('color', 'components', 'edges', 'template'), color: rgb,
    background: rgb, tolerance: byte, edgeThreshold: byte, minArea: integer(1, 16000000),
    maxResults: integer(1, 100), templateFrameId: frameId, templateRegion: region,
    minScore: ratio, stride: integer(1, 16) };
  const compare = { region, threshold: ratio, includeAA: boolean, minRegionPixels: integer(1, 16000000),
    masks: array(object({ id: string(64), region }, ['id', 'region']), 0, 64),
    warnRatio: ratio, failRatio: ratio, highlight: boolean };
  const baselineId = string(128);
  return {
    android_vision_image: ['按原图 region 裁剪、预处理、缩放、统计并标注。标注使用输出像素，仅影响派生图。',
      read('vision.image', { ...source, factor: number(1, 4), interpolation: enumeration('nearest', 'bilinear'),
        preprocess: array(object({ op: enumeration('grayscale', 'blur', 'normalize', 'threshold', 'channels'),
          radius: integer(1, 3), value: byte, order: enumeration('rgba', 'bgra', 'argb') }, ['op']), 0, 8),
        annotations: array(object({ kind: enumeration('rect', 'cross', 'number', 'arrow'), point, to: point,
          region, number: integer(1, 999), size: integer(3, 63), color: array(byte, 4, 4), thickness: integer(1, 8) }, ['kind']), 0, 64),
      }, ['frameId'])],
    android_vision_find: ['从截图查色（默认，需 color）、连通域、边缘或模板（需 templateFrameId，可裁 templateRegion）。返回原图像素。',
      read('vision.find', { ...source, ...locate }, ['frameId'])],
    android_vision_compare: ['比较同目标同几何版本截图，支持忽略区域、阈值、抗锯齿及差异图。',
      read('vision.compare', { ...target, beforeFrameId: frameId, afterFrameId: frameId, ...compare }, ['beforeFrameId', 'afterFrameId'])],
    android_vision_act: ['用 find 相同条件复验唯一候选并点击，显式 candidateId 可指定多候选中的一项。画面或前台变化则拒绝。返回新截图。',
      page('vision.act', { ...writable, ...source, ...locate, candidateId: string(8) }, ['frameId', 'tabId', 'generation'])],
    android_vision_baseline: ['保存当前实拍画面及环境、列举、查看或删除本 Agent 本标签代次内的临时基线。', {
      save: host('vision.baseline', { ...target, name: string(80) }, ['name']),
      list: read('vision.baseline', target), get: read('vision.baseline', { ...target, baselineId }, ['baselineId']),
      delete: host('vision.baseline', { ...target, baselineId }, ['baselineId']),
    }, 'action', true],
    android_vision_check: ['regression 实拍与基线比对。color 校验截图区域颜色。其他检查实拍并联合原生树、预期和像素，重叠或可疑截断仅作线索。', {
      regression: read('vision.check', { ...target, baselineId, ...compare }, ['baselineId']),
      color: read('vision.check', { ...source, color: rgb, tolerance: byte, minRatio: ratio }, ['frameId', 'color']),
      layout: read('vision.check', { ...target, resourceId: string(512), expected: region, tolerance: pixel }, ['resourceId', 'expected']),
      overflow: read('vision.check', { ...target, resourceId: string(512), container: region }, ['resourceId']),
      occlusion: read('vision.check', { ...target, resourceId: string(512), overlayId: string(512) }, ['resourceId', 'overlayId']),
      truncation: read('vision.check', { ...target, resourceId: string(512), expectedText: string(1024) }, ['resourceId', 'expectedText']),
      missing: read('vision.check', { ...target, resourceId: string(512) }, ['resourceId']),
    }, 'action', true],
  };
}

const pick = (args, keys) => Object.fromEntries(keys.filter(k => args[k] !== undefined).map(k => [k, args[k]]));
const hash = png => createHash('sha256').update(png).digest('hex');
const full = frame => ({ x: 0, y: 0, width: frame.rgba.width, height: frame.rgba.height });
function attachment(png, width, height) {
  return { png: Buffer.from(png), bytes: png.length, width, height, sha256: hash(png), format: 'png' };
}

async function image(args, ctx, frame, region) {
  const { signal, validate } = ctx;
  const ops = validate('preprocess', () => validatePreprocess(args.preprocess));
  const annotations = validate('annotations', () => validateAnnotations(args.annotations));
  const factor = args.factor ?? 1;
  if (Math.round(region.width * factor) * Math.round(region.height * factor) > 4194304) {
    throw ctx.error('OUTPUT_LIMIT', '请缩小裁剪区域或放大倍率');
  }
  let result = await cropImageAsync(await ctx.decode(frame), region, { signal });
  if (ops.length) result = await preprocessImageAsync(result, ops, { signal });
  if (factor !== 1) result = await resizeImageAsync(result, factor, args.interpolation ?? 'nearest', { signal });
  const statistics = await analyzeImageAsync(result, { signal });
  if (annotations.length) result = await annotateImageAsync(result, annotations, { signal });
  const png = await encodePngRgbaAsync(result, { signal });
  return { frame: ctx.captureMetadata(frame), region, preprocess: ops, statistics, annotations,
    coordinateSpace: 'derived-image-px', scaleX: result.width / region.width, scaleY: result.height / region.height,
    ...attachment(png, result.width, result.height) };
}

async function find(args, ctx, frame, region) {
  const { signal } = ctx;
  const search = { method: args.method ?? 'color', ...pick(args, ['minArea', 'maxResults', 'color', 'background',
    'tolerance', 'edgeThreshold', 'minScore', 'stride']) };
  let templateImage;
  let template;
  if (search.method === 'template') {
    const source = ctx.readFrame(args.templateFrameId);
    const rect = ctx.imageRegion(args.templateRegion, source.rgba.width, source.rgba.height);
    templateImage = await cropImageAsync(await ctx.decode(source), rect, { signal });
    template = { frameId: source.frameId, region: rect };
    // The shared matcher requires a product identity. Bind it to the exact pixels of the crop.
    search.template = { kind: 'product', productId: `v1_${hash(templateImage.rgba).slice(0, 32)}` };
  } else if (args.templateFrameId || args.templateRegion) throw ctx.error('INVALID_ARGUMENT', '模板参数需要 method=template');
  const query = ctx.validate('query', () => validateQuery(search));
  const result = await findInImageAsync(await ctx.decode(frame), query, { roi: region, templateImage, signal });
  return { frame: ctx.captureMetadata(frame), region, coordinateSpace: 'image-px',
    query: { ...query, ...(template && { template }) }, ...result };
}

async function compare(args, ctx, before, after) {
  const { signal, validate } = ctx;
  assertCompatibleMapping(before.mapping, after.mapping);
  const left = ctx.captureMetadata(before);
  const right = ctx.captureMetadata(after);
  if (left.width !== right.width || left.height !== right.height || left.rotation !== right.rotation ||
      left.mapping.geometryVersion !== right.mapping.geometryVersion) {
    throw ctx.error('GENERATION_MISMATCH', 'Android frame dimensions, rotation or mapping changed');
  }
  const region = ctx.imageRegion(args.region, left.width, left.height);
  const options = validate('options', () => validateDiffOptions(pick(args, ['threshold', 'includeAA', 'minRegionPixels'])));
  const thresholds = validate('thresholds', () => validateThresholds(pick(args, ['warnRatio', 'failRatio'])));
  const masks = validate('masks', () => validateMasks(args.masks));
  const { highlight, ...result } = await diffImagesAsync(await ctx.decode(before), await ctx.decode(after), { region, options, masks, signal });
  signal.throwIfAborted();
  return { before: left, after: right, region, coordinateSpace: 'image-px', options, thresholds, masks, algorithm: 'yiq-v1',
    ...result, verdict: ratioVerdict(result.metrics.diffRatio, thresholds),
    ...(args.highlight && attachment(highlight, left.width, left.height)) };
}

function live(ctx, signal) {
  return ctx.liveFrame(child => ctx.execute('frame', {}, AbortSignal.any([signal, child])));
}

async function act(args, ctx, frame, region) {
  if (!Number.isInteger(frame.rotation) || !frame.activity || !frame.package || args.tabId !== frame.targetId || args.generation !== frame.generation) {
    throw ctx.error('EVIDENCE_INCOMPLETE', '点击要求截图带有当前设备、代次、方向及前台 Activity');
  }
  const found = await find(args, ctx, frame, region);
  const candidate = args.candidateId ? found.candidates.find(c => c.id === args.candidateId)
    : found.totalCandidates === 1 && found.candidates[0];
  if (!candidate) throw ctx.error('INVALID_ARGUMENT', '需要唯一命中或明确指定候选 ID');
  const x = Math.floor(candidate.centroid.x);
  const y = Math.floor(candidate.centroid.y);
  return ctx.perform(async signal => {
    const fresh = await live(ctx, signal);
    if (fresh.rotation !== frame.rotation || fresh.mapping.geometryVersion !== frame.mapping.geometryVersion ||
        fresh.package !== frame.package || fresh.activity !== frame.activity || fresh.encoded.sha256 !== frame.encoded.sha256) {
      throw ctx.error('GENERATION_MISMATCH', '前台、几何或画面已变化，请重新定位');
    }
    // The complete PNG is identical, so the deterministic selection still refers to the same pixels.
    ctx.signal.throwIfAborted();
    await ctx.execute('input', { kind: 'tap', x, y, frameWidth: fresh.rgba.width, frameHeight: fresh.rgba.height,
      expectedPackage: fresh.package, frameRotation: fresh.rotation }, signal);
    const receipt = { dispatched: true, candidate, x, y, beforeFrameId: frame.frameId, verifiedFrameId: fresh.frameId };
    try {
      const after = await live(ctx, signal);
      return { ...receipt, ...ctx.captureMetadata(after), png: Buffer.from(after.encoded.bytes) };
    } catch (cause) {
      return { ...receipt, verdict: 'INCONCLUSIVE', captureError: cause.code ?? 'EVIDENCE_INCOMPLETE' };
    }
  });
}

async function environment(ctx, signal, frame) {
  const probe = async (tokens, pattern) => {
    try {
      const text = String(await ctx.shell(tokens, { signal }));
      const value = pattern.exec(text)?.[1]?.trim();
      return !value || value === 'null' ? null : value.slice(0, 128);
    } catch { signal.throwIfAborted(); return null; }
  };
  const model = await probe(['getprop', 'ro.product.model'], /(.+)/);
  const android = await probe(['getprop', 'ro.build.version.release'], /(.+)/);
  const dpi = await probe(['wm', 'density'], /(?:Override density:|Physical density:(?![\s\S]*Override density:))\s*(\d+)/);
  const fontScale = await probe(['settings', 'get', 'system', 'font_scale'], /([\d.]+)/);
  const theme = await probe(['cmd', 'uimode', 'night'], /Night mode:\s*(\w+)/i);
  const appVersion = /^[\w.]+$/.test(frame.package ?? '')
    ? await probe(['dumpsys', 'package', frame.package], /versionName=([^\s]+)/) : null;
  const systemBars = await probe(['dumpsys', 'window', 'displays'], /(?:mSystemUiVisibility|mRequestedVisibleTypes|mLastSystemUiFlags)=([^\r\n]+)/);
  return { model, android, dpi, fontScale, theme, appVersion, systemBars, package: frame.package, activity: frame.activity,
    width: frame.rgba.width, height: frame.rgba.height, rotation: frame.rotation };
}

async function baseline(args, ctx) {
  const { baselines, owner } = ctx;
  const entry = baselines.get(args.baselineId);
  const describe = item => ({ baselineId: item.id, name: item.name, environment: { ...item.environment }, frame: ctx.captureMetadata(item.frame) });
  if (args.action === 'list') return { baselines: [...baselines.values()].filter(item => item.owner === owner).map(describe) };
  if (args.action !== 'save' && entry?.owner !== owner) throw ctx.error('EVIDENCE_INCOMPLETE', '找不到当前目标的视觉基线');
  if (args.action === 'get') return { ...describe(entry), ...attachment(entry.frame.encoded.bytes, entry.frame.rgba.width, entry.frame.rgba.height) };
  if (args.action === 'delete') return { deleted: baselines.delete(entry.id) };
  if (!['save', 'regression'].includes(args.action)) throw ctx.error('INVALID_ARGUMENT', '未知基线动作');
  return ctx.perform(async signal => {
    const frame = await live(ctx, signal);
    const current = await environment(ctx, signal, frame);
    ctx.signal.throwIfAborted();
    if (args.action === 'save') {
      if (baselines.size >= 16 || [...baselines.values()].filter(b => b.owner === owner).length >= 4) {
        throw ctx.error('OUTPUT_LIMIT', '视觉基线已满，请先删除旧基线');
      }
      const item = { id: randomUUID(), scope: ctx.scope, owner, frame, name: args.name, environment: current };
      baselines.set(item.id, item);
      return describe(item);
    }
    const unknown = Object.keys(current).filter(k => current[k] == null || entry.environment[k] == null);
    const changed = Object.keys(current).filter(k => !unknown.includes(k) && current[k] !== entry.environment[k]);
    const evidence = { baseline: describe(entry), actual: current, changed, unknown };
    if (changed.some(k => ['width', 'height', 'rotation', 'package', 'activity'].includes(k)) ||
        frame.mapping.geometryVersion !== entry.frame.mapping.geometryVersion) {
      return { ...evidence, verdict: 'INCONCLUSIVE', reason: 'target-or-geometry-changed' };
    }
    const result = await compare(args, ctx, entry.frame, frame);
    return { ...evidence, ...result, pixelVerdict: result.verdict,
      verdict: unknown.length || changed.some(k => k !== 'appVersion') ? 'INCONCLUSIVE' : result.verdict };
  });
}

function bounds(node) {
  const [x, y, right, bottom] = node.bounds;
  return { x, y, width: right - x, height: bottom - y };
}

async function semanticCheck(args, ctx) {
  return ctx.perform(async signal => {
    const tree = await ctx.execute('tree', {}, signal);
    const frame = await live(ctx, signal);
    const result = { action: args.action, frame: ctx.captureMetadata(frame), source: 'uiautomator+screencap', verdict: 'INCONCLUSIVE' };
    if (tree.availability !== 'available' || !tree.activity || tree.activity !== frame.activity || tree.package !== frame.package ||
        tree.rotation == null || tree.rotation !== frame.rotation || tree.width !== frame.rgba.width || tree.height !== frame.rgba.height) {
      return { ...result, reason: 'tree-incomplete-or-mismatched' };
    }
    const nodes = tree.nodes.filter(n => n.resourceId === args.resourceId && n.package === frame.package);
    result.matches = nodes.length;
    if (args.action === 'missing') return { ...result, expectation: 'present-in-native-tree', verdict: nodes.length ? 'PASS' : 'FAIL' };
    if (nodes.length !== 1) return { ...result, reason: 'unique-node-required' };
    const node = nodes[0];
    const rect = bounds(node);
    result.bounds = rect;
    const right = r => r.x + r.width;
    const bottom = r => r.y + r.height;
    const screen = full(frame);
    if (rect.x >= 0 && rect.y >= 0 && rect.width > 0 && rect.height > 0 && right(rect) <= screen.width && bottom(rect) <= screen.height) {
      const crop = await cropImageAsync(await ctx.decode(frame), rect, { signal });
      result.statistics = await analyzeImageAsync(crop, { signal });
      Object.assign(result, attachment(await encodePngRgbaAsync(crop, { signal }), rect.width, rect.height));
    }
    if (args.action === 'layout') {
      const delta = Object.fromEntries(Object.keys(rect).map(k => [k, rect[k] - args.expected[k]]));
      return { ...result, delta, verdict: Object.values(delta).some(d => Math.abs(d) > (args.tolerance ?? 0)) ? 'FAIL' : 'PASS' };
    }
    if (args.action === 'overflow') {
      const c = args.container ?? screen;
      const outside = rect.x < c.x || rect.y < c.y || right(rect) > right(c) || bottom(rect) > bottom(c);
      return { ...result, container: c, verdict: outside ? 'FAIL' : 'PASS' };
    }
    if (args.action === 'truncation') {
      if (node.isPassword || !node.text) return { ...result, reason: 'native-text-unavailable' };
      return { ...result, semanticMatch: node.text === args.expectedText,
        suspected: node.text !== args.expectedText && args.expectedText.startsWith(node.text.replace(/(?:…|\.\.\.)$/, '')),
        reason: 'rendered-glyphs-unverified' };
    }
    if (args.action !== 'occlusion') throw ctx.error('INVALID_ARGUMENT', '未知视觉检查');
    const overlays = tree.nodes.filter(n => n.resourceId === args.overlayId && n !== node);
    if (overlays.length !== 1) return { ...result, reason: 'unique-overlay-required' };
    const overlay = bounds(overlays[0]);
    const overlapPixels = Math.max(0, Math.min(right(rect), right(overlay)) - Math.max(rect.x, overlay.x)) *
      Math.max(0, Math.min(bottom(rect), bottom(overlay)) - Math.max(rect.y, overlay.y));
    return { ...result, overlay, overlapPixels, suspected: overlapPixels > 0, reason: 'z-order-and-opacity-unverified' };
  });
}

export async function executeVision(action, args, ctx) {
  if (action === 'vision.compare') return compare(args, ctx, ctx.readFrame(args.beforeFrameId), ctx.readFrame(args.afterFrameId));
  if (action === 'vision.baseline' || (action === 'vision.check' && args.action === 'regression')) return baseline(args, ctx);
  if (action === 'vision.check' && args.action !== 'color') return semanticCheck(args, ctx);
  const frame = ctx.readFrame(args.frameId);
  const region = ctx.imageRegion(args.region, frame.rgba.width, frame.rgba.height);
  if (action === 'vision.image') return image(args, ctx, frame, region);
  if (action === 'vision.act') return act(args, ctx, frame, region);
  if (action === 'vision.find') return find(args, ctx, frame, region);
  if (action !== 'vision.check') throw ctx.error('INVALID_ARGUMENT', '未知视觉动作');
  const found = await find({ ...args, maxResults: 1, minArea: 1 }, ctx, frame, region);
  const ratio = found.metrics.foregroundPixels / (region.width * region.height);
  return { ...found, ratio, minRatio: args.minRatio ?? 1, verdict: ratio >= (args.minRatio ?? 1) ? 'PASS' : 'FAIL' };
}
