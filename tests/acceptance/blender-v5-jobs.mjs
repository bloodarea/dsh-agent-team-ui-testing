import nodeTest, { mock } from 'node:test';
import { spawn } from 'node:child_process';
import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import { PassThrough, Writable } from 'node:stream';
import { createHash } from 'node:crypto';
import { mkdtemp, readFile, realpath, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderCoordinator } from '../../targets/three-d/environment.js';
import { createBlenderTools, createBlenderJobStore } from '../../targets/three-d/tools.js';
import { ArtifactStore, encodeRgbaPng } from '../../targets/three-d/spec/index.js';
import { validateToolInput, validateToolOutput } from '../../tools/blender/schema.js';

// Default: fixture only. Optional GUI smoke: node tests/acceptance/blender-v5-jobs.mjs --live
const liveMode = process.argv.includes('--live');
const test = (...args) => liveMode ? undefined : nodeTest(...args);
// Exercise the real Node transport against fixture streams; no Blender or Xvfb is spawned.
const source = await readFile(new URL('../../targets/three-d/runtime.js', import.meta.url), 'utf8');
const ops = name => [...source.match(new RegExp(`const ${name} = new Set\\(\\[([\\s\\S]*?)\\]\\);`, 'u'))[1].matchAll(/'([^']+)'/gu)].map(match => match[1]);
const supportedOps = [...new Set([...ops('COMMAND_OPS'), ...ops('SCENE_OPS')])];
const png = encodeRgbaPng(2, 1, Uint8Array.from([30, 40, 50, 255, 60, 70, 80, 255]));
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const deferred = () => { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; };
let nextPid = 5000;

