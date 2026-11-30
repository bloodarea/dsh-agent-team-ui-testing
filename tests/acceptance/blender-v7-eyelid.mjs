// Independent Blender eyelid regression. Run before editing with --baseline,
// then normally to compare the same uniform sphere samples and render cameras.
// --no-render skips only images; each run owns and disposes its own viewport.
import assert from 'node:assert/strict';
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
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
const outputRoot = join(root, 'output/blender-v7/eyelid');
const runDir = join(outputRoot, `${baseline ? 'baseline' : 'eyelid'}-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const save = (name, value) => writeFileSync(join(runDir, name), JSON.stringify(value, null, 2));
const report = {
  taskId: 'V7-FIX-EYELID', baseline, runDir, launches: [], captures: [],
  method: '4096 equal-area Fibonacci sphere samples per globe. Outside/inside is determined by majority parity across three BVH ray directions against final render-loop triangles; independent nearest-face signed distances and direction disagreements are also recorded. No forced eye-centre or radius adjustment. Topology measured directly from BMesh. All lengths are metres unless labelled Mm.',
  acceptedExposureRange: [.28, .50],
  acceptanceNote: 'Revised lead contract sets default eye_offset_ratio=-.15 and requires honest measured exposure even below .28. Original .30-.50 and interim .28-.50 outcomes are informational. Overall visual verdict remains PARTIAL; numeric exposure never substitutes for human judgement.',
  visualVerdict: 'PARTIAL: integrated eyelid geometry wraps the globe, but the simplified sculpt base lacks finished brow/nasal/cheek facial anatomy; isolated eyelids do not make a natural human eye.',
  observerNote: 'Ray advance is 10 micrometres. At scene Z~1.65m the former 0.1-micrometre advance caused repeated float32 BVH hits and ~8% direction disagreements; the corrected advance reduced them to 1-6/4096 on the last +.5R experiment. Every final exposure is measured with the corrected observer.',
};
const workspaceKey = `v7-eyelid-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceId: workspaceKey, workspaceRoot: root, owner: workspaceKey };
const store = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: r => r.authorizeStore?.(r) ?? false });
const viewport = createBlenderViewport({
  blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe',
  commandTimeoutMs: 300000, workspaceRoot: root,
  spawnProcess(executable, args, options) {
    assert.ok(!args.includes('--background'), 'Use an independent visible viewport');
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
const persist = () => {
  save('report.json', report);
  writeFileSync(join(outputRoot, baseline ? 'baseline-report.json' : 'latest-report.json'), JSON.stringify(report, null, 2));
};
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
    opId: 'script.exec', stepId: `eyelid_${++sequence}_${label}`, args: {
      code: 'import bpy\nimport math\nimport bmesh\nfrom mathutils import Vector, bvhtree\nimport dsh_blender_kit as kit\n' + code,
      allowUnmanaged: true, limits: { timeoutMs: 120000, maxTriangles: 2000000 },
    },
  }] });
  assert.equal(result.effectState, 'committed', JSON.stringify(result)); return result;
}
async function measure(label, code) {
  const marker = `V7EYELID|${label}|`;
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
def observe(body):
    mesh=body.data
    mesh.calc_loop_triangles()
    tree=bvhtree.BVHTree.FromPolygons([v.co for v in mesh.vertices],[list(t.vertices) for t in mesh.loop_triangles],all_triangles=True)
    rows=[]
    rays=[Vector(v).normalized() for v in ((.137,.967,.211),(-.279,.921,-.271),(-.410,.894,.173))]
    for side in ('L','R'):
        key='eye.'+side
        centre=Vector(body['kit.anchors'][key])
        radius=body['kit.eye_radius']
        point,normal,index,distance=tree.find_nearest(centre)
        fitted=centre-Vector(body['kit.eye_normals'][key])*body['kit.eye_offset']
        nearest,n,idx,residual=tree.find_nearest(fitted)
        outside=0
        signed_outside=0
        signed=[]
        ray_counts=[0,0,0]
        ray_disagreements=0
        sign_disagreements=0
        for i in range(4096):
            z=1-2*(i+.5)/4096
            az=i*math.pi*(3-math.sqrt(5))
            r=math.sqrt(1-z*z)
            sample=centre+radius*Vector((r*math.cos(az),r*math.sin(az),z))
            nearest,n,idx,d=tree.find_nearest(sample)
            gap=(sample-nearest).dot(n)
            signed.append(gap)
            signed_outside+=int(gap>0)
            votes=[]
            for ray_index,ray in enumerate(rays):
                hits=0
                origin=sample+ray*1e-7
                for step in range(16):
                    hit,n,idx,d=tree.ray_cast(origin,ray)
                    if hit is None:
                        break
                    hits+=1
                    origin=hit+ray*1e-5
                vote=int(hits%2==0)
                ray_counts[ray_index]+=vote
                votes.append(vote)
            outside+=int(sum(votes)>=2)
            ray_disagreements+=int(min(votes)!=max(votes))
            sign_disagreements+=int((sum(votes)>=2)!=(gap>0))
        rows.append({'side':side,'centre':list(centre),'radius':radius,'centreGapMm':distance*1000,'signedCentreGapMm':(centre-point).dot(normal)*1000,'projectionResidual':residual,'sampleCount':4096,'outsideCount':outside,'outsideRatio':outside/4096,'rayOutsideRatios':[n/4096 for n in ray_counts],'rayDisagreements':ray_disagreements,'nearestSignDisagreements':sign_disagreements,'nearestSignedOutsideRatio':signed_outside/4096,'minSigned':min(signed),'maxSigned':max(signed)})
    orbital_triangles=[]
    centres=[Vector(body['kit.anchors']['eye.'+side]) for side in ('L','R')]
    for tri in mesh.loop_triangles:
        centre=sum((mesh.vertices[i].co for i in tri.vertices),Vector((0,0,0)))/3
        if any((centre-eye).length<radius*3 for eye in centres):
            orbital_triangles.append(list(tri.vertices))
    orbital_tree=bvhtree.BVHTree.FromPolygons([v.co for v in mesh.vertices],orbital_triangles,all_triangles=True)
    self_pairs=[(a,b) for a,b in orbital_tree.overlap(orbital_tree) if a<b and not set(orbital_triangles[a]).intersection(orbital_triangles[b])]
    self_intersections=len(self_pairs)
    overlap_evidence=[{'indices':[a,b],'triangles':[[list(mesh.vertices[i].co) for i in orbital_triangles[j]] for j in (a,b)]} for a,b in self_pairs[:10]]
    bm=bmesh.new()
    bm.from_mesh(mesh)
    remaining=set(bm.verts)
    loose=0
    while remaining:
        loose+=1
        todo=[remaining.pop()]
        while todo:
            v=todo.pop()
            for edge in v.link_edges:
                other=edge.other_vert(v)
                if other in remaining:
                    remaining.remove(other)
                    todo.append(other)
    topology={'vertices':len(mesh.vertices),'triangles':len(mesh.loop_triangles),'looseParts':loose,'nonManifoldEdges':sum(not e.is_manifold for e in bm.edges),'smoothRatio':sum(f.use_smooth for f in mesh.polygons)/len(mesh.polygons),'orbitalSelfIntersections':self_intersections,'orbitalTrianglesTested':len(orbital_triangles)}
    bm.free()
    return {'eyes':rows,'topology':topology,'anchorNames':list(body['kit.anchors'].keys()),'height':body.dimensions.z,'eyeOffset':body['kit.eye_offset'],'eyeOffsetRatio':body['kit.eye_offset_ratio'],'orbitalOverlapEvidence':overlap_evidence}
`;
try {
  const startup = await viewport.frame({ input: [], size: [1100, 900], editors: [] }, undefined, workspaceKey, undefined, root);
  writeFileSync(join(runDir, 'startup.png'), startup.png ?? startup);
  const hello = await viewport.command({ id: 'eyelid-hello', targetId: workspaceKey, generation: 1, op: 'hello', payload: {} }, undefined, workspaceKey);
  report.blenderVersion = hello.version;
  live = (await invoke('blender_project', { action: 'list' })).data.projects[0].live;
  report.pid = viewport.status(workspaceKey).pid;
  assert.equal(report.pid, report.launches[0].pid);
  report.measurement = await measure('body', `for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj,do_unlink=True)
