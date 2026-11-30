// Real GUI acceptance; a private viewport instance loads the edited kernel.
// Run: node tests/acceptance/blender-v7-assembly.mjs
import assert from 'node:assert/strict';
import { mkdirSync, writeFileSync, readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderTools } from '../../targets/three-d/tools.js';
import { createBlenderCoordinator } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/artifact-store.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const outDir = join(root, 'output/blender-v7/assembly');
mkdirSync(outDir, { recursive: true });
const workspaceKey = `blender-v7-assembly-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceId: workspaceKey, workspaceRoot: root, owner: `assembly-${process.pid}` };
const abort = new AbortController();
const viewport = createBlenderViewport({ blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe' });
const artifactStore = new ArtifactStore({ rootDir: join(outDir, 'artifacts'), authorize: request => request.authorizeStore?.(request) ?? false });
const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
const tools = new Map(createBlenderTools({ getViewport: () => viewport, coordinator, resolveContext: async () => context, artifactStore }).map(tool => [tool.name, tool]));
const report = { taskId: 'V7-W1-ASSEMBLY', workspaceKey, kernelSha256: createHash('sha256').update(readFileSync(join(root, 'targets/three-d/agent_runtime.py'))).digest('hex') };
const save = () => writeFileSync(join(outDir, 'report.json'), JSON.stringify(report, null, 2));
let sequence = 0;
let live;
async function invoke(name, args) {
  for (let attempt = 0; ; attempt++) {
    try { return await tools.get(name).execute(args, { signal: abort.signal }); }
    catch (error) { if (error.code !== 'BLENDER_BUSY' || attempt >= 10) throw error; await delay(1500); }
  }
}
const command = (op, payload = {}) => viewport.command({ id: `cmd-${++sequence}`, targetId: workspaceKey, generation: 1, op, payload }, abort.signal, workspaceKey);
async function applyScript(label, code) {
  const result = await invoke('blender_scene_apply', { action: 'apply', ...live, mode: 'apply', ops: [{ opId: 'script.exec', stepId: label.replace(/[A-Z]/g, char => `_${char.toLowerCase()}`).replace(/^_/, '').toLowerCase(), args: { code, limits: { timeoutMs: 90000 } } }] });
  assert.equal(result.effectState, 'committed', `${label} must commit`);
  return result;
}
async function query() {
  return (await invoke('blender_scene_query', { action: 'query', ...live, kind: 'full', includeUnmanaged: true, relations: true, limit: 1000 })).data;
}
async function verify(subject, reference, expected) {
  const control = await invoke('blender_control', { action: 'status', resource: 'scene', ...live });
  return (await invoke('blender_verify', { action: 'verify', source: 'live', ...live,
    ...(control.data.challenge?.grantId ? { grantId: control.data.challenge.grantId } : {}),
    assertions: [{ id: `assembly_${subject.toLowerCase()}`, kind: 'assembly', subject, reference, expected: { support: expected } }] })).data;
}
async function capture(name, targets) {
  await command('view.focus', { targets, padding: 1.4 });
  await command('view.preset', { preset: 'iso_3_4' });
  const frame = await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey);
  const png = frame.png || frame;
  const path = join(outDir, `${name}.png`);
  writeFileSync(path, png);
  return { path, bytes: png.length };
}
const cleanupCode = `import bpy
for obj in list(bpy.data.objects):
    if obj.name.startswith("V7Assembly"):
        bpy.data.objects.remove(obj, do_unlink=True)
for mesh in list(bpy.data.meshes):
    if mesh.name.startswith("V7Assembly") and mesh.users == 0:
        bpy.data.meshes.remove(mesh)
assert not any(obj.name.startswith("V7Assembly") for obj in bpy.data.objects)
assert not any(mesh.name.startswith("V7Assembly") for mesh in bpy.data.meshes)
`;
async function clean() {
  await applyScript('V7AssemblyCleanup', cleanupCode);
  const after = await query();
  const leftovers = after.items.filter(item => item.name.startsWith('V7Assembly'));
  assert.equal(leftovers.length, 0);
  return { leftovers: leftovers.map(item => item.name) };
}
async function main() {
  // Frame is the authorized startup path; no shared project lifecycle operations.
  await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey);
  const hello = await command('hello');
  assert.equal(hello.version, '5.3.0');
  live = (await invoke('blender_project', { action: 'list' })).data.projects[0].live;
  report.identity = { live, pid: viewport.status(workspaceKey).pid, version: hello.version, runtimeGeneration: viewport.status(workspaceKey).connection.runtimeGeneration };
  save();
  await applyScript('V7AssemblyPositive', `import dsh_blender_kit as kit
kit.geo.make_box((2,2,0.4), name="V7AssemblyBase", location=(0,0,0.2))
kit.geo.make_cylinder(radius=0.12, depth=1.6, segments=48, name="V7AssemblyPillar", location=(0,0,1.2))
kit.geo.lathe_profile([(0,0),(0.25,0),(0.6,0.6),(0,0.6)], segments=48, name="V7AssemblyShade", location=(0,0,2.0))
`);
  const positiveScene = await query();
  const positive = await verify('V7AssemblyPillar', 'V7AssemblyBase', true);
  const shade = await verify('V7AssemblyShade', 'V7AssemblyPillar', true);
  report.positive = { verify: positive, shadeVerify: shade, objects: positiveScene.items.filter(item => item.name.startsWith('V7Assembly')), relations: positiveScene.relations,
    screenshot: await capture('positive', ['V7AssemblyBase', 'V7AssemblyPillar', 'V7AssemblyShade']) };
  save();
  assert.equal(positive.status, 'pass');
  assert.equal(positive.assertions[0].actual.support, true);
  assert.equal(shade.status, 'pass');
  await clean();

  // The torus shares touching AABBs with the part but leaves its entire footprint empty.
  await applyScript('V7AssemblyNegative', `import dsh_blender_kit as kit
kit.geo.make_torus(major_radius=0.8, minor_radius=0.2, major_segments=48, minor_segments=16, name="V7AssemblyCavity", location=(0,0,0.8))
kit.geo.make_box((0.4,0.4,0.4), name="V7AssemblyFloatingPart", location=(0,0,1.2))
`);
  const negativeScene = await query();
  const negative = await verify('V7AssemblyFloatingPart', 'V7AssemblyCavity', true);
  const expectedFalse = await verify('V7AssemblyFloatingPart', 'V7AssemblyCavity', false);
  report.negative = { verify: negative, expectedFalseVerify: expectedFalse, objects: negativeScene.items.filter(item => item.name.startsWith('V7Assembly')), relations: negativeScene.relations,
    screenshot: await capture('negative', ['V7AssemblyCavity', 'V7AssemblyFloatingPart']) };
  save();
  assert.equal(negative.status, 'fail');
  assert.equal(negative.assertions[0].actual.support, false);
  assert.equal(expectedFalse.status, 'pass');
}
try { await main(); }
catch (error) { report.error = { code: error.code, message: error.message, stack: error.stack }; process.exitCode = 1; }
finally {
  if (live) { try { report.cleanup = await clean(); } catch (error) { report.cleanupError = error.message; process.exitCode = 1; } }
  coordinator.dispose();
  await viewport.dispose();
  save();
  const summary = Object.fromEntries(['positive', 'negative'].filter(key => report[key]).map(key => [key, { status: report[key].verify.status, checks: report[key].verify.assertions.map(item => ({ status: item.status, actual: item.actual })) }]));
  console.log(JSON.stringify({ ...report.identity, ...summary, cleanup: report.cleanup, error: report.error, report: join(outDir, 'report.json') }, null, 2));
}
