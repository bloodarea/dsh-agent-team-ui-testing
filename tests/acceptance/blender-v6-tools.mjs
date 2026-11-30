import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, mkdir, realpath, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createHash } from 'node:crypto';
import { createBlenderCoordinator } from '../../targets/three-d/environment.js';
import { createBlenderTools } from '../../targets/three-d/tools.js';
import { encodeRgbaPng, normalizeReferenceImage } from '../../targets/three-d/spec/index.js';
import { validateToolInput, validateToolOutput } from '../../tools/blender/schema.js';

function imageBytes(width = 32, height = 32, box = [8, 4, 24, 28]) {
  const pixels = new Uint8Array(width * height * 4);
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
    const inside = x >= box[0] && x < box[2] && y >= box[1] && y < box[3]; const p = (y * width + x) * 4;
    pixels[p] = inside ? 20 : 255; pixels[p + 1] = inside ? 30 : 255; pixels[p + 2] = inside ? 40 : 255; pixels[p + 3] = 255;
  }
  return encodeRgbaPng(width, height, pixels);
}

async function fixture(t, options = {}) {
  const workspaceRoot = await mkdtemp(join(tmpdir(), 'blender-v6-tools-'));
  await mkdir(join(workspaceRoot, 'assets'), { recursive: true });
  t.after(() => rm(workspaceRoot, { recursive: true, force: true }));
  const context = { workspaceKey: `workspace:v6:${process.pid}`, owner: `session_v6:${process.pid}`, workspaceRoot };
  const calls = []; const artifacts = new Map(); let artifactIndex = 0;
  const artifactStore = {
    async put({ bytes, mediaType }) {
      const data = Buffer.from(bytes); const artifactId = `art_v6_${++artifactIndex}`;
      const sha256 = createHash('sha256').update(data).digest('hex');
      artifacts.set(artifactId, { bytes: data, mediaType: mediaType ?? 'application/json', sha256 });
      return { artifactId, sha256 };
    },
    async get({ artifactId }) {
      const artifact = artifacts.get(artifactId);
      if (!artifact) throw Object.assign(new Error(`missing fixture artifact ${artifactId}`), { code: 'ASSET_UNAVAILABLE' });
      return artifact;
    },
  };
  const addArtifact = (id, bytes, mediaType = 'image/png') => {
    artifacts.set(id, { bytes: Buffer.from(bytes), mediaType, sha256: createHash('sha256').update(bytes).digest('hex') });
    return artifacts.get(id);
  };
  const viewport = {
    status: () => ({ connection: { connected: true, runtimeGeneration: 'a'.repeat(32), hello: { version: '5.3.0' } } }),
    async command(request) {
      calls.push(structuredClone(request));
      if (request.op === 'scene.query') {
        const kind = request.payload.kind;
        const data = structuredClone(options.queries?.[kind] ?? options.queries?.default ?? { items: [], truncated: false });
        return data;
      }
      if (request.op === 'asset.io') {
        if (options.assetError) throw Object.assign(new Error(`fixture ${options.assetError}`), { code: options.assetError });
        return options.assetResult ?? { loaded: true, datablockName: 'asset_image', width: 32, height: 32, channels: 4, colorspace: 'sRGB', sha256: 'b'.repeat(64), assetKind: request.payload.assetKind, sourceExt: '.png' };
      }
      return {};
    },
  };
  const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
  const record = coordinator.record(context);
  const tools = new Map(createBlenderTools({ getViewport: () => viewport, coordinator,
    resolveContext: async () => context, artifactStore }).map(tool => [tool.name, tool]));
  const invoke = async (name, args) => {
    const input = validateToolInput(name, args);
    assert.deepEqual(input, { valid: true, errors: [] }, `input contract for ${name}: ${JSON.stringify(input.errors)}`);
    const result = await tools.get(name).execute(args, {});
    assert.deepEqual(validateToolOutput(name, result), { valid: true, errors: [] }, `output contract for ${name}`);
    return result.data;
  };
  return { workspaceRoot, context, calls, artifacts, addArtifact, invoke, record };
}

