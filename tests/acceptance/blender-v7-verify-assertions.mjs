// Real Blender GUI assertion acceptance. Uses a private runtime, never the shared target.
// Run: node tests/acceptance/blender-v7-verify-assertions.mjs
import assert from 'node:assert/strict';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderTools } from '../../targets/three-d/tools.js';
import { createBlenderCoordinator } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/artifact-store.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const outDir = join(root, 'output/blender-v7/asserts');
mkdirSync(outDir, { recursive: true });
const workspaceKey = `blender-v7-asserts-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceId: workspaceKey, workspaceRoot: root, owner: `asserts-${process.pid}` };
const abort = new AbortController();
const viewport = createBlenderViewport({ blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe' });
const artifactStore = new ArtifactStore({ rootDir: join(outDir, 'artifacts'), authorize: request => request.authorizeStore?.(request) ?? false });
const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
const tools = new Map(createBlenderTools({ getViewport: () => viewport, coordinator, resolveContext: async () => context, artifactStore }).map(tool => [tool.name, tool]));
const report = { taskId: 'V7-W2-ASSERTS', workspaceKey, startedAt: new Date().toISOString(),
  kernelSha256: createHash('sha256').update(readFileSync(join(root, 'targets/three-d/agent_runtime.py'))).digest('hex'), cases: [] };
const save = () => {
  writeFileSync(join(outDir, 'report.json'), JSON.stringify(report, null, 2));
  writeFileSync(join(outDir, 'receipts.json'), JSON.stringify({ taskId: report.taskId, identity: report.identity,
    cases: report.cases.map(entry => ({ kind: entry.kind, polarity: entry.polarity, expected: entry.expectedVerdict,
      status: entry.verify?.status, accepted: entry.accepted, actual: entry.actual, screenshot: entry.screenshot, error: entry.error })),
    visualComparisons: report.visualComparisons,
    cleanup: report.cleanup, cleanupError: report.cleanupError, finishedAt: report.finishedAt }, null, 2));
};
function projectActual(kind, actual) {
  if (!actual) return actual;
  if (kind === 'rig') return { armatures: actual.armatures, unweightedVertices: actual.unweightedVertices, maxWeightNormalizationDeviation: actual.maxWeightNormalizationDeviation };
  if (kind === 'material') return { materialSlotCount: actual.materialSlotCount, emptySlotCount: actual.emptySlotCount,
    smoothRatio: actual.smoothRatio, slots: actual.materialSlots?.map(slot => ({ hasMaterial: slot.hasMaterial,
      principledPresent: slot.principledPresent, principledConnected: slot.principledConnected,
      images: slot.imageTextures?.map(image => ({ imageDatablockName: image.imageDatablockName, imageExists: image.imageExists, connectedToPrincipled: image.connectedToPrincipled })) })) };
  if (kind === 'animation') return { actionName: actual.actionName, keyframeCount: actual.keyframeCount,
    displacement: actual.displacement, sampleFramesApplied: actual.sampleFramesApplied, sampleFramesClamped: actual.sampleFramesClamped };
  return { support: actual.support, contains: actual.contains, evidence: actual.evidence };
}
let live; let sequence = 0;
async function invoke(name, args) {
  for (let attempt = 0; ; attempt++) {
    try { return await tools.get(name).execute(args, { signal: abort.signal }); }
    catch (error) { if (error.code !== 'BLENDER_BUSY' || attempt >= 10) throw error; await delay(1500); }
  }
}
const command = (op, payload = {}) => viewport.command({ id: `assert-cmd-${++sequence}`, targetId: workspaceKey, generation: 1, op, payload }, abort.signal, workspaceKey);
async function script(label, code) {
  const receipt = await invoke('blender_scene_apply', { action: 'apply', ...live, mode: 'apply', ops: [
    { opId: 'script.exec', stepId: label, args: { code, limits: { timeoutMs: 90000 } } },
  ] });
  assert.equal(receipt.effectState, 'committed', `${label} must commit`);
  return receipt;
}
async function query(kind = 'full') {
  return (await invoke('blender_scene_query', { action: 'query', ...live, kind, includeUnmanaged: true, limit: 1000 })).data;
}
async function clean() {
  await script('assert_cleanup', `import bpy
for obj in list(bpy.data.objects):
    if obj.name.startswith("V7Assert"):
        bpy.data.objects.remove(obj, do_unlink=True)
