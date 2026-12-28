import test from 'node:test';
import assert from 'node:assert/strict';
import { tmpdir } from 'node:os';
import { mkdtemp, rm, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { encodePngRgba, decodePngToRgba } from '../../vision-t3.js';
import { createAndroidVisual } from '../../targets/android/visual.js';
import { editShapes } from '../../targets/android/capture.js';

const width = 48, height = 40;
const png = encodePngRgba({ width, height, rgba: Buffer.alloc(width * height * 4, 255) });
const context = { workspaceKey: 'workspace', sessionId: 'root', actorSessionId: 'agent', targetId: 'tab', generation: 1 };
const capture = async () => ({ png, width, height, geometryVersion: 2, activity: 'Home', package: 'app.example', rotation: 3 });
const style = { stroke: true, fill: true, color: '#ff0000', strokeWidth: 2 };
const rect = { ...style, type: 'rect', id: 'box', x: 3, y: 5, width: 12, height: 10 };
const text = { ...style, type: 'text', id: 'note', x: 30, y: 20, text: '文字' };
const tab = { generation: 1, annotationRevision: 3, geometryVersion: 2, shapes: [rect, text] };

test('Android screenshot derivatives retain raw references and screen geometry', async () => {
  const visual = createAndroidVisual();
  const shot = args => visual.execute('screenshot', args, context, capture, { tab });
  const raw = await shot({});
  assert.deepEqual(raw.png, png);
  assert.equal(raw.activity, 'Home');
  assert.equal(raw.rotation, 3);
  const crop = await shot({ annotationId: 'box', includeAnnotations: true, scale: 2 });
  assert.equal(crop.annotationLegend[0].text, '文字');
  assert.equal(crop.original.sha256, raw.sha256);
  assert.equal(crop.width, 24);
  assert.equal(crop.height, 20);
  assert.deepEqual([...decodePngToRgba(crop.png).rgba.slice(0, 4)], [255, 0, 0, 255]);
  const compare = await visual.execute('vision.compare', { beforeFrameId: raw.frameId, afterFrameId: crop.frameId }, context);
  assert.equal(compare.metrics.diffRatio, 0);
  const jpeg = await shot({ scale: 0.5, format: 'jpeg', quality: 65 });
  assert.equal(jpeg.png.readUInt16BE(0), 0xffd8);
  assert.equal(jpeg.width, 24);
  for (const args of [{ quality: 100 }, { annotationId: 'missing' }, { region: { x: 5, y: 0, width, height } }]) {
    await assert.rejects(shot(args), { code: 'INVALID_ARGUMENT' });
  }
  await assert.rejects(visual.execute('screenshot', { includeAnnotations: true }, context, capture,
    { tab: { ...tab, geometryVersion: 4 } }), { code: 'ANDROID_ANNOTATION_CONFLICT' });
  visual.dispose();
});

test('Android screenshot evidence validates actor, filenames, integrity and export', async t => {
  const root = await mkdtemp(join(tmpdir(), 'android-capture-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  const visual = createAndroidVisual({ configDirectory: root });
  const request = (action, args, ctx = context) => visual.execute(action, args, ctx, capture);
  const path = 'screen.png';
  const saved = await request('screenshot', { path });
  assert.deepEqual((await request('evidence.list', {})).paths, [path]);
  assert.deepEqual((await request('evidence.read', { path })).png, png);
  await assert.rejects(request('evidence.read', { path }, { ...context, actorSessionId: 'other' }), { code: 'EVIDENCE_INCOMPLETE' });
  await request('evidence.export', { path, exportPath: 'copy.png' });
  assert.deepEqual((await request('evidence.read', { path: 'copy.png' })).png, png);
  for (const name of [path, '../screen.png', 'CON.png', 'bad.jpg']) await assert.rejects(request('screenshot', { path: name }), { code: 'INVALID_ARGUMENT' });
  await writeFile(saved.savedPath, Buffer.alloc(png.length));
  await assert.rejects(request('evidence.read', { path }), { code: 'EVIDENCE_INCOMPLETE' });
  visual.dispose();
});

test('Android annotation edits preserve previous revisions and erase topmost hits', () => {
  const line = { ...style, type: 'line', id: 'line', x1: 0, y1: 0, x2: 40, y2: 40 };
  const original = [rect];
  const shapes = editShapes(original, { action: 'draw', shapes: [line] });
  assert.deepEqual(editShapes(shapes, { action: 'erase', x: 7, y: 7 }), original);
  assert.deepEqual(editShapes(shapes, { action: 'erase', x: 4, y: 13 }), [line]);
  assert.deepEqual(editShapes(shapes, { action: 'erase', id: 'box' }), [line]);
  assert.deepEqual(editShapes(shapes, { action: 'clear' }), []);
  assert.equal(original.length, 1);
  assert.throws(() => editShapes(shapes, { action: 'erase', x: 2 }), { code: 'INVALID_ARGUMENT' });
});
