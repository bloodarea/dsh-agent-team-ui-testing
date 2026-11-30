import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createHash } from 'node:crypto';
import { createBlenderCoordinator } from '../../targets/three-d/environment.js';
import { createBlenderCapture, createBlenderTools } from '../../targets/three-d/tools.js';
import { encodeRgbaPng } from '../../targets/three-d/spec/index.js';

const png = encodeRgbaPng(1, 1, Uint8Array.from([30, 40, 50, 255]));

async function fixture(t) {
  const rootDir = await mkdtemp(join(tmpdir(), 'blender-v5-tools-'));
  t.after(() => rm(rootDir, { recursive: true, force: true }));
  const context = { workspaceKey: 'workspace:v5-tools', owner: 'session_v5', workspaceRoot: rootDir };
  const calls = [];
  const artifacts = new Map();
  let artifactIndex = 0;
  const artifactStore = {
    async put({ bytes }) {
      const data = Buffer.from(bytes);
      const artifactId = `art_fixture_${++artifactIndex}`;
      const sha256 = createHash('sha256').update(data).digest('hex');
      artifacts.set(artifactId, data);
      return { artifactId, sha256 };
    },
    async get({ artifactId }) { return { bytes: artifacts.get(artifactId), mediaType: 'application/json' }; },
  };
  let view = { workspace: 'layout', shading: 'SOLID', overlays: { showOverlays: true }, rotation: [1, 0, 0, 0], location: [0, 0, 0], distance: 5, projection: 'PERSP' };
  let frameIndex = 0;
  const viewport = {
    status: () => ({ connection: { connected: true, runtimeGeneration: 'a'.repeat(32), hello: { version: '5.3.0' } } }),
    probe: async () => ({ available: true, compatible: true, version: '5.3.0' }),
    async command(request) {
      calls.push(structuredClone(request));
      if (request.op === 'scene.query') return { items: [], truncated: false };
      if (request.op === 'scene.apply') return { results: request.payload.ops.map(op => ({ opId: op.opId })) };
      if (request.op === 'view.get') return { view: structuredClone(view) };
      if (request.op === 'view.preset') { view = { ...view, rotation: [0, 1, 0, 0] }; return { view }; }
      if (request.op === 'view.set') { view = { ...view, ...request.payload.changes }; return { view }; }
      if (request.op === 'project.lifecycle') {
        const saved = request.payload.action === 'saveAs';
        // A saveAs receipt must prove the write, otherwise the tool correctly reports EVIDENCE_INCOMPLETE.
        if (saved) await writeFile(request.payload.path, 'fixture saved project');
        return { action: request.payload.action, path: request.payload.path ?? null,
          ...(saved ? { saved: true, projectPath: request.payload.path, sha256: createHash('sha256').update('fixture saved project').digest('hex') } : {}),
          ...(request.payload.action === 'close' ? { closed: true, projectPath: null } : {}) };
      }
      if (request.op === 'asset.io') return { exported: true, format: request.payload.format };
      if (request.op === 'render.still') {
        const path = join(rootDir, 'render-still.png');
        await writeFile(path, png);
        return { filepath: path, width: request.payload.size[0], height: request.payload.size[1], engine: request.payload.engine };
      }
      return {};
    },
    // Distinct observed pixels allow successful sheets; a dedicated negative test freezes this below.
    async frame() { return { png: encodeRgbaPng(1, 1, Uint8Array.from([++frameIndex, 40, 50, 255])) }; },
  };
  const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
  const record = coordinator.record(context);
  const capture = createBlenderCapture({ getViewport: () => viewport, getArtifactStore: () => artifactStore });
  const tools = new Map(createBlenderTools({ getViewport: () => viewport, coordinator,
    resolveContext: async () => context, artifactStore, capture }).map(tool => [tool.name, tool]));
  const invoke = (name, args, exec = {}) => tools.get(name).execute(args, exec);
  return { rootDir, context, viewport, coordinator, record, calls, artifacts, artifactStore, invoke, get view() { return view; } };
}

const op = (opId, args, stepId = 'step_1') => ({ opId, opVersion: 1, stepId, args });