for collection in [bpy.data.meshes, bpy.data.armatures, bpy.data.materials, bpy.data.images, bpy.data.actions]:
    for block in list(collection):
        if block.name.startswith("V7Assert") and block.users == 0:
            collection.remove(block)
assert not any(obj.name.startswith("V7Assert") for obj in bpy.data.objects)
assert not any(block.name.startswith("V7Assert") for collection in [bpy.data.meshes, bpy.data.armatures, bpy.data.materials, bpy.data.images, bpy.data.actions] for block in collection)
`);
  const after = await query();
  assert.equal(after.truncated, false);
  const leftovers = after.items.filter(item => item.name.startsWith('V7Assert')).map(item => item.name);
  assert.deepEqual(leftovers, []);
  return { leftovers, queryTruncated: after.truncated };
}
async function capture(label, targets) {
  const kind = label.split('-')[0];
  let capturedState;
  if (kind === 'animation') {
    const frameNumber = label.endsWith('positive') ? 20 : 1;
    await script('animation_evidence_frame', `import bpy\nbpy.context.scene.frame_set(${frameNumber})\nbpy.context.view_layer.update()\n`);
    const observed = await query('animation');
    capturedState = { frameCurrent: observed.frameCurrent,
      objectLocation: observed.items.find(item => item.name === 'V7AssertAnimation')?.location };
    assert.equal(capturedState.frameCurrent, frameNumber);
    assert.equal(capturedState.objectLocation[0], label.endsWith('positive') ? 2 : 0);
  }
  const shading = kind === 'material' ? 'MATERIAL' : 'SOLID';
  await command('view.set', { changes: { workspace: 'modeling', shading } });
  await command('view.preset', { preset: 'iso_3_4' });
  if (kind === 'animation') {
    // Fixed framing includes the stationary rail; moving-object autofocus would conceal displacement.
    await command('view.set', { changes: { location: [1, 0, 0.4], distance: 7 } });
  } else if (kind === 'rig') {
    await command('view.set', { changes: { location: [0.6, 0, 1], distance: 6 } });
  } else await command('view.focus', { targets, padding: 0.65 });
  // Material preview needs real GPU compilation before its pixels can evidence texture failures.
  if (kind === 'material') {
    await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey);
    await delay(1500);
  }
  const observedView = await command('view.get');
  const frame = await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey);
  const png = frame.png || frame;
  const path = join(outDir, `${label}.png`);
  assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a', 'capture must be PNG bytes');
  writeFileSync(path, png);
  assert.ok(png.length > 1000, 'evidence must be a real scene capture');
  return { path, bytes: png.length, sha256: createHash('sha256').update(png).digest('hex'),
    shading: frame.shading, view: observedView.view ?? observedView, capturedState,
    interpretation: kind === 'rig' ? 'Same bone translation: healthy mesh follows as a rigid column; two unweighted vertices stay behind and distort the negative silhouette. Exact weight counts are structural evidence.'
      : kind === 'material' ? 'Same three-box layout in MATERIAL preview: healthy cyan surfaces versus left empty-slot white, center missing-image black, and right flat faces. Exact slot/image/smooth values are structural evidence.'
        : kind === 'animation' ? 'Fixed camera and stationary rail: positive at keyed frame 20 (x=2), negative at static frame 1 (x=0). Keyframe existence is independently verified numerically.'
          : 'Supported assembly versus a part suspended above the cavity.' };

}
async function runCase(kind, polarity, code, assertions, targets) {
  const label = `${kind}-${polarity}`;
  const entry = { kind, polarity, expectedVerdict: polarity === 'positive' ? 'pass' : 'fail' };
  report.cases.push(entry); save();
  try {
    await clean();
    entry.mutation = await script(label.replaceAll('-', '_'), code);
    const scene = await query();
    entry.objects = scene.items.filter(item => item.name.startsWith('V7Assert'));
    entry.verify = (await invoke('blender_verify', { action: 'verify', source: 'live', ...live, assertions })).data;
    entry.actual = entry.verify.assertions.map(item => ({ id: item.id, status: item.status, actual: projectActual(kind, item.actual), ...(item.limitation ? { limitation: item.limitation } : {}) }));
    entry.screenshot = await capture(label, targets);
    save();
    assert.equal(entry.verify.status, entry.expectedVerdict, `${label}: ${JSON.stringify(entry.actual)}`);
    for (const item of entry.verify.assertions) assert.equal(item.status, entry.expectedVerdict, `${label}/${item.id}`);
    entry.accepted = true;
  } catch (error) {
    entry.accepted = false;
    entry.error = { code: error.code, message: error.message, stack: error.stack };
    process.exitCode = 1;
  } finally { save(); }
  console.log(JSON.stringify({ case: label, accepted: entry.accepted, status: entry.verify?.status, actual: entry.actual, error: entry.error?.message }));
}
const rigCode = `import bpy
import dsh_blender_kit as kit
bpy.ops.object.armature_add(location=(0,0,0))
arm = bpy.context.object
arm.name = "V7AssertRig"
arm.data.name = "V7AssertRigData"
arm.show_in_front = True
obj = kit.geo.make_box((0.6,0.6,2), name="V7AssertRigMesh", location=(0,0,1))
modifier = obj.modifiers.new("V7AssertDeform", "ARMATURE")
modifier.object = arm
group = obj.vertex_groups.new(name=arm.data.bones[0].name)
group.add([vertex.index for vertex in obj.data.vertices], 1.0, "REPLACE")
arm.pose.bones[0].location.x = 1.2
bpy.context.view_layer.update()
`;
const materialCode = `import bpy
import dsh_blender_kit as kit
obj = kit.geo.make_box((1.4,1.4,1.4), name="V7AssertMaterial", location=(0,0,0.7))
for face in obj.data.polygons:
    face.use_smooth = True
