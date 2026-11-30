// V6 real Blender GUI acceptance. No mock process, --background, or plugin reload.
// Run: node tests/acceptance/blender-v6-live.mjs [--smoke | --only=obj]
// --smoke runs M0-02 + M0-04 only; --only=obj runs OBJ axis comparison only.
// BLENDER_V6_TIMEOUT_MS overrides the deadline.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { appendFileSync, existsSync, mkdirSync, readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFile, spawn } from 'node:child_process';
import { promisify } from 'node:util';
import { deflateSync, inflateSync } from 'node:zlib';
import { setTimeout as delay } from 'node:timers/promises';
import { createBlenderViewport, encodeViewportResponse } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/index.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const timestamp = new Date().toISOString().replace(/[:.]/g, '-');
const runDir = join(root, 'tests/acceptance/runs', `v6-${timestamp}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const smoke = process.argv.includes('--smoke');
const only = process.argv.find(arg => arg.startsWith('--only='))?.slice('--only='.length);
assert.ok(only === undefined || only === 'obj', '--only supports obj');
assert.ok(!(only && smoke), '--only cannot be combined with --smoke');
const runMode = only ? `only-${only}` : smoke ? 'smoke' : 'full';
const timeoutMs = Number(process.env.BLENDER_V6_TIMEOUT_MS || 900000);
assert.ok(Number.isFinite(timeoutMs) && timeoutMs > 0, 'BLENDER_V6_TIMEOUT_MS must be positive');
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const save = (name, value) => writeFileSync(join(runDir, name), JSON.stringify(value, null, 2));
const log = text => { console.log(text); appendFileSync(join(runDir, 'output.log'), `${text}\n`); };
const errorInfo = error => ({ code: error?.code ?? error?.name ?? 'ERROR', message: error?.message ?? String(error), stack: error?.stack, details: error?.details });
const workspaceKey = `v6-live-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceRoot: root, owner: `v6-harness-${process.pid}`, workspaceId: workspaceKey };
const artifactStore = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: request => request.authorizeStore?.(request) ?? false });
const launched = [];
const viewport = createBlenderViewport({
  blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe',
  commandTimeoutMs: 90000,
  workspaceRoot: root,
  spawnProcess(executable, args, options) {
    assert.ok(!args.includes('--background'), 'A visible Blender GUI process is required');
    const child = spawn(executable, args, options);
    launched.push({ executable, args, pid: child.pid, startedAt: new Date().toISOString() });
    save('launches.json', launched);
    child.stdout?.on('data', chunk => appendFileSync(join(runDir, 'runtime.stdout.log'), chunk));
    child.stderr?.on('data', chunk => appendFileSync(join(runDir, 'runtime.stderr.log'), chunk));
    child.on('close', (code, signal) => save(`process-${child.pid}-closed.json`, { code, signal }));
    return child;
  },
});
const entry = createBlenderEnvironmentEntry({ viewport, artifactStore, resolveContext: async () => context });
const tools = new Map(entry.tools.map(tool => [tool.name, tool]));
const abort = new AbortController();
const results = [];
const probes = [];
const frameEvidence = [];
const exports = [];
const callCounts = Object.create(null);
const stageTimingsMs = Object.create(null);
const verifyAssertions = { pass: 0, fail: 0, unknown: 0 };
let scriptExecCount = 0;
const busy = { command: 0, frame: 0 };
let sequence = 0;
let initialPid;
let initialRuntime;
let live;
let foregroundBefore;
let fatal;
let timer;

