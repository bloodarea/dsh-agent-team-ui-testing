// Offline only: production coordinator/command reader with in-memory Blender stdout.
// Run: node tests/acceptance/blender-v8-busy-recovery.mjs
import test, { after } from 'node:test';
import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
import { readFileSync } from 'node:fs';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { PassThrough } from 'node:stream';
import { spawnSync } from 'node:child_process';
import { setTimeout as delay } from 'node:timers/promises';

const seam = Symbol.for('dsh.acceptance.v8-busy');
const runtimeUrl = new URL('../../targets/three-d/runtime.js', import.meta.url).href;
let nextRuntime;
globalThis[seam] = () => nextRuntime;
const hooks = registerHooks({ load(url, context, nextLoad) {
  if (url !== runtimeUrl) return nextLoad(url, context);
  let source = readFileSync(new URL(url), 'utf8');
  const marker = '  let runtime;';
  assert.equal(source.split(marker).length, 2);
  source = source.replace(marker, '  let runtime = globalThis[Symbol.for("dsh.acceptance.v8-busy")]();');
  const resultMarker = '    status,\n    command,';
  assert.equal(source.split(resultMarker).length, 2);
  source = source.replace(resultMarker, '    abortLifetimeForTest: () => lifetime.abort(),\n' + resultMarker);
  return { format: 'module', shortCircuit: true, source: source + '\nexport { createBlenderInstance };\n' };
} });
const { createBlenderCoordinator } = await import('../../targets/three-d/environment.js');
const { createBlenderInstance } = await import('../../targets/three-d/runtime.js');
const { createBlenderTools } = await import('../../targets/three-d/tools.js');
after(() => { hooks.deregister(); delete globalThis[seam]; });

const generation = 'a'.repeat(32);
const context = { workspaceKey: 'offline-busy', owner: 'session-busy' };
const getViewport = () => ({ status: () => ({ connection: { connected: true, runtimeGeneration: generation } }) });
function coordinatorFixture(t, options = {}) {
  const events = [];
  const coordinator = createBlenderCoordinator({ getViewport, writeTimeoutMs: 25, onWatchdog: event => events.push(event), ...options });
  t.after(() => coordinator.dispose());
  const record = coordinator.record(context);
  return { coordinator, record, events };
}
function requestFor(coordinator, record, resource, legacy) {
  if (!legacy) return {};
  const { challenge } = coordinator.control({ action: 'status', resource }, context, record);
  const lease = coordinator.control({ action: 'acquire', resource, grantId: challenge.grantId }, context, record);
  return { targetId: record.targetId, generation: record.generation, grantId: challenge.grantId, leaseId: lease.leaseId,
    expectControlRevision: lease.controlRevision, expectSceneRevision: record.sceneRevision, expectViewRevision: record.viewRevision, idemKey: `hung-${resource}` };
}
for (const resource of ['scene', 'view', 'project']) {
  for (const legacy of [false, true]) test(`${resource}/${legacy ? 'legacy' : 'direct'}: hung command releases, unknown effects, concurrent BUSY`, async t => {
    const { coordinator, record, events } = coordinatorFixture(t);
    const request = requestFor(coordinator, record, resource, legacy);
    const token = coordinator.begin(request, context, record, resource);
    const timer = token.timer;
    assert.equal(timer.hasRef(), false, 'watchdog must not keep Node alive');
    const command = () => new Promise(() => {});
    void command().then(value => coordinator.finish(token, value), error => coordinator.finish(token, null, error));
    assert.equal(record.busy, true);
    assert.throws(() => coordinator.begin({}, context, record, resource), { code: 'BUSY' });
    await delay(60);
    assert.equal(record.busy, false);
    assert.equal(token.error.code, 'OPERATION_TIMEOUT');
    assert.equal(token.error.details.effectState, 'unknown');
    assert.equal(token.error.details.reason, 'BUSY_WATCHDOG_RECOVERED');
    assert.equal(token.error.retryable, false);
    assert.equal(token.signal.aborted, true);
    assert.equal(token.timer, null);
    assert.equal(timer._destroyed, true, 'finish must clear the timer');
    assert.equal(events.length, 1);
    assert.equal(events[0].resource, resource);
    if (legacy) assert.throws(() => coordinator.begin(request, context, record, resource), error => error === token.error);
    const next = coordinator.begin({}, context, record, resource);
    coordinator.finish(token, { late: true });
    coordinator.finish(token, null, new Error('late rejection'));
    assert.equal(record.busy, true, 'late finish must not release a newer token');
    assert.equal(token.error.details.effectState, 'unknown', 'late success must not overwrite the ledger');
    coordinator.finish(next, { ok: true });
    assert.equal(record.busy, false);
  });
  test(`${resource}: ordinary finish/dispose clear timers; watchdog renewal protects a long command`, async t => {
    const { coordinator, record, events } = coordinatorFixture(t);
    const token = coordinator.begin({}, context, record, resource);
    const originalTimer = token.timer;
    token.renew(200);
    assert.equal(originalTimer._destroyed, true);
    assert.equal(token.timer.hasRef(), false);
    await delay(60);
    assert.equal(record.busy, true, 'configured watchdog cannot cut an explicit longer deadline short');
    assert.throws(() => coordinator.begin({}, context, record, resource), { code: 'BUSY' });
    const renewedTimer = token.timer;
    coordinator.finish(token, { ok: true });
    assert.equal(renewedTimer._destroyed, true);
    coordinator.finish(token, { ignored: true });
    const second = coordinator.begin({}, context, record, resource);
    const secondTimer = second.timer;
    coordinator.dispose();
    assert.equal(secondTimer._destroyed, true);
    assert.equal(events.length, 0);
  });
}

