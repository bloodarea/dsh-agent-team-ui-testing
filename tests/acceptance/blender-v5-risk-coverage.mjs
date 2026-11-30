// Real Blender 5.3 GUI risk coverage. Run: node tests/acceptance/blender-v5-risk-coverage.mjs
// Isolated workspace; no mocks, product changes, or --background Blender launch.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdirSync, writeFileSync, appendFileSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';
import { setTimeout as delay } from 'node:timers/promises';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const runDir = join(root, 'tests/acceptance/runs', `v5-risk-coverage-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const save = (name, value) => writeFileSync(join(runDir, name), JSON.stringify(value, null, 2));
const log = text => { console.log(text); appendFileSync(join(runDir, 'output.log'), text + '\n'); };
const digest = value => createHash('sha256').update(typeof value === 'string' || Buffer.isBuffer(value) ? value : JSON.stringify(value)).digest('hex');
const errorInfo = error => ({ code: error.code, message: error.message, details: error.details, stack: error.stack });
const abort = new AbortController();
const timeoutMs = Number(process.env.BLENDER_V5_TIMEOUT_MS || 600000);
assert.ok(Number.isFinite(timeoutMs) && timeoutMs > 0);
const timer = setTimeout(() => abort.abort(new Error('Risk coverage deadline exceeded')), timeoutMs);
const workspaceKey = `v5-risk-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceRoot: root, owner: `risk-${process.pid}`, workspaceId: workspaceKey };
const launches = [];
const viewport = createBlenderViewport({
  blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe', commandTimeoutMs: 90000,
  spawnProcess(executable, args, options) {
    assert.ok(!args.includes('--background'));
    const child = spawn(executable, args, options);
    launches.push({ executable, args, pid: child.pid }); save('launches.json', launches);
    child.stdout?.on('data', chunk => appendFileSync(join(runDir, 'runtime.stdout.log'), chunk));
    child.stderr?.on('data', chunk => appendFileSync(join(runDir, 'runtime.stderr.log'), chunk));
    child.on('close', (code, signal) => save(`process-${child.pid}-closed.json`, { code, signal }));
    return child;
  },
});
const entry = createBlenderEnvironmentEntry({ viewport, resolveContext: async () => context });
const tools = new Map(entry.tools.map(tool => [tool.name, tool]));
const results = [], timings = [], checkpoints = [];
let sequence = 0, live, identity, fatal, started = false;
const sameRuntime = () => {
  if (!identity) return;
  const status = viewport.status(workspaceKey);
  assert.equal(status.pid, identity.pid); assert.equal(status.connection.runtimeGeneration, identity.runtimeGeneration);
};
async function receipt(kind, request, fn) {
  sameRuntime(); abort.signal.throwIfAborted();
  const id = `${kind}-${++sequence}`, begin = performance.now();
  try {
    const until = Date.now() + 90000;
    let value;
    for (;;) {
      try { value = await fn(); break; }
      catch (error) {
        if (error.code !== 'BLENDER_BUSY' || Date.now() >= until) throw error;
        await delay(20, undefined, { signal: abort.signal });
      }
    }
    const elapsedMs = Math.round((performance.now() - begin) * 1000) / 1000;
    save(`${id}.json`, { request, elapsedMs, value });
    timings.push({ evidence: `${id}.json`, elapsedMs, op: request.op ?? request.name });
    return value;
  } catch (error) { save(`${id}.json`, { request, elapsedMs: performance.now() - begin, error: errorInfo(error) }); throw error; }
}
const cmd = (op, payload = {}) => receipt('cmd', { op, payload }, () => viewport.command({ id: `risk-${sequence}`, targetId: workspaceKey, generation: 1, op, payload }, abort.signal, workspaceKey));
const invoke = (name, args) => receipt('tool', { name, args }, () => tools.get(name).execute(args, { signal: abort.signal }));
const query = args => invoke('blender_scene_query', { action: 'query', ...live, kind: 'scene', limit: 100, ...args }).then(value => value.data);
const script = code => cmd('script.exec', { code });
async function check(id, expected_contract, fn) {
  const firstReceipt = sequence + 1, begin = performance.now();
  try { const observation = await fn(); results.push({ id, expected_contract, verdict: 'PASS', observation, evidence_ids: [firstReceipt, sequence], elapsedMs: performance.now() - begin }); log(`PASS ${id}: ${JSON.stringify(observation)}`); }
  catch (error) { results.push({ id, expected_contract, verdict: 'FAIL', error: errorInfo(error), evidence_ids: [firstReceipt, sequence], elapsedMs: performance.now() - begin }); log(`FAIL ${id}: ${error.code ?? error.name}: ${error.message}`); }
  save('report.json', { taskId: 'V5-W11-RISK-COVERAGE', runDir, results, timings, checkpoints });
}
async function snapshotProbe() {
  const value = await cmd('scene.query', { kind: 'scene', ids: ['RiskCheckpointProbe'], limit: 100 });
  const object = value.objects[0]; assert.ok(object);
  return { location: object.location, digest: digest(value.objects), object };
}
async function capture(name) {
  const value = await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey);
  const png = value.png || value;
  assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  writeFileSync(join(runDir, name + '.png'), png); save(name + '.json', { sha256: digest(png), bytes: png.length });
}
save('sources-before.json', Object.fromEntries(['targets/three-d/runtime.js', 'targets/three-d/environment.js', 'targets/three-d/tools.js', 'targets/three-d/agent_runtime.py', 'targets/three-d/viewport.py'].map(path => [path, digest(readFileSync(join(root, path)))])));
try {
  assert.equal(viewport.status(workspaceKey).state, 'cold');
  const coldControl = await invoke('blender_control', { action: 'status', resource: 'scene' });
  assert.deepEqual(coldControl.data.checkpoints, []); assert.equal(launches.length, 0);
  save('cold-control-status.json', coldControl);
  const probe = await viewport.probe(); save('probe.json', probe); assert.equal(probe.version, '5.3.0');
  await capture('initial');
  const hello = await cmd('hello'); assert.ok(hello.capabilities.kit); assert.ok(hello.supportedOps.includes('control.checkpoint'));
  identity = { pid: viewport.status(workspaceKey).pid, runtimeGeneration: viewport.status(workspaceKey).connection.runtimeGeneration, version: probe.version };
  save('identity.json', identity);
  live = (await invoke('blender_project', { action: 'list' })).data.projects[0].live;
  save('capabilities.json', await invoke('blender_capabilities', { action: 'status' }));
  started = true;
  await cmd('project.lifecycle', { action: 'new', keepDefaults: false });
  await script('kit.geo.make_box(size=(1, 1, 1), name="RiskCheckpointProbe", location=(0, 0, 0))');
  // Both script.exec and scene.apply push checkpoints BEFORE mutation. Collect 11 such
  // checkpoints and one explicit checkpoint AFTER mutation 11: exactly 12 distinct states.
  // No extra explicit checkpoints are inserted between automatic checkpoints.
  for (let index = 1; index <= 11; index++) {
    const before = await snapshotProbe();
    const value = await script(`bpy.data.objects["RiskCheckpointProbe"].location.x = ${index}`);
    const after = await snapshotProbe(); assert.equal(after.location[0], index);
    checkpoints.push({ index, checkpointId: value.checkpointId, source: 'script.exec automatic pre-write checkpoint', expectedX: index - 1, sceneDigest: before.digest });
  }
  const finalSnapshot = await snapshotProbe();
  const explicit = (await invoke('blender_control', { action: 'checkpoint', ...live, label: 'risk checkpoint 12' })).data;
  checkpoints.push({ index: 12, checkpointId: explicit.checkpointId, source: 'control.checkpoint', expectedX: 11, sceneDigest: finalSnapshot.digest });
  save('checkpoints-created.json', checkpoints);
  await check('checkpoint.distinct-states', '12 unique checkpoint IDs and distinct independently read scene digests', async () => {
    assert.equal(new Set(checkpoints.map(cp => cp.checkpointId)).size, 12); assert.equal(new Set(checkpoints.map(cp => cp.sceneDigest)).size, 12);
    return { count: 12, uniqueIds: 12, uniqueSceneDigests: 12, method: '11 automatic pre-write checkpoints plus one explicit final checkpoint; setup checkpoint predates the tested sequence' };
  });
  await check('checkpoint.status-list', 'control status exposes only checkpoints 3 through 12', async () => {
    const value = (await invoke('blender_control', { action: 'status', ...live, resource: 'scene' })).data; save('checkpoint-status.json', value);
    assert.ok(Array.isArray(value.checkpoints), `status.checkpoints missing; observed keys: ${Object.keys(value).join(', ')}`);
    const ids = value.checkpoints.map(cp => typeof cp === 'string' ? cp : cp.checkpointId);
    assert.deepEqual(ids, checkpoints.slice(2).map(cp => cp.checkpointId));
    assert.ok(value.checkpoints.every(cp => typeof cp.label === 'string' && !('digest' in cp) && !('objectCount' in cp)));
    return { retained: ids.length, ids };
  });
  for (const index of [1, 2]) await check(`checkpoint.evicted-${index}`, `Rollback checkpoint ${index} rejects without scene effects`, async () => {
    const before = await snapshotProbe(); let rejected;
    try { await invoke('blender_control', { action: 'rollback', ...live, checkpointId: checkpoints[index - 1].checkpointId }); } catch (error) { rejected = error; }
    const after = await snapshotProbe(); assert.deepEqual(after, before);
    assert.equal(rejected?.code, 'REVISION_CONFLICT');
    assert.equal(rejected.details?.runtimeCode, 'CHECKPOINT_NOT_FOUND');
    assert.equal(rejected.category, 'state'); assert.equal(rejected.retryable, false);
    assert.equal(rejected.details?.effectState, 'none');
    return { checkpointId: checkpoints[index - 1].checkpointId, code: rejected.code, unchangedDigest: after.digest, runtimeAlive: true };
  });
  // Descending membership checks preserve older checkpoints and prove all ten retained IDs.
  for (const cp of checkpoints.slice(2).reverse()) await check(`checkpoint.retained-${cp.index}`, `Rollback retained checkpoint ${cp.index} restores x=${cp.expectedX}`, async () => {
    const result = (await invoke('blender_control', { action: 'rollback', ...live, checkpointId: cp.checkpointId })).data;
    const after = await snapshotProbe(); assert.equal(result.status, 'rolled_back'); assert.equal(after.location[0], cp.expectedX); assert.equal(after.digest, cp.sceneDigest);
    const status = (await invoke('blender_control', { action: 'status', ...live, resource: 'scene' })).data;
    assert.deepEqual(status.checkpoints.map(item => item.checkpointId), checkpoints.slice(2, cp.index).map(item => item.checkpointId));
    return { checkpointId: cp.checkpointId, status: result.status, restoredX: after.location[0], restoredDigest: after.digest };
  });
  log('Checkpoint phase finished; beginning 300-object scene.');
  await cmd('project.lifecycle', { action: 'new', keepDefaults: false });
  assert.deepEqual((await invoke('blender_control', { action: 'status', ...live, resource: 'scene' })).data.checkpoints, []);
  const objectCount = 300, batchSizes = [];
  for (let offset = 0; offset < objectCount; offset += 32) {
    const ops = Array.from({ length: Math.min(32, objectCount - offset) }, (_, n) => {
      const index = offset + n;
      return { opId: 'script.exec', opVersion: 1, stepId: `step_b${index}`, args: { code: `kit.geo.make_box(size=(1, 1, 1), name="RiskBox${String(index).padStart(3, '0')}", location=(${index % 20 * 2}, ${Math.floor(index / 20) * 2}, 0.5))` } };
    });
    const value = await invoke('blender_scene_apply', { action: 'apply', ...live, mode: 'apply', ops });
    assert.equal(value.data.status, 'committed'); batchSizes.push(ops.length); log(`Created ${offset + ops.length}/${objectCount} boxes`);
  }
  let allIds;
  await check('scene.three-pages', '300 objects in three non-overlapping 100-item pages; cursors and truncation agree', async () => {
    const pages = []; let cursor;
    for (let n = 0; n < 3; n++) { const page = await query({ ...(cursor ? { cursor } : {}) }); pages.push(page); assert.equal(page.items.length, 100); cursor = page.nextCursor; assert.equal(page.truncated, n < 2); if (n < 2) assert.ok(cursor); else assert.equal(cursor, null); }
    allIds = pages.flatMap(page => page.items.map(object => object.stableId));
    assert.equal(new Set(allIds).size, objectCount); assert.equal(allIds.length, objectCount);
    save('scene-three-pages.json', pages); return { objectCount, batchSizes, pages: pages.map(page => ({ count: page.items.length, nextCursor: page.nextCursor, truncated: page.truncated })), uniqueIds: new Set(allIds).size };
  });
  await check('scene.ids', 'ids selects exactly three stable IDs across all three pages', async () => {
    assert.ok(allIds); const ids = [allIds[0], allIds[149], allIds[299]];
    const value = await query({ ids }); assert.deepEqual(value.items.map(object => object.stableId).sort(), ids.slice().sort()); assert.equal(value.truncated, false);
    return { ids, returnedIds: value.items.map(object => object.stableId) };
  });
  // Add two counterexamples only AFTER exact-300 pagination. New script objects are
  // automatically managed, so explicitly mark existing sentinels external in a second call.
  await script('camera = bpy.data.objects.new("RiskExternalCamera", bpy.data.cameras.new("RiskExternalCamera"))\nbpy.context.scene.collection.objects.link(camera)\nlight = bpy.data.objects.new("RiskExternalLight", bpy.data.lights.new("RiskExternalLight", "POINT"))\nbpy.context.scene.collection.objects.link(light)');
  await script('bpy.data.objects["RiskExternalCamera"]["dsh.managed_by"] = "external"\nbpy.data.objects["RiskExternalLight"]["dsh.managed_by"] = "external"');
  await check('scene.mesh-filter', 'kind mesh returns only MESH even when explicit camera/light IDs are included', async () => {
    const pages = []; let cursor;
    do { const page = await query({ kind: 'mesh', ...(cursor ? { cursor } : {}) }); pages.push(page); cursor = page.nextCursor; } while (cursor && pages.length < 5);
    const items = pages.flatMap(page => page.items); const nonMesh = items.filter(object => object.type !== 'MESH');
    const selected = await query({ kind: 'mesh', ids: [allIds[0], 'RiskExternalCamera', 'RiskExternalLight'] });
    save('mesh-filter-observation.json', { totalReturned: items.length, nonMesh, selected });
    assert.equal(nonMesh.length, 0, `kind mesh returned ${JSON.stringify(nonMesh.map(object => ({ name: object.name, type: object.type })))}`);
    assert.equal(items.length, objectCount); assert.equal(cursor, null);
    assert.equal(new Set(items.map(object => object.stableId)).size, objectCount);
    assert.deepEqual(pages.map(page => page.items.length), [100, 100, 100]);
    assert.deepEqual(pages.map(page => page.nextCursor), ['100', '200', null]);
    assert.deepEqual(pages.map(page => page.truncated), [true, true, false]);
    assert.equal(selected.items.length, 1); assert.equal(selected.items[0].stableId, allIds[0]);
    return { totalReturned: items.length, types: [...new Set(items.map(object => object.type))], selectedCount: selected.items.length };
  });
  await check('scene.managed-filter', 'includeUnmanaged false excludes two proven external sentinels and retains 300 managed boxes', async () => {
    const external = await query({ ids: ['RiskExternalCamera', 'RiskExternalLight'], includeUnmanaged: true });
    assert.equal(external.items.length, 2); assert.ok(external.items.every(object => object.managedBy === 'external'));
    const hidden = await query({ ids: ['RiskExternalCamera', 'RiskExternalLight'], includeUnmanaged: false }); assert.equal(hidden.items.length, 0);
    const pages = []; let cursor;
    do { const page = await query({ includeUnmanaged: false, ...(cursor ? { cursor } : {}) }); pages.push(page); cursor = page.nextCursor; } while (cursor && pages.length < 5);
    const items = pages.flatMap(page => page.items); assert.equal(items.length, 300); assert.ok(items.every(object => object.managedBy === 'dsh-agent'));
    return { externalCount: external.items.length, hiddenCount: hidden.items.length, managedCount: items.length };
  });
  await check('scene.evaluated', 'evaluated true returns 100 real meshes and the selected three stable IDs', async () => {
    const first = await query({ kind: 'mesh', evaluated: true, includeUnmanaged: false }); assert.equal(first.items.length, 100); assert.ok(first.items.every(object => object.type === 'MESH' && object.vertices === 8 && object.triangles === 12));
    const ids = [allIds[0], allIds[149], allIds[299]], selected = await query({ ids, evaluated: true, includeUnmanaged: false });
    assert.deepEqual(selected.items.map(object => object.stableId).sort(), ids.slice().sort());
    const fixtureNames = Array.from({ length: 5 }, (_, i) => `RiskBox${String(i).padStart(3, '0')}`);
    await script([
      'for name in ["RiskBox000", "RiskBox001", "RiskBox002", "RiskBox003", "RiskBox004"]:',
      '    obj = bpy.data.objects[name]',
      '    obj.data.materials.clear()',
      '    obj.modifiers.clear()',
      '    for layer in list(obj.data.uv_layers):',
      '        obj.data.uv_layers.remove(layer)',
      'bpy.data.objects["RiskBox000"].data.materials.append(bpy.data.materials.new("RiskMaterial"))',
      'bpy.data.objects["RiskBox001"].data.materials.append(None)',
      'bpy.data.objects["RiskBox001"].modifiers.new("RiskBevel", "BEVEL")',
      'bpy.data.objects["RiskBox002"].data.uv_layers.new(name="RiskUV")',
      'rig = bpy.data.objects.new("RiskArmature", bpy.data.armatures.new("RiskArmature"))',
      'bpy.context.scene.collection.objects.link(rig)',
      'bpy.data.objects["RiskBox003"].parent = rig',
      'bpy.data.objects["RiskBox003"].parent_type = "ARMATURE"',
      'bpy.data.objects["RiskBox004"].modifiers.new("RiskBind", "ARMATURE").object = rig',
    ].join('\n'));
    const selectors = [...fixtureNames, 'RiskExternalCamera', 'RiskExternalLight', 'RiskArmature'];
    const matrix = {};
    for (const [kind, expected] of Object.entries({
      scene: selectors, object: selectors, full: selectors, mesh: fixtureNames,
      material: ['RiskBox000'], modifier: ['RiskBox001', 'RiskBox004'], uv: ['RiskBox002'],
      rig: ['RiskBox003', 'RiskBox004', 'RiskArmature'],
    })) {
      const value = await query({ kind, ids: selectors });
      assert.deepEqual(value.items.map(item => item.name).sort(), [...expected].sort(), `kind=${kind}`);
      assert.equal(value.truncated, false); assert.equal(value.nextCursor, null);
      matrix[kind] = value.items.map(item => item.name);
    }
    save('query-kind-matrix.json', matrix);
    return { firstCount: first.items.length, truncated: first.truncated, nextCursor: first.nextCursor, selectedCount: selected.items.length, vertices: 8, triangles: 12, kindMatrix: matrix };
  });
  await capture('large-scene');
} catch (error) { fatal = errorInfo(error); save('fatal.json', fatal); log(`FATAL ${error.code ?? error.name}: ${error.message}`); }
finally {
  await viewport.dispose(); await entry.dispose(); clearTimeout(timer);
  const sourcePaths = ['targets/three-d/runtime.js', 'targets/three-d/environment.js', 'targets/three-d/tools.js', 'targets/three-d/agent_runtime.py', 'targets/three-d/viewport.py'];
  save('sources-after.json', Object.fromEntries(sourcePaths.map(path => [path, digest(readFileSync(join(root, path)))])));
  const exitCode = !started ? 2 : fatal || results.some(result => result.verdict !== 'PASS') ? 1 : 0;
  const report = { taskId: 'V5-W11-RISK-COVERAGE', runDir, identity, results, timings, checkpoints, fatal, exitCode, objectCount: 300, performanceAssertions: false };
  save('report.json', report); log(`Artifacts: ${runDir}`); log(`Exit code: ${exitCode}`); process.exitCode = exitCode;
}
