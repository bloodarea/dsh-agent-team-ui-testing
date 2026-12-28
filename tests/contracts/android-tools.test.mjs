import assert from 'node:assert/strict';
import { setTimeout as sleep } from 'node:timers/promises';
import test from 'node:test';
import { ANDROID_DISCOVERY_TOOLS, ANDROID_TOOL_GROUPS, createToolDisclosure } from '../../integration/tool-disclosure.js';
import { executeAndroidStructure } from '../../targets/android/structure.js';
import { createAndroidTools, PAGE_ACTIONS } from '../../targets/android/tools.js';

test('Android discovery is additive, dependency-aware, and scoped to the Agent and active environment', () => {
  const admitted = new Set(['environment_switch', ...ANDROID_DISCOVERY_TOOLS,
    ...Object.values(ANDROID_TOOL_GROUPS).flatMap(group => group.tools)]);
  let environment = 'android';
  const disclosure = createToolDisclosure({ snapshotForAgent: () => ({ environment }), environmentAdmitted: (_, name) => admitted.has(name),
    scopeVisible: (_, name) => admitted.has(name) });
  const first = { id: 'lead' };
  const second = { id: 'member' };
  assert.deepEqual(disclosure.status(first).nextRequestTools, ['android_tools', 'android_capabilities', 'environment_switch']);
  assert.equal(disclosure.disclosed(first, 'browser_tools'), false);
  assert.deepEqual(disclosure.execute({ action: 'activate', groups: ['t3'] }, first).selected, ['p0', 't3']);
  assert.deepEqual(disclosure.execute({ action: 'activate', groups: ['t2'] }, first).selected, ['p0', 't2', 't3']);
  assert.deepEqual(disclosure.status(second).selected, []);
  assert.equal(disclosure.disclosed(first, 'android_tree'), true);
  assert.equal(disclosure.disclosed(second, 'android_tree'), false);
  assert.deepEqual(disclosure.execute({ action: 'reset' }, first).selected, []);
  environment = 'web';
  assert.equal(disclosure.disclosed(first, 'android_tools'), false);
  assert.equal(disclosure.disclosed(first, 'browser_tools'), true);
});

test('Optional group dependencies gate catalog availability, activation and disclosed tools', () => {
  const admitted = new Set(['environment_switch', ...ANDROID_DISCOVERY_TOOLS,
    ...Object.values(ANDROID_TOOL_GROUPS).flatMap(group => group.tools)]);
  let nativeReady = false;
  const dependency = () => nativeReady
    ? { available: true }
    : { available: false, reason: 'Frida 可选依赖未就绪：Host Python 缺少 frida',
      missing: ['host-python-frida'], next: '请用户安装 frida 或提供 frida-server' };
  const disclosure = createToolDisclosure({
    snapshotForAgent: () => ({ environment: 'android' }),
    environmentAdmitted: (_, name) => admitted.has(name),
    scopeVisible: (_, name) => admitted.has(name),
    groupAvailability: (id) => id === 'native' ? dependency() : { available: true },
    ErrorClass: class extends Error {
      constructor(code, message, details) { super(message); this.code = code; this.details = details; }
    },
  });
  const agent = { id: 'lead' };
  let status = disclosure.status(agent);
  let native = status.catalog.find(group => group.id === 'native');
  assert.equal(native.available, false);
  assert.match(native.reason, /Frida/);
  assert.deepEqual(native.missing, ['host-python-frida']);
  assert.equal(status.nextRequestTools.includes('android_memory_search'), false);
  assert.throws(() => disclosure.execute({ action: 'activate', groups: ['native'] }, agent),
    error => error.code === 'TOOL_DISCLOSURE_UNAVAILABLE' && /Frida/.test(error.message)
      && error.details?.missing?.[0] === 'host-python-frida');
  disclosure.execute({ action: 'activate', groups: ['p0'] }, agent);
  status = disclosure.status(agent);
  assert.equal(status.nextRequestTools.includes('android_memory_search'), false);
  nativeReady = true;
  status = disclosure.status(agent);
  native = status.catalog.find(group => group.id === 'native');
  assert.equal(native.available, true);
  assert.equal('reason' in native, false);
  assert.equal(disclosure.execute({ action: 'activate', groups: ['native'] }, agent).selected.includes('native'), true);
  assert.equal(disclosure.disclosed(agent, 'android_memory_search'), true);
  nativeReady = false;
  status = disclosure.status(agent);
  assert.equal(status.nextRequestTools.includes('android_memory_search'), false);
  assert.equal(disclosure.disclosed(agent, 'android_memory_search'), false);
});