const materialItem = (imageExists = true) => ({ stableId: 'part_material', name: 'MaterialPart', materialSlotCount: 1, emptySlotCount: 0,
  principledPresent: true, smoothRatio: 0.95, smoothRatioMethod: 'face-count', materialSlots: [{ index: 0, hasMaterial: true, name: 'mat_fixture',
    principledPresent: true, principledConnected: true, principled: { Roughness: { value: 0.35, linked: false }, roughness: 0.35,
      Metallic: { value: 0.1, linked: false }, metallic: 0.1, 'Base Color': { value: [0.2, 0.3, 0.4, 1], linked: false }, baseColorLinear: [0.2, 0.3, 0.4] },
    imageTextures: [{ imageDatablockName: 'wood', imageExists, connectedToPrincipled: true }], truncated: false }], bboxWorld: { min: [0, 0, 0], max: [1, 1, 1] } });

function materialQueries(item) {
  return { full: { items: [{ stableId: item.stableId, name: item.name, bboxWorld: item.bboxWorld }], truncated: false },
    nodes: { items: [item], truncated: false } };
}
const animationItem = (keyframeCount = 6, moving = true) => ({ stableId: 'part_anim', name: 'AnimatedPart', actionName: keyframeCount ? 'MoveAction' : null, keyframeCount,
  animationSamples: [{ frame: 1, worldLocation: [0, 0, 0], rotationWxyz: [1, 0, 0, 0], bones: [], truncated: false },
    { frame: 10, worldLocation: moving ? [0.5, 0, 0] : [0, 0, 0], rotationWxyz: [1, 0, 0, 0], bones: [], truncated: false }] });
function animationQueries(item) {
  return { full: { items: [{ stableId: item.stableId, name: item.name }], truncated: false },
    animation: { items: [item], frameCurrent: 1, frameStart: 1, frameEnd: 30, fps: 24, sampleFramesApplied: [1, 10], sampleFramesClamped: false, truncated: false } };
}
const relationObservation = (items, relations) => ({ full: { items, relations, truncated: false } });

for (const [label, imageExists, status] of [['connected texture and values pass', true, 'pass'], ['broken image link fails', false, 'fail']]) {
  test(`verify material: ${label}`, async t => {
    const f = await fixture(t, { queries: materialQueries(materialItem(imageExists)) });
    const result = await f.invoke('blender_verify', { action: 'verify', source: 'live', targetId: f.record.targetId, generation: f.record.generation,
      assertions: [{ id: 'mat_check', kind: 'material', subject: 'part_material', expected: { materialSlotCount: 1, emptySlotCount: 0, principledPresent: true,
        principledConnected: true, imageExists: true, roughness: 0.35, metallic: 0.1, baseColor: [0.2, 0.3, 0.4], minSmoothRatio: 0.9 } }] });
    assert.equal(result.assertions[0].status, status);
    assert.equal(result.status, status);
    assert.deepEqual(f.calls.filter(call => call.op === 'scene.query').map(call => call.payload.kind), ['full', 'nodes']);
  });
}

test('verify animation checks timeline, action, keyframes, and sampled displacement', async t => {
  const f = await fixture(t, { queries: animationQueries(animationItem()) });
  const result = await f.invoke('blender_verify', { action: 'verify', source: 'live', targetId: f.record.targetId, generation: f.record.generation,
    assertions: [{ id: 'anim_check', kind: 'animation', subject: 'part_anim', expected: { minKeyframes: 4, sampleFrames: [1, 10], minDisplacement: 0.4 } }] });
  assert.equal(result.assertions[0].status, 'pass'); assert.equal(result.status, 'pass');
  assert.deepEqual(f.calls.filter(call => call.op === 'scene.query').map(call => call.payload.kind), ['full', 'animation']);
  assert.deepEqual(f.calls.at(-1).payload.sampleFrames, [1, 10]);
});

test('verify animation rejects an Action with no keyframes', async t => {
  const f = await fixture(t, { queries: animationQueries(animationItem(0)) });
  const result = await f.invoke('blender_verify', { action: 'verify', source: 'live', targetId: f.record.targetId, generation: f.record.generation,
    assertions: [{ id: 'anim_empty', kind: 'animation', subject: 'part_anim', expected: { minKeyframes: 1, sampleFrames: [1, 10], minDisplacement: 0.1 } }] });
  assert.equal(result.assertions[0].status, 'fail'); assert.equal(result.status, 'fail');
});

