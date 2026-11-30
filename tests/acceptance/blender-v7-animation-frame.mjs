import test from 'node:test';
import assert from 'node:assert/strict';
import { validateToolOutput } from '../../tools/blender/schema.js';

const animationResult = frameCurrent => ({
  tool: 'blender_scene_query',
  action: 'query',
  ok: true,
  data: {
    sceneRevision: 0,
    items: [],
    frameCurrent,
    frameStart: 1,
    frameEnd: 60,
    fps: 24,
    truncated: false,
  },
  evidenceIds: [],
  effectState: 'none',
});

const validateFrame = frameCurrent => validateToolOutput('blender_scene_query', animationResult(frameCurrent));

test('animation output accepts negative pre-roll frameCurrent without a tool-defined lower bound', () => {
  // A real cloth pre-roll receipt returned -35 while the playback range started at 1.
  for (const frame of [-35, -10001]) {
    const result = validateFrame(frame);
    assert.equal(result.valid, true, JSON.stringify(result.errors));
  }
});

test('animation output still accepts frameCurrent 1, 0 and null', () => {
  for (const frame of [1, 0, null]) {
    const result = validateFrame(frame);
    assert.equal(result.valid, true, JSON.stringify(result.errors));
  }
});

test('animation output rejects fractional frameCurrent with an integer type error', () => {
  const result = validateFrame(1.5);
  assert.equal(result.valid, false);
  assert.ok(result.errors.some(error => error.instancePath === '/data/frameCurrent'
    && error.keyword === 'type' && error.params.type === 'integer'), JSON.stringify(result.errors));
});
