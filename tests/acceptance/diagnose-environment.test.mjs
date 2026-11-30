import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { createHarness, createFakeConnectionService, startPluginHttpServer } from './harness.mjs';
import { normalizeCaptureImage } from '../../targets/three-d/spec/reference.js';

const route = '/plugins/ui-testing';
const scoped = { 'x-ui-testing-scope-version': '1', 'x-ui-testing-scope': 'unassigned' };

async function fixture(t, { blenderEnabled = true } = {}) {
  const peer = { id: 'environment-diagnostic-owner' };
  const agent = { id: 'diagnostic-agent', session: { header: { cwd: null } } };
  const workspace = { id: 'diagnostic-workspace', sessionIds: [agent.id] };
  const harness = await createHarness({
    connection: createFakeConnectionService({ admit: () => ({ peer }), browserPeer: peer }),
    services: { agents: { get: id => id === agent.id ? agent : null } },
    workspaceRegistry: { list: () => [workspace], get: id => id === workspace.id ? workspace : null, resolveByPath: () => null },
  });
  t.after(() => harness.dispose());
  const server = await startPluginHttpServer(harness);
  t.after(() => server.close());
  let revision = 0;
  const configure = async environments => {
    const value = await harness.request({ method: 'PUT', path: route + '/config', body: {
      expectedRevision: revision, scope: 'global', patch: { environments },
    } });
    assert.equal(value.statusCode, 200, value.body);
    revision = value.json.revision;
  };
  await configure({ 'three-d': { enabled: blenderEnabled, providers: { blender: { enabled: blenderEnabled } } } });
  async function post(path, body, headers = scoped) {
    return fetch(server.url + route + path, { method: 'POST', headers: { ...headers, 'content-type': 'application/json' },
      body: JSON.stringify(body), signal: AbortSignal.timeout(35000) });
  }
  async function diagnose(environment, mode) {
    const response = await post('/diagnose', { environment, mode });
    const text = await response.text();
    assert.equal(response.status, 200, text);
    const events = text.trim().split('\n').map(line => JSON.parse(line));
    assert.equal(events[0].type, 'run-start');
    assert.equal(events.at(-1).type, 'run-end');
    return { start: events[0], end: events.at(-1) };
  }
  const sessionHeaders = { 'x-ui-testing-scope-version': '1', 'x-ui-testing-session-id': agent.id };
  return { harness, agent, configure, post, diagnose, sessionHeaders };
}

test('cold readiness resolves Blender before any tool dispatch and diagnostics use the configured provider', async t => {
  const f = await fixture(t);
  const readiness = await f.harness.request({ method: 'GET', path: route + '/readiness' });
  assert.equal(readiness.statusCode, 200);
  const row = readiness.json.environments.find(env => env.id === 'three-d');
  assert.equal(row.support, 'supported');
  assert.equal(row.selected, false);
  assert.equal(row.axes.capability.status, 'not-probed');
  assert.equal(row.axes.capability.reason, 'no-runtime-handshake');
  const blender = await f.diagnose('three-d', 'observe');
  assert.equal(blender.start.provider, 'blender');
  assert.equal(blender.end.stages['1'].status, 'PASS');
  assert.equal(blender.end.stages['2'].status, 'PASS');
  assert.equal(blender.end.stages['3'].reason, 'blender-not-running');
  assert.equal(blender.end.stages['5'].status, 'SKIPPED');
  assert.deepEqual(blender.end.actualCalls, []);
  assert.deepEqual(blender.end.sideEffects, []);
  assert.equal(blender.end.axes.support, 'supported');
  assert.equal(blender.end.axes.enabled, 'true');
  assert.equal(blender.end.axes.connection, 'not-probed');
  for (const selected of ['chrome', 'edge']) {
    await f.configure({ web: { enabled: true, providers: { [selected]: { enabled: true } } } });
    const web = await f.diagnose('web', 'observe');
    assert.equal(web.start.provider, selected);
    assert.equal(web.end.axes.enabled, 'true');
    assert.equal(web.end.sideEffects.find(effect => effect.kind === 'cold-entry')?.provider, selected);
  }
  await f.configure({ 'three-d': { enabled: false } });
  const disabled = await f.diagnose('three-d', 'start');
  assert.equal(disabled.end.overall.reason, 'environment-disabled');
  assert.equal(disabled.end.axes.enabled, 'false');
  assert.deepEqual(disabled.end.sideEffects, []);
});

test('real Blender diagnostic and session frame preserve the Agent version boundary', {
  skip: !process.env.DSH_UI_TESTING_BLENDER || !process.env.DSH_TEST_BLENDER_COMPATIBILITY,
}, async t => {
  const compatible = process.env.DSH_TEST_BLENDER_COMPATIBILITY === 'agent';
  const f = await fixture(t);
  const diagnostic = await f.diagnose('three-d', 'start');
  assert.equal(diagnostic.end.stages['3'].status, compatible ? 'PASS' : 'WARN', JSON.stringify(diagnostic.end));
  assert.equal(diagnostic.end.stages['4'].status, compatible ? 'PASS' : 'WARN', JSON.stringify(diagnostic.end));
  assert.equal(diagnostic.end.stages['5'].status, 'PASS', JSON.stringify(diagnostic.end));
  assert.equal(diagnostic.end.axes.checks['blender-frame'], 'pass');
  assert.deepEqual(diagnostic.end.sideEffects.map(effect => effect.kind), ['blender-test-start', 'blender-test-stop']);
  const selection = await f.harness.invoke('environment_switch', { action: 'select', environment: 'three-d' }, { agent: f.agent });
  assert.equal(selection.ok, true, JSON.stringify(selection.error));
  const frame = (body) => f.post('/blender/frame', { size: [960, 540], ...body }, f.sessionHeaders);
  const capture = async (response) => {
    if (!response.ok) assert.fail(`Frame HTTP ${response.status}: ${await response.text()}`);
    const buffer = Buffer.from(await response.arrayBuffer());
    const image = normalizeCaptureImage(buffer);
    assert.equal(buffer.readUInt32BE(16), 960);
    assert.equal(buffer.readUInt32BE(20), 540);
    assert.ok(image.pixels.some((value, index) => index % 4 !== 3 && value > 0), 'real viewport must not be black');
    return createHash('sha256').update(buffer).digest('hex');
  };
  const first = await frame({ input: [] });
  if (!first.ok) assert.fail(`Initial frame HTTP ${first.status}: ${await first.text()}`);
  assert.equal(first.headers.get('x-dsh-blender-control-state'), compatible ? 'idle' : 'unavailable');
  assert.equal(first.headers.get('x-dsh-blender-checkpoint-count'), compatible ? '0' : null);
  const generation = first.headers.get('x-dsh-blender-generation');
  assert.ok(generation);
  const before = await capture(first);
  const after = await capture(await frame({ generation, input: [{ kind: 'wheel', x: 0.5, y: 0.5, delta: 2 }] }));
  assert.notEqual(before, after, 'a wheel event must update the real viewport');
  const scopedDiagnostic = await f.post('/diagnose', { environment: 'three-d', mode: 'observe' }, f.sessionHeaders);
  const end = (await scopedDiagnostic.text()).trim().split('\n').map(line => JSON.parse(line)).at(-1);
  assert.equal(end.axes.target, 'bound');
  if (compatible) assert.equal(end.axes.checks['blender-view'], 'pass');
  assert.deepEqual(end.sideEffects, []);
});
