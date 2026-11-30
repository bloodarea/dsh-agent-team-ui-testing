import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { inflateSync } from 'node:zlib';
import { createBlenderCapture } from '../../targets/three-d/tools.js';
import { encodeRgbaPng } from '../../targets/three-d/spec/index.js';

const cellWidth = 960; const cellHeight = 540;
const labels = ['front', 'right', 'top', 'iso_3_4'];
const colors = ['#ff3b30', '#34c759', '#007aff', '#ffcc00'];
const rgb = hex => [1, 3, 5].map(offset => Number.parseInt(hex.slice(offset, offset + 2), 16)).concat(255);
const pngFor = (rgba, width = cellWidth, height = cellHeight) => encodeRgbaPng(width, height, Uint8Array.from({ length: width * height * 4 }, (_, index) => rgba[index % 4]));

function readRgbaPng(png) {
  assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  let width; let height; let colorType; const idat = [];
  for (let offset = 8; offset + 12 <= png.length;) {
    const length = png.readUInt32BE(offset); const type = png.toString('ascii', offset + 4, offset + 8);
    const data = png.subarray(offset + 8, offset + 8 + length);
    if (type === 'IHDR') { width = data.readUInt32BE(0); height = data.readUInt32BE(4); colorType = data[9]; }
    if (type === 'IDAT') idat.push(data);
    if (type === 'IEND') break;
    offset += length + 12;
  }
  assert.equal(colorType, 6);
  const raw = inflateSync(Buffer.concat(idat)); const stride = width * 4; const pixels = new Uint8Array(width * height * 4);
  for (let y = 0; y < height; y++) {
    assert.equal(raw[y * (stride + 1)], 0, 'test encoder emits unfiltered scanlines');
    pixels.set(raw.subarray(y * (stride + 1) + 1, (y + 1) * (stride + 1)), y * stride);
  }
  return { width, height, pixels };
}

function assertRectCoverage(views, width, height) {
  let area = 0;
  for (let i = 0; i < views.length; i++) {
    const [x, y, w, h] = views[i].rect;
    assert.equal(views[i].rect.length, 4);
    assert.ok(Number.isInteger(x) && Number.isInteger(y) && Number.isInteger(w) && Number.isInteger(h));
    assert.ok(x >= 0 && y >= 0 && w > 0 && h > 0 && x + w <= width && y + h <= height);
    area += w * h;
    for (let j = 0; j < i; j++) {
      const [otherX, otherY, otherW, otherH] = views[j].rect;
      assert.ok(x + w <= otherX || otherX + otherW <= x || y + h <= otherY || otherY + otherH <= y, 'view rectangles do not overlap');
    }
  }
  assert.equal(area, width * height, 'view rectangles cover the complete sheet');
}

function pixel(image, x, y) {
  const offset = (y * image.width + x) * 4;
  return Array.from(image.pixels.subarray(offset, offset + 4));
}

async function fixture(frameColors, frameSizes = []) {
  const calls = []; const artifacts = new Map(); let artifactSequence = 0; let frameIndex = 0;
  const original = { workspace: 'layout', shading: 'MATERIAL', overlays: { showOverlays: true }, rotation: [1, 0, 0, 0], location: [2, 3, 4], distance: 8, projection: 'PERSP' };
  let view = structuredClone(original);
  const frames = frameColors.map((rgba, index) => pngFor(rgba, ...(frameSizes[index] ?? [cellWidth, cellHeight])));
  const viewport = {
    status: () => ({ connection: { connected: true, runtimeGeneration: 'a'.repeat(32) } }),
    async command(request) {
      calls.push(structuredClone(request));
      if (request.op === 'view.get') return { view: structuredClone(view) };
      if (request.op === 'view.preset') { view = { ...view, rotation: [0, frameIndex + 1, 0, 0] }; return { view: structuredClone(view) }; }
      if (request.op === 'view.set') { view = { ...view, ...structuredClone(request.payload.changes) }; return { view: structuredClone(view) }; }
      return {};
    },
    async frame(request, signal, workspaceKey, projectPath) {
      calls.push({ frame: true, request: structuredClone(request), signal, workspaceKey, projectPath });
      return { png: frames[frameIndex++] };
    },
  };
  const artifactStore = {
    async put({ bytes }) {
      const data = Buffer.from(bytes); const artifactId = `fixture_${++artifactSequence}`;
      const sha256 = createHash('sha256').update(data).digest('hex'); artifacts.set(artifactId, data);
      return { artifactId, sha256 };
    },
  };
  const capture = createBlenderCapture({ getViewport: () => viewport, getArtifactStore: () => artifactStore });
  const context = { workspaceKey: 'workspace:v5-gaps', owner: 'fixture-session', projectPath: 'fixture.blend' };
  const controller = new AbortController();
  const args = { targetId: 'target_fixture', generation: 1, source: 'inspection_sheet', size: { width: cellWidth, height: cellHeight } };
  const callCapture = options => capture({ ...args, ...options }, context, { signal: controller.signal });
  return { callCapture, viewport, calls, artifacts, original, context, controller, get view() { return view; } };
}

