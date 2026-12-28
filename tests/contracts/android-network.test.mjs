import assert from 'node:assert/strict';
import test from 'node:test';
import { cleanup, run } from '../../targets/android/network.js';

const packageName = 'org.example.debug';
const traceId = 'a'.repeat(32);
const route = 'https://api.test/login';
function fixture() {
  const tab = {}, timeline = [], calls = [], rows = [];
  const state = { package: packageName, pid: 22, permission: false };
  const provider = { packageName, pid: 22, groups: ['network'], instanceId: 'first', active: false, mode: 'normal' };
  const shell = async tokens => {
    assert.equal(tokens[3], `content://${packageName}.dsh.test`);
    const { action, args, instanceId } = JSON.parse(Buffer.from(tokens.at(-1), 'base64url'));
    calls.push({ action, args });
    if (action === 'network.start') Object.assign(provider, { sessionId: args.sessionId, active: true });
    if (action === 'network.stop' && instanceId === provider.instanceId) Object.assign(provider, { mode: 'normal', active: false });
    if (action === 'network.control' && instanceId === provider.instanceId) provider.mode = args.mode;
    const data = { ...provider, now: Date.now(), lastSeq: rows.length,
      events: rows.filter(row => row.seq > args.afterSeq).slice(-128) };
    return `Result: Bundle[{dsh=${Buffer.from(JSON.stringify(data)).toString('base64url')}}]`;
  };
  const env = { tab, timeline, shell, execute: async () => state,
    emit(kind, data) { timeline.push({ at: Date.now(), kind, data, seq: timeline.length + 1 }); } };
  let sessionId;
  async function request(action, args = {}, actorSessionId = 'A') {
    const result = await run(`http.${action}`, { sessionId, ...args }, { ...env, context: { actorSessionId } });
    if (action === 'start') sessionId = result.sessionId;
    return result;
  }
  const start = () => request('start', { package: packageName });
  function add(values = {}) {
    rows.push({ seq: rows.length + 1, url: route, method: 'POST', status: 200, durationMs: 20, at: Date.now(), mode: 'normal', ...values });
  }
  return { env, calls, state, provider, request, start, add, rows, timeline };
}

test('HTTP bridge captures individual exchanges, strips secrets before storage and correlates trace/time separately', async () => {
  const { start, add, request, timeline } = fixture();
  await start();
  const part = { headers: { authorization: 'secret', 'content-type': 'application/json; charset=secret', cookie: 'secret' },
    body: { token: 'secret', code: 7, status: 'secret', nested: { password: 'secret' } } };
  add({ url: 'https://user:secret@api.test/login?token=secret#secret', traceId, request: part, response: part, status: 401 });
  add({ status: null, error: 'timeout' });
  const list = await request('events', { search: 'login', method: 'POST', limit: 1 });
  assert.equal(list.more, true);
  assert.equal(list.matched, 2);
  assert.deepEqual(list.groups, [{ method: 'POST', url: route, failures: 2, count: 2, maxMs: 20, totalMs: 40 }]);
  const detail = await request('detail', { seq: 1 });
  assert.deepEqual(detail.event.request.body, { code: 7 });
  assert.deepEqual(detail.event.response.headers, { 'content-type': 'application/json' });
  assert.equal(timeline.length, 2);
  timeline.push({ kind: 'input', seq: 3, at: 0, data: { traceId, text: 'secret' } },
    { kind: 'activity', seq: 4, at: Date.now(), data: {} });
  const trace = await request('trace', { seq: 1 });
  assert.equal(trace.entries.find(e => e.kind === 'input').basis, 'trace-id');
  assert.equal(trace.entries.find(e => e.kind === 'activity').basis, 'time-proximity');
  const har = await request('evidence', { format: 'har' });
  assert.equal(JSON.parse(har.content).log.entries[0].response.status, 401);
  const jsonl = await request('evidence', { format: 'jsonl', afterSeq: 1 });
  assert.equal(JSON.parse(jsonl.content).error, 'timeout');
  assert.doesNotMatch(JSON.stringify({ list, detail, trace, har, jsonl, network: timeline.slice(0, 2) }), /secret/);
});

