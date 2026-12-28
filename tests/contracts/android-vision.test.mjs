import test from 'node:test';
import assert from 'node:assert/strict';
import { encodePngRgba, decodePngToRgba } from '../../vision-t3.js';
import { createAndroidVisual } from '../../targets/android/visual.js';

function fixture(t) {
  const visual = createAndroidVisual();
  t.after(() => visual.dispose());
  const context = { workspaceKey: 'w', sessionId: 's', actorSessionId: 'a', targetId: 't', generation: 1 };
  const rgba = Buffer.alloc(8 * 8 * 4, 255);
  for (const i of [18, 19, 26, 27]) rgba.writeUInt32BE(0xff0000ff, i * 4);
  const screen = { width: 8, height: 8, rotation: 0, geometryVersion: 1, activity: '.Main', package: 'org.example',
    png: encodePngRgba({ width: 8, height: 8, rgba }) };
  const tree = { availability: 'available', ...screen, nodes: [
    { package: screen.package, resourceId: 'title', bounds: [2, 2, 4, 4], text: 'Tit…' },
    { package: screen.package, resourceId: 'cover', bounds: [3, 3, 7, 7] },
  ] };
  const taps = [];
  const env = { perform: fn => fn(new AbortController().signal),
    shell: async cmd => ({ wm: 'Physical density: 240', settings: '1', cmd: 'Night mode: no', getprop: 'device',
      dumpsys: 'versionName=1\nmRequestedVisibleTypes=statusBars' })[cmd[0]],
    execute: async (op, args) => {
      if (op === 'frame') return screen;
      if (op === 'tree') return tree;
      assert.equal(op, 'input');
      taps.push(args);
    } };
  const run = (action, args, changes) => visual.execute(action, args, { ...context, ...changes }, async () => screen, env);
  return { run, screen, tree, taps };
}
const region = { x: 2, y: 2, width: 2, height: 2 };
const color = [255, 0, 0];

test('Android T3 crop, preprocess, annotations, statistics, components, edges and template', async t => {
  const { run } = fixture(t);
  const { frameId } = await run('screenshot');
  const out = await run('vision.image', { frameId, region, factor: 2, preprocess: [{ op: 'grayscale' }],
    annotations: [{ kind: 'rect', region: { x: 0, y: 0, width: 4, height: 4 } }] });
  assert.equal(decodePngToRgba(out.png).width, 4);
  assert.ok(out.statistics);
  const components = await run('vision.find', { frameId, method: 'components' });
  assert.deepEqual(components.candidates[0].region, region);
  assert.ok((await run('vision.find', { frameId, method: 'edges' })).totalCandidates > 0);
  const template = await run('vision.find', { frameId, method: 'template', templateFrameId: frameId, templateRegion: region });
  assert.deepEqual(template.candidates[0].region, region);
  assert.equal((await run('vision.check', { action: 'color', frameId, region, color })).ratio, 1);
  await assert.rejects(run('vision.find', { frameId, method: 'edges', color }), { code: 'INVALID_ARGUMENT' });
  const diff = await run('vision.compare', { beforeFrameId: frameId, afterFrameId: frameId, masks: [{ id: 'clock', region }], highlight: true });
  assert.equal(diff.metrics.maskedPixels, 4);
  assert.ok(Buffer.isBuffer(diff.png));
});

test('Android T3 verifies foreground, exact frame and unique hit before tap', async t => {
  const { run, screen, taps } = fixture(t);
  const { frameId } = await run('screenshot');
  const args = { frameId, tabId: 't', generation: 1, color };
  const receipt = await run('vision.act', args);
  assert.ok(receipt.dispatched && receipt.png && receipt.frameId !== frameId);
  assert.equal(taps[0].expectedPackage, 'org.example');
  await assert.rejects(run('vision.act', { ...args, candidateId: 'c2' }));
  screen.activity = '.Other';
  await assert.rejects(run('vision.act', args), { code: 'GENERATION_MISMATCH' });
  screen.activity = '.Main';
  screen.png = encodePngRgba({ width: 8, height: 8, rgba: Buffer.alloc(256, 255) });
  await assert.rejects(run('vision.act', args), { code: 'GENERATION_MISMATCH' });
  assert.equal(taps.length, 1);
});

test('Android T3 baseline visibility, regression, environment change and expiry', async t => {
  const { run, screen } = fixture(t);
  const { baselineId } = await run('vision.baseline', { action: 'save', name: 'home' });
  const get = { action: 'get', baselineId };
  assert.ok((await run('vision.baseline', get)).png);
  await assert.rejects(run('vision.baseline', get, { actorSessionId: 'other' }), { code: 'EVIDENCE_INCOMPLETE' });
  assert.equal((await run('vision.check', { action: 'regression', baselineId })).verdict, 'PASS');
  screen.rotation = 1;
  assert.equal((await run('vision.check', { action: 'regression', baselineId })).verdict, 'INCONCLUSIVE');
  await run('vision.baseline', { action: 'delete', baselineId });
  await assert.rejects(run('vision.baseline', get), { code: 'EVIDENCE_INCOMPLETE' });
});

test('Android T3 distinguishes semantic assertions from possible rendering defects', async t => {
  const { run, tree } = fixture(t);
  const check = (action, args) => run('vision.check', { action, resourceId: 'title', ...args });
  assert.equal((await check('layout', { expected: region })).verdict, 'PASS');
  assert.equal((await check('overflow', { container: { ...region, width: 1 } })).verdict, 'FAIL');
  assert.equal((await check('occlusion', { overlayId: 'cover' })).overlapPixels, 1);
  assert.equal((await check('truncation', { expectedText: 'Title' })).suspected, true);
  assert.equal((await check('missing', { resourceId: 'gone' })).verdict, 'FAIL');
  tree.availability = 'partial';
  assert.equal((await check('missing', { resourceId: 'gone' })).verdict, 'INCONCLUSIVE');
});
