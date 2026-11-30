import { writeFile, mkdir } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createHash } from 'node:crypto';
import { setTimeout as delay } from 'node:timers/promises';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/index.js';

const ROOT = fileURLToPath(new URL('../../', import.meta.url));
const ABS_PROJECT = join(ROOT, 'output/blender-v7/blind/C-20261129-executor16/ranger-editable.blend');
const OUT = join(ROOT, 'output/blender-v7/blind/C-20261129-executor16');
await mkdir(OUT, { recursive: true });
const workspaceKey = `v7-run-c-capture-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceId: workspaceKey, workspaceRoot: ROOT, owner: workspaceKey };
const abort = new AbortController();
const report = { taskId: 'V7-W3-RUN-C', phase: 'final-render', workspaceKey, steps: [], captures: [], startedAt: new Date().toISOString() };
const viewport = createBlenderViewport({ blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe', commandTimeoutMs: 300000, workspaceRoot: ROOT });
const store = new ArtifactStore({ rootDir: join(OUT, 'artifacts-capture'), authorize: r => r.authorizeStore?.(r) ?? false });
const entry = createBlenderEnvironmentEntry({ viewport, artifactStore: store, resolveContext: async () => context });
const tools = new Map(entry.tools.map(t => [t.name, t]));
let seq = 0, opSeq = 0;
async function invoke(name, args) {
  const result = await tools.get(name).execute(args, { signal: abort.signal });
  report.steps.push({ seq: ++seq, tool: name, args, result });
  if (result?.ok === false) throw Object.assign(new Error(`${name} failed: ${JSON.stringify(result)}`), { code: result.error?.code, details: result.error?.details });
  return result;
}
async function applyScript(label, code) {
  return invoke('blender_scene_apply', { action: 'apply', ...live, ops: [{ opId: 'script.exec', opVersion: 1, stepId: `c_${++opSeq}_${label}`, args: { code, allowUnmanaged: true, limits: { timeoutMs: 90000, maxTriangles: 1000000 } } }] });
}
async function capture(label, frame) {
  await applyScript(`frame_${frame}`, `import bpy\nbpy.context.scene.frame_set(${frame})\nprint('FRAME_SET', bpy.context.scene.frame_current)`);
  const result = await invoke('blender_capture', { action: 'capture', ...live, source: 'render', engine: 'EEVEE', samples: 32, resolution: { width: 1200, height: 900 }, timeoutMs: 300000 });
  let data = result.data?.result ?? result.data;
  if (data?.jobId) {
    const jobId = data.jobId;
    for (;;) {
      await delay(1000);
      const state = await invoke('blender_job', { action: 'status', jobId });
      const status = state.data?.state ?? state.data?.job?.state;
      if (['succeeded', 'failed', 'cancelled'].includes(status)) {
        if (status !== 'succeeded') throw new Error(`render ${label} job ${status}: ${JSON.stringify(state)}`);
        const finished = await invoke('blender_job', { action: 'result', jobId });
        data = finished.data?.result ?? finished.data;
        break;
      }
    }
  }
  if (!data?.artifactId) throw new Error(`render ${label} missing artifactId: ${JSON.stringify(result)}`);
  const artifact = await store.get({ workspaceId: workspaceKey, actor: workspaceKey, authorizeStore: () => true, artifactId: data.artifactId });
  const png = artifact.bytes;
  if (png.subarray(0, 8).toString('hex') !== '89504e470d0a1a0a') throw new Error(`${label} artifact is not PNG`);
  const path = join(OUT, `render-${label}.png`);
  await writeFile(path, png);
  const row = { label, frame, engine: data.engine, samples: data.samples, source: data.source, artifactId: data.artifactId, path, width: png.readUInt32BE(16), height: png.readUInt32BE(20), bytes: png.length, sha256: createHash('sha256').update(png).digest('hex') };
  report.captures.push(row);
  return row;
}
let live;
try {
  await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey, undefined, ROOT);
  const hello = await viewport.command({ id: 'hello-c-run', targetId: workspaceKey, generation: 1, op: 'hello', payload: {} }, abort.signal, workspaceKey);
  report.version = hello.version;
  const opened = await invoke('blender_project', { action: 'open', path: ABS_PROJECT });
  report.opened = { projectPath: opened.data?.project?.projectPath ?? opened.data?.projectPath, objectCount: opened.data?.project?.objects?.length ?? opened.data?.objects?.length };
  live = opened.data?.project?.live ?? opened.data?.live;
  if (!live) live = (await invoke('blender_project', { action: 'list' })).data.projects[0].live;
  report.live = live;
  if (process.argv.includes('--sheet-probe')) {
    await applyScript('sheet_probe_frame_camera', `import bpy\\nimport dsh_blender_kit as kit\\nsubjects=[o for o in bpy.context.scene.objects if o.type=='MESH' and (o.vertex_groups or o.name=='SoftRangerCape')]\\ncam=kit.lookdev.frame_camera(subjects,fill_ratio=0.7,azimuth_deg=-35.0,elevation_deg=12.0)\\nprint('CAMERA_SET',cam.name)`);
    report.sheetProbe = { afterFrameCamera: await invoke('blender_view', { action: 'get', ...live }), frames: {} };
    for (const phase of ['cameraProjection', 'perspectiveProjection']) {
      if (phase === 'perspectiveProjection') {
        await invoke('blender_view', { action: 'set', ...live, changes: { projection: 'PERSP' } });
        report.sheetProbe.afterPerpSet = await invoke('blender_view', { action: 'get', ...live });
      }
      report.sheetProbe.frames[phase] = [];
      for (const preset of ['front', 'right', 'top', 'iso_3_4']) {
        await invoke('blender_view', { action: 'preset', ...live, preset });
        const cap = await invoke('blender_capture', { action: 'capture', ...live, source: 'live', shading: 'SOLID', size: { width: 800, height: 600 }, budget: { maxTotalPixels: 3000000, maxOutputBytes: 12000000 } });
        const data = cap.data?.result ?? cap.data;
        const artifact = await store.get({ workspaceId: workspaceKey, actor: workspaceKey, authorizeStore: () => true, artifactId: data.artifactId });
        const path = join(OUT, `probe-${phase}-${preset}.png`);
        await writeFile(path, artifact.bytes);
        report.sheetProbe.frames[phase].push({ preset, path, sha256: createHash('sha256').update(artifact.bytes).digest('hex'), bytes: artifact.bytes.length, artifactId: data.artifactId });
      }
    }
    report.status = 'SHEET_PROBE';
  } else if (process.argv.includes('--verify-only')) {
    report.verification = {};
    try {
      report.verification.animationRaw = await viewport.command({ id: `c-raw-animation-${Date.now()}`, targetId: workspaceKey, generation: 1, op: 'scene.query', payload: { kind: 'animation', ids: ['RangerRig'], sampleFrames: [1, 20, 40, 60], limit: 100 } }, abort.signal, workspaceKey);
    } catch (e) { report.verification.animationRaw = { error: { code: e.code ?? null, message: e.message, details: e.details ?? null } }; }
    const cases = [
      ['animation', 'blender_scene_query', { action: 'query', ...live, kind: 'animation', ids: ['RangerRig'], sampleFrames: [1, 20, 40, 60], limit: 100 }],
      ['rig', 'blender_verify', { action: 'verify', source: 'live', ...live, assertions: [{ id: 'ranger-rig', kind: 'rig', subject: 'RangerBody', expected: { unweightedVertices: 0 } }] }],
      ['assembly', 'blender_verify', { action: 'verify', source: 'live', ...live, assertions: [{ id: 'tunic-body-assembly', kind: 'assembly', subject: 'ForestTunic', reference: 'RangerBody', expected: { support: true } }] }],
      ['topology', 'blender_verify', { action: 'verify', source: 'live', ...live, assertions: [{ id: 'ranger-body-topology', kind: 'topology', subject: 'RangerBody', expected: { nonManifoldEdges: 0, looseParts: 1, maxTriangles: 300000 } }] }],
    ];
    for (const [label, name, args] of cases) {
      try { report.verification[label] = await invoke(name, args); }
      catch (e) { report.verification[label] = { error: { code: e.code ?? null, message: e.message, details: e.details ?? null } }; }
    }
    report.status = 'VERIFY_ONLY';
  } else {
  const lookdev = await applyScript('lookdev', `import bpy\nimport dsh_blender_kit as kit\nsubjects=[o for o in bpy.context.scene.objects if o.type=='MESH' and (o.vertex_groups or o.name=='SoftRangerCape')]\ncam=kit.lookdev.frame_camera(subjects,fill_ratio=0.7,azimuth_deg=-35.0,elevation_deg=12.0)\nlights=kit.lookdev.setup_lighting(subjects,mood='studio')\nworld=kit.lookdev.clean_world_bg(color=(0.14,0.14,0.16),strength=0.6)\nprint('LOOKDEV_RESULT',cam.name,len(subjects),cam.data.type,len(lights),world.name)`);
  report.lookdev = lookdev;
  for (const [frame, label] of [[1, 'Rest'], [20, 'pose20'], [40, 'pose40'], [60, 'pose60']]) await capture(label, frame);
  report.status = report.captures.length === 4 ? 'PASS' : 'FAIL';
  }
} catch (e) {
  report.status = 'FAIL';
  report.error = { code: e.code ?? null, message: e.message ?? String(e), details: e.details ?? null };
} finally {
  report.finishedAt = new Date().toISOString();
  const reportName = process.argv.includes('--sheet-probe') ? 'sheet-probe-report.json' : process.argv.includes('--verify-only') ? 'verification-report.json' : 'capture-report.json';
  await writeFile(join(OUT, reportName), JSON.stringify(report, null, 2));
  console.log(JSON.stringify({ status: report.status, live: report.live, lookdev: report.lookdev?.data?.effectState, captures: report.captures, error: report.error ?? null }, null, 2));
}
if (report.status === 'FAIL') process.exitCode = 1;
