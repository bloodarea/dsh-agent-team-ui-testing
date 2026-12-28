import test from 'node:test';
import assert from 'node:assert/strict';
import { cleanup, run, sdkCall } from '../../targets/android/app-sdk.js';

const packageName = 'com.example.debug';
const encode = data => `Result: Bundle[{dsh=${Buffer.from(JSON.stringify(data)).toString('base64url')}}]`;
const matches = code => e => e.code === code;
function fixture() {
  const status = { pid: 42, package: packageName };
  const data = { pid: 42, packageName, instanceId: 'alpha', adapter: 'Unity', groups: ['runtime', 'instrumentation', 'resource', 'tree'] };
  const calls = [], emitted = [], rows = [{ id: 'coins', value: 3, writable: true }];
  const events = [{ id: 'reward', seq: 3, durationMs: 6, traceId: 'r1' }, { id: 'reward', seq: 4, durationMs: 2, traceId: 'r1' }];
  const shell = async command => {
    assert.deepEqual(command.slice(0, -1), ['content', 'call', '--uri', `content://${packageName}.dsh.test`, '--method', 'dsh_v1', '--arg']);
    const request = JSON.parse(Buffer.from(command.at(-1), 'base64url').toString());
    calls.push(request);
    if (request.action === 'capabilities') return encode(data);
    assert.equal(request.instanceId, data.instanceId);
    if (request.action.endsWith('.events')) return encode({ ...data, events, droppedThrough: 2 });
    if (request.action.endsWith('.preview')) return encode({ ...data, preview: 'data:image/png;base64,QQ==' });
    if (request.action.endsWith('.rows') || request.action.endsWith('.threads')) return encode({ ...data, rows, complete: data.complete ?? true });
    if (['runtime.set', 'instrumentation.attach'].includes(request.action)) return encode({ ...data, value: request.args.value ?? true, ttlMs: 60000 });
    return encode({ ...data, restored: true });
  };
  const ctx = { context: { actorSessionId: 'one' }, tab: { generation: 3 }, execute: async () => status, shell, emit: (...args) => emitted.push(args) };
  const call = (action, args = {}) => run(`sdk.${action}`, { packageName, ...args }, ctx);
  return { status, data, rows, events, calls, emitted, ctx, call };
}

test('Android SDK validates authority, provider response, process identity and supported actions', async () => {
  const { call, data, calls, status } = fixture();
  assert.equal((await call('capabilities')).adapter, 'Unity');
  await assert.rejects(call('runtime.read', { packageName: 'com.other' }), matches('ANDROID_SDK_STALE'));
  await assert.rejects(call('resource.set'), matches('INVALID_ARGUMENT'));
  assert.equal(calls.length, 1);
  status.pid++;
  await assert.rejects(call('capabilities'), matches('ANDROID_SDK_STALE'));
  status.pid--;
  data.groups = [];
  await assert.rejects(call('runtime.catalog'), matches('ANDROID_SDK_UNAVAILABLE'));
  await assert.rejects(sdkCall(async () => '', 'x; y', 'capabilities', {}), matches('INVALID_ARGUMENT'));
  await assert.rejects(sdkCall(async () => 'Result: null', packageName, 'capabilities', {}), matches('ANDROID_SDK_UNAVAILABLE'));
  await assert.rejects(sdkCall(async () => encode(data), packageName, 'runtime.rows', {}, 'old'), matches('ANDROID_SDK_STALE'));
  await assert.rejects(sdkCall(async () => encode({ error: 'conflict' }), packageName, 'runtime.restore', {}, 'alpha'), matches('ANDROID_SDK_CONFLICT'));
});

test('Android SDK snapshots are complete, bounded, and scoped by domain, agent, generation and process', async () => {
  const { call, rows, data, ctx } = fixture();
  const beforeId = (await call('runtime.snapshot')).snapshotId;
  rows[0].value++;
  rows.push({ id: 'bonus', value: 8 });
  const afterId = (await call('runtime.snapshot')).snapshotId;
  const compare = () => call('runtime.compare', { beforeId, afterId });
  assert.deepEqual((await compare()).items.map(v => v.change), ['changed', 'added']);
  await assert.rejects(call('resource.compare', { beforeId, afterId }), matches('ANDROID_SDK_STALE'));
  ctx.context.actorSessionId = 'two';
  await assert.rejects(compare(), matches('ANDROID_SDK_STALE'));
  ctx.context.actorSessionId = 'one';
  ctx.tab.generation++;
  await assert.rejects(compare(), matches('ANDROID_SDK_STALE'));
  ctx.tab.generation--;
  data.instanceId = 'beta';
  await assert.rejects(compare(), matches('ANDROID_SDK_STALE'));
  data.instanceId = 'alpha';
  for (let i = 0; i < 7; i++) await call('runtime.snapshot');
  await assert.rejects(compare(), matches('ANDROID_SDK_STALE'));
  data.complete = false;
  await assert.rejects(call('runtime.snapshot'), matches('ANDROID_SDK_INCOMPLETE'));
});

