import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createBlenderCoordinator } from '../../targets/three-d/environment.js';
import { createBlenderTools } from '../../targets/three-d/tools.js';

const commonSchema = JSON.parse(readFileSync(new URL('../../schemas/blender/tools/v1/common.schema.json', import.meta.url), 'utf8'));

function fixture() {
  let view = {
    workspace: 'modeling', shading: 'SOLID',
    overlays: { showWireframes: false, showFaceOrientation: false, showOverlays: true, showAxis: true, showStats: false },
    rotation: [1, 0, 0, 0], location: [0, 0, 0], distance: 8, projection: 'CAMERA',
  };
  const calls = [];
  const context = { workspaceKey: 'workspace:view-camera', owner: 'fixture-session' };
  const viewport = {
    status: () => ({ connection: { connected: true, runtimeGeneration: 'a'.repeat(32) } }),
    async command(request) {
      calls.push(structuredClone(request));
      if (request.op === 'view.set') view = { ...view, ...structuredClone(request.payload.changes) };
      return structuredClone(view);
    },
  };
  const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
  const record = coordinator.record(context);
  const tools = new Map(createBlenderTools({ getViewport: () => viewport, coordinator,
    resolveContext: async () => context }).map(tool => [tool.name, tool]));
  return { calls, record, invoke: (name, args) => tools.get(name).execute(args) };
}

test('projection schema includes lowercase camera and preserves existing values', () => {
  assert.deepEqual(commonSchema.$defs.projection.enum,
    ['perspective', 'orthographic', 'camera', 'PERSP', 'ORTHO', 'CAMERA']);
});

test('blender_view get and set accept CAMERA projection and return lowercase camera', async () => {
  const f = fixture();
  const live = { targetId: f.record.targetId, generation: f.record.generation };
  const before = await f.invoke('blender_view', { action: 'get', ...live });
  assert.equal(before.data.view.projection, 'camera');

  const set = await f.invoke('blender_view', { action: 'set', ...live, changes: { projection: 'camera' } });
  assert.equal(set.data.view.projection, 'camera');
  assert.equal(f.calls.at(-1).op, 'view.set');
  assert.equal(f.calls.at(-1).payload.changes.projection, 'CAMERA');

  const after = await f.invoke('blender_view', { action: 'get', ...live });
  assert.equal(after.data.view.projection, 'camera');
});

test('projection rejects malformed uppercase CAMERA with trailing whitespace before dispatch', async () => {
  const f = fixture();
  const live = { targetId: f.record.targetId, generation: f.record.generation };
  const beforeCalls = f.calls.length;
  await assert.rejects(f.invoke('blender_view', { action: 'set', ...live, changes: { projection: 'CAMERA ' } }), error => {
    assert.equal(error.code, 'SCHEMA_INVALID');
    assert.equal(error.details.effectState, 'none');
    return true;
  });
  assert.equal(f.calls.length, beforeCalls, 'invalid projection must be rejected before viewport dispatch');
});