async function fixture(t, { hold = false, workMs = 10, failWork = false, commandTimeoutMs = 1000 } = {}) {
  const root = await realpath(await mkdtemp(join(tmpdir(), 'blender-v5-jobs-')));
  const context = { workspaceKey: `workspace:jobs:${nextPid}`, owner: 'session_jobs', workspaceRoot: root };
  const gate = deferred(); const entered = deferred(); const completed = deferred();
  if (!hold) gate.resolve();
  const kill = mock.fn(); const requests = []; const dispatched = []; const registrations = new Map();
  const base = createBlenderJobStore();
  const jobStore = { ...base, register(request) { const job = base.register(request); registrations.set(job.jobId, job); return job; } };
  const spawnProcess = (_executable, args) => {
    const child = new EventEmitter();
    child.pid = ++nextPid; child.exitCode = null; child.signalCode = null;
    child.stdout = new PassThrough(); child.stderr = new PassThrough();
    child.close = () => {
      if (child.exitCode !== null) return;
      child.exitCode = 0; child.stdout.end(); child.stderr.end(); child.emit('close', 0, null);
    };
    child.kill = () => { kill(); child.close(); return true; };
    child.stdin = new Writable({ write(chunk, _encoding, callback) {
      if (args.includes('-displayfd')) { callback(); return; }
      let request;
      try { request = JSON.parse(String(chunk).trim()); } catch { callback(); return; }
      const respond = async () => {
        let result = { version: '5.3.0', supportedOps };
        if (['render.still', 'asset.io'].includes(request.op)) {
          dispatched.push(request); entered.resolve(request);
          await gate.promise;
          await delay(workMs);
          if (request.op === 'render.still') {
            const filepath = join(root, `render-${request.id}.png`);
            await writeFile(filepath, png);
            result = { filepath, width: request.payload.size[0], height: request.payload.size[1], engine: request.payload.engine, samples: request.payload.samples };
          } else {
            await writeFile(request.payload.path, 'fixture exported mesh');
            result = { exported: true, path: request.payload.path, format: request.payload.format, sha256: 'f'.repeat(64) };
          }
        }
        const reply = { channel: 'command-reply', id: request.id, targetId: request.targetId,
          generation: request.generation, runtimeGeneration: request.runtimeGeneration,
          ok: !(failWork && request.op !== 'hello'), result,
          ...(failWork && request.op !== 'hello' ? { error: { code: 'BLENDER_COMMAND_FAILED', message: 'fixture failure' } } : {}) };
        if (child.exitCode === null) child.stdout.write('DSH_VIEWPORT command ' + JSON.stringify(reply) + '\n');
        if (request.op !== 'hello') completed.resolve();
      };
      void respond().catch(error => completed.resolve(error));
      callback();
    } });
    setImmediate(() => child.stdout.write(args.includes('-displayfd') ? '99\n' : 'DSH_VIEWPORT 5.3.0\n'));
    return child;
  };
  const pool = createBlenderViewport({ platform: 'linux', blenderExecutable: process.execPath, xvfbExecutable: process.execPath,
    execFile: (_path, _args, _options, callback) => setImmediate(() => callback(null, 'Blender 5.3.0', '')),
    spawnProcess, commandTimeoutMs });
  t.after(async () => { gate.resolve(); await pool.dispose(); await rm(root, { recursive: true, force: true }); });
  await pool.command({ id: 'hello', targetId: 'target_fixture', generation: 1, op: 'hello', payload: {} }, undefined, context.workspaceKey);
  const viewport = { status: key => pool.status(key), probe: () => pool.probe(), command(request, signal, ...rest) {
    if (['render.still', 'asset.io'].includes(request.op)) {
      assert.ok(registrations.size > 0, 'job must be registered before command dispatch');
      assert.equal(signal, undefined, 'background job must not inherit the request abort signal');
    }
    requests.push(structuredClone(request));
    return pool.command(request, signal, ...rest);
  } };
  const artifacts = new Map();
  const artifactStore = { async put({ bytes, authorizeStore, ...binding }) {
    assert.equal(await authorizeStore(binding), true);
    const artifactId = `art_jobs_${artifacts.size + 1}`; const data = Buffer.from(bytes);
    artifacts.set(artifactId, data); return { artifactId, sha256: digest(data) };
  } };
  const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
  const record = coordinator.record(context); const live = { targetId: record.targetId, generation: record.generation };
  const tools = new Map(createBlenderTools({ getViewport: () => viewport, coordinator, jobStore, artifactStore,
    resolveContext: async exec => exec?.context ?? context }).map(tool => [tool.name, tool]));
  const invoke = async (name, args, exec = {}) => {
    const result = await tools.get(name).execute(args, exec);
    assert.deepEqual(validateToolOutput(name, result), { valid: true, errors: [] }); return result;
  };
  const status = jobId => invoke('blender_job', { action: 'status', jobId }).then(value => value.data);
  const terminal = async (jobId, budget = 3000) => {
    const start = Date.now();
    while (Date.now() - start < budget) {
      const value = await status(jobId);
      if (!['queued', 'running'].includes(value.state)) return value;
      await delay(5);
    }
    assert.fail(`job ${jobId} did not reach a terminal state within ${budget}ms`);
  };
  return { root, context, live, record, coordinator, invoke, status, terminal, requests, dispatched, registrations,
    artifacts, gate, entered, completed, kill, pool,
    render: options => invoke('blender_capture', { action: 'capture', ...live, source: 'render', engine: 'CYCLES', samples: 12, size: { width: 2, height: 1 }, ...options }),
    export: options => invoke('blender_project', { action: 'export', ...live, path: 'fixture.glb', format: 'glb', ...options }) };
}

