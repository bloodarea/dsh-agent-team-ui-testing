import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderTools, createBlenderJobStore, createBlenderCapture } from '../../targets/three-d/tools.js';
import { createBlenderCoordinator } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/artifact-store.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const runDir = join(root, 'tests/acceptance/runs', `${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const save = (name, value) => writeFileSync(join(runDir, name), JSON.stringify(value, null, 2));
const log = text => { console.log(text); writeFileSync(join(runDir, 'output.log'), `${text}\n`, { flag: 'a' }); };
const abort = new AbortController();
const workspaceKey = `blender-kit-live-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceId: workspaceKey, owner: `kit-live-${process.pid}` };
const viewport = createBlenderViewport({ blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe' });
const getViewport = () => viewport;
const artifactStore = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: request => request.authorizeStore?.(request) ?? false });
const coordinator = createBlenderCoordinator({ getViewport });
const jobStore = createBlenderJobStore();
const capture = createBlenderCapture({ getViewport, getArtifactStore: () => artifactStore });
const tools = new Map(createBlenderTools({ getViewport, coordinator, resolveContext: async () => context, artifactStore, jobStore, capture }).map(tool => [tool.name, tool]));
const results = [];
let sequence = 0;
let stepSequence = 0;
let live;
let startupPassed = false;
let fatal;

async function command(op, payload = {}) {
  return viewport.command({ id: `cmd-${++sequence}`, targetId: workspaceKey, generation: 1, op, payload }, abort.signal, workspaceKey);
}
async function invoke(name, args) {
  const result = await tools.get(name).execute(args, { signal: abort.signal });
  save(`tool-${++sequence}.json`, { name, args, result });
  return result;
}
async function applyScript(label, code) {
  const stepId = `kit_${++stepSequence}_${label.replace(/[^a-z0-9]+/gi, '_')}`;
  const result = await invoke('blender_scene_apply', { action: 'apply', ...live, mode: 'apply', ops: [
    { opId: 'script.exec', stepId, args: { code, limits: { timeoutMs: 90000 } } },
  ] });
  assert.equal(result.effectState, 'committed', `${label} scene.apply must commit`);
  return result;
}
async function queryObjects(kind = 'scene') {
  const result = await invoke('blender_scene_query', { action: 'query', kind, ...live, includeUnmanaged: true, limit: 1000 });
  assert.equal(result.ok, true);
  return result.data.items;
}
function objectNamed(objects, name) {
  const item = objects.find(row => row.name === name);
  assert.ok(item, `Expected Blender object ${name} in scene.query readback`);
  return item;
}
function assertGeometry(item, label) {
  assert.ok(item, `${label}: query readback missing`);
  assert.ok(Number.isFinite(item.vertices) && item.vertices > 0, `${label}: vertices=${item.vertices}`);
  assert.ok(Number.isFinite(item.triangles) && item.triangles > 0, `${label}: triangles=${item.triangles}`);
  const dims = item.bboxWorld?.dimensions ?? item.bboxWorld?.max?.map((value, index) => value - item.bboxWorld.min[index]);
  assert.ok(Array.isArray(dims) && dims.length === 3 && dims.every(value => Number.isFinite(value) && value > 1e-6), `${label}: bboxWorld=${JSON.stringify(item.bboxWorld)}`);
  return { name: item.name, type: item.type, vertices: item.vertices, triangles: item.triangles, bboxWorld: item.bboxWorld };
}
async function check(id, title, fn) {
  const started = Date.now();
  try {
    const detail = await fn();
    results.push({ id, title, status: 'PASS', detail, elapsedMs: Date.now() - started });
    log(`✔ ${id} ${title} ${JSON.stringify(detail ?? {})}`);
    return detail;
  } catch (error) {
    const failure = { code: error.code, name: error.name, message: error.message, stack: error.stack, details: error.details };
    results.push({ id, title, status: 'FAIL', error: failure, elapsedMs: Date.now() - started });
    log(`✖ ${id} ${title}: ${failure.code || failure.name}: ${failure.message}`);
    save('report.json', { taskId: 'V5-W6-KIT-EVIDENCE', runDir, workspaceKey, results });
    return null;
  }
}
async function captureArtifact(filename) {
  const result = await capture({ targetId: workspaceKey, generation: 1, source: 'live', resolution: { width: 960, height: 540 } }, context, { signal: abort.signal });
  const stored = await artifactStore.get({ workspaceId: workspaceKey, actor: context.owner, authorizeStore: () => true, artifactId: result.artifactId });
  const png = stored.bytes;
  assert.ok(Buffer.isBuffer(png) && png.length > 0);
  assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  assert.equal(png.readUInt32BE(16), 960);
  assert.equal(png.readUInt32BE(20), 540);
  writeFileSync(join(runDir, filename), png);
  return { file: filename, artifactId: result.artifactId, sha256: digest(png), bytes: png.length, width: 960, height: 540 };
}
async function directFrame(filename) {
  const result = await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey);
  const png = result.png || result;
  assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  assert.equal(png.readUInt32BE(16), 960);
  assert.equal(png.readUInt32BE(20), 540);
  writeFileSync(join(runDir, filename), png);
  return { file: filename, sha256: digest(png), bytes: png.length, width: 960, height: 540 };
}
function ringPoints(z, xRadius, yRadius) {
  return Array.from({ length: 8 }, (_, index) => {
    const angle = Math.PI * 2 * index / 8;
    return [Number((Math.cos(angle) * xRadius).toFixed(5)), Number((Math.sin(angle) * yRadius).toFixed(5)), z];
  });
}

