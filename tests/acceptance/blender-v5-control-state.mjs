import test from 'node:test';
import assert from 'node:assert/strict';
import { createBlenderCoordinator } from '../../targets/three-d/environment.js';
import { createBlenderTools } from '../../targets/three-d/tools.js';

function fixture() {
  const context = { workspaceKey: 'workspace:control-state', owner: 'fixture-session' };
  const calls = [];
  const kernel = { paused: false, lastInputAt: 0 };
  const controlState = () => kernel.paused ? 'paused' : Date.now() - kernel.lastInputAt < 300 ? 'interacting' : 'idle';
  const viewport = {
    status: () => ({ connection: { connected: true, runtimeGeneration: 'a'.repeat(32), hello: { version: '5.3.0' } } }),
    async command(request) {
      calls.push(structuredClone(request));
      if (request.op === 'control.state') {
        kernel.paused = request.payload.paused;
        return { paused: kernel.paused };
      }
      if (request.op === 'control.status') return { checkpoints: [] };
      if (request.op === 'view.get') {
        return { workspace: 'layout', shading: 'SOLID', overlays: { showWireframes: false, showFaceOrientation: false, showOverlays: true },
          rotation: [1, 0, 0, 0], location: [0, 0, 0], distance: 10, projection: 'PERSP', viewRevision: 0,
          humanControlState: controlState() };
      }
      throw new Error(`Unexpected mocked Blender op: ${request.op}`);
    },
  };
  const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
  const record = coordinator.record(context);
  const tools = createBlenderTools({ getViewport: () => viewport, coordinator, resolveContext: async () => context });
  const invoke = (name, args) => tools.find(tool => tool.name === name).execute(args);
  const live = { targetId: record.targetId, generation: record.generation };
  return { calls, kernel, invoke, live };
}

test('view.get reports interacting after recent non-empty human input', async () => {
  const f = fixture();
  f.kernel.lastInputAt = Date.now(); // mock viewport.apply_request recording a recent input frame
  const result = await f.invoke('blender_view', { action: 'get', ...f.live });
  assert.equal(result.data.view.humanControlState, 'interacting');
});

test('view.get reports paused and writes are rejected with CONTROL_PAUSED', async () => {
  const f = fixture();
  const paused = await f.invoke('blender_control', { action: 'pause', ...f.live });
  assert.equal(paused.data.status, 'paused');
  assert.deepEqual(f.calls.map(call => call.op), ['control.state']);
  const view = await f.invoke('blender_view', { action: 'get', ...f.live });
  assert.equal(view.data.view.humanControlState, 'paused');
  await assert.rejects(f.invoke('blender_view', { action: 'set', ...f.live, changes: { rotation: [1, 0, 0, 0] } }), error => {
    assert.equal(error.code, 'CONTROL_PAUSED');
    assert.equal(error.retryable, false);
    return true;
  });
});

test('view.get reports idle when no recent input or pause exists', async () => {
  const f = fixture();
  const result = await f.invoke('blender_view', { action: 'get', ...f.live });
  assert.equal(result.data.view.humanControlState, 'idle');
});

test('status reports paused control state separately from available lease state', async () => {
  const f = fixture();
  await f.invoke('blender_control', { action: 'pause', ...f.live });
  const result = await f.invoke('blender_control', { action: 'status', resource: 'scene', ...f.live });
  assert.equal(result.data.status, 'paused');
  assert.equal(result.data.humanControlState, 'paused');
  assert.equal(result.data.leaseState, 'available');
  assert.equal(result.data.paused, true);
  assert.ok(!(result.data.status === 'available' && result.data.paused));
});
