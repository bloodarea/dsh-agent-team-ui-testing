// Real Blender regression: node tests/acceptance/blender-v7-garment-clearance.mjs [--baseline]
// Uses an independent visible runtime; does not touch an existing project.
// --pose additionally runs the independent strict pose regression after Rest.
// A green Rest curve alone never establishes an animation clearance guarantee.
import assert from 'node:assert/strict';
import { appendFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/index.js';

process.env.PYTHONDONTWRITEBYTECODE = '1';
const baseline = process.argv.includes('--baseline');
const root = fileURLToPath(new URL('../../', import.meta.url));
const outputRoot = join(root, 'output/blender-v7/garment-clearance');
const runDir = join(outputRoot, `${baseline ? 'baseline' : 'fixed'}-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const save = (name, value) => writeFileSync(join(runDir, name), JSON.stringify(value, null, 2));
const report = { taskId: 'V7-W3-FIX-SHELL', baseline, runDir, launches: [], separation: [], curve: [], tiny: [], captures: [],
  method: 'Unchanged BVHTree.FromBMesh overlap pairs and nearest-body signed vertex distances; raw and evaluated shell measured separately in world space. Strict intersections === 0 and minSignedDistance > 0.',
  visualVerdict: 'Reserved for human review.' };
const workspaceKey = `v7-garment-clearance-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceId: workspaceKey, workspaceRoot: root, owner: workspaceKey };
const store = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: r => r.authorizeStore?.(r) ?? false });
const viewport = createBlenderViewport({
  blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe',
  commandTimeoutMs: 300000, workspaceRoot: root,
  spawnProcess(executable, args, options) {
    assert.ok(!args.includes('--background'), 'Visible independent GUI required');
    const child = spawn(executable, args, { ...options, env: { ...options.env, PYTHONDONTWRITEBYTECODE: '1' } });
    report.launches.push({ executable, args, pid: child.pid }); save('launches.json', report.launches);
    child.stdout?.on('data', bytes => appendFileSync(join(runDir, 'blender.stdout.log'), bytes));
    child.stderr?.on('data', bytes => appendFileSync(join(runDir, 'blender.stderr.log'), bytes));
    return child;
  },
});
const entry = createBlenderEnvironmentEntry({ viewport, artifactStore: store, resolveContext: async () => context });
const tools = new Map(entry.tools.map(t => [t.name, t]));
let live, sequence = 0;
const bound = () => ({ targetId: live.targetId, generation: live.generation });
const persist = () => { save('report.json', report); writeFileSync(join(outputRoot, baseline ? 'baseline-report.json' : 'latest-report.json'), JSON.stringify(report, null, 2)); };
async function invoke(name, args) {
  const seq = ++sequence;
  try {
    let result;
    for (let attempt = 0; ; attempt++) {
      try {
        if (name === 'blender_view') {
          const { action, targetId, generation, ...payload } = args;
          const data = await viewport.command({ id: `clearance-view-${seq}`, targetId: workspaceKey, generation: 1, op: `view.${action}`, payload }, undefined, workspaceKey);
          result = { ok: true, data };
        } else result = await tools.get(name).execute(args, {});
        break;
      } catch (e) { if (!['BUSY', 'BLENDER_BUSY'].includes(e.code) || attempt >= 20) throw e; await delay(500); }
    }
    save(`receipt-${seq}.json`, { name, args, result });
    assert.notEqual(result.ok, false, JSON.stringify(result)); return result;
  } catch (e) { save(`receipt-${seq}.json`, { name, args, error: { code: e.code, message: e.message, details: e.details } }); throw e; }
}
async function script(label, code) {
  const result = await invoke('blender_scene_apply', { action: 'apply', ...bound(), ops: [{
    opId: 'script.exec', stepId: `clearance_${++sequence}_${label}`, args: {
      code: 'import bpy\nimport math\nimport bmesh\nfrom mathutils import bvhtree\nimport dsh_blender_kit as kit\n' + code,
      allowUnmanaged: true, limits: { timeoutMs: 120000, maxTriangles: 2000000 },
    },
  }] });
  assert.equal(result.effectState, 'committed', JSON.stringify(result)); return result;
}
async function measure(label, code) {
  const marker = `V7CLEARANCE|${label}|`;
  await script(label, code + `\nprint('${marker}' + str(metrics), flush=True)`);
  for (let attempt = 0; attempt < 50; attempt++) {
    const line = readFileSync(join(runDir, 'blender.stdout.log'), 'utf8').split(/\r?\n/).findLast(l => l.startsWith(marker));
    if (line) return JSON.parse(line.slice(marker.length).replaceAll("'", '"').replaceAll('True', 'true').replaceAll('False', 'false').replaceAll('None', 'null'));
    await delay(100);
  }
  throw new Error(`Missing measurement ${label}`);
}
async function capture(label, args) {
  let result = await invoke('blender_capture', { action: 'capture', ...bound(), ...args });
  if (result.data.jobId) {
    const jobId = result.data.jobId, deadline = Date.now() + 300000;
    while (Date.now() < deadline) {
      await delay(700);
      const state = (await invoke('blender_job', { action: 'status', jobId })).data.state;
      if (['failed', 'cancelled'].includes(state)) throw new Error(`Capture ${state}`);
      if (state === 'succeeded') { result = await invoke('blender_job', { action: 'result', jobId }); break; }
    }
  }
  const data = result.data.result ?? result.data;
  assert.ok(data.artifactId, JSON.stringify(result));
  const item = await store.get({ workspaceId: workspaceKey, actor: workspaceKey, authorizeStore: () => true, artifactId: data.artifactId });
  const path = join(runDir, label + '.png'); writeFileSync(path, item.bytes);
  report.captures.push({ label, path, width: item.bytes.readUInt32BE(16), height: item.bytes.readUInt32BE(20) }); persist();
}
const observer = `
def observe_shell(body, garment, evaluated):
    bpy.context.view_layer.update()
    deps=bpy.context.evaluated_depsgraph_get()
    be=body.evaluated_get(deps)
    bs=be.to_mesh()
    ge=garment.evaluated_get(deps) if evaluated else None
    gs=ge.to_mesh() if evaluated else garment.data
    bm=bmesh.new()
    gm=bmesh.new()
    bm.from_mesh(bs)
    gm.from_mesh(gs)
    bm.transform(body.matrix_world)
    gm.transform(garment.matrix_world)
    bm.normal_update()
    gm.normal_update()
    bt=bvhtree.BVHTree.FromBMesh(bm)
    gt=bvhtree.BVHTree.FromBMesh(gm)
    signed=[]
    for vertex in gm.verts:
        point,normal,index,distance=bt.find_nearest(vertex.co)
        signed.append((vertex.co-point).dot(normal))
    negatives=[list(v.co) for v,d in zip(gm.verts,signed) if d<0]
    worst=list(list(gm.verts)[signed.index(min(signed))].co)
    result={'intersectionPairs':len(bt.overlap(gt)),'minSignedDistance':min(signed),'meanSignedDistance':sum(signed)/len(signed),'negativeVertices':sum(d<0 for d in signed),'samples':len(signed),'finite':all(math.isfinite(d) for d in signed),'nonManifoldEdges':sum(not e.is_manifold for e in gm.edges),'worstPosition':worst,'negativeBBox':{'min':[min(p[a] for p in negatives) for a in range(3)],'max':[max(p[a] for p in negatives) for a in range(3)]} if negatives else None}
    bm.free()
    gm.free()
    be.to_mesh_clear()
    if ge:
        ge.to_mesh_clear()
    return result

def observe_collar_thickness(garment):
    # Measure physical wall separation with rays from original face centres
    # along their normals to the corresponding evaluated OUTER surface.
    bpy.context.view_layer.update()
    ge=garment.evaluated_get(bpy.context.evaluated_depsgraph_get())
    gs=ge.to_mesh()
    raw=garment.data
    count=len(raw.vertices)
    if len(gs.vertices)!=2*count:
        raise ValueError('Unexpected Solidify layer count')
    first_error=max((gs.vertices[i].co-v.co).length for i,v in enumerate(raw.vertices))
    second_error=max((gs.vertices[i+count].co-v.co).length for i,v in enumerate(raw.vertices))
    if min(first_error,second_error)>1e-6:
        raise ValueError('Cannot establish original/outer vertex correspondence')
    outer_offset=count if first_error<second_error else 0
    outer_tree=bvhtree.BVHTree.FromPolygons([gs.vertices[i+outer_offset].co for i in range(count)], [list(p.vertices) for p in raw.polygons])
    bm=bmesh.new()
    bm.from_mesh(raw)
    bm.normal_update()
    collar={v.index for v in bm.verts if v.is_boundary and v.co.z>garment['kit.z_max']-.02 and abs(v.co.x)<.15}
    samples=[]
    tested=0
    for face in bm.faces:
        if not any(v.index in collar for v in face.verts):
            continue
        tested+=1
        centre=face.calc_center_median()
        epsilon=1e-7
        point,normal,index,distance=outer_tree.ray_cast(centre+face.normal*epsilon,face.normal,garment['kit.thickness']*4)
        if point is not None:
            samples.append({'position':list(centre),'thickness':distance+epsilon})
    if not samples:
        raise ValueError('No collar wall-thickness ray hit')
    lowest=min(s['thickness'] for s in samples)
    metrics={'method':'Ray from inner collar-adjacent face centre along its normal to outer layer; distance in metres. No rim faces included.','nominalThickness':garment['kit.thickness'],'collarBoundaryVertices':len(collar),'testedFaces':tested,'hitFaces':len(samples),'minFaceNormalThickness':lowest,'meanFaceNormalThickness':sum(s['thickness'] for s in samples)/len(samples),'maxFaceNormalThickness':max(s['thickness'] for s in samples),'minToNominalRatio':lowest/garment['kit.thickness'],'thinnestSample':next(s for s in samples if s['thickness']==lowest),'layerCorrespondenceMaxError':min(first_error,second_error)}
    bm.free()
    ge.to_mesh_clear()
    return metrics
`;
const green = row => row.intersectionPairs === 0 && row.minSignedDistance > 0 && row.negativeVertices === 0 && row.finite;
try {
  const startup = await viewport.frame({ input: [], size: [1100, 800], editors: [] }, undefined, workspaceKey, undefined, root);
  writeFileSync(join(runDir, 'startup.png'), startup.png ?? startup);
  const hello = await viewport.command({ id: 'clearance-hello', targetId: workspaceKey, generation: 1, op: 'hello', payload: {} }, undefined, workspaceKey);
  report.blenderVersion = hello.version;
  live = (await invoke('blender_project', { action: 'list' })).data.projects[0].live;
  report.pid = viewport.status(workspaceKey).pid;
  assert.equal(report.pid, report.launches[0].pid);
  report.controls = await measure('body', `for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj,do_unlink=True)
body=kit.character.build_organic_base(height=1.75,name='V7KitLiveBody')
body.color=(.58,.31,.19,1)
metrics={'bodyObject':body.name,'bodyMesh':body.data.name,'bodyVertices':len(body.data.vertices),'bodyTransform':[list(body.location),list(body.rotation_euler),list(body.scale)],'bodyModifiers':[m.type for m in body.modifiers],'bodyCoordinateChecksum':[sum(v.co[a] for v in body.data.vertices) for a in range(3)]}`);
  for (const clearance of (baseline ? [.004, .016] : [.004, .008, .012, .016, .024, .0001, .000001])) {
    const label = String(clearance).replace('.', '_');
    const row = await measure('gap_' + label, observer + `
body=bpy.data.objects['V7KitLiveBody']
garment=kit.character.create_garment_shell(body,clearance=${clearance},thickness=.01,name='V7Clearance${label}')
garment.color=(.035,.23,.4,1)
solid=garment.modifiers[0]
${baseline ? 'solid.use_even_offset=True' : ''}
metrics={'clearance':${clearance},'zMin':garment['kit.z_min'],'zMax':garment['kit.z_max'],'thickness':garment['kit.thickness'],'evenOffset':solid.use_even_offset,'raw':observe_shell(body,garment,False),'evaluated':observe_shell(body,garment,True)}
${baseline ? `solid.use_even_offset=False
metrics['withoutEvenOffset']=observe_shell(body,garment,True)
solid.use_even_offset=True` : ''}
${!baseline && clearance === .016 ? "metrics['collarThickness']=observe_collar_thickness(garment)" : ''}
garment.hide_set(True)
garment.hide_render=True`);
    if (baseline) report.separation.push(row);
    else (clearance < .001 ? report.tiny : report.curve).push(row);
    persist(); console.log(JSON.stringify(row));
  }
  if (baseline) {
    const [tight, wide] = report.separation;
    report.rootCause = { tightRawAndEvaluatedClear: green(tight.raw) && green(tight.evaluated),
      wideRawClear: green(wide.raw), wideEvenThicknessPenetrates: wide.evaluated.intersectionPairs > 0 && wide.evaluated.minSignedDistance < 0,
      wideConstantThicknessClear: green(wide.withoutEvenOffset) };
    assert.ok(Object.values(report.rootCause).every(Boolean), 'Legacy Solidify root-cause separation did not reproduce');
  }
  if (!baseline) {
    report.curvePass = report.curve.every(row => green(row.raw) && green(row.evaluated) && row.evaluated.nonManifoldEdges === 0);
    // Tiny gaps have the separately requested finite/no-crash contract. Keep
    // their overlap counts visible; never relax the five main curve predicates.
    report.tinyCriteria = 'No exception/NaN, all signed distances finite and positive, no negative vertices, closed evaluated rims. Overlap counts are recorded, not asserted zero for the separate sub-millimetre stability probes.';
    report.tinyPass = report.tiny.every(row => [row.raw, row.evaluated].every(m => m.finite && m.minSignedDistance > 0 && m.negativeVertices === 0) && row.evaluated.nonManifoldEdges === 0);
    report.numericPass = report.curvePass && report.tinyPass;
    await invoke('blender_view', { action: 'set', ...bound(), changes: { workspace: 'modeling', shading: 'SOLID', overlays: { showOverlays: false } } });
    await script('show_016', `garment=bpy.data.objects['V7Clearance0_016']
garment.hide_set(False)
garment.hide_render=False
for area in bpy.context.screen.areas:
    if area.type=='VIEW_3D':
        area.spaces.active.shading.color_type='OBJECT'`);
    await invoke('blender_view', { action: 'set', ...bound(), changes: { projection: 'ORTHO', location: [0, -.0394, .875], distance: 3.2 } });
    const options = { source: 'inspection_sheet', views: ['front', 'right', 'top', 'iso_3_4'], layout: '2x2', shading: 'SOLID', size: { width: 1100, height: 800 }, budget: { maxTotalPixels: 4000000, maxOutputBytes: 16000000 } };
    await capture('clearance-016-body-garment-four-views', options);
    await invoke('blender_view', { action: 'set', ...bound(), changes: { projection: 'ORTHO', location: [.20, 0, 1.32], distance: .55, overlays: { showOverlays: false } } });
    await capture('clearance-016-armpit-closeup-four-views', options);
    await invoke('blender_view', { action: 'set', ...bound(), changes: { projection: 'ORTHO', location: [0, 0, 1.51], distance: .50 } });
    await capture('clearance-016-collar-closeup-four-views', options);
    const collar = report.curve.find(row => row.clearance === .016).collarThickness;
    assert.ok(collar.hitFaces > 0 && collar.minFaceNormalThickness > 0, 'Collar wall thickness must be measurable and positive');
    assert.ok(report.numericPass, 'Strict clearance curve or tiny-gap stability regression failed');
  }
} catch (e) { report.error = { code: e.code, message: e.message, stack: e.stack }; process.exitCode = 1; }
finally {
  report.finishedAt = new Date().toISOString(); persist();
  try { await entry.dispose(); } finally { await viewport.dispose(); }
  if (!baseline && process.argv.includes('--pose')) {
    const poseScript = join(root, 'tests/acceptance/blender-v7-garment-pose.mjs');
    const pose = spawn(process.execPath, [poseScript], { cwd: root, env: process.env, stdio: 'inherit' });
    const exitCode = await new Promise((resolve, reject) => { pose.on('error', reject); pose.on('exit', resolve); });
    report.poseRegression = { frames: [1, 24, 44, 60], criteria: 'intersectionPairs === 0, minSignedDistance > 0, negativeVertices === 0; unchanged poses', exitCode };
    report.combinedPass = report.numericPass === true && exitCode === 0;
    if (!report.combinedPass) process.exitCode = 1;
    persist();
  }
  console.log(JSON.stringify({ report: join(runDir, 'report.json'), numericPass: report.numericPass, combinedPass: report.combinedPass, error: report.error ?? null }));
}