async function startup() {
  const initial = await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey);
  const initialPng = initial.png || initial;
  writeFileSync(join(runDir, 'initial.png'), initialPng);
  const hello = await command('hello');
  assert.equal(hello.version, '5.3.0');
  assert.equal(hello.capabilities?.kit, true);
  save('hello.json', hello);
  const projects = await invoke('blender_project', { action: 'list' });
  live = projects.data.projects[0].live;
  assert.ok(live?.targetId && live?.generation);
  const applied = await applyScript('smoke_make_box', 'import dsh_blender_kit as kit\nprobe_box = kit.geo.make_box(size=(1, 1, 1), name="KitLiveProbe")');
  const box = objectNamed(await queryObjects(), 'KitLiveProbe');
  const geometry = assertGeometry(box, 'kit.geo.make_box smoke');
  assert.deepEqual(geometry.bboxWorld.dimensions, [1, 1, 1]);
  startupPassed = true;
  log(`✔ BOOT Blender ${hello.version} hello/kit=${hello.capabilities.kit} workspaceKey=${workspaceKey}`);
  log(`✔ SMOKE kit.geo.make_box ${JSON.stringify(geometry)} effectState=${applied.effectState}`);
  return hello;
}

async function geoCases() {
  const latheCode = `import dsh_blender_kit as kit\nobj = kit.geo.lathe_profile([(0,0), (0.8,0), (0.8,0.7), (0.45,1.3), (0,1.3)], segments=24, name="KitLathe")`;
  await check('M3-01/lathe_profile', 'kit.geo.lathe_profile returns measurable geometry', async () => {
    await applyScript('geo_lathe_profile', latheCode);
    return assertGeometry(objectNamed(await queryObjects(), 'KitLathe'), 'lathe_profile');
  });

  const sections = [
    { points: ringPoints(0, 0.6, 0.5), closed: true },
    { points: ringPoints(0.7, 0.45, 0.4), closed: true },
    { points: ringPoints(1.4, 0.7, 0.5), closed: true },
  ];
  const loftCode = `import dsh_blender_kit as kit\nsections = [{'points': ${JSON.stringify(sections[0].points)}, 'closed': True}, {'points': ${JSON.stringify(sections[1].points)}, 'closed': True}, {'points': ${JSON.stringify(sections[2].points)}, 'closed': True}]\nobj = kit.geo.loft_sections(sections, name="KitLoft")`;
  await check('M3-01/loft_sections', 'kit.geo.loft_sections returns measurable geometry', async () => {
    await applyScript('geo_loft_sections', loftCode);
    return assertGeometry(objectNamed(await queryObjects(), 'KitLoft'), 'loft_sections');
  });

  const sweepCode = 'import bpy\nimport dsh_blender_kit as kit\nobj = kit.geo.sweep_tube([(0,0,0), (0.5,0,0.5), (1,0,0.5), (1,0,1)], radius=0.08, bevel=5, name="KitSweep")\nbpy.ops.object.select_all(action="DESELECT")\nobj.select_set(True)\nbpy.context.view_layer.objects.active = obj\nbpy.ops.object.convert(target="MESH")';
  await check('M3-01/sweep_tube', 'kit.geo.sweep_tube returns mesh-converted measurable geometry', async () => {
    await applyScript('geo_sweep_tube', sweepCode);
    return assertGeometry(objectNamed(await queryObjects(), 'KitSweep'), 'sweep_tube');
  });

  const bevelCode = 'import dsh_blender_kit as kit\nobj = kit.geo.make_box((1.4, 1.2, 1), name="KitBevel", collection=bpy.context.scene.collection)\nkit.geo.hard_surface_bevel_cut(obj, width=0.08, segments=3, apply=True)';
  await check('M3-01/hard_surface_bevel_cut', 'kit.geo.hard_surface_bevel_cut applies bevel cuts', async () => {
    await applyScript('geo_hard_surface_bevel_cut', bevelCode);
    return assertGeometry(objectNamed(await queryObjects(), 'KitBevel'), 'hard_surface_bevel_cut');
  });

  await check('M3-01/boolean_clean', 'kit.geo.boolean_clean DIFFERENCE changes triangle count', async () => {
    await applyScript('geo_boolean_setup', 'import dsh_blender_kit as kit\nbase = kit.geo.make_box((2,2,2), name="KitBooleanBase")\ncutter = kit.geo.make_cylinder(radius=0.45, depth=3, segments=24, name="KitBooleanCutter")');
    const before = objectNamed(await queryObjects(), 'KitBooleanBase');
    assertGeometry(before, 'boolean_clean input box');
    const beforeTriangles = before.triangles;
    const code = 'import dsh_blender_kit as kit\nbase = bpy.data.objects["KitBooleanBase"]\ncutter = bpy.data.objects["KitBooleanCutter"]\nkit.geo.boolean_clean(base, cutter, "DIFFERENCE", apply=True, remove_cutter=True)';
    await applyScript('geo_boolean_clean', code);
    const objects = await queryObjects();
    const after = objectNamed(objects, 'KitBooleanBase');
    const geometry = assertGeometry(after, 'boolean_clean DIFFERENCE result');
    assert.notEqual(after.triangles, beforeTriangles, `boolean_clean triangles remained ${beforeTriangles}`);
    assert.ok(!objects.some(item => item.name === 'KitBooleanCutter'), 'remove_cutter must remove the cutter object');
    return { beforeTriangles, afterTriangles: after.triangles, cutterRemoved: true, ...geometry };
  });

  const mirrorCode = 'import dsh_blender_kit as kit\nobj = kit.geo.make_box((1,1,1), name="KitMirror", location=(0,0,1), collection=bpy.context.scene.collection)\nkit.geo.mirror_and_weld(obj, axis="X", merge_distance=0.001, bisect=True, apply=True)';
  await check('M3-01/mirror_and_weld', 'kit.geo.mirror_and_weld returns measurable geometry', async () => {
    await applyScript('geo_mirror_and_weld', mirrorCode);
    return assertGeometry(objectNamed(await queryObjects(), 'KitMirror'), 'mirror_and_weld');
  });
}

