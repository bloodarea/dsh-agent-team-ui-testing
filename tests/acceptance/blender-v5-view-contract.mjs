import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { createBlenderCoordinator } from '../../targets/three-d/environment.js';
import { createBlenderCapture, createBlenderTools } from '../../targets/three-d/tools.js';
import { encodeRgbaPng } from '../../targets/three-d/spec/index.js';

function fixture({ workspace = 'modeling', shading = 'SOLID', duplicateFrames = false } = {}) {
  let view = { workspace, shading, rotation: [1, 0, 0, 0], distance: 8, projection: 'PERSP' };
  const calls = [];
  const png = encodeRgbaPng(16, 16, new Uint8Array(16 * 16 * 4).fill(255));
  const viewport = {
    status: () => ({ connection: { connected: true, runtimeGeneration: 'a'.repeat(32) } }),
    async command(request) {
      calls.push(structuredClone(request));
      if (request.op === 'view.get') return { view: structuredClone(view) };
      if (request.op === 'view.set') Object.assign(view, structuredClone(request.payload.changes));
      return { view: structuredClone(view) };
    },
    async frame() {
      const pixels = new Uint8Array(16 * 16 * 4).fill(255);
      pixels[0] = calls.filter(call => call.op === 'view.preset').length;
      return { png: duplicateFrames ? png : encodeRgbaPng(16, 16, pixels), workspace: view.workspace, shading: view.shading };
    },
  };
  const artifactStore = {
    async put({ bytes }) {
      return { artifactId: 'fixture_capture', sha256: createHash('sha256').update(bytes).digest('hex') };
    },
  };
  const capture = createBlenderCapture({ getViewport: () => viewport, getArtifactStore: () => artifactStore });
  const context = { workspaceKey: 'workspace:view-contract', owner: 'fixture-session', projectPath: 'fixture.blend' };
  return {
    calls,
    capture: options => capture({ targetId: 'target_fixture', generation: 1, source: 'live', size: { width: 16, height: 16 }, ...options }, context),
  };
}

function viewFixture() {
  let view = {
    workspace: 'modeling', shading: 'SOLID',
    overlays: { showWireframes: false, showFaceOrientation: false, showOverlays: true, showAxis: true, showStats: false },
    rotation: [1, 0, 0, 0], location: [0, 0, 0], distance: 8, projection: 'PERSP',
  };
  const calls = [];
  const context = { workspaceKey: 'workspace:view-contract', owner: 'fixture-session' };
  const viewport = {
    status: () => ({ connection: { connected: true, runtimeGeneration: 'a'.repeat(32) } }),
    async command(request) {
      calls.push(structuredClone(request));
      if (request.op === 'view.set') {
        const changes = request.payload.changes;
        view = { ...view, ...structuredClone(changes), overlays: { ...view.overlays, ...structuredClone(changes.overlays ?? {}) } };
      }
      return structuredClone(view);
    },
  };
  const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
  const record = coordinator.record(context);
  const tools = new Map(createBlenderTools({ getViewport: () => viewport, coordinator,
    resolveContext: async () => context }).map(tool => [tool.name, tool]));
  return {
    calls, record,
    invoke: (name, args) => tools.get(name).execute(args),
  };
}

test('view.get returns all five overlay flags', async () => {
  const f = viewFixture();
  const result = await f.invoke('blender_view', { action: 'get', targetId: f.record.targetId, generation: f.record.generation });
  assert.deepEqual(result.data.view.overlays, {
    showWireframes: false, showFaceOrientation: false, showOverlays: true, showAxis: true, showStats: false,
  });
});

test('view.set accepts showAxis and showStats and reads them back', async () => {
  const f = viewFixture();
  const result = await f.invoke('blender_view', {
    action: 'set', targetId: f.record.targetId, generation: f.record.generation,
    changes: { overlays: { showAxis: false, showStats: true } },
  });
  assert.equal(result.data.view.overlays.showAxis, false);
  assert.equal(result.data.view.overlays.showStats, true);
  assert.deepEqual(f.calls.at(-1).payload.changes, { overlays: { showAxis: false, showStats: true } });
});

test('capture live returns workspace and shading from its frame response', async () => {
  const f = fixture({ workspace: 'modeling', shading: 'MATERIAL' });
  const result = await f.capture({ source: 'live' });
  assert.equal(result.workspace, 'modeling');
  assert.equal(result.shading, 'MATERIAL');
  assert.equal(f.calls.some(call => call.op === 'view.get'), false, 'frame metadata avoids an extra view.get round trip');
});

test('inspection_sheet refuses duplicate pixels even when all frame metadata is valid', async () => {
  const f = fixture({ duplicateFrames: true });
  await assert.rejects(f.capture({ source: 'inspection_sheet', shading: 'MATERIAL' }),
    error => (error.details?.requestedCode ?? error.code) === 'BLENDER_FRAME_FAILED'
      && error.details.frameCount === 4 && error.details.uniqueFrameCount === 1);
  assert.equal(f.calls.at(-1).payload.changes.shading, 'SOLID');
});

test('inspection_sheet records the shading used for every captured view', async () => {
  const f = fixture({ workspace: 'modeling', shading: 'SOLID' });
  const result = await f.capture({ source: 'inspection_sheet', shading: 'MATERIAL' });
  assert.equal(result.views.length, 4);
  assert.deepEqual(result.views.map(view => view.shading), ['MATERIAL', 'MATERIAL', 'MATERIAL', 'MATERIAL']);
  assert.equal(result.shading, 'MATERIAL');
});
