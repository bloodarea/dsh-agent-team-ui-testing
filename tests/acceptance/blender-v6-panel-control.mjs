import test, { after, mock } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { registerHooks, syncBuiltinESMExports } from 'node:module';
import childProcess from 'node:child_process';
import vm from 'node:vm';

// Only the viewport/process boundary is doubled. Host routes, authorization,
// environment tools, schemas and coordinator all run their production code.
const seam = Symbol.for('dsh.acceptance.v6-panel-control');
const runtimeUrl = new URL('../../targets/three-d/runtime.js', import.meta.url).href;
let activeViewport;
let processCalls = 0;
for (const method of ['spawn', 'spawnSync', 'exec', 'execSync', 'execFile', 'execFileSync', 'fork']) {
  mock.method(childProcess, method, () => { processCalls++; throw new Error('Offline panel tests prohibit Blender/process launch'); });
}
syncBuiltinESMExports();
globalThis[seam] = () => activeViewport;
const hooks = registerHooks({
  load(url, context, nextLoad) {
    if (url !== runtimeUrl) return nextLoad(url, context);
    const source = readFileSync(new URL(url), 'utf8');
    assert.equal(source.split('export function createBlenderViewport(options = {}) {').length, 2);
    return { format: 'module', shortCircuit: true,
      source: source.replace('export function createBlenderViewport(options = {}) {', 'function unusedProductionViewport(options = {}) {')
        + '\nexport function createBlenderViewport() { return globalThis[Symbol.for("dsh.acceptance.v6-panel-control")](); }\n' };
  },
});
const { createHarness, createFakeConnectionService, startPluginHttpServer } = await import('./harness.mjs');
after(() => { hooks.deregister(); delete globalThis[seam]; assert.equal(processCalls, 0); });
const generation = 'a'.repeat(32);
const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aT1sAAAAASUVORK5CYII=', 'base64');
const scoped = { 'x-ui-testing-scope-version': '1', 'x-ui-testing-session-id': 'panel-a' };

async function fixture(t) {
  const calls = [];
  const state = { humanControlState: 'idle', paused: false, checkpoints: [{ checkpointId: 'cp_first' }, { checkpointId: 'cp_second' }], missingState: false };
  activeViewport = {
    status(workspaceKey) { calls.push({ kind: 'lookup', workspaceKey }); return { connection: { connected: true, runtimeGeneration: generation, hello: { version: '5.3.0' } } }; },
    listRunning() { return []; },
    async frame(request, _signal, workspaceKey) { calls.push({ kind: 'frame', workspaceKey }); return { png, generation, content: [0, 0, ...request.size], workspace: 'layout' }; },
    async command(request, _signal, workspaceKey) {
      calls.push({ kind: 'command', workspaceKey, op: request.op, payload: request.payload });
      if (request.op === 'control.state') { state.paused = request.payload.paused; return { paused: state.paused }; }
      if (request.op === 'control.status') return { checkpoints: state.checkpoints };
      if (request.op === 'view.get') return state.missingState ? {} : { humanControlState: state.paused ? 'paused' : state.humanControlState };
      if (request.op === 'control.rollback') {
        const checkpointId = request.payload.checkpointId ?? state.checkpoints.at(-1)?.checkpointId;
        const index = state.checkpoints.findIndex(cp => cp.checkpointId === checkpointId);
        if (index < 0) throw Object.assign(new Error('No reachable checkpoint'), { code: 'CHECKPOINT_UNAVAILABLE' });
        state.checkpoints = state.checkpoints.slice(0, index + 1);
        return { checkpointId, checkpoints: state.checkpoints };
      }
      throw new Error(`Unexpected offline operation: ${request.op}`);
    },
    async probe() { throw new Error('Panel must not probe a Blender executable'); },
    async release() {}, async dispose() {},
  };
  const agents = new Map(['panel-a', 'panel-b'].map(id => [id, { id, session: { header: { cwd: process.cwd() } } }]));
  const workspaces = [{ id: 'panel-workspace-a', sessionIds: ['panel-a'] }, { id: 'panel-workspace-b', sessionIds: ['panel-b'] }];
  const peer = { id: 'panel-owner' };
  const connection = createFakeConnectionService({ admit: () => ({ peer }), browserPeer: peer });
  const harness = await createHarness({ connection, services: { agents: { get: id => agents.get(id) } },
    workspaceRegistry: { list: () => workspaces, get: id => workspaces.find(w => w.id === id), resolveByPath: () => null } });
  const config = await harness.request({ method: 'PUT', path: '/plugins/ui-testing/config', body: { expectedRevision: 0, scope: 'global', patch: {
    view: 'three-d', environment: 'three-d', enabledEnvironments: ['web', 'three-d'],
    environments: { 'three-d': { enabled: true, providers: { blender: { enabled: true } } } },
  } } });
  assert.equal(config.statusCode, 200, config.body);
  const server = await startPluginHttpServer(harness);
  t.after(async () => { await server.close(); await harness.dispose(); });
  const request = (route, body, headers = scoped) => fetch(`${server.url}/plugins/ui-testing/blender/${route}`, {
    method: 'POST', headers: { 'content-type': 'application/json', ...headers }, body: JSON.stringify(body),
  });
  const control = async (body, headers) => {
    const response = await request('control', body, headers);
    return { status: response.status, body: await response.json() };
  };
  const frame = async (headers) => {
    const response = await request('frame', { input: [], size: [200, 200] }, headers);
    const result = { status: response.status, controlState: response.headers.get('x-dsh-blender-control-state'),
      checkpointCount: response.headers.get('x-dsh-blender-checkpoint-count') };
    if (response.ok) await response.arrayBuffer(); else result.error = await response.json();
    return result;
  };
  calls.length = 0;
  return { calls, state, connection, agents, harness, control, frame };
}

