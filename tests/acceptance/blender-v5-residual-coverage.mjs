// Real Blender GUI residual acceptance. Run: node tests/acceptance/blender-v5-residual-coverage.mjs
// Only the unique runs directory is written; no mocks, product edits, or --background.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdirSync, readFileSync, writeFileSync, appendFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';
import { setTimeout as delay } from 'node:timers/promises';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';

const taskId = 'V5-W12-RESIDUAL-COVERAGE';
const root = fileURLToPath(new URL('../../', import.meta.url));
const runDir = join(root, 'tests/acceptance/runs', `v5-residual-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const save = (name, value) => writeFileSync(join(runDir, name), JSON.stringify(value, null, 2));
const log = text => { console.log(text); appendFileSync(join(runDir, 'output.log'), text + '\n'); };
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const errorInfo = error => ({ code: error.code, message: error.message, details: error.details, stack: error.stack });
const abort = new AbortController();
const timer = setTimeout(() => abort.abort(new Error('Residual acceptance deadline exceeded')), 600000);
const workspaceKey = `v5-residual-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceRoot: root, workspaceId: workspaceKey, owner: `residual-${process.pid}` };
const launches = [], results = [], defects = [];
const viewport = createBlenderViewport({
  blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe', commandTimeoutMs: 90000,
  spawnProcess(executable, args, options) {
    assert.ok(!args.includes('--background'));
    const child = spawn(executable, args, options);
    launches.push({ executable, args, pid: child.pid }); save('launches.json', launches);
    child.stdout?.on('data', bytes => appendFileSync(join(runDir, 'runtime.stdout.log'), bytes));
    child.stderr?.on('data', bytes => appendFileSync(join(runDir, 'runtime.stderr.log'), bytes));
    child.on('close', (code, signal) => save(`process-${child.pid}-closed.json`, { code, signal }));
    return child;
  },
});
const entry = createBlenderEnvironmentEntry({ viewport, resolveContext: async () => context });
const tools = new Map(entry.tools.map(tool => [tool.name, tool]));
let sequence = 0, stepSequence = 0, live, identity, fatal;
const persist = () => save('report.json', { taskId, runDir, workspaceKey, identity, results, defects, fatal });
async function receipt(kind, request, fn) {
  abort.signal.throwIfAborted();
  if (identity) {
    const status = viewport.status(workspaceKey);
    assert.equal(status.pid, identity.pid);
    assert.equal(status.connection.runtimeGeneration, identity.runtimeGeneration);
  }
  const id = `${kind}-${++sequence}`, started = Date.now();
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
    save(`${id}.json`, { request, elapsedMs: Date.now() - started, value });
    return value;
  } catch (error) { save(`${id}.json`, { request, elapsedMs: Date.now() - started, error: errorInfo(error) }); throw error; }
}
const invoke = (name, args) => receipt('tool', { name, args }, () => tools.get(name).execute(args, { signal: abort.signal }));
const command = (op, payload = {}) => receipt('cmd', { op, payload }, () => viewport.command({ id: `residual-${sequence}`, targetId: workspaceKey, generation: 1, op, payload }, abort.signal, workspaceKey));
const query = () => invoke('blender_scene_query', { action: 'query', ...live, kind: 'full', includeUnmanaged: true, limit: 1000 }).then(value => value.data.items);
const named = (items, name) => { const item = items.find(row => row.name === name); assert.ok(item, `Missing ${name}`); return item; };
const stable = (items, stableId) => { const item = items.find(row => row.stableId === stableId); assert.ok(item, `Missing ${stableId}`); return item; };
const op = (opId, args) => ({ opId, stepId: `residual_${++stepSequence}`, args });
const apply = ops => invoke('blender_scene_apply', { action: 'apply', ...live, mode: 'apply', ops });
async function script(code) {
  const value = await apply([op('script.exec', { code, limits: { timeoutMs: 90000 } })]);
  assert.equal(value.effectState, 'committed'); return value;
}
async function check(id, expected_contract, fn) {
  const start = sequence + 1;
  try {
    const observation = await fn();
    results.push({ id, expected_contract, observation, evidence_ids: [start, sequence], counterexamples: [], verdict: 'PASS' });
    log(`PASS ${id}: ${JSON.stringify(observation)}`);
  } catch (error) {
    results.push({ id, expected_contract, error: errorInfo(error), evidence_ids: [start, sequence], verdict: 'FAIL' });
    log(`FAIL ${id}: ${error.code || error.name}: ${error.message}`);
  }
  persist();
}
async function rejection(fn, message) {
  let error;
  try { await fn(); } catch (caught) { error = caught; }
  assert.ok(error, 'Expected rejection');
  assert.match(error.message, message);
  return errorInfo(error);
}
function hashReceipt(value, stableId) {
  if (!value || typeof value !== 'object') return null;
  if (value.stableId === stableId && /^[a-f0-9]{64}$/.test(value.contentHash || '')) return value.contentHash;
  for (const child of Object.values(value)) { const found = hashReceipt(child, stableId); if (found) return found; }
  return null;
}
const geometry = item => ({ name: item.name, vertices: item.vertices, triangles: item.triangles, bboxWorld: item.bboxWorld, nonManifoldEdges: item.nonManifoldEdges, hasNormalsFlipped: item.hasNormalsFlipped });
const sceneId = 'scn_residual';
const createMesh = (id, index) => op('mesh.primitive', { sceneId, stableId: id, shape: { kind: 'box', size: [index + 1, 1, 1] } });
const remove = (id, hash) => op('object.remove', { sceneId, stableId: id, expectedManagedHash: hash, cascadeIds: [] });

