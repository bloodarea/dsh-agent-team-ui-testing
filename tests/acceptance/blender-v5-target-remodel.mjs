import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, writeFileSync, readFileSync } from 'node:fs';
import { setTimeout as delay } from 'node:timers/promises';
import { decodePngToRgba } from '../../vision-t3.js';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/index.js';

const taskId = 'V5-W8-TARGET-4';
const deferControl = process.argv.includes('--defer-control');
const rollbackOnly = process.argv.includes('--rollback-only');
const gateExport = process.argv.includes('--gate-export');
const phase = process.argv.includes('--full') || rollbackOnly ? (deferControl ? 'full-deferred' : rollbackOnly ? 'rollback-only' : 'full') : 'baseline';
assert.ok(!(deferControl && (rollbackOnly || gateExport)), 'rollback validation requires real control');
const root = fileURLToPath(new URL('../../', import.meta.url));
const runDir = join(root, 'tests/acceptance/runs', `blender-v5-target-remodel-${phase}-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const inputDir = join(root, 'tests/acceptance/runs/target-prop-2026-11-27T13-17-11-172Z-39696');
const inputPath = join(inputDir, 'desk-lamp.glb');
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const save = (name, data) => writeFileSync(join(runDir, name), JSON.stringify(data, null, 2));
const log = text => { console.log(text); writeFileSync(join(runDir, 'output.log'), `${text}\n`, { flag: 'a' }); };
const abort = new AbortController();
const workspaceKey = `v5-target-remodel-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceRoot: root, owner: `target-remodel-${process.pid}`, workspaceId: workspaceKey };
const viewport = createBlenderViewport({ blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe', commandTimeoutMs: 90000 });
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
  const id = ++sequence;
  try {
    const result = await tools.get(name).execute(args, { signal: abort.signal });
    save(`tool-${id}.json`, { name, args, result });
    assert.equal(result.ok, true, `${name}/${args.action}: ${JSON.stringify(result.error)}`);
    return result;
  } catch (error) {
    save(`tool-${id}-error.json`, { name, args, error: { code: error.code, message: error.message, details: error.details, stack: error.stack } });
    throw error;
  }
}
async function query(ids) {
  const r = await invoke('blender_scene_query', { action: 'query', kind: 'full', ...live, includeUnmanaged: true, evaluated: true, limit: 1000, cursor: '0', ...(ids ? { ids } : {}) });
  return r.data.items;
}
async function check(id, action) {
  const start = Date.now();
  try {
    const detail = await action();
    results.push({ id, status: 'PASS', detail, elapsedMs: Date.now() - start });
    save('report.json', { taskId, phase, runDir, workspaceKey, live, results });
    log(`PASS ${id}${detail?.sha256 ? ` sha256=${detail.sha256}` : ''}`);
    return detail;
  } catch (error) {
    results.push({ id, status: 'FAIL', error: { code: error.code, message: error.message, details: error.details, stack: error.stack }, elapsedMs: Date.now() - start });
    throw error;
  }
}
async function capture(filename) {
  const r = await invoke('blender_capture', { action: 'capture', ...live, grantId, source: 'inspection_sheet', layout: '2x2', views: ['front','right','top','iso_3_4'], shading: 'MATERIAL', resolution: { width: 960, height: 540 }, timeoutMs: 30000 });
  const stored = await artifactStore.get({ workspaceId: workspaceKey, actor: context.owner, authorizeStore: () => true, artifactId: r.data.artifactId });
  const bytes = stored.bytes;
  assert.equal(bytes.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  writeFileSync(join(runDir, filename), bytes);
  const detail = { path: join(runDir, filename), sha256: digest(bytes), bytes: bytes.length, ...r.data };
  assert.equal(r.data.width, 1920);
  assert.equal(r.data.height, 1080);
  assert.equal(r.data.views.length, 4);
  save(`${filename}.json`, detail);
  return detail;
}
async function focus(targets) {
  await invoke('blender_view', { action: 'focus', ...live, targets, padding: 0.8 });
  return (await invoke('blender_view', { action: 'get', ...live })).data;
}
async function main() {
  // A dedicated real UI viewport, never --background; all mutations go through public tools.
  const frame = await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey);
  live = (await invoke('blender_project', { action: 'list' })).data.projects[0].live;
  assert.ok(live?.targetId && live?.generation);
  const readiness = await invoke('blender_capabilities', { action: 'status' });
  save('capabilities.json', readiness);
  assert.equal(readiness.data.readiness.dependency.status, 'ok');
  const control = await invoke('blender_control', { action: 'status', resource: 'scene', ...live });
  grantId = control.data.challenge?.grantId;
  save('startup.json', { live, initialFrameBytes: (frame.png || frame).length, control: control.data });
  await check('input-and-import', async () => {
    const bytes = readFileSync(inputPath);
    const input = { path: inputPath, bytes: bytes.length, sha256: digest(bytes) };
    assert.equal(bytes.length, 191872);
    await invoke('blender_project', { action: 'new', ...live, keepDefaultObjects: false });
    const listed = await invoke('blender_project', { action: 'list' });
    live = listed.data.projects.at(-1).live;
    const imported = await invoke('blender_project', { action: 'import', ...live, format: 'glb', path: inputPath });
    return { input, imported: imported.data };
  });
  const baseline = await check('baseline-external-9-parts', async () => {
    const items = await query();
    save('baseline-full.json', items);
    const meshes = items.filter(i => i.type === 'MESH');
    assert.equal(meshes.length, 9, `expected 9 imported meshes; got ${meshes.length}`);
    assert.ok(meshes.every(i => i.managedBy === 'external'), `managedBy=${JSON.stringify(meshes.map(i => [i.name, i.managedBy]))}`);
    for (const i of meshes) assert.ok(i.bboxWorld && i.stableId && i.vertices > 0 && i.triangles > 0);
    return { meshes: meshes.map(i => ({ name: i.name, stableId: i.stableId, managedBy: i.managedBy, bboxWorld: i.bboxWorld, vertices: i.vertices, triangles: i.triangles, materialSlots: i.materialSlots })) };
  });
  await invoke('blender_view', { action: 'set', ...live, changes: { workspace: 'modeling', shading: 'MATERIAL', overlays: { showOverlays: false } } });
  const baselineView = await focus(baseline.meshes.map(i => i.name));
  save('baseline-view.json', baselineView);
  await capture('baseline-warmup-inspection-sheet.png');
  const baselineSheet = await check('baseline-inspection-sheet', () => capture('baseline-inspection-sheet.png'));
  if (phase === 'baseline') return;
  await remodel(baseline, baselineView, baselineSheet);
}
function compact(i) {
  if (!i) return null;
  return { name: i.name, stableId: i.stableId, managedBy: i.managedBy, bboxWorld: i.bboxWorld, vertices: i.vertices, triangles: i.triangles,
    materialSlots: (i.materialSlots || []).map(m => ({ name: m.name, principled: m.principled })) };
}
function closeArray(actual, expected, tolerance = 0.00001) {
  assert.equal(actual.length, expected.length);
  actual.forEach((v, i) => assert.ok(Math.abs(v - expected[i]) <= tolerance, `index ${i}: ${v} vs ${expected[i]}`));
}
async function checkpoint(label) {
  if (deferControl) return { status: 'DEFERRED', label, reason: 'Lead-authorized partial run while task-22 repairs public control output projection; not a successful checkpoint.' };
  const r = await invoke('blender_control', { action: 'checkpoint', ...live, label });
  assert.ok(r.data.checkpointId, 'checkpointId required');
  return r.data;
}
async function script(label, targets, lines) {
  const r = await invoke('blender_scene_apply', { action: 'apply', ...live, ops: [{
    opId: 'script.exec', stepId: `remodel_${++stepSequence}_${label}`, args: {
      code: lines.join('\n'), allowUnmanaged: true, targetObjects: targets, rollbackOnError: true,
      limits: { timeoutMs: 30000, maxTriangles: 20000 },
    },
  }] });
  assert.equal(r.effectState, 'committed');
  return r.data;
}
async function verify(filename, assertions) {
  const r = await invoke('blender_verify', { action: 'verify', ...live, grantId, source: 'live', assertions });
  save(filename, r.data);
  assert.equal(r.data.status, 'pass', `${filename}: ${JSON.stringify(r.data.assertions)}`);
  return r.data;
}
async function fileEvidence(filename, args) {
  const path = join(runDir, filename);
  const r = await invoke('blender_project', { ...args, ...live, path });
  const bytes = readFileSync(path);
  assert.ok(bytes.length > 0);
  const sha256 = digest(bytes);
  const reported = r.data.project?.sha256 ?? r.data.sha256;
  assert.equal(reported, sha256, 'public project tool hash matches independently read file');
  const evidence = { path, bytes: bytes.length, sha256, toolResult: r.data };
  save(`${filename}.json`, evidence);
  return evidence;
}
function compareObject(actual, expected, label) {
  assert.ok(actual, `${label}: object exists`);
  assert.equal(actual.name, expected.name, label);
  assert.equal(actual.vertices, expected.vertices, `${label}: vertices`);
  assert.equal(actual.triangles, expected.triangles, `${label}: triangles`);
  closeArray(actual.bboxWorld.min, expected.bboxWorld.min);
  closeArray(actual.bboxWorld.max, expected.bboxWorld.max);
  assert.deepEqual(compact(actual).materialSlots, compact(expected).materialSlots, `${label}: material slots`);
}
function normalizedMaterial(name) { return name.replace(/\.\d{3,}$/, ''); }
function imageDifference(first, second) {
  const a = decodePngToRgba(readFileSync(first.path));
  const b = decodePngToRgba(readFileSync(second.path));
  assert.equal(a.ok, true); assert.equal(b.ok, true);
  assert.equal(a.width, b.width); assert.equal(a.height, b.height);
  let sum = 0, changedPixels = 0;
  for (let i = 0; i < a.rgba.length; i += 4) {
    let changed = false;
    for (let c = 0; c < 3; c++) {
      const delta = Math.abs(a.rgba[i + c] - b.rgba[i + c]);
      sum += delta; if (delta > 8) changed = true;
    }
    if (changed) changedPixels++;
  }
  return { meanAbsoluteChannelError: sum / (a.width * a.height * 3), changedPixelRatio: changedPixels / (a.width * a.height), channelTolerance: 8, width: a.width, height: a.height };
}
async function redoEdits() {
  const scripts = [
    ['redo_shade', ['LampShade'], ['import bpy', "shade = bpy.data.objects['LampShade']", 'shade.scale.x = shade.scale.x * 1.3', 'shade.scale.y = shade.scale.y * 1.3']],
    ['redo_post', ['LampPost'], ['import bpy', 'import dsh_blender_kit as kit', "post = bpy.data.objects['LampPost']", 'if post.data.users > 1:', '    post.data = post.data.copy()', "paint = kit.material.pbr_painted(name='LampPost_RedPaint', base_color=(0.65,0.015,0.01), metallic=0.0, roughness=0.28, coat=0.6, wear=0.0)", 'post.data.materials.clear()', 'post.data.materials.append(paint)']],
    ['redo_nameplate', ['LampBase'], ['import bpy', 'import dsh_blender_kit as kit', "plate = kit.geo.make_box(size=(0.045,0.018,0.003), name='LampNameplate', location=(-0.035,-0.025,0.0415))", "brass = kit.material.pbr_metal(name='Nameplate_Brass', base_color=(0.55,0.28,0.06), metallic=1.0, roughness=0.3)", 'plate.data.materials.append(brass)', 'kit.uv.smart_uv_project([plate], angle_limit=66.0, island_margin=0.02)']],
  ];
  for (const [label, targets, lines] of scripts) await script(label, targets, lines);
}
async function remodel(baseline, baselineView, baselineSheet) {
  const original = await query();
  const changes = [];
  let initialCheckpoint;
  await check('geometry-shade-xy-1_3', async () => {
    const before = await query();
    initialCheckpoint = await checkpoint('Before geometry: enlarge external LampShade XY by 1.3');
    const old = before.find(i => i.name === 'LampShade');
    await focus(['LampShade']);
    const receipt = await script('shade_xy_1_3', ['LampShade'], [
      'import bpy',
      "shade = bpy.data.objects['LampShade']",
      'shade.scale.x = shade.scale.x * 1.3',
      'shade.scale.y = shade.scale.y * 1.3',
    ]);
    const after = await query();
    const next = after.find(i => i.name === 'LampShade');
    closeArray(next.bboxWorld.dimensions, [0.286,0.286,0.075]);
    assert.equal(next.stableId, old.stableId);
    assert.equal(next.managedBy, 'external');
    assert.equal(next.triangles, old.triangles);
    for (const i of before.filter(i => i.name !== 'LampShade')) compareObject(after.find(n => n.name === i.name), i, `geometry untouched ${i.name}`);
    const verified = await verify('geometry-verify.json', [{ id: 'shade_dimensions_130pct_xy', kind: 'dimensions', subject: 'LampShade', expected: [0.286,0.286,0.075], tolerance: { unit: 'm', value: 0.00001 } }]);
    const focused = await focus(['LampShade']);
    const sheet = await capture('geometry-local-inspection-sheet.png');
    const detail = { category: 'geometry', checkpoint: initialCheckpoint, before: compact(old), after: compact(next), receipt, verified, focused, sheet };
    changes.push(detail); save('geometry-change.json', detail); return detail;
  });
  await check('material-post-red-paint', async () => {
    const before = await query();
    const cp = await checkpoint('Before material: replace LampPost metal with separate red paint');
    const old = before.find(i => i.name === 'LampPost');
    assert.equal(old.materialSlots[0].name, 'Metal_Brushed');
    const sharedUsers = before.filter(i => i.materialSlots?.some(m => m.name === 'Metal_Brushed')).map(i => i.name);
    await focus(['LampPost']);
    const receipt = await script('post_red_paint', ['LampPost'], [
      'import bpy', 'import dsh_blender_kit as kit',
      "post = bpy.data.objects['LampPost']",
      'if post.data.users > 1:', '    post.data = post.data.copy()',
      "paint = kit.material.pbr_painted(name='LampPost_RedPaint', base_color=(0.65,0.015,0.01), metallic=0.0, roughness=0.28, coat=0.6, wear=0.0)",
      'post.data.materials.clear()', 'post.data.materials.append(paint)',
    ]);
    const after = await query();
    const next = after.find(i => i.name === 'LampPost');
    assert.equal(next.materialSlots.length, 1);
    const paint = next.materialSlots[0];
    assert.equal(paint.name, 'LampPost_RedPaint');
    closeArray(paint.principled['Base Color'].value, [0.65,0.015,0.01,1]);
    assert.equal(paint.principled.Metallic.value, 0);
    assert.ok(Math.abs(paint.principled['Coat Weight'].value - 0.6) < 0.00001);
    closeArray(next.bboxWorld.dimensions, old.bboxWorld.dimensions);
    assert.equal(next.stableId, old.stableId);
    assert.equal(next.managedBy, 'external');
    assert.equal(next.vertices, old.vertices); assert.equal(next.triangles, old.triangles);
    for (const i of before.filter(i => i.name !== 'LampPost')) compareObject(after.find(n => n.name === i.name), i, `material untouched ${i.name}`);
    const verified = await verify('material-verify.json', [
      { id: 'painted_post_exists', kind: 'exists', subject: 'LampPost', expected: true },
      { id: 'post_dimensions_preserved', kind: 'dimensions', subject: 'LampPost', expected: [0.024,0.024,0.24], tolerance: { unit: 'm', value: 0.00001 } },
    ]);
    const focused = await focus(['LampPost']);
    const sheet = await capture('material-local-inspection-sheet.png');
    const detail = { category: 'material', checkpoint: cp, sharedUsersBefore: sharedUsers, independentMaterialReadback: { status: 'PASS', name: paint.name, baseColor: paint.principled['Base Color'].value, metallic: paint.principled.Metallic.value, coat: paint.principled['Coat Weight'].value }, before: compact(old), after: compact(next), receipt, verified, focused, sheet };
    changes.push(detail); save('material-change.json', detail); return detail;
  });
  await check('accessory-new-brass-nameplate', async () => {
    const before = await query();
    const cp = await checkpoint('Before accessory: add brass nameplate on top of LampBase');
    assert.ok(!before.some(i => i.name === 'LampNameplate'));
    await focus(['LampBase']);
    const receipt = await script('new_nameplate', ['LampBase'], [
      'import bpy', 'import dsh_blender_kit as kit',
      "plate = kit.geo.make_box(size=(0.045,0.018,0.003), name='LampNameplate', location=(-0.035,-0.025,0.0415))",
      "brass = kit.material.pbr_metal(name='Nameplate_Brass', base_color=(0.55,0.28,0.06), metallic=1.0, roughness=0.3)",
      'plate.data.materials.append(brass)',
      'kit.uv.smart_uv_project([plate], angle_limit=66.0, island_margin=0.02)',
    ]);
    const after = await query();
    assert.equal(after.filter(i => i.type === 'MESH').length, 10);
    const next = after.find(i => i.name === 'LampNameplate');
    assert.ok(next?.stableId);
    closeArray(next.bboxWorld.dimensions, [0.045,0.018,0.003]);
    assert.equal(next.triangles, 12);
    assert.equal(next.materialSlots[0].name, 'Nameplate_Brass');
    for (const i of before) compareObject(after.find(n => n.name === i.name), i, `accessory untouched ${i.name}`);
    const verified = await verify('accessory-verify.json', [
      { id: 'new_nameplate_exists', kind: 'exists', subject: 'LampNameplate', expected: true },
      { id: 'nameplate_dimensions', kind: 'dimensions', subject: 'LampNameplate', expected: [0.045,0.018,0.003], tolerance: { unit: 'm', value: 0.00001 } },
      { id: 'nameplate_manifold', kind: 'topology', subject: 'LampNameplate', expected: { nonManifoldEdges: 0 } },
    ]);
    const focused = await focus(['LampNameplate']);
    const sheet = await capture('accessory-local-inspection-sheet.png');
    const detail = { category: 'accessory', checkpoint: cp, before: null, after: compact(next), receipt, verified, focused, sheet };
    changes.push(detail); save('accessory-change.json', detail); return detail;
  });
  const final = await query();
  save('modified-full.json', final);
  const comparison = [...original.map(i => i.name), 'LampNameplate'].map(name => ({ part: name, before: compact(original.find(i => i.name === name)), after: compact(final.find(i => i.name === name)) }));
  save('comparison.json', comparison);
  const rows = comparison.map(r => `| ${r.part} | ${r.before?.bboxWorld.dimensions.map(n => n.toFixed(6)).join(' × ') || 'absent'} | ${r.after.bboxWorld.dimensions.map(n => n.toFixed(6)).join(' × ')} | ${r.before?.vertices ?? 0} → ${r.after.vertices} | ${r.before?.triangles ?? 0} → ${r.after.triangles} | ${r.before?.materialSlots.map(m => m.name).join(', ') || 'none'} | ${r.after.materialSlots.map(m => m.name).join(', ') || 'none'} |`);
  writeFileSync(join(runDir, 'comparison.md'), ['# M4-04 Remodel comparison', '', 'World dimensions in metres; complete min/max bounds and material inputs are in comparison.json.', '', '| Part | Before dimensions | After dimensions | Vertices | Triangles | Before material | After material |', '| --- | --- | --- | --- | --- | --- | --- |', ...rows, ''].join('\n'));
  await invoke('blender_view', { action: 'set', ...live, changes: { location: baselineView.view.location, distance: baselineView.view.distance, rotation: baselineView.view.rotation, projection: baselineView.view.projection, shading: 'MATERIAL' } });
  save('modified-view.json', (await invoke('blender_view', { action: 'get', ...live })).data);
  const afterSheet = await check('modified-inspection-sheet-different-hash', async () => {
    const sheet = await capture('modified-inspection-sheet.png');
    assert.notEqual(sheet.sha256, baselineSheet.sha256);
    return { ...sheet, baselineSha256: baselineSheet.sha256, hashesDiffer: true };
  });
  await check('confirmed-local-inspection-sheets', async () => {
    const sheets = [];
    // Revisit every edited part after the global sheet: material preview shaders
    // have now compiled, so these are the final visible local confirmations.
    for (const change of changes) {
      await focus([change.after.name]);
      const sheet = await capture(`${change.category}-confirmed-local-inspection-sheet.png`);
      change.confirmedLocalSheet = sheet;
      sheets.push({ category: change.category, part: change.after.name, ...sheet });
    }
    save('confirmed-local-inspection-sheets.json', sheets);
    return { sheets };
  });
  await invoke('blender_view', { action: 'set', ...live, changes: { location: baselineView.view.location, distance: baselineView.view.distance, rotation: baselineView.view.rotation, projection: baselineView.view.projection, shading: 'MATERIAL' } });
  let rollbackSheet;
  if (deferControl) results.push({ id: 'rollback-to-original-checkpoint', status: 'DEFERRED', detail: { reason: 'Explicit deferred mode does not prove checkpoint/rollback.' } });
  else {
    await check('rollback-to-original-checkpoint', async () => {
      const r = await invoke('blender_control', { action: 'rollback', ...live, checkpointId: initialCheckpoint.checkpointId });
      assert.equal(r.data.status, 'rolled_back');
      assert.equal(r.effectState, 'committed');
      const restored = await query();
      save('rollback-full.json', restored);
      assert.equal(restored.filter(i => i.type === 'MESH').length, 9);
      assert.ok(!restored.some(i => i.name === 'LampNameplate'));
      for (const old of original) {
        const current = restored.find(i => i.name === old.name);
        compareObject(current, old, `rollback ${old.name}`);
        assert.equal(current.managedBy, 'external');
        assert.equal(current.stableId, old.stableId);
      }
      closeArray(restored.find(i => i.name === 'LampShade').bboxWorld.dimensions, [0.22,0.22,0.075]);
      assert.equal(normalizedMaterial(restored.find(i => i.name === 'LampPost').materialSlots[0].name), 'Metal_Brushed');
      const verified = await verify('rollback-verify.json', [
        { id: 'original_shade_size_restored', kind: 'dimensions', subject: 'LampShade', expected: [0.22,0.22,0.075], tolerance: { unit: 'm', value: 0.00001 } },
        { id: 'original_post_dimensions', kind: 'dimensions', subject: 'LampPost', expected: [0.024,0.024,0.24], tolerance: { unit: 'm', value: 0.00001 } },
      ]);
      return { checkpointId: initialCheckpoint.checkpointId, status: r.data.status, effectState: r.effectState, undoAttempts: r.data.undoAttempts, meshCount: 9, everyOriginalIdentityAndGeometryAndMaterialRestored: true, nameplateAbsent: true, verified };
    });
    await invoke('blender_view', { action: 'set', ...live, changes: { location: baselineView.view.location, distance: baselineView.view.distance, rotation: baselineView.view.rotation, projection: baselineView.view.projection, shading: 'MATERIAL' } });
    rollbackSheet = await check('rollback-inspection-sheet-restored', async () => {
      await capture('rollback-warmup-inspection-sheet.png');
      const sheet = await capture('rollback-inspection-sheet.png');
      const difference = imageDifference(baselineSheet, sheet);
      save('rollback-image-difference.json', { baselineSha256: baselineSheet.sha256, rollbackSha256: sheet.sha256, ...difference });
      assert.ok(difference.meanAbsoluteChannelError <= 2 && difference.changedPixelRatio <= 0.02, `restored image differs: ${JSON.stringify(difference)}`);
      return { ...sheet, baselineSha256: baselineSheet.sha256, difference, restoredWithinTolerance: true };
    });
    const green = { taskId, status: 'PASS', stages: [1,2,3], checkpointId: initialCheckpoint.checkpointId, baselineSheet, afterSheet, rollbackSheet };
    save('stages-1-2-3-green.json', green);
    log(`STAGES_1_2_3_GREEN ${runDir}`);
    if (rollbackOnly) return;
    if (gateExport) {
      const continuePath = join(runDir, 'continue-stage4.json');
      log(`WAITING_STAGE4_GATE ${continuePath}`);
      const deadline = Date.now() + 20 * 60 * 1000;
      while (!existsSync(continuePath) && Date.now() < deadline) await delay(500);
      assert.ok(existsSync(continuePath), 'stage 4 gate timed out without inspection approval');
      assert.equal(JSON.parse(readFileSync(continuePath, 'utf8')).stages123Verified, true);
    }
    await check('redo-three-edits-after-verified-rollback', async () => {
      await redoEdits();
      const redone = await query(); save('redone-full.json', redone);
      assert.equal(redone.filter(i => i.type === 'MESH').length, 10);
      for (const expected of final) {
        const actual = redone.find(i => i.name === expected.name);
        const canonical = { ...actual, materialSlots: actual.materialSlots.map(m => ({ ...m, name: normalizedMaterial(m.name) })) };
        compareObject(canonical, expected, `redo ${expected.name}`);
      }
      for (const old of original) {
        const current = redone.find(i => i.name === old.name);
        assert.equal(current.stableId, old.stableId); assert.equal(current.managedBy, 'external');
      }
      return { meshCount: 10, allThreeEditsReproduced: true, originalIdentitiesPreserved: true };
    });
  }
  const blend = await check('save-remodeled-blend', () => fileEvidence('desk-lamp-remodeled.blend', { action: 'saveAs', overwrite: true }));
  const glb = await check('export-remodeled-glb', () => fileEvidence('desk-lamp-remodeled.glb', { action: 'export', format: 'glb', selectedOnly: false, applyModifiers: true, embedTextures: true }));
  if (!deferControl) await check('rollback-after-export-refused-without-scene-change', async () => {
    const before = await query();
    const args = { action: 'rollback', ...live, checkpointId: initialCheckpoint.checkpointId };
    let rejected;
    try {
      const result = await tools.get('blender_control').execute(args, { signal: abort.signal });
      rejected = { ok: result.ok, error: result.error, effectState: result.effectState };
    } catch (error) {
      rejected = { ok: false, error: { code: error.code, retryable: error.retryable, message: error.message, details: error.details }, effectState: error.details?.effectState };
    }
    save('rollback-after-export-rejection.json', { args, result: rejected });
    assert.equal(rejected.ok, false);
    assert.equal(rejected.error.code, 'REVISION_CONFLICT');
    assert.equal(rejected.error.retryable, false);
    assert.equal(rejected.error.details.runtimeCode, 'CHECKPOINT_UNREACHABLE');
    assert.equal(rejected.error.details.effectState, 'none');
    assert.equal(before.filter(i => i.type === 'MESH').length, 10);
    assert.equal(rejected.effectState, 'none');
    const after = await query(); save('after-rejected-rollback-full.json', after);
    assert.equal(after.filter(i => i.type === 'MESH').length, 10);
    assert.ok(after.some(i => i.name === 'LampNameplate'));
    assert.deepEqual(after.map(compact), before.map(compact));
    return { code: rejected.error.code, retryable: rejected.error.retryable, runtimeCode: rejected.error.details.runtimeCode, effectState: rejected.effectState, meshCount: 10, nameplatePresent: true, sceneUnchanged: true };
  });
  await check('reopen-saved-blend', async () => {
    await invoke('blender_project', { action: 'open', ...live, path: blend.path });
    live = (await invoke('blender_project', { action: 'list' })).data.projects[0].live;
    const reopened = await query();
    save('reopen-blend-full.json', reopened);
    assert.equal(reopened.filter(i => i.type === 'MESH').length, 10);
    for (const expected of final) compareObject(reopened.find(i => i.name === expected.name), expected, `reopen blend ${expected.name}`);
    return { meshCount: 10, dimensionsTopologyAndMaterialsMatchSavedVersion: true };
  });
  await check('roundtrip-exported-glb', async () => {
    await invoke('blender_project', { action: 'new', ...live, keepDefaultObjects: false });
    live = (await invoke('blender_project', { action: 'list' })).data.projects[0].live;
    await invoke('blender_project', { action: 'import', ...live, format: 'glb', path: glb.path });
    const reimported = await query();
    save('roundtrip-glb-full.json', reimported);
    assert.equal(reimported.filter(i => i.type === 'MESH').length, 10);
    // project.new clears objects but Blender may retain orphan material data blocks;
    // importing the same asset then adds collision suffixes. Prove the exported
    // names directly from the GLB JSON and retain every runtime rename below.
    const bytes = readFileSync(glb.path);
    assert.equal(bytes.readUInt32LE(0), 0x46546c67);
    assert.equal(bytes.readUInt32LE(16), 0x4e4f534a);
    const gltf = JSON.parse(bytes.subarray(20, 20 + bytes.readUInt32LE(12)).toString('utf8'));
    const exportedMaterials = (gltf.materials || []).map(m => m.name);
    const materialNameMapping = [];
    for (const expected of final) {
      const actual = reimported.find(i => i.name === expected.name);
      assert.ok(actual);
      closeArray(actual.bboxWorld.min, expected.bboxWorld.min);
      closeArray(actual.bboxWorld.max, expected.bboxWorld.max);
      assert.equal(actual.triangles, expected.triangles);
      const expectedNames = expected.materialSlots.map(m => m.name);
      const actualNames = actual.materialSlots.map(m => m.name);
      for (const name of expectedNames) assert.ok(exportedMaterials.includes(name), `GLB JSON missing material ${name}`);
      assert.deepEqual(actualNames.map(name => name.replace(/\.\d{3,}$/, '')), expectedNames);
      materialNameMapping.push({ part: expected.name, exported: expectedNames, reimported: actualNames });
    }
    save('glb-material-name-mapping.json', { exportedMaterials, materialNameMapping });
    const post = reimported.find(i => i.name === 'LampPost');
    closeArray(post.materialSlots[0].principled['Base Color'].value, [0.65,0.015,0.01,1]);
    assert.equal(post.materialSlots[0].principled.Metallic.value, 0);
    return { meshCount: 10, worldBoundsTrianglesMaterialIdentityAndRedColorPreserved: true, exportedMaterials, materialNameMapping, note: 'Only Blender material-name collision suffixes are normalized; exact GLB names are independently checked.' };
  });
  save('deliverables.json', { taskId, baselineSheet, afterSheet, rollbackSheet, blend, glb, checkpoints: changes.map(c => c.checkpoint), comparison });
  // Restore the actual saved editable deliverable as the final user-visible scene.
  await invoke('blender_project', { action: 'open', ...live, path: blend.path });
  live = (await invoke('blender_project', { action: 'list' })).data.projects[0].live;
  await invoke('blender_view', { action: 'set', ...live, changes: { workspace: 'modeling', shading: 'MATERIAL', overlays: { showOverlays: false } } });
  await focus(final.map(i => i.name));
  if (!deferControl) await check('final-delivery-report', async () => {
    const rejection = results.find(r => r.id === 'rollback-after-export-refused-without-scene-change');
    assert.equal(rejection?.status, 'PASS');
    assert.equal(comparison.length, 10);
    const sheets = { before: baselineSheet, after: afterSheet, rollback: rollbackSheet };
    for (const sheet of Object.values(sheets)) assert.equal(digest(readFileSync(sheet.path)), sheet.sha256);
    const summary = { taskId, status: 'DONE', coverage: 'full', checkpointId: initialCheckpoint.checkpointId,
      rollback: results.find(r => r.id === 'rollback-to-original-checkpoint').detail,
      sheets, postExportRollback: rejection.detail, blend, glb, comparison };
    save('delivery-summary.json', summary);
    const dimensions = item => item?.bboxWorld.dimensions.map(n => n.toFixed(6)).join(' × ') || 'absent';
    const materials = item => item?.materialSlots.map(m => m.name).join(', ') || 'none';
    const tableRows = comparison.map(row => `| ${row.part} | ${dimensions(row.before)} | ${dimensions(row.after)} | ${row.before?.triangles ?? 0} | ${row.after.triangles} | ${materials(row.before)} | ${materials(row.after)} |`);
    writeFileSync(join(runDir, 'handoff.md'), [
      '# V5-W8-TARGET-4 — verified remodel delivery', '', 'STATUS: DONE', `TASK_ID: ${taskId}`, '',
      'CHANGES: Acceptance script and generated run evidence only. No product code changes or git commit.', '',
      'TESTS: Stages 1–4 PASS through public tools on the real Blender UI, without --background. All nine external object identities survived the edits and rollback. Rollback restored the original shade and post material and removed the nameplate. Redo, saveAs, export, stale-checkpoint rejection, blend reopen and GLB roundtrip all passed.', '',
      `Checkpoint: ${initialCheckpoint.checkpointId}`, '',
      `Rollback image difference: ${JSON.stringify(rollbackSheet.difference)}`, '',
      '## Three inspection sheets', '', '| Stage | File | Bytes | SHA-256 |', '| --- | --- | ---: | --- |',
      ...Object.entries(sheets).map(([stage, sheet]) => `| ${stage} | ${sheet.path} | ${sheet.bytes} | ${sheet.sha256} |`), '',
      '## Ten-part comparison', '', 'World bbox dimensions in metres. Complete min/max bounds and material inputs are in comparison.json.', '',
      '| Part | Before bbox | After bbox | Before triangles | After triangles | Before material | After material |',
      '| --- | --- | --- | ---: | ---: | --- | --- |', ...tableRows, '',
      '## Post-export rollback safety', '', `Observed: ${JSON.stringify(rejection.detail)}`, '',
      'Full error envelope: rollback-after-export-rejection.json. Full scene before/after equality was asserted independently; 10 meshes and LampNameplate remain.', '',
      '## Deliverables', '', '| File | Bytes | SHA-256 |', '| --- | ---: | --- |',
      ...[blend, glb].map(file => `| ${file.path} | ${file.bytes} | ${file.sha256} |`), '',
      'BLOCKERS: none', '',
    ].join('\n'));
    return { status: 'DONE', comparisonRows: comparison.length, summaryPath: join(runDir, 'delivery-summary.json'), handoffPath: join(runDir, 'handoff.md') };
  });
}
try { await main(); }
catch (error) {
  fatal = { code: error.code, message: error.message, details: error.details, stack: error.stack };
  save('fatal.json', fatal);
  if (live) {
    try { save('failure-state-full.json', await query()); }
    catch (readbackError) { save('failure-state-error.json', { code: readbackError.code, message: readbackError.message }); }
  }
  log(`FATAL ${fatal.code || 'ERROR'} ${fatal.message}`);
} finally {
  try { await viewport.dispose(); } catch (error) { log(`dispose viewport: ${error.message}`); }
  try { await entry.dispose(); } catch (error) { log(`dispose entry: ${error.message}`); }
  save('report.json', { taskId, phase, runDir, workspaceKey, live, results, fatal, coverage: fatal ? 'blocked' : phase === 'baseline' ? 'baseline-only' : rollbackOnly ? 'stages-1-2-3-only' : deferControl ? 'partial-control-deferred' : 'full' });
  log(`RUN_DIR ${runDir}`);
  if (fatal) process.exitCode = 1;
}