test('verify assembly passes a proven contains relation and rejects a suspended part', async t => {
  const items = [{ stableId: 'obj_shell', name: 'Shell' }, { stableId: 'part_lamp', name: 'Lamp' }];
  const success = await fixture(t, { queries: relationObservation(items, { support: { 'part_lamp|obj_shell': false }, contains: { 'obj_shell|part_lamp': true }, evidence: { method: 'world-aabb', toleranceM: 0.002 }, limitations: [] }) });
  const pass = await success.invoke('blender_verify', { action: 'verify', source: 'live', targetId: success.record.targetId, generation: success.record.generation,
    assertions: [{ id: 'inside_shell', kind: 'assembly', subject: 'part_lamp', reference: 'obj_shell', expected: { contains: true } }] });
  assert.equal(pass.assertions[0].status, 'pass');
  const failure = await fixture(t, { queries: relationObservation(items, { support: { 'part_lamp|obj_shell': false }, contains: { 'obj_shell|part_lamp': false }, evidence: { method: 'world-aabb', toleranceM: 0.002 }, limitations: [] }) });
  const fail = await failure.invoke('blender_verify', { action: 'verify', source: 'live', targetId: failure.record.targetId, generation: failure.record.generation,
    assertions: [{ id: 'supported', kind: 'assembly', subject: 'part_lamp', reference: 'obj_shell', expected: { support: true } }] });
  assert.equal(fail.assertions[0].status, 'fail'); assert.equal(fail.status, 'fail');
});

test('verify assembly keeps insufficient bounds evidence unknown', async t => {
  const items = [{ stableId: 'part_lamp', name: 'Lamp' }, { stableId: 'obj_shell', name: 'Shell' }];
  const f = await fixture(t, { queries: relationObservation(items, { support: {}, contains: {}, evidence: { method: 'world-aabb', toleranceM: 0.002 }, limitations: ['insufficient-bounds-evidence'] }) });
  const result = await f.invoke('blender_verify', { action: 'verify', source: 'live', targetId: f.record.targetId, generation: f.record.generation,
    assertions: [{ id: 'unknown_support', kind: 'assembly', subject: 'part_lamp', reference: 'obj_shell', expected: { support: true } }] });
  assert.equal(result.assertions[0].status, 'unknown'); assert.match(result.assertions[0].limitation, /insufficient-bounds-evidence/);
});

for (const [label, capture, expectedStatus] of [
  ['self comparison passes', imageBytes(), 'pass'],
  ['compressed silhouette fails', imageBytes(32, 32, [8, 11, 24, 21]), 'fail'],
]) {
  test(`verify reference_diff: ${label}`, async t => {
    const f = await fixture(t, { queries: { full: { items: [{ name: 'capture-subject' }], truncated: false } } });
    f.addArtifact('art_reference_v6', imageBytes()); f.addArtifact('art_capture_v6', capture);
    const result = await f.invoke('blender_verify', { action: 'verify', source: 'live', targetId: f.record.targetId, generation: f.record.generation,
      assertions: [{ id: 'image_match', kind: 'reference_diff', subject: 'capture-subject', referenceArtifactId: 'art_reference_v6', captureArtifactId: 'art_capture_v6',
        mode: 'silhouette', expected: { minIoU: 0.9, tolerance: 0.1 } }] });
    assert.equal(result.assertions[0].status, expectedStatus); assert.equal(result.status, expectedStatus);
    assert.ok(result.assertions[0].actual.diffArtifactId);
    assert.ok([...f.artifacts.values()].some(artifact => artifact.mediaType === 'image/png' && artifact.bytes.length > 100));
  });
}

test('blender_project loadAsset routes through asset.io with a workspace-contained canonical path', async t => {
  const f = await fixture(t);
  const requested = join('assets', 'wood.png'); await writeFile(join(f.workspaceRoot, requested), imageBytes());
  const result = await f.invoke('blender_project', { action: 'loadAsset', targetId: f.record.targetId, generation: f.record.generation,
    assetKind: 'image', path: requested, colorspace: 'sRGB', name: 'wood_albedo' });
  const request = f.calls.find(call => call.op === 'asset.io');
  assert.ok(request); assert.equal(request.payload.action, 'loadAsset'); assert.equal(request.payload.assetKind, 'image');
  assert.equal(request.payload.path, await realpath(join(f.workspaceRoot, requested)));
  assert.equal(result.loaded, true); assert.equal(result.datablockName, 'asset_image'); assert.equal(result.dirty, true);
  console.log(`V6 loadAsset return: ${JSON.stringify(result)}`);
});

