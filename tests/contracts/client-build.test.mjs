import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { runInNewContext } from 'node:vm';
import { createHarness, createFakeConnectionService } from '../acceptance/harness.mjs';

const manifest = JSON.parse(readFileSync(new URL('../../package.json', import.meta.url), 'utf8'));

test('client build stamp ships in the package and is served only to the GUI owner', async t => {
  assert.ok(manifest.files.includes('dist/client-build.json'));
  const { buildId } = JSON.parse(readFileSync(new URL('../../dist/client-build.json', import.meta.url), 'utf8'));
  let id = 'owner';
  const harness = await createHarness({ name: 'client-build', connection: createFakeConnectionService({
    admit: () => ({ peer: { id } }), browserPeer: { id },
  }) });
  t.after(() => harness.dispose());
  const read = () => harness.request({ method: 'GET', path: '/plugins/ui-testing/client-build' });
  assert.equal((await read()).json.clientBuild, buildId);
  id = 'guest';
  assert.equal((await read()).statusCode, 403);
});

test('shell detects rebuilds while idle, on return and after disconnection, without forced reload', async () => {
  const source = readFileSync(new URL('../../dist/client.js', import.meta.url), 'utf8');
  const { buildId } = JSON.parse(readFileSync(new URL('../../dist/client-build.json', import.meta.url), 'utf8'));
  let factory, notice, effect, tick, reloads = 0, calls = 0, current = buildId;
  const listeners = new Map();
  const events = {
    addEventListener: (key, fn) => listeners.set(key, fn),
    removeEventListener: (key, fn) => { if (listeners.get(key) === fn) listeners.delete(key); },
  };
  const document = { ...events, visibilityState: 'visible' };
  runInNewContext(source, {
    window: { ...events, __ModuleLoader__: { load: entry => { factory = entry.factory; } }, location: { reload: () => reloads++ } },
    document, AbortController, setTimeout, clearTimeout,
    setInterval: fn => { tick = fn; return 42; }, clearInterval: id => { assert.equal(id, 42); tick = null; },
    fetch: async (url, options) => {
      calls++;
      assert.equal(url, '/plugins/ui-testing/client-build');
      assert.equal(options.cache, 'no-store');
      if (!current) throw new Error('offline');
      return { ok: true, json: async () => ({ clientBuild: current }) };
    },
  });
  const states = [];
  let cursor;
  const plugin = factory(() => ({
    createElement: (type, props, ...children) => ({ type, props, children }),
    useState() { const index = cursor++; return [states[index], value => { states[index] = value; }]; },
    useEffect(fn) { effect = fn; },
  }));
  plugin.apply({ slots: { inject: (_, fn) => fn(), register(slot, component) {
    if (slot.id === 'ui-testing.client-build') notice = component;
  } } });
  const render = () => { cursor = 0; return notice(); };
  render();
  const dispose = effect();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(render(), null);
  assert.equal(states[0], buildId);
  document.visibilityState = 'hidden';
  await tick();
  assert.equal(calls, 1);
  document.visibilityState = 'visible';
  current = '111111111111';
  await listeners.get('visibilitychange')();
  assert.equal(render().props.role, 'alert');
  current = null;
  await tick();
  render().children[2].props.onClick();
  assert.equal(render(), null);
  current = '222222222222';
  await listeners.get('online')();
  assert.equal(reloads, 0);
  render().children[1].props.onClick();
  assert.equal(reloads, 1);
  current = buildId;
  await tick();
  assert.equal(render(), null);
  dispose();
  assert.equal(tick, null);
  assert.equal(listeners.size, 0);
});

test('the current source builds the client artifact exported for DSH', () => {
  const build = new URL('../../scripts/build-client.mjs', import.meta.url);
  execFileSync(process.execPath, [fileURLToPath(build), '--check'], { stdio: 'pipe' });

  const entry = import.meta.resolve(`${manifest.name}/client`);
  const source = readFileSync(new URL(entry), 'utf8');
  const entries = [];
  runInNewContext(source, {
    window: { __ModuleLoader__: { load: (descriptor) => entries.push(descriptor) } },
  }, { filename: fileURLToPath(entry) });
  assert.equal(entries.length, 1);
  assert.equal(entries[0].id, manifest.name);

  const plugin = entries[0].factory((id) => {
    if (id === 'react') return { createElement() {} };
    if (id === 'react-dom') return {};
    assert.fail(`Unexpected client dependency ${id}`);
  });
  const slots = [];
  plugin.apply({
    slots: {
      inject: (_name, register) => register(),
      register: ({ name, key }, component) => {
        assert.equal(typeof component, 'function');
        slots.push(name === 'tool.call.toolview' ? key : name);
      },
    },
  });
  assert.deepEqual(slots, [
    'browser_screenshot', 'browser_vision_image', 'browser_vision_compare',
    'android_screenshot', 'android_vision_image', 'android_vision_compare', 'android_vision_act',
    'android_vision_check', 'android_evidence', 'blender_capture', 'blender_job',
    'main', 'settings.section', 'shell.overlay', 'shell.overlay', 'sidebar.panellist.actions', 'sidebar.right.pane.tab',
  ]);
});