body=kit.character.build_organic_base(height=1.75,name='EyelidBody')
` + observer + `
metrics=observe(body)`);
  persist(); console.log(JSON.stringify(report.measurement));
  if (!baseline) {
    const oldPath=join(outputRoot,'baseline-report.json');
    assert.ok(existsSync(oldPath),'Capture an actual unmodified baseline first');
    const old=JSON.parse(readFileSync(oldPath,'utf8'));
    assert.equal(old.baseline,true);
    report.comparison={baselineReport:oldPath,baselineRatios:old.measurement.eyes.map(e=>e.outsideRatio),currentRatios:report.measurement.eyes.map(e=>e.outsideRatio),triangleDelta:report.measurement.topology.triangles/old.measurement.topology.triangles-1};
    // Record every criterion before failing, so unsuccessful experiments retain evidence.
    report.comparison.originalExposureRangePass=report.measurement.eyes.every(e=>e.outsideRatio>=.30 && e.outsideRatio<=.50);
    report.comparison.interimExposureRangePass=report.measurement.eyes.every(e=>e.outsideRatio>=.28 && e.outsideRatio<=.50);
    report.checks={
      exposureReduced:report.measurement.eyes.every((e,i)=>e.outsideRatio<old.measurement.eyes[i].outsideRatio),
      topology:report.measurement.topology.looseParts===1 && report.measurement.topology.nonManifoldEdges===0 && report.measurement.topology.smoothRatio===1,
      anchors:report.measurement.anchorNames.length===24 && report.measurement.eyes.every(e=>Math.abs(e.signedCentreGapMm)/(e.radius*1000)<=.20 && e.signedCentreGapMm<0 && e.projectionResidual<1e-6),
      configuredOffset:Math.abs(report.measurement.eyeOffsetRatio+.15)<1e-12,
      radiusUnchanged:report.measurement.eyes.every((e,i)=>Math.abs(e.radius-old.measurement.eyes[i].radius)<1e-12),
      budget:report.comparison.triangleDelta<=.10,
      rayConsistency:report.measurement.eyes.every(e=>e.rayDisagreements<=16),
      noOrbitalSelfIntersection:report.measurement.topology.orbitalSelfIntersections===0,
    };
    persist();
  }
  if (!process.argv.includes('--no-render')) {
    await script('prepare_closeup', `body=bpy.data.objects['EyelidBody']