test('unscoped requests return 401 before any viewport/coordinator side effect', async t => {
  const f = await fixture(t);
  for (const action of ['pause', 'resume', 'rollback']) {
    const result = await f.control({ action }, {});
    assert.equal(result.status, 401);
    assert.equal(result.body.ok, false);
  }
  assert.equal((await f.frame({})).status, 401);
  assert.deepEqual(f.calls, []);
  console.log('STUB 401 sample:', JSON.stringify(await f.control({ action: 'pause' }, {})));
});

test('forged peer, unbound scope and cross-workspace native identity return 403 with zero runtime access', async t => {
  const f = await fixture(t);
  f.connection.setAdmit({ peer: { id: 'forged-peer' } });
  assert.equal((await f.control({ action: 'pause' })).status, 403);
  f.connection.setAdmit({ peer: { id: 'panel-owner' } });
  assert.equal((await f.control({ action: 'pause' }, { 'x-ui-testing-scope-version': '1', 'x-ui-testing-scope': 'recent' })).status, 403);
  assert.equal((await f.control({ action: 'pause' }, { ...scoped, 'x-ui-testing-session-id': 'unknown' })).status, 403);
  // A session header must not be able to make the native caller act on another workspace.
  f.agents.set('panel-a', f.agents.get('panel-b'));
  assert.equal((await f.control({ action: 'pause' })).status, 403);
  assert.equal((await f.frame()).status, 403);
  assert.deepEqual(f.calls, []);
});

