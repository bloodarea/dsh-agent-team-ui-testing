// Independent Blender GUI hand-shape acceptance and visual evidence.
// Run: node tests/acceptance/blender-v7-hand-shape.mjs
import assert from 'node:assert/strict';
import { appendFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/index.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const outDir = join(root, 'output/blender-v7/hand-shape');
mkdirSync(outDir, { recursive: true });
const runDir = join(outDir, `run-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const workspaceKey = `v7-hand-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceRoot: root, workspaceId: workspaceKey, owner: workspaceKey };
const abort = new AbortController();
const launches = [];
const artifactStore = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: r => r.authorizeStore?.(r) ?? false });
const viewport = createBlenderViewport({
  blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe',
  commandTimeoutMs: 180000,
  workspaceRoot: root,
  spawnProcess(executable, args, options) {
    assert.ok(!args.includes('--background'), 'Visible GUI required');
    const child = spawn(executable, args, options);
    launches.push({ executable, args, pid: child.pid });
    child.stdout?.on('data', b => appendFileSync(join(runDir, 'runtime.stdout.log'), b));
    child.stderr?.on('data', b => appendFileSync(join(runDir, 'runtime.stderr.log'), b));
    return child;
  },
});
const entry = createBlenderEnvironmentEntry({ viewport, artifactStore, resolveContext: async () => context });
const tools = new Map(entry.tools.map(tool => [tool.name, tool]));
let live;
let sequence = 0;
const invoke = async (name, args) => tools.get(name).execute(args, { signal: abort.signal });
const bound = () => ({ targetId: live.targetId, generation: live.generation });
async function script(label, code) {
  const result = await invoke('blender_scene_apply', {
    action: 'apply', ...bound(),
    ops: [{ opId: 'script.exec', stepId: `hand_${label}_${++sequence}`,
      args: { code: 'import bpy\nimport dsh_blender_kit as kit\n' + code,
        allowUnmanaged: true, limits: { timeoutMs: 120000, maxTriangles: 2000000 } } }],
  });
  assert.equal(result.effectState, 'committed', `${label} must commit`);
  return result;
}
async function query(ids) {
  const result = await invoke('blender_scene_query', {
    action: 'query', ...bound(), kind: 'mesh', ids, includeUnmanaged: true,
    evaluated: true, meshSource: 'evaluated', limit: 100,
  });
  assert.equal(result.data.truncated, false);
  return result.data.items;
}
async function capture(label, preset) {
  await invoke('blender_view', { action: 'preset', ...bound(), preset });
  await invoke('blender_view', { action: 'focus', ...bound(), targets: ['V7HandBody'], padding: 0.35 });
  await invoke('blender_view', { action: 'set', ...bound(), changes: {
    projection: 'ORTHO', location: [0.90, 0.0, 1.38], distance: 0.32,
    overlays: { showOverlays: false },
  } });
  const frame = await viewport.frame({ input: [], size: [1000, 700], editors: [] }, abort.signal, workspaceKey, undefined, root);
  const png = frame.png ?? frame;
  assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  const path = join(outDir, `${label}.png`);
  writeFileSync(path, png);
  return { label, path, bytes: png.length };
}
async function captureSheet() {
  await invoke('blender_view', { action: 'focus', ...bound(), targets: ['V7HandBody'], padding: 0.35 });
  await invoke('blender_view', { action: 'set', ...bound(), changes: {
    projection: 'ORTHO', location: [0.90, 0.0, 1.38], distance: 0.32,
    overlays: { showOverlays: false },
  } });
  const result = await invoke('blender_capture', { action: 'capture', ...bound(), source: 'inspection_sheet',
    views: ['front', 'right', 'top', 'iso_3_4'], layout: '2x2', shading: 'SOLID',
    size: { width: 1000, height: 700 }, budget: { maxTotalPixels: 4000000, maxOutputBytes: 16000000 } });
  const artifact = await artifactStore.get({ workspaceId: workspaceKey, actor: workspaceKey,
    authorizeStore: () => true, artifactId: result.data.artifactId });
  const path = join(outDir, 'hand-inspection-sheet.png');
  writeFileSync(path, artifact.bytes);
  return { path, bytes: artifact.bytes.length, ...result.data };
}
const report = { taskId: 'V7-W3-FIX-HAND', workspaceKey, runDir, launches, captures: [], topology: null, metrics: null };
try {
  const startup = await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey, undefined, root);
  writeFileSync(join(runDir, 'startup.png'), startup.png ?? startup);
  live = (await invoke('blender_project', { action: 'list' })).data.projects[0].live;
  assert.notEqual(viewport.status(workspaceKey).pid, 42228, 'must not use shared instance');
  await invoke('blender_view', { action: 'set', ...bound(), changes: { workspace: 'modeling', shading: 'SOLID', overlays: { showOverlays: false } } });
  await script('build', `
for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj, do_unlink=True)
body = kit.character.build_organic_base(height=1.75, name='V7HandBody')
body.color = (.58, .31, .19, 1)
assert abs(body.dimensions.z - 1.75) < 0.00001
`);
  const [body] = await query(['V7HandBody']);
  report.topology = { vertices: body.vertices, triangles: body.triangles, looseParts: body.looseParts,
    nonManifoldEdges: body.nonManifoldEdges, smoothRatio: body.smoothRatio, bboxWorld: body.bboxWorld };
  assert.equal(body.looseParts, 1);
  assert.equal(body.nonManifoldEdges, 0);
  assert.equal(body.smoothRatio, 1);
  await script('measure', `
body = bpy.data.objects['V7HandBody']
verts = list(body.data.vertices)
anchors = {key: tuple(value) for key, value in body['kit.anchors'].items()}
h = 1.75
side = 'L'
sign = 1
wrist_x = anchors['wrist.' + side][0]
centre_z = anchors['wrist.' + side][2]
def band(x0, half):
    return [v.co for v in verts if abs(v.co.x - x0) <= half]
def span_y(rows):
    return max((abs(v.y) for v in rows), default=0)
def span_z(rows):
    return max((v.z for v in rows), default=0) - min((v.z for v in rows), default=0)
forearm = band(wrist_x - .030*h, .010*h)
wrist = band(wrist_x - .008*h, .004*h)
palm = [v.co for v in verts if wrist_x + .010*h <= v.co.x <= wrist_x + .092*h]
finger_specs = [
    (wrist_x + .103*h, -.030*h, centre_z - .008*h, .040*h, .011*h, .014*h),
    (wrist_x + .103*h, 0.000*h, centre_z + .002*h, .046*h, .011*h, .014*h),
    (wrist_x + .103*h, .030*h, centre_z + .009*h, .037*h, .011*h, .014*h),
]
finger_hits = 0
for centre_x, centre_y, centre_z_i, radius_x, radius_y, radius_z in finger_specs:
    hits = [v.co for v in verts if abs(v.co.x-centre_x) <= radius_x*.55 and abs(v.co.y-centre_y) <= radius_y*1.5 and abs(v.co.z-centre_z_i) <= radius_z*1.5]
    finger_hits += bool(hits)
print('V7HAND|' + '|'.join(str(round(x, 6)) for x in (span_y(forearm), span_y(wrist), span_y(palm), span_z(palm), finger_hits)), flush=True)
`);
  const stdout = readFileSync(join(runDir, 'runtime.stdout.log'), 'utf8');
  const line = stdout.split(/\r?\n/).find(item => item.startsWith('V7HAND|'));
  assert.ok(line, 'hand metric marker missing');
  const [forearmDepth, wristDepth, palmDepth, palmThickness, fingerHits] = line.slice('V7HAND|'.length).split('|').map(Number);
  report.metrics = { forearmDepth, wristDepth, palmDepth, palmThickness, fingerHits };
  assert.ok(wristDepth < forearmDepth, 'wrist must be narrower than forearm');
  assert.ok(palmDepth > wristDepth * 1.35, 'palm must regain depth');
  assert.ok(palmThickness > 0.06, 'palm must have visible volume');
  assert.equal(fingerHits, 3, 'three finger groups must be present');
  report.captures.push(await capture('hand-front', 'front'));
  report.captures.push(await capture('hand-right', 'right'));
  report.captures.push(await capture('hand-top', 'top'));
  report.captures.push(await captureSheet());
  report.status = 'PASS';
} catch (error) {
  report.status = 'FAIL';
  report.error = { code: error.code, message: error.message, stack: error.stack };
  process.exitCode = 1;
} finally {
  if (live) {
    try { await script('cleanup', `
for obj in list(bpy.data.objects):
    if obj.name.startswith('V7HandBody'):
        bpy.data.objects.remove(obj, do_unlink=True)
assert not any(obj.name.startswith('V7HandBody') for obj in bpy.data.objects)
`); } catch (error) { report.cleanupError = { code: error.code, message: error.message }; process.exitCode = 1; }
  }
  report.finishedAt = new Date().toISOString();
  writeFileSync(join(runDir, 'report.json'), JSON.stringify(report, null, 2));
  writeFileSync(join(outDir, 'latest-report.json'), JSON.stringify(report, null, 2));
  await viewport.dispose();
  await entry.dispose();
  console.log(JSON.stringify(report, null, 2));
}