test('async render returns queued job before dispatch; running progress and terminal artifact are queryable', async t => {
  const f = await fixture(t, { hold: true });
  const receipt = await f.render({ async: true });
  assert.deepEqual(Object.keys(receipt.data).sort(), ['jobId', 'source', 'status']);
  assert.equal(receipt.data.status, 'queued'); assert.equal(receipt.data.source, 'render');
  assert.equal(f.dispatched.length, 0, 'async receipt precedes the Blender command');
  assert.equal((await f.status(receipt.data.jobId)).status, 'queued');
  await f.entered.promise;
  assert.equal((await f.status(receipt.data.jobId)).status, 'running');
  assert.equal((await f.status(receipt.data.jobId)).progress, 0);
  await assert.rejects(f.invoke('blender_job', { action: 'result', jobId: receipt.data.jobId }), { code: 'BUSY' });
  f.gate.resolve();
  const terminal = await f.terminal(receipt.data.jobId);
  assert.equal(terminal.status, 'complete'); assert.equal(terminal.progress, 1);
  const result = await f.invoke('blender_job', { action: 'result', jobId: receipt.data.jobId });
  assert.deepEqual(result.data.result, { artifactId: 'art_jobs_1', sha256: digest(png), mediaType: 'image/png',
    width: 2, height: 1, capturedAt: result.data.result.capturedAt, source: 'render', engine: 'CYCLES', samples: 12 });
  assert.deepEqual(f.artifacts.get(result.data.result.artifactId), png);
  assert.equal(f.dispatched.length, 1);
});

test('async export registers before dispatch and returns independently verified path, sha256, format and bytes', async t => {
  const f = await fixture(t, { hold: true });
  const receipt = await f.export({ async: true });
  assert.equal(receipt.data.status, 'queued'); assert.ok(receipt.data.jobId);
  assert.equal(f.dispatched.length, 0);
  await f.entered.promise; f.gate.resolve();
  assert.equal((await f.terminal(receipt.data.jobId)).status, 'complete');
  const { data } = await f.invoke('blender_job', { action: 'result', jobId: receipt.data.jobId });
  assert.deepEqual(data.result, { path: join(f.root, 'fixture.glb'), sha256: digest('fixture exported mesh'), format: 'glb', bytes: Buffer.byteLength('fixture exported mesh') });
  assert.equal(data.effectState, 'committed');
  assert.equal(f.record.busy, false);
});

test('queued cancellation prevents dispatch and child.kill is never called', async t => {
  const f = await fixture(t);
  const receipt = await f.render({ async: true });
  const { data } = await f.invoke('blender_job', { action: 'cancel', jobId: receipt.data.jobId });
  assert.equal(data.status, 'cancelled'); assert.equal(data.effectState, 'none');
  await delay(20);
  assert.equal(f.dispatched.length, 0);
  assert.equal(f.kill.mock.callCount(), 0, 'cancel must never kill the shared Blender child');
  t.diagnostic('PASS cancel queued: child.kill calls=0; dispatched=0; effectState=none');
});

for (const operation of ['render', 'export']) test(`running ${operation} cancellation stays cancelled after late completion and child.kill calls=0`, async t => {
  const f = await fixture(t, { hold: true });
  const receipt = await f[operation]({ async: true }); const pid = f.pool.status(f.context.workspaceKey).pid;
  await f.entered.promise;
  const cancelled = await f.invoke('blender_job', { action: 'cancel', jobId: receipt.data.jobId });
  assert.equal(cancelled.data.status, 'cancelled'); assert.equal(cancelled.data.effectState, 'unknown');
  assert.equal(cancelled.effectState, 'unknown');
  assert.equal(f.kill.mock.callCount(), 0, 'cancel must never kill the shared Blender child');
  if (operation === 'export') assert.equal(f.record.busy, true, 'cancel must not release a submitted write lock');
  f.gate.resolve(); await f.completed.promise;
  for (let attempt = 0; attempt < 100 && (f.pool.status(f.context.workspaceKey).busy || operation === 'export' && f.record.busy); attempt++) await delay(5);
  await delay(10);
  const result = await f.invoke('blender_job', { action: 'result', jobId: receipt.data.jobId });
  assert.equal(result.data.status, 'cancelled'); assert.equal(result.data.effectState, 'unknown');
  assert.equal(result.data.result, undefined, 'late receipts cannot turn cancelled work into successful work');
  assert.equal(f.pool.status(f.context.workspaceKey).pid, pid); assert.equal(f.kill.mock.callCount(), 0);
  t.diagnostic(`PASS cancel running ${operation}: child.kill calls=0; shared pid unchanged; late state=cancelled; effectState=unknown`);
});

