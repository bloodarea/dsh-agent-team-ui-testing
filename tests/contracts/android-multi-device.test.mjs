import test from 'node:test';
import assert from 'node:assert/strict';
import { createAndroidRuntime } from '../../targets/android/runtime.js';

function fixture(t) {
  const device = { id: 'd', serial: 'emu', transportId: '7', auth: 'authorized', mode: 'emulator' };
  const inventory = [device];
  const calls = [];
  const runtime = createAndroidRuntime({ devices: { list: async () => ({ devices: inventory }), connect: async () => ({ device }) },
    adb: { shell: async (serial, tokens, opts) => { calls.push([serial, tokens, opts.transportId]); return '1\n'; } },
    operations: { execute: async () => ({}) }, visual: { drop() {}, dispose() {} } });
  t.after(() => runtime.dispose());
  const call = (action, args = {}, context = {}) => runtime.request(action, args,
    { workspaceKey: 'w', sessionId: 's', actorSessionId: 'a', actor: 'agent', ...context });
  return { call, calls, inventory, device };
}

test('device.wait checks only authorized matching transports and distinguishes timeout from cancellation', async t => {
  const { call, calls, inventory, device } = fixture(t);
  inventory.unshift({ ...device, auth: 'unauthorized', transportId: '4' });
  assert.equal((await call('device.wait', { mode: 'emulator', id: 'd', bootCompleted: true })).ready, true);
  assert.deepEqual(calls, [['emu', ['getprop', 'sys.boot_completed'], '7']]);
  assert.equal((await call('device.wait', { id: 'other', timeoutMs: 15 })).timedOut, true);
  const controller = new AbortController();
  const waiting = call('device.wait', { mode: 'wifi' }, { signal: controller.signal });
  await call('tab.add');
  controller.abort();
  await assert.rejects(waiting, { code: 'ABORTED' });
});

test('summary retains missing targets and history records observed transitions and close', async t => {
  const { call, inventory, device } = fixture(t);
  await call('device.connect', { id: 'd' });
  inventory.pop();
  const summary = await call('device.summary');
  assert.equal(summary.devices[0].auth, 'offline');
  assert.equal(summary.available, 0);
  inventory.push(device);
  assert.equal((await call('device.summary')).available, 1);
  await call('tab.close');
  assert.deepEqual((await call('device.history')).events.map(e => e.kind), ['connected', 'disconnected', 'reconnected', 'closed']);
  assert.deepEqual((await call('device.history', {}, { sessionId: 'other' })).events, []);
});

test('read-only selection is specific to each agent and can be released', async t => {
  const { call } = fixture(t);
  const { activeTabId: tabId } = await call('device.connect', { id: 'd' });
  assert.equal((await call('tab.select', { tabId, readOnly: true })).readOnly, true);
  assert.equal((await call('tab.list', {}, { actorSessionId: 'other' })).readOnly, false);
  assert.equal((await call('device.summary')).devices[0].readOnly, true);
  await assert.rejects(call('tab.close', { tabId }), { code: 'ANDROID_READ_ONLY' });
  await assert.rejects(call('device.connect', { tabId, id: 'd' }), { code: 'ANDROID_READ_ONLY' });
  assert.equal((await call('tab.select', { tabId, readOnly: false })).readOnly, false);
});

test('takeover history records local identities only', async t => {
  const { call } = fixture(t);
  await call('device.connect', { id: 'd' });
  const other = { actor: 'human', sessionId: 'other' };
  const { tabs: [tab] } = await call('state', {}, other);
  const args = { tabId: tab.id, generation: tab.generation, id: 'd' };
  assert.equal((await call('device.summary', {}, other)).devices[0].tabId, null);
  const { takeoverToken } = await call('device.connect', args, other);
  await call('device.connect', { ...args, takeoverToken }, other);
  const lost = (await call('device.history')).events.at(-1);
  assert.equal(lost.kind, 'taken-over');
  assert.notEqual(lost.tabId, tab.id);
  assert.equal((await call('device.history', {}, other)).events[0].kind, 'takeover');
});
