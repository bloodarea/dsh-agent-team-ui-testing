// Independent Blender 5.3 M1 acceptance. Run: node tests/acceptance/blender-v7-kit-live.mjs
// All mutations are restricted to this newly launched runtime. Product sources remain frozen.
import assert from 'node:assert/strict';
import { appendFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/index.js';
import { normalizeCaptureImage } from '../../targets/three-d/spec/reference.js';

process.env.PYTHONDONTWRITEBYTECODE = '1';
const root = fileURLToPath(new URL('../../', import.meta.url));
const outputRoot = join(root, 'output/blender-v7/kit-live');
const runDir = join(outputRoot, `run-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const save = (name, value) => writeFileSync(join(runDir, name), JSON.stringify(value, null, 2));
const log = value => { console.log(value); appendFileSync(join(runDir, 'stdout.log'), value + '\n'); };
const ids = ['lookdev.frame_camera', 'lookdev.setup_lighting', 'lookdev.clean_world_bg',
  'character.build_organic_base', 'character.create_garment_shell',
  ...['ceramic','stone','metal','wood','fabric','painted'].map(n => 'material.pbr_' + n),
  'texture.bake_procedural_pbr', 'gn.grid_array'];
const report = { taskId: 'V7-W1-KITLIVE', blenderVersion: null, runDir, checks: [], captures: [], launches: [],
  notes: ['The supplied API list contains 13 distinct functions (the DONE text says 12); all 13 are checked.',
    'Garment original surface is open at hems/collar/cuffs and excludes finger webs; evaluated Solidify closes rims.',
    'EEVEE glass requires caller-enabled scene.eevee.use_raytracing; glass is outside the requested six recipes.',
    'Visual acceptance belongs to the human reviewer. Numeric render differences establish observable detail, not aesthetic quality.'] };
const workspaceKey = `v7-kit-live-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceId: workspaceKey, workspaceRoot: root, owner: workspaceKey };
const store = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: r => r.authorizeStore?.(r) ?? false });
const viewport = createBlenderViewport({
  blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe',
  commandTimeoutMs: 300000, workspaceRoot: root,
  spawnProcess(executable, args, options) {
    assert.ok(!args.includes('--background'), 'Independent visible GUI required');
    const child = spawn(executable, args, { ...options, env: { ...options.env, PYTHONDONTWRITEBYTECODE: '1' } });
    report.launches.push({ executable, args, pid: child.pid }); save('launches.json', report.launches);
    child.stdout?.on('data', bytes => { appendFileSync(join(runDir, 'blender.stdout.log'), bytes); appendFileSync(join(runDir, 'stdout.log'), bytes); });
    child.stderr?.on('data', bytes => appendFileSync(join(runDir, 'blender.stderr.log'), bytes));
    return child;
  },
});
const entry = createBlenderEnvironmentEntry({ viewport, artifactStore: store, resolveContext: async () => context });
const tools = new Map(entry.tools.map(t => [t.name, t]));
let live, sequence = 0;
const bound = () => ({ targetId: live.targetId, generation: live.generation });
const persist = () => save('report.json', report);
async function invoke(name, args) {
  const seq = ++sequence;
  try {
    let result;
    for (let attempt = 0; ; attempt++) {
      try {
        if (name === 'blender_view') {
          // Raw view commands avoid unrelated blender_view envelope projection
          // validation after a lookdev camera has aligned the native viewport.
          const { action, targetId, generation, ...payload } = args;
          const data = await viewport.command({ id:`kitlive-view-${seq}`, targetId:workspaceKey,
            generation:1, op:`view.${action}`, payload }, undefined, workspaceKey);
          result = { ok:true, data, route:'independent viewport.command' };
        } else result = await tools.get(name).execute(args, {});
        break;
      }
      catch (e) { if (!['BUSY','BLENDER_BUSY'].includes(e.code) || attempt >= 20) throw e; await delay(500); }
    }
    save(`receipt-${seq}.json`, { name, args, result });
    assert.notEqual(result.ok, false, JSON.stringify(result)); return result;
  } catch (error) { save(`receipt-${seq}.json`, { name, args, error: { code: error.code, message: error.message, details: error.details ?? null } }); throw error; }
}
async function script(label, code) {
  const result = await invoke('blender_scene_apply', { action: 'apply', ...bound(), ops: [{
    opId: 'script.exec', stepId: `kitlive_${++sequence}_${label.toLowerCase()}`, args: {
      code: 'import bpy\nimport math\nimport statistics\nimport dsh_blender_kit as kit\n' + code,
      allowUnmanaged: true, limits: { timeoutMs: 120000, maxTriangles: 2000000 },
    },
  }] });
  assert.equal(result.effectState, 'committed', JSON.stringify(result)); return result;
}
async function measure(label, code, expression) {
  const marker = `V7KIT|${label}|`;
  await script(label, code + `\nprint('${marker}' + str(${expression}), flush=True)`);
  for (let attempt = 0; attempt < 50; attempt++) {
    const stdout = readFileSync(join(runDir, 'blender.stdout.log'), 'utf8');
    const line = stdout.split(/\r?\n/).findLast(l => l.startsWith(marker));
    if (line) return JSON.parse(line.slice(marker.length).replaceAll("'", '"').replaceAll('True','true').replaceAll('False','false').replaceAll('None','null'));
    await delay(100);
  }
  throw new Error(`Missing measurement marker: ${marker}`);
}
async function check(id, fn) {
  try {
    const result = await fn();
    const row = { id, status: result.ok ? 'pass' : 'fail', detail: result.detail };
    report.checks.push(row); log(JSON.stringify(row)); persist(); return row;
  } catch (e) {
    const row = { id, status: 'inconclusive', detail: { error: e.message, code: e.code ?? e.name, reason: 'Execution/observation failed; no behavior verdict inferred.' } };
    report.checks.push(row); log(JSON.stringify(row)); persist(); return row;
  }
}
async function mesh(ids, evaluated = true) {
  const r = await invoke('blender_scene_query', { action: 'query', ...bound(), kind: 'mesh', ids,
    includeUnmanaged: true, evaluated, meshSource: evaluated ? 'evaluated' : 'original', limit: 100 });
  assert.equal(r.data.truncated, false); return r.data.items;
}
async function capture(label, args) {
  let result = await invoke('blender_capture', { action: 'capture', ...bound(), ...args });
  if (result.data.jobId) {
    const jobId = result.data.jobId, deadline = Date.now() + 300000;
    while (Date.now() < deadline) {
      await delay(700);
      const state = (await invoke('blender_job', { action: 'status', jobId })).data.state;
      if (['failed','cancelled'].includes(state)) throw new Error(`Capture ${label} ${state}`);
      if (state === 'succeeded') { result = await invoke('blender_job', { action: 'result', jobId }); break; }
    }
  }
  const data = result.data.result ?? result.data;
  assert.ok(data.artifactId, JSON.stringify(result));
  const item = await store.get({ workspaceId: workspaceKey, actor: workspaceKey, authorizeStore: () => true, artifactId: data.artifactId });
  const path = join(runDir, label + '.png'); writeFileSync(path, item.bytes);
  report.captures.push({ label, path, width: item.bytes.readUInt32BE(16), height: item.bytes.readUInt32BE(20), ...data }); persist();
  return item.bytes;
}
const render = label => capture(label, { source: 'render', engine: 'EEVEE', resolution: { width: 1500, height: 1000 }, samples: 48, timeoutMs: 300000 });
function imageStats(bytes) {
  const { pixels, widthPx:w, heightPx:h } = normalizeCaptureImage(bytes);
  const bg = [...pixels.subarray(0,3)]; let x0=w,y0=h,x1=-1,y1=-1, n=0, clipped=0, sum=0, sum2=0;
  for (let y=0;y<h;y++) for (let x=0;x<w;x++) {
    const i=(y*w+x)*4;
    if (Math.hypot(...bg.map((b,c)=>pixels[i+c]-b)) <= 18) continue;
    x0=Math.min(x0,x);x1=Math.max(x1,x);y0=Math.min(y0,y);y1=Math.max(y1,y);n++;
    if ([0,1,2].every(c=>pixels[i+c]>=250)) clipped++;
    const v=(pixels[i]+pixels[i+1]+pixels[i+2])/3;sum+=v;sum2+=v*v;
  }
  return { backgroundRGB:bg, foregroundPixels:n, bboxPx:[x0,y0,x1-x0+1,y1-y0+1], fillRatio:Math.max((x1-x0+1)/w,(y1-y0+1)/h), clippedWhiteFraction:n?clipped/n:null, stddev:n?Math.sqrt(Math.max(0,sum2/n-(sum/n)**2)):0 };
}
async function hideAll() {
  await script('hide_all', `for obj in bpy.context.scene.objects:\n    obj.hide_render=True\n    obj.hide_set(True)`);
}
let materialGraphs, materialBytes, controlBytes;
try {
  const startup = await viewport.frame({ input: [], size: [1000,700], editors: [] }, undefined, workspaceKey, undefined, root);
  writeFileSync(join(runDir,'startup.png'), startup.png ?? startup);
  const hello = await viewport.command({ id:'kit-live-hello', targetId:workspaceKey, generation:1, op:'hello', payload:{} }, undefined, workspaceKey);
  report.blenderVersion = hello.version;
  assert.equal(hello.version, '5.3.0');
  live = (await invoke('blender_project', { action:'list' })).data.projects[0].live;
  report.live=live; report.pid=viewport.status(workspaceKey).pid;
  assert.equal(report.pid, report.launches[0].pid, 'Runtime must be the newly spawned independent instance');
  await hideAll();
  await invoke('blender_view', { action:'set', ...bound(), changes:{ workspace:'modeling', shading:'SOLID', overlays:{showOverlays:false} } });
  await script('lookdev_asset', `scene=bpy.context.scene
scene.render.resolution_x=1500
scene.render.resolution_y=1000
scene.render.resolution_percentage=100
scene.render.film_transparent=False
obj=kit.geo.make_box((.8,.6,1),name='V7KitLiveSubject',location=(0,0,.5))
kit.geo.hard_surface_bevel_cut(obj,width=.025,segments=4,apply=True)
mat=bpy.data.materials.new('V7KitLiveSubjectMaterial')
mat.use_nodes=True
shader=mat.node_tree.nodes.get('Principled BSDF')
shader.inputs['Base Color'].default_value=(.045,.22,.4,1)
shader.inputs['Roughness'].default_value=.34
obj.data.materials.append(mat)`);
  await check('lookdev.frame_camera', async () => {
    const values=[];
    for (const scale of [.3,5]) {
      const m=await measure('frame_'+String(scale).replace('.','_'), `from mathutils import Vector
obj=bpy.data.objects['V7KitLiveSubject']
obj.scale=( ${scale}, ${scale}, ${scale} )
obj.location.z=${scale}/2
camera=kit.lookdev.frame_camera([obj],name='V7KitLiveCamera')
bpy.context.view_layer.update()
bounds=kit.qa.world_bbox(obj)
inv=camera.matrix_world.inverted()
points=[]
for x in (bounds['min'][0],bounds['max'][0]):
    for y in (bounds['min'][1],bounds['max'][1]):
        for z in (bounds['min'][2],bounds['max'][2]):
            p=inv @ Vector((x,y,z))
            points.append([.5+p.x/(-p.z)*camera.data.lens/36,.5+p.y/(-p.z)*camera.data.lens/36*1.5])
spans=[max(p[a] for p in points)-min(p[a] for p in points) for a in range(2)]
lights=kit.lookdev.setup_lighting([obj])
for role,light in lights.items():
    light.name='V7KitLiveFrameLight_'+role
    light.data.name='V7KitLiveFrameLightData_'+role
bpy.context.scene.world.name='V7KitLiveFrameWorld'`, `{'scale':${scale},'active':bpy.context.scene.camera==camera,'projectedSpans':spans,'projectedFill':max(spans),'bbox':bounds,'cameraLocation':list(camera.location)}`);
      const bytes=await render('lookdev-frame-'+String(scale).replace('.','_'));m.image=imageStats(bytes);values.push(m);
      await script('remove_frame_lights',`for obj in list(bpy.data.objects):\n    if obj.name.startswith('V7KitLiveFrameLight_'):\n        bpy.data.objects.remove(obj,do_unlink=True)`);
    }
    await script('restore_subject_scale',`obj=bpy.data.objects['V7KitLiveSubject']\nobj.scale=(1,1,1)\nobj.location.z=.5\nkit.lookdev.frame_camera([obj],name='V7KitLiveCamera')`);
    return {ok:values.every(m=>m.active&&m.projectedFill>=.55&&m.projectedFill<=.75&&m.image.fillRatio>=.55&&m.image.fillRatio<=.75),detail:{values,method:'Independent native camera inverse-matrix perspective projection of eight world AABB corners; also rendered foreground bbox, not foreground pixel area.'}};
  });  await check('lookdev.setup_lighting', async () => {
    const rows=[]; const ratios={studio:[1,.45,.7],warm:[1,.35,.6],dramatic:[1,.12,1]};
    for (const mood of ['studio','warm','dramatic']) {
      const m=await measure('lighting_'+mood, `obj=bpy.data.objects['V7KitLiveSubject']
lights=kit.lookdev.setup_lighting([obj],mood='${mood}')
# Adopt recipe-generated objects/data into this test prefix for complete cleanup.
for role,light in lights.items():
    light.name='V7KitLiveLight_'+role
    light.data.name='V7KitLiveLightData_'+role
world=bpy.context.scene.world
world.name='V7KitLiveWorld'
energies=[lights[role].data.energy for role in ('key','fill','rim')]
colors=[list(lights[role].data.color) for role in ('key','fill','rim')]`, "{'mood':'"+mood+"','count':len(lights),'energy':energies,'ratios':[e/energies[0] for e in energies],'colors':colors,'sizes':[lights[r].data.size for r in ('key','fill','rim')]}");
      const bytes=await render('lookdev-'+mood);m.image=imageStats(bytes);rows.push(m);
      if (mood!=='dramatic') await script('remove_lights_'+mood, `for obj in list(bpy.data.objects):\n    if obj.name.startswith('V7KitLiveLight_'):\n        bpy.data.objects.remove(obj,do_unlink=True)`);
    }
    return {ok:rows.every(r=>r.count===3&&r.ratios.every((v,i)=>Math.abs(v-ratios[r.mood][i])<1e-6)&&r.image.foregroundPixels>100&&r.image.clippedWhiteFraction<.01),detail:{rows,whiteClipThreshold:.01,method:'Energy ratios plus rendered subject RGB>=250 on all three channels; foreground mask by distance from background.'}};
  });
  await check('lookdev.clean_world_bg', async()=>{
    const m=await measure('world', `world=kit.lookdev.clean_world_bg(color=(.08,.12,.18),strength=.55)
world.name='V7KitLiveWorldSpecified'
background=world.node_tree.nodes.get('Background')`, "{'color':list(background.inputs['Color'].default_value),'strength':background.inputs['Strength'].default_value,'active':bpy.context.scene.world==world}");
    const bytes=await render('lookdev-specified-world');m.image=imageStats(bytes);
    return {ok:m.active&&m.color.slice(0,3).every((v,i)=>Math.abs(v-[.08,.12,.18][i])<1e-6)&&Math.abs(m.strength-.55)<1e-6&&m.image.backgroundRGB.some(v=>v>0),detail:m};
  });
  await hideAll();
  await check('character.build_organic_base',async()=>{
    const m=await measure('body', `body=kit.character.build_organic_base(height=1.75,name='V7KitLiveBody')
body.color=(.58,.31,.19,1)
verts=list(body.data.vertices)
wrist_x=body['kit.anchors']['wrist.L'][0]
centre_z=body['kit.anchors']['wrist.L'][2]
h=1.75
def depth(x,half):
    return max(abs(v.co.y) for v in verts if abs(v.co.x-x)<=half)
forearm=depth(wrist_x-.030*h,.010*h)
wrist=depth(wrist_x-.008*h,.004*h)
palm=[v.co for v in verts if wrist_x+.010*h<=v.co.x<=wrist_x+.092*h]
finger_hits=[]
for cy,cz,length in ((-.030,-.008,.040),(0,.002,.046),(.030,.009,.037)):
    hits=sum(1 for v in verts if abs(v.co.x-(wrist_x+.103*h))<=length*h*.55 and abs(v.co.y-cy*h)<=.011*h*1.5 and abs(v.co.z-(centre_z+cz*h))<=.014*h*1.5)
    finger_hits.append(hits)
# Sample multiple fixed distal cross sections, since the web may extend
# beyond the first section. Disconnected distal lobes establish real splits.
finger_sections=[]
for cut in (.105,.115,.125,.135):
    remaining={v.index for v in verts if v.co.x>wrist_x+cut*h}
    adjacency={index:[] for index in remaining}
    for edge in body.data.edges:
        a,b=edge.vertices
        if a in remaining and b in remaining:
            adjacency[a].append(b)
            adjacency[b].append(a)
    sizes=[]
    while remaining:
        seed=next(iter(remaining))
        remaining.remove(seed)
        stack=[seed]
        count=0
        while stack:
            index=stack.pop()
            count+=1
            for neighbour in adjacency[index]:
                if neighbour in remaining:
                    remaining.remove(neighbour)
                    stack.append(neighbour)
        sizes.append(count)
    finger_sections.append({'cutPastWristInHeights':cut,'componentVertexCounts':sizes})`, "{'forearmDepth':forearm,'wristDepth':wrist,'palmDepth':max(abs(v.y) for v in palm),'palmThickness':max(v.z for v in palm)-min(v.z for v in palm),'fingerGroupVertexCounts':finger_hits,'distalFingerSections':finger_sections,'requestedHeight':h}");
    const [topology]=await mesh(['V7KitLiveBody']);m.topology=topology;
    // Preserve the complete unrelated public-view envelope failure for triage.
    try {
      const result=await tools.get('blender_view').execute({action:'focus',...bound(),targets:['V7KitLiveBody'],padding:1.15},{});
      report.viewFocusEnvelopeDiagnostic={status:'returned',result};
    } catch(error) {
      report.viewFocusEnvelopeDiagnostic={status:'rejected',code:error.code,message:error.message,details:error.details??null};
    }
    save('view-focus-envelope-diagnostic.json',report.viewFocusEnvelopeDiagnostic);
    await invoke('blender_view',{action:'focus',...bound(),targets:['V7KitLiveBody'],padding:1.15});
    await invoke('blender_view',{action:'set',...bound(),changes:{projection:'ORTHO',location:[.90,0,1.38],distance:.4,overlays:{showOverlays:false}}});
    await capture('hand-detail-four-views',{source:'inspection_sheet',views:['front','right','top','iso_3_4'],layout:'2x2',shading:'SOLID',size:{width:800,height:500},budget:{maxTotalPixels:2000000,maxOutputBytes:12000000}});
    return {ok:topology.looseParts===1&&topology.nonManifoldEdges===0&&topology.smoothRatio===1&&Math.abs(topology.bboxWorld.dimensions[2]-1.75)<1e-4&&m.wristDepth<m.forearmDepth&&m.palmDepth>m.wristDepth*1.35&&m.fingerGroupVertexCounts.every(n=>n>0)&&m.distalFingerSections.some(s=>s.componentVertexCounts.filter(n=>n>=10).length>=3),detail:m};
  });
  await check('character.create_garment_shell',async()=>{
    const rows=[];
    for (const clearance of [.004,.008,.012,.016]) {
      const suffix=({'.004':'Tight','.008':'Default','.012':'Medium','.016':'Wide'})[String(clearance).replace(/^0/,'')];
      const m=await measure('garment_'+suffix, `import bmesh
from mathutils import bvhtree
body=bpy.data.objects['V7KitLiveBody']
garment=kit.character.create_garment_shell(body,clearance=${clearance},name='V7KitLiveGarment${suffix}')
garment.color=(.035,.23,.4,1)
bpy.context.view_layer.update()
deps=bpy.context.evaluated_depsgraph_get()
be=body.evaluated_get(deps)
ge=garment.evaluated_get(deps)
bs=be.to_mesh()
gs=ge.to_mesh()
bm=bmesh.new()
gm=bmesh.new()
bm.from_mesh(bs)
gm.from_mesh(gs)
bt=bvhtree.BVHTree.FromBMesh(bm)
gt=bvhtree.BVHTree.FromBMesh(gm)
intersections=len(bt.overlap(gt))
signed=[]
for v in gs.vertices:
    point,normal,index,distance=bt.find_nearest(v.co)
    signed.append((v.co-point).dot(normal))
negative_points=[list(gs.vertices[i].co) for i,d in enumerate(signed) if d<-.0001]
worst_point=list(gs.vertices[signed.index(min(signed))].co)
negative_bbox={'min':[min(p[a] for p in negative_points) for a in range(3)],'max':[max(p[a] for p in negative_points) for a in range(3)]} if negative_points else None
metrics={'negativeBBox':negative_bbox,'worstPenetrationPosition':worst_point,'clearance':${clearance},'bodyObject':body.name,'bodyMesh':body.data.name,'bodyVertices':len(bs.vertices),'bodyHeight':body.dimensions.z,'bodyTransform':[list(body.location),list(body.rotation_euler),list(body.scale)],'bodyModifiers':[m.type for m in body.modifiers],'bodyCoordinateChecksum':[sum(v.co[a] for v in bs.vertices) for a in range(3)],'zMin':garment['kit.z_min'],'zMax':garment['kit.z_max'],'thickness':garment['kit.thickness'],'intersectionPairs':intersections,'minSignedDistance':min(signed),'meanSignedDistance':sum(signed)/len(signed),'negativeVertices':sum(d<-.0001 for d in signed),'samples':len(signed),'maxAbsX':max(abs(v.co.x) for v in garment.data.vertices),'wristX':abs(body['kit.anchors']['wrist.L'][0])}
bm.free()
gm.free()
be.to_mesh_clear()
ge.to_mesh_clear()`, 'metrics');
      m.original=(await mesh(['V7KitLiveGarment'+suffix],false))[0];m.evaluated=(await mesh(['V7KitLiveGarment'+suffix],true))[0];rows.push(m);
      if(suffix!=='Default')await script('hide_garment_'+suffix,`bpy.data.objects['V7KitLiveGarment${suffix}'].hide_set(True)\nbpy.data.objects['V7KitLiveGarment${suffix}'].hide_render=True`);
    }
    await script('body_colors',`for area in bpy.context.screen.areas:\n    if area.type=='VIEW_3D':\n        area.spaces.active.shading.color_type='OBJECT'`);
    await invoke('blender_view',{action:'focus',...bound(),targets:['V7KitLiveBody','V7KitLiveGarmentDefault'],padding:1.15});
    await capture('body-garment-four-views',{source:'inspection_sheet',views:['front','right','top','iso_3_4'],layout:'2x2',shading:'SOLID',size:{width:1000,height:700},budget:{maxTotalPixels:4000000,maxOutputBytes:16000000}});
    const controlKeys=['bodyObject','bodyMesh','bodyVertices','bodyHeight','bodyTransform','bodyModifiers','bodyCoordinateChecksum','zMin','zMax','thickness'];
    const controlVariables=Object.fromEntries(controlKeys.map(k=>[k,rows[0][k]]));
    const controlsIdentical=rows.every(r=>controlKeys.every(k=>JSON.stringify(r[k])===JSON.stringify(rows[0][k])));
    return {ok:controlsIdentical&&rows.every((r,i)=>r.original.nonManifoldEdges>0&&r.intersectionPairs<37.8&&r.minSignedDistance>0&&r.negativeVertices===0&&r.maxAbsX<=r.wristX+.03&&(i===0||r.meanSignedDistance>rows[i-1].meanSignedDistance)),detail:{rows,controlsIdentical,controlVariables,W1IntersectionPairs:378,allowedIntersectionPairs:'<37.8 (less than 10% of W1); zero preferred',method:'Evaluated body vs evaluated shell BVHTree.FromBMesh overlap pairs (same method as W1), plus nearest-surface signed vertex distances.',boundary:'Original shell open; evaluated Solidify closes rims. Sleeves stop at wrist and exclude finger webs.'}};
  });
  await hideAll();
  materialGraphs=await measure('materials',`from mathutils import Vector
scene=bpy.context.scene
recipes=[('ceramic',kit.material.pbr_ceramic(name='V7KitLiveMat_ceramic')),('stone',kit.material.pbr_stone(name='V7KitLiveMat_stone')),('metal',kit.material.pbr_metal(name='V7KitLiveMat_metal')),('wood',kit.material.pbr_wood(name='V7KitLiveMat_wood')),('fabric',kit.material.pbr_fabric(name='V7KitLiveMat_fabric')),('painted',kit.material.pbr_painted(name='V7KitLiveMat_painted'))]
graphs={}
for i,(label,mat) in enumerate(recipes):
    x=(i%3-1)*2.3
    z=3.5-(i//3)*2.4
    bpy.ops.mesh.primitive_uv_sphere_add(segments=64,ring_count=48,radius=.85,location=(x,0,z))
    obj=bpy.context.object
    obj.name='V7KitLiveBall_'+label
    obj.data.name='V7KitLiveBallMesh_'+label
    obj.data.materials.append(mat)
    for p in obj.data.polygons:
        p.use_smooth=True
    shader=next(n for n in mat.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
    graphs[label]={'nodes':[{'type':n.type,'label':n.label} for n in mat.node_tree.nodes],'links':len(mat.node_tree.links),'noiseScales':[n.inputs['Scale'].default_value for n in mat.node_tree.nodes if n.type=='TEX_NOISE'],'coatLinked':shader.inputs['Coat Weight'].is_linked,'coat':shader.inputs['Coat Weight'].default_value,'sheen':shader.inputs['Sheen Weight'].default_value,'anisotropic':shader.inputs['Anisotropic'].default_value,'linkedInputs':[s.name for s in shader.inputs if s.is_linked]}
    curve=bpy.data.curves.new('V7KitLiveLabelData_'+label,'FONT')
    curve.body=label.upper()
    curve.align_x='CENTER'
    curve.size=.19
    text=bpy.data.objects.new('V7KitLiveLabel_'+label,curve)
    scene.collection.objects.link(text)
    text.location=(x,-.1,z-1.12)
    text.rotation_euler=(math.pi/2,0,0)
camera=bpy.data.objects.new('V7KitLiveMaterialCamera',bpy.data.cameras.new('V7KitLiveMaterialCameraData'))
scene.collection.objects.link(camera)
camera.location=(0,-15,2.25)
camera.rotation_euler=(Vector((0,0,2.25))-camera.location).to_track_quat('-Z','Y').to_euler()
camera.data.type='ORTHO'
camera.data.ortho_scale=8.6
scene.camera=camera
balls=[bpy.data.objects['V7KitLiveBall_'+label] for label,mat in recipes]
lights=kit.lookdev.setup_lighting(balls)
for role,light in lights.items():
    light.name='V7KitLiveMatLight_'+role
    light.data.name='V7KitLiveMatLightData_'+role
world=kit.lookdev.clean_world_bg(color=(.035,.045,.065),strength=.5)
world.name='V7KitLiveMaterialWorld'
scene.eevee.use_raytracing=True`, 'graphs');
  materialBytes=await render('material-balls-eevee');
  await script('material_flat_controls',`for label in ('ceramic','stone','metal','wood','fabric','painted'):
    obj=bpy.data.objects['V7KitLiveBall_'+label]
    original=obj.data.materials[0]
    source=next(n for n in original.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
    flat=bpy.data.materials.new('V7KitLiveFlat_'+label)
    flat.use_nodes=True
    shader=flat.node_tree.nodes.get('Principled BSDF')
    for socket in ('Base Color','Roughness','Metallic','Coat Weight','Sheen Weight','Anisotropic'):
        shader.inputs[socket].default_value=source.inputs[socket].default_value
    obj.data.materials[0]=flat`);
  controlBytes=await render('material-balls-flat-control-eevee');
  await script('restore_procedural',`for label in ('ceramic','stone','metal','wood','fabric','painted'):\n    bpy.data.objects['V7KitLiveBall_'+label].data.materials[0]=bpy.data.materials['V7KitLiveMat_'+label]`);
  const actual=normalizeCaptureImage(materialBytes), control=normalizeCaptureImage(controlBytes);
  for(const [i,name] of ['ceramic','stone','metal','wood','fabric','painted'].entries()) {
    await check('material.pbr_'+name,async()=>{
      const g=materialGraphs[name];const labels=g.nodes.map(n=>n.label);
      const expected={ceramic:['Pooled glaze pigment','Fired ceramic micro-relief','Clearcoat glaze gradient'],stone:['Mineral weathering clouds','Fractured stone grains','Recessed mineral pores'],metal:['Long brushed micro-scratches','Casting grain'],wood:['End-grain growth rings','Longitudinal wood fibres'],fabric:['Warp threads','Weft threads','Crossed weave height'],painted:['Paint pigment variation','Sprayed orange peel','Fine directional scuffs']}[name];
      const x=(i%3-1)*2.3,z=3.5-Math.floor(i/3)*2.4,w=actual.widthPx,h=actual.heightPx;
      const cx=w/2+x/8.6*w,cy=h/2-(z-2.25)/8.6*w,r=.62/8.6*w;
      let n=0,sum=0,sum2=0,diff2=0,changed=0;
      for(let py=Math.floor(cy-r);py<=cy+r;py++)for(let px=Math.floor(cx-r);px<=cx+r;px++){
        if((px-cx)**2+(py-cy)**2>r*r)continue;const p=(py*w+px)*4;
        const value=(actual.pixels[p]+actual.pixels[p+1]+actual.pixels[p+2])/3;
        sum+=value;sum2+=value*value;n++;
        let delta=0;for(let c=0;c<3;c++)delta+=(actual.pixels[p+c]-control.pixels[p+c])**2;
        diff2+=delta/3;if(delta/3>4)changed++;
      }
      const rendered={pixels:n,stddev:Math.sqrt(Math.max(0,sum2/n-(sum/n)**2)),rmseVsFlat:Math.sqrt(diff2/n),changedFraction:changed/n,cropCirclePx:[cx,cy,r]};
      const special=name==='ceramic'?g.coatLinked:name==='fabric'?g.sheen>0:name==='metal'?g.anisotropic>0:true;
      return {ok:expected.every(s=>labels.includes(s))&&g.noiseScales.length>=2&&g.linkedInputs.includes('Normal')&&g.linkedInputs.includes('Roughness')&&special&&rendered.stddev>2&&rendered.rmseVsFlat>1&&rendered.changedFraction>.05,detail:{graph:g,expectedLabels:expected,rendered,method:'EEVEE sphere center circle: nonzero tonal variation and difference from uniform Principled control under identical lights/camera. Human judges fine detail quality.'}};
    });
  }
  await check('texture.bake_procedural_pbr',async()=>{
    const rows=[];
    for(const name of ['ceramic','stone','metal','wood','fabric','painted']) {
      log('Baking real Cycles three-channel regression: '+name);
      const m=await measure('bake_'+name,`obj=bpy.data.objects['V7KitLiveBall_${name}']
scene=bpy.context.scene
scene.render.engine='CYCLES'
scene.cycles.samples=1
result=kit.texture.bake_procedural_pbr(obj,size=256,channels=('BASE_COLOR','ROUGHNESS','NORMAL'))
stats={}
for channel,image in result['images'].items():
    image.name='V7KitLiveBake_${name}_'+channel
    pixels=list(image.pixels)
    components=[pixels[c::4] for c in range(3)]
    stats[channel]={'size':list(image.size),'stddev':[statistics.pstdev(values) for values in components],'min':[min(values) for values in components],'max':[max(values) for values in components],'pixels':len(pixels)//4,'colorSpace':image.colorspace_settings.name}`, 'stats');
      rows.push({recipe:name,channels:m});
    }
    return {ok:rows.length===6&&rows.every(r=>['BASE_COLOR','ROUGHNESS','NORMAL'].every(c=>r.channels[c].stddev.some(s=>s>1e-6))),detail:{rows,threshold:1e-6,method:'Per-component population stddev across real baked image pixels (excludes alpha); avoids counting constant RGB channel offsets as spatial variation.',size:256,samples:1}};
  });
  await hideAll();
  await check('gn.grid_array',async()=>{
    const rows=[];
    for(const center of [true,false]) {
      const label=center?'Centered':'Anchored';
      const m=await measure('grid_'+label,`source=kit.geo.make_box((1.4,1,.2),name='V7KitLiveGrid${label}')
source.location=(0,${center?-3:3},0)
kit.gn.grid_array(source,(4,3,1),(2,1.5,0),center=${center?'True':'False'})
bpy.context.view_layer.update()
deps=bpy.context.evaluated_depsgraph_get()
origins=[list(row.matrix_world.translation) for row in deps.object_instances if row.is_instance and row.parent is not None and row.parent.original==source]
# Observer-only realization allows independent evaluated bbox/vertex queries.
observer=bpy.data.node_groups.new('V7KitLiveGridObserver${label}','GeometryNodeTree')
observer.interface.new_socket(name='Geometry',in_out='INPUT',socket_type='NodeSocketGeometry')
observer.interface.new_socket(name='Geometry',in_out='OUTPUT',socket_type='NodeSocketGeometry')
gi=observer.nodes.new('NodeGroupInput')
go=observer.nodes.new('NodeGroupOutput')
realize=observer.nodes.new('GeometryNodeRealizeInstances')
observer.links.new(gi.outputs['Geometry'],realize.inputs['Geometry'])
observer.links.new(realize.outputs['Geometry'],go.inputs['Geometry'])
mod=source.modifiers.new('V7KitLiveGridObserver','NODES')
mod.node_group=observer`, `{'center':${center?'True':'False'},'count':len(origins),'origins':origins,'originMin':[min(p[a] for p in origins) for a in range(3)],'originMax':[max(p[a] for p in origins) for a in range(3)]}`);
      m.mesh=(await mesh(['V7KitLiveGrid'+label]))[0];rows.push(m);
    }
    await invoke('blender_view',{action:'preset',...bound(),preset:'top'});
    await invoke('blender_view',{action:'focus',...bound(),targets:['V7KitLiveGridCentered','V7KitLiveGridAnchored'],padding:1.2});
    await invoke('blender_view',{action:'set',...bound(),changes:{projection:'ORTHO',shading:'SOLID',overlays:{showOverlays:false}}});
    const frame=await viewport.frame({input:[],size:[1200,800],editors:[]},undefined,workspaceKey,undefined,root);
    const path=join(runDir,'grid-array-top.png');writeFileSync(path,frame.png??frame);report.captures.push({label:'grid-array-top',path});
    const expected=[{min:[-3.7,-5,-.1],max:[3.7,-1,.1]},{min:[-.7,2.5,-.1],max:[6.7,6.5,.1]}];
    return {ok:rows.every((r,i)=>r.count===12&&r.mesh.vertices>=96&&['min','max'].every(k=>r.mesh.bboxWorld[k].every((v,a)=>Math.abs(v-expected[i][k][a])<1e-4))),detail:{rows,expected,counts:[4,3,1],spacings:[2,1.5,0],method:'12 native depsgraph instances per mode, then separate observer Realize Instances for evaluated bounds.'}};
  });
} catch(error) {
  report.fatal={message:error.message,code:error.code??error.name,stack:error.stack};log(JSON.stringify({fatal:report.fatal}));
} finally {
  for(const id of ids) if(!report.checks.some(c=>c.id===id))report.checks.push({id,status:'inconclusive',detail:{reason:'Not reached after prerequisite failure',fatal:report.fatal}});
  if(live) {
    try {
      await script('cleanup',`bpy.context.scene.camera=None
bpy.context.scene.world=None
for obj in list(bpy.data.objects):
    if obj.name.startswith('V7KitLive'):
        bpy.data.objects.remove(obj,do_unlink=True)
for blocks in (bpy.data.meshes,bpy.data.cameras,bpy.data.lights,bpy.data.materials,bpy.data.worlds,bpy.data.node_groups,bpy.data.images,bpy.data.curves):
    for block in list(blocks):
        if block.name.startswith('V7KitLive') and block.users==0:
            blocks.remove(block)`);
      const q=await invoke('blender_scene_query',{action:'query',...bound(),kind:'scene',includeUnmanaged:true,limit:1000});
      assert.equal(q.data.truncated,false);
      report.leftovers=q.data.items.filter(o=>o.name.startsWith('V7KitLive')).map(o=>o.name);
      report.cleanupReadback=await measure('cleanup_readback','',"{'objects':[o.name for o in bpy.data.objects if o.name.startswith('V7KitLive')]}");
      assert.deepEqual(report.leftovers,[]);assert.deepEqual(report.cleanupReadback.objects,[]);
    } catch(error){report.cleanupError={message:error.message,code:error.code};}
  }
  report.summary=Object.fromEntries(['pass','fail','inconclusive'].map(s=>[s,report.checks.filter(c=>c.status===s).length]));
  report.finishedAt=new Date().toISOString();persist();
  writeFileSync(join(outputRoot,'latest-report.json'),JSON.stringify(report,null,2));
  try{await entry.dispose();}finally{await viewport.dispose();}
  log(JSON.stringify(report,null,2));
  process.exitCode=report.summary.fail||report.summary.inconclusive||report.cleanupError?1:0;
}
