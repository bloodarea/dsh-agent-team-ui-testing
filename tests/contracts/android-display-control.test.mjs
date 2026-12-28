import test from 'node:test';
import assert from 'node:assert/strict';
import { cleanup, run } from '../../targets/android/display-control.js';

function fixture() {
  const tab = { id: 'target', generation: 2, annotationRevision: 1, shapes: [{}], geometry: { width: 1080 } };
  const settings = new Map([['accelerometer_rotation', '1'], ['user_rotation', '3'], ['density', '420'], ['window_animation_scale', '1.0']]);
  const calls = [];
  const env = { tab, context: { actorSessionId: 'a' }, user: '0', shell: async tokens => {
    calls.push(tokens);
    const [command, op, value, mode, ns, field, arg] = tokens;
    if (command === 'am') return env.user;
    if (command === 'dumpsys') return `Display: mDisplayId=0
      mDisplayFrame=Rect(0, 0 - 1080, 1920)
      mDisplayCutout=DisplayCutout{insets=Rect(0, 70 - 0, 0)}
      InsetsSource: mType=statusBars mFrame=[0,0][1080,80] mVisible=true
      InsetsSource: type=navigationBars frame=[0,1830][1080,1920] visible=false`;
    if (command === 'wm') {
      if (value === undefined) return `Physical ${op}: ${op === 'size' ? '1080x1920' : '440'}\n` + (settings.has(op) ? `Override ${op}: ${settings.get(op)}` : '');
      if (value === 'reset') settings.delete(op);
      else settings.set(op, value);
      return '';
    }
    assert.equal(command, 'settings');
    assert.equal(op, '--user');
    assert.equal(value, env.user);
    assert.ok(ns === 'global' || ns === 'system');
    if (mode === 'get') return settings.get(field) ?? 'null';
    if (env.deny === field) return 'Permission denied';
    if (mode === 'delete') settings.delete(field);
    else settings.set(field, arg);
    return '';
  } };
  const invoke = (action, args) => run(`screen.${action}`, { tabId: tab.id, generation: 2, ...args }, env);
  return { tab, settings, calls, env, invoke };
}

test('screen inspection distinguishes overrides and cutout from visible bars', async () => {
  const { invoke, calls } = fixture();
  const { settings, windows } = await invoke('display.inspect');
  assert.deepEqual(settings.size, { physical: '1080x1920', value: null });
  assert.deepEqual(settings.density, { physical: '440', value: '420' });
  assert.deepEqual(windows.cutoutSafeFrame, [0, 70, 1080, 1920]);
  assert.deepEqual(windows.estimatedContentFrame, [0, 80, 1080, 1920]);
  assert.deepEqual(windows.sources.map(source => source.visible), [true, false]);
  assert.ok(calls.every(t => !t.includes('put') && !t.includes('delete')));
});

test('screen changes invalidate geometry and restore first originals including unset keys', async () => {
  const { invoke, tab, settings } = fixture();
  const original = new Map(settings);
  await invoke('display.apply', { rotation: 90, density: 300, size: { width: 800, height: 1600 }, fontScale: 1.4, stayAwake: true });
  assert.equal(settings.get('user_rotation'), '1');
  assert.equal(settings.get('accelerometer_rotation'), '0');
  assert.equal(settings.get('size'), '800x1600');
  assert.equal(tab.geometry, null);
  assert.deepEqual(tab.shapes, []);
  const change = await invoke('display.apply', { density: 450, fontScale: 2 });
  assert.equal(change.original.fontScale, null);
  assert.equal(change.original.density, '420');
  await invoke('display.restore');
  assert.deepEqual(settings, original);
  assert.deepEqual(await invoke('display.restore'), { restored: {} });
});

test('motion write verification rolls back partial update and preserves prior restore point', async () => {
  const { invoke, env, settings } = fixture();
  await invoke('motion.apply', { windowScale: 2 });
  env.deny = 'transition_animation_scale';
  await assert.rejects(invoke('motion.apply', { windowScale: 0, transitionScale: 3 }), { code: 'ANDROID_SCREEN_VERIFY' });
  assert.equal(settings.get('window_animation_scale'), '2');
  assert.deepEqual((await invoke('motion.inspect')).pendingRestore, ['windowScale']);
  env.deny = 'window_animation_scale';
  await assert.rejects(invoke('motion.restore'), { code: 'ANDROID_SCREEN_RESTORE_FAILED' });
  env.deny = null;
  await invoke('motion.restore');
  assert.equal(settings.get('window_animation_scale'), '1.0');
});

test('screen controls reject stale, invalid and cross-owner changes and restore both groups at retirement', async () => {
  const { env, invoke, settings } = fixture();
  const original = new Map(settings);
  await assert.rejects(invoke('display.apply', { rotation: 90, autoRotate: true }), { code: 'INVALID_ARGUMENT' });
  await assert.rejects(invoke('display.apply', { density: 32 }), { code: 'INVALID_ARGUMENT' });
  await assert.rejects(invoke('display.apply', { generation: 1, rotation: 0 }), { code: 'GENERATION_MISMATCH' });
  await invoke('display.apply', { density: 480 });
  await invoke('motion.apply', { animatorScale: 0 });
  env.user = '1';
  await assert.rejects(invoke('display.restore'), { code: 'ANDROID_BUSY' });
  env.user = '0';
  env.context.actorSessionId = 'b';
  await assert.rejects(invoke('motion.apply', { windowScale: 0 }), { code: 'ANDROID_BUSY' });
  await assert.rejects(invoke('display.restore'), { code: 'ANDROID_BUSY' });
  await cleanup(env);
  assert.deepEqual(settings, original);
});