test('unref watchdogs allow a child process to exit without finish/dispose', () => {
  const moduleUrl = new URL('../../targets/three-d/environment.js', import.meta.url).href;
  const source = `import { createBlenderCoordinator } from ${JSON.stringify(moduleUrl)};
    const c = createBlenderCoordinator({ getViewport: () => ({ status: () => ({ connection: { connected: true } }) }) });
    const context = { workspaceKey: 'child', owner: 'child' };
    for (const resource of ['scene', 'view', 'project']) {
      const r = c.record({ ...context, workspaceKey: resource });
      const token = c.begin({}, { ...context, workspaceKey: resource }, r, resource);
      if (token.timer.hasRef()) throw new Error('watchdog retained process');
    }`;
  const child = spawnSync(process.execPath, ['--input-type=module', '-e', source], { encoding: 'utf8', timeout: 5000 });
  assert.equal(child.error, undefined, child.error?.message);
  assert.equal(child.status, 0, child.stderr);
});

async function runtimeFixture(t, commandTimeoutMs = 35) {
  const root = await mkdtemp(join(tmpdir(), 'blender-v8-busy-'));
  const stdout = new PassThrough();
  const calls = [];
  let respond = false;
  const child = { exitCode: null, signalCode: null, pid: 98765, stdout,
    stdin: { write(line) {
      const envelope = JSON.parse(line);
      calls.push(envelope);
      if (respond) queueMicrotask(() => stdout.write('DSH_VIEWPORT command ' + JSON.stringify({ ...envelope, channel: 'command-reply', ok: true, result: { recovered: true, results: [] } }) + '\n'));
    }, end() {} }, kill() {} };
  nextRuntime = { root, runtimeGeneration: generation, hello: { version: '5.3.0' }, blender: { child, closed: Promise.resolve() } };
  const instance = createBlenderInstance({ platform: 'win32', commandTimeoutMs });
  nextRuntime = undefined;
  t.after(async () => { await instance.dispose(); stdout.destroy(); await rm(root, { recursive: true, force: true }); });
  const request = (id, op = 'scene.apply') => ({ id, targetId: 'target-busy', generation: 1, runtimeGeneration: generation,
    op, payload: op === 'scene.apply' ? { ops: [] } : {} });
  return { instance, calls, stdout, request, respond: () => { respond = true; } };
}

test('real command reader: timeout preserves active until the late reply; concurrent command stays BUSY', async t => {
  const f = await runtimeFixture(t);
  const keepAlive = setTimeout(() => {}, 2000);
  t.after(() => clearTimeout(keepAlive));
  const pending = f.instance.command(f.request('hung'));
  assert.equal(f.instance.status('w').busy, true);
  await assert.rejects(f.instance.command(f.request('concurrent')), { code: 'BLENDER_BUSY' });
  await assert.rejects(pending, error => error.code === 'BLENDER_COMMAND_UNKNOWN' && error.effectState === 'unknown' && error.retryable === false);
  assert.equal(f.instance.status('w').busy, true, 'timeout is not proof that Blender stopped computing');
  assert.equal(f.instance.status('w').connection.lastCommand.state, 'unknown');
  assert.equal(f.instance.status('w').connection.lastCommand.effectState, 'unknown');
  await assert.rejects(f.instance.command(f.request('after-timeout')), { code: 'BLENDER_BUSY' });
  const envelope = f.calls[0];
  f.stdout.write('DSH_VIEWPORT command ' + JSON.stringify({ ...envelope, channel: 'command-reply', ok: true, result: { late: true } }) + '\n');
  await delay(0);
  assert.equal(f.instance.status('w').busy, false);
  f.respond();
  assert.deepEqual(await f.instance.command(f.request('next')), { recovered: true, results: [] });
  assert.equal(f.instance.status('w').busy, false);
});

test('real command reader still ends on process lifetime abort', async t => {
  const f = await runtimeFixture(t, 60000);
  const pending = f.instance.command(f.request('shutdown'));
  await delay(0);
  f.instance.abortLifetimeForTest();
  await assert.rejects(pending, { name: 'AbortError' });
  await delay(0);
  assert.equal(f.instance.status('w').busy, false);
  assert.equal(f.stdout.listenerCount('data'), 0);
});

for (const resource of ['scene', 'view', 'project']) test(`${resource}: real tools map runtime timeout to OPERATION_TIMEOUT/unknown and release coordinator`, async t => {
  const f = await runtimeFixture(t);
  const viewport = { status: key => f.instance.status(key), command: (request, signal) => f.instance.command(request, signal) };
  const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
  t.after(() => coordinator.dispose());
  const record = coordinator.record(context);
  const tools = new Map(createBlenderTools({ getViewport: () => viewport, coordinator, resolveContext: async () => context }).map(tool => [tool.name, tool]));
  const inputs = { scene: ['blender_scene_apply', { action: 'apply', ops: [{ stepId: 'ensure', opId: 'object.ensure', args: { sceneId: 'scn_busy', stableId: 'obj_busy', label: 'Busy', kind: 'empty' } }] }],
    view: ['blender_view', { action: 'set', changes: { distance: 7 } }], project: ['blender_project', { action: 'new' }] };
  const [name, args] = inputs[resource];
  const keepAlive = setTimeout(() => {}, 2000);
  t.after(() => clearTimeout(keepAlive));
  await assert.rejects(tools.get(name).execute({ ...args, targetId: record.targetId, generation: record.generation }, {}), error => error.code === 'OPERATION_TIMEOUT' && error.details.effectState === 'unknown');
  await delay(0);
  assert.equal(record.busy, false);
  assert.equal(viewport.status(context.workspaceKey).busy, true, 'runtime.active recovery requires a positive protocol acknowledgement');
  const token = coordinator.begin({}, context, record, resource);
  coordinator.finish(token, { recovered: true });
});
