// Real Blender GUI acceptance for the remaining V5 view, asset and structural evidence.
// Run from repository root: node tests/acceptance/blender-v5-view-ops-live.mjs
// This deliberately composes the viewport and Blender tools directly; no plugin reload or --background.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';
import { createBlenderViewport, encodeViewportResponse } from '../../targets/three-d/runtime.js';
import { createBlenderCoordinator } from '../../targets/three-d/environment.js';
import { createBlenderTools } from '../../targets/three-d/tools.js';
import { ArtifactStore } from '../../targets/three-d/spec/index.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const runDir = join(root, 'tests/acceptance/runs', `${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const save = (name, value) => writeFileSync(join(runDir, name), JSON.stringify(value, null, 2));
const log = text => { console.log(text); writeFileSync(join(runDir, 'output.log'), text + String.fromCharCode(10), { flag: 'a' }); };
const sha256 = bytes => createHash('sha256').update(bytes).digest('hex');
const workspaceKey = `v5-view-ops-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceRoot: root, owner: `view-ops-${process.pid}`, workspaceId: workspaceKey };
const controller = new AbortController(); // long-lived: viewport.frame requires a non-undefined signal.
const launched = [];
const viewport = createBlenderViewport({
  blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe',
  commandTimeoutMs: 90000,
  spawnProcess(executable, args, options) {
    assert.ok(!args.includes('--background'), 'Real Blender GUI is required');
    const child = spawn(executable, args, options);
    launched.push({ executable, args, pid: child.pid, startedAt: new Date().toISOString() });
    save('launches.json', launched);
    child.stdout?.on('data', chunk => writeFileSync(join(runDir, 'runtime.stdout.log'), chunk, { flag: 'a' }));
    child.stderr?.on('data', chunk => writeFileSync(join(runDir, 'runtime.stderr.log'), chunk, { flag: 'a' }));
    return child;
  },
});
const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
const artifactStore = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: request => request.authorizeStore?.(request) ?? false });
const tools = new Map(createBlenderTools({ getViewport: () => viewport, coordinator, resolveContext: async () => context, artifactStore }).map(tool => [tool.name, tool]));
let sequence = 0;
const results = [];
let record;
async function cmd(op, payload = {}) {
  return viewport.command({ id: `v5-view-${++sequence}`, targetId: record?.targetId ?? workspaceKey, generation: record?.generation ?? 1, op, payload }, controller.signal, workspaceKey);
}
async function frame(label) {
  const result = await viewport.frame({ input: [], size: [960, 540], editors: [] }, controller.signal, workspaceKey);
  const png = result.png || result;
  assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  assert.equal(png.readUInt32BE(16), 960); assert.equal(png.readUInt32BE(20), 540);
  const file = `${String(++sequence).padStart(3, '0')}-${label}.png`;
  writeFileSync(join(runDir, file), png);
  const evidence = { file, sha256: sha256(png), bytes: png.length, headers: encodeViewportResponse(result).headers };
  save(`${file}.json`, evidence); return evidence;
}
async function invoke(name, args) {
  return tools.get(name).execute(args, { signal: controller.signal });
}
async function check(id, title, fn) {
  try {
    const detail = await fn(); results.push({ id, title, status: 'PASS', detail });
    log(`✔ ${id} ${title} ${JSON.stringify(detail ?? {})}`); return detail;
  } catch (error) {
    const detail = { code: error.code ?? error.name, message: error.message, stack: error.stack, details: error.details };
    results.push({ id, title, status: 'FAIL', error: detail }); log(`✖ ${id} ${title} ${JSON.stringify(detail)}`); throw error;
  } finally { save('report.json', { taskId: 'V5-W6-VIEW-OPS', runDir, results }); }
}
const liveArgs = () => ({ targetId: record.targetId, generation: record.generation });
const scene = () => cmd('scene.query', { kind: 'full', includeUnmanaged: true, limit: 1000 });
const dims = item => item.bboxWorld.max.map((v, i) => v - item.bboxWorld.min[i]);
function near(actual, expected, tolerance = 1e-4) {
  assert.ok(Array.isArray(actual) && actual.length === expected.length, JSON.stringify(actual));
  actual.forEach((v, i) => assert.ok(Number.isFinite(v) && Math.abs(v - expected[i]) <= tolerance, `${JSON.stringify(actual)} != ${JSON.stringify(expected)}`));
}

async function main() {
  try {
    await check('BOOT', 'cold GUI frame before hello and direct tool composition', async () => {
      assert.equal(viewport.status(workspaceKey).state, 'cold');
      const initial = await frame('cold-before-hello');
      assert.notEqual(viewport.status(workspaceKey).state, 'cold');
      const hello = await cmd('hello');
      record = coordinator.record(context);
      assert.equal(hello.version, '5.3.0');
      return { version: hello.version, launcherPid: viewport.status(workspaceKey).pid, targetId: record.targetId, generation: record.generation, initial };
    });
    await check('FOCUS', 'padding distance ratio, default and preset compatibility', async () => {
      const focus = async padding => {
        const value = await invoke('blender_view', { action: 'focus', ...liveArgs(), targets: ['Cube'], ...(padding === undefined ? {} : { padding }) });
        const observed = await cmd('view.get');
        assert.ok(Math.abs(value.data.view.distance - observed.distance) < 1e-5);
        near(observed.location, [0, 0, 0]);
        return observed.distance;
      };
      const small = await focus(0.5), large = await focus(2.0), defaultDistance = await focus();
      assert.ok(large > small * 3.99 && large < small * 4.01);
      assert.ok(Math.abs(defaultDistance / small - 2.3) < 0.001);
      const preset = await invoke('blender_view', { action: 'preset', ...liveArgs(), preset: 'front', target: 'Cube' });
      assert.ok(Math.abs(preset.data.view.distance - defaultDistance) < 1e-5);
      for (const padding of [true, '1.2', 0, -1, 10.01]) {
        await assert.rejects(() => cmd('view.focus', { targets: ['Cube'], padding }), /invalid focus padding/);
      }
      await focus(1.2);
      return { small, large, ratio: large / small, defaultDistance, presetDistance: preset.data.view.distance, formula: 'radius / sin(half_fov) * padding; default padding=1.15', frame: await frame('focus-padding-1.2') };
    });
    for (const workspace of ['layout', 'modeling', 'sculpting', 'uv-editing', 'texture-paint', 'shading', 'animation', 'rendering', 'compositing']) {
      await check(`A-workspace-${workspace}`, 'M1-02 workspace and frame header', async () => {
        const set = await invoke('blender_view', { action: 'set', ...liveArgs(), changes: { workspace } });
        const observed = await cmd('view.get');
        const image = await frame(`workspace-${workspace}`);
        assert.equal(image.headers['X-DSH-Blender-Workspace'], workspace);
        assert.equal(set.data.view.workspace, workspace); assert.equal(observed.workspace, workspace);
        if (['rendering', 'compositing'].includes(workspace)) {
          // V6 contract 4.1.1: a workspace without VIEW_3D reports viewAvailable=false and
          // omits the numeric view fields entirely (no half-null arrays, no null placeholders).
          assert.equal(observed.viewAvailable ?? set.data.view.viewAvailable, false);
          assert.ok(typeof (set.data.view.viewWarning ?? set.data.view.warning) === 'string');
          for (const key of ['shading', 'overlays', 'projection', 'rotation', 'location', 'distance']) {
            assert.equal(observed[key] ?? null, null, `top-level ${key} omitted`);
            assert.equal(Object.hasOwn(set.data, key), false, `flat ${key} omitted`);
            assert.equal(set.data.view[key] ?? null, null, `nested view omits ${key}`);
          }
        }
        return { workspace, shading: observed.shading, warning: set.data.view.warning ?? null, image };
      });
    }
    await invoke('blender_view', { action: 'set', ...liveArgs(), changes: { workspace: 'layout' } });
    for (const shading of ['WIREFRAME', 'SOLID', 'MATERIAL', 'RENDERED']) {
      await check(`A-shading-${shading}`, 'M1-02 shading independent readback', async () => {
        await invoke('blender_view', { action: 'set', ...liveArgs(), changes: { shading } });
        const observed = await cmd('view.get'); assert.equal(observed.shading, shading);
        return { shading: observed.shading, image: await frame(`shading-${shading}`) };
      });
    }
    await check('A-overlays', 'M1-02 overlay flags on and off', async () => {
      const observations = [];
      for (const enabled of [true, false]) {
        const overlays = { showAxis: false, showStats: false, showWireframes: enabled, showFaceOrientation: enabled, showOverlays: enabled };
        await invoke('blender_view', { action: 'set', ...liveArgs(), changes: { shading: 'SOLID', overlays } });
        const observed = await cmd('view.get'); assert.deepEqual(observed.overlays, overlays); observations.push(observed.overlays);
      }
      await invoke('blender_view', { action: 'set', ...liveArgs(), changes: { overlays: { showOverlays: true } } });
      return { observations, image: await frame('overlays') };
    });
    for (const format of ['gltf', 'fbx', 'obj']) {
      await check(`B-${format}`, 'M1-07 export real file then re-import geometry', async () => {
        const path = join(runDir, `roundtrip.${format}`);
        const exported = await invoke('blender_project', { action: 'export', ...liveArgs(), path, format, selectedOnly: false, applyModifiers: true, overwrite: false });
        assert.equal(exported.data.status, 'exported'); assert.ok(existsSync(path) && statSync(path).size > 0);
        const bytes = readFileSync(path), digest = sha256(bytes); assert.equal(exported.data.sha256, digest);
        const before = await scene();
        const imported = await invoke('blender_project', { action: 'import', ...liveArgs(), path, format });
        const after = await scene();
        assert.equal(imported.data.status, 'imported'); assert.ok(after.objects.length > before.objects.length);
        const names = new Set(before.objects.map(item => item.name));
        const added = after.objects.filter(item => !names.has(item.name));
        assert.ok(added.some(item => item.type === 'MESH' && item.vertices > 0 && item.faces > 0));
        save(`roundtrip-${format}-readback.json`, { before, after, exported, imported });
        return { path, bytes: bytes.length, sha256: digest, before: before.objects.length, after: after.objects.length, importedMeshes: added.filter(item => item.type === 'MESH').map(item => ({ name: item.name, vertices: item.vertices, faces: item.faces })) };
      });
    }
    await check('B-obj-embed', 'M1-07 OBJ embedded textures unavailable before write', async () => {
      const path = join(runDir, 'unsupported.obj');
      await assert.rejects(() => invoke('blender_project', { action: 'export', ...liveArgs(), path, format: 'obj', embedTextures: true }), error => error.code === 'CAPABILITY_UNAVAILABLE');
      assert.equal(existsSync(path), false); return { code: 'CAPABILITY_UNAVAILABLE', fileCreated: false };
    });
    const sceneId = 'scn_view_ops';
    const apply = ops => invoke('blender_scene_apply', { action: 'apply', mode: 'apply', ...liveArgs(), ops: ops.map(([opId, args]) => ({ opId, opVersion: 1, stepId: `step_${++sequence}`, args: opId === 'script.exec' ? args : { sceneId, ...args } })) });
    const queryOne = async stableId => (await scene()).objects.find(item => item.stableId === stableId);
    await check('C-grid-negative', 'M2-04 missing required grid subdivisions rejected before mutation', async () => {
      const before = await scene();
      await assert.rejects(() => apply([['mesh.primitive', { stableId: 'part_invalid_grid', shape: { kind: 'grid', size: [2, 2, 1] } }]]), error => ['SCHEMA_INVALID', 'SEMANTIC_INVALID'].includes(error.code));
      const after = await scene(); assert.equal(after.objects.length, before.objects.length);
      assert.ok(!after.objects.some(item => item.stableId === 'part_invalid_grid'));
      return { rejected: true, objectsBefore: before.objects.length, objectsAfter: after.objects.length };
    });
    const shapes = [
      { kind: 'sphere', radius: 1, segments: 16, rings: 8 },
      { kind: 'icosphere', radius: 1, subdivisions: 2 },
      { kind: 'cone', radius1: 1, radius2: 0.25, depth: 2, segments: 16 },
      { kind: 'torus', majorRadius: 1, minorRadius: 0.25, majorSegments: 16, minorSegments: 8 },
      { kind: 'plane', size: [2, 2] },
      { kind: 'grid', size: [2, 2, 1], xSegments: 4, ySegments: 4 },
    ];
    for (let index = 0; index < shapes.length; index++) {
      const shape = shapes[index], stableId = `part_${shape.kind}`;
      await check(`C-shape-${shape.kind}`, 'M2-04 native primitive topology and world bounds', async () => {
        await apply([['mesh.primitive', { stableId, shape }], ['object.transform', { stableId, translation: [index * 3, 6, 0], rotation: [1, 0, 0, 0], scale: [1, 1, 1] }]]);
        const item = await queryOne(stableId); assert.equal(item.type, 'MESH'); assert.ok(item.vertices > 0 && item.faces > 0 && item.triangles > 0);
        near(item.location, [index * 3, 6, 0]);
        const expected = shape.kind === 'torus' ? [2.5, 2.5, 0.5] : ['plane', 'grid'].includes(shape.kind) ? [2, 2, 0] : [2, 2, 2];
        near(dims(item), expected, shape.kind === 'icosphere' ? 0.31 : 1e-4);
        save(`${stableId}.json`, item); return { stableId, vertices: item.vertices, faces: item.faces, triangles: item.triangles, dimensions: dims(item) };
      });
    }
    await check('C-modifier-apply', 'M2-04 modifier stack removal and baked topology', async () => {
      const target = { stableId: 'part_grid' };
      await apply([['modifier.ensure', { target, modifier: { name: 'EvidenceSolidify', type: 'SOLIDIFY', params: { thickness: 0.2, offset: 0 } } }]]);
      const before = await queryOne('part_grid'); assert.ok(before.modifierStack.some(modifier => modifier.name === 'EvidenceSolidify'));
      await apply([['modifier.apply', { target, modifierName: 'EvidenceSolidify' }]]);
      const after = await queryOne('part_grid'); assert.ok(!after.modifierStack.some(modifier => modifier.name === 'EvidenceSolidify'));
      assert.ok(after.vertices > before.vertices && after.faces > before.faces); assert.ok(dims(after)[2] > 0.19);
      save('modifier-apply-readback.json', { before, after }); return { beforeVertices: before.vertices, afterVertices: after.vertices, afterFaces: after.faces, stack: after.modifierStack, dimensions: dims(after) };
    });
    for (const [index, method] of ['SMART_PROJECT', 'CUBE_PROJECT', 'ANGLE_BASED'].entries()) {
      await check(`C-uv-${method}`, 'M2-04 unwrap and native UV readback', async () => {
        const stableId = ['part_sphere', 'part_cone', 'part_grid'][index];
        const before = await queryOne(stableId);
        await apply([['script.exec', { code: `obj = bpy.data.objects[${JSON.stringify(before.name)}]\nfor layer in list(obj.data.uv_layers):\n    obj.data.uv_layers.remove(layer)`, targetObjects: [stableId] }]]);
        assert.deepEqual((await queryOne(stableId)).uvLayers, []);
        await apply([['uv.unwrap', { target: { stableId }, method, angleLimit: 66, islandMargin: 0.02, packIslands: true }]]);
        const item = await queryOne(stableId); assert.ok(item.uvLayers.length > 0 && item.activeUvLayer);
        save(`uv-${method}.json`, item); return { method, stableId, uvLayers: item.uvLayers, activeUvLayer: item.activeUvLayer };
      });
    }
    for (const [index, preset] of ['pbr_metal', 'pbr_wood', 'pbr_glass'].entries()) {
      await check(`C-material-${preset}`, 'M2-04 material preset and assigned shader readback', async () => {
        const stableId = ['part_sphere', 'part_cone', 'part_torus'][index];
        await apply([['material.preset', { stableId: `mat_${preset}`, preset, params: { baseColor: [0.3, 0.5, 0.7], metallic: 0.6, roughness: 0.4 }, assignTo: { stableId } }]]);
        const item = await queryOne(stableId); assert.ok(item.materialSlots.some(material => material?.stableId === `mat_${preset}`));
        save(`material-${preset}.json`, item.materialSlots); return { preset, stableId, materials: item.materialSlots };
      });
    }
    await check('C-material-image', 'material imageName passes unchanged to kernel and texture recipe', async () => {
      await apply([['script.exec', { code: "image = bpy.data.images.new('ViewOpsTexture', width=2, height=2)\nimage.generated_color = (0.2, 0.4, 0.8, 1)", targetObjects: [] }]]);
      await apply([['material.preset', { stableId: 'mat_image', preset: 'from_image_texture', params: { imageName: 'ViewOpsTexture', roughness: 0.3 }, assignTo: { stableId: 'part_plane' } }]]);
      const item = await queryOne('part_plane'); assert.ok(item.materialSlots.some(material => material?.stableId === 'mat_image'));
      await apply([['script.exec', { code: "material = bpy.data.materials['mat_image']\ntextures = [node for node in material.node_tree.nodes if node.bl_idname == 'ShaderNodeTexImage']\nassert len(textures) == 1\nassert textures[0].image.name == 'ViewOpsTexture'", targetObjects: [] }]]);
      save('material-image-readback.json', item.materialSlots);
      return { preset: 'from_image_texture', imageName: 'ViewOpsTexture', materialSlots: item.materialSlots, textureNodeReadback: 'image identity asserted in bpy' };
    });
    await check('C-light-camera', 'M2-04 light and camera ensure with scene readback', async () => {
      const value = await apply([
        ['light.ensure', { stableId: 'lig_evidence', lightType: 'AREA', location: [3, 3, 8], energy: 600, color: [1, 0.9, 0.8], size: 4 }],
        ['camera.ensure', { stableId: 'cam_evidence', location: [12, -12, 9], lens: 50, clipStart: 0.1, clipEnd: 1000, makeActive: true }],
      ]);
      const light = await queryOne('lig_evidence'), camera = await queryOne('cam_evidence');
      assert.equal(light.type, 'LIGHT'); assert.equal(camera.type, 'CAMERA'); near(light.location, [3, 3, 8]); near(camera.location, [12, -12, 9]);
      save('light-camera-readback.json', { value, light, camera });
      await invoke('blender_view', { action: 'focus', ...liveArgs(), targets: shapes.map(shape => `part_${shape.kind}`), padding: 1.2 });
      await invoke('blender_view', { action: 'preset', ...liveArgs(), preset: 'iso_3_4' });
      return { light: { name: light.name, type: light.type }, camera: { name: camera.name, type: camera.type }, image: await frame('six-shapes') };
    });
    await check('D-rig', 'M2-06 rig evidence on controlled unrigged mesh with negative control', async () => {
      const item = await queryOne('part_grid');
      assert.ok(item.rig); assert.deepEqual(item.rig.armatures, []); assert.deepEqual(item.rig.vertexGroups, []); assert.equal(item.rig.unweightedVertices, item.vertices);
      const expected = { armatures: [], vertexGroups: [], unweightedVertices: item.vertices, maxWeightNormalizationDeviation: 1 };
      const value = await invoke('blender_verify', { action: 'verify', source: 'live', ...liveArgs(), assertions: [{ id: 'rig_baseline', kind: 'rig', subject: 'part_grid', expected }] });
      assert.equal(value.data.status, 'pass');
      const negative = await invoke('blender_verify', { action: 'verify', source: 'live', ...liveArgs(), assertions: [{ id: 'rig_negative', kind: 'rig', subject: 'part_grid', expected: { unweightedVertices: 0 } }] });
      assert.equal(negative.data.status, 'fail'); save('rig-verification.json', { item, value, negative });
      return { expected, pass: value.data, negative: negative.data, coverage: 'unrigged mesh evidence and negative control; no deformed armature fixture' };
    });
    await check('D-relations', 'M2-06 relations unknown recorded as task-14 dependency', async () => {
      const value = await invoke('blender_verify', { action: 'verify', source: 'live', ...liveArgs(), assertions: [
        { id: 'contact_probe', kind: 'contact', subject: 'part_grid', expected: true },
        { id: 'clearance_probe', kind: 'clearance', subject: 'part_grid', expected: 1, tolerance: { value: 0.001, unit: 'm' } },
        { id: 'overlap_probe', kind: 'no_overlap', subject: 'part_grid', expected: true },
      ] });
      assert.equal(value.data.status, 'inconclusive'); assert.ok(value.data.assertions.every(item => item.status === 'unknown'));
      const detail = { ...value.data, blocker: '阻塞于 task-14：内核尚未产出 relations 字段', coverage: 'blocked' };
      save('relations-blocked-task-14.json', detail); return detail;
    });
  } finally {
    await viewport.dispose(); coordinator.dispose();
    save('report.json', { taskId: 'V5-W6-VIEW-OPS', runDir, results });
  }
}
try { await main(); log(`Artifacts: ${runDir}`); log('Exit code: 0'); }
catch (error) { log(`Exit code: 1 (${error.code ?? error.name}: ${error.message})`); process.exitCode = 1; }