async function characterCases() {
  const blockoutCode = 'import dsh_blender_kit as kit\nroot = kit.character.humanoid_blockout(height=1.75, name="KitHumanoid", collection=bpy.context.scene.collection)\nassert root.type == "EMPTY"\nparts = [child for child in root.children if child.type == "MESH"]\nassert len(parts) > 1\nbounds = [kit.qa.world_bbox(part) for part in parts]\nheight = max(item["max"][2] for item in bounds) - min(item["min"][2] for item in bounds)\nassert abs(height - 1.75) <= 1.75 * 0.02, height';
  await check('M3-02/humanoid_blockout', 'kit.character.humanoid_blockout root, parts and 1.75m bounds', async () => {
    await applyScript('character_humanoid_blockout', blockoutCode);
    const objects = await queryObjects();
    const rootObj = objectNamed(objects, 'KitHumanoid');
    assert.equal(rootObj.type, 'EMPTY');
    const parts = objects.filter(item => item.parentName === 'KitHumanoid' && item.type === 'MESH');
    assert.ok(parts.length > 1, `mesh part count=${parts.length}`);
    const minZ = Math.min(...parts.map(item => item.bboxWorld.min[2]));
    const maxZ = Math.max(...parts.map(item => item.bboxWorld.max[2]));
    const height = maxZ - minZ;
    assert.ok(Math.abs(height - 1.75) <= 1.75 * 0.02, `height=${height}`);
    return { rootType: rootObj.type, meshParts: parts.length, totalHeight: height, expectedHeight: 1.75, tolerance: 0.035, bboxWorld: { minZ, maxZ } };
  });

  const rigCode = 'import dsh_blender_kit as kit\nroot = bpy.data.objects["KitHumanoid"]\nrig = kit.character.create_rig_from_anchors(root, name="KitHumanoidRig", collection=bpy.context.scene.collection)\nnames = {bone.name for bone in rig.data.bones}\nassert len(names) > 0\nassert all(bone.parent is None or bone.parent.name in names for bone in rig.data.bones)';
  await check('M3-02/create_rig_from_anchors', 'kit.character.create_rig_from_anchors bone hierarchy is closed', async () => {
    await applyScript('character_create_rig', rigCode);
    const rig = objectNamed(await queryObjects('rig'), 'KitHumanoidRig');
    const bones = rig.bones ?? [];
    assert.ok(bones.length > 0, `bone count=${bones.length}`);
    const known = new Set(bones.map(bone => bone.name));
    assert.ok(bones.every(bone => bone.parent === null || known.has(bone.parent)), 'all parent names must resolve within rig');
    return { boneCount: bones.length, rootBones: bones.filter(bone => bone.parent === null).length, hierarchyClosed: true, bones };
  });

  const weightCode = 'import dsh_blender_kit as kit\nroot = bpy.data.objects["KitHumanoid"]\nrig = bpy.data.objects["KitHumanoidRig"]\ntorso = bpy.data.objects["KitHumanoid.Torso"]\nkit.character.bind_automatic_weights_clean([torso], rig)\narmature_modifiers = [modifier for modifier in torso.modifiers if modifier.type == "ARMATURE"]\nassert armature_modifiers and armature_modifiers[0].object == rig\nfor vertex in torso.data.vertices:\n    total = sum(group.weight for group in vertex.groups)\n    assert abs(total - 1.0) < 0.001, total';
  await check('M3-02/bind_automatic_weights_clean', 'automatic rig weights are normalized', async () => {
    await applyScript('character_bind_weights', weightCode);
    const torso = objectNamed(await queryObjects('mesh'), 'KitHumanoid.Torso');
    assert.ok(torso.rig?.armatures.includes('KitHumanoidRig'));
    assert.ok(torso.rig?.vertexGroups.length > 0);
    assert.ok(torso.rig.maxWeightNormalizationDeviation < 0.001, `normalization deviation=${torso.rig.maxWeightNormalizationDeviation}`);
    assert.equal(torso.rig.unweightedVertices, 0);
    return { vertexGroups: torso.rig.vertexGroups.length, unweightedVertices: torso.rig.unweightedVertices, maxWeightNormalizationDeviation: torso.rig.maxWeightNormalizationDeviation, tolerance: 0.001 };
  });

  const halfCode = 'import dsh_blender_kit as kit\nobj = kit.geo.make_box((1,1,1), name="KitSymmetry", location=(5,0,1))\nfor vertex in obj.data.vertices:\n    vertex.co.x += 0.5\nbefore = len(obj.data.vertices)\nkit.character.symmetrize_mesh(obj, direction="POSITIVE_X", threshold=0.0001)\nafter = len(obj.data.vertices)\nassert after > before, (before, after)';
  await check('M3-02/symmetrize_mesh', 'symmetrize_mesh changes and preserves a positive vertex count', async () => {
    await applyScript('character_symmetrize', halfCode);
    const mesh = objectNamed(await queryObjects('mesh'), 'KitSymmetry');
    assert.ok(mesh.vertices > 8, `symmetrized vertex count=${mesh.vertices}`);
    assert.ok(mesh.triangles > 0);
    return { verticesBefore: 8, verticesAfter: mesh.vertices, triangles: mesh.triangles, bboxWorld: mesh.bboxWorld };
  });
}