for (const operation of ['render', 'export']) test(`${operation} exceeding actual synchronous budget hands off the same command without replay`, async t => {
  const f = await fixture(t, { workMs: 250, commandTimeoutMs: 40 });
  const started = Date.now(); const receipt = await f[operation]({ timeoutMs: 100 });
  const elapsed = Date.now() - started;
  assert.equal(receipt.data.status, 'queued'); assert.ok(receipt.data.jobId);
  assert.ok(elapsed >= 90 && elapsed < 240, `sync handoff elapsed=${elapsed}ms`);
  assert.equal((await f.status(receipt.data.jobId)).status, 'running');
  assert.equal((await f.terminal(receipt.data.jobId)).status, 'complete');
  assert.equal(f.dispatched.length, 1); assert.equal(f.requests.at(-1).deadlineMs, 3600000);
  t.diagnostic(`PASS automatic ${operation} handoff: syncBudget=100ms; fixtureWork=250ms; elapsed=${elapsed}ms; dispatches=1`);
});

test('timeout budget above 30s queues before dispatch and passes its bounded transport deadline', async t => {
  const f = await fixture(t, { hold: true, commandTimeoutMs: 40 });
  const receipt = await f.render({ timeoutMs: 60000 });
  assert.equal(receipt.data.status, 'queued'); assert.equal(f.dispatched.length, 0);
  await f.entered.promise;
  assert.equal(f.requests.at(-1).deadlineMs, 60000);
  f.gate.resolve(); assert.equal((await f.terminal(receipt.data.jobId)).status, 'complete');
});

test('a 31-second render completes through the real transport with a 60-second job deadline', { timeout: 45000 }, async t => {
  const f = await fixture(t, { workMs: 31000, commandTimeoutMs: 40 });
  const started = Date.now(); const receipt = await f.render({ async: true, timeoutMs: 60000 });
  const result = await f.terminal(receipt.data.jobId, 40000);
  assert.equal(result.status, 'complete'); assert.ok(result.result.artifactId);
  const elapsed = Date.now() - started; assert.ok(elapsed >= 30000);
  assert.equal(f.requests.at(-1).deadlineMs, 60000); assert.equal(f.dispatched.length, 1);
  t.diagnostic(`PASS long job: actualElapsed=${elapsed}ms (>30000ms); deadlineMs=60000; status=complete; artifactId=${result.result.artifactId}`);
});

test('background failure is terminal, queryable, effect-aware and does not kill the shared process', async t => {
  const f = await fixture(t, { failWork: true });
  const receipt = await f.render({ async: true }); const result = await f.terminal(receipt.data.jobId);
  assert.equal(result.status, 'failed'); assert.equal(result.effectState, 'unknown');
  assert.equal((await f.invoke('blender_job', { action: 'result', jobId: receipt.data.jobId })).data.error.code, 'SEMANTIC_INVALID');
  assert.equal(f.kill.mock.callCount(), 0);
});

test('owner scope, forged grants and async render idempotency remain enforced', async t => {
  const f = await fixture(t, { hold: true });
  const receipt = await f.render({ async: true, idemKey: 'render_once' });
  assert.deepEqual((await f.render({ async: true, idemKey: 'render_once' })).data, receipt.data);
  await assert.rejects(f.invoke('blender_job', { action: 'status', jobId: receipt.data.jobId }, { context: { ...f.context, owner: 'foreign' } }), { code: 'TARGET_GONE' });
  await assert.rejects(f.invoke('blender_job', { action: 'cancel', jobId: receipt.data.jobId, grantId: 'forged' }), { code: 'GRANT_INVALID' });
  await assert.rejects(f.render({ async: true, idemKey: 'render_once', samples: 15 }), { code: 'IDEMPOTENCY_CONFLICT' });
  await f.entered.promise; f.gate.resolve(); await f.terminal(receipt.data.jobId);
  assert.equal(f.dispatched.length, 1);
});

