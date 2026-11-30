// Real Blender GUI benchmark: scaffold kit calls vs hand-authored bpy.
// Run from the repository root: node tests/acceptance/blender-v5-efficiency.mjs
// This intentionally starts Blender through the same GUI runtime used by the live harness.
import assert from 'node:assert/strict';
import { appendFileSync, mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/index.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const runDir = join(root, 'tests/acceptance/runs', `blender-v5-efficiency-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const save = (name, value) => writeFileSync(join(runDir, name), JSON.stringify(value, null, 2));
const log = text => { console.log(text); appendFileSync(join(runDir, 'output.log'), `${text}\n`); };
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const workspaceKey = `v5-efficiency-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceRoot: root, owner: `efficiency-${process.pid}`, workspaceId: workspaceKey };
const launched = [];
const abort = new AbortController();
const records = [];
let sequence = 0;
let fatal = null;
let viewport;
let entry;

const KIT_CODE = [
  'import dsh_blender_kit as kit',
  "box = kit.geo.make_box(size=(0.4, 0.4, 0.2), name='BenchBox')",
  'kit.geo.hard_surface_bevel_cut(box, width=0.004, segments=2)',
  "cutter = kit.geo.make_cylinder(radius=0.08, depth=0.4, segments=32, name='BenchCutter', location=(0, 0, 0))",
  "kit.geo.boolean_clean(box, cutter, operation='DIFFERENCE', remove_cutter=True)",
].join('\n');

const MANUAL_CODE = [
  'import bpy',
  'from math import cos, sin, pi',
  "mesh = bpy.data.meshes.new('BenchBoxMesh')",
  'verts = [(-0.2,-0.2,-0.1),(0.2,-0.2,-0.1),(0.2,0.2,-0.1),(-0.2,0.2,-0.1),(-0.2,-0.2,0.1),(0.2,-0.2,0.1),(0.2,0.2,0.1),(-0.2,0.2,0.1)]',
  'faces = [(0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)]',
  'mesh.from_pydata(verts, [], faces)',
  'mesh.update()',
  "box = bpy.data.objects.new('BenchBox', mesh)",
  'bpy.context.collection.objects.link(box)',
  "bevel = box.modifiers.new('Manual bevel', 'BEVEL')",
  'bevel.width = 0.004',
  'bevel.segments = 2',
  "bevel.limit_method = 'ANGLE'",
  'bevel.angle_limit = 0.5235987756',
  'segments = 32',
  'radius = 0.08',
  'depth = 0.4',
  'cutter_verts = []',
  'for z in (-depth/2, depth/2):',
  '    for i in range(segments):',
  '        angle = 2*pi*i/segments',
  '        cutter_verts.append((radius*cos(angle), radius*sin(angle), z))',
  'cutter_faces = [tuple(reversed(range(segments))), tuple(range(segments, 2*segments))]',
  'for i in range(segments):',
  '    j = (i+1)%segments',
  '    cutter_faces.append((i, j, segments+j, segments+i))',
  "cutter_mesh = bpy.data.meshes.new('BenchCutterMesh')",
  'cutter_mesh.from_pydata(cutter_verts, [], cutter_faces)',
  'cutter_mesh.update()',
  "cutter = bpy.data.objects.new('BenchCutter', cutter_mesh)",
  'bpy.context.collection.objects.link(cutter)',
  "boolean = box.modifiers.new('Manual boolean', 'BOOLEAN')",
  'boolean.object = cutter',
  "boolean.operation = 'DIFFERENCE'",
  "boolean.solver = 'EXACT'",
  'for selected in list(bpy.context.selected_objects): selected.select_set(False)',
  'box.select_set(True)',
  'bpy.context.view_layer.objects.active = box',
  'bpy.ops.object.modifier_apply(modifier=boolean.name)',
  'bpy.data.objects.remove(cutter, do_unlink=True)',
].join('\n');

const countCodeLines = code => code.split(/\r?\n/).filter(line => line.trim().length > 0).length;
const redact = value => {
  if (Array.isArray(value)) return value.map(redact);
  if (!value || typeof value !== 'object') return value;
  return Object.fromEntries(Object.entries(value).filter(([key]) => !/grantId|leaseId|token/i.test(key)).map(([key, child]) => [key, redact(child)]));
};
const saveReceipt = (name, value) => save(name, redact(value));

async function main() {
  viewport = createBlenderViewport({
    blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe',
    commandTimeoutMs: 90000,
    spawnProcess(executable, args, options) {
      assert.ok(!args.includes('--background'), 'Blender GUI is required; --background is forbidden');
      const child = spawn(executable, args, options);
      launched.push({ executable, args, pid: child.pid, startedAt: new Date().toISOString() });
      save('launches.json', launched);
      child.stdout?.on('data', chunk => appendFileSync(join(runDir, 'runtime.stdout.log'), chunk));
      child.stderr?.on('data', chunk => appendFileSync(join(runDir, 'runtime.stderr.log'), chunk));
      return child;
    },
  });
  const artifactStore = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: request => request.authorizeStore?.(request) ?? false });
  entry = createBlenderEnvironmentEntry({ viewport, resolveContext: async () => context, artifactStore });
  const tools = new Map(entry.tools.map(tool => [tool.name, tool]));

  async function cmd(op, payload = {}) {
    const id = `cmd-${++sequence}`;
    const started = performance.now();
    const result = await viewport.command({ id, targetId: workspaceKey, generation: 1, op, payload }, abort.signal, workspaceKey);
    saveReceipt(`${id}.json`, { op, payload, elapsedMs: performance.now() - started, result });
    return result;
  }
  async function invoke(name, args) {
    const id = `tool-${++sequence}`;
    const started = performance.now();
    try {
      const value = await tools.get(name).execute(args, { signal: abort.signal });
      saveReceipt(`${id}.json`, { name, args, elapsedMs: performance.now() - started, value });
      return value;
    } catch (error) {
      saveReceipt(`${id}.json`, { name, args, elapsedMs: performance.now() - started, error: { code: error.code, message: error.message } });
      throw error;
    }
  }

  const probe = await viewport.probe();
  save('probe.json', probe);
  assert.equal(probe.version, '5.3.0');
  const frame = await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey);
  const framePng = frame.png || frame;
  assert.equal(framePng.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  writeFileSync(join(runDir, 'startup-frame.png'), framePng);
  saveReceipt('hello.json', await cmd('hello'));
  save('runtime.json', { pid: viewport.status(workspaceKey).pid, runtimeGeneration: viewport.status(workspaceKey).connection.runtimeGeneration, version: probe.version, startupFrameBytes: framePng.length, startupFrameSha256: digest(framePng) });

  async function benchmark(label, code, stepId) {
    const totalStarted = performance.now();
    await cmd('project.lifecycle', { action: 'new', keepDefaults: false });
    const listed = await invoke('blender_project', { action: 'list' });
    const live = listed.data.projects[0].live;
    const control = await invoke('blender_control', { action: 'status', resource: 'scene' });
    const grantId = control.data.challenge?.grantId;
    const lease = await invoke('blender_control', { action: 'acquire', resource: 'scene', ...(grantId ? { grantId } : {}) });
    const leaseId = lease.data.leaseId;
    const sceneState = await invoke('blender_scene_query', { action: 'query', kind: 'scene', ...live, includeUnmanaged: true, limit: 1000 });
    const sceneArgs = {
      action: 'apply', ...live, mode: 'apply',
      ...(grantId ? { grantId } : {}),
      leaseId,
      expectControlRevision: lease.data.controlRevision,
      expectSceneRevision: sceneState.data.sceneRevision,
      idemKey: `${stepId}_write`,
      ops: [{ opId: 'script.exec', stepId, args: { code, limits: { maxTriangles: 200000 } } }],
    };
    const applyStarted = performance.now();
    const applied = await invoke('blender_scene_apply', sceneArgs);
    const sceneApplyElapsedMs = performance.now() - applyStarted;
    const query = await cmd('scene.query', { kind: 'full', includeUnmanaged: true, limit: 1000 });
    const object = query.objects.find(item => item.name === 'BenchBox');
    assert.ok(object, `${label}: BenchBox was not returned by scene.query`);
    const assertions = [
      { id: `${label}_dimensions`, kind: 'dimensions', subject: 'BenchBox', expected: [0.4, 0.4, 0.2], tolerance: { unit: 'm', value: 0.0001 } },
      { id: `${label}_topology`, kind: 'topology', subject: 'BenchBox', expected: { nonManifoldEdges: 0 } },
    ];
    const verify = await invoke('blender_verify', { action: 'verify', source: 'live', ...live, ...(grantId ? { grantId } : {}), assertions });
    const statuses = verify.data.assertions.map(row => ({ id: row.id, status: row.status, actual: row.actual }));
    const release = await invoke('blender_control', { action: 'release', resource: 'scene', leaseId, expectControlRevision: lease.data.controlRevision });
    const totalElapsedMs = performance.now() - totalStarted;
    const row = {
      path: label,
      sceneApplyCalls: 1,
      scriptExecCalls: 1,
      scriptExecCodeLines: countCodeLines(code),
      scriptExecCode: code,
      sceneApplyElapsedMs,
      totalElapsedMs,
      triangleCount: object.triangles ?? null,
      vertexCount: object.vertices ?? null,
      objectDimensions: object.bboxWorld?.dimensions ?? null,
      verifyStatus: verify.data.status,
      assertions: statuses,
      verifyPassCount: statuses.filter(item => item.status === 'pass').length,
      verifyTotalCount: statuses.length,
      sceneApplyEffectState: applied.effectState ?? applied.data?.effectState ?? null,
    };
    records.push(row);
    saveReceipt(`${label}-benchmark.json`, { row, sceneApply: applied, queryObject: object, verification: verify });
    log(`${label}: ${JSON.stringify({ ...row, scriptExecCode: undefined })}`);
    return row;
  }

  await benchmark('scaffold-kit', KIT_CODE, 'efficiency_scaffold_build');
  await benchmark('manual-bpy', MANUAL_CODE, 'efficiency_manual_build');
}

try {
  await main();
} catch (error) {
  fatal = { code: error.code || error.name, message: error.message, stack: error.stack };
  save('fatal.json', fatal);
  log(`FATAL: ${fatal.code}: ${fatal.message}`);
} finally {
  if (viewport) await viewport.dispose().catch(error => { fatal ||= { code: error.code || error.name, message: error.message }; });
  if (entry) await entry.dispose().catch(error => { fatal ||= { code: error.code || error.name, message: error.message }; });
  const summary = { taskId: 'V5-W8-M4-06', mode: 'live-efficiency-benchmark', runDir, blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe', launched, records: records.map(row => ({ ...row, scriptExecCode: undefined })), fatal, exitCode: fatal || records.length !== 2 ? 1 : records.every(row => row.verifyPassCount === row.verifyTotalCount) ? 0 : 1 };
  save('report.json', summary);
  log(`Run directory: ${runDir}`);
  log(`Exit code: ${summary.exitCode}`);
  process.exitCode = summary.exitCode;
}