async function materialCases() {
  const recipes = [
    ['Metal', 'kit.material.pbr_metal(name="KitMaterialMetal")'],
    ['Wood', 'kit.material.pbr_wood(name="KitMaterialWood")'],
    ['Fabric', 'kit.material.pbr_fabric(name="KitMaterialFabric")'],
    ['Glass', 'kit.material.pbr_glass(name="KitMaterialGlass")'],
    ['Skin', 'kit.material.pbr_skin(name="KitMaterialSkin")'],
    ['Painted', 'kit.material.pbr_painted(name="KitMaterialPainted", wear=0.0)'],
    ['Emissive', 'kit.material.pbr_emissive(name="KitMaterialEmissive")'],
    ['Image', 'kit.material.from_image_texture("KitLiveImage", name="KitMaterialImage")'],
  ];
  const recipeCode = [
    'import bpy',
    'import dsh_blender_kit as kit',
    'image = bpy.data.images.new("KitLiveImage", width=64, height=64, alpha=True)',
    'recipes = [',
    ...recipes.map(([suffix, expression]) => `    ("${suffix}", lambda: ${expression}),`),
    ']',
    'for index, (suffix, make_material) in enumerate(recipes):',
    '    obj = kit.geo.make_sphere(radius=0.45, segments=20, rings=12, name="KitMaterialSphere" + suffix, location=(index * 1.25, 0, 0.55), collection=bpy.context.scene.collection)',
    '    material = make_material()',
    '    assert material is not None and material.use_nodes',
    '    obj.data.materials.append(material)',
    '    assert obj.active_material == material',
  ].join('\n');
  await check('M3-03/eight_pbr_recipes', 'eight PBR recipes create and assign sphere materials', async () => {
    await applyScript('material_eight_recipes', recipeCode);
    const objects = await queryObjects('material');
    const evidence = recipes.map(([suffix]) => {
      const sphere = objectNamed(objects, `KitMaterialSphere${suffix}`);
      assert.equal(sphere.type, 'MESH');
      assert.ok(sphere.materialSlots.length > 0, `${suffix} sphere has no material slot`);
      const material = sphere.materialSlots[0];
      assert.ok(material.name === `KitMaterial${suffix}`, `${suffix} actual material=${material.name}`);
      for (const identifier of ['Base Color', 'Metallic', 'Roughness']) assert.ok(Object.hasOwn(material.principled, identifier), `${suffix} Principled identifier ${identifier} unavailable`);
      if (suffix === 'Glass') {
        assert.ok(Object.hasOwn(material.principled, 'IOR'), 'Glass Principled IOR identifier missing');
        assert.ok(Object.hasOwn(material.principled, 'Transmission Weight'), 'Glass Transmission Weight identifier missing');
      }
      return { recipe: suffix, material: material.name, principledIdentifiers: Object.keys(material.principled), baseColor: material.principled['Base Color'], metallic: material.principled.Metallic, roughness: material.principled.Roughness };
    });
    assert.equal(evidence.length, 8);
    return { recipeCount: evidence.length, evidence };
  });

  const focus = recipes.map(([suffix]) => `KitMaterialSphere${suffix}`);
  await check('M3-03/material_and_rendered_screenshots', 'MATERIAL and RENDERED view screenshots differ', async () => {
    await command('view.set', { changes: { workspace: 'modeling', shading: 'MATERIAL' } });
    await command('view.focus', { targets: focus, padding: 1.2 });
    const materialView = await command('view.get');
    assert.equal(materialView.shading, 'MATERIAL');
    const material = await captureArtifact('materials-MATERIAL.png');
    await command('view.set', { changes: { shading: 'RENDERED' } });
    const renderedView = await command('view.get');
    assert.equal(renderedView.shading, 'RENDERED');
    const rendered = await captureArtifact('materials-RENDERED.png');
    assert.notEqual(material.sha256, rendered.sha256, 'MATERIAL and RENDERED PNG digests must differ');
    return { material, rendered, differentPngDigests: true, viewModes: [materialView.shading, renderedView.shading] };
  });
}

