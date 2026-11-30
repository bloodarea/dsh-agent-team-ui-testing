// Real Blender GUI rollback probe: project.new -> GLB -> sheets -> three edits -> rollback.
// Default: minimal path. --remodel --rollback-only: original full remodel, unchanged,
// with raw kernel receipts captured to prove the exact undoAttempts count.
import assert from 'node:assert/strict';
import { mkdirSync, writeFileSync, appendFileSync, readFileSync } from 'node:fs';
import childProcess, { spawn } from 'node:child_process';
import { syncBuiltinESMExports } from 'node:module';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/index.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const runDir = join(root, 'tests/acceptance/runs', `blender-v5-undo-context-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const save = (name, data) => writeFileSync(join(runDir, name), JSON.stringify(data, null, 2));
const abort = new AbortController();
const workspaceKey = `undo-context-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceRoot: root, owner: workspaceKey, workspaceId: workspaceKey };
const viewport = createBlenderViewport({
  blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe', commandTimeoutMs: 90000,
  spawnProcess(executable, args, options) {
    assert.ok(!args.includes('--background'));
    const child = spawn(executable, args, options);
    child.stdout?.on('data', data => appendFileSync(join(runDir, 'runtime.stdout.log'), data));
    child.stderr?.on('data', data => appendFileSync(join(runDir, 'runtime.stderr.log'), data));
    save('launch.json', { executable, args, pid: child.pid });
    return child;
  },
});
const artifactStore = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: r => r.authorizeStore?.(r) ?? false });
const entry = createBlenderEnvironmentEntry({ viewport, artifactStore, resolveContext: async () => context });
const tools = new Map(entry.tools.map(t => [t.name, t]));
let live, grantId, sequence = 0, fatal;
async function invoke(name, args, allowFailure = false) {
  let result;
  try {
    result = await tools.get(name).execute(args, { signal: abort.signal });
  } catch (error) {
    result = { ok: false, error: { code: error.code, message: error.message, details: error.details }, effectState: error.details?.effectState };
    save(`tool-${++sequence}.json`, { name, args, result });
    if (!allowFailure) throw error;
    return result;
  }
  save(`tool-${++sequence}.json`, { name, args, result });
  if (!allowFailure) assert.equal(result.ok, true, JSON.stringify(result.error));
  return result;
}
async function query() {
  return (await invoke('blender_scene_query', { action: 'query', kind: 'full', ...live, includeUnmanaged: true, evaluated: true, limit: 1000, cursor: '0' })).data.items;
}
async function sheet(name) {
  const r = await invoke('blender_capture', { action: 'capture', ...live, grantId, source: 'inspection_sheet', layout: '2x2', views: ['front','right','top','iso_3_4'], shading: 'MATERIAL', resolution: { width: 960, height: 540 }, timeoutMs: 30000 });
  const stored = await artifactStore.get({ workspaceId: workspaceKey, actor: context.owner, authorizeStore: () => true, artifactId: r.data.artifactId });
  writeFileSync(join(runDir, name), stored.bytes);
}
async function script(label, targets, code) {
  return invoke('blender_scene_apply', { action: 'apply', ...live, ops: [{ opId: 'script.exec', stepId: label, args: { code, allowUnmanaged: true, targetObjects: targets, rollbackOnError: true, limits: { timeoutMs: 30000, maxTriangles: 20000 } } }] });
}
const signature = objects => objects.map(({name, stableId, type, location, scale, bboxWorld, vertices, triangles, materialSlots}) => ({name, stableId, type, location, scale, bboxWorld, vertices, triangles, materialSlots})).sort((a,b) => a.name.localeCompare(b.name));
try {
  if (process.argv.includes('--remodel')) {
    const originalSpawn = childProcess.spawn;
    childProcess.spawn = (...args) => {
      const child = originalSpawn(...args);
      child.stdout?.on('data', data => appendFileSync(join(runDir, 'remodel.stdout.log'), data));
      child.stderr?.on('data', data => appendFileSync(join(runDir, 'remodel.stderr.log'), data));
      return child;
    };
    syncBuiltinESMExports();
    try {
      await import('./blender-v5-target-remodel.mjs');
    } finally {
      childProcess.spawn = originalSpawn;
      syncBuiltinESMExports();
    }
    assert.ok(!process.exitCode, 'original remodel must pass');
    const receipts = readFileSync(join(runDir, 'remodel.stdout.log'), 'utf8').split('\n')
      .filter(line => line.startsWith('DSH_VIEWPORT command '))
      .map(line => JSON.parse(line.slice('DSH_VIEWPORT command '.length)))
      .filter(reply => reply.ok && reply.result?.restored);
    assert.equal(receipts.length, 1, 'one rollback receipt required');
    assert.equal(receipts[0].result.undoAttempts, 3, 'stop at the first matching content digest');
    save('verdict.json', { status: 'PASS', outcome: 'remodel-restored', ...receipts[0].result });
  } else {
  await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey);
  live = (await invoke('blender_project', { action: 'list' })).data.projects[0].live;
  grantId = (await invoke('blender_control', { action: 'status', resource: 'scene', ...live })).data.challenge?.grantId;
  await invoke('blender_project', { action: 'new', ...live, keepDefaultObjects: false });
  live = (await invoke('blender_project', { action: 'list' })).data.projects.at(-1).live;
  await invoke('blender_project', { action: 'import', ...live, format: 'glb', path: join(root, 'tests/acceptance/runs/target-prop-2026-11-27T13-17-11-172Z-39696/desk-lamp.glb') });
  const before = await query(); save('before.json', before);
  assert.equal(before.filter(o => o.type === 'MESH').length, 9);
  await invoke('blender_view', { action: 'focus', ...live, targets: before.map(o => o.name), padding: 0.8 });
  await sheet('baseline.png');
  const cp = (await invoke('blender_control', { action: 'checkpoint', ...live, label: 'Undo context baseline' })).data;
  await script('shade', ['LampShade'], "import bpy\nshade = bpy.data.objects['LampShade']\nshade.scale.x *= 1.3\nshade.scale.y *= 1.3");
  await script('paint', ['LampPost'], "import bpy\nimport dsh_blender_kit as kit\npost = bpy.data.objects['LampPost']\npaint = kit.material.pbr_painted(name='UndoRedPaint', base_color=(0.65,0.015,0.01), metallic=0.0, roughness=0.28, coat=0.6, wear=0.0)\npost.data.materials.clear()\npost.data.materials.append(paint)");
  await script('plate', ['LampBase'], "import dsh_blender_kit as kit\nplate = kit.geo.make_box(size=(0.045,0.018,0.003), name='LampNameplate', location=(-0.035,-0.025,0.0415))\nbrass = kit.material.pbr_metal(name='UndoBrass', base_color=(0.55,0.28,0.06), metallic=1.0, roughness=0.3)\nplate.data.materials.append(brass)\nkit.uv.smart_uv_project([plate], angle_limit=66.0, island_margin=0.02)");
  await sheet('modified.png');
  const modified = await query(); save('modified.json', modified);
  assert.equal(modified.filter(o => o.type === 'MESH').length, 10);
  const result = await invoke('blender_control', { action: 'rollback', ...live, checkpointId: cp.checkpointId }, true);
  save('rollback.json', result);
  const after = await query(); save('after.json', after);
  if (result.ok) {
    assert.deepEqual(signature(after), signature(before));
    save('verdict.json', { status: 'PASS', outcome: 'restored', meshes: 9 });
  } else {
    assert.equal(result.error.code, 'CAPABILITY_UNAVAILABLE');
    assert.equal(result.effectState, 'none');
    assert.deepEqual(signature(after), signature(modified));
    save('verdict.json', { status: 'PASS', outcome: 'capability-unavailable', unchanged: true });
  }
  }
} catch (error) {
  fatal = { message: error.message, code: error.code, stack: error.stack }; save('fatal.json', fatal); process.exitCode = 1;
} finally {
  await viewport.dispose(); await entry.dispose();
  console.log(JSON.stringify({ runDir, fatal: fatal ?? null }));
}