test('Android definitions match disclosure and reject fields from other actions before dispatch', async () => {
  const calls = [];
  const png = Buffer.from([1]);
  const { definitions, operations } = createAndroidTools({
    invoke(action, args, exec) {
      calls.push({ action, args, exec });
      return action === 'screenshot' ? { png, frameId: 'frame-a' } : { ok: true };
    },
    disclosure: () => ({ status: agent => ({ agent: agent.id }), execute: (args, agent) => ({ ...args, agent: agent.id }) }),
    deliverCapture: value => ({ frameId: value.frameId, imageConsumed: value.png === png }),
  });
  const published = [...ANDROID_DISCOVERY_TOOLS, ...Object.values(ANDROID_TOOL_GROUPS).flatMap(group => group.tools)];
  assert.deepEqual(definitions.map(tool => tool.name).sort(), published.sort());
  assert.deepEqual(Object.keys(operations).sort(), published);
  const execute = (name, args) => definitions.find(definition => definition.name === name).execute(args, { agent: { id: 'agent-a' } });
  await assert.rejects(execute('android_input', { kind: 'tap', x: 1, y: 2 }), { code: 'INVALID_ARGUMENT' });
  await assert.rejects(execute('android_motion_session', { action: 'status', durationMs: 1000 }), { code: 'INVALID_ARGUMENT' });
  await assert.rejects(execute('android_logcat', { foregroundOnly: false }), { code: 'INVALID_ARGUMENT' });
  await assert.rejects(execute('android_devices', { action: 'connect', host: '192.0.2.1' }), { code: 'INVALID_ARGUMENT' });
  assert.deepEqual(calls, []);
  assert.equal(operations.android_input.executionClassFor({ kind: 'tap' }), 'page');
  assert.equal(operations.android_motion_session.executionClassFor({ action: 'status' }), 'readOnly');
  assert.deepEqual(await execute('android_capabilities', {}), { ok: true, disclosure: { agent: 'agent-a' } });
  assert.deepEqual(await execute('android_screenshot', { tabId: 'tab1' }), { frameId: 'frame-a', imageConsumed: true });
  const attachment = { id: 'attachment-a' };
  const screenshotOutput = definitions.find(definition => definition.name === 'android_screenshot').output;
  assert.deepEqual(screenshotOutput.render({}, { frameId: 'frame-a', attachment }), [
    { type: 'image', attachment }, { type: 'text', text: '{"frameId":"frame-a"}' },
  ]);
  await execute('android_network', { action: 'events', limit: 12 });
  assert.equal(calls.at(-1).action, 'network.events');
  assert.deepEqual(calls.at(-1).args, { limit: 12 });
  await execute('android_input', { kind: 'swipe', x: 1, y: 2, x2: 3, y2: 4, frameWidth: 10, frameHeight: 20 });
  assert.equal(calls.at(-1).action, 'input');
  assert.equal(calls.at(-1).args.kind, 'swipe');
});

test('extended Android actions preserve write gates, action variants and image delivery', async () => {
  const calls = [];
  const { definitions, operations } = createAndroidTools({
    invoke(action, args) {
      calls.push([action, args]);
      return action === 'evidence.read' ? { png: Buffer.from([1]), format: 'jpeg' } : { ok: true };
    },
    deliverCapture: ({ format }) => ({ attachment: { id: format } }),
  });
  const tools = Object.fromEntries(definitions.map(tool => [tool.name, tool]));
  for (const [group, { tools: names }] of Object.entries(ANDROID_TOOL_GROUPS)) {
    for (const name of names) assert.equal(operations[name].capability, `android.${group}`);
  }
  for (const write of ['http.restore', 'vision.act', 'structure.fill', 'gesture.multi', 'sdk.runtime.set',
    'screen.display.apply', 'diag.trace.perfetto', 'annotation.write', 'motion.start']) assert.ok(PAGE_ACTIONS.has(write), write);
  assert.equal(PAGE_ACTIONS.has('dynamic.correlate'), false);
  const clear = { action: 'clear', expectedRevision: 0, geometryVersion: 1, leaseId: 'own' };
  await tools.android_annotation.execute(clear);
  assert.deepEqual(calls.at(-1), ['annotation.write', clear]);
  await tools.android_tabs.execute({ action: 'select', tabId: 'a', readOnly: true });
  assert.deepEqual(calls.at(-1), ['tab.select', { tabId: 'a', readOnly: true }]);
  await tools.android_devices.execute({ action: 'wait', timeoutMs: 120000 });
  await assert.rejects(tools.android_devices.execute({ action: 'wait', timeoutMs: 120001 }), { code: 'INVALID_ARGUMENT' });
  await tools.android_dynamic_correlate.execute({ traceId: 'trace' });
  assert.deepEqual(calls.at(-1), ['dynamic.correlate', { traceId: 'trace' }]);
  assert.match(tools.android_vision_check.parameters.properties.tolerance.description, /32767/);
  await assert.rejects(tools.android_vision_check.execute({ action: 'color', frameId: 'a', color: [1, 2, 3], tolerance: 256 }),
    { code: 'INVALID_ARGUMENT' });
  const value = await tools.android_evidence.execute({ action: 'read', path: 'capture.jpg' });
  assert.deepEqual(tools.android_evidence.output.render({}, value)[0], { type: 'image', attachment: { id: 'jpeg' } });
});