async function uvAndQaCases() {
  const uvSetupCode = 'import dsh_blender_kit as kit\nobj = kit.geo.make_box((1.5, 1.2, 0.8), name="KitUvMesh", location=(0,0,0.4), collection=bpy.context.scene.collection)\nlayer = kit.uv.ensure_uv_layer(obj, name="KitUVMap")\nassert layer is not None and layer.name == "KitUVMap"';
  await check('M3-04/ensure_uv_layer', 'ensure_uv_layer creates and activates a named UV layer', async () => {
    await applyScript('uv_ensure_layer', uvSetupCode);
    const uvMesh = objectNamed(await queryObjects('uv'), 'KitUvMesh');
    assert.ok(uvMesh.uvLayers.length > 0 && uvMesh.uvLayers.includes('KitUVMap'));
    assert.equal(uvMesh.activeUvLayer, 'KitUVMap');
    return { uvLayers: uvMesh.uvLayers, activeUvLayer: uvMesh.activeUvLayer };
  });
  await check('M3-04/smart_uv_project', 'smart_uv_project generates UV coordinates', async () => {
    await applyScript('uv_smart_project', 'import dsh_blender_kit as kit\nobj = bpy.data.objects["KitUvMesh"]\nprojected = kit.uv.smart_uv_project([obj], angle_limit=66.0, island_margin=0.02)\nassert obj in projected and obj.data.uv_layers.active is not None');
    const uvMesh = objectNamed(await queryObjects('uv'), 'KitUvMesh');
    assert.ok(uvMesh.uvLayers.length > 0 && uvMesh.activeUvLayer === 'KitUVMap');
    return { uvLayers: uvMesh.uvLayers, activeUvLayer: uvMesh.activeUvLayer, vertices: uvMesh.vertices, triangles: uvMesh.triangles };
  });
  await check('M3-04/pack_islands', 'pack_islands preserves the active UV layer', async () => {
    await applyScript('uv_pack_islands', 'import dsh_blender_kit as kit\nobj = bpy.data.objects["KitUvMesh"]\npacked = kit.uv.pack_islands([obj], island_margin=0.02)\nassert obj in packed and obj.data.uv_layers.active is not None');
    const uvMesh = objectNamed(await queryObjects('uv'), 'KitUvMesh');
    assert.ok(uvMesh.uvLayers.length > 0 && uvMesh.activeUvLayer === 'KitUVMap');
    return { uvLayers: uvMesh.uvLayers, activeUvLayer: uvMesh.activeUvLayer, vertices: uvMesh.vertices, triangles: uvMesh.triangles };
  });

  await check('M3-04/uv-editing-screenshot', 'UV Editing workspace screenshot captured from live Blender', async () => {
    await command('view.set', { changes: { workspace: 'uv-editing', shading: 'SOLID' } });
    await command('view.focus', { targets: ['KitUvMesh'], padding: 1.2 });
    const view = await command('view.get');
    assert.equal(view.workspace, 'uv-editing');
    const evidence = await captureArtifact('uv-editing.png');
    return { workspace: view.workspace, activeUvLayer: objectNamed(await queryObjects('uv'), 'KitUvMesh').activeUvLayer, screenshot: evidence };
  });

  const qaCode = 'import dsh_blender_kit as kit\nplaced = kit.geo.make_box((1,1,1), name="KitPlaceOn", location=(4,0,9), collection=bpy.context.scene.collection)\nkit.qa.place_on(placed, 0)\nbbox = kit.qa.world_bbox(placed)\nassert abs(bbox["min"][2]) <= 0.002, bbox\nqa_a = kit.geo.make_box((1,1,1), name="KitOverlapA", location=(0,0,0.5), collection=bpy.context.scene.collection)\nqa_b = kit.geo.make_box((1,1,1), name="KitOverlapB", location=(0.25,0,0.5), collection=bpy.context.scene.collection)\nmanifold = kit.qa.check_manifold(qa_a)\nstats = kit.qa.scene_stats()\noverlap = kit.qa.overlaps(qa_a, qa_b)\nassert manifold["isManifold"] and manifold["nonManifoldEdges"] == 0, manifold\nassert stats["objects"] > 0 and stats["triangles"] > 0, stats\nassert overlap["overlap"] and overlap["volume"] > 0, overlap';
  await check('M3-04/qa_helpers', 'place_on, check_manifold, scene_stats and overlaps return verified results', async () => {
    await applyScript('qa_place_manifold_stats_overlaps', qaCode);
    const objects = await queryObjects('full');
    const placed = objectNamed(objects, 'KitPlaceOn');
    assert.ok(Math.abs(placed.bboxWorld.min[2]) <= 0.002, `placed minZ=${placed.bboxWorld.min[2]}`);
    const manifold = objectNamed(objects, 'KitOverlapA');
    assert.equal(manifold.nonManifoldEdges, 0);
    assert.ok(manifold.triangles > 0);
    const meshItems = objects.filter(item => item.type === 'MESH');
    const sceneStats = { objects: objects.length, meshes: meshItems.length, vertices: meshItems.reduce((sum, item) => sum + item.vertices, 0), triangles: meshItems.reduce((sum, item) => sum + item.triangles, 0) };
    assert.ok(sceneStats.objects > 0 && sceneStats.triangles > 0);
    const overlapA = objectNamed(objects, 'KitOverlapA').bboxWorld;
    const overlapB = objectNamed(objects, 'KitOverlapB').bboxWorld;
    const overlapDepths = overlapA.min.map((value, axis) => Math.min(overlapA.max[axis], overlapB.max[axis]) - Math.max(value, overlapB.min[axis]));
    const overlapVolume = overlapDepths.reduce((volume, depth) => volume * Math.max(depth, 0), 1);
    assert.ok(overlapDepths.every(depth => depth > 0) && overlapVolume > 0);
    return { placeOnMinZ: placed.bboxWorld.min[2], placeOnTolerance: 0.002, manifold: { nonManifoldEdges: manifold.nonManifoldEdges, vertices: manifold.vertices, triangles: manifold.triangles }, sceneStats, overlaps: { overlap: true, axes: overlapDepths.map(depth => depth > 0), volume: overlapVolume } };
  });
}

