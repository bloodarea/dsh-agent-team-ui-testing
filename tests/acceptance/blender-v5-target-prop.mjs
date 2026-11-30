import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdirSync, writeFileSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/index.js';

const taskId = 'V5-W7-TARGET-1-FINAL';
const root = fileURLToPath(new URL('../../', import.meta.url));
const runDir = join(root, 'tests/acceptance/runs', `target-prop-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const save = (name, data) => writeFileSync(join(runDir, name), JSON.stringify(data, null, 2));
const log = text => { console.log(text); writeFileSync(join(runDir, 'output.log'), `${text}\n`, { flag: 'a' }); };
const abort = new AbortController();
const workspaceKey = `v5-target-prop-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceRoot: root, owner: `target-prop-${process.pid}`, workspaceId: workspaceKey };
const viewport = createBlenderViewport({
  blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe',
  commandTimeoutMs: 90000,
});
const artifactStore = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: request => request.authorizeStore?.(request) ?? false });
const entry = createBlenderEnvironmentEntry({ viewport, artifactStore, resolveContext: async () => context });
const tools = new Map(entry.tools.map(tool => [tool.name, tool]));
const results = [];
let sequence = 0;
let stepSequence = 0;
let live;
let grantId;
let fatal;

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
  const stepId = `lamp_${++stepSequence}_${label.replace(/[^a-z0-9]+/gi, '_')}`;
  const result = await invoke('blender_scene_apply', { action: 'apply', ...live, mode: 'apply', ops: [
    { opId: 'script.exec', stepId, args: { code, limits: { timeoutMs: 90000, maxTriangles: 200000 } } },
  ] });
  assert.equal(result.effectState, 'committed', `${label}: scene.apply must commit`);
  return result;
}
async function query(kind = 'full') {
  const result = await invoke('blender_scene_query', { action: 'query', kind, ...live, includeUnmanaged: true, limit: 1000, cursor: '0' });
  assert.equal(result.ok, true);
  return result.data.items;
}
function overlapBounds(a, b) {
  const depths = [0,1,2].map(i => Math.min(a.bboxWorld.max[i], b.bboxWorld.max[i]) - Math.max(a.bboxWorld.min[i], b.bboxWorld.min[i]));
  return { overlap: depths.every(value => value > 0), penetrationM: depths };
}
async function check(id, title, action) {
  const start = Date.now();
  try {
    const detail = await action();
      const reportedStatus = detail?.checkStatus ?? 'PASS';
      results.push({ id, title, status: reportedStatus, detail, elapsedMs: Date.now() - start });
      log(`${reportedStatus} ${id} ${title}: ${JSON.stringify(detail)}`);
    return detail;
  } catch (error) {
    const failure = { code: error.code, message: error.message, details: error.details, stack: error.stack };
    results.push({ id, title, status: 'FAIL', error: failure, elapsedMs: Date.now() - start });
    log(`FAIL ${id} ${title}: ${failure.code || 'ERROR'} ${failure.message}`);
    save('report.json', { taskId, runDir, workspaceKey, live, results, fatal });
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
  assert.equal(bytes.readUInt32BE(16), result.data.width, 'PNG width matches capture metadata');
  assert.equal(bytes.readUInt32BE(20), result.data.height, 'PNG height matches capture metadata');
  const evidence = { file: join(runDir, filename), artifactId: result.data.artifactId, mediaType: stored.mediaType, bytes: bytes.length, sha256: digest(bytes), width: result.data.width, height: result.data.height, source: result.data.source, engine: result.data.engine ?? null, samples: result.data.samples ?? null, ...(result.data.views ? { layout: result.data.layout, views: result.data.views } : {}) };
  save(`${filename}.json`, evidence);
  return evidence;
}

async function main() {
  // Match the accepted live-harness GUI startup; no background mode is used.
  const initialFrame = await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey);
  const hello = await command('hello');
  assert.equal(hello.version, '5.3.0');
  assert.equal(hello.capabilities?.kit, true);
  save('hello.json', hello);
  const listed = await invoke('blender_project', { action: 'list' });
  live = listed.data.projects[0].live;
  assert.ok(live?.targetId && live?.generation);
  const status = await invoke('blender_control', { action: 'status', resource: 'scene' });
  grantId = status.data.challenge.grantId;
  save('startup.json', { hello, live, initialFrameBytes: (initialFrame.png || initialFrame).length, status: status.data });
  await check('whiteout', 'Create base, post and shade; first dimension and grounded checks', async () => {
    await command('project.lifecycle', { action: 'new', keepDefaults: false });
    const code = [
      'import dsh_blender_kit as kit',
      "base = kit.geo.lathe_profile([(0,0), (0.09,0), (0.09,0.018), (0.075,0.04), (0,0.04)], segments=48, name='LampBase')",
      "post = kit.geo.make_cylinder(radius=0.012, depth=0.24, segments=32, name='LampPost', location=(0,0,0.16))",
      "shade = kit.geo.lathe_profile([(0,0), (0.05,0), (0.085,0.025), (0.11,0.065), (0.11,0.075), (0.08,0.075), (0.05,0.045), (0,0.045)], segments=48, name='LampShade')",
      'shade.location = (0.14,0,0.285)',
      'kit.qa.place_on(base, 0)',
    ].join('\n');
    const receipt = await applyScript('whiteout', code);
    const items = await query();
    const base = items.find(item => item.name === 'LampBase');
    const post = items.find(item => item.name === 'LampPost');
    const shade = items.find(item => item.name === 'LampShade');
    assert.ok(base && post && shade, 'all three whiteout objects must read back');
    const expectedBase = [0.18, 0.18, 0.04];
    assert.ok(expectedBase.every((n, i) => Math.abs(base.bboxWorld.dimensions[i] - n) <= 0.002), `base dimensions=${JSON.stringify(base.bboxWorld.dimensions)}`);
    assert.ok(Math.abs(base.bboxWorld.min[2]) <= 0.002, `base minZ=${base.bboxWorld.min[2]}`);
    const verify = await invoke('blender_verify', { action: 'verify', source: 'live', ...live, grantId, assertions: [
      { id: 'base_grounded', kind: 'grounded', subject: 'LampBase', expected: true, tolerance: { value: 0.002, unit: 'm' } },
      { id: 'base_dimensions', kind: 'dimensions', subject: 'LampBase', expected: expectedBase, tolerance: { value: 0.002, unit: 'm' } },
    ] });
    save('whiteout-verify.json', verify.data);
    assert.equal(verify.data.status, 'pass');
    return { effectState: receipt.effectState, objects: [base, post, shade].map(o => ({ name: o.name, vertices: o.vertices, triangles: o.triangles, bboxWorld: o.bboxWorld })), verify: verify.data };
  });

  await check('assembly', 'Add sweep arm, socket, emissive bulb, switch and cable-port Boolean', async () => {
    const code = [
      'import bpy',
      'import dsh_blender_kit as kit',
      "base = bpy.data.objects['LampBase']",
      "cutter = kit.geo.make_cylinder(radius=0.006, depth=0.08, segments=32, name='LampCableCutter', location=(0.055,0,0.02))",
      "kit.geo.boolean_clean(base, cutter, 'DIFFERENCE', apply=True, remove_cutter=True)",
      "kit.geo.hard_surface_bevel_cut(base, width=0.0015, segments=2, apply=True)",
      "arm = kit.geo.sweep_tube([(0.022,0.12,0.28), (0.055,0.12,0.29), (0.12,0.12,0.315), (0.258,0.12,0.32)], radius=0.008, bevel=5, name='LampArm')",
      'bpy.ops.object.select_all(action="DESELECT")',
      'arm.select_set(True)',
      'bpy.context.view_layer.objects.active = arm',
      'bpy.ops.object.convert(target="MESH")',
      "hinge = kit.geo.make_cylinder(radius=0.009, depth=0.12, segments=24, name='LampHingeLink', location=(0.02,0.06,0.28))",
      'hinge.rotation_euler = (1.57079632679,0,0)',
      "shade_joint = kit.geo.make_sphere(radius=0.014, segments=24, rings=12, name='LampShadeJoint', location=(0.238,0.11,0.32))",
      "arm_post_overlap = kit.qa.overlaps(arm, bpy.data.objects['LampPost'])",
      "arm_shade_overlap = kit.qa.overlaps(arm, bpy.data.objects['LampShade'])",
      'assert not arm_post_overlap["overlap"], arm_post_overlap',
      'assert not arm_shade_overlap["overlap"], arm_shade_overlap',
      "socket = kit.geo.make_cylinder(radius=0.025, depth=0.014, segments=32, name='LampSocket', location=(0.14,0,0.233))",
      "bulb = kit.geo.make_sphere(radius=0.016, segments=32, rings=16, name='LampBulb', location=(0.14,0,0.207))",
      "switch = kit.geo.make_cylinder(radius=0.010, depth=0.006, segments=24, name='LampSwitch', location=(0.05,-0.045,0.045))",
    ].join('\n');
    const receipt = await applyScript('assembly-and-cut', code);
    const items = await query();
    const names = ['LampBase', 'LampPost', 'LampArm', 'LampShade', 'LampSocket', 'LampBulb', 'LampSwitch', 'LampHingeLink', 'LampShadeJoint'];
    for (const name of names) assert.ok(items.some(item => item.name === name), `missing ${name}`);
    const base = items.find(item => item.name === 'LampBase');
    assert.ok(base.nonManifoldEdges === 0, `base nonManifoldEdges=${base.nonManifoldEdges}`);
    const arm = items.find(item => item.name === 'LampArm');
    const post = items.find(item => item.name === 'LampPost');
    const shade = items.find(item => item.name === 'LampShade');
    const noOverlapEvidence = { armPost: overlapBounds(arm, post), armShade: overlapBounds(arm, shade) };
    assert.equal(noOverlapEvidence.armPost.overlap, false);
    assert.equal(noOverlapEvidence.armShade.overlap, false);
    return { effectState: receipt.effectState, partCount: names.length, noOverlapEvidence, parts: names.map(name => { const o = items.find(item => item.name === name); return { name, bboxWorld: o.bboxWorld, nonManifoldEdges: o.nonManifoldEdges }; }), booleanCutterRemoved: !items.some(item => item.name === 'LampCableCutter') };
  });

  await check('surface-and-lighting', 'Assign PBR metal/glass/emissive/rubber, UVs and illumination/camera', async () => {
    const code = [
      'import bpy',
      'import dsh_blender_kit as kit',
      "metal = kit.material.pbr_metal(name='Metal_Brushed', base_color=(0.58,0.34,0.12), metallic=0.92, roughness=0.27)",
      "glass = kit.material.pbr_glass(name='Glass_Shade', base_color=(0.94,0.88,0.72), roughness=0.18, transmission=1.0)",
      "glow = kit.material.pbr_emissive(name='Bulb_Glow', base_color=(1.0,0.72,0.34), emission_color=(1.0,0.55,0.18), emission_strength=5.0, roughness=0.28)",
      "rubber = kit.material.pbr_painted(name='Rubber_Button', base_color=(0.025,0.03,0.035), metallic=0.0, roughness=0.82, coat=0.0, wear=0.0)",
      "for name in ['LampBase','LampPost','LampArm','LampSocket','LampHingeLink','LampShadeJoint']:",
      '    bpy.data.objects[name].data.materials.append(metal)',
      "bpy.data.objects['LampShade'].data.materials.append(glass)",
      "bpy.data.objects['LampBulb'].data.materials.append(glow)",
      "bpy.data.objects['LampSwitch'].data.materials.append(rubber)",
      "meshes = [bpy.data.objects[name] for name in ['LampBase','LampPost','LampArm','LampShade','LampSocket','LampBulb','LampSwitch','LampHingeLink','LampShadeJoint']]",
      "kit.uv.smart_uv_project(meshes, angle_limit=66.0, island_margin=0.02)",
      "key_data = bpy.data.lights.new('Lamp_Key', type='AREA')",
      'key_data.energy = 45',
      'key_data.shape = "DISK"',
      'key_data.size = 0.65',
      "key = bpy.data.objects.new('Lamp_Key', key_data)",
      'bpy.context.scene.collection.objects.link(key)',
      'key.location = (0.35,-0.45,0.65)',
      "key.rotation_euler = (0.35,0.18,0.42)",
      "fill_data = bpy.data.lights.new('Lamp_Fill', type='AREA')",
      'fill_data.energy = 24',
      'fill_data.size = 0.45',
      "fill = bpy.data.objects.new('Lamp_Fill', fill_data)",
      'bpy.context.scene.collection.objects.link(fill)',
      'fill.location = (-0.38,-0.18,0.45)',
      "cam_data = bpy.data.cameras.new('Lamp_Camera')",
      'cam = bpy.data.objects.new("Lamp_Camera", cam_data)',
      'bpy.context.scene.collection.objects.link(cam)',
      'cam.location = (0.58,-0.92,0.50)',
      'from mathutils import Vector',
      'direction = Vector((0.08,0,0.18)) - cam.location',
      'cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()',
      'cam.data.lens = 58',
      'bpy.context.scene.camera = cam',
      'scene = bpy.context.scene',
      'scene.render.resolution_x = 960',
      'scene.render.resolution_y = 720',
      'scene.render.resolution_percentage = 100',
      'scene.render.image_settings.file_format = "PNG"',
      'scene.render.film_transparent = False',
      'scene.world.color = (0.035,0.04,0.055)',
    ].join('\n');
    const receipt = await applyScript('pbr-uv-light-camera', code);
    const uv = await query('uv');
    const materials = await query('material');
    const meshNames = ['LampBase','LampPost','LampArm','LampShade','LampSocket','LampBulb','LampSwitch'];
    const uvEvidence = meshNames.map(name => { const o = uv.find(item => item.name === name); assert.ok(o, `UV query missing ${name}`); assert.ok(o.activeUvLayer, `${name} lacks active UV`); return { name, layers: o.uvLayers, active: o.activeUvLayer }; });
    const materialNames = materials.flatMap(item => item.materialSlots ?? []).filter(slot => slot && typeof slot.name === 'string').map(slot => slot.name);
    for (const name of ['Metal_Brushed','Glass_Shade','Bulb_Glow','Rubber_Button']) assert.ok(materialNames.includes(name), `missing material ${name}`);
    save('surface-readback.json', { materials, materialNames, uvEvidence });
    return { effectState: receipt.effectState, materials: materialNames, uvEvidence, lights: ['Lamp_Key','Lamp_Fill'], camera: 'Lamp_Camera' };
  });

  await check('final-verify', 'Verify grounding, overall design dimensions, clearance/no-overlap and manifold topology', async () => {
    const items = await query();
    const meshes = items.filter(item => item.type === 'MESH' && item.bboxWorld?.min && item.bboxWorld?.max);
    const minZ = Math.min(...meshes.map(item => item.bboxWorld.min[2]));
    const maxZ = Math.max(...meshes.map(item => item.bboxWorld.max[2]));
    const totalHeight = maxZ - minZ;
    assert.ok(Math.abs(totalHeight - 0.36) <= 0.002, `overall height=${totalHeight}`);
    const assertions = [
      { id: 'base_grounded', kind: 'grounded', subject: 'LampBase', expected: true, tolerance: { value: 0.002, unit: 'm' } },
      { id: 'shade_dimensions', kind: 'dimensions', subject: 'LampShade', expected: [0.22,0.22,0.075], tolerance: { value: 0.003, unit: 'm' } },
      { id: 'base_manifold', kind: 'topology', subject: 'LampBase', expected: { nonManifoldEdges: 0 } },
      { id: 'shade_manifold', kind: 'topology', subject: 'LampShade', expected: { nonManifoldEdges: 0 } },
      { id: 'base_dimensions', kind: 'dimensions', subject: 'LampBase', expected: [0.18,0.18,0.04], tolerance: { value: 0.002, unit: 'm' } },
      { id: 'arm_post_no_overlap', kind: 'no_overlap', subject: 'LampArm', reference: 'LampPost', expected: true },
      { id: 'shade_base_clearance', kind: 'clearance', subject: 'LampShade', reference: 'LampBase', expected: [0.2, 0.5] },
    ];
    const result = await invoke('blender_verify', { action: 'verify', source: 'live', ...live, grantId, assertions });
    save('verify-report.json', result.data);
    assert.equal(result.data.status, 'pass', 'final verification must pass');
    assert.ok(result.data.assertions.every(assertion => assertion.status === 'pass'));
    return { status: result.data.status, reportArtifactId: result.data.reportArtifactId, designOverallHeightM: totalHeight, expectedOverallHeightM: 0.36, assertions: result.data.assertions };
  });

  await check('inspection-sheet', 'Capture 2x2 inspection sheet focused on lamp', async () => {
    const items = await query();
    const names = ['LampBase', 'LampPost', 'LampArm', 'LampShade', 'LampSocket', 'LampBulb', 'LampSwitch', 'LampHingeLink', 'LampShadeJoint'];
    const targets = names.map(name => {
      const item = items.find(candidate => candidate.name === name);
      assert.ok(item?.stableId, `missing stableId for ${name}`);
      return item.stableId;
    });
    await invoke('blender_view', { action: 'focus', ...live, targets, padding: 1.2 });
    await invoke('blender_view', { action: 'set', ...live, changes: { shading: 'MATERIAL' } });
    const focused = await invoke('blender_view', { action: 'get', ...live });
    save('inspection-sheet-focus.json', focused.data);
    const evidence = await captureFile('inspection-sheet.png', { source: 'inspection_sheet', layout: '2x2', views: ['front','right','top','iso_3_4'], shading: 'MATERIAL', resolution: { width: 960, height: 540 } });
    assert.equal(evidence.width, 1920);
    assert.equal(evidence.height, 1080);
    assert.deepEqual(evidence.views.map(view => view.label), ['front', 'right', 'top', 'iso_3_4']);
    const rects = evidence.views.map(view => view.rect);
    assert.deepEqual(rects, [[0,0,960,540],[960,0,960,540],[0,540,960,540],[960,540,960,540]]);
    for (let i = 0; i < rects.length; i++) for (let j = i + 1; j < rects.length; j++) {
      const [ax, ay, aw, ah] = rects[i]; const [bx, by, bw, bh] = rects[j];
      assert.ok(ax + aw <= bx || bx + bw <= ax || ay + ah <= by || by + bh <= ay, `overlapping view rects ${i}/${j}`);
    }
    assert.equal(rects.reduce((sum, [, , width, height]) => sum + width * height, 0), evidence.width * evidence.height);
    save('inspection-sheet-views.json', { width: evidence.width, height: evidence.height, views: evidence.views });
    return evidence;
  });
  await check('render-eevee', 'Capture 960x720 EEVEE render', async () => captureFile('render-eevee.png', { source: 'render', engine: 'EEVEE', samples: 64, resolution: { width: 960, height: 720 } }));
  await check('render-cycles', 'Capture 960x720 Cycles render', async () => captureFile('render-cycles.png', { source: 'render', engine: 'CYCLES', samples: 32, resolution: { width: 960, height: 720 } }));
  await check('save-blend', 'Save editable Blender project and verify sha256', async () => {
    const path = join(runDir, 'desk-lamp.blend');
    const result = await command('project.lifecycle', { action: 'saveAs', path });
    const bytes = readFileSync(path);
    assert.ok(bytes.length > 0);
    assert.equal(result.sha256, digest(bytes));
    return { path, bytes: bytes.length, sha256: digest(bytes), project: result };
  });
  await check('export-glb', 'Export GLB and verify sha256', async () => {
    const path = join(runDir, 'desk-lamp.glb');
    const result = await command('asset.io', { action: 'export', path, format: 'glb', selectedOnly: false, applyModifiers: true, embedTextures: true });
    const bytes = readFileSync(path);
    assert.ok(bytes.length > 0);
    assert.equal(result.sha256, digest(bytes));
    return { path, bytes: bytes.length, sha256: digest(bytes), export: result };
  });
}

try {
  await main();
} catch (error) {
  fatal = { code: error.code, message: error.message, details: error.details, stack: error.stack };
  save('fatal.json', fatal);
  log(`FATAL ${fatal.code || 'ERROR'} ${fatal.message}`);
} finally {
  try { await viewport.dispose(); } catch (error) { log(`dispose viewport: ${error.message}`); }
  try { await entry.dispose(); } catch (error) { log(`dispose entry: ${error.message}`); }
  save('report.json', { taskId, runDir, workspaceKey, live, results, fatal, artifacts: results.flatMap(item => item.detail?.file ? [{ path: item.detail.file, sha256: item.detail.sha256, bytes: item.detail.bytes }] : []) });
  log(`RUN_DIR ${runDir}`);
  if (fatal) process.exitCode = 1;
}