const resourceId = 'org.dsh.android.companion:id/control';
const selector = { resourceId };
const testApp = 'org.dsh.android.companion';
const baseNode = { id: '1', package: testApp, resourceId, bounds: [-4, 10, 20, 30], enabled: true,
  clickable: true, visibleToUser: true };
const tree = (nodes, extra) => ({ nodes, package: testApp, width: 100, height: 200, availability: 'available', ...extra });

test('structure validates a fresh unique node and refuses uncertain or cross-package input', async () => {
  const inputs = [];
  let observed = tree([baseNode], { rotation: 1 });
  const execute = async (action, args) => {
    if (action === 'tree') return observed;
    inputs.push(args);
    return { ok: true, dispatched: true };
  };
  const result = await executeAndroidStructure('structure.tap', { selector, tabId: 'tab-a', generation: 1 }, execute);
  assert.deepEqual(result.visibleBounds, [0, 10, 20, 30]);
  assert.deepEqual(inputs.pop(), { kind: 'tap', x: 10, y: 20, frameWidth: 100, frameHeight: 200, frameRotation: 1, expectedPackage: testApp });

  observed = tree([baseNode, { ...baseNode, id: '2', visibleToUser: false }]);
  await assert.rejects(executeAndroidStructure('structure.tap', { selector }, execute), { code: 'ANDROID_NODE_AMBIGUOUS' });
  const page = await executeAndroidStructure('structure.tree', { selector, limit: 1, offset: 1 }, execute);
  assert.equal(page.matched, 2);
  assert.equal(page.nodes[0].id, '2');
  assert.equal(page.nextOffset, null);

  observed = tree([baseNode], { permission: true });
  await assert.rejects(executeAndroidStructure('structure.tap', { selector }, execute), { code: 'ANDROID_NODE_NOT_INTERACTABLE' });
  observed = tree([{ ...baseNode, package: 'another.app' }]);
  await assert.rejects(executeAndroidStructure('structure.tap', { selector }, execute), { code: 'ANDROID_NODE_NOT_INTERACTABLE' });
  observed = tree([{ ...baseNode, editable: true, focused: true, isPassword: null }]);
  await assert.rejects(executeAndroidStructure('structure.type', { selector, text: 'test' }, execute), { code: 'ANDROID_NODE_NOT_INTERACTABLE' });
  assert.deepEqual(inputs, []);
  observed = tree([{ ...baseNode, editable: true, focused: true, isPassword: false }]);
  await executeAndroidStructure('structure.type', { selector, text: 'test' }, execute);
  assert.deepEqual(inputs, [{ kind: 'text', text: 'test', expectedPackage: testApp }]);
});

test('structure wait applies its deadline to acquisition and honours external cancellation', async () => {
  let polls = 0;
  const readChanging = async () => tree([baseNode], { availability: ++polls > 1 ? 'available' : 'partial' });
  const observed = await executeAndroidStructure('structure.wait', { selector, timeoutMs: 1000, pollMs: 100 }, readChanging);
  assert.equal(observed.polls, 2);
  assert.equal(observed.node.id, '1');

  const slowRead = async (_, __, signal) => sleep(5000, undefined, { signal });
  await assert.rejects(executeAndroidStructure('structure.wait', { selector, timeoutMs: 250 }, slowRead), { code: 'ANDROID_WAIT_TIMEOUT' });
  const controller = new AbortController();
  const reading = executeAndroidStructure('structure.wait', { selector, timeoutMs: 1000 }, slowRead, controller.signal);
  controller.abort();
  await assert.rejects(reading, { code: 'ANDROID_ABORTED' });
});
