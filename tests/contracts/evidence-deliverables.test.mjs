import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, realpathSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { createEvidenceDeliverables } from '../../integration/evidence-deliverables.js';

function fixture(t) {
  const root = mkdtempSync(join(tmpdir(), 'ui-testing-deliverables-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const cwd = join(root, 'workspace');
  const outside = join(root, 'outside');
  mkdirSync(join(cwd, 'output'), { recursive: true });
  mkdirSync(outside);
  writeFileSync(join(cwd, 'output', '证 据.png'), 'png');
  writeFileSync(join(cwd, 'trace.har'), '{}');
  writeFileSync(join(outside, 'outside.png'), 'outside');
  const events = [];
  const boundary = { openTurnStartSeq: 7, lastTurn: 2 };
  const exec = { callId: 'call-1', agent: { session: { header: { cwd }, append: (...args) => events.push(args) } } };
  const config = { root: cwd, source: 'workspace' };
  let resultListener;
  const offer = createEvidenceDeliverables({ on(name, listener) {
    assert.equal(name, 'tools/result');
    resultListener = listener;
  } }, {
    agents: () => ({ turnBoundaryOf: () => boundary }), rootFor: () => config,
    log: () => {},
  });
  return { cwd, outside, events, boundary, exec, config, offer, finish: (result = {}, call = exec) => resultListener(call, result) };
}

const image = (path, overrides) => ({ file: { path, pathKind: 'relative', persistence: 'persistent', ephemeral: false, root: 'workspace', ...overrides } });

for (const [name, value, path, description] of [
  ['browser_screenshot', { capture: image('output/证 据.png') }, 'output/证 据.png', '网页截图'],
  ['browser_vision_image', image('output/证 据.png'), 'output/证 据.png', '静态视觉证据'],
  ['browser_vision_compare', image('output/证 据.png'), 'output/证 据.png', '视觉差异图'],
  ['browser_network_evidence', { ok: true, action: 'export', file: { pathKind: 'persist', relativePath: 'trace.har', format: 'har' } }, 'trace.har', '网络证据（HAR）'],
]) {
  test(`${name} records a native card only when its own result succeeds`, (t) => {
    const f = fixture(t);
    f.offer(f.exec, name, value);
    f.finish({}, { ...f.exec, callId: 'other' });
    assert.deepEqual(f.events, []);
    f.finish();
    f.finish();
    assert.deepEqual(f.events, [['deliverables/presented', {
      turn: 2, callId: 'call-1', files: [{ path: realpathSync(join(f.cwd, path)), description }],
    }]]);
  });
}

test('unrelated, temporary, missing, escaping, and externally rooted files stay out of deliveries', (t) => {
  const f = fixture(t);
  for (const [name, value] of [
    ['browser_cookies', image('output/证 据.png')],
    ['browser_network_evidence', { ok: true, action: 'import', file: { pathKind: 'persist', relativePath: 'trace.har' } }],
    ['browser_vision_image', image('output/证 据.png', { persistence: 'staging', ephemeral: true })],
    ['browser_vision_image', image('output/missing.png')],
    ['browser_vision_image', image('output')],
    ['browser_vision_image', image('../outside/outside.png')],
  ]) {
    f.offer(f.exec, name, value);
    f.finish();
  }
  f.config.root = f.outside;
  f.config.source = 'env';
  f.offer(f.exec, 'browser_vision_image', image('outside.png', { root: 'env' }));
  f.finish();
  assert.deepEqual(f.events, []);
});

test('failed or canceled calls and a closed or replaced turn do not create cards', (t) => {
  const f = fixture(t);
  const value = image('output/证 据.png');
  f.offer(f.exec, 'browser_vision_image', value);
  f.finish({ isError: true });
  const controller = new AbortController();
  f.exec.signal = controller.signal;
  f.offer(f.exec, 'browser_vision_image', value);
  controller.abort();
  f.finish();
  delete f.exec.signal;
  f.offer(f.exec, 'browser_vision_image', value);
  f.boundary.lastTurn++;
  f.finish();
  f.boundary.openTurnStartSeq = null;
  f.offer(f.exec, 'browser_vision_image', value);
  f.finish();
  assert.deepEqual(f.events, []);
});
