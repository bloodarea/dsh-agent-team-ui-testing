// Real Blender GUI pose regression; no shared instance and no Python bytecode.
// Default: strict collision-free contract (currently FAIL; V7-FIX-POSE is PARTIAL).
// 当前预期失败：记录 create_garment_shell 姿态穿模缺陷，待碰撞/姿态修正等几何策略修复。
// --baseline: require reproduction of pose penetration instead of zero collisions.
// --diagnose-existing: diagnose the reviewed reblind-C asset in an isolated process.
// --ray-cap / --surface-follow: explicitly run failed experimental alternatives.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdirSync, writeFileSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
const root = fileURLToPath(new URL('../../', import.meta.url));
const runDir = join(root, 'tests/acceptance/runs', `v7-garment-pose-${Date.now()}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const existing = process.argv.includes('--diagnose-existing');
const baseline = process.argv.includes('--baseline');
const rayCap = process.argv.includes('--ray-cap');
const surfaceFollow = process.argv.includes('--surface-follow');
assert.ok(!(existing && surfaceFollow), 'Surface-follow trial requires the fresh-body fixture');
const python = `
import sys, json, math, traceback, time
sys.dont_write_bytecode=True
sys.path.insert(0, ${JSON.stringify(join(root, 'targets/three-d'))})
import bpy, bmesh
from mathutils import Vector, bvhtree, kdtree
import dsh_blender_kit as kit
OUT=${JSON.stringify(runDir)}
report={'taskId':'V7-FIX-POSE','fixture':'${existing ? 'reviewed-reblind-c' : 'fresh-body-raised-arm-and-forward-bend'}','baseline':${baseline ? 'True' : 'False'},'surfaceFollowTrial':${surfaceFollow ? 'True' : 'False'},'rayCapTrial':${rayCap ? 'True' : 'False'},'frames':[],'captures':[],
'method':'Unchanged world-space BVHTree polygon overlap pairs and nearest-body signed gap; zero pairs and strictly positive gap required. Thin-shell normal dots exclude reversed Solidify inner faces. Source correspondence recovered from rest body vertex + 12mm rest normal, <=0.1mm residual. Polygon area ratio uses same-index raw rest vs deformed thin shell.',
'limitations':['Nearest-body normal opposition alone does not establish local winding inversion: compare own source normals too.','Only recovered source vertices are used for source-normal diagnostics; crop-boundary vertices remain unmatched.','Ray-cap trial is an offline evaluated-mesh prototype, not a shipped modifier or an animation-safe implementation.','No pose amplitude reduction and no relaxed intersection predicate.']}
def save():
    with open(OUT+'/report.json','w') as f: json.dump(report,f,indent=2)
def snapshot(obj):
    ev=obj.evaluated_get(bpy.context.evaluated_depsgraph_get()); mesh=ev.to_mesh()
    try:
        verts=[obj.matrix_world@v.co for v in mesh.vertices]
        transform=obj.matrix_world.to_3x3().inverted().transposed()
        normals=[(transform@v.normal).normalized() for v in mesh.vertices]
        faces=[list(p.vertices) for p in mesh.polygons]
        return verts,normals,faces,[p.area for p in mesh.polygons]
    finally: ev.to_mesh_clear()
def observe(body,garment):
    bpy.context.view_layer.update()
    bv,bn,bf,ba=snapshot(body); gv,gn,gf,ga=snapshot(garment)
    bt=bvhtree.BVHTree.FromPolygons(bv,bf); gt=bvhtree.BVHTree.FromPolygons(gv,gf)
    gaps=[]
    for co in gv:
        p,n,idx,dist=bt.find_nearest(co);gaps.append((co-p).dot(n))
    # Do not misinterpret reversed inner-wall normals as garment flips.
    solids=[(m,m.show_viewport) for m in garment.modifiers if m.type=='SOLIDIFY']
    try:
        for m,_ in solids: m.show_viewport=False
        bpy.context.view_layer.update();thin,tn,tf,ta=snapshot(garment)
    finally:
        for m,visible in solids: m.show_viewport=visible
    raw=[p.area for p in garment.data.polygons]
    thin_dots=[];source_rows=[];inside=set()
    for j,co in enumerate(thin):
        p,n,idx,dist=bt.find_nearest(co)
        if (co-p).dot(n)>=0: continue
        inside.add(j);thin_dots.append(tn[j].dot(n))
        if j in source_map:
            i=source_map[j]
            source_rows.append({'sourceGap':(co-bv[i]).dot(bn[i]),'sourceDot':tn[j].dot(bn[i]),'nearestVsSourceDot':n.dot(bn[i]),'sourcePosition':list(bv[i]),'shellPosition':list(co)})
    ratios=[ta[i]/raw[i] for i,face in enumerate(tf) if i<len(raw) and raw[i]>1e-12 and any(j in inside for j in face)]
    def mean(values): return sum(values)/len(values) if values else None
    result={'frame':bpy.context.scene.frame_current,'intersectionPairs':len(bt.overlap(gt)),'minSignedDistance':min(gaps),'negativeVertices':sum(d<0 for d in gaps),'samples':len(gaps),'finite':all(math.isfinite(d) for d in gaps),
    'thinInside':len(inside),'thinInsideNormalNegative':sum(d<0 for d in thin_dots),'thinInsideNormalDotMean':mean(thin_dots),'thinInsideNormalDotMin':min(thin_dots) if thin_dots else None,
    'penetratingFaceAreaRatioMin':min(ratios) if ratios else None,'penetratingFaceAreaRatioMean':mean(ratios),'penetratingFaceAreaRatioBelowHalf':sum(r<.5 for r in ratios),'penetratingFaces':len(ratios),
    'sourceMatchedInside':len(source_rows),'sourceGapNegative':sum(r['sourceGap']<0 for r in source_rows),'sourceGapMean':mean([r['sourceGap'] for r in source_rows]),'sourceNormalDotMean':mean([r['sourceDot'] for r in source_rows]),'nearestVsSourceNormalDotMean':mean([r['nearestVsSourceDot'] for r in source_rows]),'example':source_rows[0] if source_rows else None}
    if ${rayCap ? 'True' : 'False'}:
        proposed=[];caps=[];missing=0;count=len(garment.data.vertices)
        for j,co in enumerate(gv):
            i=source_map.get(j%count)
            if i is None:
                p,n,_,_=bt.find_nearest(co);proposed.append(p+n*.012);missing+=1;continue
            base=bv[i];normal=bn[i]
            p,n,_,d=bt.ray_cast(base+normal*.000002,normal,.2)
            nominal=layer_gaps[j]
            distance=nominal if p is None else min(nominal,max(.000002,d*.45*nominal/.022))
            if distance<nominal: caps.append(distance)
            proposed.append(base+normal*distance)
        pgaps=[(co-bt.find_nearest(co)[0]).dot(bt.find_nearest(co)[1]) for co in proposed]
        result['sourceNormalRayCapProbe']={'intersectionPairs':len(bt.overlap(bvhtree.BVHTree.FromPolygons(proposed,gf))),'minSignedDistance':min(pgaps),'negativeVertices':sum(d<0 for d in pgaps),'cappedVertices':len(caps),'minCap':min(caps) if caps else None,'unmatchedLayerVertices':missing}
    print('POSE_METRIC '+json.dumps(result),flush=True)
    return result
def capture(frame,label,eye,target,scale):
    bpy.context.scene.frame_set(frame)
    scene=bpy.context.scene
    scene.render.engine='BLENDER_WORKBENCH'
    scene.render.resolution_x=1000;scene.render.resolution_y=1000;scene.render.resolution_percentage=100
    scene.render.image_settings.file_format='PNG'
    shading=scene.display.shading;shading.light='STUDIO';shading.color_type='OBJECT'
    shading.show_shadows=True;shading.show_cavity=True;shading.cavity_type='BOTH'
    shading.background_type='WORLD';scene.world.color=(.10,.10,.10)
    for obj in bpy.data.objects:
        if obj.type=='MESH': obj.hide_render=obj not in (body,garment)
    body.color=(.8,.22,.08,1);garment.color=(.025,.26,.5,1)
    cam=bpy.data.objects.get('PoseEvidenceCamera')
    if cam is None:
        cam=bpy.data.objects.new('PoseEvidenceCamera',bpy.data.cameras.new('PoseEvidenceCamera'));scene.collection.objects.link(cam)
    cam.location=eye;cam.rotation_euler=(Vector(target)-cam.location).to_track_quat('-Z','Y').to_euler()
    cam.data.type='ORTHO';cam.data.ortho_scale=scale;scene.camera=cam
    scene.render.filepath=OUT+'/'+label+'.png';bpy.ops.render.render(write_still=True)
    report['captures'].append({'frame':frame,'path':scene.render.filepath,'width':1000,'height':1000,'engine':scene.render.engine,'eye':eye,'target':target,'orthoScale':scale});save()
try:
    if ${existing ? 'True' : 'False'}:
        bpy.ops.wm.open_mainfile(filepath=${JSON.stringify(join(root, 'output/blender-v7/reblind-c/ranger-final.blend'))})
        body=bpy.data.objects['RangerBody'];garment=bpy.data.objects['MossCoat'];rig=bpy.data.objects['RangerRig']
    else:
        for obj in list(bpy.data.objects): bpy.data.objects.remove(obj,do_unlink=True)
        body=kit.character.build_organic_base(height=1.78,proportions={'heads':7.7},name='PoseBody')
        garment=kit.character.create_garment_shell(body,clearance=${surfaceFollow ? '.00000001' : '.012'},thickness=.010,name='PoseGarment')
        if ${surfaceFollow ? 'True' : 'False'}:
            solid=garment.modifiers[0];garment.modifiers.remove(solid)
            follow=garment.modifiers.new('Trial body surface follow','SURFACE_DEFORM');follow.target=body
            bpy.context.view_layer.objects.active=garment;garment.select_set(True)
            bpy.ops.object.surfacedeform_bind(modifier=follow.name)
            if not follow.is_bound: raise ValueError('Surface deform binding failed')
            gap=garment.modifiers.new('Trial deformed normal gap','DISPLACE');gap.direction='NORMAL';gap.strength=.012;gap.mid_level=0
            solid=garment.modifiers.new('Trial outward thickness','SOLIDIFY');solid.thickness=.010;solid.offset=1;solid.use_even_offset=False;solid.use_quality_normals=True
        rig=kit.character.create_rig_from_anchors({k:list(v) for k,v in body['kit.anchors'].items()},name='PoseRig')
        kit.character.bind_automatic_weights_clean([body],rig)
        if not ${surfaceFollow ? 'True' : 'False'}:
            kd=kdtree.KDTree(len(body.data.vertices))
            for v in body.data.vertices: kd.insert(v.co,v.index)
            kd.balance()
            for group in body.vertex_groups:
                if not garment.vertex_groups.get(group.name): garment.vertex_groups.new(name=group.name)
            for v in garment.data.vertices:
                _,i,_=kd.find(v.co)
                for g in list(v.groups): garment.vertex_groups[g.group].remove([v.index])
                for g in body.data.vertices[i].groups: garment.vertex_groups[body.vertex_groups[g.group].name].add([v.index],g.weight,'REPLACE')
            am=garment.modifiers.new('Garment armature','ARMATURE');am.object=rig
        # Degree amplitudes are fixed: raised arm, bent elbow, 42-degree forward
        # bend and 30-degree backward extension. Never shrink them to pass.
        poses=[(1,-68,5,0),(24,12,62,0),(44,-22,20,42),(60,-65,5,-30)]
        report['poseDegrees']=poses
        for f,arm,elbow,bend in poses:
            kit.anim.set_pose_bone_rotation(rig,'upper_arm.L',(arm,0,-6),f)
            kit.anim.set_pose_bone_rotation(rig,'forearm.L',(elbow,0,0),f)
            kit.anim.set_pose_bone_rotation(rig,'upper_arm.R',(-68,0,3),f)
            kit.anim.set_pose_bone_rotation(rig,'forearm.R',(7,0,0),f)
            kit.anim.set_pose_bone_rotation(rig,'spine',(bend,0,0),f)
    rig.data.pose_position='REST';bpy.context.view_layer.update()
    kd=kdtree.KDTree(len(body.data.vertices))
    for v in body.data.vertices: kd.insert(body.matrix_world@(v.co+v.normal*.012),v.index)
    kd.balance();source_map={}
    for v in garment.data.vertices:
        _,i,d=kd.find(garment.matrix_world@v.co)
        if d<=.0001: source_map[v.index]=i
    report['sourceMatches']=len(source_map);report['rawGarmentVertices']=len(garment.data.vertices)
    report['modifiers']=[m.type for m in garment.modifiers]
    rest_vertices=snapshot(garment)[0];count=len(garment.data.vertices);layer_gaps=[]
    for j,co in enumerate(rest_vertices):
        i=source_map.get(j%count)
        d=(co-body.data.vertices[i].co).dot(body.data.vertices[i].normal) if i is not None else .012
        layer_gaps.append(.012 if abs(d-.012)<abs(d-.022) else .022)
    report['rest']=observe(body,garment)
    rig.data.pose_position='POSE'
    for frame in (1,24,44,60):
        bpy.context.scene.frame_set(frame);report['frames'].append(observe(body,garment));save()
    report['collisionPass']=all(r['intersectionPairs']==0 and r['minSignedDistance']>0 and r['negativeVertices']==0 and r['finite'] for r in [report['rest']]+report['frames'])
    report['baselineReproduced']=all(r['intersectionPairs']>0 and r['minSignedDistance']<0 for r in report['frames']) and report['rest']['intersectionPairs']==0
    capture(1,'pose-1-armpit-closeup',(-.7,-2,1.38),(-.18,0,1.34),.48)
    capture(24,'pose-24-armpit-closeup',(-.7,-2,1.38),(-.18,0,1.34),.48)
    capture(24,'pose-24-raised-arm',(3,-6,2.4),(0,0,1.02),2.15)
    capture(44,'pose-44-forward-bend',(3,-6,2.4),(0,0,.98),2.15)
    report['finishedAt']=time.time();save()
except Exception:
    report['error']=traceback.format_exc();save();print(report['error'],flush=True)
finally:
    # Fresh GUI startup can ignore a synchronous quit before its first event
    # loop. Defer to that loop so the independent process always closes itself.
    def quit_after_startup():
        bpy.ops.wm.quit_blender()
        return None
    bpy.app.timers.register(quit_after_startup,first_interval=.25)
`;
const script = join(runDir, 'probe.py');
writeFileSync(script, python);
const args=['--factory-startup','--python',script];
assert.ok(!args.includes('--background'));
const child=spawn(process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe', args, { cwd:root,env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'} });
writeFileSync(join(runDir,'launch.json'),JSON.stringify({pid:child.pid,existing,baseline,rayCap,surfaceFollow,args},null,2));
const log=[];
child.stdout.on('data',b=>{log.push(b);process.stdout.write(b)});
child.stderr.on('data',b=>{log.push(b);process.stderr.write(b)});
let expired=false;
const deadline=setTimeout(()=>{expired=true;child.kill()},300000);
let code;
try { code=await new Promise((resolve,reject)=>{child.on('error',reject);child.on('exit',resolve)}); }
finally {clearTimeout(deadline);writeFileSync(join(runDir,'blender.log'),Buffer.concat(log));}
assert.ok(!expired,`Independent Blender exceeded five-minute deadline: ${runDir}`);
const report=JSON.parse(readFileSync(join(runDir,'report.json'),'utf8'));
console.log(JSON.stringify({runDir,code,collisionPass:report.collisionPass,baselineReproduced:report.baselineReproduced,error:report.error??null},null,2));
assert.equal(code,0);assert.ok(!report.error,report.error);
if (!existing) assert.ok(baseline ? report.baselineReproduced : report.collisionPass,
  baseline ? 'Pose penetration baseline no longer reproduces' : 'Strict pose clearance regression failed; see report.json (V7-FIX-POSE remains PARTIAL)');