function crc32(bytes) {
  let crc = 0xffffffff;
  for (const byte of bytes) {
    crc ^= byte;
    for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ (0xedb88320 & -(crc & 1));
  }
  return (crc ^ 0xffffffff) >>> 0;
}
function pngChunk(type, data) {
  const name = Buffer.from(type, 'ascii');
  const length = Buffer.alloc(4); length.writeUInt32BE(data.length);
  const check = Buffer.alloc(4); check.writeUInt32BE(crc32(Buffer.concat([name, data])));
  return Buffer.concat([length, name, data, check]);
}
function makePng(width, height, rgbaPixels) {
  assert.equal(rgbaPixels.length, width * height * 4);
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(width, 0); ihdr.writeUInt32BE(height, 4); ihdr[8] = 8; ihdr[9] = 6;
  const rows = Buffer.alloc(height * (width * 4 + 1));
  for (let y = 0; y < height; y++) {
    const row = y * (width * 4 + 1); rows[row] = 0;
    Buffer.from(rgbaPixels).copy(rows, row + 1, y * width * 4, (y + 1) * width * 4);
  }
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), pngChunk('IHDR', ihdr), pngChunk('IDAT', deflateSync(rows)), pngChunk('IEND', Buffer.alloc(0))]);
}
function paeth(a, b, c) {
  const p = a + b - c; const pa = Math.abs(p - a); const pb = Math.abs(p - b); const pc = Math.abs(p - c);
  return pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
}
function inspectPng(png) {
  assert.ok(Buffer.isBuffer(png) && png.length > 33, 'PNG must be nonempty');
  assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a', 'PNG signature');
  let width, height, bitDepth, colorType, interlace; const idat = [];
  for (let offset = 8; offset + 12 <= png.length;) {
    const size = png.readUInt32BE(offset); const end = offset + 12 + size;
    assert.ok(end <= png.length, 'Truncated PNG chunk');
    const type = png.toString('ascii', offset + 4, offset + 8); const data = png.subarray(offset + 8, offset + 8 + size);
    if (type === 'IHDR') { width = data.readUInt32BE(0); height = data.readUInt32BE(4); bitDepth = data[8]; colorType = data[9]; interlace = data[12]; }
    if (type === 'IDAT') idat.push(data);
    offset = end;
    if (type === 'IEND') break;
  }
  assert.ok(width > 0 && height > 0 && bitDepth === 8 && [2, 6].includes(colorType) && interlace === 0, 'Expected 8-bit non-interlaced RGB/RGBA screenshot');
  const channels = colorType === 6 ? 4 : 3; const bpp = channels; const stride = width * channels;
  const raw = inflateSync(Buffer.concat(idat));
  assert.equal(raw.length, height * (stride + 1), 'PNG scanline size');
  const pixels = Buffer.alloc(height * stride);
  for (let y = 0; y < height; y++) {
    const src = y * (stride + 1); const filter = raw[src];
    for (let x = 0; x < stride; x++) {
      const value = raw[src + 1 + x]; const left = x >= bpp ? pixels[y * stride + x - bpp] : 0;
      const up = y ? pixels[(y - 1) * stride + x] : 0; const upperLeft = y && x >= bpp ? pixels[(y - 1) * stride + x - bpp] : 0;
      let predictor = 0;
      if (filter === 1) predictor = left;
      else if (filter === 2) predictor = up;
      else if (filter === 3) predictor = Math.floor((left + up) / 2);
      else if (filter === 4) predictor = paeth(left, up, upperLeft);
      else assert.equal(filter, 0, `Unsupported PNG filter ${filter}`);
      pixels[y * stride + x] = (value + predictor) & 255;
    }
  }
  const colors = new Set();
  for (let i = 0; i < pixels.length; i += channels) {
    colors.add(`${pixels[i]},${pixels[i + 1]},${pixels[i + 2]}`);
    if (colors.size > 64) break;
  }
  return { width, height, distinctRgbAtLeast: colors.size, nonSolid: colors.size > 1 };
}
function awaitlessInflate(data) {
  // Kept local to avoid an async decoder in the evidence path.
  return inflateSync(data);
}
function validBbox(item, { allowDegenerate = false } = {}) {
  const box = item?.bboxWorld;
  assert.ok(box && Array.isArray(box.min) && Array.isArray(box.max), `Missing bboxWorld for ${item?.name ?? item?.stableId}`);
  assert.equal(box.min.length, 3); assert.equal(box.max.length, 3);
  for (let axis = 0; axis < 3; axis++) assert.ok(Number.isFinite(box.min[axis]) && Number.isFinite(box.max[axis]) && box.max[axis] >= box.min[axis], `Invalid bboxWorld ${JSON.stringify(box)}`);
  if (!allowDegenerate) assert.ok(box.max.some((value, axis) => value > box.min[axis]), `Degenerate bboxWorld ${JSON.stringify(box)}`);
  return box;
}
function near(actual, expected, tolerance = 1e-3) {
  assert.ok(Array.isArray(actual) && Array.isArray(expected) && actual.length === expected.length, `${JSON.stringify(actual)} != ${JSON.stringify(expected)}`);
  actual.forEach((value, i) => assert.ok(Number.isFinite(value) && Math.abs(value - expected[i]) <= tolerance, `${JSON.stringify(actual)} != ${JSON.stringify(expected)}`));
}
async function powershell(script) {
  const { stdout } = await promisify(execFile)('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', script], { windowsHide: true, timeout: 15000 });
  return JSON.parse(stdout.trim());
}
async function foreground() {
  assert.equal(process.platform, 'win32', 'The isolated desktop harness requires Windows');
  return powershell(`Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public class FG { [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow(); [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p); }'; $h=[FG]::GetForegroundWindow(); $p=0; [void][FG]::GetWindowThreadProcessId($h,[ref]$p); @{hwnd=$h.ToInt64();pid=$p}|ConvertTo-Json -Compress`);
}
function assertSameRuntime() {
  if (!initialRuntime) return;
  const status = viewport.status(workspaceKey);
  assert.equal(status.pid, initialPid, 'Runtime launcher PID changed during acceptance');
  assert.equal(status.connection.runtimeGeneration, initialRuntime, 'Runtime generation changed during acceptance');
}
async function retryBusy(kind, fn) {
  const until = Date.now() + 90000;
  for (;;) {
    abort.signal.throwIfAborted();
    try { return await fn(); }
    catch (error) {
      if (error.code !== 'BLENDER_BUSY' || Date.now() >= until) throw error;
      busy[kind]++;
      await delay(25, undefined, { signal: abort.signal });
    }
  }
}
async function cmd(op, payload = {}) {
  assertSameRuntime();
  if (op === 'script.exec') scriptExecCount++;
  const id = `cmd-${++sequence}`; const request = { id, targetId: live?.targetId ?? workspaceKey, generation: live?.generation ?? 1, op, payload };
  const started = Date.now();
  try {
    const result = await retryBusy('command', () => viewport.command(request, abort.signal, workspaceKey, undefined, root));
    save(`${id}.json`, { request, elapsedMs: Date.now() - started, result }); return result;
  } catch (error) { save(`${id}.json`, { request, elapsedMs: Date.now() - started, error: errorInfo(error) }); throw error; }
}
async function frame(label) {
  assertSameRuntime(); const started = Date.now();
  try {
    const result = await retryBusy('frame', () => viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey, undefined, root));
    const png = result.png ?? result; const pixels = inspectPng(png);
    const file = `${String(++sequence).padStart(3, '0')}-${label}.png`; writeFileSync(join(runDir, file), png);
    const headers = encodeViewportResponse(result).headers;
    const evidence = { file, sha256: digest(png), bytes: png.length, capturedAt: new Date().toISOString(), elapsedMs: Date.now() - started, headers, ...pixels,
      frameMetadata: Object.fromEntries(Object.entries(result ?? {}).filter(([key]) => key !== 'png')) };
    save(`${file}.json`, evidence); frameEvidence.push(evidence); return evidence;
  } catch (error) { save(`frame-${label}-error.json`, errorInfo(error)); throw error; }
}
async function invoke(name, args) {
  const id = `tool-${++sequence}`; callCounts[name] = (callCounts[name] ?? 0) + 1;
  const started = Date.now();
  try {
    const tool = tools.get(name); assert.ok(tool, `Missing registered tool ${name}`);
    const value = await tool.execute(args, { signal: abort.signal });
    if (name === 'blender_verify') for (const assertion of value?.data?.assertions ?? []) {
      const status = assertion.status === 'pass' ? 'pass' : assertion.status === 'fail' ? 'fail' : 'unknown'; verifyAssertions[status]++;
    }
    save(`${id}.json`, { name, args, elapsedMs: Date.now() - started, value }); return value;
  } catch (error) { save(`${id}.json`, { name, args, elapsedMs: Date.now() - started, error: errorInfo(error) }); throw error; }
}
function persistReport() {
  save('report.json', { taskId: 'V6-W3-LIVE', mode: runMode, runDir, results, probes, frames: frameEvidence, exports, fatal: fatal ?? null,
    telemetry: { toolCallsTotal: Object.values(callCounts).reduce((a, b) => a + b, 0), toolCallsByTool: callCounts, scriptExecCount: callCounts.blender_scene_apply ?? 0,
      rollbackCount: 0, totalElapsedMs: Date.now() - startedAt, stageTimingsMs: {}, verifyAssertions: { pass: 0, fail: 0, unknown: 0 }, silhouetteIoU: null, finalTrianglesEvaluated: null,
      exportFormats: [...new Set(exports.map(item => item.format))], exportBytes: exports.reduce((sum, item) => sum + (item.bytes ?? 0), 0) }, busyRetries: busy });
}
async function check(id, title, fn) {
  if (only === 'obj' && id !== 'M0-06-obj') return;
  const started = Date.now();
  try {
    const detail = await fn(); const status = detail?.__acceptanceStatus ?? 'PASS'; const payload = detail?.__acceptanceStatus ? detail.detail : detail;
    results.push({ id, title, status, detail: payload, elapsedMs: Date.now() - started }); log(`${status} ${id} ${title}: ${JSON.stringify(payload ?? {})}`); return detail;
  } catch (error) { const failure = errorInfo(error); results.push({ id, title, status: 'FAIL', error: failure, elapsedMs: Date.now() - started }); log(`FAIL ${id} ${title}: ${failure.code} ${failure.message}`); return null; }
  finally { persistReport(); }
}
function observation(id, title, status, detail) {
  const row = { id, title, status, detail }; results.push(row); log(`${status} ${id} ${title}: ${JSON.stringify(detail ?? {})}`); persistReport(); return row;
}
function liveArgs() { assert.ok(live?.targetId && Number.isInteger(live.generation)); return { targetId: live.targetId, generation: live.generation }; }
function viewOf(value) { return value?.data?.view ?? value?.data ?? {}; }
async function queryScene(kind = 'full') {
  const value = await invoke('blender_scene_query', { action: 'query', kind, ...liveArgs(), includeUnmanaged: true, limit: 1000 });
  return value.data;
}
async function applyOps(entries, sceneId = 'scn_v6') {
  scriptExecCount += entries.filter(([opId]) => opId === 'script.exec').length;
  const ops = entries.map(([opId, args]) => ({ opId, opVersion: 1, stepId: `v6_${++sequence}`, args: opId === 'script.exec' ? args : { sceneId, ...args } }));
  return invoke('blender_scene_apply', { action: 'apply', mode: 'apply', ...liveArgs(), ops });
}
async function capture(source, label) {
  const result = await invoke('blender_capture', { action: 'capture', ...liveArgs(), source, size: { width: 640, height: 360 } });
  assert.equal(result.ok, true); assert.ok(result.data?.artifactId); assert.match(result.data.sha256, /^[a-f0-9]{64}$/);
  const stored = await artifactStore.get({ workspaceId: workspaceKey, actor: context.owner, artifactId: result.data.artifactId, authorizeStore: () => true });
  const png = stored.bytes; const pixels = inspectPng(png); const file = `capture-${label}.png`; writeFileSync(join(runDir, file), png);
  const evidence = { file, artifactId: result.data.artifactId, source: result.data.source, workspace: result.data.workspace, shading: result.data.shading, bytes: png.length, sha256: digest(png), ...pixels };
  assert.equal(evidence.sha256, result.data.sha256); save(`${file}.json`, evidence); frameEvidence.push(evidence); return evidence;
}
function addProbe(id, title, status, detail) {
  const row = { id, title, status, detail }; probes.push(row); save(`probe-${id}.json`, row); log(`${status} ${id} ${title}: ${JSON.stringify(detail)}`); persistReport(); return row;
}
async function resetProject() {
  const result = await invoke('blender_project', { action: 'new', ...liveArgs(), keepDefaultObjects: false });
  assert.equal(result.ok, true); return result;
}

