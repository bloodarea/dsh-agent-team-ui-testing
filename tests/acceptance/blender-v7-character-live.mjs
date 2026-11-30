// Reproducible visible Blender 5.3 character API acceptance (independent runtime).
// Run: node tests/acceptance/blender-v7-character-live.mjs
import assert from 'node:assert/strict';
import { appendFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/index.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const verifierAssertions = [
  { id: 'body-closed', kind: 'topology', subject: 'V7OrganicBody', expected: { nonManifoldEdges: 0, looseParts: 1, hasNormalsFlipped: false, maxTriangles: 300000 } },
  // Live verifier observes original mesh: hems are open before SOLIDIFY.
  // Evaluated closure (nonManifoldEdges=0) is asserted by the mesh query above.
  { id: 'garment-base', kind: 'topology', subject: 'V7OrganicGarment', expected: { looseParts: 1, maxTriangles: 300000 } },
  { id: 'body-garment-assembly', kind: 'assembly', subject: 'V7OrganicGarment', reference: 'V7OrganicBody', expected: { support: true, contains: false } },
];
const verifyOnly = process.argv.includes('--verify-only');
const runDir = join(root, 'tests/acceptance/runs', `v7-character-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const save = (name, value) => writeFileSync(join(runDir, name), JSON.stringify(value, null, 2));
const log = message => { console.log(message); appendFileSync(join(runDir, 'output.log'), message + '\n'); };
const workspaceKey = `v7-character-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceRoot: root, workspaceId: workspaceKey, owner: workspaceKey };
const launches = [], results = [], frames = [], measurements = [];
const abort = new AbortController();
const artifactStore = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: r => r.authorizeStore?.(r) ?? false });
const viewport = createBlenderViewport({
  blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe',
  commandTimeoutMs: 180000, workspaceRoot: root,
  spawnProcess(executable, args, options) {
    assert.ok(!args.includes('--background'), 'Visible GUI required');
    const child = spawn(executable, args, options);
    launches.push({ executable, args, pid: child.pid }); save('launches.json', launches);
    child.stdout?.on('data', b => appendFileSync(join(runDir, 'runtime.stdout.log'), b));
    child.stderr?.on('data', b => appendFileSync(join(runDir, 'runtime.stderr.log'), b));
    return child;
  },
});
const entry = createBlenderEnvironmentEntry({ viewport, artifactStore, resolveContext: async () => context });
const tools = new Map(entry.tools.map(t => [t.name, t]));
let live, seq = 0, fatal;
const bound = () => ({ targetId: live.targetId, generation: live.generation });
const errorInfo = e => ({ code: e.code, message: e.message, details: e.details, stack: e.stack });
async function invoke(name, args) {
  const id = ++seq;
  try { const value = await tools.get(name).execute(args, { signal: abort.signal }); save(`tool-${id}.json`, { name, args, value }); return value; }
  catch (e) { save(`tool-${id}.json`, { name, args, error: errorInfo(e) }); throw e; }
}
async function script(label, code) {
  return invoke('blender_scene_apply', { action: 'apply', ...bound(), ops: [{ opId: 'script.exec', stepId: `organic_${++seq}`, args: { code: 'import bpy\nimport dsh_blender_kit as kit\n' + code, allowUnmanaged: true, limits: { timeoutMs: 90000, maxTriangles: 2000000 } } }] });
}
async function query(names, evaluated = true) {
  const value = await invoke('blender_scene_query', { action: 'query', ...bound(), kind: 'mesh', ids: names, includeUnmanaged: true, evaluated, meshSource: evaluated ? 'evaluated' : 'original', limit: 100 });
  assert.equal(value.data.truncated, false); return value.data.items;
}
async function check(id, fn) {
  try { const detail = await fn(); results.push({ id, status: 'PASS', detail }); log(`PASS ${id}`); return detail; }
  catch (e) { results.push({ id, status: 'FAIL', error: errorInfo(e) }); log(`FAIL ${id}: ${e.message}`); throw e; }
}
async function capture(label, targets = ['V7OrganicBody', 'V7OrganicGarment'], view = {}) {
  await invoke('blender_view', { action: 'focus', ...bound(), targets, padding: 1.15 });
  await invoke('blender_view', { action: 'set', ...bound(), changes: { projection: 'ORTHO', distance: 3.1, overlays: { showOverlays: false }, ...view } });
  const value = await invoke('blender_capture', { action: 'capture', ...bound(), source: 'inspection_sheet', views: ['front', 'right', 'top', 'iso_3_4'], layout: '2x2', shading: 'SOLID', size: { width: 800, height: 450 }, budget: { maxTotalPixels: 3000000, maxOutputBytes: 12000000 } });
  const data = value.data;
  const artifact = await artifactStore.get({ workspaceId: workspaceKey, actor: workspaceKey, authorizeStore: () => true, artifactId: data.artifactId });
  const path = join(runDir, label + '.png'); writeFileSync(path, artifact.bytes);
  frames.push({ label, path, ...data }); save('frames.json', frames); return path;
}
const measurementScript = label => `
import bmesh
from mathutils import bvhtree
body = bpy.data.objects['V7OrganicBody']
garment = bpy.data.objects['V7OrganicGarment']
depsgraph = bpy.context.evaluated_depsgraph_get()
be = body.evaluated_get(depsgraph)
ge = garment.evaluated_get(depsgraph)
bm = bmesh.new()
gm = bmesh.new()
bs = be.to_mesh()
gs = ge.to_mesh()
bm.from_mesh(bs)
gm.from_mesh(gs)
bt = bvhtree.BVHTree.FromBMesh(bm)
gt = bvhtree.BVHTree.FromBMesh(gm)
overlap = len(bt.overlap(gt))
signed = []
for v in gs.vertices:
    point, normal, index, distance = bt.find_nearest(v.co)
    signed.append((v.co - point).dot(normal))
print('V7MEASURE|${label}|' + str({'intersectionPairs': overlap, 'minSignedDistance': min(signed), 'negativeVertices': sum(d < -0.0001 for d in signed), 'vertexSamples': len(signed)}), flush=True)
bm.free()
gm.free()
be.to_mesh_clear()
ge.to_mesh_clear()
assert overlap == 0, 'Body/garment triangle intersections: ' + str(overlap)
assert min(signed) > 0.0001, 'Garment penetrates skin: ' + str(min(signed))
`;
try {
  const first = await viewport.frame({ input: [], size: [960, 720], editors: [] }, abort.signal, workspaceKey, undefined, root);
  writeFileSync(join(runDir, 'startup.png'), first.png ?? first);
  live = (await invoke('blender_project', { action: 'list' })).data.projects[0].live;
  log(`Independent real Blender PID ${viewport.status(workspaceKey).pid}; ${runDir}`);
  await invoke('blender_view', { action: 'set', ...bound(), changes: { workspace: 'modeling', shading: 'SOLID', overlays: { showOverlays: false } } });
  await script('body', `
# This runtime is independently launched; its initial scene has no shared assets.
for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj, do_unlink=True)
body = kit.character.build_organic_base(name='V7OrganicBody')
body.color = (.55, .29, .18, 1)
assert abs(body.dimensions.z - 1.75) < 0.00001
print('V7VERSION|' + bpy.app.version_string, flush=True)
`);
  await check('body-topology', async () => {
    const [body] = await query(['V7OrganicBody']); save('body-topology.json', body);
    assert.equal(body.looseParts, 1); assert.equal(body.nonManifoldEdges, 0);
    assert.equal(body.smoothRatio, 1); assert.ok(Math.abs(body.bboxWorld.dimensions[2] - 1.75) < .00001);
    return body;
  });
  await capture('body-four-views', ['V7OrganicBody']);
  await script('head-crop', `
import bmesh
body = bpy.data.objects['V7OrganicBody']
mesh = body.data.copy()
mesh.name = 'V7OrganicUpperDetailMesh'
bm = bmesh.new()
bm.from_mesh(mesh)
bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.co.z < 1.28], context='VERTS')
bm.to_mesh(mesh)
bm.free()
upper = bpy.data.objects.new('V7OrganicUpperDetail', mesh)
bpy.context.collection.objects.link(upper)
body.hide_set(True)
`);
  await capture('face-detail-four-views', ['V7OrganicUpperDetail'], { location: [0, -.015, 1.62], distance: .65 });
  await script('remove-head-crop', `
obj = bpy.data.objects['V7OrganicUpperDetail']
mesh = obj.data
bpy.data.objects.remove(obj, do_unlink=True)
bpy.data.meshes.remove(mesh)
bpy.data.objects['V7OrganicBody'].hide_set(False)
`);
  await capture('hand-detail-four-views', ['V7OrganicBody'], { location: [.93, -.015, 1.37], distance: .7 });
  await check('proportions-4-and-8-heads', async () => {
    const out = [];
    for (const heads of [4, 8]) {
      await script('proportions', `
obj = kit.character.build_organic_base(proportions={'heads': ${heads}}, name='V7OrganicHeads${heads}')
obj.hide_set(True)
anchors = obj['kit.anchors']
print('V7PROPORTIONS|' + str({'heads': ${heads}, 'height': obj.dimensions.z, 'headBase': 1.75 - 1.75/${heads}, 'shoulderZ': anchors['shoulder.L'][2], 'waistZ': anchors['pelvis'][2] + (anchors['shoulder.L'][2] - anchors['pelvis'][2])*.38, 'kneeZ': anchors['knee.L'][2]}), flush=True)
`);
      const [item] = await query([`V7OrganicHeads${heads}`]);
      assert.equal(item.looseParts, 1); assert.equal(item.nonManifoldEdges, 0); out.push(item);
      await script('remove-variant', `obj = bpy.data.objects['V7OrganicHeads${heads}']\nmesh = obj.data\nbpy.data.objects.remove(obj, do_unlink=True)\nbpy.data.meshes.remove(mesh)`);
    }
    save('proportions-topology.json', out); return out;
  });
  await check('garment-rest-fit', async () => {
    await script('garment', `
body = bpy.data.objects['V7OrganicBody']
anchors = {key: tuple(value) for key, value in body['kit.anchors'].items()}
rig = kit.character.create_rig_from_anchors(anchors, name='V7OrganicRig')
kit.character.bind_automatic_weights_clean(body, rig)
garment = kit.character.create_garment_shell(body, name='V7OrganicGarment')
garment.color = (.03, .21, .38, 1)
armature = garment.modifiers.new('V7OrganicDeform', 'ARMATURE')
armature.object = rig
rig.hide_set(True)
for area in bpy.context.screen.areas:
    if area.type == 'VIEW_3D':
        area.spaces.active.shading.color_type = 'OBJECT'
`);
    const items = await query(['V7OrganicBody', 'V7OrganicGarment']); save('garment-topology.json', items);
    const body = items.find(i => i.name === 'V7OrganicBody'), garment = items.find(i => i.name === 'V7OrganicGarment');
    assert.notEqual(body.vertices, garment.vertices); assert.equal(garment.nonManifoldEdges, 0);
    assert.ok(garment.bboxWorld.max[1] > body.bboxWorld.max[1], 'Garment back extends beyond skin bbox');
    await script('rest-fit', measurementScript('rest')); return items;
  });
  await capture('rest-four-views');
  const verification = await invoke('blender_verify', { action: 'verify', ...bound(), source: 'live', assertions: verifierAssertions }); save('verification.json', verification);
  await check('raised-arms-and-forward-bend', async () => {
    await script('pose', `
import math
from mathutils import Quaternion
rig = bpy.data.objects['V7OrganicRig']
for side, angle in (('L', -40), ('R', 40)):
    bone = rig.pose.bones['upper_arm.' + side]
    rest = bone.bone.matrix_local.to_quaternion()
    bone.rotation_mode = 'QUATERNION'
    bone.rotation_quaternion = rest.inverted() @ Quaternion((0, 1, 0), math.radians(angle)) @ rest
rig.pose.bones['spine'].rotation_mode = 'XYZ'
rig.pose.bones['spine'].rotation_euler.x = math.radians(18)
bpy.context.view_layer.update()
`);
    await capture('raised-arms-four-views');
    await capture('raised-arms-collar-axilla-detail', ['V7OrganicBody', 'V7OrganicGarment'], { location: [0, -.08, 1.36], distance: 1.25 });
    await script('posed-fit', measurementScript('raised-arms')); return await query(['V7OrganicBody', 'V7OrganicGarment']);
  });
} catch (e) { fatal = errorInfo(e); log(`FATAL ${e.message}`); }
finally {
  if (live) {
    try {
      await script('cleanup', `
for datablocks in (bpy.data.objects, bpy.data.meshes, bpy.data.armatures, bpy.data.materials, bpy.data.cameras, bpy.data.lights, bpy.data.collections):
    for block in list(datablocks):
        if block.name.startswith('V7Organic'):
            datablocks.remove(block, do_unlink=True)
assert not any(obj.name.startswith('V7Organic') for obj in bpy.data.objects)
`);
      save('cleanup.json', await query([]));
    } catch (e) { save('cleanup.json', { error: errorInfo(e) }); fatal ??= errorInfo(e); }
  }
  try {
    const stdout = readFileSync(join(runDir, 'runtime.stdout.log'), 'utf8');
    measurements.push(...stdout.split(/\r?\n/).filter(line => line.startsWith('V7MEASURE|') || line.startsWith('V7PROPORTIONS|') || line.startsWith('V7VERSION|')));
  } catch {}
  await viewport.dispose(); await entry.dispose();
  save('report.json', { taskId: 'V7-W1-ORGANIC', runDir, launches, results, frames, measurements, fatal });
  log(`Run directory: ${runDir}`); process.exitCode = fatal || results.some(r => r.status === 'FAIL') ? 1 : 0;
}