test('Android SDK restoration is owner-only and cleanup uses the same token on the original instance', async () => {
  const { call, calls, ctx } = fixture();
  const set = await call('runtime.set', { id: 'coins', value: 0 });
  assert.equal(set.value, 0);
  assert.equal(set.token, undefined);
  const token = calls.at(-1).args.token;
  assert.ok(token);
  await assert.rejects(call('runtime.set', { id: 'coins', value: 3 }), matches('ANDROID_SDK_CONFLICT'));
  ctx.context.actorSessionId = 'other';
  await assert.rejects(call('runtime.restore', { id: 'coins' }), matches('ANDROID_SDK_STALE'));
  ctx.context.actorSessionId = 'one';
  assert.equal((await call('runtime.restore', { id: 'coins' })).restored, true);
  assert.equal(calls.at(-1).args.token, token);
  await call('instrumentation.attach', { id: 'reward' });
  const attachmentToken = calls.at(-1).args.token;
  await cleanup(ctx);
  assert.deepEqual(calls.at(-1), { action: 'instrumentation.detach', instanceId: 'alpha', args: { id: 'reward', token: attachmentToken } });
  await assert.rejects(call('instrumentation.detach', { id: 'reward' }), matches('ANDROID_SDK_STALE'));
});

test('Android SDK releases rejected acquisitions and unwinds accepted changes in reverse order', async () => {
  const { call, ctx, calls } = fixture();
  const original = ctx.shell;
  ctx.shell = async command => {
    const request = JSON.parse(Buffer.from(command.at(-1), 'base64url').toString());
    return request.action === 'runtime.set' ? encode({ error: 'conflict' }) : original(command);
  };
  await assert.rejects(call('runtime.set', { id: 'animation.paused', value: true }), matches('ANDROID_SDK_CONFLICT'));
  ctx.shell = original;
  await call('runtime.set', { id: 'animation.paused', value: true });
  await call('runtime.set', { id: 'animation.positionMs', value: 200 });
  await cleanup(ctx);
  assert.deepEqual(calls.slice(-2).map(item => item.args.id), ['animation.positionMs', 'animation.paused']);
});

test('Android SDK events retain cursor, gap and trace evidence and aggregate observed samples only', async () => {
  const { call, emitted } = fixture();
  const first = await call('instrumentation.events', { limit: 1 });
  assert.equal(first.gap, true);
  assert.equal(first.truncated, true);
  assert.equal(first.nextSeq, 3);
  const next = await call('runtime.watch', { afterSeq: first.nextSeq });
  assert.equal(next.gap, false);
  assert.equal(next.items.length, 1);
  assert.equal(next.nextSeq, 4);
  assert.equal((await call('runtime.trace', { traceId: 'absent' })).items.length, 0);
  const { profile } = await call('runtime.profile');
  assert.deepEqual(profile, [{ id: 'reward', count: 2, timed: 2, totalMs: 8 }]);
  assert.equal(emitted[0][1].traceId, 'r1');
});

test('Android SDK resource evidence distinguishes caches, unknown byte sizes and incomplete loads', async () => {
  const { call, rows } = fixture();
  rows.splice(0, 1, { id: 'a', type: 'Texture', name: 'Icon', bytes: 80, gpuBytes: 120, dependencies: ['b', 'missing'], cached: true, sceneExited: true, refs: 2 },
    { id: 'b', type: 'Texture', name: 'Icon', progress: 0.6, refs: 1, sceneExited: true, dependencies: [] });
  const report = await call('resource.analyze', { budgetBytes: 60 });
  assert.equal(report.leakVerdict, 'inconclusive');
  assert.equal(report.totals.bytesKnown, 1);
  assert.deepEqual(report.items.map(v => v.reason), ['duplicate-name', 'pending', 'retained-reference', 'over-budget']);
  assert.equal((await call('resource.dependencies', { id: 'a' })).dependencies[1].resolved, false);
  assert.deepEqual((await call('resource.dependencies', { id: 'b' })).referencedBy, ['a']);
  assert.equal((await call('resource.preview', { id: 'a' })).preview, 'data:image/png;base64,QQ==');
  assert.equal((await call('resource.export', { contains: 'Icon', limit: 1 })).truncated, true);
  rows[0].layout = { alpha: 0.5 };
  rows[0].sources = { alpha: 'Compose' };
  assert.deepEqual((await call('tree.layout', { id: 'a' })).properties, [{ name: 'alpha', value: 0.5, source: 'Compose' }]);
  await assert.rejects(call('tree.layout', { id: 'b' }), matches('ANDROID_SDK_UNAVAILABLE'));
});