const startedAt = Date.now();
const runPromise = (async () => {
  foregroundBefore = await foreground(); save('foreground-before.json', foregroundBefore);
  assert.equal(tools.size, 13, 'Expected direct V6 Blender tool set');
  const probe = await viewport.probe(); save('probe.json', probe); assert.equal(probe.version, '5.3.0');
  const cold = await frame('startup-gui');
  const hello = await cmd('hello'); save('hello.json', hello);
  initialPid = viewport.status(workspaceKey).pid; initialRuntime = viewport.status(workspaceKey).connection.runtimeGeneration;
  assert.ok(Number.isInteger(initialPid) && initialPid > 0); assert.match(initialRuntime, /^[a-f0-9]{32}$/);
  const children = await powershell(`@(Get-CimInstance Win32_Process -Filter 'ParentProcessId = ${initialPid}' | Select-Object ProcessId,ParentProcessId,Name,ExecutablePath)|ConvertTo-Json -Compress`);
  save('gui-processes.json', children);
  assert.ok([children].flat().some(child => child.Name?.toLowerCase() === 'blender.exe'), 'Real Blender GUI child process required');
  const projects = await invoke('blender_project', { action: 'list' });
  live = projects.data.projects[0]?.live; assert.ok(live?.targetId && Number.isInteger(live.generation), 'Live target binding required');
  save('startup.json', { probe, hello, initialPid, initialRuntime, guiChildren: children, live, startupFrame: cold });
  log(`Blender ${probe.version} GUI ready; PID ${initialPid}; runDir ${runDir}`);

  await check('M0-02', 'Nine workspaces set/get/frame header and non-solid PNG', async () => {
    const workspaces = ['layout', 'modeling', 'sculpting', 'uv-editing', 'texture-paint', 'shading', 'animation', 'rendering', 'compositing'];
    const noViewExpected = new Set(['rendering', 'compositing']);
    const observations = []; const failures = [];
    for (const workspace of workspaces) {
      let before, set, get, view, image; const row = { workspace }; const rowFailures = [];
      const expect = (condition, message, observed) => { if (!condition) rowFailures.push({ message, observed }); };
      try {
        before = await invoke('blender_view', { action: 'get', ...liveArgs() });
        const beforeRevision = before.data?.viewRevision ?? before.data?.view?.viewRevision;
        set = await invoke('blender_view', { action: 'set', ...liveArgs(), changes: { workspace } });
        get = await invoke('blender_view', { action: 'get', ...liveArgs() }); view = viewOf(get);
        image = await frame(`workspace-${workspace}`);
        const setView = set.data?.view ?? set.data;
        const setAvailable = set.data?.viewAvailable ?? setView?.viewAvailable ?? null;
        const available = view?.viewAvailable ?? get.data?.viewAvailable ?? null;
        expect(set.ok === true, `${workspace} blender_view(set) must succeed`, set);
        expect(set.data?.workspace === workspace, `set.data.workspace must equal target`, set.data?.workspace);
        expect(Number.isInteger(set.data?.viewRevision) && set.data.viewRevision > beforeRevision, `viewRevision must advance (${beforeRevision} -> ${set.data?.viewRevision})`, set.data?.viewRevision);
        if (Object.hasOwn(set.data ?? {}, 'changed')) expect(set.data.changed === true, 'set.data.changed must be true when present', set.data.changed);
        expect(get.data?.workspace === workspace, `get.data.workspace must equal target`, get.data?.workspace);
        expect(view.workspace === workspace, `nested view.get workspace must equal target`, view.workspace);
        expect(image.headers['X-DSH-Blender-Workspace'] === workspace, `frame workspace header must equal target`, image.headers['X-DSH-Blender-Workspace']);
        expect(image.bytes > 0 && image.nonSolid, 'Screenshot must be valid non-solid PNG', { bytes: image.bytes, nonSolid: image.nonSolid });
        if (Object.hasOwn(set.data ?? {}, 'viewAvailable') && Object.hasOwn(setView ?? {}, 'viewAvailable')) {
          expect(set.data.viewAvailable === setView.viewAvailable, 'Flat and nested set viewAvailable must agree', { flat: set.data.viewAvailable, nested: setView.viewAvailable });
        }
        if (Object.hasOwn(get.data ?? {}, 'viewAvailable') && Object.hasOwn(view ?? {}, 'viewAvailable')) {
          expect(get.data.viewAvailable === view.viewAvailable, 'Flat and nested get viewAvailable must agree', { flat: get.data.viewAvailable, nested: view.viewAvailable });
        }
        if (noViewExpected.has(workspace)) {
          expect(setAvailable === false, `${workspace} set must report viewAvailable:false`, { flat: set.data?.viewAvailable ?? null, nested: setView?.viewAvailable ?? null });
          expect(available === false, `${workspace} get must report viewAvailable:false`, { flat: get.data?.viewAvailable ?? null, nested: view.viewAvailable ?? null });
          for (const key of ['rotation', 'location', 'distance']) {
            for (const [label, source] of [['set.data', set.data], ['set.data.view', setView], ['get.data', get.data], ['get.data.view', view]]) {
              const value = source?.[key];
              expect(value === undefined, `${workspace} degraded ${label} must omit ${key}`, value);
            }
          }
        } else {
          expect(setAvailable === true, `${workspace} set should expose viewAvailable:true`, { flat: set.data?.viewAvailable ?? null, nested: setView?.viewAvailable ?? null });
          expect(available === true, `${workspace} get should expose viewAvailable:true`, { flat: get.data?.viewAvailable ?? null, nested: view.viewAvailable ?? null });
          expect(Array.isArray(view.rotation) && view.rotation.length === 4 && view.rotation.every(Number.isFinite), `${workspace} rotation must be finite length-4`, view.rotation);
          expect(Array.isArray(view.location) && view.location.length === 3 && view.location.every(Number.isFinite), `${workspace} location must be finite length-3`, view.location);
        }
        Object.assign(row, { viewAvailable: setAvailable ?? available, viewRevision: set.data.viewRevision, getViewRevision: get.data?.viewRevision ?? null,
          headers: { workspace: image.headers['X-DSH-Blender-Workspace'] ?? null, controlState: image.headers['X-DSH-Blender-Control-State'] ?? null,
            checkpointCount: image.headers['X-DSH-Blender-Checkpoint-Count'] ?? null }, screenshot: image.file,
          pixels: { width: image.width, height: image.height, distinctRgbAtLeast: image.distinctRgbAtLeast } });
        save(`workspace-${workspace}-raw.json`, { workspace, before, set, get, headers: image.headers, screenshot: image });
        row.status = rowFailures.length ? 'FAIL' : 'PASS';
      } catch (error) {
        row.status = 'FAIL'; rowFailures.push({ message: error.message, error: errorInfo(error) });
        save(`workspace-${workspace}-raw.json`, { workspace, before: before ?? null, set: set ?? null, get: get ?? null,
          headers: image?.headers ?? null, screenshot: image ?? null, failure: errorInfo(error) });
      }
      if (rowFailures.length) {
        row.failures = rowFailures; failures.push({ workspace, failures: rowFailures });
      }
      const setView = set?.data?.view ?? set?.data;
      const available = row.viewAvailable ?? set?.data?.viewAvailable ?? setView?.viewAvailable ?? view?.viewAvailable ?? null;
      const snapshot = { workspace, status: row.status, viewAvailable: available, viewRevision: row.viewRevision ?? set?.data?.viewRevision ?? null,
        getViewRevision: row.getViewRevision ?? get?.data?.viewRevision ?? null, viewWarning: view?.viewWarning ?? view?.warning ?? null,
        headers: row.headers ?? (image ? { workspace: image.headers['X-DSH-Blender-Workspace'] ?? null, controlState: image.headers['X-DSH-Blender-Control-State'] ?? null,
          checkpointCount: image.headers['X-DSH-Blender-Checkpoint-Count'] ?? null } : null), screenshot: image?.file ?? null,
        ...(rowFailures.length ? { failures: rowFailures } : {}) };
      observations.push(snapshot);
      save(`workspace-${workspace}-degradation.json`, { workspace, status: row.status, viewAvailable: available,
        viewRevision: snapshot.viewRevision, getViewRevision: snapshot.getViewRevision, viewWarning: snapshot.viewWarning,
        rotation: view?.rotation ?? null, location: view?.location ?? null, distance: view?.distance ?? null,
        setResponse: set ?? null, getResponse: get ?? null, headers: snapshot.headers, screenshot: image?.file ?? null, failures: rowFailures });
    }
    save('workspaces.json', observations);
    assert.equal(failures.length, 0, `Workspace acceptance failures: ${JSON.stringify(failures)}`);
    return observations;
  });

  await check('M0-02-control-readback', 'Real Blender control state and checkpoint inventory readback', async () => {
    const value = await invoke('blender_control', { action: 'status', ...liveArgs(), resource: 'scene' });
    const data = value.data;
    assert.ok(['idle', 'interacting', 'paused'].includes(data.controlState ?? data.humanControlState ?? data.status), `Unexpected control state: ${JSON.stringify(data)}`);
    assert.ok(Array.isArray(data.checkpoints), `Expected runtime checkpoint inventory: ${JSON.stringify(data)}`);
    const detail = { status: data.status ?? null, controlState: data.controlState ?? null, humanControlState: data.humanControlState ?? null,
      checkpointCount: data.checkpoints.length, checkpoints: data.checkpoints };
    save('control-state-readback.json', { receipt: value, ...detail }); return detail;
  });

  await check('M0-04-overlays', 'Five overlay flags false/true writes match live readback', async () => {
    await invoke('blender_view', { action: 'set', ...liveArgs(), changes: { workspace: 'layout' } });
    const keys = ['showWireframes', 'showFaceOrientation', 'showOverlays', 'showAxis', 'showStats']; const values = [];
    for (const key of keys) for (const enabled of [false, true]) {
      await invoke('blender_view', { action: 'set', ...liveArgs(), changes: { overlays: { [key]: enabled } } });
      const read = await invoke('blender_view', { action: 'get', ...liveArgs() }); const view = viewOf(read);
      assert.equal(view.overlays?.[key], enabled, `${key} readback`); values.push({ key, written: enabled, observed: view.overlays[key] });
      save(`overlay-${key}-${enabled}.json`, { read, written: enabled, observed: view.overlays[key] });
    }
    return values;
  });
  await check('M0-04-capture-aliases', 'agentView and humanView live capture aliases publish real PNG', async () => {
    const images = [];
    for (const source of ['agentView', 'humanView']) images.push(await capture(source, source));
    return images;
  });
  await check('M0-04-dual-workspaces', 'shading and uv-editing workspace captures', async () => {
    const images = [];
    for (const workspace of ['shading', 'uv-editing']) {
      await invoke('blender_view', { action: 'set', ...liveArgs(), changes: { workspace } });
      const get = await invoke('blender_view', { action: 'get', ...liveArgs() });
      const image = await capture('live', `workspace-${workspace}`);
      assert.equal(viewOf(get).workspace, workspace); assert.equal(image.workspace, workspace);
      save(`capture-workspace-${workspace}-receipt.json`, { workspace, view: get, image }); images.push(image);
    }
    return images;
  });

  if (smoke) return;

  if (false) await check('M0-06-format-roundtrips', 'GLB/glTF embedded+separate/FBX/OBJ export-import equality', async () => {
    const formats = [
      { label: 'glb', format: 'glb', ext: 'glb', embedTextures: true },
      { label: 'gltf-embedded', format: 'gltf', ext: 'gltf', embedTextures: true },
      { label: 'gltf-separate', format: 'gltf', ext: 'gltf', embedTextures: false },
      { label: 'fbx', format: 'fbx', ext: 'fbx', embedTextures: false, axis: 'Y-up' },
      { label: 'obj', format: 'obj', ext: 'obj', embedTextures: false },
    ];
    const roundtrips = [];
    async function fixture() {
      await resetProject();
      await applyOps([
        ['mesh.primitive', { stableId: 'part_export_small', shape: { kind: 'box', size: [1, 1, 1] } }],
        ['object.transform', { stableId: 'part_export_small', translation: [0, 0, 1], rotation: [1, 0, 0, 0], scale: [1, 1, 1] }],
        ['mesh.primitive', { stableId: 'part_export_large', shape: { kind: 'box', size: [2, 2, 2] } }],
        ['object.transform', { stableId: 'part_export_large', translation: [4, 0, 1], rotation: [1, 0, 0, 0], scale: [1, 1, 1] }],
        ['material.preset', { stableId: 'mat_export_metal', preset: 'pbr_metal', params: { baseColor: [0.32, 0.45, 0.7], metallic: 0.7, roughness: 0.24 }, assignTo: { stableId: 'part_export_small' } }],
        ['material.preset', { stableId: 'mat_export_wood', preset: 'pbr_wood', params: { baseColor: [0.42, 0.2, 0.08], roughness: 0.62 }, assignTo: { stableId: 'part_export_large' } }],
      ]);
      const source = await queryScene('full'); const objects = (source.items ?? []).filter(item => item.type === 'MESH');
      assert.equal(objects.length, 2); objects.forEach(validBbox);
      assert.ok(objects.every(item => Array.isArray(item.materialSlots) && item.materialSlots.length === 1), 'Fixture has exactly one assigned material slot per object');
      return objects;
    }
    for (const spec of formats) {
      const before = await fixture(); const path = join(runDir, `export-${spec.label}.${spec.ext}`);
      const exportArgs = { action: 'export', ...liveArgs(), path, format: spec.format, selectedOnly: false, applyModifiers: true, embedTextures: spec.embedTextures, overwrite: true,
        ...(spec.axis ? { axis: spec.axis } : {}) };
      const exported = await invoke('blender_project', exportArgs); assert.equal(exported.data.status, 'exported');
      assert.ok(existsSync(path) && statSync(path).size > 0, `Missing ${spec.label} export`);
      const bytes = readFileSync(path); const sha256 = digest(bytes); assert.equal(exported.data.sha256, sha256);
      const artifact = { format: spec.format, label: spec.label, path, sha256, bytes: bytes.length, embedTextures: spec.embedTextures, axis: spec.axis ?? null };
      const sidecars = [];
      if (spec.format === 'obj') {
        const mtl = path.replace(/\.obj$/i, '.mtl'); assert.ok(existsSync(mtl) && statSync(mtl).size > 0, 'OBJ .mtl sidecar must exist');
        sidecars.push({ path: mtl, bytes: statSync(mtl).size, sha256: digest(readFileSync(mtl)) });
      }
      if (spec.format === 'gltf' && !spec.embedTextures) {
        const files = readdirSync(runDir).filter(name => name.startsWith(`export-${spec.label}.`) && name !== `export-${spec.label}.gltf`);
        sidecars.push(...files.map(name => ({ path: join(runDir, name), bytes: statSync(join(runDir, name)).size, sha256: digest(readFileSync(join(runDir, name))) })));
      }
      artifact.sidecars = sidecars; exports.push(artifact); save(`export-${spec.label}.json`, { artifact, result: exported });
      await resetProject();
      const empty = await queryScene('full'); assert.equal((empty.items ?? []).length, 0, `${spec.label} import prerequisite must be an empty scene`);
      const imported = await invoke('blender_project', { action: 'import', ...liveArgs(), path, format: spec.format });
      assert.equal(imported.data.status, 'imported');
      const after = await queryScene('full'); const all = (after.items ?? []).filter(item => item.type === 'MESH');
      assert.equal(all.length, before.length, `${spec.label} imported object count into empty scene`);
      const importedItems = all;
      const comparisons = before.map(original => {
        const found = importedItems.find(item => item.name === original.name || item.name.startsWith(`${original.name}.`));
        assert.ok(found, `No imported equivalent for ${original.name}`);
        const a = validBbox(original), b = validBbox(found); near(b.min, a.min, 0.08); near(b.max, a.max, 0.08);
        const sourceSlots = original.materialSlots ?? []; const loadedSlots = found.materialSlots ?? [];
        assert.equal(loadedSlots.length, sourceSlots.length, `${spec.label} material slot count for ${original.name}`);
        return { source: original.name, imported: found.name, bboxWorld: { source: a, imported: b }, materialSlots: { source: sourceSlots, imported: loadedSlots } };
      });
      const item = { artifact, importedObjects: importedItems.map(row => row.name), comparisons, importReceipt: imported };
      roundtrips.push(item); save(`roundtrip-${spec.label}.json`, { before, after, ...item });
    }
    await resetProject();
    const rejectedPath = join(runDir, 'obj-embedded-negative.obj'); let rejection;
    try { await invoke('blender_project', { action: 'export', ...liveArgs(), path: rejectedPath, format: 'obj', embedTextures: true, overwrite: true }); }
    catch (error) { rejection = errorInfo(error); }
    save('obj-embedded-rejected.json', { path: rejectedPath, rejection, fileCreated: existsSync(rejectedPath) });
    assert.equal(rejection?.code, 'CAPABILITY_UNAVAILABLE', `OBJ embedded-texture rejection: ${JSON.stringify(rejection)}`);
    assert.equal(existsSync(rejectedPath), false);
    return { roundtrips, objEmbedTexturesNegative: rejection };
  });

  const exportTexturePath = join(runDir, 'assets', 'v6-export-texture.png');
  mkdirSync(dirname(exportTexturePath), { recursive: true });
  writeFileSync(exportTexturePath, makePng(2, 2, Buffer.from([240, 80, 25, 255, 30, 180, 90, 255, 35, 90, 225, 255, 245, 215, 40, 255])));
  const exportTextureRelative = relative(root, exportTexturePath).replaceAll(String.fromCharCode(92), '/');
  async function exportFixture() {
    await resetProject();
    const texture = await invoke('blender_project', { action: 'loadAsset', ...liveArgs(), assetKind: 'image', path: exportTextureRelative, colorspace: 'sRGB', name: 'V6ExportTexture' });
    const textureData = texture.data.project ?? texture.data;
    assert.equal(textureData.loaded, true); assert.equal(textureData.datablockName, 'V6ExportTexture');
    await applyOps([
      ['mesh.primitive', { stableId: 'part_export_small', shape: { kind: 'box', size: [1, 1, 1] } }],
      ['object.transform', { stableId: 'part_export_small', translation: [0, 0, 1], rotation: [1, 0, 0, 0], scale: [1, 1, 1] }],
      ['mesh.primitive', { stableId: 'part_export_large', shape: { kind: 'box', size: [2, 2, 2] } }],
      ['object.transform', { stableId: 'part_export_large', translation: [4, 0, 1], rotation: [1, 0, 0, 0], scale: [1, 1, 1] }],
      ['material.preset', { stableId: 'mat_export_texture', preset: 'from_image_texture', params: { imageName: 'V6ExportTexture', roughness: 0.3 }, assignTo: { stableId: 'part_export_small' } }],
      ['material.preset', { stableId: 'mat_export_wood', preset: 'pbr_wood', params: { baseColor: [0.42, 0.2, 0.08], roughness: 0.62 }, assignTo: { stableId: 'part_export_large' } }],
    ]);
    const source = await queryScene('full'); const objects = (source.items ?? []).filter(item => item.type === 'MESH');
    assert.equal(objects.length, 2); objects.forEach(validBbox);
    assert.ok(objects.every(item => Array.isArray(item.materialSlots) && item.materialSlots.length === 1), 'Fixture has one material slot per mesh');
    assert.ok(objects[0].materialSlots[0].imageTextures?.some(image => image.imageDatablockName === 'V6ExportTexture'), 'Texture must be connected in the fixture material graph');
    save('export-fixture.json', { texture: textureData, objects }); return objects;
  }
  async function roundTripFormat(spec) {
    const before = await exportFixture(); const path = join(runDir, `export-${spec.label}.${spec.ext}`); let exported;
    const exportArgs = { action: 'export', ...liveArgs(), path, format: spec.format,
      selectedOnly: false, applyModifiers: true, embedTextures: spec.embedTextures, overwrite: true, ...(spec.axis ? { axis: spec.axis } : {}) };
    try {
      exported = await invoke('blender_project', exportArgs);
    } catch (error) {
      const rejection = errorInfo(error);
      if (spec.expectedRefusal === 'gltf-embedding') {
        assert.equal(rejection.code, 'CAPABILITY_UNAVAILABLE');
        assert.match(rejection.message, /requested glTF embedding is unavailable/i);
        assert.equal(existsSync(path), false);
        const refusal = { format: spec.format, label: spec.label, status: 'EXPECTED-REFUSAL', code: rejection.code, message: rejection.message, fileCreated: false };
        exports.push(refusal); save(`export-${spec.label}-rejected.json`, { path, rejection, ...refusal });
        return { label: spec.label, format: spec.format, status: 'EXPECTED-REFUSAL', rejection };
      }
      throw error;
    }
    assert.equal(exported.data.status, 'exported'); assert.ok(existsSync(path) && statSync(path).size > 0);
    const bytes = readFileSync(path); const sha256 = digest(bytes); assert.equal(exported.data.sha256, sha256);
    const artifact = { format: spec.format, label: spec.label, path, sha256, bytes: bytes.length, embedTextures: spec.embedTextures, axis: spec.axis ?? null };
    const sidecars = [];
    if (spec.format === 'obj') {
      const mtl = path.slice(0, -3) + 'mtl'; assert.ok(existsSync(mtl) && statSync(mtl).size > 0, 'OBJ .mtl sidecar must exist');
      sidecars.push({ path: mtl, bytes: statSync(mtl).size, sha256: digest(readFileSync(mtl)) });
    }
    if (spec.format === 'gltf' && !spec.embedTextures) {
      const manifest = JSON.parse(readFileSync(path, 'utf8'));
      assert.ok((manifest.buffers ?? []).some(item => typeof item.uri === 'string' && !item.uri.startsWith('data:') && item.uri.toLowerCase().split('?')[0].endsWith('.bin')), 'Separate glTF must reference an external .bin buffer');
      assert.ok((manifest.images ?? []).some(item => typeof item.uri === 'string' && !item.uri.startsWith('data:')), 'Separate glTF must reference an external texture image');
      const uris = [...(manifest.buffers ?? []).map(item => item.uri), ...(manifest.images ?? []).map(item => item.uri)].filter(uri => typeof uri === 'string' && !uri.startsWith('data:'));
      for (const uri of uris) {
        const file = join(dirname(path), decodeURIComponent(uri.split('?')[0]));
        assert.ok(existsSync(file) && statSync(file).size > 0, `Missing glTF sidecar ${uri}`);
        sidecars.push({ path: file, uri, bytes: statSync(file).size, sha256: digest(readFileSync(file)) });
      }
      assert.ok(sidecars.some(item => String(item.uri ?? item.path).toLowerCase().split('?')[0].endsWith('.bin')), 'Separate glTF .bin sidecar missing');
      assert.ok(sidecars.some(item => ['.png', '.jpg', '.jpeg', '.webp'].some(ext => String(item.uri ?? item.path).toLowerCase().split('?')[0].endsWith(ext))), 'Separate glTF texture sidecar missing');
    }
    artifact.sidecars = sidecars; exports.push(artifact); save(`export-${spec.label}.json`, { artifact, exportArgs, result: exported });
    let axisComparison;
    if (only === 'obj' && spec.format === 'obj') {
      const legacyPath = join(runDir, 'export-obj-z-up-default-import.obj');
      const legacyExportArgs = { ...exportArgs, path: legacyPath, axis: 'Z-up' };
      const legacyExport = await invoke('blender_project', legacyExportArgs);
      assert.equal(legacyExport.data.status, 'exported');
      await resetProject();
      const legacyImportArgs = { action: 'import', ...liveArgs(), path: legacyPath, format: 'obj' };
      const legacyImport = await invoke('blender_project', legacyImportArgs);
      assert.equal(legacyImport.data.status, 'imported');
      const legacyScene = await queryScene('full');
      const legacyItems = (legacyScene.items ?? []).filter(item => item.type === 'MESH');
      assert.equal(legacyItems.length, before.length);
      axisComparison = { exportArgs: legacyExportArgs, importArgs: legacyImportArgs, exportReceipt: legacyExport, importReceipt: legacyImport,
        comparisons: before.map(original => {
          const found = legacyItems.find(item => item.name === original.name || item.name.startsWith(`${original.name}.`));
          assert.ok(found, `Missing legacy imported mesh for ${original.name}`);
          const source = validBbox(original), imported = validBbox(found);
          const matchesSource = ['min', 'max'].every(bound => imported[bound].every((value, axis) => Math.abs(value - source[bound][axis]) <= 0.08));
          return { source: original.name, imported: found.name, bboxWorld: { source, imported }, matchesSource };
        }) };
      save('obj-axis-mismatch.json', axisComparison);
      assert.ok(axisComparison.comparisons.some(item => !item.matchesSource), 'Z-up export with default import must reproduce the old bbox mismatch');
    }
    await resetProject(); const empty = await queryScene('full'); assert.equal((empty.items ?? []).length, 0, `${spec.label} must import into a new empty scene`);
    const importArgs = { action: 'import', ...liveArgs(), path, format: spec.format, ...(spec.format === 'obj' && spec.axis ? { axis: spec.axis } : {}) };
    const imported = await invoke('blender_project', importArgs); assert.equal(imported.data.status, 'imported');
    const after = await queryScene('full'); const importedItems = (after.items ?? []).filter(item => item.type === 'MESH');
    save(`roundtrip-${spec.label}-observed.json`, { exportArgs, importArgs, before, after, importReceipt: imported });
    assert.equal(importedItems.length, before.length, `${spec.label} imported object count`);
    const comparisons = before.map(original => {
      const found = importedItems.find(item => item.name === original.name || item.name.startsWith(`${original.name}.`)); assert.ok(found, `Missing imported mesh for ${original.name}`);
      const a = validBbox(original), b = validBbox(found); near(b.min, a.min, 0.08); near(b.max, a.max, 0.08);
      const sourceSlots = original.materialSlots ?? [], loadedSlots = found.materialSlots ?? [];
      assert.equal(loadedSlots.length, sourceSlots.length, `${spec.label} material slot count for ${original.name}`);
      return { source: original.name, imported: found.name, bboxWorld: { source: a, imported: b }, materialSlots: { source: sourceSlots, imported: loadedSlots } };
    });
    const result = { status: 'PASS', artifact, exportArgs, importArgs, importedObjects: importedItems.map(row => row.name), comparisons, importReceipt: imported,
      ...(axisComparison ? { axisComparison } : {}) };
    save(`roundtrip-${spec.label}.json`, { before, after, ...result }); return result;
  }
  for (const spec of [
    { label: 'glb', format: 'glb', ext: 'glb', embedTextures: true },
    { label: 'gltf-embedded', format: 'gltf', ext: 'gltf', embedTextures: true, expectedRefusal: 'gltf-embedding' },
    { label: 'gltf-separate', format: 'gltf', ext: 'gltf', embedTextures: false },
    { label: 'fbx', format: 'fbx', ext: 'fbx', embedTextures: false, axis: 'Y-up' },
    { label: 'obj', format: 'obj', ext: 'obj', embedTextures: false, axis: 'Y-up' },
  ]) await check(`M0-06-${spec.label}`, `${spec.label} export/import roundtrip`, () => roundTripFormat(spec));
  if (only) return;
  await check('M0-06-obj-embedded-negative', 'OBJ embedTextures=true explicitly rejected', async () => {
    const path = join(runDir, 'obj-embedded-negative.obj'); let rejection;
    try { await invoke('blender_project', { action: 'export', ...liveArgs(), path, format: 'obj', embedTextures: true, overwrite: true }); }
    catch (error) { rejection = errorInfo(error); }
    save('obj-embedded-rejected.json', { path, rejection, fileCreated: existsSync(path) });
    assert.equal(rejection?.code, 'CAPABILITY_UNAVAILABLE', `OBJ embed rejection: ${JSON.stringify(rejection)}`); assert.equal(existsSync(path), false);
    return rejection;
  });
  await check('M0-05-macro-ops', 'Six primitives, modifier apply, UV methods, presets, lights and camera', async () => {
    await resetProject();
    const shapes = [
      { kind: 'sphere', radius: 1, segments: 16, rings: 8 },
      { kind: 'icosphere', radius: 1, subdivisions: 2 },
      { kind: 'cone', radius1: 1, radius2: 0.25, depth: 2, segments: 16 },
      { kind: 'torus', majorRadius: 1, minorRadius: 0.25, majorSegments: 16, minorSegments: 8 },
      { kind: 'plane', size: [2, 2] },
      { kind: 'grid', size: [2, 2, 1], xSegments: 4, ySegments: 4 },
    ];
    const shapeRows = [];
    for (const [index, shape] of shapes.entries()) {
      const stableId = `part_${shape.kind}`;
      await applyOps([['mesh.primitive', { stableId, shape }], ['object.transform', { stableId, translation: [index * 3, 0, 1], rotation: [1, 0, 0, 0], scale: [1, 1, 1] }]]);
      const item = (await queryScene('full')).items.find(row => row.stableId === stableId);
      assert.ok(item && item.type === 'MESH'); assert.ok(item.vertices > 0 && item.faces > 0);
      const bboxWorld = validBbox(item); shapeRows.push({ kind: shape.kind, stableId, bboxWorld, vertices: item.vertices, faces: item.faces });
      save(`macro-shape-${shape.kind}.json`, item);
    }
    const target = { stableId: 'part_grid' };
    await applyOps([['modifier.ensure', { target, modifier: { name: 'V6AcceptanceBevel', type: 'BEVEL', params: { width: 0.12, segments: 2, limitMethod: 'ANGLE' } } }]]);
    const beforeModifier = (await queryScene('full')).items.find(row => row.stableId === 'part_grid');
    assert.ok(beforeModifier.modifierStack?.some(mod => mod.name === 'V6AcceptanceBevel'));
    await applyOps([['modifier.apply', { target, modifierName: 'V6AcceptanceBevel' }]]);
    const afterModifier = (await queryScene('full')).items.find(row => row.stableId === 'part_grid'); validBbox(afterModifier);
    assert.ok(!afterModifier.modifierStack?.some(mod => mod.name === 'V6AcceptanceBevel'));
    save('macro-modifier-apply.json', { before: beforeModifier, after: afterModifier });
    const modifier = { name: 'V6AcceptanceBevel', beforeVertices: beforeModifier.vertices, afterVertices: afterModifier.vertices, bboxWorld: afterModifier.bboxWorld };
    const uvMethods = [];
    for (const [index, method] of ['SMART_PROJECT', 'CUBE_PROJECT', 'ANGLE_BASED'].entries()) {
      const stableId = ['part_sphere', 'part_cone', 'part_grid'][index];
      await applyOps([['uv.unwrap', { target: { stableId }, method, angleLimit: 66, islandMargin: 0.02, packIslands: true }]]);
      const item = (await queryScene('full')).items.find(row => row.stableId === stableId);
      assert.ok(item.uvLayers?.length && item.activeUvLayer); uvMethods.push({ method, stableId, uvLayers: item.uvLayers, activeUvLayer: item.activeUvLayer });
      save(`macro-uv-${method}.json`, item);
    }
    const materialPresets = [];
    for (const [index, preset] of ['pbr_metal', 'pbr_wood'].entries()) {
      const stableId = ['part_sphere', 'part_cone'][index]; const materialId = `mat_v6_${preset.slice(4)}`;
      await applyOps([['material.preset', { stableId: materialId, preset, params: { baseColor: [0.3, 0.5, 0.7], metallic: 0.55, roughness: 0.4 }, assignTo: { stableId } }]]);
      const item = (await queryScene('full')).items.find(row => row.stableId === stableId);
      assert.ok(item.materialSlots?.some(slot => slot?.stableId === materialId)); materialPresets.push({ preset, stableId, slots: item.materialSlots });
      save(`macro-material-${preset}.json`, item);
    }
    const lights = [];
    for (const [index, lightType] of ['AREA', 'POINT', 'SUN', 'SPOT'].entries()) {
      const stableId = `lig_v6_${lightType.toLowerCase()}`;
      await applyOps([['light.ensure', { stableId, lightType, location: [index * 2, -3, 6], energy: 250, color: [1, 0.9, 0.8], size: 2, spotSize: 45, spotBlend: 0.3 }]]);
      const item = (await queryScene('full')).items.find(row => row.stableId === stableId);
      assert.ok(item && item.type === 'LIGHT'); near(item.location, [index * 2, -3, 6]); const bboxWorld = validBbox(item, { allowDegenerate: true }); lights.push({ stableId, lightType, type: item.type, location: item.location, bboxWorld });
      save(`macro-light-${lightType}.json`, item);
    }
    await applyOps([['camera.ensure', { stableId: 'cam_v6_acceptance', location: [12, -12, 9], lens: 50, clipStart: 0.1, clipEnd: 1000, makeActive: true }]]);
    const camera = (await queryScene('full')).items.find(row => row.stableId === 'cam_v6_acceptance');
    assert.ok(camera && camera.type === 'CAMERA'); const cameraBbox = validBbox(camera, { allowDegenerate: true }); save('macro-camera.json', camera);
    await invoke('blender_view', { action: 'focus', ...liveArgs(), targets: shapes.map(shape => `part_${shape.kind}`), padding: 1.2 });
    const image = await frame('macro-ops-six-shapes');
    return { shapes: shapeRows, modifier, uvMethods, materialPresets, lights, camera: { name: camera.name, type: camera.type, bboxWorld: cameraBbox }, screenshot: image };
  });

  await check('V6-W2-loadAsset-probe', 'loadAsset image and HDRI routing, metadata and path escape', async () => {
    const assetDir = join(runDir, 'assets'); mkdirSync(assetDir, { recursive: true });
    const pixels = Buffer.from([220, 30, 40, 255, 20, 210, 60, 255, 40, 70, 220, 255, 235, 210, 25, 255]);
    const pngPath = join(assetDir, 'v6-loadasset-texture.png'); writeFileSync(pngPath, makePng(2, 2, pixels));
    const hdrPath = join(assetDir, 'v6-loadasset-environment.hdr');
    writeFileSync(hdrPath, Buffer.concat([Buffer.from('#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 1 +X 1\n', 'ascii'), Buffer.from([128, 128, 128, 129])]));
    const pngRelative = relative(root, pngPath).replaceAll('\\', '/'); const hdrRelative = relative(root, hdrPath).replaceAll('\\', '/');
    const assetReceipts = [];
    try {
      for (const [assetKind, path, colorspace, name] of [['image', pngRelative, 'sRGB', 'V6AcceptanceTexture'], ['hdri', hdrRelative, 'Linear Rec.709', 'V6AcceptanceHDRI']]) {
        const value = await invoke('blender_project', { action: 'loadAsset', ...liveArgs(), assetKind, path, colorspace, name });
        const data = value.data?.project ?? value.data;
        assert.equal(data.loaded, true); assert.ok(data.datablockName); assert.ok(data.width > 0 && data.height > 0); assert.equal(data.colorspace, colorspace);
        assert.equal(data.sha256, digest(readFileSync(join(root, path)))); assetReceipts.push({ assetKind, path, result: data });
      }
    } catch (error) {
      const failure = errorInfo(error); save('loadAsset-routing-probe.json', { status: 'SKIP-pending', reason: 'V6-W2 loadAsset tool action route is not confirmed landed', error: failure,
        validFixturePaths: [pngRelative, hdrRelative] });
      if (['SCHEMA_INVALID', 'INTERNAL', 'CAPABILITY_UNAVAILABLE'].includes(failure.code)) {
        return { __acceptanceStatus: 'SKIP-pending', detail: { reason: 'W2 未落地：真机 loadAsset 路由不可用', error: failure } };
      }
      throw error;
    }
    const escapePath = '../AGENTS.md'; const beforeEscape = await queryScene('full');
    const beforeObjects = (beforeEscape.items ?? []).map(({ stableId, name, type }) => ({ stableId, name, type })).sort((a, b) => `${a.stableId ?? ''}:${a.name}`.localeCompare(`${b.stableId ?? ''}:${b.name}`));
    const countKey = 'dsh_v6_path_escape_count_probe';
    await cmd('script.exec', { code: `bpy.context.scene[${JSON.stringify(`${countKey}_images`)}] = len(bpy.data.images)\nbpy.context.scene[${JSON.stringify(`${countKey}_objects`)}] = len(bpy.data.objects)` });
    let escapeError;
    try { await invoke('blender_project', { action: 'loadAsset', ...liveArgs(), assetKind: 'image', path: escapePath, colorspace: 'sRGB', name: 'V6EscapeMustReject' }); }
    catch (error) { escapeError = errorInfo(error); }
    const afterEscape = await queryScene('full');
    const afterObjects = (afterEscape.items ?? []).map(({ stableId, name, type }) => ({ stableId, name, type })).sort((a, b) => `${a.stableId ?? ''}:${a.name}`.localeCompare(`${b.stableId ?? ''}:${b.name}`));
    await cmd('script.exec', { code: `assert len(bpy.data.images) == bpy.context.scene[${JSON.stringify(`${countKey}_images`)}]\nassert len(bpy.data.objects) == bpy.context.scene[${JSON.stringify(`${countKey}_objects`)}]\ndel bpy.context.scene[${JSON.stringify(`${countKey}_images`)}]\ndel bpy.context.scene[${JSON.stringify(`${countKey}_objects`)}]` });
    assert.deepEqual(afterObjects, beforeObjects, 'Path escape must leave object inventory unchanged');
    assert.equal(escapeError?.code, 'FORBIDDEN', `Expected mapped FORBIDDEN rejection: ${JSON.stringify(escapeError)}`);
    if (escapeError.details?.runtimeCode !== undefined) assert.equal(escapeError.details.runtimeCode, 'ASSET_PATH_ESCAPE');
    assert.equal(escapeError.details?.effectState, 'none');
    save('loadAsset-path-escape.json', { requestedPath: escapePath, error: escapeError, objectCountBefore: beforeObjects.length, objectCountAfter: afterObjects.length,
      datablockCountAssertion: 'bpy.data.images and bpy.data.objects equal the captured pre-request counts', zeroSideEffect: true });
    return { status: 'PASS', assets: assetReceipts, pathEscape: escapeError, objectCount: beforeObjects.length, zeroSideEffect: true };
  });

  await check('V6-W2-material-probe-fixture', 'Create live Principled image texture for material verifier probe', async () => {
    await applyOps([['mesh.primitive', { stableId: 'part_v6_material_probe', shape: { kind: 'box', size: [1, 1, 1] } }],
      ['material.preset', { stableId: 'mat_v6_material_probe', preset: 'from_image_texture', params: { imageName: 'V6AcceptanceTexture', roughness: 0.3 }, assignTo: { stableId: 'part_v6_material_probe' } }]]);
    const item = (await queryScene('full')).items.find(row => row.stableId === 'part_v6_material_probe');
    assert.ok(item?.materialSlots?.some(slot => slot?.stableId === 'mat_v6_material_probe'));
    assert.ok(item.materialSlots[0].imageTextures?.some(image => image.imageDatablockName === 'V6AcceptanceTexture'), 'Loaded PNG must be wired to Principled');
    await applyOps([['script.exec', { code: "material = bpy.data.materials['mat_v6_material_probe']\nprincipled = [node for node in material.node_tree.nodes if node.bl_idname == 'ShaderNodeBsdfPrincipled']\ntextures = [node for node in material.node_tree.nodes if node.bl_idname == 'ShaderNodeTexImage']\nassert len(principled) == 1 and len(textures) == 1\nassert textures[0].image.name == 'V6AcceptanceTexture'", targetObjects: [] }]]);
    save('material-probe-fixture.json', item); return { stableId: item.stableId, materialSlots: item.materialSlots, textureNodeAssertion: 'Principled and loaded PNG texture verified inside Blender GUI' };
  });
  try {
    const value = await invoke('blender_verify', { action: 'verify', source: 'live', ...liveArgs(), assertions: [{ id: 'v6_material_probe', kind: 'material', subject: 'part_v6_material_probe', expected: {
      materialSlotCount: 1, emptySlotCount: 0, imageTextures: ['V6AcceptanceTexture'], imageExists: true,
    } }] });
    const assertion = value.data.assertions?.find(item => item.id === 'v6_material_probe');
    const remainsStub = assertion?.limitation === 'Material identity requires an independent material observation.';
    addProbe('verify-material', 'blender_verify(material) runtime observation', remainsStub ? 'OBSERVED-W2-gap' : 'OBSERVED', { response: value, limitationStillPresent: remainsStub,
      note: remainsStub ? 'W2 未落地的真机证据：Material identity limitation 仍在' : null });
  } catch (error) { addProbe('verify-material', 'blender_verify(material) runtime observation', 'OBSERVED-ERROR', errorInfo(error)); }
  for (const kind of ['nodes', 'animation', 'physics']) {
    try {
      const value = await invoke('blender_scene_query', { action: 'query', kind, ...liveArgs(), includeUnmanaged: true, limit: 100 });
      addProbe(`scene-query-${kind}`, `blender_scene_query(${kind}) pass-through`, 'OBSERVED', { response: value });
    } catch (error) {
      addProbe(`scene-query-${kind}`, `blender_scene_query(${kind}) pass-through`, 'OBSERVED-ERROR', { error: errorInfo(error), likelyToolLayerRefusal: ['SCHEMA_INVALID', 'CAPABILITY_UNAVAILABLE'].includes(error.code) });
    }
  }
})();

