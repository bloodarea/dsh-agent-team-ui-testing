import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdir, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderCapture } from '../../targets/three-d/tools.js';
import { ArtifactStore } from '../../targets/three-d/spec/artifact-store.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const sheetDir = join(root, 'output', 'blender-v7', 'sheet');
const workspaceKey = `workspace_v7_sheet_${process.pid}_${Date.now()}`;
const targetId = 'target_v7_sheet_live';
const generation = 1;
const size = { width: 640, height: 360 };
const presets = ['front', 'right', 'top', 'iso_3_4'];
const workspaces = ['layout', 'modeling', 'sculpting', 'uv-editing', 'texture-paint', 'shading', 'animation', 'rendering', 'compositing'];
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

await mkdir(sheetDir, { recursive: true });
const runDir = join(root, 'tests', 'acceptance', 'runs', `v7-inspection-sheet-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
await mkdir(runDir, { recursive: true });
const signal = AbortSignal.timeout(180000);
const viewport = createBlenderViewport({ blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe' });
const puts = [];
const artifacts = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: request => request.authorizeStore?.(request) ?? false });
const trackingStore = {
  put: async request => { puts.push(request); return artifacts.put(request); },
  get: request => artifacts.get(request),
};
let captureFrames = null;
const captureViewport = {
  status: (...args) => viewport.status(...args),
  command: (...args) => viewport.command(...args),
  frame: async (...args) => {
    const frame = await viewport.frame(...args);
    if (captureFrames) captureFrames.push(frame);
    return frame;
  },
};
const capture = createBlenderCapture({ getViewport: () => captureViewport, getArtifactStore: () => trackingStore });
const context = { workspaceKey, owner: `v7-sheet-${process.pid}`, projectPath: null };
let sequence = 0;
let probeAttempted = false;
let controlPaused = false;

async function command(op, payload = {}) {
  for (let attempt = 0; ; attempt++) {
    try {
      return await viewport.command({ id: `v7-sheet-${++sequence}`, targetId, generation, op, payload }, signal, workspaceKey);
    } catch (error) {
      if (error.code === 'CONTROL_PAUSED') controlPaused = true;
      if (attempt < 2 && ['BUSY', 'BLENDER_BUSY'].includes(error.code)) { await sleep(1500); continue; }
      throw error;
    }
  }
}
function viewOf(result) { return result?.view ?? result; }
async function setWorkspace(workspace) { await command('view.set', { changes: { workspace } }); }
async function readView() { return command('view.get'); }
async function restoreView(view) {
  if (!view || typeof view !== 'object') return;
  const allowed = ['workspace', 'shading', 'overlays', 'rotation', 'location', 'distance', 'projection'];
  const changes = Object.fromEntries(allowed.filter(key => view[key] !== undefined).map(key => [key, view[key]]));
  if (Object.keys(changes).length) await command('view.set', { changes });
}
async function captureSheet(prefix, options = {}) {
  captureFrames = [];
  const result = await capture({ source: 'inspection_sheet', targetId, generation, resolution: size, ...options }, context, { signal });
  const frames = captureFrames;
  captureFrames = null;
  const labels = options.views ?? presets;
  assert.equal(frames.length, labels.length, `${prefix}: record every captured view frame`);
  const views = [];
  for (const [index, frame] of frames.entries()) {
    const png = frame?.png ?? frame;
    const label = labels[index];
    const file = join(sheetDir, `${prefix}-${label}.png`);
    await writeFile(file, png);
    views.push({ label, file, sha256: digest(png), bytes: png.length, shading: frame?.shading });
  }
  assert.equal(new Set(views.map(view => view.sha256)).size, views.length, `${prefix}: captured view PNG hashes must be unique`);
  const stored = await trackingStore.get({ workspaceId: workspaceKey, actor: context.owner, artifactId: result.artifactId, authorizeStore: () => true });
  const file = join(sheetDir, `${prefix}-sheet.png`);
  await writeFile(file, stored.bytes);
  return { ...result, file, bytes: stored.bytes.length, sha256: digest(stored.bytes), views };
}
async function presetProbe() {
  const readRotation = async preset => {
    await command('view.preset', { preset });
    const view = viewOf(await readView());
    return { preset, rotation: view.rotation, workspace: view.workspace, viewAvailable: view.viewAvailable };
  };
  const front = await readRotation('front');
  const right = await readRotation('right');
  assert.notDeepEqual(front.rotation, right.rotation, 'front/right presets must change the reported rotation');
  const captureOne = async () => {
    const result = await viewport.frame({ input: [], size: [size.width, size.height], editors: [] }, signal, workspaceKey);
    return result?.png ?? result;
  };
  const sameRotation1 = digest(await captureOne());
  const sameRotation2 = digest(await captureOne());
  const top = await readRotation('top');
  const topHash = digest(await captureOne());
  const probe = {
    front, right, top, sameRotation1, sameRotation2, topHash,
    sameRotationImplication: {
      measured: 'Two live frames with the same active rotation had identical SHA-256; a top preset produced a different SHA-256.',
      inference: 'When viewAvailable is false there is no VIEW_3D whose view rotation can realize four requested perspectives; without a guard, repeated captures cannot prove four distinct viewpoints and may compose identical frames.',
    },
  };
  assert.equal(sameRotation1, sameRotation2, 'same rotation should give same PNG digest');
  assert.notEqual(topHash, sameRotation1, 'different preset rotation should change the PNG digest');
  return probe;
}
async function createAsymmetricProbe() {
  const code = `mesh = bpy.data.meshes.new('V7Sheet_ProbeMesh')
mesh.from_pydata([(-1.4,-0.7,0.0),(1.1,-0.8,0.1),(0.9,0.6,0.0),(-0.8,0.9,0.2),(-0.6,-0.5,2.1),(0.8,-0.4,1.6),(0.5,0.7,2.4),(-0.9,0.5,1.8)], [], [(0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)])
mesh.update()
obj = bpy.data.objects.new('V7Sheet_ProbeObject', mesh)
bpy.context.scene.collection.objects.link(obj)
obj.location = (3.0, 0.0, 0.0)`;
  probeAttempted = true;
  await command('script.exec', { code });
}
async function cleanupProbe() {
  const code = `for obj in list(bpy.data.objects):
    if obj.name.startswith('V7Sheet'):
        bpy.data.objects.remove(obj, do_unlink=True)
for blocks in (bpy.data.meshes, bpy.data.materials, bpy.data.lights, bpy.data.cameras, bpy.data.collections, bpy.data.images, bpy.data.curves, bpy.data.armatures, bpy.data.actions):
    for block in list(blocks):
        if block.name.startswith('V7Sheet'):
            blocks.remove(block)
remaining = [block.name for blocks in (bpy.data.objects, bpy.data.meshes, bpy.data.materials, bpy.data.lights, bpy.data.cameras, bpy.data.collections, bpy.data.images, bpy.data.curves, bpy.data.armatures, bpy.data.actions) for block in blocks if block.name.startswith('V7Sheet')]
assert not remaining, remaining`;
  await command('script.exec', { code });
  const query = await command('scene.query', { kind: 'scene', includeUnmanaged: true, limit: 1000 });
  assert.ok(!query.items?.some(item => item.name?.startsWith('V7Sheet')), 'no V7Sheet object may remain after cleanup');
  return { remainingObjects: query.items?.filter(item => item.name?.startsWith('V7Sheet')).map(item => item.name) ?? [], cleanupScriptExecuted: true };
}
function errorRecord(error) { return { code: error?.code, message: error?.message, details: error?.details ?? null }; }

const report = { taskId: 'V7-W1-SHEET', workspaceKey, targetId, blender: null, evidence: {}, workspaceTable: [], cleanup: null };
let runError;
try {
  report.blender = await command('hello');
  report.probe = await presetProbe();
  await createAsymmetricProbe();

  await setWorkspace('rendering');
  const renderingView = viewOf(await readView());
  assert.equal(renderingView.viewAvailable, false, `rendering must report viewAvailable:false: ${JSON.stringify(renderingView)}`);
  const putsBeforeA = puts.length;
  let errorA;
  try { await captureSheet('A-default'); }
  catch (error) { errorA = errorRecord(error); }
  assert.equal(errorA?.code, 'CAPABILITY_UNAVAILABLE');
  assert.match(errorA.message, /modeling/);
  assert.match(errorA.message, /shading/);
  assert.equal(puts.length, putsBeforeA, 'unavailable capture must not publish an artifact');
  report.evidence.A = { view: renderingView, error: errorA, artifactPublished: puts.length !== putsBeforeA, pseudoSheetCreated: false };

  await setWorkspace('rendering');
  const restoreOrigin = viewOf(await readView());
  assert.equal(restoreOrigin.viewAvailable, false);
  const restoredSheet = await captureSheet('B-restore', { restoreWorkspaceOnCapture: true });
  const afterB = viewOf(await readView());
  assert.equal(afterB.workspace, restoreOrigin.workspace, 'restoreWorkspaceOnCapture must restore the original workspace');
  report.evidence.B = { before: restoreOrigin, after: afterB, sheet: { ...restoredSheet, bytes: restoredSheet.bytes } };

  await setWorkspace('modeling');
  const beforeC = viewOf(await readView());
  assert.equal(beforeC.viewAvailable, true);
  const cSheet = await captureSheet('C-modeling');
  const afterC = viewOf(await readView());
  assert.equal(afterC.workspace, 'modeling');
  report.evidence.C = { before: beforeC, after: afterC, sheet: { ...cSheet, bytes: cSheet.bytes } };

  await setWorkspace('modeling');
  for (const workspace of workspaces) {
    await setWorkspace(workspace);
    const view = viewOf(await readView());
    let behavior;
    if (view.viewAvailable === false) {
      try { await captureSheet(`table-${workspace}`); behavior = { status: 'unexpected-success' }; }
      catch (error) { behavior = { status: error.code, message: error.message }; }
      assert.equal(behavior.status, 'CAPABILITY_UNAVAILABLE');
    } else {
      const result = await captureSheet(`table-${workspace}`);
      behavior = { status: 'success', artifactId: result.artifactId, sha256: result.sha256, bytes: result.bytes, views: result.views };
    }
    report.workspaceTable.push({ workspace, viewAvailable: view.viewAvailable, behavior });
  }
  await setWorkspace('modeling');
} catch (error) {
  runError = error;
  report.failure = errorRecord(error);
} finally {
  if (probeAttempted && !controlPaused) {
    try { report.cleanup = await cleanupProbe(); }
    catch (error) { report.cleanup = { failure: errorRecord(error), cleanupScriptExecuted: false }; }
  } else if (probeAttempted && controlPaused) {
    report.cleanup = { blocked: 'CONTROL_PAUSED: writes were stopped; probe cleanup not attempted while paused.' };
  } else {
    report.cleanup = { cleanupScriptExecuted: false, reason: 'probe creation was not attempted' };
  }
  await writeFile(join(runDir, 'report.json'), JSON.stringify(report, null, 2));
  console.log(JSON.stringify(report, null, 2));
  await viewport.dispose();
}
if (runError) throw runError;
if (report.cleanup?.failure) throw new Error('V7Sheet cleanup failed; see report.json');