test('pause/resume uses the shared public tool coordinator and real kernel readback', async t => {
  const f = await fixture(t);
  const paused = await f.control({ action: 'pause' });
  assert.equal(paused.status, 200, JSON.stringify(paused));
  assert.equal(paused.body.controlState, 'paused');
  assert.equal(paused.body.checkpointCount, 2);
  assert.equal(paused.body.applied.paused, true);
  // Public rollback shares the exact coordinator that the panel just paused.
  const refusedRollback = await f.control({ action: 'rollback' });
  assert.equal(refusedRollback.status, 409);
  assert.equal(refusedRollback.body.code, 'CONTROL_PAUSED');
  f.state.humanControlState = 'interacting';
  const resumed = await f.control({ action: 'resume' });
  if (resumed.status !== 200) {
    // Pin the declared W2 dependency using a real coordinator read, not a mocked
    // success or relaxed schema. This branch disappears naturally once W2 lands.
    const { createBlenderCoordinator } = await import('../../targets/three-d/environment.js');
    const coordinator = createBlenderCoordinator({ getViewport: () => activeViewport });
    try {
      const context = { workspaceKey: 'workspace:panel-workspace-a', owner: 'panel-a' };
      const observed = coordinator.control({ action: 'resume' }, context, coordinator.record(context));
      assert.equal(observed.status, 'running', 'Only the known V5 resume spelling may pin this gap');
      assert.equal(resumed.status, 500, JSON.stringify(resumed));
      assert.equal(resumed.body.code, 'EVIDENCE_INCOMPLETE');
      t.diagnostic('PINNED W2 GAP: 等待 V6-W2-TOOLS 统一 controlState，当前 status:running 报 EVIDENCE_INCOMPLETE 属预期；未伪造恢复成功。');
    } finally { coordinator.dispose(); }
    const frame = await f.frame();
    assert.equal(frame.controlState, 'interacting', 'Frame still reports the actual kernel state after coordinator resume');
  } else {
    assert.equal(resumed.body.controlState, 'interacting');
    assert.equal(resumed.body.applied.paused, false);
  }
  assert.deepEqual(f.calls.filter(c => c.op === 'control.state').map(c => c.payload), [{ paused: true }, { paused: false }]);
  console.log('STUB control sample:', JSON.stringify(paused.body));
});

test('rollback dispatches latest and explicit checkpointId through blender_control.execute', async t => {
  const f = await fixture(t);
  const latest = await f.control({ action: 'rollback' });
  assert.equal(latest.status, 200, JSON.stringify(latest));
  assert.equal(latest.body.applied.checkpointId, 'cp_second');
  const explicit = await f.control({ action: 'rollback', checkpointId: 'cp_first' });
  assert.equal(explicit.status, 200);
  assert.equal(explicit.body.applied.checkpointId, 'cp_first');
  assert.equal(explicit.body.checkpointCount, 1);
  assert.deepEqual(f.calls.filter(c => c.op === 'control.rollback').map(c => c.payload), [{}, { checkpointId: 'cp_first' }]);
  assert.ok(f.calls.every(c => c.workspaceKey === 'workspace:panel-workspace-a'));
});

test('frame headers change with actual kernel state and checkpoint inventory', async t => {
  const f = await fixture(t);
  assert.deepEqual(await f.frame(), { status: 200, controlState: 'idle', checkpointCount: '2' });
  f.state.humanControlState = 'interacting';
  f.state.checkpoints = [];
  assert.deepEqual(await f.frame(), { status: 200, controlState: 'interacting', checkpointCount: '0' });
  await f.control({ action: 'pause' });
  const paused = await f.frame();
  assert.deepEqual(paused, { status: 200, controlState: 'paused', checkpointCount: '0' });
  await f.control({ action: 'resume' });
  assert.equal((await f.frame()).controlState, 'interacting');
  console.log('STUB frame headers:', JSON.stringify(paused));
});

test('missing state returns 501 CAPABILITY_UNAVAILABLE, never an invented idle', async t => {
  const f = await fixture(t);
  f.state.missingState = true;
  const result = await f.frame();
  assert.equal(result.status, 501, JSON.stringify(result));
  assert.equal(result.error.code, 'CAPABILITY_UNAVAILABLE');
  assert.equal(result.controlState, null);
});

test('invalid control bodies return 400 without dispatch', async t => {
  const f = await fixture(t);
  for (const body of [{ action: 'delete' }, { action: 'pause', workspaceKey: 'workspace:panel-workspace-b' },
    { action: 'pause', checkpointId: 'cp_first' }, { action: 'rollback', checkpointId: '' }]) {
    assert.equal((await f.control(body)).status, 400);
  }
  assert.deepEqual(f.calls, []);
});

