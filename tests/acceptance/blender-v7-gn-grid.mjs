// Real Blender regression for single-axis spacing and explicit centering.
// Run with: node tests/acceptance/blender-v7-gn-grid.mjs
import assert from 'node:assert/strict';
import { appendFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/index.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const outDir = join(root, 'output/blender-v7/gn-grid');
mkdirSync(outDir, { recursive: true });
const runDir = join(outDir, `run-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const workspaceKey = `v7-gn-grid-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceRoot: root, workspaceId: workspaceKey, owner: workspaceKey };
const abort = new AbortController();
const launches = [];
const artifactStore = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: request => request.authorizeStore?.(request) ?? false });
const viewport = createBlenderViewport({
  blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe',
  commandTimeoutMs: 180000,
  workspaceRoot: root,
  spawnProcess(executable, args, options) {
    assert.ok(!args.includes('--background'), 'A visible independent Blender GUI is required');
    const child = spawn(executable, args, options);
    launches.push({ executable, args, pid: child.pid });
    child.stdout?.on('data', bytes => appendFileSync(join(runDir, 'runtime.stdout.log'), bytes));
    child.stderr?.on('data', bytes => appendFileSync(join(runDir, 'runtime.stderr.log'), bytes));
    return child;
  },
});
const entry = createBlenderEnvironmentEntry({ viewport, artifactStore, resolveContext: async () => context });
const tools = new Map(entry.tools.map(tool => [tool.name, tool]));
let live;
let sequence = 0;
const invoke = async (name, args) => {
  const value = await tools.get(name).execute(args, { signal: abort.signal });
  writeFileSync(join(runDir, `tool-${++sequence}.json`), JSON.stringify({ name, args, value }, null, 2));
  return value;
};
const bound = () => ({ targetId: live.targetId, generation: live.generation });
async function script(label, code) {
  const result = await invoke('blender_scene_apply', {
    action: 'apply', mode: 'apply', ...bound(),
    ops: [{ opId: 'script.exec', opVersion: 1, stepId: `grid_${label}`, args: {
      code: ['import bpy', 'import dsh_blender_kit as kit', code].join(String.fromCharCode(10)),
      allowUnmanaged: true, limits: { timeoutMs: 120000, maxTriangles: 2000000 },
    } }],
  });
  assert.equal(result.effectState, 'committed', `${label} must commit`);
  return result;
}
async function query() {
  const result = await invoke('blender_scene_query', {
    action: 'query', ...bound(), kind: 'mesh', ids: ['V7GNGridArray'],
    includeUnmanaged: true, evaluated: true, meshSource: 'evaluated', limit: 100,
  });
  assert.equal(result.data.truncated, false);
  const item = result.data.items.find(row => row.name === 'V7GNGridArray');
  assert.ok(item, 'scene_query must return the grid object');
  return item;
}
async function saveTopPng() {
  await invoke('blender_view', { action: 'preset', ...bound(), preset: 'top' });
  await invoke('blender_view', { action: 'focus', ...bound(), targets: ['V7GNGridArray'], padding: 1.15 });
  await invoke('blender_view', { action: 'set', ...bound(), changes: {
    projection: 'ORTHO', overlays: { showOverlays: false }, shading: 'SOLID',
  } });
  const frame = await viewport.frame({ input: [], size: [1000, 700], editors: [] }, abort.signal, workspaceKey, undefined, root);
  const png = frame.png ?? frame;
  assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  const path = join(outDir, 'gn-grid-top.png');
  writeFileSync(path, png);
  return { path, bytes: png.length, captureSource: 'live viewport after top preset' };
}