mat = bpy.data.materials.new("V7AssertMaterialData")
mat.use_nodes = True
obj.data.materials.append(mat)
tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
tex.image = bpy.data.images.new("V7AssertImage", width=16, height=16)
tex.image.generated_color = (0.02,0.45,0.7,1)
tex.image.pixels[:] = [0.02,0.45,0.7,1] * (16*16)
tex.image.update()
assert tex.image.has_data
mat.node_tree.links.new(tex.outputs["Color"], mat.node_tree.nodes.get("Principled BSDF").inputs["Base Color"])
empty = kit.geo.make_box((1.4,1.4,1.4), name="V7AssertMaterialLeft", location=(-2,0,0.7))
flat = kit.geo.make_box((1.4,1.4,1.4), name="V7AssertMaterialRight", location=(2,0,0.7))
for part in [empty, flat]:
    part.data.materials.append(mat)
    for face in part.data.polygons:
        face.use_smooth = True
`;
const animationCode = `import bpy
import dsh_blender_kit as kit
obj = kit.geo.make_box((1,1,1), name="V7AssertAnimation", location=(0,0,0.5))
kit.geo.make_box((4,1.6,0.2), name="V7AssertAnimationReference", location=(1,0,-0.1))
bpy.context.scene.frame_start = 1
bpy.context.scene.frame_end = 20
obj.keyframe_insert(data_path="location", frame=1)
obj.location.x = 2
obj.keyframe_insert(data_path="location", frame=20)
obj.animation_data.action.name = "V7AssertAction"
bpy.context.scene.frame_set(1)
`;
const rigAssertion = { id: 'rig_health', kind: 'rig', subject: 'V7AssertRigMesh', expected: {
  armatures: ['V7AssertRig'], unweightedVertices: 0, maxWeightNormalizationDeviation: 0,
} };
const materialExpected = { materialSlotCount: 1, emptySlotCount: 0, principledPresent: true, principledConnected: true, minSmoothRatio: 1 };
const animationAssertion = { id: 'animation_motion', kind: 'animation', subject: 'V7AssertAnimation', expected: {
  minKeyframes: 6, sampleFrames: [1, 20], minDisplacement: 1,
} };
async function main() {
  await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey);
  const hello = await command('hello');
  assert.equal(hello.version, '5.3.0');
  live = (await invoke('blender_project', { action: 'list' })).data.projects[0].live;
  const state = viewport.status(workspaceKey);
  assert.notEqual(state.pid, 42228, 'must not use the shared instance');
  report.identity = { live, pid: state.pid, version: hello.version, runtimeGeneration: state.connection.runtimeGeneration };
  report.capabilities = (await invoke('blender_capabilities', { action: 'status' })).data;
  save();
  await script('assert_initial_state', `import bpy