test('deadline contract accepts 3600000, rejects excessive/invalid budgets and truly unknown request keys', async t => {
  const f = await fixture(t);
  for (const name of ['blender_capture', 'blender_project']) {
    const args = name === 'blender_capture' ? { action: 'capture', ...f.live, source: 'render', async: true } : { action: 'export', ...f.live, path: 'test.glb', format: 'glb', async: true };
    assert.equal(validateToolInput(name, { ...args, timeoutMs: 3600000 }).valid, true);
    assert.equal(validateToolInput(name, { ...args, timeoutMs: 3600001 }).valid, false);
  }
  const request = { id: 'limits', ...f.live, op: 'scene.query', payload: {} };
  for (const extra of [{ deadlineMs: 3600001 }, { deadlineMs: 99 }, { deadlineMs: 100.5 }, { deadlineMs: '60000' }, { unknownKey: true }]) {
    await assert.rejects(f.pool.command({ ...request, ...extra }, undefined, f.context.workspaceKey), { code: 'INVALID_ARGUMENT' });
  }
  assert.equal(f.kill.mock.callCount(), 0);
});

if (liveMode) {
  const root = await realpath(await mkdtemp(join(tmpdir(), 'blender-v5-jobs-live-')));
  const context = { workspaceKey: `jobs-live-${process.pid}`, owner: `jobs-live-${process.pid}`, workspaceRoot: root };
  const launched = [];
  const viewport = createBlenderViewport({ blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe', commandTimeoutMs: 90000,
    spawnProcess(executable, args, options) {
      assert.ok(!args.includes('--background'), 'Real GUI required');
      const child = spawn(executable, args, options); launched.push({ pid: child.pid, args }); return child;
    } });
  const artifactStore = new ArtifactStore({ rootDir: join(root, 'artifacts'), authorize: request => request.authorizeStore?.(request) ?? false });
  const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
  const tools = new Map(createBlenderTools({ getViewport: () => viewport, coordinator, artifactStore, resolveContext: async () => context }).map(tool => [tool.name, tool]));
  const invoke = (name, args) => tools.get(name).execute(args, {});
  try {
    await viewport.frame({ input: [], size: [320, 240], editors: [] }, new AbortController().signal, context.workspaceKey);
    await viewport.command({ id: 'hello', targetId: 'target_jobs_live', generation: 1, op: 'hello', payload: {} }, undefined, context.workspaceKey);
    const record = coordinator.record(context); const pid = viewport.status(context.workspaceKey).pid;
    await viewport.command({ id: 'factory', targetId: record.targetId, generation: record.generation, op: 'project.lifecycle', payload: { action: 'new', keepDefaults: true } }, undefined, context.workspaceKey);
    const receipt = await invoke('blender_capture', { action: 'capture', targetId: record.targetId, generation: record.generation, source: 'render', engine: 'EEVEE', samples: 8, resolution: { width: 320, height: 240 }, async: true, timeoutMs: 120000 });
    assert.equal(receipt.data.status, 'queued'); console.log('LIVE queued ' + JSON.stringify(receipt.data));
    let status;
    const started = Date.now();
    do {
      status = (await invoke('blender_job', { action: 'status', jobId: receipt.data.jobId })).data;
      if (!['queued', 'running'].includes(status.state)) break;
      await delay(100);
    } while (Date.now() - started < 120000);
    assert.equal(status.status, 'complete', JSON.stringify(status));
    const { data } = await invoke('blender_job', { action: 'result', jobId: receipt.data.jobId });
    const stored = await artifactStore.get({ workspaceId: context.workspaceKey, actor: context.owner, authorizeStore: () => true, artifactId: data.result.artifactId });
    assert.equal(digest(stored.bytes), data.result.sha256);
    assert.equal(stored.bytes.readUInt32BE(16), 320); assert.equal(stored.bytes.readUInt32BE(20), 240);
    assert.equal(viewport.status(context.workspaceKey).pid, pid);
    const evidence = { ...data, verifiedBytes: stored.bytes.length, elapsedMs: Date.now() - started, launcherPid: pid, launches: launched.length, artifacts: root };
    await writeFile(join(root, 'live-result.json'), JSON.stringify(evidence, null, 2));
    console.log('LIVE complete ' + JSON.stringify(evidence));
  } finally { await viewport.dispose(); }
}
