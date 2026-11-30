import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { createBlenderCapture } from '../../targets/three-d/tools.js';
import { encodeRgbaPng } from '../../targets/three-d/spec/index.js';

function fixture({ duplicateFrames = false } = {}) {
  const original = { shading: 'SOLID', rotation: [1, 0, 0, 0], distance: 8, projection: 'PERSP' };
  let view = structuredClone(original);
  const calls = []; const frameShadings = [];
  const png = encodeRgbaPng(16, 16, new Uint8Array(16 * 16 * 4).fill(255));
  const viewport = {
    status: () => ({ connection: { connected: true, runtimeGeneration: 'a'.repeat(32) } }),
    async command(request) {
      calls.push(structuredClone(request));
      if (request.op === 'view.get') return { view: structuredClone(view) };
      if (request.op === 'view.set') Object.assign(view, structuredClone(request.payload.changes));
      if (request.op === 'view.preset') view.rotation = [0, 1, 0, 0];
      return { view: structuredClone(view) };
    },
    async frame() {
      frameShadings.push(view.shading);
      const pixels = new Uint8Array(16 * 16 * 4).fill(255);
      pixels[0] = frameShadings.length;
      return { png: duplicateFrames ? png : encodeRgbaPng(16, 16, pixels) };
    },
  };
  const artifactStore = {
    async put({ bytes }) {
      return { artifactId: 'fixture_capture', sha256: createHash('sha256').update(bytes).digest('hex') };
    },
  };
  const capture = createBlenderCapture({ getViewport: () => viewport, getArtifactStore: () => artifactStore });
  const context = { workspaceKey: 'workspace:capture-shading', owner: 'fixture-session', projectPath: 'fixture.blend' };
  return {
    calls, frameShadings, viewport,
    capture: options => capture({ targetId: 'target_fixture', generation: 1, source: 'inspection_sheet', size: { width: 16, height: 16 }, ...options }, context),
  };
}

const viewSets = f => f.calls.filter(call => call.op === 'view.set').map(call => call.payload);

test('inspection_sheet rejects duplicate frames and restores requested shading', async () => {
  const f = fixture({ duplicateFrames: true });
  const before = await f.viewport.command({ op: 'view.get' });
  await assert.rejects(f.capture({ shading: 'MATERIAL' }),
    error => (error.details?.requestedCode ?? error.code) === 'BLENDER_FRAME_FAILED'
      && error.details.frameCount === 4 && error.details.uniqueFrameCount === 1);
  assert.deepEqual(await f.viewport.command({ op: 'view.get' }), before);
  assert.deepEqual(f.frameShadings, Array(4).fill('MATERIAL'));
});

test('inspection_sheet applies requested MATERIAL shading before every frame', async () => {
  const f = fixture();
  await f.capture({ shading: 'MATERIAL' });
  assert.deepEqual(viewSets(f)[0], { changes: { shading: 'MATERIAL' } });
  const applyIndex = f.calls.findIndex(call => call.op === 'view.set');
  const presetIndex = f.calls.findIndex(call => call.op === 'view.preset');
  assert.ok(applyIndex < presetIndex, 'shading is applied before the first view preset');
  assert.deepEqual(f.frameShadings, ['MATERIAL', 'MATERIAL', 'MATERIAL', 'MATERIAL']);
});

test('inspection_sheet restores view.get shading to its pre-capture value', async () => {
  const f = fixture();
  const before = await f.viewport.command({ op: 'view.get' });
  await f.capture({ shading: 'MATERIAL' });
  const after = await f.viewport.command({ op: 'view.get' });
  assert.equal(before.view.shading, 'SOLID');
  assert.equal(after.view.shading, before.view.shading);
  assert.deepEqual(after, before);
  assert.equal(viewSets(f).length, 2, 'requested shading is followed by the existing view restore');
  assert.equal(viewSets(f)[1].changes.shading, 'SOLID');
});

test('inspection_sheet without shading sends only the existing view restore', async () => {
  const f = fixture();
  const before = await f.viewport.command({ op: 'view.get' });
  await f.capture({});
  const after = await f.viewport.command({ op: 'view.get' });
  assert.deepEqual(viewSets(f), [{ changes: before.view }], 'no shading-only view.set is dispatched');
  assert.deepEqual(f.frameShadings, ['SOLID', 'SOLID', 'SOLID', 'SOLID']);
  assert.deepEqual(after, before);
});