for obj in bpy.context.scene.objects:
    if not obj.name.startswith("V7Assert"):
        obj.hide_set(True)
`);
  await runCase('rig', 'positive', rigCode, [rigAssertion], ['V7AssertRigMesh', 'V7AssertRig']);
  await runCase('rig', 'negative', `${rigCode}\ngroup.remove([0,1])\n`, [rigAssertion], ['V7AssertRigMesh', 'V7AssertRig']);
  const materialTargets = ['V7AssertMaterialLeft', 'V7AssertMaterial', 'V7AssertMaterialRight'];
  await runCase('material', 'positive', materialCode, [{ id: 'material_health', kind: 'material', subject: 'V7AssertMaterial', expected: { ...materialExpected, imageExists: true } }], materialTargets);
  // Identical geometry/layout: independently remove the left slot, center image, and right smooth flags.
  await runCase('material', 'negative', `${materialCode}
empty.material_slots[0].material = None
broken = mat.copy()
broken.name = "V7AssertBrokenMaterial"
obj.data.materials[0] = broken
broken.node_tree.nodes.get("Image Texture").image = None
for face in flat.data.polygons:
    face.use_smooth = False
`, materialTargets.map((subject, index) => ({
    id: `material_defect_${index}`, kind: 'material', subject, expected: materialExpected,
  })), materialTargets);
  await runCase('animation', 'positive', animationCode, [animationAssertion], ['V7AssertAnimation']);
  await runCase('animation', 'negative', `${animationCode}\nobj.animation_data_clear()\n`, [animationAssertion], ['V7AssertAnimation']);
  await runCase('assembly', 'positive', `import dsh_blender_kit as kit
kit.geo.make_box((2,2,0.4), name="V7AssertBase", location=(0,0,0.2))
kit.geo.make_cylinder(radius=0.12, depth=1.6, segments=48, name="V7AssertPillar", location=(0,0,1.2))
kit.geo.lathe_profile([(0,0),(0.25,0),(0.6,0.6),(0,0.6)], segments=48, name="V7AssertShade", location=(0,0,2.0))
`, [{ id: 'assembly_support', kind: 'assembly', subject: 'V7AssertPillar', reference: 'V7AssertBase', expected: { support: true } }], ['V7AssertBase', 'V7AssertPillar', 'V7AssertShade']);
  await runCase('assembly', 'negative', `import dsh_blender_kit as kit
kit.geo.make_torus(major_radius=0.8, minor_radius=0.2, major_segments=48, minor_segments=16, name="V7AssertCavity", location=(0,0,0.8))
kit.geo.make_box((0.4,0.4,0.4), name="V7AssertFloating", location=(0,0,1.2))
`, [{ id: 'assembly_support', kind: 'assembly', subject: 'V7AssertFloating', reference: 'V7AssertCavity', expected: { support: true } }], ['V7AssertCavity', 'V7AssertFloating']);
  assert.equal(report.cases.length, 8);
  assert.ok(report.cases.every(entry => entry.accepted), 'all eight case verdicts must be observed');
  report.visualComparisons = ['rig', 'material', 'animation', 'assembly'].map(kind => {
    const [positive, negative] = ['positive', 'negative'].map(polarity => report.cases.find(entry => entry.kind === kind && entry.polarity === polarity));
    const positiveSha256 = positive.screenshot.sha256;
    const negativeSha256 = negative.screenshot.sha256;
    assert.notEqual(positiveSha256, negativeSha256, `${kind} evidence images must differ`);
    return { kind, positiveSha256, negativeSha256, differentPixels: true,
      interpretation: positive.screenshot.interpretation };
  });
  save();
}
try { await main(); }
catch (error) { report.error = { code: error.code, message: error.message, stack: error.stack }; process.exitCode = 1; }
finally {
  if (live) { try { report.cleanup = await clean(); } catch (error) { report.cleanupError = { message: error.message, code: error.code }; process.exitCode = 1; } }
  coordinator.dispose();
  await viewport.dispose();
  report.finishedAt = new Date().toISOString(); save();
  console.log(JSON.stringify({ identity: report.identity, cases: report.cases.map(entry => ({ kind: entry.kind, polarity: entry.polarity, status: entry.verify?.status, accepted: entry.accepted })), cleanup: report.cleanup, cleanupError: report.cleanupError, error: report.error, report: join(outDir, 'report.json') }, null, 2));
}
