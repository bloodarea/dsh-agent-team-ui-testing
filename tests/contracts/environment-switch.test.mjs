import test from 'node:test';
import assert from 'node:assert/strict';
import { webHostModuleFacts } from '../../index.js';
import { createFakeConnectionService, createHarness } from '../acceptance/harness.mjs';

const SESSION = 'switch-agent';
const PEER_SESSION = 'other-agent';
const WORKSPACE = 'switch-workspace';

async function setup(t, tools) {
  const connection = createFakeConnectionService({
    admit: () => ({ peer: { id: 'switch-peer' } }),
    browserPeer: { id: 'switch-peer' },
  });
  const harness = await createHarness({ name: 'environment-switch', allowTestEnvironments: false, connection, services: { tools } });
  t.after(() => harness.dispose());
  harness.setWorkspaceRegistry({ list: () => [{ id: WORKSPACE, sessionIds: [SESSION, PEER_SESSION] }] });
  const agents = new Map();
  const agent = (id = SESSION) => {
    if (!agents.has(id)) agents.set(id, { id, session: { header: { cwd: harness.workspaceDir } } });
    return agents.get(id);
  };
  const call = (action, args = {}, id) => harness.invoke('environment_switch', { action, ...args }, { agent: agent(id) });
  const request = (method, path, body, id = SESSION) => harness.request({
    method, path: '/plugins/ui-testing' + path, body,
    headers: { 'x-ui-testing-scope-version': '1', 'x-ui-testing-session-id': id },
  });
  const panel = (id) => request('GET', '/config?view=panel', undefined, id);
  const config = () => request('GET', '/config?view=global');
  const settings = async (environments) => {
    const { json } = await panel();
    const updated = await request('PUT', '/config', { scope: 'global', expectedRevision: json.revision, patch: { environments } });
    assert.equal(updated.statusCode, 200, updated.json?.error);
    return updated.json;
  };
  const initial = await request('PUT', '/config', { scope: 'global', expectedRevision: 0, patch: { view: 'default' } });
  assert.equal(initial.statusCode, 200, initial.json?.error);
  return { agent, harness, call, panel, config, request, settings };
}

const choiceFor = (listed, id) => listed.value.choices.find((choice) => choice.id === id);

test('included registry filters actual definitions by viewing Agent, environment and activated groups', async t => {
  let registry;
  const tools = {
    include(source) { registry = source; return () => { registry = undefined; }; },
    getRegistration(name, scope) { return name === 'android_type' ? undefined : registry.get(name, scope); },
    register() { throw new Error('register ignores when on this host'); },
  };
  const { agent, settings } = await setup(t, tools);
  await settings({ android: { enabled: true }, 'three-d': { enabled: true } });
  const a = agent(), b = agent(PEER_SESSION);
  const names = who => registry.getAll(who).map(tool => tool.name).sort();
  const select = (who, environment) => registry.get('environment_switch', who).execute({ action: 'select', environment }, { agent: who });
  assert.deepEqual(names(a), ['environment_switch']);
  await select(a, 'android');
  await select(b, 'web');
  const initial = ['android_capabilities', 'android_tools', 'environment_switch'];
  assert.deepEqual(names(a), initial);
  assert.deepEqual(names(b), ['browser_capabilities', 'browser_state', 'browser_tools', 'environment_switch']);
  const result = await registry.get('android_tools', a).execute({ action: 'activate', groups: ['t2'] }, { agent: a });
  assert.ok(result.nextRequestTools.includes('android_tree'));
  assert.ok(!result.nextRequestTools.includes('android_type'));
  assert.deepEqual(names(a), [...initial, 'android_tree', 'android_node_state', 'android_tap', 'android_type',
    'android_scroll', 'android_wait_for', 'android_fill_form', 'android_scroll_until'].sort());
  assert.equal(registry.get('android_tree', b), undefined);
  assert.equal(registry.get('android_input', a), undefined);
  await select(a, 'three-d');
  assert.deepEqual(names(a), ['blender_capabilities', 'blender_tools', 'environment_switch']);
  await select(a, 'android');
  assert.deepEqual(names(a), initial);
});

test('default view exposes the switcher and list/select keep Web unloaded', async (t) => {
  const { harness, agent, call, panel } = await setup(t);
  const before = webHostModuleFacts();
  const admitted = await harness.evaluateAdmission(agent());
  assert.ok(admitted.has('environment_switch'));
  assert.ok(!Object.hasOwn(harness.tools.get('environment_switch').parameters.properties, 'scope'));
  const listed = await call('list');
  assert.equal(listed.ok, true, listed.error?.message);
  assert.equal(listed.value.current.environment, 'default');
  assert.equal(choiceFor(listed, 'default').selectable, true);
  assert.equal(choiceFor(listed, 'web').provider, 'chrome');
  assert.equal(choiceFor(listed, 'web').selectable, true);
  const selected = await call('select', { environment: 'web' });
  assert.equal(selected.ok, true, selected.error?.message);
  assert.equal(selected.value.current.provider, 'chrome');
  const state = await panel();
  assert.equal(state.json.resolved.environment, 'web');
  assert.equal(state.json.readiness, undefined);
  assert.deepEqual(webHostModuleFacts(), before);
  assert.equal(harness.ctx.__internal.plugin.registry.pageCount, 0);
});

