import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { createBlenderCoordinator } from '../../targets/three-d/environment.js';
import { createBlenderTools } from '../../targets/three-d/tools.js';
import { encodeRgbaPng } from '../../targets/three-d/spec/index.js';
import { validateToolOutput } from '../../tools/blender/schema.js';

const size = { width: 200, height: 200 };
const png = encodeRgbaPng(size.width, size.height, new Uint8Array(size.width * size.height * 4).fill(255));
const limitation = 'no VIEW_3D region: shading is not observable in this workspace';

function fixture(t, states, { duplicateFrames = false } = {}) {
  const calls = []; const publications = [];
  let active = 0; let presetIndex = -1;
  const viewport = {
    status: () => ({ connection: { connected: true, runtimeGeneration: 'a'.repeat(32), hello: { version: '5.3.0' } } }),
    async command(request) {
      calls.push(structuredClone(request));
      if (request.op === 'view.preset') active = ++presetIndex;
      if (request.op === 'view.get') return structuredClone(states[active].view);
      return {};
    },
    async frame() {
      const pixels = new Uint8Array(size.width * size.height * 4).fill(255);
      pixels[0] = active;
      return { png: presetIndex < 0 || duplicateFrames ? png : encodeRgbaPng(size.width, size.height, pixels), ...states[active].frame };
    },
  };
  const context = { workspaceKey: 'workspace:capture-degraded', owner: 'capture-degraded', projectPath: 'fixture.blend' };
  const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
  t.after(() => coordinator.dispose());
  const record = coordinator.record(context);
  const artifactStore = {
    async put(request) {
      publications.push(request);
      assert.equal(await request.authorizeStore(request), true);
      return { artifactId: 'art_capture_degraded', sha256: createHash('sha256').update(request.bytes).digest('hex') };
    },
  };
  const tool = createBlenderTools({ getViewport: () => viewport, coordinator,
    resolveContext: async () => context, artifactStore }).find(tool => tool.name === 'blender_capture');
  return {
    calls, publications,
    capture: (args = {}) => tool.execute({ action: 'capture', targetId: record.targetId,
      generation: record.generation, source: 'live', size, ...args }, {}),
  };
}

function assertOutput(result) {
  assert.equal(result.ok, true);
  assert.deepEqual(validateToolOutput('blender_capture', result), { valid: true, errors: [] }, 'Ajv validates the full production envelope');
}

for (const workspace of ['compositing', 'rendering']) {
  test(`degraded ${workspace} live capture publishes PNG with truthful metadata and passes Ajv`, async t => {
    const f = fixture(t, [{ frame: { workspace }, view: { workspace, viewAvailable: false } }]);
    const result = await f.capture();
    assertOutput(result);
    assert.equal(result.data.workspace, workspace);
    assert.equal(Object.hasOwn(result.data, 'shading'), false);
    assert.equal(result.data.shadingUnavailable, true);
    assert.deepEqual(result.data.limitations, [limitation]);
    assert.equal(f.publications.length, 1);
    assert.deepEqual(f.publications[0].bytes, png);
    assert.equal(result.data.sha256, createHash('sha256').update(png).digest('hex'));
    t.diagnostic(JSON.stringify({ mock: true, data: result.data, pngPublished: true, ajvValid: true }));
  });
}

test('degraded live capture can read workspace from view.get without inventing shading', async t => {
  const f = fixture(t, [{ frame: {}, view: { view: { workspace: 'compositing' }, viewAvailable: false } }]);
  const result = await f.capture();
  assertOutput(result);
  assert.equal(result.data.workspace, 'compositing');
  assert.equal(result.data.shadingUnavailable, true);
  assert.equal(Object.hasOwn(result.data, 'shading'), false);
});