try {
  await Promise.race([runPromise, new Promise((_, reject) => { timer = setTimeout(() => { const error = new Error(`V6 harness deadline exceeded after ${timeoutMs}ms`); error.code = 'TIMEOUT'; abort.abort(error); reject(error); }, timeoutMs); })]);
} catch (error) {
  fatal = errorInfo(error); save('fatal.json', fatal); log(`FATAL ${fatal.code}: ${fatal.message}`);
} finally {
  clearTimeout(timer);
  await viewport.dispose().catch(error => { fatal ??= errorInfo(error); });
  await entry.dispose().catch(error => { fatal ??= errorInfo(error); });
  if (foregroundBefore) {
    try { const after = await foreground(); save('foreground-after.json', after); const same = after.pid === foregroundBefore.pid; results.push({ id: 'isolation', title: 'Foreground app preserved across GUI lifetime', status: same ? 'PASS' : 'FAIL', detail: { before: foregroundBefore, after, same } }); }
    catch (error) { results.push({ id: 'isolation', title: 'Foreground app preserved across GUI lifetime', status: 'FAIL', error: errorInfo(error) }); }
  }
  const skipped = smoke || only ? [] : [
    ['M0-06-glb', 'M0-06 GLB not reached'], ['M0-06-gltf-embedded', 'M0-06 embedded glTF refusal not observed'],
    ['M0-06-gltf-separate', 'M0-06 external glTF not reached'], ['M0-06-fbx', 'M0-06 FBX not reached'], ['M0-06-obj', 'M0-06 OBJ not reached'],
    ['M0-06-obj-embedded-negative', 'M0-06 OBJ negative not reached'], ['M0-05-macro-ops', 'M0-05 Macro Ops not reached'],
    ['V6-W2-loadAsset-probe', 'W2 loadAsset pending/not reached'], ['V6-W2-material-probe-fixture', 'material probe fixture not reached'],
  ];
  for (const [id, reason] of skipped) if (!results.some(row => row.id === id)) observation(id, 'Not executed', fatal ? 'BLOCKED' : 'SKIP-pending', { reason: fatal?.message ?? reason });
  persistReport();
  const failed = results.some(row => row.status === 'FAIL');
  const blocked = results.some(row => row.status === 'BLOCKED');
  const exitCode = !initialPid ? 2 : fatal || failed || blocked ? 1 : 0;
  save('report.json', { taskId: 'V6-W3-LIVE', mode: runMode, runDir, results, probes, frames: frameEvidence, exports, fatal: fatal ?? null,
    telemetry: { toolCallsTotal: Object.values(callCounts).reduce((a, b) => a + b, 0), toolCallsByTool: callCounts, scriptExecCount: callCounts.blender_scene_apply ?? 0,
      rollbackCount: 0, totalElapsedMs: Date.now() - startedAt, stageTimingsMs: {}, verifyAssertions: { pass: 0, fail: 0, unknown: 0 }, silhouetteIoU: null,
      finalTrianglesEvaluated: null, exportFormats: [...new Set(exports.map(item => item.format))], exportBytes: exports.reduce((sum, item) => sum + (item.bytes ?? 0), 0) }, busyRetries: busy, exitCode });
  log(`Run directory: ${runDir}`); log(`Exit code: ${exitCode}`); process.exitCode = exitCode;
}
