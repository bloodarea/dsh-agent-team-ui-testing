// Real Blender GUI W10 verification; separate workspace, no shared panel or --background.
// Run: node tests/acceptance/blender-v5-w10-live.mjs
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { appendFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFile, spawn } from 'node:child_process';
import { promisify } from 'node:util';
import { setTimeout as delay } from 'node:timers/promises';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/index.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const runDir = join(root, 'tests/acceptance/runs', `w10-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const save = (name, value) => writeFileSync(join(runDir, name), JSON.stringify(value, null, 2));
const log = text => { console.log(text); appendFileSync(join(runDir, 'output.log'), text + '\n'); };
const errorInfo = error => ({ code: error.code, message: error.message, stack: error.stack, details: error.details });
const abort = new AbortController();
const timeoutMs = Number(process.env.BLENDER_V5_TIMEOUT_MS || 600000);
assert.ok(Number.isFinite(timeoutMs) && timeoutMs > 0);
const timer = setTimeout(() => abort.abort(new Error('W10 total deadline exceeded')), timeoutMs);
const workspaceKey = `v5-w10-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceRoot: root, owner: `w10-${process.pid}`, workspaceId: workspaceKey };
const launched = [];
const viewport = createBlenderViewport({
  blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe',
  commandTimeoutMs: 90000,
  spawnProcess(executable, args, options) {
    assert.ok(!args.includes('--background'), 'GUI process required');
    const child = spawn(executable, args, options);
    launched.push({ executable, args, pid: child.pid }); save('launches.json', launched);
    child.stdout?.on('data', chunk => appendFileSync(join(runDir, 'runtime.stdout.log'), chunk));
    child.stderr?.on('data', chunk => appendFileSync(join(runDir, 'runtime.stderr.log'), chunk));
    child.on('close', (code, signal) => save(`process-${child.pid}-closed.json`, { code, signal }));
    return child;
  },
});
const artifactStore = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: request => request.authorizeStore?.(request) ?? false });
const entry = createBlenderEnvironmentEntry({ viewport, artifactStore, resolveContext: async () => context });
const tools = new Map(entry.tools.map(tool => [tool.name, tool]));
const results = [];
let sequence = 0;
let live;
let identity;
let foregroundBefore;
let paused = false;
let started = false;
let fatal;
save('sources.json', Object.fromEntries(['targets/three-d/runtime.js', 'targets/three-d/environment.js', 'targets/three-d/tools.js', 'targets/three-d/agent_runtime.py', 'targets/three-d/viewport.py'].map(path => [path, digest(readFileSync(join(root, path)))])));
async function powershell(script) {
  const { stdout } = await promisify(execFile)('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', script], { windowsHide: true, timeout: 15000 });
  return JSON.parse(stdout.trim());
}
async function foreground() {
  return powershell(`Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public class FG { [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow(); [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p); }'; $h=[FG]::GetForegroundWindow(); $p=0; [void][FG]::GetWindowThreadProcessId($h,[ref]$p); @{hwnd=$h.ToInt64();pid=$p}|ConvertTo-Json -Compress`);
}
function sameRuntime() {
  if (!identity) return;
  const status = viewport.status(workspaceKey);
  assert.equal(status.pid, identity.pid);
  assert.equal(status.connection.runtimeGeneration, identity.runtimeGeneration);
}
async function receipt(kind, request, fn) {
  sameRuntime(); abort.signal.throwIfAborted();
  const id = `${kind}-${++sequence}`;
  try {
    // Only a refusal before dispatch is retryable. Never replay an unknown write.
    const until = Date.now() + 90000;
    let value;
    for (;;) {
      try { value = await fn(); break; }
      catch (error) {
        if (error.code !== 'BLENDER_BUSY' || Date.now() >= until) throw error;
        await delay(20, undefined, { signal: abort.signal });
      }
    }
    save(`${id}.json`, { request, value }); return value;
  } catch (error) { save(`${id}.json`, { request, error: errorInfo(error) }); throw error; }
}
const cmd = (op, payload = {}) => receipt('cmd', { op, payload }, () => viewport.command({ id: `w10-${sequence}`, targetId: workspaceKey, generation: 1, op, payload }, abort.signal, workspaceKey));
const invoke = (name, args) => receipt('tool', { name, args }, () => tools.get(name).execute(args, { signal: abort.signal }));
async function check(id, expected_contract, fn) {
  try {
    const observation = await fn();
    results.push({ id, expected_contract, verdict: 'PASS', observation });
    log(`PASS ${id}: ${JSON.stringify(observation)}`);
  } catch (error) {
    results.push({ id, expected_contract, verdict: 'FAIL', error: errorInfo(error) });
    log(`FAIL ${id}: ${error.code || error.name}: ${error.message}`);
  }
  save('report.json', { taskId: 'V5-W10-LIVE-VERIFY', runDir, results });
}
const objects = async () => (await cmd('scene.query', { kind: 'full', includeUnmanaged: true, limit: 1000 })).objects;
const stableId = 'obj_w10_resume_probe';
const writeArgs = () => ({ action: 'apply', ...live, mode: 'apply', ops: [{ opId: 'object.ensure', stepId: 'w10_create_probe', args: { sceneId: 'scn_main', stableId, label: 'W10ResumeProbe', kind: 'empty' } }] });
async function capture(source, extra = {}) {
  const result = await invoke('blender_capture', { action: 'capture', source, ...live, resolution: { width: 960, height: 540 }, ...extra });
  assert.equal(result.ok, true);
  const data = result.data;
  const stored = await artifactStore.get({ workspaceId: workspaceKey, actor: context.owner, authorizeStore: () => true, artifactId: data.artifactId });
  const png = stored.bytes;
  assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  assert.equal(digest(png), data.sha256);
  writeFileSync(join(runDir, `${source}.png`), png);
  save(`${source}.json`, data);
  return data;
}
try {
  foregroundBefore = await foreground(); save('foreground-before.json', foregroundBefore);
  assert.equal(viewport.status(workspaceKey).state, 'cold');
  const probe = await viewport.probe(); save('probe.json', probe); assert.equal(probe.version, '5.3.0');
  const initial = await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey);
  const png = initial.png || initial;
  assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  writeFileSync(join(runDir, 'initial.png'), png);
  const hello = await cmd('hello'); save('hello.json', hello); assert.ok(hello.supportedOps.includes('control.state'));
  identity = { pid: viewport.status(workspaceKey).pid, runtimeGeneration: viewport.status(workspaceKey).connection.runtimeGeneration };
  const children = await powershell(`@(Get-CimInstance Win32_Process -Filter 'ParentProcessId = ${identity.pid}' | Select-Object ProcessId,ParentProcessId,Name,ExecutablePath)|ConvertTo-Json -Compress`);
  assert.ok([children].flat().some(child => child.Name.toLowerCase() === 'blender.exe'));
  save('identity.json', { ...identity, children, probe, initialSha256: digest(png) });
  live = (await invoke('blender_project', { action: 'list' })).data.projects[0].live;
  started = true;
  await check('control.idle', 'Initial view.get humanControlState is idle', async () => {
    const view = await cmd('view.get'); assert.equal(view.humanControlState, 'idle'); return view;
  });
  const pause = await invoke('blender_control', { action: 'pause', resource: 'scene' }); paused = true;
  save('pause.json', pause);
  await check('control.paused-view', 'After pause, view.get humanControlState is paused', async () => {
    const view = await cmd('view.get'); assert.equal(view.humanControlState, 'paused'); return view;
  });
  await check('control.paused-status', 'Status separates paused human state from lease availability', async () => {
    const status = (await invoke('blender_control', { action: 'status', resource: 'scene' })).data;
    assert.equal(status.paused, true); assert.equal(status.status, 'paused');
    assert.equal(status.humanControlState, 'paused'); assert.equal(status.leaseState, 'available');
    return status;
  });
  await check('control.paused-write', 'Paused scene_apply returns CONTROL_PAUSED and leaves all objects unchanged', async () => {
    const before = await objects(); let rejected;
    try { await invoke('blender_scene_apply', writeArgs()); } catch (error) { rejected = error; }
    const after = await objects();
    assert.equal(rejected?.code, 'CONTROL_PAUSED'); assert.deepEqual(after, before);
    return { code: rejected.code, objectsBefore: before.length, objectsAfter: after.length, names: after.map(object => object.name), effectState: rejected.details?.effectState };
  });
  const resume = await invoke('blender_control', { action: 'resume', resource: 'scene' }); paused = false;
  save('resume.json', resume);
  await check('control.resumed-view', 'After resume, view.get humanControlState is idle', async () => {
    const view = await cmd('view.get'); assert.equal(view.humanControlState, 'idle'); return view;
  });
  await check('control.resumed-write', 'Resumed scene_apply commits and independent scene.query sees its object', async () => {
    const before = await objects(); const result = await invoke('blender_scene_apply', writeArgs());
    const after = await objects(); const object = after.find(item => item.stableId === stableId);
    assert.equal(result.effectState, 'committed'); assert.equal(after.length, before.length + 1); assert.ok(object);
    const status = (await invoke('blender_control', { action: 'status', resource: 'scene' })).data;
    assert.equal(status.humanControlState, 'idle'); assert.equal(status.status, 'idle'); assert.equal(status.paused, false);
    return { effectState: result.effectState, objectsBefore: before.length, objectsAfter: after.length, object, status };
  });
  await check('overlays.fields', 'view.get overlays contains all five boolean fields', async () => {
    const view = await cmd('view.get');
    for (const key of ['showWireframes', 'showFaceOrientation', 'showOverlays', 'showAxis', 'showStats']) assert.equal(typeof view.overlays[key], 'boolean', key);
    return view.overlays;
  });
  for (const value of [false, true]) await check(`overlays.${value}`, `showAxis and showStats read back ${value}`, async () => {
    await cmd('view.set', { changes: { overlays: { showAxis: value, showStats: value } } });
    const view = await cmd('view.get'); assert.equal(view.overlays.showAxis, value); assert.equal(view.overlays.showStats, value);
    return view.overlays;
  });
  await check('capture.live', 'Live capture workspace/shading equals independent view.get', async () => {
    // Publish the frame first so metadata evidence survives a failing view.get.
    const data = await capture('live'); assert.ok(data.workspace); assert.ok(data.shading);
    const view = await cmd('view.get'); assert.equal(data.workspace, view.workspace); assert.equal(data.shading, view.shading);
    return data;
  });
  await check('capture.inspection-sheet', 'Each inspection sheet view reports requested MATERIAL shading', async () => {
    const data = await capture('inspection_sheet', { shading: 'MATERIAL' });
    assert.equal(data.views.length, 4);
    for (const view of data.views) assert.equal(view.shading, 'MATERIAL');
    return data;
  });
} catch (error) { fatal = errorInfo(error); save('fatal.json', fatal); log(`FATAL: ${error.code || error.name}: ${error.message}`); }
finally {
  if (paused) await invoke('blender_control', { action: 'resume', resource: 'scene' }).catch(error => save('cleanup-error.json', errorInfo(error)));
  await viewport.dispose(); await entry.dispose(); clearTimeout(timer);
  if (foregroundBefore) await check('isolation.foreground', 'Foreground PID preserved before startup and after disposal', async () => {
    const after = await foreground(); save('foreground-after.json', after); assert.equal(after.pid, foregroundBefore.pid); return { before: foregroundBefore, after };
  });
  const exitCode = !started ? 2 : fatal || results.some(item => item.verdict !== 'PASS') ? 1 : 0;
  save('report.json', { taskId: 'V5-W10-LIVE-VERIFY', runDir, identity, results, fatal, exitCode });
  log(`Artifacts: ${runDir}`); log(`Exit code: ${exitCode}`); process.exitCode = exitCode;
}