test('loadAsset maps all declared kernel errors to stable host codes', async t => {
  const cases = [['ASSET_WORKSPACE_UNBOUND', 'CAPABILITY_UNAVAILABLE'], ['ASSET_PATH_ESCAPE', 'FORBIDDEN'], ['ASSET_TYPE_MISMATCH', 'SCHEMA_INVALID'],
    ['ASSET_MAGIC_MISMATCH', 'SCHEMA_INVALID'], ['ASSET_COLORSPACE_INVALID', 'SCHEMA_INVALID'], ['ASSET_TOO_LARGE', 'RESOURCE_LIMIT']];
  for (const [kernelCode, hostCode] of cases) {
    const f = await fixture(t, { assetError: kernelCode });
    const path = join(f.workspaceRoot, 'assets', 'safe.png'); await writeFile(path, imageBytes());
    await assert.rejects(f.invoke('blender_project', { action: 'loadAsset', targetId: f.record.targetId, generation: f.record.generation,
      assetKind: 'image', path, colorspace: 'sRGB', name: 'safe' }), error => error.code === hostCode && error.details?.runtimeCode === kernelCode);
  }
});

test('blender_scene_query forwards V6 kinds, animation samples, and preserves item/relation fields', async t => {
  const richItem = { stableId: 'part_query', name: 'QueryPart', frameCurrent: 4, animationSamples: [{ frame: 4 }], geometryNodes: [{ nodeGroupName: 'scatter' }], physics: [{ type: 'CLOTH' }],
    materialSlots: [{ principledPresent: true }], materialSlotCount: 1, emptySlotCount: 0, principledPresent: true, smoothRatio: 0.75, smoothRatioMethod: 'face-count',
    nodeCount: 5, materialFingerprint: 'a'.repeat(64), imageTextures: [{ imageExists: false }], imageTexturesTruncated: false,
    bboxWorld: { min: [0, 0, 0], max: [1, 1, 1] } };
  const relation = { support: { 'part_query|obj_base': null }, contains: { 'obj_base|part_query': true }, evidence: { method: 'world-aabb', toleranceM: 0.002 }, limitations: ['envelope-only'] };
  const f = await fixture(t, { queries: { default: { items: [richItem], frameCurrent: 4, frameStart: 1, frameEnd: 20, fps: 24, sampleFramesApplied: [4], sampleFramesClamped: false, relations: relation, truncated: false } } });
  for (const kind of ['nodes', 'animation', 'physics']) {
    const result = await f.invoke('blender_scene_query', { action: 'query', targetId: f.record.targetId, generation: f.record.generation, kind,
      ...(kind === 'animation' ? { sampleFrames: [4] } : {}), ...(kind === 'nodes' ? { relations: true } : {}) });
    assert.equal(result.items[0].geometryNodes[0].nodeGroupName, 'scatter');
    assert.equal(result.items[0].physics[0].type, 'CLOTH'); assert.equal(result.items[0].materialSlotCount, 1);
    assert.equal(result.items[0].imageTextures[0].imageExists, false); assert.equal(result.frameCurrent, 4);
    assert.equal(result.relations.support['part_query|obj_base'], null);
    if (kind === 'animation') assert.deepEqual(f.calls.at(-1).payload.sampleFrames, [4]);
  }
  console.log(`V6 query return: ${JSON.stringify((await f.invoke('blender_scene_query', { action: 'query', targetId: f.record.targetId, generation: f.record.generation, kind: 'nodes', relations: true })))}`);
});