try {
  const probe = await viewport.probe(); save('probe.json', probe); assert.equal(probe.version, '5.3.0');
  const initial = await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey);
  const initialPng = initial.png || initial; writeFileSync(join(runDir, 'initial.png'), initialPng);
  const hello = await command('hello'); save('hello.json', hello);
  assert.equal(hello.version, '5.3.0'); assert.equal(hello.capabilities.kit, true);
  const status = viewport.status(workspaceKey);
  identity = { pid: status.pid, runtimeGeneration: status.connection.runtimeGeneration, version: hello.version };
  save('identity.json', identity);
  live = (await invoke('blender_project', { action: 'list' })).data.projects[0].live;
  assert.ok(live.targetId && live.generation);
  save('sources.json', Object.fromEntries(['targets/three-d/dsh_blender_kit/geo.py', 'targets/three-d/dsh_blender_kit/qa.py', 'targets/three-d/agent_runtime.py', 'targets/three-d/tools.js', 'targets/three-d/runtime.js'].map(path => [path, digest(readFileSync(join(root, path)))])));

  // Required order: kit functions first, then project/file and removal paths.
  await check('KIT-TORUS', 'make_torus returns 24x12 vertices, 576 triangles and radius-derived bounds', async () => {
    await script('import dsh_blender_kit as kit\nobj = kit.geo.make_torus(major_radius=1.5, minor_radius=0.25, major_segments=24, minor_segments=12, name="ResidualTorus", location=(4,0,1))');
    const item = named(await query(), 'ResidualTorus');
    assert.equal(item.vertices, 288); assert.equal(item.triangles, 576);
    const dimensions = item.bboxWorld.dimensions;
    [3.5, 3.5, 0.5].forEach((expected, axis) => assert.ok(Math.abs(dimensions[axis] - expected) < 1e-5));
    assert.equal(item.nonManifoldEdges, 0); assert.equal(item.hasNormalsFlipped, false);
    return geometry(item);
  });
  await check('KIT-NORMALS', 'recalc_normals_outside repairs an intentionally inward closed box', async () => {
    await script('import dsh_blender_kit as kit\nobj = kit.geo.make_box((2,2,2), name="ResidualNormals", location=(0,4,1))\nobj.data.flip_normals()\nobj.data.update()');
    const before = named(await query(), 'ResidualNormals');
    assert.equal(before.hasNormalsFlipped, true); assert.equal(before.nonManifoldEdges, 0);
    await script('import bpy\nimport dsh_blender_kit as kit\nobj = bpy.data.objects["ResidualNormals"]\nkit.qa.recalc_normals_outside(obj)');
    const after = named(await query(), 'ResidualNormals');
    assert.equal(after.hasNormalsFlipped, false); assert.equal(after.nonManifoldEdges, 0);
    assert.equal(after.vertices, 8); assert.equal(after.triangles, 12);
    return { before: geometry(before), after: geometry(after), function: 'kit.qa.recalc_normals_outside(obj)' };
  });

  const blendPath = join(runDir, 'overwrite-boundary.blend');
  const safePath = relative(root, blendPath).replaceAll('\\', '/');
  let beforeHash;
  await check('SAVEAS-INITIAL', 'saveAs creates a nonempty real blend with independently matching disk digest', async () => {
    const value = await invoke('blender_project', { action: 'saveAs', ...live, path: safePath });
    assert.equal(value.effectState, 'committed'); assert.equal(value.data.project.saved, true);
    const bytes = statSync(blendPath).size; assert.ok(bytes > 0);
    beforeHash = digest(readFileSync(blendPath));
    assert.equal(value.data.fileHash, beforeHash); assert.equal(value.data.project.sha256, beforeHash);
    return { path: safePath, bytes, sha256: beforeHash };
  });
  await check('SAVEAS-REFUSAL', 'saveAs without overwrite refuses a nonempty existing blend and preserves all bytes', async () => {
    assert.ok(beforeHash, 'Initial save required');
    await script('import dsh_blender_kit as kit\nkit.geo.make_box((3,2,1), name="ResidualSaveChange", location=(0,0,5))');
    const error = await rejection(() => invoke('blender_project', { action: 'saveAs', ...live, path: safePath }), /overwrite/i);
    const afterHash = digest(readFileSync(blendPath)); assert.equal(afterHash, beforeHash);
    assert.equal(error.code, 'PROJECT_CONFLICT');
    assert.equal(error.details.runtimeCode, 'OVERWRITE_REQUIRED');
    return { error, bytes: statSync(blendPath).size, beforeHash, afterHash, unchanged: true };
  });
  await check('SAVEAS-OVERWRITE', 'saveAs overwrite:true commits changed scene bytes and matching SHA-256 receipts', async () => {
    assert.ok(beforeHash, 'Initial save required');
    const value = await invoke('blender_project', { action: 'saveAs', ...live, path: safePath, overwrite: true });
    assert.equal(value.effectState, 'committed'); assert.equal(value.data.project.saved, true);
    const afterHash = digest(readFileSync(blendPath)); assert.notEqual(afterHash, beforeHash);
    assert.equal(value.data.fileHash, afterHash); assert.equal(value.data.project.sha256, afterHash);
    return { path: safePath, beforeHash, afterHash, bytes: statSync(blendPath).size, receiptHash: value.data.fileHash };
  });

  await check('REMOVE-SINGLE', 'wrong hash refuses without deletion; correct hash commits deletion', async () => {
    const id = 'part_residual_single';
    const created = await apply([createMesh(id, 0)]); const hash = hashReceipt(created, id); assert.ok(hash, 'Missing mutation contentHash');
    const before = stable(await query(), id);
    const wrongHash = hash === '0'.repeat(64) ? '1'.repeat(64) : '0'.repeat(64);
    const error = await rejection(() => apply([remove(id, wrongHash)]), /hash mismatch/);
    assert.equal(error.code, 'SEMANTIC_INVALID');
    const retained = stable(await query(), id); assert.deepEqual(retained, before);
    const deleted = await apply([remove(id, hash)]); assert.equal(deleted.effectState, 'committed');
    assert.ok(!(await query()).some(item => item.stableId === id));
    return { stableId: before.stableId, hash, hashSource: 'mesh.primitive scene.apply step contentHash; scene.query exposes identity/geometry but no contentHash', wrongHash, error, retained: true, deleted: true };
  });
  await check('REMOVE-BATCH', 'all three batch targets independently reject mismatched hashes, then all correct hashes delete three objects', async () => {
    const ids = ['part_residual_a', 'part_residual_b', 'part_residual_c'];
    const created = await apply(ids.map((id, index) => createMesh(id, index + 1)));
    const hashes = ids.map(id => { const hash = hashReceipt(created, id); assert.ok(hash); return hash; });
    assert.equal(new Set(hashes).size, 3);
    const before = (await query()).filter(item => ids.includes(item.stableId)); assert.equal(before.length, 3);
    const probes = [];
    // Put the mismatched target first to isolate each guard without relying on rollback of a preceding delete.
    for (let index = 0; index < ids.length; index++) {
      const order = [index, ...ids.map((_, i) => i).filter(i => i !== index)];
      const wrongHash = hashes[(index + 1) % ids.length];
      const error = await rejection(() => apply(order.map(i => remove(ids[i], i === index ? wrongHash : hashes[i]))), /hash mismatch/);
      assert.equal(error.code, 'SEMANTIC_INVALID');
      const after = (await query()).filter(item => ids.includes(item.stableId)); assert.deepEqual(after, before);
      probes.push({ stableId: ids[index], expectedHash: hashes[index], suppliedWrongHash: wrongHash, error, retainedCount: after.length });
    }
    const removed = await apply(ids.map((id, index) => remove(id, hashes[index]))); assert.equal(removed.effectState, 'committed');
    const remaining = (await query()).filter(item => ids.includes(item.stableId)); assert.equal(remaining.length, 0);
    return { hashes: Object.fromEntries(ids.map((id, i) => [id, hashes[i]])), hashSource: 'scene.apply step contentHash; scene.query confirms identity and existence', mismatchProbes: probes, deletedCount: 3, remainingCount: remaining.length };
  });
  await command('view.focus', { targets: ['ResidualTorus', 'ResidualNormals'] });
  const final = await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey);
  const png = final.png || final; writeFileSync(join(runDir, 'final.png'), png);
  save('final.png.json', { sha256: digest(png), bytes: png.length, width: png.readUInt32BE(16), height: png.readUInt32BE(20), identity });
} catch (error) { fatal = errorInfo(error); log(`FATAL: ${error.message}`); }
finally {
  clearTimeout(timer);
  try { await entry.dispose(); await viewport.dispose(); } catch (error) { fatal ??= errorInfo(error); }
  const exitCode = fatal || results.length !== 7 || results.some(item => item.verdict !== 'PASS') ? 1 : 0;
  save('report.json', { taskId, runDir, workspaceKey, identity, results, defects, fatal, coverage: exitCode ? 'partial' : 'full', exitCode });
  log(`Artifacts: ${runDir}`); log(`Results: ${results.filter(item => item.verdict === 'PASS').length}/${results.length}; defects=${defects.length}; exitCode=${exitCode}`);
  process.exitCode = exitCode;
}