test('inspection_sheet 2x2 composes four 960x540 frames, marks corners, and restores rotation/shading', async () => {
  const frameColors = [[20, 30, 40, 255], [50, 60, 70, 255], [80, 90, 100, 255], [110, 120, 130, 255]];
  const f = await fixture(frameColors, [[960, 540], [480, 270], [960, 540], [960, 540]]);
  const before = await f.viewport.command({ op: 'view.get' });
  const result = await f.callCapture({ layout: '2x2', views: labels });
  const png = f.artifacts.get(result.artifactId); const image = readRgbaPng(png);
  assert.equal(result.width, 1920); assert.equal(result.height, 1080);
  assert.equal(image.width, 1920); assert.equal(image.height, 1080);
  assert.equal(result.layout, '2x2'); assert.equal(result.sha256, createHash('sha256').update(png).digest('hex'));
  assert.deepEqual(result.views.map(view => view.label), labels);
  assert.deepEqual(result.views.map(view => view.cornerColor), colors);
  assertRectCoverage(result.views, image.width, image.height);
  result.views.forEach((view, index) => {
    const [x, y, width, height] = view.rect;
    assert.deepEqual(pixel(image, x, y), rgb(view.cornerColor));
    assert.deepEqual(pixel(image, x + 7, y + 7), rgb(view.cornerColor));
    assert.deepEqual(pixel(image, x + 8, y + 8), frameColors[index]);
    assert.equal(width, cellWidth); assert.equal(height, cellHeight);
  });
  const after = await f.viewport.command({ op: 'view.get' });
  assert.deepEqual(after.view.rotation, before.view.rotation);
  assert.equal(after.view.shading, before.view.shading);
  assert.deepEqual(f.view, f.original);
  const frameCalls = f.calls.filter(call => call.frame);
  assert.equal(frameCalls.length, 4);
  assert.ok(frameCalls.every(call => call.signal === f.controller.signal));
});

test('inspection_sheet 1xN lays N 960x540 frames out horizontally with complete non-overlapping rects', async () => {
  const frameColors = [[15, 25, 35, 255], [45, 55, 65, 255], [75, 85, 95, 255]];
  const f = await fixture(frameColors); const views = ['front', 'right', 'top'];
  const result = await f.callCapture({ layout: '1xN', views });
  const png = f.artifacts.get(result.artifactId); const image = readRgbaPng(png);
  assert.equal(result.width, views.length * 960); assert.equal(result.height, 540);
  assert.equal(image.width, views.length * 960); assert.equal(image.height, 540);
  assert.equal(result.layout, '1xN'); assertRectCoverage(result.views, image.width, image.height);
  result.views.forEach((view, index) => {
    const [x, y] = view.rect;
    assert.deepEqual(pixel(image, x, y), rgb(view.cornerColor));
    assert.deepEqual(pixel(image, x + 8, y + 8), frameColors[index]);
  });
  assert.deepEqual(f.view.rotation, f.original.rotation);
  assert.equal(f.view.shading, f.original.shading);
});
