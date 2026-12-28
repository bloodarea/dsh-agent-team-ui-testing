import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';
import { setImmediate as settle } from 'node:timers/promises';

const actions = readFileSync(new URL('../../client/panel/actions.js', import.meta.url), 'utf8');
const source = actions.slice(0, actions.indexOf('function changeFit'))
  + actions.slice(actions.indexOf('const [androidSyncError'), actions.indexOf('function androidViewBody'));
const doc = revision => ({ geometryVersion: 1, revision, shapes: [{ id: `agent-${revision}` }] });

function mount(t) {
  const timers = new Map();
  const window = Object.assign(new EventTarget(), {
    setTimeout(fn, ms) { timers.set(fn, ms); return fn; },
    clearTimeout(fn) { timers.delete(fn); },
  });
  const document = Object.assign(new EventTarget(), { visibilityState: 'visible' });
  const refs = Array.from({ length: 5 }, () => ({ current: { active: false } }));
  const state = {
    calls: [], error: '', window, document, edit: refs[2].current,
    fire(ms) {
      const fn = [...timers.keys()].find(key => timers.get(key) === ms);
      assert.ok(fn, `expected ${ms}ms timer`);
      timers.delete(fn);
      fn();
      return settle();
    },
  };
  const androidAnnotationRef = { current: null };
  const context = {
    AbortController, DOMException, window, document, androidAnnotationRef, androidView: true, visible: true,
    androidTarget: { tabId: 'android', generation: 1 },
    annotMoveRef: refs[0], annotGestureRef: refs[1], annotEditRef: refs[2], annotEraseRef: refs[3], annotMarqueeRef: refs[4],
    annotCancelTransient() { refs.forEach(ref => { ref.current.active = false; }); },
    annotNormalize: () => ({ shapes: state.shapes }),
    annotValidateAndroidShapes(shapes) { if (!Array.isArray(shapes)) throw new Error('invalid shapes'); },
    annotApplyImported(shapes) { state.shapes = shapes; },
    androidBackend: {
      request(action, args, signal) {
        // Deliberately ignore aborts to exercise late responses and deadline recovery.
        return new Promise((resolve, reject) => state.calls.push({ action, args, signal, resolve, reject }));
      },
    },
    React: {
      useState: value => [value, error => { state.error = error; }],
      useEffect(fn) { state.unmount = fn(); },
    },
  };
  vm.runInNewContext(source, context);
  state.entry = androidAnnotationRef.current;
  state.publish = context.androidAnnotationPublish;
  t.after(async () => { state.unmount(); await settle(); assert.equal(timers.size, 0); });
  return state;
}

test('focus replaces hung reads, late replies are ignored and timeout retries recover at the same revision', async t => {
  const s = mount(t);
  s.window.dispatchEvent(new Event('focus'));
  assert.equal(s.calls[0].signal.aborted, true);
  s.calls[1].resolve(doc(8));
  await settle();
  s.calls[0].resolve(doc(7));
  await settle();
  assert.equal(s.entry.revision, 8);
  await s.fire(1000);
  await s.fire(8000);
  assert.match(s.error, /超时/);
  await s.fire(1000);
  s.calls.at(-1).resolve(doc(8));
  await settle();
  assert.equal(s.error, '');
  assert.equal(s.shapes[0].id, 'agent-8');
});

test('invalid shapes never advance revision, active edits defer adoption until explicit recovery', async t => {
  const s = mount(t);
  s.calls[0].resolve(doc(7));
  await settle();
  s.document.dispatchEvent(new Event('visibilitychange'));
  s.calls.at(-1).resolve({ ...doc(8), shapes: null });
  await settle();
  assert.equal(s.error, 'invalid shapes');
  assert.equal(s.entry.revision, 7);
  s.edit.active = true;
  s.entry.retry();
  s.calls.at(-1).resolve(doc(8));
  await settle();
  assert.equal(s.edit.active, true);
  assert.equal(s.entry.cancelOnRetry, true);
  assert.equal(s.entry.revision, 7);
  s.entry.retry();
  s.calls.at(-1).resolve(doc(8));
  await settle();
  assert.equal(s.edit.active, false);
  assert.equal(s.entry.revision, 8);
  assert.equal(s.error, '');
});

test('timed-out write re-reads Host without replaying a stale snapshot or accepting late acknowledgements', async t => {
  const s = mount(t);
  s.calls[0].resolve(doc(7));
  await settle();
  s.publish();
  assert.equal(s.calls[1].args.expectedRevision, 7);
  await s.fire(10000);
  assert.equal(s.calls[2].action, 'annotation.read');
  assert.equal(s.entry.loaded, false);
  s.calls[2].resolve(doc(9));
  await settle();
  s.calls[1].resolve(doc(8));
  await settle();
  assert.equal(s.entry.revision, 9);
  assert.equal(s.shapes[0].id, 'agent-9');
  assert.equal(s.calls.length, 3);
});

test('unmount removes wake listeners and ignores unresolved writes', async t => {
  const s = mount(t);
  s.calls[0].resolve(doc(7));
  await settle();
  s.publish();
  s.unmount();
  s.calls[1].resolve(doc(8));
  s.window.dispatchEvent(new Event('online'));
  await settle();
  assert.equal(s.entry.revision, 7);
  assert.equal(s.calls.length, 2);
});