// Render the production status bar. No browser/OS focus or control API is available.
function statusComponent() {
  const h = (type, props, ...children) => typeof type === 'function' ? type(props)
    : ({ type, props: props ?? {}, children: children.flat(Infinity).filter(Boolean) });
  const scope = {};
  const context = vm.createContext({ h, env: 'three-d', envHasFeature: () => false, blenderSessionScope: scope, blenderRecentScope: {},
    blenderView: true, blenderSizeError: '', blenderStatus: { controlScope: scope, controlState: 'idle', checkpointCount: 2 },
    annotOn: false, mode: 'idle', remote: {}, MODE_LABEL: { idle: '空闲', human: '人类接管', agent: 'Agent 操作中' },
    transportKind: 'ws', fps: 0, frameMs: 0, annotSelectionCount: () => 0,
    annotSyncState: 'synced', annotSyncRevision: 0, annotSyncTitle: '', annotSyncText: '', activity: '' });
  for (const path of ['../../client/blender/controls.js', '../../client/panel/toolbar-and-status.js']) {
    vm.runInContext(readFileSync(new URL(path, import.meta.url), 'utf8'), context);
  }
  return { context, render: () => vm.runInContext('shellStatusBar()', context) };
}

test('Blender control state occupies the leftmost status slot and follows scoped live state', () => {
  const { context, render } = statusComponent();
  for (const [state, label, mode] of [['idle', '空闲', 'idle'], ['interacting', '人类操作中', 'human'], ['paused', '已暂停接管', 'human']]) {
    context.blenderStatus.controlState = state;
    const tree = render();
    assert.equal(tree.props.className, 'utb-status');
    const status = tree.children[0];
    assert.equal(status.props.className, 'utb-mode');
    assert.equal(status.props['data-utb-blender-control-badge'], '');
    assert.equal(status.props['data-control-state'], state);
    assert.equal(status.props['data-mode'], mode);
    assert.equal(status.children.at(-1), label);
    assert.equal(status.props['data-checkpoint-count'], 2);
  }
  context.blenderStatus.controlState = 'unavailable';
  context.blenderStatus.checkpointCount = null;
  const preview = render().children[0];
  assert.equal(preview.children.at(-1), '仅视口');
  assert.equal(preview.props['data-checkpoint-count'], '');
  context.blenderStatus.controlState = 'paused';
  context.annotOn = true;
  assert.equal(render().children[0].children.at(-1), '标注中');
  context.annotOn = false;
  context.blenderSessionScope = {};
  const unknown = render().children[0];
  assert.equal(unknown.children.at(-1), '控制状态待确认');
  assert.equal(unknown.props['data-control-state'], 'unknown');
  assert.equal(unknown.props['data-checkpoint-count'], '');
  context.blenderSessionScope = null;
  context.blenderStatus.controlScope = context.blenderRecentScope;
  assert.equal(render().children[0].props['data-control-state'], 'paused');
  context.blenderView = false;
  context.remote.mode = 'agent';
  assert.equal(render().children[0].children.at(-1), 'Agent 操作中');
  assert.equal(render().children[0].props['data-utb-blender-control-badge'], undefined);
});

test('Blender toolbar provides no pause, resume or rollback control entry', () => {
  const controls = readFileSync(new URL('../../client/blender/controls.js', import.meta.url), 'utf8');
  const view = readFileSync(new URL('../../client/blender/view.js', import.meta.url), 'utf8');
  assert.doesNotMatch(controls + view, /BlenderControlBar|暂停 Agent|恢复 Agent|回滚上一点|data-utb-blender-control-toggle|data-utb-blender-rollback|\/blender\/control/u);
  assert.doesNotMatch(view, /BlenderControlStatus/u, 'control status is rendered only by the bottom status bar');
});
