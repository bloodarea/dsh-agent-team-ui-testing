import test from 'node:test';
import assert from 'node:assert/strict';
import { executeAndroidStructure } from '../../targets/android/structure.js';
import { foregroundEvidence } from '../../targets/android/operation-evidence.js';

function fixture() {
  const base = { enabled: true, clickable: true, package: 'org.example', bounds: [0, 0, 100, 100] };
  const tree = { windowId: 'abc', package: base.package, activity: 'org.example.Main', width: 100, height: 100, rotation: 0,
    availability: 'available', nodes: [
      { ...base, id: '1', resourceId: 'list', scrollable: true },
      { ...base, id: '2', parentId: '1', text: 'Hello 3', resourceId: 'app:id/box', checkable: true, checked: false },
      { ...base, id: '3', parentId: '1', text: '', editable: true, focused: false, isPassword: false, resourceId: 'edit' },
      { ...base, id: '4', parentId: '3', text: 'nested' },
    ] };
  const env = { tab: { id: 'tab', device: { id: 'device' }, generation: 1 }, context: { actorSessionId: 'one' },
    shell: async () => 'mInputShown=true' };
  const inputs = [];
  const execute = async (op, args) => {
    if (op === 'tree') return structuredClone(tree);
    inputs.push(args);
    return { ok: true };
  };
  const run = (action, args, effect) => executeAndroidStructure(`structure.${action}`, args, async (op, input) => {
    if (op === 'input') effect?.(input);
    return execute(op, input);
  }, undefined, env);
  return { tree, env, inputs, run };
}

test('snapshot references are scoped to the exact target, actor, window, activity and content', async () => {
  const { tree, env, run, inputs } = fixture();
  const { snapshotId, nodes } = await run('tree', { offset: 1, limit: 1 });
  assert.equal(nodes[0].ref, 'a2');
  const selector = { snapshotId, ref: 'a2' };
  await run('tap', { selector });
  assert.equal(inputs[0].expectedWindowId, 'abc');
  for (const [obj, key] of [[env.tab, 'generation'], [env.tab, 'id'], [env.tab.device, 'id'], [env.context, 'actorSessionId'],
    [tree, 'windowId'], [tree, 'activity'], [tree.nodes[3], 'text']]) {
    const previous = obj[key];
    obj[key] = 'changed';
    await assert.rejects(run('tap', { selector }), { code: 'ANDROID_STALE_REF' });
    obj[key] = previous;
  }
  assert.equal(inputs.length, 1);
  assert.equal(foregroundEvidence('', 'mCurrentFocus=Window{abc u0 org.example/.Main}').windowId, 'abc');
});

test('related, indexed, regional and text conditions intersect, unknown layout fields stay unknown', async () => {
  const { run } = fixture();
  const selector = { parent: { resourceId: 'list' }, sibling: { resourceId: 'edit' }, checked: false, textContains: 'lo',
    textPrefix: 'He', textRegex: '^Hello [0-9]+$', region: { x: 0, y: 0, width: 100, height: 100 }, resourceIdSuffix: '/box', index: 0 };
  assert.equal((await run('state', { selector })).node.id, '2');
  assert.equal((await run('state', { selector: { ancestor: { resourceId: 'list' }, child: { text: 'nested' } } })).node.id, '3');
  const { properties } = await run('layout', { selector });
  assert.equal(properties.bounds.source, 'uiautomator');
  assert.equal(properties.padding.source, 'unavailable');
  await assert.rejects(run('tree', { selector: { textRegex: '(a+)+' } }), { code: 'ANDROID_INVALID_ARGUMENT' });
});

test('wait handles keyboard, activity, window and stable node state', async () => {
  const { run } = fixture();
  const global = await run('wait', { state: { keyboardVisible: true, activity: 'org.example.Main', windowChangedFrom: 'xyz' } });
  assert.equal(global.keyboardVisible, true);
  const result = await run('wait', { selector: { resourceIdSuffix: '/box' }, state: { textGone: 'Loading', value: 'Hello 3', checked: false },
    pollMs: 100, stableMs: 50 });
  assert.ok(result.polls >= 2);
});

test('form stops on failed verification and reports successful check and unicode replacement', async () => {
  const { run, tree, inputs } = fixture();
  const box = tree.nodes[1];
  const edit = tree.nodes[2];
  const check = { kind: 'check', selector: { resourceId: box.resourceId }, checked: true };
  const result = await run('fill', { fields: [check, { kind: 'replace', selector: { resourceId: 'edit' }, text: '输入' },
    { ...check, checked: false }, check] }, input => {
    if (input.kind === 'replace') edit.text = input.text;
    else if (!box.checked) box.checked = true;
    else edit.focused = true;
  });
  assert.equal(result.failedIndex, 2);
  assert.equal(result.completed.length, 2);
  assert.deepEqual(inputs.map(i => i.kind), ['tap', 'tap', 'replace', 'tap']);
  assert.equal(result.code, 'ANDROID_FORM_MISMATCH');
});

test('scroll until checks descendants, repeated content, upper bounds and fresh target', async () => {
  const { run, tree } = fixture();
  const args = { selector: { resourceId: 'list' }, until: { text: 'next' }, direction: 'down' };
  tree.nodes.push({ ...tree.nodes[1], id: '5', parentId: null, text: 'next' });
  assert.equal((await run('scrollUntil', args)).reason, 'repeated-content');
  assert.equal((await run('scrollUntil', { ...args, maxScrolls: 1 })).reason, 'limit');
  const result = await run('scrollUntil', args, () => { tree.nodes[1].text = 'next'; });
  assert.equal(result.scrolled, 1);
  assert.equal(result.node.id, '2');
});

test('tap resolves list row labels through clickable or scrollable ancestors', async () => {
  const base = { enabled: true, visibleToUser: true, package: 'org.example' };
  const tree = { windowId: 'w', package: 'org.example', activity: 'org.example/.Main', width: 200, height: 200, rotation: 0,
    availability: 'available', nodes: [
      { ...base, id: 'list', parentId: null, clickable: false, scrollable: true, bounds: [0, 0, 200, 180] },
      { ...base, id: 'row', parentId: 'list', clickable: true, bounds: [0, 40, 200, 75] },
      { ...base, id: 'label', parentId: 'row', clickable: false, text: '航标 001', bounds: [0, 40, 200, 75] },
      { ...base, id: 'plain', parentId: 'list', clickable: false, text: '普通标签', bounds: [0, 100, 200, 130] },
      { ...base, id: 'static', parentId: null, clickable: false, text: '静态说明', bounds: [10, 190, 190, 200] },
    ] };
  const inputs = [];
  const execute = async (op, args) => {
    if (op === 'tree') return tree;
    inputs.push(args);
    return { ok: true, dispatched: true };
  };
  const tap = selector => executeAndroidStructure('structure.tap', { selector }, execute);
  const label = await tap({ text: '航标 001' });
  assert.equal(label.interaction.mode, 'clickable-ancestor');
  assert.equal(label.interaction.id, 'row');
  assert.deepEqual(inputs.pop(), { kind: 'tap', x: 100, y: 57, frameWidth: 200, frameHeight: 200, frameRotation: 0,
    expectedPackage: 'org.example', expectedWindowId: 'w' });
  const plain = await tap({ text: '普通标签' });
  assert.equal(plain.interaction.mode, 'scrollable-list-item');
  assert.equal(plain.interaction.id, 'list');
  assert.equal(inputs.pop().y, 115);
  await assert.rejects(tap({ text: '静态说明' }), { code: 'ANDROID_NODE_NOT_INTERACTABLE' });
});