skin=kit.material.pbr_skin(name='EyelidClay',base_color=(.28,.12,.065,1),roughness=.58)
white=kit.material.pbr_skin(name='EyelidSclera',base_color=(.82,.85,.78,1),roughness=.3)
iris_mat=kit.material.pbr_skin(name='EyelidIris',base_color=(.035,.12,.13,1),roughness=.4)
body.data.materials.append(skin)
for side in ('L','R'):
    normal=Vector(body['kit.eye_normals']['eye.'+side])
    centre=Vector(body['kit.anchors']['eye.'+side])
    radius=body['kit.eye_radius']
    eye=kit.geo.make_sphere(radius,64,48,name='EyelidGlobe.'+side,location=centre)
    eye.data.materials.append(white)
    iris=kit.geo.make_sphere(radius*.45,48,32,name='EyelidIris.'+side,location=centre+normal*radius*.96)
    iris.scale.z=.12
    iris.rotation_mode='QUATERNION'
    iris.rotation_quaternion=Vector((0,0,1)).rotation_difference(normal)
    iris.data.materials.append(iris_mat)
    for item in (eye,iris):
        for face in item.data.polygons:
            face.use_smooth=True
proxy=kit.geo.make_box((.19,.24,.27),name='EyelidFramingProxy',location=(0,-.01,1.63))
proxy.hide_render=True
proxy.hide_set(True)
bpy.context.scene.render.resolution_x=1100
bpy.context.scene.render.resolution_y=1100
bpy.context.scene.render.resolution_percentage=100
kit.lookdev.frame_camera([proxy],azimuth_deg=-90,elevation_deg=0,fill_ratio=.78,name='EyelidCamera')
kit.lookdev.setup_lighting([proxy],mood='studio')
kit.lookdev.clean_world_bg(color=(.035,.045,.055),strength=.4)`);
    await capture('face-front');
    await script('side_camera', `proxy=bpy.data.objects['EyelidFramingProxy']
kit.lookdev.frame_camera([proxy],azimuth_deg=-30,elevation_deg=0,fill_ratio=.78,name='EyelidCamera')`);
    await capture('face-side');
  }
  if (!baseline && !process.argv.includes('--no-compat')) {
    report.compatibility=await measure('compatibility', `body=bpy.data.objects['EyelidBody']
anchors={key:tuple(value) for key,value in body['kit.anchors'].items()}
rig=kit.character.create_rig_from_anchors(anchors,name='EyelidRig')
kit.character.bind_automatic_weights_clean([body],rig)
garment=kit.character.create_garment_shell(body,clearance=.008,thickness=.01,name='EyelidGarment')
blockout=kit.character.humanoid_blockout(height=1.75,name='EyelidBlockout')
metrics={'boneCount':len(rig.data.bones),'eyeBones':sum(b.name.startswith('eye') for b in rig.data.bones),'armatureModifiers':sum(m.type=='ARMATURE' and m.object==rig for m in body.modifiers),'unweightedVertices':sum(len(v.groups)==0 for v in body.data.vertices),'garmentVertices':len(garment.data.vertices),'garmentSolidify':sum(m.type=='SOLIDIFY' for m in garment.modifiers),'blockoutJoints':sum(bool(child.get('kit.anchor')) for child in blockout.children)}`);
    assert.equal(report.compatibility.boneCount,19);
    assert.equal(report.compatibility.eyeBones,0);
    assert.equal(report.compatibility.armatureModifiers,1);
    assert.equal(report.compatibility.unweightedVertices,0);
    assert.ok(report.compatibility.garmentVertices>0);
    assert.equal(report.compatibility.garmentSolidify,1);
    assert.equal(report.compatibility.blockoutJoints,22);
  }
  if (!baseline) assert.ok(Object.values(report.checks).every(Boolean),JSON.stringify(report.checks));
  report.numericPass=true; persist();
  console.log(JSON.stringify({ok:true,runDir,comparison:report.comparison,checks:report.checks,compatibility:report.compatibility}));
} catch(e) {
  report.numericPass=false; report.error={code:e.code,message:e.message,stack:e.stack}; persist();
  console.error(e); process.exitCode=1;
} finally {
  await viewport.dispose(); report.disposed=true; persist();
}