async function main() {
  await startup();
  await geoCases();
  await characterCases();
  await materialCases();
  await uvAndQaCases();
}

try {
  await main();
} catch (error) {
  fatal = { code: error.code, name: error.name, message: error.message, stack: error.stack, details: error.details };
  save('fatal.json', fatal);
  log(`✖ FATAL ${fatal.code || fatal.name}: ${fatal.message}`);
} finally {
  try { coordinator.dispose(); jobStore.dispose(); await viewport.dispose(); } catch (error) { fatal ??= { name: error.name, message: error.message, stack: error.stack }; }
  const requiredGroups = ['M3-01', 'M3-02', 'M3-03', 'M3-04'];
  const groups = Object.fromEntries(requiredGroups.map(group => [group, results.filter(row => row.id.startsWith(group)).every(row => row.status === 'PASS') && results.some(row => row.id.startsWith(group))]));
  const exitCode = startupPassed ? (fatal || results.some(row => row.status !== 'PASS') ? 1 : 0) : 2;
  const report = { taskId: 'V5-W6-KIT-EVIDENCE', runDir, workspaceKey, startupPassed, groups, results, fatal, exitCode, screenshots: results.flatMap(row => row.status === 'PASS' ? Object.values(row.detail ?? {}).filter(value => value && typeof value === 'object' && value.file) : []) };
  save('report.json', report);
  log(`Artifacts: ${runDir}`);
  log(`Group status: ${JSON.stringify(groups)}`);
  log(`Exit code: ${exitCode}`);
  process.exitCode = exitCode;
}
