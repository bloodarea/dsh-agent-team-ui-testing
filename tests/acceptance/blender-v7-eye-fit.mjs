// Independent real-Blender regression: node tests/acceptance/blender-v7-eye-fit.mjs
// Creates its own viewport; never binds to the shared Blender instance.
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
const root = fileURLToPath(new URL('../../', import.meta.url));
const outputRoot = join(root, 'output/blender-v7/eye-fit');
const runDir = join(outputRoot, `eye-fit-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const save = (name, value) => writeFileSync(join(runDir, name), JSON.stringify(value, null, 2));
const report = {
  taskId: 'V7-FIX-EYE', runDir, launches: [], heights: [], captures: [],
  attribution: 'Capability gap: the previous kit exported 22 joint anchors and no eye anchors or eyeball objects. The creative script had to invent placement; its broad-band minimum-Y sampling was the immediate cause, not a sufficient reason to classify the kit as defect-free.',
  priorEvidence: { source: 'Supplied V7-M4-03 measurements, not rerun here', frame1CentreGapMm: [21.58, 21.72], frame40CentreGapMm: [19.01, 24.09], globeRadiusMm: 5.83 },
  method: 'Independent BVHTree nearest-point distance from actual globe centres to the final body render-loop triangles (avoids a different diagonal when retessellating nonplanar voxel quads); signed distances of all globe vertices additionally prove intersection/embedding. Refresh the evaluated mesh after remesh, smoothing and height bake before native ray casting; reconstruct each surface hit and require its independent BVH residual below 1 micrometre to catch stale geometry. Values in metres unless labelled Mm.',
  verificationNotes: [
    'For voxel-remeshed nonplanar quads, observers must use mesh.calc_loop_triangles() and BVHTree.FromPolygons(all_triangles=True) to match Blender surface triangulation; independently retessellating the quads can introduce apparent micrometre-scale differences.',
    'The evaluated-mesh refresh is defensive. This regression does not establish a stale-cache defect.',
    'Native automatic-weight binding requires visible meshes and rig linked to the active view layer; unhide test objects before binding.',
  ],
  knownLimitations: 'The base has connected eyelid rings and a configurable signed eye_offset_ratio (default -0.15, slightly inside the surface; pass 0.5 explicitly for legacy protruding placement). At default proportions roughly one quarter of the globe surface is exposed. The anchors already include the offset; do not add it again. Full brow, nasal-wing, cheek and mouth anatomy still needs sculpting; natural-eye visual quality remains PARTIAL.',
  visualVerdict: 'Pending direct image inspection.',
};
const workspaceKey = `v7-eye-fit-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceId: workspaceKey, workspaceRoot: root, owner: workspaceKey };
const store = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: r => r.authorizeStore?.(r) ?? false });
const viewport = createBlenderViewport({
  blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe',
  commandTimeoutMs: 300000, workspaceRoot: root,
  spawnProcess(executable, args, options) {
    assert.ok(!args.includes('--background'), 'Independent visible GUI required');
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
const persist = () => { save('report.json', report); writeFileSync(join(outputRoot, 'latest-report.json'), JSON.stringify(report, null, 2)); };
async function invoke(name, args) {
  const seq = ++sequence;
  try {
    let result;
    for (let attempt = 0; ; attempt++) {
      try { result = await tools.get(name).execute(args, {}); break; }
      catch (e) { if (!['BUSY', 'BLENDER_BUSY'].includes(e.code) || attempt >= 20) throw e; await delay(500); }
    }
    save(`receipt-${seq}.json`, { name, args, result });
    assert.notEqual(result.ok, false, JSON.stringify(result)); return result;
  } catch (e) { save(`receipt-${seq}.json`, { name, args, error: { code: e.code, message: e.message, details: e.details } }); throw e; }
}
async function script(label, code) {
  const result = await invoke('blender_scene_apply', { action: 'apply', ...bound(), ops: [{
    opId: 'script.exec', stepId: `eye_${++sequence}_${label}`, args: {
      code: 'import bpy\nimport math\nimport bmesh\nfrom mathutils import Vector, bvhtree\nimport dsh_blender_kit as kit\n' + code,
      allowUnmanaged: true, limits: { timeoutMs: 120000, maxTriangles: 2000000 },
    },
  }] });
  assert.equal(result.effectState, 'committed', JSON.stringify(result)); return result;
}
async function measure(label, code) {
  const marker = `V7EYEFIT|${label}|`;
  await script(label, code + `\nprint('${marker}' + str(metrics), flush=True)`);
  for (let attempt = 0; attempt < 50; attempt++) {
    const line = readFileSync(join(runDir, 'blender.stdout.log'), 'utf8').split(/\r?\n/).findLast(l => l.startsWith(marker));
    if (line) return JSON.parse(line.slice(marker.length).replaceAll("'", '"').replaceAll('True', 'true').replaceAll('False', 'false').replaceAll('None', 'null'));
    await delay(100);
  }
  throw new Error(`Missing measurement ${label}`);
}
async function capture(label) {
  let result = await invoke('blender_capture', { action: 'capture', ...bound(), source: 'render', engine: 'EEVEE', resolution: { width: 1100, height: 1100 }, samples: 64, timeoutMs: 300000 });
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
def observe_eyes(body, globes):
    bpy.context.view_layer.update()
    mesh=body.data
    # Use Blender render-loop triangles. Retessellating nonplanar voxel quads
    # independently can pick another diagonal and change the sampled surface.
    mesh.calc_loop_triangles()
    tree=bvhtree.BVHTree.FromPolygons([v.co for v in mesh.vertices],[list(t.vertices) for t in mesh.loop_triangles],all_triangles=True)
    rows=[]
    for eye in globes:
        centre=body.matrix_world.inverted() @ eye.matrix_world.translation
        point,normal,index,distance=tree.find_nearest(centre)
        signed=(centre-point).dot(normal)
        key='eye.'+eye.name[-1]
        fitted_surface=Vector(body['kit.anchors'][key])-Vector(body['kit.eye_normals'][key])*body['kit.eye_offset']
        fitted_nearest,fitted_normal,fitted_index,projection_residual=tree.find_nearest(fitted_surface)
        globe_signed=[]
        for v in eye.data.vertices:
            co=body.matrix_world.inverted() @ eye.matrix_world @ v.co
            nearest,n,face,d=tree.find_nearest(co)
            globe_signed.append((co-nearest).dot(n))
        rows.append({'name':eye.name,'anchor':list(body['kit.anchors']['eye.'+eye.name[-1]]),'centre':list(centre),'surface':list(point),'surfaceNormal':list(normal),'anchorNormal':list(body['kit.eye_normals']['eye.'+eye.name[-1]]),'distance':distance,'distanceMm':distance*1000,'projectionResidual':projection_residual,'signedDistance':signed,'radius':body['kit.eye_radius'],'distanceToRadiusRatio':distance/body['kit.eye_radius'],'globeMinSignedDistance':min(globe_signed),'globeMaxSignedDistance':max(globe_signed),'globeEmbedded':min(globe_signed)<0<max(globe_signed)})
    return rows
`;
try {
  const startup = await viewport.frame({ input: [], size: [1100, 900], editors: [] }, undefined, workspaceKey, undefined, root);
  writeFileSync(join(runDir, 'startup.png'), startup.png ?? startup);
  const hello = await viewport.command({ id: 'eye-hello', targetId: workspaceKey, generation: 1, op: 'hello', payload: {} }, undefined, workspaceKey);
  report.blenderVersion = hello.version;
  live = (await invoke('blender_project', { action: 'list' })).data.projects[0].live;
  report.pid = viewport.status(workspaceKey).pid;
  assert.equal(report.pid, report.launches[0].pid);
  await script('clear_own_scene', `for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj,do_unlink=True)`);
  for (const height of [1.60, 1.75, 1.95]) {
    const label = String(height).replace('.', '_');
    const row = await measure('height_' + label, observer + `
body=kit.character.build_organic_base(height=${height},name='EyeFitBody${label}')
initial_mesh_count=sum(obj.type=='MESH' and obj.name.startswith(body.name) for obj in bpy.data.objects)
globes=[]
for side in ('L','R'):
    eye=kit.geo.make_sphere(body['kit.eye_radius'],48,32,name='EyeFit${label}.'+side,location=body['kit.anchors']['eye.'+side])
    for face in eye.data.polygons:
        face.use_smooth=True
    globes.append(eye)
metrics={'height':${height},'heads':body['kit.heads'],'body':body.name,'bodyHeight':body.dimensions.z,'bodyVertices':len(body.data.vertices),'anchorNames':list(body['kit.anchors'].keys()),'initialMeshCount':initial_mesh_count,'radius':body['kit.eye_radius'],'offset':body['kit.eye_offset'],'eyes':observe_eyes(body,globes)}
body.hide_render=True
body.hide_set(True)
for eye in globes:
    eye.hide_render=True
    eye.hide_set(True)`);
    report.heights.push(row); persist(); console.log(JSON.stringify(row));
    assert.equal(row.initialMeshCount, 1, 'Kit should create one body mesh and no globes');
    assert.equal(row.anchorNames.length, 24);
    assert.ok(['eye.L', 'eye.R'].every(key => row.anchorNames.includes(key)));
    assert.ok(Math.abs(row.radius - height / 7.5 * .05) < 1e-10);
    for (const eye of row.eyes) {
      assert.ok(eye.signedDistance >= -.3 * eye.radius && eye.signedDistance < 0, JSON.stringify(eye));
      assert.ok(eye.globeEmbedded, JSON.stringify(eye));
      assert.ok(eye.projectionResidual < 1e-6, 'Anchor must use the final mesh surface: ' + JSON.stringify(eye));
      assert.ok(eye.distanceToRadiusRatio > 0 && eye.distanceToRadiusRatio <= .3, JSON.stringify(eye));
      assert.ok(Math.abs(eye.signedDistance - row.offset) < 1e-6, 'Measured centre depth must match the signed offset: ' + JSON.stringify(eye));
      // 默认值契约：H=1.75、默认比例时球心约在体内 1.75mm；改默认需同步本行。
      if (height === 1.75) assert.ok(Math.abs(eye.signedDistance * 1000 + 1.75) < .05, JSON.stringify(eye));
    }
  }
  const mid = report.heights.find(row => row.height === 1.75);
  report.scaling = report.heights.map(row => ({ height: row.height, expectedRatio: row.height / 1.75,
    measuredRatios: row.eyes.map((eye, i) => eye.distance / mid.eyes[i].distance) }));
  for (const row of report.scaling) for (const ratio of row.measuredRatios) assert.ok(Math.abs(ratio - row.expectedRatio) < .002, JSON.stringify(row));
  report.compatibility = await measure('rig_compatibility', `body=bpy.data.objects['EyeFitBody1_75']
body.hide_set(False)
anchors={key:tuple(value) for key,value in body['kit.anchors'].items()}
rig=kit.character.create_rig_from_anchors(anchors,name='EyeFitRig')
kit.character.bind_automatic_weights_clean([body],rig)
metrics={'boneNames':[bone.name for bone in rig.data.bones],'boneCount':len(rig.data.bones),'bodyArmatureModifiers':sum(m.type=='ARMATURE' and m.object==rig for m in body.modifiers),'emptyWeightVertices':sum(len(v.groups)==0 for v in body.data.vertices),'eyeBones':sum(b.name.startswith('eye') for b in rig.data.bones)}
rig.hide_set(True)`);
  assert.equal(report.compatibility.boneCount, 19);
  assert.equal(report.compatibility.bodyArmatureModifiers, 1);
  assert.equal(report.compatibility.emptyWeightVertices, 0);
  assert.equal(report.compatibility.eyeBones, 0);
  await script('prepare_closeup', `body=bpy.data.objects['EyeFitBody1_75']
body.hide_set(False)
body.hide_render=False
skin=kit.material.pbr_skin(name='EyeFitClay',base_color=(.28,.12,.065,1),roughness=.58)
white=kit.material.pbr_skin(name='EyeFitSclera',base_color=(.82,.85,.78,1),roughness=.3)
iris_mat=kit.material.pbr_skin(name='EyeFitIris',base_color=(.035,.12,.13,1),roughness=.4)
body.data.materials.clear()
body.data.materials.append(skin)
for side in ('L','R'):
    eye=bpy.data.objects['EyeFit1_75.'+side]
    eye.hide_set(False)
    eye.hide_render=False
    eye.data.materials.append(white)
    normal=Vector(body['kit.eye_normals']['eye.'+side])
    iris=kit.geo.make_sphere(body['kit.eye_radius']*.48,48,24,name='EyeFitIris.'+side,location=eye.location+normal*body['kit.eye_radius']*.94)
    iris.scale.z=.15
    iris.rotation_mode='QUATERNION'
    iris.rotation_quaternion=Vector((0,0,1)).rotation_difference(normal)
    iris.data.materials.append(iris_mat)
    for face in iris.data.polygons:
        face.use_smooth=True
proxy=kit.geo.make_box((.19,.24,.27),name='EyeFitFramingProxy',location=(0,-.01,1.63))
proxy.hide_render=True
proxy.hide_set(True)
bpy.context.scene.render.resolution_x=1100
bpy.context.scene.render.resolution_y=1100
bpy.context.scene.render.resolution_percentage=100
kit.lookdev.frame_camera([proxy],azimuth_deg=-90,elevation_deg=0,fill_ratio=.78,name='EyeFitCamera')
kit.lookdev.setup_lighting([proxy],mood='studio')
kit.lookdev.clean_world_bg(color=(.035,.045,.055),strength=.4)`);
  await capture('face-front');
  await script('side_camera', `proxy=bpy.data.objects['EyeFitFramingProxy']
kit.lookdev.frame_camera([proxy],azimuth_deg=0,elevation_deg=0,fill_ratio=.78,name='EyeFitCamera')`);
  await capture('face-side');
  report.numericPass = true; persist();
  console.log(JSON.stringify({ ok: true, runDir, centresMm: mid.eyes.map(row => row.distanceMm), scaling: report.scaling }));
} catch (e) {
  report.numericPass = false; report.error = { code: e.code, message: e.message, stack: e.stack }; persist();
  console.error(e); process.exitCode = 1;
} finally {
  await viewport.dispose(); persist();
}
