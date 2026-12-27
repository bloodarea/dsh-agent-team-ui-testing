import test from 'node:test';
import assert from 'node:assert/strict';
import { createAndroidRuntime } from '../../targets/android/runtime.js';

test('Android takeover requires human consent and only one competing confirmation wins', async t => {
  const device = { id: 'phone', physicalId: 'physical', transportId: '1' };
  const actions = [];
  const runtime = createAndroidRuntime({ devices: { list: async () => ({ devices: [device] }), connect: async () => ({ device }) },
    visual: { drop() {}, dispose() {} }, operations: { execute: async (_, action) => actions.push(action) } });
  t.after(() => runtime.dispose());
  const call = (sessionId, action, args = {}, actor = 'human') => runtime.request(action, args, { sessionId, workspaceKey: 'ws', actor });
  const target = ({ tabs: [tab] }) => ({ id: device.id, tabId: tab.id, generation: tab.generation });
  const initial = await call('a', 'device.connect', target(await call('a', 'state')));
  const old = target(initial);
  const contenders = await Promise.all(['b', 'c'].map(async session => {
    const args = target(await call(session, 'state'));
    const { takeoverToken } = await call(session, 'device.connect', args);
    assert.ok(takeoverToken);
    return { session, args: { ...args, takeoverToken } };
  }));
  assert.deepEqual(target(await call('a', 'state')), old);
  assert.deepEqual(actions, []);
  await assert.rejects(call('b', 'device.connect', contenders[0].args, 'agent'), { code: 'FORBIDDEN' });
  const results = await Promise.allSettled(contenders.map(({ session, args }) => call(session, 'device.connect', args)));
  assert.equal(results.filter(r => r.status === 'fulfilled').length, 1);
  assert.equal(results.find(r => r.status === 'rejected').reason.code, 'GENERATION_MISMATCH');
  assert.equal(results.find(r => r.status === 'fulfilled').value.tabs[0].deviceId, device.id);
  assert.deepEqual(actions, ['cleanup']);
  assert.equal((await call('a', 'state')).tabs[0].deviceId, null);
  await assert.rejects(call('a', 'input', old), { code: 'GENERATION_MISMATCH' });
});
