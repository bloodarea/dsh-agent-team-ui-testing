// Real Blender GUI acceptance. No plugin reload, mock process, or --background.
// Run: node tests/acceptance/blender-v5-live-harness.mjs
// BLENDER_V5_TIMEOUT_MS overrides the 10-minute total deadline; --smoke runs A only.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync, mkdirSync, appendFileSync, existsSync, statSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFile, spawn } from 'node:child_process';
import { promisify } from 'node:util';
import { setTimeout as delay } from 'node:timers/promises';
import { createBlenderViewport, encodeViewportResponse } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/index.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const runDir = join(root, 'tests/acceptance/runs', `${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const smoke = process.argv.includes('--smoke');
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const save = (name, value) => writeFileSync(join(runDir, name), JSON.stringify(value, null, 2));
const log = text => { console.log(text); appendFileSync(join(runDir, 'output.log'), text + '\n'); };
const errorInfo = error => ({ code: error.code, message: error.message, stack: error.stack, details: error.details });
const timeoutMs = Number(process.env.BLENDER_V5_TIMEOUT_MS || 600000);
assert.ok(Number.isFinite(timeoutMs) && timeoutMs > 0, 'Positive total timeout required');
const abort = new AbortController();
let timer;
const deadline = new Promise((_, reject) => {
  timer = setTimeout(() => { const error = new Error('Harness total deadline exceeded'); abort.abort(error); reject(error); }, timeoutMs);
});
const workspaceKey = `v5-live-${process.pid}-${Date.now()}`;
const launched = [];
const viewport = createBlenderViewport({
  blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe',
  commandTimeoutMs: 90000,
  // Observe the real launcher, preserving private Win32 desktop isolation.
  spawnProcess(executable, args, options) {
    assert.ok(!args.includes('--background'), 'GUI process required');
    const child = spawn(executable, args, options);
    launched.push({ executable, args, pid: child.pid, startedAt: new Date().toISOString() });
    save('launches.json', launched);
    child.stdout?.on('data', chunk => appendFileSync(join(runDir, 'runtime.stdout.log'), chunk));
    child.stderr?.on('data', chunk => appendFileSync(join(runDir, 'runtime.stderr.log'), chunk));
    child.on('close', (code, signal) => save(`process-${child.pid}-closed.json`, { code, signal }));
    return child;
  },
});
const context = { workspaceKey, workspaceRoot: root, owner: `harness-${process.pid}`, workspaceId: workspaceKey };
const artifactStore = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: request => request.authorizeStore?.(request) ?? false });
const entry = createBlenderEnvironmentEntry({ viewport, artifactStore, resolveContext: async () => context });
const tools = new Map(entry.tools.map(tool => [tool.name, tool]));
const results = [];
const frameEvidence = [];
const busy = { command: 0, frame: 0 };
let sequence = 0;
let initialPid;
let initialRuntime;
function kernelSet(name) {
  const source = readFileSync(join(root, 'targets/three-d/agent_runtime.py'), 'utf8');
  const body = source.match(new RegExp(`^${name} = \\{([\\s\\S]*?)\\}`, 'm'))?.[1];
  assert.ok(body, `Missing kernel ${name}`);
  return [...body.matchAll(/'([^']+)'/g)].map(match => match[1]);
}
const expectedOps = [...new Set(['COMMAND_OPS', 'MACRO_OPS', 'SUPPORTED_OPS'].flatMap(kernelSet))].sort();
save('sources.json', Object.fromEntries(['targets/three-d/runtime.js', 'targets/three-d/environment.js', 'targets/three-d/tools.js', 'targets/three-d/agent_runtime.py', 'targets/three-d/viewport.py'].map(path => [path, digest(readFileSync(join(root, path)))])));
async function powershell(script) {
  const { stdout } = await promisify(execFile)('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', script], { windowsHide: true, timeout: 15000 });
  return JSON.parse(stdout.trim());
}
async function foreground() {
  if (process.platform !== 'win32') throw new Error('GetForegroundWindow requires Windows');
  return powershell(`Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public class FG { [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow(); [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p); }'; $h=[FG]::GetForegroundWindow(); $p=0; [void][FG]::GetWindowThreadProcessId($h,[ref]$p); @{hwnd=$h.ToInt64();pid=$p}|ConvertTo-Json -Compress`);
}
function assertSameRuntime() {
  if (!initialRuntime) return;
  const status = viewport.status(workspaceKey);
  assert.equal(status.pid, initialPid, 'Shared launcher PID must not change');
  assert.equal(status.connection.runtimeGeneration, initialRuntime, 'Runtime identity must not change');
}
async function retryBusy(kind, fn) {
  const until = Date.now() + 90000;
  for (;;) {
    abort.signal.throwIfAborted();
    try { return await fn(); }
    catch (error) {
      // BLENDER_BUSY refuses before dispatch. Unknown/timeout writes are never replayed.
      if (error.code !== 'BLENDER_BUSY' || Date.now() >= until) throw error;
      busy[kind]++;
      await delay(20, undefined, { signal: abort.signal });
    }
  }
}
async function cmd(op, payload = {}) {
  assertSameRuntime();
  const id = `cmd-${++sequence}`;
  const request = { id, targetId: workspaceKey, generation: 1, op, payload };
  const started = Date.now();
  try {
    const result = await retryBusy('command', () => viewport.command(request, abort.signal, workspaceKey));
    save(`${id}.json`, { request, elapsedMs: Date.now() - started, result }); return result;
  } catch (error) {
    save(`${id}.json`, { request, elapsedMs: Date.now() - started, error: errorInfo(error) }); throw error;
  }
}
async function frame(label) {
  assertSameRuntime();
  const started = Date.now();
  const result = await retryBusy('frame', () => viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey));
  const png = result.png || result;
  assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  assert.equal(png.readUInt32BE(16), 960); assert.equal(png.readUInt32BE(20), 540);
  const name = `${String(++sequence).padStart(3, '0')}-${label}.png`;
  writeFileSync(join(runDir, name), png);
  const evidence = { file: name, sha256: digest(png), bytes: png.length, capturedAt: Date.now(), elapsedMs: Date.now() - started, headers: encodeViewportResponse(result).headers };
  save(name + '.json', evidence); frameEvidence.push(evidence);
  return { ...result, evidence };
}
async function invoke(name, args) {
  const id = `tool-${++sequence}`;
  try { const value = await tools.get(name).execute(args, { signal: abort.signal }); save(`${id}.json`, { name, args, value }); return value; }
  catch (error) { save(`${id}.json`, { name, args, error: errorInfo(error) }); throw error; }
}
async function check(id, title, fn) {
  const started = Date.now();
  try { const detail = await fn(); results.push({ id, title, status: 'PASS', detail, elapsedMs: Date.now() - started }); log(`✔ ${id}. ${title} ${JSON.stringify(detail ?? {})}`); return true; }
  catch (error) { results.push({ id, title, status: 'FAIL', error: errorInfo(error), elapsedMs: Date.now() - started }); log(`✖ ${id}. ${title}: ${error.code || error.name}: ${error.message}`); return false; }
  finally { save('report.json', { runDir, results }); }
}
async function group(cases) {
  const observations = [];
  for (const [label, fn] of cases) {
    try { observations.push({ label, status: 'PASS', detail: await fn() }); }
    catch (error) { observations.push({ label, status: 'FAIL', error: errorInfo(error) }); }
  }
  save(`group-${++sequence}.json`, observations);
  assert.ok(observations.every(row => row.status === 'PASS'), JSON.stringify(observations));
  return observations;
}
const query = () => cmd('scene.query', { kind: 'full', includeUnmanaged: true, limit: 1000 });
const dimensions = obj => obj.bboxWorld.max.map((value, i) => value - obj.bboxWorld.min[i]);
function near(actual, expected, tolerance = 1e-4) {
  assert.ok(Array.isArray(actual) && actual.length === expected.length, JSON.stringify(actual));
  actual.forEach((value, i) => assert.ok(Number.isFinite(value) && Math.abs(value - expected[i]) <= tolerance, `${JSON.stringify(actual)} != ${JSON.stringify(expected)}`));
}
const signature = objects => objects.map(({ name, type, stableId, location, scale, bboxWorld, vertices, triangles }) => ({ name, type, stableId, location, scale, bboxWorld, vertices, triangles })).sort((a, b) => a.name.localeCompare(b.name));
const boxCode = (name, location = [3, 0, 1.5]) => `kit.geo.make_box(size=(1, 2, 3), name=${JSON.stringify(name)}, location=(${location.join(',')}))`;
async function failureLeavesScene(code, payload) {
  const before = signature((await query()).objects);
  let rejected;
  try { await cmd('script.exec', payload); } catch (error) { rejected = error; }
  const after = signature((await query()).objects);
  assert.deepEqual(after, before, 'Scene geometry and object count must be unchanged');
  assert.equal(rejected?.code, code, `Expected ${code}, actual ${rejected?.code}: ${rejected?.message}`);
  return { code: rejected.code, objectsBefore: before.length, objectsAfter: after.length };
}
let before;
let runnable = false;
let fatal;
async function run() {
  before = await foreground(); save('foreground-before.json', before);
  await check(1, 'Direct viewport + environment composition', async () => { assert.equal(tools.size, 13); assert.equal(viewport.status(workspaceKey).state, 'cold'); return { state: 'cold', tools: tools.size }; });
  runnable = await check(2, 'Cold GUI probe → PNG → hello', async () => {
    const probe = await viewport.probe(); save('probe.json', probe); assert.equal(probe.version, '5.3.0'); assert.equal(viewport.status(workspaceKey).state, 'cold');
    const image = await frame('initial'); const hello = await cmd('hello'); save('hello.json', hello);
    initialPid = viewport.status(workspaceKey).pid; initialRuntime = viewport.status(workspaceKey).connection.runtimeGeneration;
    assert.notEqual(initialPid, 33576);
    const children = await powershell(`@(Get-CimInstance Win32_Process -Filter 'ParentProcessId = ${initialPid}' | Select-Object ProcessId,ParentProcessId,Name,ExecutablePath)|ConvertTo-Json -Compress`);
    save('gui-processes.json', children);
    assert.ok([children].flat().some(child => child.Name.toLowerCase() === 'blender.exe'), 'Real Blender GUI child required');
    return { version: probe.version, launcherPid: initialPid, guiChildren: children, frame: image.evidence };
  });
  if (!runnable) return;
  const handshake = await check(3, 'Exact kernel-derived 30-op handshake', async () => { assert.equal(expectedOps.length, 30); const hello = viewport.status(workspaceKey).connection.hello; assert.deepEqual(hello.supportedOps.slice().sort(), expectedOps); return { count: hello.supportedOps.length, supportedOps: expectedOps }; });
  if (!handshake || smoke) return;
  await check(5, 'Workspace frame metadata modeling / shading / uv-editing', () => group(['modeling', 'shading', 'uv-editing'].map(workspace => [workspace, async () => {
    await cmd('view.set', { changes: { workspace } }); const image = await frame(`workspace-${workspace}`);
    assert.equal(image.evidence.headers['X-DSH-Blender-Workspace'], workspace); assert.equal((await cmd('view.get')).workspace, workspace);
    return image.evidence;
  }])));
  await check(6, 'Shading metadata and different PNG digests', async () => {
    await cmd('view.set', { changes: { workspace: 'modeling' } });
    let previous;
    const evidence = await group(['WIREFRAME', 'MATERIAL', 'SOLID'].map(shading => [shading, async () => {
      await cmd('view.set', { changes: { shading } }); const image = await frame(`shading-${shading}`);
      assert.equal(image.evidence.headers['X-DSH-Blender-Shading'], shading);
      assert.equal((await cmd('view.get')).shading, shading);
      if (previous) assert.notEqual(image.evidence.sha256, previous); previous = image.evidence.sha256;
      return image.evidence;
    }]));
    assert.equal(new Set(evidence.map(row => row.detail.sha256)).size, 3); return evidence;
  });
  await check(7, 'Seven presets and bbox-contained focus', async () => {
    const evidence = await group(['front', 'back', 'left', 'right', 'top', 'bottom', 'iso_3_4'].map(preset => [preset, async () => {
      await cmd('view.preset', { preset }); const view = await cmd('view.get');
      assert.ok(view.rotation.length === 4 && view.rotation.every(Number.isFinite)); assert.ok(Number.isFinite(view.distance) && view.distance > 0);
      await frame(`preset-${preset}`); return { rotation: view.rotation, distance: view.distance };
    }]));
    assert.equal(new Set(evidence.map(row => JSON.stringify(row.detail.rotation))).size, 7);
    const cube = (await query()).objects.find(obj => obj.name === 'Cube'); assert.ok(cube);
    await cmd('view.focus', { targets: ['Cube'] }); const view = await cmd('view.get');
    view.location.forEach((value, i) => assert.ok(value >= cube.bboxWorld.min[i] - 1e-5 && value <= cube.bboxWorld.max[i] + 1e-5));
    return { presets: evidence, focusLocation: view.location, bboxWorld: cube.bboxWorld };
  });
  // Observe the factory Cube before lifecycle resets and other writes.
  await check(18, 'Unmanaged Cube with independent bpy dimensions', async () => {
    const cube = (await query()).objects.find(obj => obj.name === 'Cube'); assert.ok(cube); assert.equal(cube.managedBy, 'external');
    near(dimensions(cube), [2, 2, 2]);
    await cmd('script.exec', { code: 'obj = bpy.data.objects["Cube"]\nassert all(abs(v - 2.0) < 0.0001 for v in obj.dimensions)' });
    return { managedBy: cube.managedBy, bboxWorld: cube.bboxWorld, dimensions: dimensions(cube), independentRead: 'bpy.data.objects[Cube].dimensions assertion passed inside GUI' };
  });
  await check(8, 'kit.geo modeling and scene-query readback', async () => {
    const result = await cmd('script.exec', { code: boxCode('HarnessBox') });
    assert.ok(result.createdObjects.length > 0); const box = result.createdObjects.find(obj => obj.name === 'HarnessBox'); assert.ok(box); near(dimensions(box), [1, 2, 3]);
    const readback = (await query()).objects.find(obj => obj.stableId === box.stableId); assert.ok(readback); near(dimensions(readback), [1, 2, 3]);
    return { createdObjects: result.createdObjects, readback };
  });
  await check(9, 'import os rejected without scene side effects', () => failureLeavesScene('SANDBOX_VIOLATION', { code: 'import os' }));
  await check(10, 'Mid-script exception rolls scene back', () => failureLeavesScene('SCRIPT_ERROR', { code: boxCode('MustRollback') + '\nraise RuntimeError("intentional acceptance rollback")', rollbackOnError: true }));
  await check(11, 'High triangle output rejected and rolled back', () => failureLeavesScene('OUTPUT_LIMIT', { code: 'kit.geo.lathe_profile([(1, 0), (1, 1), (0.5, 2)], segments=64, name="TooManyTriangles")', limits: { maxTriangles: 1 } }));
  await check(12, 'Explicit checkpoint → mutation → rollback', async () => {
    const before = signature((await query()).objects); const checkpoint = await cmd('control.checkpoint', { label: 'live acceptance' });
    await cmd('script.exec', { code: boxCode('ExplicitRollback') }); const mutated = (await query()).objects; assert.equal(mutated.length, before.length + 1);
    const rollback = await cmd('control.rollback', { checkpointId: checkpoint.checkpointId }); assert.equal(rollback.restored, true);
    const after = signature((await query()).objects); assert.deepEqual(after, before);
    return { checkpoint, rollback, objectsBefore: before.length, objectsMutated: mutated.length, objectsAfter: after.length };
  });
  await check(19, 'blender_verify dimensions / grounded / topology positive + negative', async () => {
    await cmd('script.exec', { code: boxCode('VerifyGround', [6, 0, 1.5]) + '\nkit.geo.lathe_profile([(1, 0), (1, 1), (0.5, 2)], segments=32, name="VerifyFloating", location=(10, 0, 8))' });
    const listed = await invoke('blender_project', { action: 'list' }); const live = listed.data.projects[0].live;
    const control = await invoke('blender_control', { action: 'status', resource: 'scene' });
    const assertions = [
      { id: 'dimension_pass', kind: 'dimensions', subject: 'VerifyGround', expected: [1, 2, 3] },
      { id: 'dimension_fail', kind: 'dimensions', subject: 'VerifyGround', expected: [10, 20, 30] },
      { id: 'grounded_pass', kind: 'grounded', subject: 'VerifyGround', expected: true },
      { id: 'grounded_fail', kind: 'grounded', subject: 'VerifyFloating', expected: true },
      { id: 'topology_pass', kind: 'topology', subject: 'VerifyGround', expected: { triangles: 12, vertices: 8 } },
      { id: 'topology_fail', kind: 'topology', subject: 'VerifyFloating', expected: { triangles: 12, vertices: 8 } },
    ];
    const result = await invoke('blender_verify', { action: 'verify', source: 'live', ...live, grantId: control.data.challenge.grantId, assertions });
    assert.deepEqual(result.data.assertions.map(row => row.status), ['pass', 'fail', 'pass', 'fail', 'pass', 'fail']);
    assert.equal(result.data.status, 'fail'); assert.ok(result.data.reportArtifactId); return result.data;
  });
  // An isolated, exactly known two-mesh scene makes asset count/bbox comparisons unambiguous.
  await cmd('project.lifecycle', { action: 'new', keepDefaults: false });
  await cmd('script.exec', { code: boxCode('AssetBoxA', [0, 0, 1.5]) + '\n' + boxCode('AssetBoxB', [4, 0, 1.5]) });
  const projectPath = join(runDir, 'live-project.blend');
  let savedObjects;
  await check(13, 'saveAs file hash and shared viewport project path', async () => {
    savedObjects = signature((await query()).objects); const result = await cmd('project.lifecycle', { action: 'saveAs', path: projectPath });
    assert.match(result.sha256, /^[a-f0-9]{64}$/); assert.ok(existsSync(projectPath)); assert.equal(digest(readFileSync(projectPath)), result.sha256);
    assert.equal(viewport.status(workspaceKey).projectPath, projectPath); await frame('saved-project');
    return { ...result, bytes: statSync(projectPath).size, statusProjectPath: viewport.status(workspaceKey).projectPath };
  });
  await check(14, 'open saved project preserves object tree', async () => {
    assert.ok(savedObjects?.length); await cmd('project.lifecycle', { action: 'open', path: projectPath });
    const after = signature((await query()).objects); assert.ok(after.length); assert.deepEqual(after, savedObjects); await frame('reopened-project'); return { objects: after };
  });
  await check(15, 'GLB export/import count, bounding boxes, hash and size', async () => {
    const before = (await query()).objects; assert.equal(before.length, 2); const path = join(runDir, 'live-asset.glb');
    const exported = await cmd('asset.io', { action: 'export', path, format: 'glb', selectedOnly: false, applyModifiers: true, embedTextures: true });
    assert.ok(existsSync(path)); const bytes = readFileSync(path); assert.ok(bytes.length > 0); assert.equal(exported.sha256, digest(bytes));
    save('asset-file.json', { path, sha256: digest(bytes), bytes: bytes.length });
    const imported = await cmd('asset.io', { action: 'import', path, format: 'glb' });
    assert.equal(imported.importedObjects.length, before.length);
    for (const obj of before) {
      const candidate = imported.importedObjects.find(row => row.name === obj.name || row.name.startsWith(obj.name + '.')); assert.ok(candidate, obj.name);
      near(candidate.bboxWorld.min, obj.bboxWorld.min); near(candidate.bboxWorld.max, obj.bboxWorld.max);
    }
    assert.equal((await query()).objects.length, 2 * before.length); return { exported, importedObjects: imported.importedObjects };
  });
  await check(16, 'reload / close / new state roundtrip', () => group([
    ['reload', async () => { const result = await cmd('project.lifecycle', { action: 'reload' }); const objects = signature((await query()).objects); assert.deepEqual(objects, savedObjects); assert.equal(viewport.status(workspaceKey).projectPath, projectPath); return { result, objects: objects.length }; }],
    ['close', async () => { const result = await cmd('project.lifecycle', { action: 'close' }); assert.equal(result.closed, true); assert.equal((await query()).objects.length, 0); assert.equal(viewport.status(workspaceKey).projectPath, null); await frame('closed-project'); return result; }],
    ['new', async () => { const result = await cmd('project.lifecycle', { action: 'new', keepDefaults: true }); assert.equal(result.new, true); const objects = (await query()).objects; assert.deepEqual(objects.map(obj => obj.name).sort(), ['Camera', 'Cube', 'Light']); assert.equal(viewport.status(workspaceKey).projectPath, null); await frame('new-project'); return { result, objects: objects.map(obj => obj.name) }; }],
  ]));
  // Exercise tool-layer rendering and controls against the known factory scene.
  const live = (await invoke('blender_project', { action: 'list' })).data.projects[0].live;
  for (const [id, engine, samples] of [[22, 'EEVEE', 8], [23, 'CYCLES', 4]]) {
    await check(id, `render.still ${engine} publishes a real 320×240 PNG`, async () => {
      const result = await invoke('blender_capture', { action: 'capture', source: 'render', ...live, engine, samples, resolution: { width: 320, height: 240 } });
      assert.equal(result.ok, true); assert.ok(result.data.artifactId);
      assert.equal(result.data.source, 'render'); assert.equal(result.data.engine, engine); assert.equal(result.data.samples, samples);
      assert.equal(result.data.width, 320); assert.equal(result.data.height, 240);
      const stored = await artifactStore.get({ workspaceId: workspaceKey, actor: context.owner, authorizeStore: () => true, artifactId: result.data.artifactId });
      const png = stored.bytes;
      assert.ok(Buffer.isBuffer(png) && png.length > 0);
      assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
      assert.equal(png.readUInt32BE(16), 320); assert.equal(png.readUInt32BE(20), 240);
      assert.equal(digest(png), result.data.sha256);
      const file = `render-${engine.toLowerCase()}.png`; writeFileSync(join(runDir, file), png);
      const evidence = { file, artifactId: result.data.artifactId, source: result.data.source, engine: result.data.engine, samples, width: 320, height: 240, bytes: png.length, sha256: digest(png) };
      frameEvidence.push(evidence); save(file + '.json', evidence); assertSameRuntime(); return evidence;
    });
  }
  const pausedWrite = { action: 'apply', ...live, mode: 'apply', ops: [{ opId: 'object.ensure', args: { sceneId: 'scn_main', stableId: 'obj_pause_probe', label: 'PauseProbe', kind: 'empty' } }] };
  let paused = false;
  try {
    await check(24, 'Paused writes refused without side effects; reads remain available', async () => {
      const before = signature((await query()).objects); assert.equal(before.length, 3);
      const baseline = await invoke('blender_scene_query', { action: 'query', kind: 'scene', ...live, includeUnmanaged: true, limit: 50 });
      const control = await invoke('blender_control', { action: 'pause', resource: 'scene' }); paused = true;
      assert.equal(control.data.status, 'paused');
      let rejected;
      try { await invoke('blender_scene_apply', pausedWrite); } catch (error) { rejected = error; }
      const read = await invoke('blender_scene_query', { action: 'query', kind: 'scene', ...live, includeUnmanaged: true, limit: 50 });
      const after = signature((await query()).objects);
      assert.equal(rejected?.code, 'CONTROL_PAUSED'); assert.equal(rejected.retryable, false); assert.equal(rejected.details.effectState, 'none');
      assert.equal(read.ok, true); assert.equal(read.data.items.length, 3); assert.equal(read.data.sceneRevision, baseline.data.sceneRevision);
      assert.deepEqual(signature(read.data.items), before); assert.deepEqual(after, before);
      return { status: control.data.status, code: rejected.code, retryable: rejected.retryable, effectState: rejected.details.effectState, objectsBefore: before.length, readableWhilePaused: read.data.items.length, objectsAfter: after.length, sceneRevision: read.data.sceneRevision };
    });
    await check(25, 'Resume returns running and the same write commits with readback', async () => {
      assert.equal(paused, true, 'Pause prerequisite must succeed');
      const control = await invoke('blender_control', { action: 'resume', resource: 'scene' }); paused = false;
      assert.equal(control.data.status, 'running');
      const written = await invoke('blender_scene_apply', pausedWrite); assert.equal(written.effectState, 'committed');
      const read = await invoke('blender_scene_query', { action: 'query', kind: 'object', ...live, ids: ['obj_pause_probe'], limit: 5 });
      assert.equal(read.data.items.length, 1); assert.equal(read.data.items[0].stableId, 'obj_pause_probe');
      return { status: control.data.status, effectState: written.effectState, stableId: read.data.items[0].stableId };
    });
  } finally {
    if (paused) await invoke('blender_control', { action: 'resume', resource: 'scene' });
  }
  await check(26, 'SUBSURF level 3 original/evaluated mesh statistics and modifier stack', async () => {
    const stableId = 'part_evaluated_probe';
    const created = await invoke('blender_scene_apply', { action: 'apply', ...live, mode: 'apply', ops: [
      { opId: 'script.exec', stepId: 'evaluated_cube', args: { code: "import bpy\nbpy.ops.mesh.primitive_cube_add(location=(6,0,1))\nbpy.context.active_object['dsh.stable_id']='part_evaluated_probe'", allowUnmanaged: true } },
      { opId: 'modifier.ensure', stepId: 'evaluated_subsurf', args: { sceneId: 'scn_main', target: { stableId }, modifier: { type: 'SUBSURF', params: { levels: 3, renderLevels: 3 } } } },
    ] });
    assert.equal(created.effectState, 'committed');
    const original = await invoke('blender_scene_query', { action: 'query', kind: 'mesh', ...live, ids: [stableId], meshSource: 'original', limit: 5 });
    const evaluated = await invoke('blender_scene_query', { action: 'query', kind: 'mesh', ...live, ids: [stableId], meshSource: 'evaluated', limit: 5 });
    assert.equal(original.data.items.length, 1); assert.equal(evaluated.data.items.length, 1);
    const orig = original.data.items[0]; const evalMesh = evaluated.data.items[0];
    assert.equal(orig.stableId, stableId); assert.equal(evalMesh.stableId, stableId);
    assert.equal(orig.vertices, 8); assert.equal(evalMesh.vertices, 386); assert.notEqual(orig.vertices, evalMesh.vertices);
    assert.equal(orig.modifierStack.length, 1); assert.equal(evalMesh.modifierStack.length, 1);
    return { stableId, originalVertices: orig.vertices, evaluatedVertices: evalMesh.vertices, modifierStack: orig.modifierStack };
  });
  await check(17, '6 FPS frame requests + 20 commands converge with live shared PID', async () => {
    const started = performance.now(); const ticks = []; let completedCommands = 0;
    // Launch frames at a fixed 6 Hz while the command sequence runs concurrently.
    const frames = (async () => {
      const pending = [];
      for (let index = 0; index < 24; index++) {
        const scheduled = started + index * 1000 / 6;
        await delay(Math.max(0, scheduled - performance.now()), undefined, { signal: abort.signal });
        ticks.push(performance.now());
        pending.push(frame(`stress-${index}`).then(image => image.evidence));
      }
      return Promise.all(pending);
    })();
    const commands = (async () => {
      for (let index = 0; index < 20; index++) { const result = await cmd('scene.query', { limit: 1000 }); assert.ok(result.objects.length); completedCommands++; await delay(180, undefined, { signal: abort.signal }); }
    })();
    const [images] = await Promise.all([frames, commands]);
    assert.equal(completedCommands, 20); assert.equal(images.length, 24); assertSameRuntime(); assert.equal(viewport.status(workspaceKey).busy, false);
    const intervals = ticks.slice(1).map((value, i) => value - ticks[i]); const requestFps = 1000 * (ticks.length - 1) / (ticks.at(-1) - ticks[0]);
    assert.ok(requestFps >= 5.5 && requestFps <= 6.5, `Observed request FPS ${requestFps}`);
    const captures = images.map(row => row.capturedAt).sort((a, b) => a - b); const captureFps = 1000 * (captures.length - 1) / (captures.at(-1) - captures[0]);
    return { commands: completedCommands, frames: images.length, requestedFps: 6, measuredRequestFps: requestFps, measuredCaptureFps: captureFps, maxRequestGapMs: Math.max(...intervals), busyRetries: { ...busy }, launcherPid: initialPid };
  });
  await check(20, 'Persistent receipts, PNG hashes and ignored run directory', async () => {
    assert.ok(frameEvidence.length > 0);
    for (const evidence of frameEvidence) assert.equal(digest(readFileSync(join(runDir, evidence.file))), evidence.sha256);
    const receipts = readdirSync(runDir).filter(name => /^cmd-\d+\.json$/.test(name)); assert.ok(receipts.length >= 20);
    const { stdout } = await promisify(execFile)('git', ['check-ignore', '--', runDir], { cwd: root, windowsHide: true }); assert.ok(stdout.trim());
    save('frames.json', frameEvidence); return { runDir, pngs: frameEvidence.length, commandReceipts: receipts.length, ignored: true };
  });
}
try { await Promise.race([run(), deadline]); }
catch (error) { fatal = errorInfo(error); save('fatal.json', fatal); log(`✖ FATAL: ${error.code || error.name}: ${error.message}`); }
finally {
  clearTimeout(timer);
  await viewport.dispose(); await entry.dispose();
  if (before) await check(4, 'Foreground PID preserved across GUI lifetime', async () => { const after = await foreground(); save('foreground-after.json', after); assert.equal(after.pid, before.pid); return { before, after, sampling: 'before startup and after dispose; intervening changes not sampled' }; });
  if (!smoke) {
    const requiredIds = [...Array.from({ length: 20 }, (_, index) => index + 1), 22, 23, 24, 25, 26];
    for (const id of requiredIds) if (!results.some(row => row.id === id)) { results.push({ id, status: 'BLOCKED', title: 'Not executed', reason: fatal?.message ?? 'GUI startup / handshake prerequisite failed' }); log(`✖ ${id}. BLOCKED: GUI startup / handshake prerequisite failed`); }
    await check(21, 'Exit-code contract and per-item reporting', async () => { assert.deepEqual(results.map(row => row.id).sort((a, b) => a - b), requiredIds); assert.ok(existsSync(join(runDir, 'output.log'))); return { success: 0, assertionFailure: 1, cannotRun: 2, requiredChecks: requiredIds.length + 1, totalTimeoutMs: timeoutMs }; });
  }
  const exitCode = !runnable ? 2 : fatal || results.some(row => row.status !== 'PASS') ? 1 : 0;
  const report = { taskId: 'V5-W3-HARNESS', mode: smoke ? 'smoke' : 'full', runDir, results: results.sort((a, b) => a.id - b.id), fatal, exitCode, busyRetries: busy };
  save('report.json', report); log(`Artifacts: ${runDir}`); log(`Exit code: ${exitCode}`); process.exitCode = exitCode;
}