test('blender_reference_analyze whitebox_v2 publishes mask/edge evidence and calibrated anchors', async t => {
  const f = await fixture(t); f.addArtifact('art_whitebox_v6', imageBytes());
  const args = { action: 'analyze', profile: 'whitebox_v2', references: [{ sourceId: 'src_whitebox', artifactId: 'art_whitebox_v6' }],
    anchors: [{ sourceId: 'src_whitebox', p1: [0.1, 0.1], p2: [0.9, 0.1], lengthMeters: 1.6 }] };
  const result = await f.invoke('blender_reference_analyze', args);
  assert.equal(result.profile, 'whitebox_v2'); assert.equal(result.status, 'calibrated-planar');
  assert.ok(result.calibration.metersPerPixel > 0 && result.calibration.widthMeters > 0 && result.calibration.heightMeters > 0);
  assert.ok(result.mask.foregroundPixels > 0 && result.edges.edgePixels > 0 && result.elapsedMs >= 0);
  const report = [...f.artifacts.values()].find(artifact => artifact.mediaType === 'application/json');
  const parsed = JSON.parse(report.bytes.toString('utf8'));
  assert.equal(parsed.profile, 'whitebox_v2'); assert.equal(typeof parsed.results[0].result.mask.artifactId, 'string');
  const storedMask = f.artifacts.get(parsed.results[0].result.mask.artifactId);
  const storedEdges = f.artifacts.get(parsed.results[0].result.edges.artifactId);
  assert.equal(storedMask.mediaType, 'application/x-dsh-blender-mask'); assert.equal(storedEdges.mediaType, 'application/x-dsh-blender-edges');
  assert.equal(storedMask.bytes.length, 32 * 32); assert.ok(storedEdges.bytes.length > 0);
  console.log(`V6 whitebox_v2 return: ${JSON.stringify(result)}`);
});

test('whitebox_v2 without anchors stays explicitly undecidable', async t => {
  const f = await fixture(t); f.addArtifact('art_whitebox_no_anchor', imageBytes());
  const result = await f.invoke('blender_reference_analyze', { action: 'analyze', profile: 'whitebox_v2', references: [{ sourceId: 'src_shape', artifactId: 'art_whitebox_no_anchor' }] });
  assert.equal(result.status, 'undecidable'); assert.equal(result.calibration.status, 'undecidable');
  assert.ok(result.undecidable.length > 0);
});

test('whitebox_v2 decodes VP8L and preserves VP8 lossy unavailability', async t => {
  const f = await fixture(t);
  f.addArtifact('art_webp_vp8l', Buffer.from('UklGRh4AAABXRUJQVlA4TBEAAAAvB8ABAAfQrUZ0uf+BiOh/AAA=', 'base64'));
  const webpBytes = Buffer.from('UklGRh4AAABXRUJQVlA4TBEAAAAvB8ABAAfQrUZ0uf+BiOh/AAA=', 'base64');
  const decodedImage = normalizeReferenceImage(webpBytes);
  assert.deepEqual([decodedImage.widthPx, decodedImage.heightPx], [8, 8]);
  for (let p = 0; p < decodedImage.pixels.length; p += 4) assert.deepEqual([...decodedImage.pixels.subarray(p, p + 4)], [17, 91, 203, 255]);
  const decoded = await f.invoke('blender_reference_analyze', { action: 'analyze', profile: 'whitebox_v2', references: [{ sourceId: 'src_vp8l', artifactId: 'art_webp_vp8l' }] });
  assert.equal(decoded.profile, 'whitebox_v2'); assert.equal(decoded.status, 'undecidable');
  const frozen = [...f.artifacts.values()].find(artifact => artifact.mediaType === 'application/json');
  const decodedReport = JSON.parse(frozen.bytes.toString('utf8')).results[0].result;
  assert.deepEqual([decodedReport.widthPx, decodedReport.heightPx], [8, 8]);
  const storedMask = f.artifacts.get(decodedReport.mask.artifactId);
  assert.equal(storedMask.mediaType, 'application/x-dsh-blender-mask'); assert.equal(storedMask.bytes.length, 8 * 8);

  f.addArtifact('art_webp_vp8_lossy', Buffer.from('UklGRjwAAABXRUJQVlA4IDAAAAAwAQCdASoIAAgAAUAmJaAAA3AA/vCbQ//+LQ/t5/wa3Nf//uyf//bJ//9sn/uEAAA=', 'base64'));
  await assert.rejects(f.invoke('blender_reference_analyze', { action: 'analyze', profile: 'whitebox_v2', references: [{ sourceId: 'src_vp8', artifactId: 'art_webp_vp8_lossy' }] }),
    error => error.code === 'ALGORITHM_UNAVAILABLE' && Boolean(error.details?.reason));
});
