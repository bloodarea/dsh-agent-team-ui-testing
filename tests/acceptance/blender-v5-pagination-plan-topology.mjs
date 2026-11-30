import test from 'node:test';
import assert from 'node:assert/strict';
import { createBlenderCoordinator } from '../../targets/three-d/environment.js';
import { createBlenderTools } from '../../targets/three-d/tools.js';

function fixture() {
  const context = { workspaceKey: 'workspace:v5-pagination-plan-topology', owner: 'session_pagination' };
  const objects = Array.from({ length: 1500 }, (_, index) => ({ stableId: `obj_fixture_${index}` }));
  Object.assign(objects[0], { vertices: 8, edges: 12, faces: 6, triangles: 1500, nonManifoldEdges: 0, looseParts: 1, hasNormalsFlipped: false, uvLayers: ['UVMap'], activeUvLayer: 'UVMap' });
  const calls = [];
  const viewport = {
    status: () => ({ connection: { connected: true, runtimeGeneration: 'a'.repeat(32), hello: { version: '5.3.0' } } }),
    probe: async () => ({ available: true, compatible: true, version: '5.3.0' }),
    async command(request) {
      calls.push(structuredClone(request));
      if (request.op === 'scene.query') {
        const candidates = request.payload.ids ? objects.filter(item => request.payload.ids.includes(item.stableId)) : objects;
        const offset = Number(request.payload.cursor ?? 0);
        const limit = request.payload.limit;
        const page = candidates.slice(offset, offset + limit);
        const next = offset + page.length;
        return { objects: page, total: candidates.length, truncated: next < candidates.length, nextCursor: next < candidates.length ? String(next) : null };
      }
      if (request.op === 'scene.apply') return { results: request.payload.ops.map(op => ({ opId: op.opId, status: 'applied' })) };
      throw new Error(`Unexpected command: ${request.op}`);
    },
  };
  const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
  const record = coordinator.record(context);
  const status = coordinator.control({ action: 'status', resource: 'scene' }, context, record);
  const lease = coordinator.control({ action: 'acquire', resource: 'scene', grantId: status.challenge.grantId }, context, record);
  const write = { grantId: status.challenge.grantId, leaseId: lease.leaseId, expectControlRevision: lease.controlRevision, expectSceneRevision: record.sceneRevision };
  const artifactStore = { async put() { return { artifactId: 'art_fixture_report' }; } };
  const tools = new Map(createBlenderTools({ getViewport: () => viewport, coordinator, resolveContext: async () => context, artifactStore }).map(tool => [tool.name, tool]));
  const invoke = (args) => tools.get('blender_scene_query').execute(args);
  const live = { targetId: record.targetId, generation: record.generation };
  return { invoke, calls, live, tools, write };
}

test('scene query cursor reaches objects beyond the first 1000 and returns kernel cursor unchanged', async () => {
  const f = fixture();
  const first = await f.invoke({ action: 'query', live: f.live, kind: 'scene', limit: 1000 });
  assert.equal(first.data.items.length, 1000);
  assert.equal(first.data.items[0].stableId, 'obj_fixture_0');
  assert.equal(first.data.items.at(-1).stableId, 'obj_fixture_999');
  assert.equal(first.data.truncated, true);
  assert.equal(first.data.nextCursor, '1000');

  const second = await f.invoke({ action: 'query', live: f.live, kind: 'scene', limit: 1000, cursor: first.data.nextCursor });
  assert.equal(second.data.items.length, 500);
  assert.equal(second.data.items[0].stableId, 'obj_fixture_1000');
  assert.equal(second.data.items.at(-1).stableId, 'obj_fixture_1499');
  assert.equal(second.data.truncated, false);
  assert.equal(second.data.nextCursor, null);
  assert.equal(f.calls[1].payload.cursor, '1000');
});

test('scene apply rejects a wrong planHash and commits with the cached planHash', async () => {
  const f = fixture();
  const ops = [{ opId: 'collection.ensure', opVersion: 1, stepId: 'step_1', args: { sceneId: 'scn_fixture' } }];
  const planned = await f.tools.get('blender_scene_apply').execute({ action: 'apply', mode: 'plan', ...f.live, ops });
  assert.equal(planned.data.status, 'planned');
  assert.match(planned.data.planHash, /^[a-f0-9]{64}$/u);
  const base = { action: 'apply', mode: 'apply', ...f.live, ...f.write, ops, planId: planned.data.planId };
  await assert.rejects(f.tools.get('blender_scene_apply').execute({ ...base, idemKey: 'wrong_hash', planHash: '0'.repeat(64) }), error => error.code === 'PLAN_STALE');
  assert.equal(f.calls.filter(call => call.op === 'scene.apply').length, 0);
  const committed = await f.tools.get('blender_scene_apply').execute({ ...base, idemKey: 'correct_hash', planHash: planned.data.planHash });
  assert.equal(committed.data.status, 'committed');
  assert.equal(committed.data.planHash, planned.data.planHash);
  assert.equal(f.calls.filter(call => call.op === 'scene.apply').length, 1);
});

test('scene apply retains legacy planId-only compatibility when planHash is omitted', async () => {
  const f = fixture();
  const ops = [{ opId: 'collection.ensure', opVersion: 1, stepId: 'step_1', args: { sceneId: 'scn_fixture' } }];
  const planned = await f.tools.get('blender_scene_apply').execute({ action: 'apply', mode: 'plan', ...f.live, ops });
  const committed = await f.tools.get('blender_scene_apply').execute({ action: 'apply', mode: 'apply', ...f.live, ...f.write, idemKey: 'legacy_hash_compat', ops, planId: planned.data.planId });
  assert.equal(committed.data.status, 'committed');
});

test('topology verifies triangle budgets, UV layers and exact triangle counts', async () => {
  const f = fixture();
  const verify = async expected => {
    const result = await f.tools.get('blender_verify').execute({ action: 'verify', source: 'live', ...f.live,
      assertions: [{ id: 'topology', kind: 'topology', subject: 'obj_fixture_0', expected }] });
    return result.data.assertions[0];
  };
  const withinBudget = await verify({ maxTriangles: 2000 });
  assert.equal(withinBudget.status, 'pass');
  assert.equal(withinBudget.actual.triangles, 1500);
  const overBudget = await verify({ maxTriangles: 1200 });
  assert.equal(overBudget.status, 'fail');
  assert.equal(overBudget.actual.triangles, 1500);
  const uvPresent = await verify({ uvLayers: ['UVMap'] });
  assert.equal(uvPresent.status, 'pass');
  assert.deepEqual(uvPresent.actual.uvLayers, ['UVMap']);
  assert.equal(uvPresent.actual.activeUvLayer, 'UVMap');
  const exactTriangles = await verify({ triangles: 1500 });
  assert.equal(exactTriangles.status, 'pass');
});