function parseQuotedSet(source, startPattern, endPattern) {
  const start = source.match(startPattern);
  assert.ok(start, `missing set declaration ${startPattern}`);
  const end = source.indexOf(endPattern, start.index);
  assert.notEqual(end, -1, `missing set terminator ${endPattern}`);
  return new Set([...source.slice(start.index, end).matchAll(/['"]([^'"]+)['"]/gu)].map(match => match[1]));
}

test('Node and Python command handshakes declare the same exact 30-op set including render.still', async () => {
  const [nodeRuntime, pythonRuntime] = await Promise.all([
    readFile(new URL('../../targets/three-d/runtime.js', import.meta.url), 'utf8'),
    readFile(new URL('../../targets/three-d/agent_runtime.py', import.meta.url), 'utf8'),
  ]);
  const nodeCommands = parseQuotedSet(nodeRuntime, /const COMMAND_OPS = new Set\(\[/u, ']);');
  const nodeSceneOps = parseQuotedSet(nodeRuntime, /const SCENE_OPS = new Set\(\[/u, ']);');
  const pythonSet = (name, nextName) => {
    const block = pythonRuntime.match(new RegExp(`${name} = \\{([\\s\\S]*?)\\}\\s*${nextName}`, 'u'))?.[1];
    assert.ok(block, `Python ${name} declaration exists`);
    return new Set([...block.matchAll(/'([^']+)'/gu)].map(match => match[1]));
  };
  const pythonCommands = pythonSet('COMMAND_OPS', 'MACRO_OPS');
  const pythonMacros = pythonSet('MACRO_OPS', 'SUPPORTED_OPS');
  const supportedBlock = pythonRuntime.match(/SUPPORTED_OPS = \{([\s\S]*?)\}/u)?.[1];
  assert.ok(supportedBlock, 'Python SUPPORTED_OPS declaration exists');
  const pythonSupported = new Set([...supportedBlock.matchAll(/'([^']+)'/gu)].map(match => match[1]));
  const nodeSupported = new Set([...nodeCommands, ...nodeSceneOps]);
  const pythonHandshake = new Set([...pythonCommands, ...pythonMacros, ...pythonSupported]);
  assert.deepEqual([...nodeCommands].sort(), [...pythonCommands].sort());
  assert.deepEqual([...nodeSupported].sort(), [...pythonHandshake].sort());
  assert.equal(nodeSupported.size, 30);
  assert.ok(nodeSupported.has('render.still'));
  assert.match(nodeRuntime, /supportedSet\.size !== SUPPORTED_OPS\.size/u);
  assert.match(pythonRuntime, /sorted\(SUPPORTED_OPS \| MACRO_OPS \| COMMAND_OPS\)/u);
});

test('direct scene writes need no token but forged grant ids are refused', async t => {
  const f = await fixture(t);
  const args = { action: 'apply', mode: 'apply', targetId: f.record.targetId, generation: f.record.generation,
    ops: [op('collection.ensure', { sceneId: 'scn_v5' })] };
  const result = await f.invoke('blender_scene_apply', args);
  assert.equal(result.data.status, 'committed');
  assert.equal(f.calls.filter(call => call.op === 'scene.apply').length, 1);
  await assert.rejects(f.invoke('blender_scene_apply', { ...args, grantId: 'grant_fabricated' }), { code: 'GRANT_INVALID' });
  assert.equal(f.calls.filter(call => call.op === 'scene.apply').length, 1);
});

test('pause rejects writes before revisions or dispatch change while scene queries and capture remain observable', async t => {
  const f = await fixture(t);
  await f.invoke('blender_control', { action: 'pause' });
  assert.equal(f.record.paused, true);
  const before = { sceneRevision: f.record.sceneRevision, viewRevision: f.record.viewRevision,
    controls: structuredClone(f.record.controls), calls: f.calls.length };
  const sceneApply = { action: 'apply', mode: 'apply', targetId: f.record.targetId, generation: f.record.generation,
    ops: [op('collection.ensure', { sceneId: 'scn_paused' })] };
  await assert.rejects(f.invoke('blender_scene_apply', sceneApply), error => error.code === 'CONTROL_PAUSED' && error.retryable === false && error.details.effectState === 'none');
  await assert.rejects(f.invoke('blender_view', { action: 'set', targetId: f.record.targetId, generation: f.record.generation, changes: { shading: 'RENDERED' } }), { code: 'CONTROL_PAUSED' });
  await assert.rejects(f.invoke('blender_project', { action: 'new', targetId: f.record.targetId, generation: f.record.generation }), { code: 'CONTROL_PAUSED' });
  await assert.rejects(f.invoke('blender_control', { action: 'checkpoint', targetId: f.record.targetId, generation: f.record.generation }), { code: 'CONTROL_PAUSED' });
  await assert.rejects(f.invoke('blender_control', { action: 'rollback', targetId: f.record.targetId, generation: f.record.generation }), { code: 'CONTROL_PAUSED' });
  await assert.rejects(f.invoke('blender_job', { action: 'cancel', jobId: 'job_unknown' }), { code: 'CONTROL_PAUSED' });
  assert.deepEqual({ sceneRevision: f.record.sceneRevision, viewRevision: f.record.viewRevision,
    controls: f.record.controls, calls: f.calls.length }, before);
  const query = await f.invoke('blender_scene_query', { action: 'query', targetId: f.record.targetId, generation: f.record.generation, kind: 'scene' });
  assert.equal(query.ok, true);
  const captured = await f.invoke('blender_capture', { action: 'capture', targetId: f.record.targetId, generation: f.record.generation, source: 'live', size: { width: 200, height: 200 } });
  assert.equal(captured.data.source, 'live');
  assert.equal(f.calls.filter(call => call.op === 'scene.query').length, 1);
  await f.invoke('blender_control', { action: 'resume' });
  assert.equal(f.record.paused, false);
});

test('inspection_sheet captures four requested views and always restores the prior view', async t => {
  const f = await fixture(t);
  const original = structuredClone(f.view);
  const result = await f.invoke('blender_capture', { action: 'capture', targetId: f.record.targetId,
    generation: f.record.generation, source: 'inspection_sheet', size: { width: 200, height: 200 } });
  assert.equal(result.data.layout, '2x2');
  assert.equal(result.data.width, 2); assert.equal(result.data.height, 2);
  assert.deepEqual(result.data.views.map(view => view.label), ['front', 'right', 'top', 'iso_3_4']);
  assert.deepEqual(result.data.views.map(view => view.cornerColor), ['#ff3b30', '#34c759', '#007aff', '#ffcc00']);
  assert.deepEqual(result.data.views.map(view => view.rect), [[0, 0, 1, 1], [1, 0, 1, 1], [0, 1, 1, 1], [1, 1, 1, 1]]);
  assert.ok(result.data.views.every(view => Object.keys(view).sort().join(',') === 'cornerColor,label,rect,shading'));
  assert.equal(f.calls.filter(call => call.op === 'view.preset').length, 4);
  assert.deepEqual(f.calls.at(-1).payload, { changes: original });
  assert.deepEqual(f.view, original);
});

test('inspection_sheet rejects duplicate frames, publishes nothing, and restores the prior view', async t => {
  const f = await fixture(t);
  const original = structuredClone(f.view);
  f.viewport.frame = async () => ({ png });
  await assert.rejects(f.invoke('blender_capture', { action: 'capture', targetId: f.record.targetId,
    generation: f.record.generation, source: 'inspection_sheet', size: { width: 200, height: 200 } }),
  error => (error.details?.requestedCode ?? error.code) === 'BLENDER_FRAME_FAILED'
    && error.details.frameCount === 4 && error.details.uniqueFrameCount === 1);
  assert.equal(f.artifacts.size, 0);
  assert.deepEqual(f.view, original);
});

test('project lifecycle routes new/open/saveAs/reload/close through project.lifecycle', async t => {
  const f = await fixture(t);
  const actions = [
    { action: 'new' },
    { action: 'open', path: 'fixture.blend' },
    { action: 'saveAs', path: 'copy.blend', overwrite: true },
    { action: 'reload' },
    { action: 'close' },
  ];
  for (const item of actions) {
    await f.invoke('blender_project', { ...item, targetId: f.record.targetId, generation: f.record.generation });
  }
  assert.deepEqual(f.calls.map(call => call.op), actions.map(() => 'project.lifecycle'));
  assert.deepEqual(f.calls.map(call => call.payload.action), actions.map(item => item.action));
  assert.ok(f.calls[2].payload.path.endsWith('copy.blend'));
});

test('script.exec operation is passed through a bounded scene.apply batch', async t => {
  const f = await fixture(t);
  await f.invoke('blender_scene_apply', { action: 'apply', mode: 'apply', targetId: f.record.targetId,
    generation: f.record.generation, ops: [op('script.exec', { code: 'result = 1' })] });
  assert.equal(f.calls[0].op, 'scene.apply');
  assert.deepEqual(f.calls[0].payload.ops, [{ opId: 'script.exec', args: { code: 'result = 1' } }]);
});

test('seven new structural assertions remain unknown without independent evidence', async t => {
  const f = await fixture(t);
  const status = f.coordinator.control({ action: 'status', resource: 'scene' }, f.context, f.record);
  const assertions = [
    ['dimensions', [1, 2, 3]], ['grounded', true], ['contact', true], ['clearance', 0],
    ['no_overlap', true], ['topology', { vertices: 8 }], ['rig', { boneCount: 1 }],
  ].map(([kind, expected], index) => ({ id: `check_${index}`, kind, subject: 'obj_unknown', expected }));
  const result = await f.invoke('blender_verify', { action: 'verify', source: 'checkpoint', checkpointId: 'cp_unobserved',
    grantId: status.challenge.grantId, assertions });
  assert.equal(result.data.status, 'inconclusive');
  assert.deepEqual(result.data.assertions.map(assertion => assertion.status), Array(7).fill('unknown'));
});

test('Z-up OBJ export maps to Z up and -Y forward', async t => {
  const f = await fixture(t);
  await f.invoke('blender_project', { action: 'export', targetId: f.record.targetId,
    generation: f.record.generation, path: 'fixture.obj', format: 'obj', axis: 'Z-up', embedTextures: false });
  const request = f.calls.find(call => call.op === 'asset.io');
  assert.ok(request);
  assert.equal(request.payload.axisUp, 'Z');
  assert.equal(request.payload.axisForward, '-Y');
});

test('render.still is a final Blender render and restores project render settings in finally', async () => {
  const viewport = await readFile(new URL('../../targets/three-d/viewport.py', import.meta.url), 'utf8');
  assert.match(viewport, /def render_still\(self, engine, size, samples=None\):/u);
  assert.match(viewport, /bpy\.ops\.render\.render\(write_still=True\)/u);
  assert.match(viewport, /render\.image_settings\.file_format = 'PNG'/u);
  assert.match(viewport, /'file_format': render\.image_settings\.file_format/u);
  assert.match(viewport, /finally:[\s\S]*?render\.engine = snapshot\['engine'\][\s\S]*?render\.resolution_x = snapshot\['resolution_x'\][\s\S]*?render\.resolution_y = snapshot\['resolution_y'\][\s\S]*?render\.filepath = snapshot\['filepath'\][\s\S]*?render\.image_settings\.file_format = snapshot\['file_format'\]/u);
  assert.match(viewport, /for owner, attribute, value in sample_slots:[\s\S]*?setattr\(owner, attribute, value\)/u);
});

test('capabilities report only genuinely unavailable Blender actions', async t => {
  const f = await fixture(t);
  const capabilities = await f.invoke('blender_capabilities', { action: 'status' });
  assert.deepEqual(capabilities.data.declaration.unavailableActions,
    ['spec_revision.create', 'spec_revision.get', 'spec_revision.commit', 'capture.checkpoint', 'capture.sequence']);
  assert.match(capabilities.data.declaration.limitations.join(' '), /Checkpoint and sequence capture selectors are not connected/u);
});

test('render capture calls render.still and publishes the returned rendered PNG, not viewport.frame', async t => {
  const f = await fixture(t);
  let viewportFrames = 0;
  f.viewport.frame = async () => { viewportFrames++; return { png }; };
  const result = await f.invoke('blender_capture', { action: 'capture', targetId: f.record.targetId,
    generation: f.record.generation, source: 'render', engine: 'CYCLES', samples: 12, size: { width: 200, height: 200 } });
  assert.equal(f.calls.at(-1).op, 'render.still');
  assert.deepEqual(f.calls.at(-1).payload, { engine: 'CYCLES', size: [200, 200], samples: 12 });
  assert.equal(viewportFrames, 0);
  assert.ok(f.artifacts.has(result.data.artifactId));
});