test('Agent, panel and admission share a session choice and use the registered workspace', async (t) => {
  const { agent, harness, call, panel, config, request, settings } = await setup(t);
  await settings({ 'three-d': { enabled: true } });
  const peer = await call('select', { environment: 'web' }, PEER_SESSION);
  assert.equal(peer.ok, true, peer.error?.message);

  const selected = await call('select', { environment: 'three-d', expectedRevision: peer.value.revision });
  assert.equal(selected.ok, true, selected.error?.message);
  assert.equal(selected.value.applied, true);
  assert.equal(selected.value.current.provider, 'blender');
  const state = await panel();
  assert.equal(state.statusCode, 200);
  assert.equal(state.json.resolved.environment, 'three-d');
  assert.equal(state.json.resolved.source.workspaceKey, `workspace:${WORKSPACE}`);
  assert.equal(state.json.resolved.source.sessionId, SESSION);
  assert.equal((await panel(PEER_SESSION)).json.resolved.environment, 'web');
  assert.ok((await harness.evaluateAdmission(agent())).has('blender_tools'));
  const activated = await harness.invoke('blender_tools', { action: 'activate', groups: ['project'] }, { agent: agent() });
  assert.equal(activated.ok, true, activated.error?.message);
  assert.ok((await harness.evaluateAdmission(agent())).has('blender_control'));
  assert.ok(!(await harness.evaluateAdmission(agent(PEER_SESSION))).has('blender_control'));
  const { json: written } = await config();
  assert.deepEqual(Object.keys(written.config.workspaces), [`workspace:${WORKSPACE}`]);
  assert.equal(written.config.workspaces[`workspace:${WORKSPACE}`].view, 'three-d');
  assert.equal(written.config.global.view, 'default');

  const changed = await request('POST', '/config/select', { scope: 'session', view: 'web', expectedRevision: state.json.revision });
  assert.equal(changed.statusCode, 200, changed.json?.error);
  assert.equal(changed.json.resolved.environment, 'web');
  assert.equal((await call('list')).value.current.environment, 'web');
  assert.ok(!(await harness.evaluateAdmission(agent())).has('blender_control'));
  const stale = await call('select', { environment: 'three-d', expectedRevision: state.json.revision });
  assert.equal(stale.error?.code, 'CONFIG_CONFLICT');
  const back = await call('select', { environment: 'default' });
  assert.equal(back.value.current.environment, 'default');
  assert.equal((await panel()).json.resolved.environment, 'default');
});

test('panel and Agent inherit the same parent session selection', async (t) => {
  const { harness, call, panel, settings } = await setup(t);
  await settings({ 'three-d': { enabled: true } });
  const parent = 'switch-parent';
  const selected = await call('select', { environment: 'three-d' }, parent);
  assert.equal(selected.ok, true, selected.error?.message);
  harness.setSessions({ get: (id) => ({ header: {
    cwd: harness.workspaceDir, ...(id === SESSION ? { parentSession: parent } : {}),
  } }) });
  const listed = await call('list');
  assert.equal(listed.value.current.source, parent);
  assert.equal((await panel()).json.resolved.environment, 'three-d');
});

test('both entry points reject disabled or unsupported environments before writing', async (t) => {
  const { call, panel, request, settings } = await setup(t);
  await settings({ web: { enabled: false }, windows: { enabled: true } });
  const before = (await panel()).json;
  const listed = await call('list');
  assert.equal(choiceFor(listed, 'web').enabled, false);
  assert.equal(choiceFor(listed, 'web').selectable, false);
  // windows 仍是 planned：可被"启用"表达意图，但不能被选中（没有执行适配器）。
  assert.equal(choiceFor(listed, 'windows').selectable, false);
  for (const [environment, code] of [['web', 'ADAPTER_DISABLED'], ['windows', 'ADAPTER_UNSUPPORTED'], ['chrome', 'INVALID_ARGUMENT']]) {
    const agent = await call('select', { environment });
    const human = await request('POST', '/config/select', { scope: 'session', view: environment });
    assert.equal(agent.error?.code, code);
    assert.equal(human.json.code, code);
  }
  const after = (await panel()).json;
  assert.equal(after.revision, before.revision);
  assert.equal(after.resolved.environment, 'default');
});

test('Web follows the configured implementation and refuses a provider without a driver', async (t) => {
  const { call, panel, request, settings } = await setup(t);
  await settings({ web: { providers: { edge: { enabled: true } } } });
  const selected = await call('select', { environment: 'web' });
  assert.equal(selected.ok, true, selected.error?.message);
  assert.equal(selected.value.current.provider, 'edge');
  assert.deepEqual((await panel()).json.resolved.enabledProviders, ['edge']);
  assert.equal((await call('select', { environment: 'default' })).ok, true);

  await settings({ web: { providers: { firefox: { enabled: true } } } });
  const listed = await call('list');
  assert.equal(choiceFor(listed, 'web').provider, 'firefox');
  assert.equal(choiceFor(listed, 'web').selectable, false);
  assert.equal(choiceFor(listed, 'web').reason, 'provider-unsupported');
  const refused = await call('select', { environment: 'web' });
  assert.equal(refused.error?.code, 'ADAPTER_UNSUPPORTED');
  const human = await request('POST', '/config/select', { scope: 'session', view: 'web' });
  assert.equal(human.json.code, 'ADAPTER_UNSUPPORTED');
  const after = (await panel()).json;
  assert.equal(after.resolved.environment, 'default');
  assert.equal(after.revision, listed.value.current.configRevision);
});
