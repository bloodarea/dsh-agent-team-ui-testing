import test from 'node:test';
import assert from 'node:assert/strict';
import { createAndroidRuntime } from '../../targets/android/runtime.js';
import { createAndroidTools, PAGE_ACTIONS } from '../../targets/android/tools.js';

test('Android runtime binds adapters, timeline and page actions to the selected owner and generation', async t => {
  const device = { id: 'phone', physicalId: 'physical', transportId: '7', serial: 'usb' };
  const context = { sessionId: 'root', workspaceKey: 'w', actor: 'agent', actorSessionId: 'a' };
  const runtime = createAndroidRuntime({ devices: { list: async () => ({ devices: [device] }), connect: async () => ({ device }), remove: async () => ({}), verify: async () => device },
    adb: { shell(serial, tokens, options) { assert.equal(serial, 'usb'); assert.equal(options.transportId, '7'); return 'ok'; } },
    visual: { drop() {}, dispose() {}, execute(action, args, ctx, capture, env) {
      if (action === 'vision.act') return env.perform(() => assert.fail('write reached device'));
      return capture();
    } },
    structure: async (action, args, execute, signal, env) => {
      assert.equal(await env.shell(['test']), 'ok');
      for (let i = 0; i < 513; i++) env.emit('network', { at: 500 + i, traceId: String(i) });
      return {};
    },
    operations: { async execute(_, action, args) {
      if (action === 'frame') { assert.equal(args.withIdentity, true); return { width: 20, height: 30, png: Buffer.from('sample') }; }
      assert.equal(action, 'cleanup');
    } } });
  t.after(() => runtime.dispose());
  const call = (action, args = {}, actorSessionId = 'a') => runtime.request(action, args, { ...context, actorSessionId });
  const { tabs: [tab] } = await call('state');
  await call('device.connect', { id: device.id, tabId: tab.id });
  const { definitions } = createAndroidTools({ invoke: (action, args) => call(action, args), deliverCapture: result => ({ ...result, delivered: !!result.png }) });
  const invoke = (name, args) => definitions.find(d => d.name === name).execute(args);
  const frame = await invoke('android_screenshot', {});
  assert.equal(frame.delivered, true);
  assert.equal(frame.geometryVersion, 1);
  await call('structure.tree');
  const result = await invoke('android_dynamic_correlate', { traceId: '512', fromMs: 1012, toMs: 1012 });
  assert.equal(result.dropped, 1);
  assert.equal(result.events[0].seq, 513);
  assert.equal((await call('dynamic.correlate', {}, 'b')).total, 0);
  await call('control', { action: 'acquire' });
  for (const action of PAGE_ACTIONS) {
    await assert.rejects(call(action, {}, 'b'), { code: 'ANDROID_BUSY' }, action);
  }
  await call('device.remove', { id: device.id });
  await call('device.connect', { id: device.id, tabId: tab.id });
  assert.equal((await call('dynamic.correlate')).total, 0);
});
