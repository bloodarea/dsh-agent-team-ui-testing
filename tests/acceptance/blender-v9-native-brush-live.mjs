// Isolated real Blender GUI acceptance for the native brush ops (sculpt.stroke / paint.image_stroke).
// Run: node tests/acceptance/blender-v9-native-brush-live.mjs
import assert from 'node:assert/strict';
import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderTools } from '../../targets/three-d/tools.js';
import { createBlenderCoordinator } from '../../targets/three-d/environment.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const runDir = join(root, 'output/blender-v9/native-brush', `${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const workspaceKey = `v9-native-brush-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceId: workspaceKey, workspaceRoot: root, owner: workspaceKey };
const viewport = createBlenderViewport({ blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe', commandTimeoutMs: 120000 });
const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
const tools = new Map(createBlenderTools({ getViewport: () => viewport, coordinator, resolveContext: async () => context }).map(tool => [tool.name, tool]));
const report = { task: 'V9-native-brush-live', runDir, workspaceKey, status: 'RUNNING', results: [] };
const save = () => writeFileSync(join(runDir, 'report.json'), JSON.stringify(report, null, 2));
let sequence = 0;
let live;
async function invoke(name, args) {
  let value;
  for (let attempt = 0; ; attempt++) {
    try { value = await tools.get(name).execute(args, {}); break; }
    catch (error) { if (!['BUSY', 'BLENDER_BUSY'].includes(error.code) || attempt >= 20) throw error; await delay(1500); }
  }
  writeFileSync(join(runDir, `receipt-${++sequence}.json`), JSON.stringify({ name, args, value }, null, 2));
  return value;
}
async function apply(ops) {
  const result = await invoke('blender_scene_apply', { action: 'apply', ...live, ops });
  assert.equal(result.effectState, 'committed', JSON.stringify(result));
  return result;
}
async function objectSnapshot(id) {
  const result = await invoke('blender_scene_query', { action: 'query', ...live, kind: 'object', ids: [id], fields: ['name', 'bboxWorld', 'vertices'] });
  assert.equal(result.ok, true, JSON.stringify(result));
  const item = result.data.items?.[0] ?? result.data.objects?.[0];
  assert.ok(item, JSON.stringify(result.data).slice(0, 400));
  return item;
}
try {
  await viewport.frame({ input: [], size: [960, 540], editors: [] }, undefined, workspaceKey);
  const hello = await viewport.command({ id: 'hello', targetId: workspaceKey, generation: 1, op: 'hello', payload: {} }, undefined, workspaceKey);
  assert.equal(hello.version, '5.3.0');
  for (const op of ['sculpt.stroke', 'paint.image_stroke']) assert.ok(hello.supportedOps.includes(op), `${op} missing from hello.supportedOps`);
  report.hello = { version: hello.version, supportedOps: hello.supportedOps };
  const projects = await invoke('blender_project', { action: 'list' });
  live = projects.data.projects[0].live;
  report.live = live;

  // --- sculpt.stroke: a managed 32x32 grid, a horizontal stroke through the view centre ---
  const primitive = await apply([{ opId: 'mesh.primitive', args: { sceneId: 'scn_v9brush', stableId: 'part_v9sculpt', shape: { kind: 'grid', size: [2, 2], xSegments: 32, ySegments: 32 } } }]);
  report.primitive = primitive.data;
  // SMOOTH only moves curved geometry: give the flat grid a known Gaussian bump first.
  const bump = `import bpy
import math
mesh = bpy.data.objects["Grid"].data
for vertex in mesh.vertices:
    x, y = vertex.co.x, vertex.co.y
    vertex.co.z = 0.3 * math.exp(-(x * x + y * y) / (2 * 0.34 * 0.34))
mesh.update()`;
  const bumped = await invoke('blender_scene_apply', { action: 'apply', ...live, ops: [{ opId: 'script.exec', args: { code: bump, allowUnmanaged: true, limits: { timeoutMs: 30000, maxTriangles: 100000 } } }] });
  assert.equal(bumped.effectState, 'committed', JSON.stringify(bumped).slice(0, 400));
  await invoke('blender_view', { action: 'set', ...live, changes: { location: [0, 0, 0], distance: 4 } });
  await delay(800);
  const before = await objectSnapshot('part_v9sculpt');
  const sculpt = await apply([{ opId: 'sculpt.stroke', args: { sceneId: 'scn_v9brush', target: { stableId: 'part_v9sculpt' }, stroke: [[0.35, 0.5], [0.5, 0.5], [0.65, 0.5]], brush: 'SMOOTH', size: 90, strength: 1 } }]);
  const sculptResult = sculpt.data.steps[0].objects[0];
  report.sculpt = { result: sculptResult, before };
  const after = await objectSnapshot('part_v9sculpt');
  assert.ok(sculptResult.changedVertices > 0, JSON.stringify(sculptResult));
  assert.notEqual(sculptResult.coordsBeforeSha256, sculptResult.coordsAfterSha256);
  // Independent readback straight from mesh data: vertices must differ from the analytic bump.
  const verifySculpt = `import bpy
import math
mesh = bpy.data.objects["Grid"].data
changed = 0
for vertex in mesh.vertices:
    base = 0.3 * math.exp(-(vertex.co.x ** 2 + vertex.co.y ** 2) / (2 * 0.34 * 0.34))
    if abs(vertex.co.z - base) > 1e-4:
        changed += 1
assert changed > 0, changed`;
  const sculptVerified = await invoke('blender_scene_apply', { action: 'apply', ...live, ops: [{ opId: 'script.exec', args: { code: verifySculpt, allowUnmanaged: true, limits: { timeoutMs: 30000, maxTriangles: 100000 } } }] });
  assert.equal(sculptVerified.effectState, 'committed', JSON.stringify(sculptVerified).slice(0, 500));
  report.sculpt.after = after;
  report.sculpt.verifiedChangedFromBump = true;

  // --- paint.image_stroke: an unmanaged quad with UVs and an image-paint canvas ---
  const setup = `import bpy
mesh = bpy.data.meshes.new("V9BrushQuad")
mesh.from_pydata([(-1.0, -1.0, 0.0), (1.0, -1.0, 0.0), (1.0, 1.0, 0.0), (-1.0, 1.0, 0.0)], [], [(0, 1, 2, 3)])
uv = mesh.uv_layers.new(name="UVMap")
for index, coord in enumerate([(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]):
    uv.data[index].uv = coord
image = bpy.data.images.new("V9BrushCanvas", 16, 16, alpha=False)
material = bpy.data.materials.new("V9BrushMat")
material.use_nodes = True
node = material.node_tree.nodes.new("ShaderNodeTexImage")
node.image = image
mesh.materials.append(material)
obj = bpy.data.objects.new("V9BrushQuad", mesh)
bpy.context.scene.collection.objects.link(obj)
`;
  const setupResult = await invoke('blender_scene_apply', { action: 'apply', ...live, ops: [{ opId: 'script.exec', args: { code: setup, allowUnmanaged: true, limits: { timeoutMs: 30000, maxTriangles: 100000 } } }] });
  assert.equal(setupResult.effectState, 'committed', JSON.stringify(setupResult).slice(0, 500));

  const paint = await apply([{ opId: 'paint.image_stroke', args: { sceneId: 'scn_v9brush', target: { name: 'V9BrushQuad' }, image: 'V9BrushCanvas', stroke: [[0.5, 0.5]], color: [1, 0, 0], size: 200, strength: 1 } }]);
  const paintResult = paint.data.steps[0].objects[0];
  report.paint = { result: paintResult };
  assert.ok(paintResult.changedPixels > 0, JSON.stringify(paintResult));

  const verify = `import bpy
image = bpy.data.images["V9BrushCanvas"]
pixels = list(image.pixels)
changed = sum(1 for index in range(0, len(pixels), 4) if pixels[index] > 0.5 and pixels[index + 1] < 0.5)
assert changed > 0, changed`;
  const verifyResult = await invoke('blender_scene_apply', { action: 'apply', ...live, ops: [{ opId: 'script.exec', args: { code: verify, allowUnmanaged: true, limits: { timeoutMs: 30000, maxTriangles: 100000 } } }] });
  assert.equal(verifyResult.effectState, 'committed', JSON.stringify(verifyResult).slice(0, 500));
  report.paint.verifiedChangedRedPixels = true;

  report.status = 'PASS';
} catch (error) {
  report.status = 'FAIL';
  report.error = { code: error.code, message: error.message, stack: error.stack, details: error.details };
  process.exitCode = 1;
} finally {
  save();
  await viewport.dispose().catch(() => {});
  console.log(JSON.stringify({ status: report.status, report: join(runDir, 'report.json'), error: report.error ? { message: report.error.message, code: report.error.code } : null }));
}
