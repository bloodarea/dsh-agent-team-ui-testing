import assert from 'node:assert/strict';
import test from 'node:test';
import { createAndroidRuntime } from '../../targets/android/runtime.js';

test('Android runtime refreshes an enumerated transport without dropping the binding', async t => {
  const physicalId = 'android_a5def7f991bbff106d506e229abdb171';
  const saved = { id: 'device_saved', name: 'SM-S9210', endpoint: '127.0.0.1:16384', serial: '127.0.0.1:16384',
    mode: 'emulator', transport: '模拟器', transportId: '4', physicalId, channel: 'adb', auth: 'authorized',
    saved: true, version: '12', aliases: ['127.0.0.1:16384', 'emulator-5554'] };
  const live = { id: 'device_live', name: 'SM-S9210', endpoint: 'emulator-5554', serial: 'emulator-5554',
    mode: 'emulator', transport: '模拟器', transportId: '1', physicalId, channel: 'adb', auth: 'authorized',
    saved: false, version: '12', aliases: ['127.0.0.1:16384', 'emulator-5554'] };
  let reenumerated = false;
  let remembered = null;
  const seen = [];
  const runtime = createAndroidRuntime({
    devices: {
      async list() {
        if (!reenumerated) return { devices: [saved] };
        if (!remembered) return { devices: [{ ...saved, auth: 'offline', transportId: null }, live] };
        return { devices: [{ ...saved, serial: live.serial, transportId: live.transportId, auth: 'authorized',
          aliases: live.aliases }] };
      },
      async connect() { return { device: saved }; },
      async verify(device) {
        return reenumerated ? { ...device, serial: live.serial, transportId: live.transportId,
          aliases: live.aliases, auth: 'authorized' } : device;
      },
      async remember(_scope, device) { remembered = device; },
      async remove() { return {}; },
    },
    visual: { drop() {}, dispose() {} },
    operations: { async execute(device, action) {
      if (action === 'cleanup') return {};
      assert.equal(action, 'status');
      seen.push(device.transportId);
      return { package: 'test.demo', activity: 'test.demo/.Main' };
    } },
  });
  t.after(() => runtime.dispose());
  const context = { sessionId: 'root', workspaceKey: 'ws', actor: 'agent', actorSessionId: 'agent' };
  const call = (action, args = {}) => runtime.request(action, args, context);
  const initial = await call('state');
  const tab = initial.tabs[0];
  const connected = await call('device.connect', { id: saved.id, tabId: tab.id });
  const generation = connected.tabs[0].generation;
  reenumerated = true;
  const recovered = await call('state');
  assert.equal(recovered.tabs[0].deviceId, saved.id);
  assert.equal(recovered.tabs[0].generation, generation);
  assert.equal(remembered.physicalId, physicalId);
  assert.deepEqual(remembered.aliases, live.aliases);
  const bound = recovered.devices.find(device => device.id === saved.id);
  assert.equal(bound.auth, 'authorized');
  assert.equal(bound.transportId, '1');
  const status = await call('status');
  assert.equal(status.package, 'test.demo');
  assert.deepEqual(seen, ['1']);
});