test('subscribers have independent cursors, bounded losses and owner-only control', async () => {
  const { start, add, request } = fixture();
  await start();
  await request('open');
  await request('open', {}, 'B');
  for (let i = 0; i < 130; i++) add();
  const first = await request('poll', { limit: 1 });
  assert.equal(first.cursor, 3);
  assert.equal(first.missed, 2);
  assert.equal((await request('poll', { limit: 2 }, 'B')).cursor, 4);
  assert.equal((await request('poll', { limit: 2 })).cursor, 5);
  for (let i = 0; i < 2; i++) {
    for (let j = 0; j < 128; j++) add();
    await request('events');
  }
  const status = await request('status');
  assert.equal(status.retained, 256);
  assert.equal(status.dropped, 130);
  await assert.rejects(request('detail', { seq: 1 }), { code: 'ANDROID_NETWORK_NOT_FOUND' });
  await request('close');
  await assert.rejects(request('poll'), { code: 'ANDROID_NETWORK_NOT_SUBSCRIBED' });
  for (const action of ['offline', 'mock', 'stop', 'restore', 'reset']) {
    await assert.rejects(request(action, {}, 'B'), { code: 'FORBIDDEN' });
  }
  await assert.rejects(request('events', { sessionId: 'old' }), { code: 'ANDROID_NETWORK_STALE' });
  await assert.rejects(request('reset'), { code: 'ANDROID_NETWORK_BUSY' });
});

test('controls bind foreground, restore on stop, preserve snapshots until reset, retire cleans application state', async () => {
  const { start, state, provider, request, add, env } = fixture();
  await start();
  const rule = { method: 'POST', route };
  await assert.rejects(request('mock', { ...rule, route: route + '?key=x', status: 500 }), { code: 'INVALID_ARGUMENT' });
  for (const action of ['offline', 'delay', 'mock']) {
    assert.equal((await request(action, { ...rule, delayMs: 50, status: 503 })).control, action);
  }
  state.package = 'changed.app';
  await assert.rejects(request('delay', { ...rule, delayMs: 250 }), { code: 'ANDROID_NETWORK_TARGET_CHANGED' });
  assert.equal((await request('restore')).control, 'normal');
  add();
  assert.equal((await request('stop')).active, false);
  add();
  assert.equal((await request('events')).matched, 1);
  await request('reset');
  state.package = packageName;
  await start();
  await request('offline', rule);
  await cleanup(env);
  assert.equal(provider.mode, 'normal');
  assert.equal(provider.active, false);
  assert.equal((await request('status')).coverage, 'not-started');
});

test('no source, instance changes, and invalid protocol cannot create spurious HTTP evidence', async () => {
  const { start, request, provider, add, rows } = fixture();
  provider.groups = [];
  assert.equal((await start()).coverage, 'no-request-source');
  provider.groups = ['network'];
  await start();
  add({ method: 'CONNECT' });
  await assert.rejects(request('events'), { code: 'ANDROID_NETWORK_INVALID' });
  rows[0].method = 'GET';
  assert.equal((await request('events')).matched, 1);
  provider.instanceId = 'new';
  add();
  const cached = await request('events');
  assert.equal(cached.matched, 1);
  assert.equal(cached.unavailable, 'bridge-unavailable-cached-only');
  assert.equal((await request('stop')).unavailable, 'instance-changed-restore-unverified');
  await request('reset');
});

test('lost stop confirmation can be retried without claiming restoration', async () => {
  const { start, provider, request } = fixture();
  await start();
  provider.error = 'not-available';
  const lost = await request('stop');
  assert.equal(lost.unavailable, 'bridge-lost-stop-unverified');
  assert.equal(lost.control, 'unknown');
  delete provider.error;
  const restored = await request('stop');
  assert.equal(restored.control, 'normal');
  assert.equal(restored.unavailable, null);
});