let fatal = null;
try {
  const startup = await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey, undefined, root);
  writeFileSync(join(runDir, 'startup.png'), startup.png ?? startup);
  const projects = await invoke('blender_project', { action: 'list' });
  live = projects.data.projects[0]?.live;
  assert.ok(live?.targetId && live?.generation, 'Independent Blender target must be bound');
  await invoke('blender_project', { action: 'new', ...bound(), keepDefaultObjects: false });
  await invoke('blender_view', { action: 'set', ...bound(), changes: {
    workspace: 'modeling', shading: 'SOLID', overlays: { showOverlays: false },
  } });

  await script('build-array-and-bbox-observer', `
source = kit.geo.make_box((1.4, 1.0, 0.2), name='V7GNGridArray')
kit.gn.grid_array(source, (4, 3, 1), (2.0, 1.5, 0.0))
# Verify the lightweight recipe emitted 12 real object instances before adding
# a downstream realization stage used only to make scene_query mesh bounds observable.
depsgraph = bpy.context.evaluated_depsgraph_get()
instance_count = sum(1 for row in depsgraph.object_instances
                     if row.is_instance and row.parent is not None and row.parent.original == source)
assert instance_count == 12, 'Expected 4 x 3 instances, got ' + str(instance_count)
print('V7_GN_GRID_INSTANCES|' + str(instance_count), flush=True)

# grid_array intentionally keeps instances unrealized. A separate observer-only
# modifier converts their evaluated extent to mesh geometry for scene_query.
observer = bpy.data.node_groups.new('V7 GN Grid Bounds Observer', 'GeometryNodeTree')
observer.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
observer.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
group_in = observer.nodes.new('NodeGroupInput')
group_out = observer.nodes.new('NodeGroupOutput')
realize = observer.nodes.new('GeometryNodeRealizeInstances')
observer.links.new(group_in.outputs['Geometry'], realize.inputs['Geometry'])
observer.links.new(realize.outputs['Geometry'], group_out.inputs['Geometry'])
observer_mod = source.modifiers.new(name='V7 GN Grid Bounds Observer', type='NODES')
observer_mod.node_group = observer
`);
  const item = await query();
  const expectedMin = [-3.7, -2.0, -0.1];
  const expectedMax = [3.7, 2.0, 0.1];
  assert.ok(item.bboxWorld?.min && item.bboxWorld?.max, 'scene_query must return evaluated world bounds');
  for (let axis = 0; axis < 3; axis++) {
    assert.ok(Math.abs(item.bboxWorld.min[axis] - expectedMin[axis]) < 1e-4,
      `bbox min axis ${axis}: expected ${expectedMin[axis]}, got ${item.bboxWorld.min[axis]}`);
    assert.ok(Math.abs(item.bboxWorld.max[axis] - expectedMax[axis]) < 1e-4,
      `bbox max axis ${axis}: expected ${expectedMax[axis]}, got ${item.bboxWorld.max[axis]}`);
  }
  assert.ok(item.vertices >= 96, `Realized 12 boxes should expose at least 96 vertices, got ${item.vertices}`);
  const screenshot = await saveTopPng();
  const report = { status: 'PASS', taskId: 'V7-W3-FIX-GRID', workspaceKey, runDir,
    blenderPid: launches[0]?.pid ?? null, instances: 12, bboxWorld: item.bboxWorld,
    meshVertices: item.vertices, screenshot, note: 'Bounds query uses a separate observer-only Realize Instances modifier; grid_array remains instanced.' };
  writeFileSync(join(outDir, 'report.json'), JSON.stringify(report, null, 2));
  console.log(JSON.stringify(report, null, 2));
} catch (error) {
  fatal = error;
  const report = { status: 'FAIL', taskId: 'V7-W3-FIX-GRID', workspaceKey, runDir,
    blenderPid: launches[0]?.pid ?? null, error: { code: error.code ?? error.name, message: error.message, stack: error.stack } };
  writeFileSync(join(outDir, 'report.json'), JSON.stringify(report, null, 2));
  console.error(JSON.stringify(report, null, 2));
} finally {
  try { await entry.dispose(); } catch (error) { fatal ??= error; }
  try { await viewport.dispose(); } catch (error) { fatal ??= error; }
}
if (fatal) process.exitCode = 1;
