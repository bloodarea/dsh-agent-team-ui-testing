// Real Blender GUI acceptance for the interacting control state.
// Run: node tests/acceptance/blender-v5-interacting-live.mjs
// Starts a private GUI instance; no --background and no shared-panel reuse.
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
const runDir = join(root, 'tests/acceptance/runs', `interacting-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const save = (name, value) => writeFileSync(join(runDir, name), JSON.stringify(value, null, 2));
const log = text => { console.log(text); appendFileSync(join(runDir, 'output.log'), `${text}\n`); };
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const errorInfo = error => ({ name: error?.name, code: error?.code, message: error?.message, status: error?.status,
  retryable: error?.retryable, category: error?.category, effectState: error?.effectState, details: error?.details,
  runtimeCode: error?.runtimeCode, commandId: error?.commandId });
const workspaceKey = `v5-interacting-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceRoot: root, owner: `interacting-${process.pid}`, workspaceId: workspaceKey };
const abort = new AbortController();
const timeoutMs = Number(process.env.BLENDER_V5_TIMEOUT_MS || 600000);
const timer = setTimeout(() => abort.abort(new Error('Interacting live test deadline exceeded')), timeoutMs);
const launched = [];
const viewport = createBlenderViewport({
  blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe',
  commandTimeoutMs: 90000,
  spawnProcess(executable, args, options) {
    assert.ok(!args.includes('--background'), 'A visible GUI Blender process is required');
    const child = spawn(executable, args, options);
    launched.push({ executable, args, pid: child.pid, startedAt: new Date().toISOString() });
    save('launches.json', launched);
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
const sequence = { value: 0 };
let live;
let started = false;
let fatal;
let foregroundBefore;
let foregroundDuring;
let foregroundDuringPromise;
let foregroundAfterWork;
let blenderGuiPids = [];
const sourcePaths = ['targets/three-d/runtime.js', 'targets/three-d/environment.js', 'targets/three-d/tools.js',
  'targets/three-d/agent_runtime.py', 'targets/three-d/viewport.py', 'targets/three-d/editor_windows.py'];
save('sources.json', Object.fromEntries(sourcePaths.map(path => [path, digest(readFileSync(join(root, path)))])));
async function powershell(script) {
  const { stdout } = await promisify(execFile)('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', script], { windowsHide: true, timeout: 15000 });
  return JSON.parse(stdout.trim());
}
async function foreground() {
  return powershell(`Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public class FG { [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow(); [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p); }'; $h=[FG]::GetForegroundWindow(); $p=0; [void][FG]::GetWindowThreadProcessId($h,[ref]$p); @{hwnd=$h.ToInt64();pid=$p}|ConvertTo-Json -Compress`);
}

async function invoke(name, args) {
  abort.signal.throwIfAborted();
  const id = `tool-${++sequence.value}`;
  try {
    const value = await tools.get(name).execute(args, { signal: abort.signal });
    save(`${id}.json`, { name, args, value });
    return value;
  } catch (error) {
    save(`${id}.json`, { name, args, error: errorInfo(error) });
    throw error;
  }
}
async function cmd(op, payload = {}) {
  const id = `command-${++sequence.value}`;
  const request = { id, targetId: workspaceKey, generation: 1, op, payload };
  try {
    const result = await viewport.command(request, abort.signal, workspaceKey);
    save(`${id}.json`, { request, result });
    return result;
  } catch (error) {
    save(`${id}.json`, { request, error: errorInfo(error) });
    throw error;
  }
}
async function sceneSnapshot() {
  return cmd('scene.query', { kind: 'full', includeUnmanaged: true, limit: 1000 });
}
async function check(id, expectedContract, fn) {
  const startedAt = Date.now();
  try {
    const observation = await fn();
    results.push({ id, expectedContract, verdict: 'PASS', observation, elapsedMs: Date.now() - startedAt });
    log(`PASS ${id}: ${JSON.stringify(observation)}`);
    save('report.json', { taskId: 'V5-W10-INTERACTING-LIVE', runDir, results });
    return true;
  } catch (error) {
    results.push({ id, expectedContract, verdict: 'FAIL', error: errorInfo(error), elapsedMs: Date.now() - startedAt });
    log(`FAIL ${id}: ${error.code || error.name}: ${error.message}`);
    save('report.json', { taskId: 'V5-W10-INTERACTING-LIVE', runDir, results });
    return false;
  }
}
const sceneApplyArgs = () => ({ action: 'apply', ...live, mode: 'apply', ops: [{ opId: 'object.ensure', stepId: 'interacting_probe',
  args: { sceneId: 'scn_main', stableId: 'obj_v5_interacting_probe', label: 'V5InteractingProbe', kind: 'empty' } }] });

try {
  foregroundBefore = await foreground();
  save('foreground-before.json', foregroundBefore);
  assert.equal(viewport.status(workspaceKey).state, 'cold');
  const probe = await viewport.probe();
  save('probe.json', probe);
  assert.equal(probe.version, '5.3.0');
  // Empty interactive bootstrap frame obtains this instance's generation without input.
  const initialFrame = await viewport.frame({ input: [], size: [200, 200], editors: [] }, abort.signal, workspaceKey, null);
  const png = initialFrame.png || initialFrame;
  assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  assert.equal(png.readUInt32BE(16), 200);
  assert.equal(png.readUInt32BE(20), 200);
  writeFileSync(join(runDir, 'initial.png'), png);
  save('initial-frame.json', { generation: initialFrame.generation, size: [200, 200], sha256: digest(png), bytes: png.length,
    viewportStatus: viewport.status(workspaceKey) });
  const hello = await cmd('hello');
  assert.ok(hello.supportedOps.includes('view.get'));
  const identity = { pid: viewport.status(workspaceKey).pid, runtimeGeneration: viewport.status(workspaceKey).connection.runtimeGeneration,
    viewportGeneration: initialFrame.generation };
  assert.ok(identity.pid > 0);
  save('identity.json', { ...identity, probe });
  const children = await powershell(`@(Get-CimInstance Win32_Process -Filter 'ParentProcessId = ${identity.pid}' | Select-Object ProcessId,ParentProcessId,Name,ExecutablePath)|ConvertTo-Json -Compress`);
  save('gui-processes.json', children);
  blenderGuiPids = [children].flat().filter(child => child.Name?.toLowerCase() === 'blender.exe')
    .map(child => Number(child.ProcessId));
  assert.ok(blenderGuiPids.length > 0, 'The private launcher must own a real Blender GUI child');
  const projects = await invoke('blender_project', { action: 'list' });
  live = projects.data.projects[0]?.live;
  assert.ok(live?.targetId && live?.generation, 'A live target binding is required');
  save('live-binding.json', live);
  started = true;
  const sceneBeforeInput = await sceneSnapshot();
  save('scene-before-input.json', sceneBeforeInput);

  await check('baseline.idle', 'blender_view get reads humanControlState idle before input', async () => {
    const result = await invoke('blender_view', { action: 'get', ...live });
    assert.equal(result.data.view.humanControlState, 'idle');
    return { view: result.data.view };
  });

  const inputRequest = { input: [{ kind: 'move', x: 0.5, y: 0.5, shift: false, ctrl: false, alt: false }], size: [200, 200], editors: [], generation: initialFrame.generation };
  const inputStartedAt = Date.now();
  const inputFrame = await viewport.frame(inputRequest, abort.signal, workspaceKey, null);
  const inputEndedAt = Date.now();
  const inputPng = inputFrame.png || inputFrame;
  assert.equal(inputPng.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  save('input-frame.json', { request: inputRequest, generation: inputFrame.generation, size: [200, 200],
    sha256: digest(inputPng), bytes: inputPng.length, startedAt: new Date(inputStartedAt).toISOString(),
    completedAt: new Date(inputEndedAt).toISOString(), elapsedMs: inputEndedAt - inputStartedAt,
    dispatchedEvent: 'editor_windows.py WindowPointer.dispatch → window.event_simulate(MOUSEMOVE)' });
  foregroundDuringPromise = foreground().then(value => {
    foregroundDuring = value;
    save('foreground-during.json', value);
    return value;
  }).catch(error => ({ error: errorInfo(error) }));

  let immediateView;
  let immediateViewEndedAt;
  const immediateOk = await check('input.immediate-interacting', 'Immediately after nonempty input frame, blender_view get reads interacting', async () => {
    const result = await invoke('blender_view', { action: 'get', ...live });
    immediateViewEndedAt = Date.now();
    immediateView = result.data.view;
    assert.equal(immediateView.humanControlState, 'interacting');
    return { view: immediateView, msFromInputFrameReturn: immediateViewEndedAt - inputEndedAt,
      msFromInputFrameStart: immediateViewEndedAt - inputStartedAt };
  });
  if (!immediateOk) throw new Error('Immediate interacting state was not observed; skip write to avoid an out-of-window mutation.');

  let busyError;
  const writeStartedAt = Date.now();
  const busyArgs = sceneApplyArgs();
  try { await invoke('blender_scene_apply', busyArgs); }
  catch (error) { busyError = error; }
  const busyObservedAt = Date.now();
  const writeEvidence = { requestedTool: 'blender_scene_apply', args: busyArgs, error: busyError ? errorInfo(busyError) : null,
    elapsedMs: busyObservedAt - writeStartedAt, msFromInputFrameStart: busyObservedAt - inputStartedAt };
  save('interacting-write.json', writeEvidence);
  await check('input.runtime-busy-and-retryable', 'Real kernel refuses immediate write with BLENDER_BUSY and retryable true', async () => {
    assert.ok(busyError, 'Expected the write to be refused');
    assert.equal(busyError.details?.runtimeCode ?? busyError.code, 'BLENDER_BUSY');
    assert.equal(busyError.retryable, true);
    assert.equal(busyError.message, 'Human input is currently controlling Blender.');
    return writeEvidence;
  });
  await check('input.public-write-code', 'Task contract: immediate blender_scene_apply exposes public BUSY and runtimeCode BLENDER_BUSY', async () => {
    assert.equal(busyError?.code, 'BUSY');
    assert.equal(busyError?.details?.runtimeCode, 'BLENDER_BUSY');
    return writeEvidence;
  });
  await check('input.refusal-effect-metadata', 'A refusal before mutation preserves effectState none', async () => {
    assert.equal(busyError?.details?.effectState ?? busyError?.effectState, 'none');
    return writeEvidence;
  });
  const sceneAfterRefusal = await sceneSnapshot();
  save('scene-after-interacting-write.json', sceneAfterRefusal);
  await check('input.refusal-no-scene-effects', 'Independent scene.query sees the identical object set after refused write', async () => {
    assert.deepEqual(sceneAfterRefusal.objects, sceneBeforeInput.objects);
    assert.equal(sceneAfterRefusal.objects.some(object => object.stableId === 'obj_v5_interacting_probe'), false);
    return { objectCountBefore: sceneBeforeInput.objects.length, objectCountAfterRefusal: sceneAfterRefusal.objects.length,
      objectsEqual: true, readbackMsFromInputFrameStart: Date.now() - inputStartedAt };
  });

  const waitStartedAt = Date.now();
  await delay(350, undefined, { signal: abort.signal });
  const afterWaitAt = Date.now();
  await check('input.expires-to-idle', 'After more than 300ms from input, blender_view get reads idle', async () => {
    const result = await invoke('blender_view', { action: 'get', ...live });
    assert.equal(result.data.view.humanControlState, 'idle');
    return { view: result.data.view, msFromInputFrameStart: Date.now() - inputStartedAt,
      waitedAfterImmediateChecksMs: afterWaitAt - waitStartedAt };
  });

  await check('input.write-committed-after-idle', 'After interaction window expires, blender_scene_apply commits and independent query sees the new object', async () => {
    const result = await invoke('blender_scene_apply', sceneApplyArgs());
    const afterCommit = await sceneSnapshot();
    save('scene-after-idle-commit.json', afterCommit);
    assert.equal(result.effectState, 'committed');
    assert.equal(afterCommit.objects.length, sceneAfterRefusal.objects.length + 1);
    const object = afterCommit.objects.find(item => item.stableId === 'obj_v5_interacting_probe');
    assert.ok(object);
    return { effectState: result.effectState, result: result.data, objectCountBefore: sceneAfterRefusal.objects.length,
      objectCountAfter: afterCommit.objects.length, object, msFromInputFrameStart: Date.now() - inputStartedAt };
  });
  foregroundAfterWork = await foreground();
  save('foreground-after-work.json', foregroundAfterWork);
} catch (error) {
  fatal = errorInfo(error);
  save('fatal.json', fatal);
  log(`FATAL: ${fatal.code || fatal.name}: ${fatal.message}`);
} finally {
  await viewport.dispose();
  await entry.dispose();
  clearTimeout(timer);
  if (foregroundBefore && blenderGuiPids.length) await check('isolation.blender-not-foreground', 'The isolated Blender GUI PID is absent from foreground samples during and after the run', async () => {
    const duringResult = await foregroundDuringPromise;
    assert.equal(duringResult?.error, undefined, 'Foreground sampling after input must succeed');
    assert.ok(Number.isInteger(foregroundDuring?.pid), 'Foreground sampling after input must return a PID');
    assert.ok(Number.isInteger(foregroundAfterWork?.pid), 'Foreground sampling after work must return a PID');
    const foregroundAfter = await foreground();
    save('foreground-after.json', foregroundAfter);
    const samples = [
      { stage: 'after-input', ...foregroundDuring },
      { stage: 'after-work', ...foregroundAfterWork },
      { stage: 'after-teardown', ...foregroundAfter },
    ];
    const blenderForegroundSamples = samples.filter(sample => blenderGuiPids.includes(sample.pid));
    assert.deepEqual(blenderForegroundSamples, []);
    return { blenderGuiPids, samples, blenderForegroundSamples };
  });
  const exitCode = !started ? 2 : fatal || results.some(result => result.verdict !== 'PASS') ? 1 : 0;
  save('report.json', { taskId: 'V5-W10-INTERACTING-LIVE', runDir, results, fatal, exitCode });
  log(`Artifacts: ${runDir}`);
  log(`Exit code: ${exitCode}`);
  process.exitCode = exitCode;
}