test('normal live capture retains real frame or view.get shading and no unavailable flags', async t => {
  for (const frame of [{ workspace: 'layout', shading: 'MATERIAL' }, {}]) {
    const f = fixture(t, [{ frame, view: { workspace: 'layout', shading: 'MATERIAL', viewAvailable: true } }]);
    const result = await f.capture();
    assertOutput(result);
    assert.equal(result.data.shading, 'MATERIAL');
    assert.equal(Object.hasOwn(result.data, 'shadingUnavailable'), false);
    assert.equal(Object.hasOwn(result.data, 'limitations'), false);
    assert.deepEqual(f.publications[0].bytes, png);
  }
});

test('inspection sheet refuses a degraded workspace before presets or publication', async t => {
  const f = fixture(t, [
    { frame: { workspace: 'compositing' }, view: { workspace: 'compositing', viewAvailable: false } },
  ]);
  await assert.rejects(f.capture({ source: 'inspection_sheet', views: ['front', 'right'], layout: '1xN', shading: 'MATERIAL' }),
    error => error.code === 'CAPABILITY_UNAVAILABLE'
      && error.details.workspace === 'compositing' && error.details.viewAvailable === false);
  assert.equal(f.calls.some(call => call.op === 'view.preset'), false);
  assert.equal(f.publications.length, 0);
});

test('inspection sheet with real view evidence uses distinct frames and strict per-view schema', async t => {
  const f = fixture(t, Array.from({ length: 2 }, () => ({
    frame: { workspace: 'layout', shading: 'MATERIAL' },
    view: { workspace: 'layout', shading: 'MATERIAL', viewAvailable: true },
  })));
  const result = await f.capture({ source: 'inspection_sheet', views: ['front', 'right'], layout: '1xN', shading: 'MATERIAL' });
  assertOutput(result);
  const normal = result.data.views[0];
  assert.deepEqual(result.data.views.map(view => view.shading), ['MATERIAL', 'MATERIAL']);
  assert.equal(result.data.width, size.width * 2);
  assert.equal(f.publications.length, 1);
  for (const invalidView of [
    { ...normal, shadingUnavailable: true },
    { ...normal, shadingUnavailable: false },
    { ...normal, shading: null },
    { ...normal, shading: undefined },
  ]) {
    const invalid = structuredClone(result);
    invalid.data.views[0] = invalidView;
    assert.equal(validateToolOutput('blender_capture', invalid).valid, false, JSON.stringify(invalidView));
  }
  t.diagnostic(JSON.stringify({ mock: true, data: result.data, pngPublished: true, ajvValid: true }));
});

test('inspection sheet refuses repeated frames even in an available workspace', async t => {
  const f = fixture(t, Array.from({ length: 2 }, () => ({
    frame: { workspace: 'layout', shading: 'SOLID' },
    view: { workspace: 'layout', shading: 'SOLID', viewAvailable: true },
  })), { duplicateFrames: true });
  await assert.rejects(f.capture({ source: 'inspection_sheet', views: ['front', 'right'], layout: '1xN' }),
    error => (error.details?.requestedCode ?? error.code) === 'BLENDER_FRAME_FAILED'
      && error.details.frameCount === 2 && error.details.uniqueFrameCount === 1);
  assert.equal(f.publications.length, 0);
});

test('degraded live capture still fails without a real workspace and publishes nothing', async t => {
  const f = fixture(t, [{ frame: {}, view: { viewAvailable: false } }]);
  await assert.rejects(f.capture(), error => (error.details?.requestedCode ?? error.code) === 'BLENDER_FRAME_FAILED'
    && error.message === 'Live capture did not report its workspace and shading.');
  assert.equal(f.publications.length, 0);
});

test('available or unclassified live views still fail without observed shading', async t => {
  for (const view of [{ workspace: 'layout', viewAvailable: true }, { workspace: 'layout' }]) {
    const f = fixture(t, [{ frame: { workspace: 'layout' }, view }]);
    await assert.rejects(f.capture(), error => (error.details?.requestedCode ?? error.code) === 'BLENDER_FRAME_FAILED');
    assert.equal(f.publications.length, 0);
  }
});
