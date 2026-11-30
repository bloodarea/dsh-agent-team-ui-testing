import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdirSync, writeFileSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/index.js';

const taskId = 'V5-W8-TARGET-3';
const root = fileURLToPath(new URL('../../', import.meta.url));
const runDir = join(root, 'tests/acceptance/runs', `target-character-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const save = (name, data) => writeFileSync(join(runDir, name), JSON.stringify(data, null, 2));
const log = text => { console.log(text); writeFileSync(join(runDir, 'output.log'), `${text}\n`, { flag: 'a' }); };
const abort = new AbortController();
const workspaceKey = `v5-target-character-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceRoot: root, owner: `target-character-${process.pid}`, workspaceId: workspaceKey };
const viewport = createBlenderViewport({ blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe', commandTimeoutMs: 120000 });
const artifactStore = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: request => request.authorizeStore?.(request) ?? false });
const entry = createBlenderEnvironmentEntry({ viewport, artifactStore, resolveContext: async () => context });
const tools = new Map(entry.tools.map(tool => [tool.name, tool]));
const results = [];
let sequence = 0;
let stepSequence = 0;
let live;
let fatal;
let grantId;

async function invoke(name, args) {
  try {
    const result = await tools.get(name).execute(args, { signal: abort.signal });
    save(`tool-${++sequence}.json`, { name, args, result });
    return result;
  } catch (error) {
    save(`tool-${++sequence}.json`, { name, args, error: { code: error.code, message: error.message, details: error.details, stack: error.stack } });
    throw error;
  }
}
async function command(op, payload = {}) {
  const result = await viewport.command({ id: `cmd-${++sequence}`, targetId: workspaceKey, generation: 1, op, payload }, abort.signal, workspaceKey);
  save(`command-${sequence}.json`, { op, payload, result });
  return result;
}
async function applyScript(label, code) {
  const stepId = `character_${++stepSequence}_${label.replace(/[^a-z0-9]+/gi, '_')}`;
  const result = await invoke('blender_scene_apply', { action: 'apply', ...live, mode: 'apply', ops: [
    { opId: 'script.exec', stepId, args: { code: code.split(String.fromCharCode(92,110)).join(String.fromCharCode(10)), limits: { timeoutMs: 120000, maxTriangles: 400000 } } },
  ] });
  assert.equal(result.effectState, 'committed', `${label}: scene.apply must commit`);
  return result;
}
async function query(kind = 'full', evaluated = false) {
  const result = await invoke('blender_scene_query', { action: 'query', kind, ...live, includeUnmanaged: true, evaluated, meshSource: evaluated ? 'evaluated' : 'original', limit: 1000, cursor: '0' });
  assert.equal(result.ok, true);
  return result.data.items;
}
async function check(id, title, action) {
  const start = Date.now();
  try {
    const detail = await action();
    results.push({ id, title, status: 'PASS', detail, elapsedMs: Date.now() - start });
    log(`PASS ${id} ${title}: ${JSON.stringify(detail)}`);
    return detail;
  } catch (error) {
    const failure = { code: error.code, name: error.name, message: error.message, details: error.details, stack: error.stack };
    results.push({ id, title, status: 'FAIL', error: failure, elapsedMs: Date.now() - start });
    log(`FAIL ${id} ${title}: ${failure.code || failure.name} ${failure.message}`);
    throw error;
  }
}
async function captureFile(filename, args) {
  const result = await invoke('blender_capture', { action: 'capture', ...live, ...args });
  assert.equal(result.ok, true);
  assert.ok(result.data.artifactId);
  const stored = await artifactStore.get({ workspaceId: workspaceKey, actor: context.owner, authorizeStore: () => true, artifactId: result.data.artifactId });
  const bytes = stored.bytes;
  assert.ok(Buffer.isBuffer(bytes) && bytes.length > 0);
  assert.equal(bytes.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  writeFileSync(join(runDir, filename), bytes);
  assert.equal(bytes.readUInt32BE(16), result.data.width);
  assert.equal(bytes.readUInt32BE(20), result.data.height);
  const evidence = { file: join(runDir, filename), artifactId: result.data.artifactId, mediaType: stored.mediaType, bytes: bytes.length, sha256: digest(bytes), width: result.data.width, height: result.data.height, source: result.data.source, engine: result.data.engine ?? null, samples: result.data.samples ?? null, ...(result.data.views ? { layout: result.data.layout, views: result.data.views } : {}) };
  save(`${filename}.json`, evidence);
  return evidence;
}
function meshStats(items, names) {
  return names.map(name => {
    const row = items.find(item => item.name === name);
    assert.ok(row, `mesh query missing ${name}`);
    return { name, vertices: row.vertices, triangles: row.triangles, nonManifoldEdges: row.nonManifoldEdges, bboxWorld: row.bboxWorld, rig: row.rig ?? null };
  });
}

async function main() {
  const initialFrame = await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey);
  writeFileSync(join(runDir, 'initial.png'), initialFrame.png || initialFrame);
  const hello = await command('hello');
  assert.equal(hello.version, '5.3.0');
  assert.equal(hello.capabilities?.kit, true);
  save('hello.json', hello);
  const listed = await invoke('blender_project', { action: 'list' });
  live = listed.data.projects[0].live;
  assert.ok(live?.targetId && live?.generation);
  const status = await invoke('blender_control', { action: 'status', resource: 'scene' });
  grantId = status.data.challenge?.grantId;
  save('startup.json', { hello, live, status: status.data });

  await check('rest-blockout', 'Create exact 1.75m humanoid blockout and verify 23 mesh parts', async () => {
    await command('project.lifecycle', { action: 'new', keepDefaults: false });
    const code = [
      'import bpy',
      'import dsh_blender_kit as kit',
      'root = kit.character.humanoid_blockout(height=1.75, name="CharacterHumanoid", collection=bpy.context.scene.collection)',
      'parts = [child for child in root.children if child.type == "MESH"]',
      'assert len(parts) == 23, len(parts)',
      'bounds = [kit.qa.world_bbox(part) for part in parts]',
      'height = max(item["max"][2] for item in bounds) - min(item["min"][2] for item in bounds)',
      'assert abs(height - 1.75) < 1e-6, height',
      'assert abs(min(item["min"][2] for item in bounds)) < 1e-6',
      'skin = kit.material.pbr_skin(name="Character_Skin", base_color=(0.52,0.23,0.14), subsurface=0.08, roughness=0.48)',
      'for part in parts:\n    if part.data.materials:\n        part.data.materials[0] = skin\n    else:\n        part.data.materials.append(skin)',
      'for part in parts:\n    kit.uv.ensure_uv_layer(part, name="CharacterUV")',
      'kit.uv.smart_uv_project(parts, angle_limit=66.0, island_margin=0.02)',
      'kit.uv.pack_islands(parts, island_margin=0.02)',
    ].join('\n');
    const receipt = await applyScript('rest-blockout-skin-uv', code);
    const all = await query();
    const rootObj = all.find(item => item.name === 'CharacterHumanoid');
    const parts = all.filter(item => item.parentName === 'CharacterHumanoid' && item.type === 'MESH');
    assert.equal(rootObj?.type, 'EMPTY');
    assert.equal(parts.length, 23);
    const minZ = Math.min(...parts.map(item => item.bboxWorld.min[2]));
    const maxZ = Math.max(...parts.map(item => item.bboxWorld.max[2]));
    assert.ok(Math.abs(minZ) < 1e-6);
    assert.ok(Math.abs((maxZ - minZ) - 1.75) < 1e-6);
    const uv = await query('uv');
    const uvParts = parts.map(part => uv.find(item => item.name === part.name));
    assert.ok(uvParts.every(item => item?.activeUvLayer === 'CharacterUV'));
    return { effectState: receipt.effectState, meshParts: parts.length, expectedMeshParts: 23, minZ, maxZ, totalHeight: maxZ - minZ, uvLayers: uvParts.map(item => ({ name: item.name, active: item.activeUvLayer })) };
  });

  await check('rest-rig-weights', 'Create 19-bone rig and bind clean normalized automatic weights', async () => {
    const code = [
      'import bpy',
      'import dsh_blender_kit as kit',
      'root = bpy.data.objects["CharacterHumanoid"]',
      'rig = kit.character.create_rig_from_anchors(root, name="CharacterHumanoidRig", collection=bpy.context.scene.collection)',
      'parts = [child for child in root.children if child.type == "MESH"]',
      'kit.character.bind_automatic_weights_clean(parts, rig)',
      'bone_names = {bone.name for bone in rig.data.bones}',
      'assert len(bone_names) == 19, len(bone_names)',
      'assert all(bone.parent is None or bone.parent.name in bone_names for bone in rig.data.bones)',
      'assert all(any(mod.type == "ARMATURE" and mod.object == rig for mod in part.modifiers) for part in parts)',
    ].join('\n');
    const receipt = await applyScript('rig-and-weights', code);
    const rigItems = await query('rig');
    const rig = rigItems.find(item => item.name === 'CharacterHumanoidRig');
    assert.ok(rig);
    assert.equal(rig.bones.length, 19);
    assert.equal(rig.bones.filter(bone => bone.parent === null).length, 1);
    const meshItems = await query('mesh', false);
    const torso = meshItems.find(item => item.name === 'CharacterHumanoid.Torso');
    assert.ok(torso?.rig, 'torso rig readback missing');
    assert.equal(torso.rig.unweightedVertices, 0);
    assert.ok(torso.rig.maxWeightNormalizationDeviation < 1e-6);
    const rigVerify = await invoke('blender_verify', { action: 'verify', source: 'live', ...live, grantId, assertions: [
      { id: 'rig_ok', kind: 'rig', subject: 'CharacterHumanoid.Torso', expected: { unweightedVertices: 0, maxWeightNormalizationDeviation: 3.725290298461914e-8 }, tolerance: { value: 1e-6, unit: 'ratio' } },
    ] });
    save('rig-verify.json', rigVerify.data);
    assert.equal(rigVerify.data.status, 'pass');
    const stats = meshStats(meshItems, ['CharacterHumanoid.Torso']);
    return { effectState: receipt.effectState, boneCount: rig.bones.length, rootBones: 1, hierarchyClosed: true, rig: stats[0].rig, verify: rigVerify.data.status };
  });

  await check('rest-clothing', 'Add two fabric clothing layers and symmetry probe', async () => {
    const code = [
      'import bpy',
      'import dsh_blender_kit as kit',
      'shirt = kit.geo.make_box(size=(0.48,0.34,0.46), name="CharacterShirt", location=(0,0,1.18), collection=bpy.context.scene.collection)',
      'pants = kit.geo.make_box(size=(0.44,0.32,0.44), name="CharacterPants", location=(0,0,0.72), collection=bpy.context.scene.collection)',
      'kit.geo.hard_surface_bevel_cut(shirt, width=0.025, segments=3, apply=True)',
      'kit.geo.hard_surface_bevel_cut(pants, width=0.025, segments=3, apply=True)',
      'shirt_mat = kit.material.pbr_fabric(name="Character_Shirt_Fabric", base_color=(0.06,0.16,0.42), roughness=0.72)',
      'pants_mat = kit.material.pbr_fabric(name="Character_Pants_Fabric", base_color=(0.08,0.09,0.12), roughness=0.82)',
      'shirt.data.materials.append(shirt_mat)',
      'pants.data.materials.append(pants_mat)',
      'kit.uv.ensure_uv_layer(shirt, name="CharacterUV")',
      'kit.uv.ensure_uv_layer(pants, name="CharacterUV")',
      'kit.uv.smart_uv_project([shirt,pants], angle_limit=66.0, island_margin=0.02)',
      'kit.uv.pack_islands([shirt,pants], island_margin=0.02)',
      'probe = kit.geo.make_box(size=(0.08,0.08,0.08), name="CharacterSymmetryProbe", location=(0,0,1.64), collection=bpy.context.scene.collection)',
      'for vertex in probe.data.vertices: vertex.co.x = max(vertex.co.x, 0.0)',
      'before = len(probe.data.vertices)',
      'kit.character.symmetrize_mesh(probe, direction="POSITIVE_X", threshold=0.0001)',
      'after = len(probe.data.vertices)',
      'assert before == 8 and after == 12, (before, after)',
      'probe.hide_render = True\nprobe.hide_set(True)',
      'parts = [bpy.data.objects["CharacterHumanoid.Torso"], shirt, pants]',
      'rig = bpy.data.objects["CharacterHumanoidRig"]',
      'kit.character.bind_automatic_weights_clean(parts, rig)',
    ].join('\n');
    const receipt = await applyScript('clothing-symmetry', code);
    const all = await query('full');
    const shirt = all.find(item => item.name === 'CharacterShirt');
    const pants = all.find(item => item.name === 'CharacterPants');
    const probe = all.find(item => item.name === 'CharacterSymmetryProbe');
    assert.ok(shirt && pants && probe);
    assert.ok(shirt.materialSlots.some(slot => slot.name === 'Character_Shirt_Fabric'));
    assert.ok(pants.materialSlots.some(slot => slot.name === 'Character_Pants_Fabric'));
    assert.equal(probe.vertices, 12);
    const clothMesh = await query('mesh');
    for (const name of ['CharacterShirt', 'CharacterPants']) {
      const row = clothMesh.find(item => item.name === name);
      assert.equal(row.rig.unweightedVertices, 0);
      assert.ok(row.rig.maxWeightNormalizationDeviation < 1e-6);
    }
    return { effectState: receipt.effectState, clothingLayers: ['CharacterShirt','CharacterPants'], clothingMaterials: ['Character_Shirt_Fabric','Character_Pants_Fabric'], symmetry: { verticesBefore: 8, verticesAfter: probe.vertices }, clothingWeights: clothMesh.filter(item => ['CharacterShirt','CharacterPants'].includes(item.name)).map(item => ({ name: item.name, rig: item.rig })) };
  });

  await check('rest-camera-light', 'Set camera and EEVEE lighting for rendered evidence', async () => {
    const code = [
      'import bpy',
      'from mathutils import Vector',
      'scene = bpy.context.scene',
      'scene.render.resolution_x = 960',
      'scene.render.resolution_y = 720',
      'scene.render.resolution_percentage = 100',
      'scene.render.image_settings.file_format = "PNG"',
      'scene.world.color = (0.025,0.03,0.045)',
      'cam_data = bpy.data.cameras.get("CharacterCamera") or bpy.data.cameras.new("CharacterCamera")',
      'cam = bpy.data.objects.get("CharacterCamera") or bpy.data.objects.new("CharacterCamera", cam_data)',
      'if cam.name not in scene.collection.objects: scene.collection.objects.link(cam)',
      'cam.location = (3.1,-5.3,2.35)',
      'cam.data.lens = 55',
      'cam.rotation_euler = (Vector((0,0,0.88)) - cam.location).to_track_quat("-Z", "Y").to_euler()',
      'scene.camera = cam',
      'for name, loc, energy, size, color in [("Character_Key",(3.2,-3.0,3.8),900.0,3.0,(1.0,0.82,0.68)), ("Character_Fill",(-3.0,-1.0,2.2),500.0,3.5,(0.52,0.68,1.0)), ("Character_Rim",(1.0,2.5,3.4),700.0,2.5,(0.72,0.84,1.0))]:',
      '    data = bpy.data.lights.get(name) or bpy.data.lights.new(name, type="AREA")',
      '    data.energy = energy; data.shape = "DISK"; data.size = size; data.color = color',
      '    obj = bpy.data.objects.get(name) or bpy.data.objects.new(name, data)',
      '    if obj.name not in scene.collection.objects: scene.collection.objects.link(obj)',
      '    obj.location = loc; obj.rotation_euler = (Vector((0,0,0.95)) - obj.location).to_track_quat("-Z", "Y").to_euler()',
    ].join('\n');
    const receipt = await applyScript('camera-light', code);
    const view = await invoke('blender_view', { action: 'focus', ...live, targets: ['CharacterHumanoid','CharacterShirt','CharacterPants'], padding: 0.7 });
    assert.equal(view.ok, true);
    return { effectState: receipt.effectState, camera: 'CharacterCamera', lights: ['Character_Key','Character_Fill','Character_Rim'], view: view.data };
  });

  const restMeshes = await query('mesh', true);
  const restNames = [...restMeshes.filter(item => item.parentName === 'CharacterHumanoid' && item.type === 'MESH').map(item => item.name), 'CharacterShirt','CharacterPants'];
  const restTopo = meshStats(restMeshes, restNames);
  save('rest-evaluated-mesh.json', { pose: 'rest', meshes: restTopo, nonManifoldEdges: restTopo.reduce((sum, item) => sum + (item.nonManifoldEdges ?? 0), 0) });

  await check('rest-inspection-sheet', 'Capture Rest Pose inspection sheet 2x2', async () => {
    const all = await query();
    const targets = all.filter(item => ['CharacterHumanoid','CharacterShirt','CharacterPants'].includes(item.name)).map(item => item.stableId).filter(Boolean);
    await invoke('blender_view', { action: 'focus', ...live, targets, padding: 0.7 });
    await invoke('blender_view', { action: 'set', ...live, changes: { shading: 'MATERIAL' } });
    return captureFile('rest-inspection-sheet.png', { source: 'inspection_sheet', layout: '2x2', views: ['front','right','top','iso_3_4'], shading: 'MATERIAL', resolution: { width: 960, height: 540 } });
  });
  await check('rest-render', 'Capture Rest Pose EEVEE render', async () => captureFile('rest-pose.png', { source: 'render', engine: 'EEVEE', samples: 32, resolution: { width: 960, height: 720 } }));

  async function pose(label, poseCode, file) {
    await applyScript(label, [
      'import bpy',
      'from mathutils import Euler',
      'rig = bpy.data.objects["CharacterHumanoidRig"]',
      'for obj in bpy.context.scene.objects:',
      '    if obj.mode != "OBJECT":',
      '        bpy.context.view_layer.objects.active = obj',
      '        bpy.ops.object.mode_set(mode="OBJECT")',
      'for bone in rig.pose.bones: bone.rotation_mode = "XYZ"; bone.rotation_euler = (0.0,0.0,0.0)',
      poseCode,
      'bpy.context.view_layer.update()',
    ].join('\n'));
    const evaluated = await query('mesh', true);
    const topo = meshStats(evaluated, restNames);
    const totalNonManifold = topo.reduce((sum, item) => sum + (item.nonManifoldEdges ?? 0), 0);
    const restNonManifold = restTopo.reduce((sum, item) => sum + (item.nonManifoldEdges ?? 0), 0);
    assert.ok(totalNonManifold <= restNonManifold + 2, `${label} topology changed: rest=${restNonManifold} now=${totalNonManifold}`);
    save(`${label}-evaluated-mesh.json`, { pose: label, meshes: topo, restNonManifoldEdges: restNonManifold, nonManifoldEdges: totalNonManifold, delta: totalNonManifold - restNonManifold });
    const render = await captureFile(file, { source: 'render', engine: 'EEVEE', samples: 32, resolution: { width: 960, height: 720 } });
    return { render, topology: { restNonManifoldEdges: restNonManifold, nonManifoldEdges: totalNonManifold, delta: totalNonManifold - restNonManifold }, meshes: topo };
  }

  await check('pose-1', 'Pose 1 left arm raise 45 degrees and head turn 30 degrees', async () => pose('pose-1', [
    'for name in ["upper_arm.L","UpperArm.L","left_upper_arm","arm.L"]:',
    '    if rig.pose.bones.get(name): rig.pose.bones[name].rotation_euler[0] = 0.785398; break',
    'for name in ["head","Head"]:',
    '    if rig.pose.bones.get(name): rig.pose.bones[name].rotation_euler[2] = 0.523599; break',
  ].join('\n'), 'pose-1.png'));

  await check('pose-2', 'Pose 2 squat with opposite torso and arm motion', async () => pose('pose-2', [
    'for name in ["thigh.L","Thigh.L","left_thigh","leg.L"]:',
    '    if rig.pose.bones.get(name): rig.pose.bones[name].rotation_euler[0] = -0.52; break',
    'for name in ["thigh.R","Thigh.R","right_thigh","leg.R"]:',
    '    if rig.pose.bones.get(name): rig.pose.bones[name].rotation_euler[0] = 0.52; break',
    'for name in ["spine","Spine","chest"]:',
    '    if rig.pose.bones.get(name): rig.pose.bones[name].rotation_euler[1] = 0.18; break',
  ].join('\n'), 'pose-2.png'));

  await check('pose-compare', 'Rest/Pose1/Pose2 renders and topology deltas are recorded', async () => {
    const files = ['rest-pose.png','pose-1.png','pose-2.png'];
    const evidence = files.map(file => JSON.parse(readFileSync(join(runDir, `${file}.json`), 'utf8')));
    assert.equal(evidence.length, 3);
    assert.ok(evidence.every(item => item.sha256 && item.bytes > 0));
    assert.notEqual(evidence[0].sha256, evidence[1].sha256, 'Pose 1 render must differ from Rest Pose');
    assert.notEqual(evidence[0].sha256, evidence[2].sha256, 'Pose 2 render must differ from Rest Pose');
    const p1 = JSON.parse(readFileSync(join(runDir, 'pose-1-evaluated-mesh.json'), 'utf8'));
    const p2 = JSON.parse(readFileSync(join(runDir, 'pose-2-evaluated-mesh.json'), 'utf8'));
    assert.ok(Math.abs(p1.delta) <= 2 && Math.abs(p2.delta) <= 2);
    save('pose-comparison.json', { renders: evidence.map(item => ({ file: item.file, sha256: item.sha256, width: item.width, height: item.height })), topology: { rest: restTopo, pose1: p1, pose2: p2 } });
    return { renders: evidence.map(item => ({ file: item.file, sha256: item.sha256 })), topologyDeltas: { pose1: p1.delta, pose2: p2.delta } };
  });

  await check('save-blend', 'Save editable Blender project and verify sha256', async () => {
    await applyScript('reset-rest-before-save', [
      'import bpy',
      'rig = bpy.data.objects["CharacterHumanoidRig"]',
      'for bone in rig.pose.bones: bone.rotation_euler = (0.0,0.0,0.0)',
      'bpy.context.view_layer.update()',
    ].join('\n'));
    const path = join(runDir, 'blender-v5-target-character.blend');
    const result = await command('project.lifecycle', { action: 'saveAs', path });
    const bytes = readFileSync(path);
    assert.ok(bytes.length > 0);
    assert.equal(result.sha256, digest(bytes));
    return { path, bytes: bytes.length, sha256: digest(bytes), project: result };
  });
  await check('export-glb', 'Export GLB and verify sha256', async () => {
    const path = join(runDir, 'blender-v5-target-character.glb');
    const result = await command('asset.io', { action: 'export', path, format: 'glb', selectedOnly: false, applyModifiers: true, embedTextures: true });
    const bytes = readFileSync(path);
    assert.ok(bytes.length > 0);
    assert.equal(result.sha256, digest(bytes));
    return { path, bytes: bytes.length, sha256: digest(bytes), export: result };
  });

  const finalMesh = await query('mesh', true);
  save('weight-report.json', { rig: (await query('rig')).find(item => item.name === 'CharacterHumanoidRig'), meshes: meshStats(finalMesh, ['CharacterHumanoid.Torso','CharacterShirt','CharacterPants']) });
}

try {
  await main();
} catch (error) {
  fatal = { code: error.code, name: error.name, message: error.message, details: error.details, stack: error.stack };
  save('fatal.json', fatal);
  log(`FATAL ${fatal.code || fatal.name}: ${fatal.message}`);
} finally {
  try { await viewport.dispose(); } catch (error) { log(`dispose viewport: ${error.message}`); }
  try { await entry.dispose(); } catch (error) { log(`dispose entry: ${error.message}`); }
  save('report.json', { taskId, runDir, workspaceKey, live, results, fatal, artifacts: results.flatMap(item => item.detail?.file ? [{ path: item.detail.file, sha256: item.detail.sha256, bytes: item.detail.bytes }] : []) });
  log(`RUN_DIR ${runDir}`);
  process.exitCode = fatal ? 1 : 0;
}
