// M5-03: continuous organic character, skinned clothing, cloth cape, 60-frame motion.
// node tests/acceptance/blender-v6-target-c.mjs [--smoke]
import { writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { targetHarness,assert,texturePng } from './blender-v6-target-common.mjs';
const h=targetHarness('c');
await h.run(async()=>{
  const built=await h.check('organic-model',async()=>{
    await h.script('organic-model',`
def ring(cx,cy,z,rx,ry,n=24):
    return [(cx+rx*math.cos(2*math.pi*i/n),cy+ry*math.sin(2*math.pi*i/n),z) for i in range(n)]
body = kit.geo.loft_sections([ring(0,0,z,rx,ry) for z,rx,ry in [(0.78,0.19,0.13),(0.9,0.23,0.15),(1.04,0.18,0.13),(1.18,0.19,0.14),(1.35,0.27,0.16),(1.45,0.26,0.14),(1.51,0.11,0.1)]],name='Body')
parts = [body]
for side in [-1,1]:
    leg = kit.geo.loft_sections([ring(side*x,y,z,rx,ry) for x,y,z,rx,ry in [(0.13,-0.08,0.045,0.11,0.18),(0.13,-0.07,0.12,0.09,0.17),(0.13,0,0.2,0.075,0.08),(0.14,0,0.43,0.09,0.1),(0.14,-0.015,0.53,0.095,0.095),(0.14,0,0.7,0.12,0.12),(0.13,0,0.91,0.14,0.145)]],name='Leg')
    parts.append(leg)
    arm = kit.geo.loft_sections([ring(side*x,0,z,rx,ry) for x,z,rx,ry in [(0.89,1.0,0.065,0.07),(0.86,1.09,0.075,0.07),(0.73,1.14,0.085,0.085),(0.59,1.21,0.095,0.09),(0.44,1.32,0.11,0.11),(0.28,1.4,0.14,0.125)]],name='Arm')
    parts.append(arm)
head = kit.geo.loft_sections([ring(0,y,z,rx,ry) for y,z,rx,ry in [(0,1.45,0.085,0.085),(0,1.57,0.09,0.09),(-0.015,1.62,0.11,0.12),(-0.01,1.72,0.145,0.14),(0,1.82,0.15,0.14),(0.01,1.91,0.12,0.11),(0.01,1.96,0.04,0.04)]],name='Head')
parts.append(head)
# Voxel union joins intersecting organic lofts into one genuinely continuous surface.
for obj in bpy.context.scene.objects:
    obj.select_set(obj in parts)
bpy.context.view_layer.objects.active = body
bpy.ops.object.join()
remesh = body.modifiers.new('Continuous organic union','REMESH')
remesh.mode = 'VOXEL'
remesh.voxel_size = 0.035
bpy.ops.object.modifier_apply(modifier=remesh.name)
relax = body.modifiers.new('Organic surface relaxation','SMOOTH')
relax.factor = 0.8
relax.iterations = 3
bpy.ops.object.modifier_apply(modifier=relax.name)
smooth(body)
kit.qa.recalc_normals_outside(body)
body.location.z = -min(vertex.co.z for vertex in body.data.vertices)
assign(body,kit.material.pbr_skin('Skin',(0.48,0.25,0.13),subsurface=0.1))
# Close-fitting tunic with a separate outer surface. Not a blockout primitive.
coat = smooth(kit.geo.loft_sections([ring(0,0,z,rx,ry) for z,rx,ry in [(0.83,0.255,0.18),(0.94,0.255,0.18),(1.08,0.225,0.17),(1.25,0.26,0.19),(1.39,0.305,0.19),(1.47,0.13,0.115)]],name='Tunic',cap_ends=False))
coat.location.z = body.location.z
shell = coat.modifiers.new('Garment thickness','SOLIDIFY')
shell.thickness = 0.012
shell.offset = 1
bpy.context.view_layer.objects.active = coat
bpy.ops.object.modifier_apply(modifier=shell.name)
smooth(coat)
kit.qa.recalc_normals_outside(coat)
assign(coat,kit.material.pbr_fabric('TunicFabric',(0.06,0.22,0.3)))
kit.uv.smart_uv_project([body,coat])
body.modifiers.new('Body cloth collision','COLLISION')
# Back cape, pinned along shoulder seam; open hem is an intentional cloth boundary.
nx,nz = 12,16
verts = [(-0.20+0.40*x/nx,0.195*math.sqrt(max(0.1,1-((-0.20+0.40*x/nx)/0.30)**2))+0.008+0.04*z/nz,1.35-0.65*z/nz) for z in range(nz+1) for x in range(nx+1)]
faces = [(z*(nx+1)+x,z*(nx+1)+x+1,(z+1)*(nx+1)+x+1,(z+1)*(nx+1)+x) for z in range(nz) for x in range(nx)]
mesh = bpy.data.meshes.new('CapeMesh')
mesh.from_pydata(verts,[],faces)
cape = bpy.data.objects.new('Cape',mesh)
bpy.context.scene.collection.objects.link(cape)
cape.location.z = body.location.z
smooth(cape)
assign(cape,kit.material.pbr_fabric('CapeFabric',(0.35,0.12,0.035)))
kit.uv.smart_uv_project([cape])
pin = cape.vertex_groups.new(name='ShoulderSeam')
pin.add(list(range(nx+1)),1,'REPLACE')
cloth = kit.physics.setup_cloth_with_pin(cape,'ShoulderSeam',30)
cloth.settings.quality = 5
cloth.point_cache.frame_start = 1
cloth.point_cache.frame_end = 60
cloth.collision_settings.use_collision = True
cloth.collision_settings.distance_min = 0.008
bpy.context.scene.frame_start = 1
bpy.context.scene.frame_end = 60
bpy.context.scene.render.fps = 24
camera_at((3,-5,2.6),(0,0,1),2.8)
area_at('Key',(2,-3,4),(0,0,1),500,3)
area_at('Fill',(-2,-1,2),(0,0,1),200,2)
`);
    const q=await h.query('mesh',{ids:['Body','Tunic','Cape']});h.save('organic-model.json',q);
    const body=q.items.find(i=>i.name==='Body');assert.equal(body.looseParts,1,'Body must be one continuous organic mesh');assert.ok(body.vertices>1500);assert.equal(body.nonManifoldEdges,0);assert.equal(body.smoothRatio,1);return true;
  });
  if(!built)return;
  await h.check('external-texture',async()=>{
    const path=join(h.runDir,'character-albedo.png');writeFileSync(path,texturePng());
    const a=await h.project('loadAsset',{assetKind:'image',path:h.rel(path),colorspace:'sRGB',name:'CharacterAlbedo'});
    await h.script('character-material',`assign(bpy.data.objects['Tunic'],kit.material.pbr_pbr_maps(params['image'],name='TunicPBR',roughness=0.8))\n`,{image:a.datablockName});return a;
  });
  const bound=await h.check('rig-bind',async()=>{
    await h.script('rig-bind',`
anchors = {'pelvis':(0,0,0.85),'spine':(0,0,1.02),'chest':(0,0,1.33),'neck':(0,0,1.52),'head':(0,0,1.7),'head_tip':(0,0,1.94)}
for side,sign in [('L',1),('R',-1)]:
    for key,point in [('shoulder',(0.27,0,1.4)),('elbow',(0.59,0,1.21)),('wrist',(0.82,0,1.08)),('hand',(0.91,0,1.03)),('hip',(0.13,0,0.85)),('knee',(0.14,-0.015,0.52)),('ankle',(0.13,0,0.17)),('toe',(0.13,-0.21,0.06))]:
        anchors[key+'.'+side] = (point[0]*sign,point[1],point[2])
offset = bpy.data.objects['Body'].location.z
anchors = {key:(point[0],point[1],point[2]+offset) for key,point in anchors.items()}
rig = kit.character.create_rig_from_anchors(anchors,name='OrganicRig')
kit.character.bind_automatic_weights_clean([bpy.data.objects['Body'],bpy.data.objects['Tunic'],bpy.data.objects['Cape']],rig)
# Armature deformation first, cloth simulation second for the cape shoulder pins.
cape = bpy.data.objects['Cape']
# The close-fitting bodice follows the chest; this motion only animates arms/head, so arm influence would tear the neckline.
tunic = bpy.data.objects['Tunic']
for group in tunic.vertex_groups:
    if group.name in [bone.name for bone in rig.data.bones]:
        group.remove(list(range(len(tunic.data.vertices))))
tunic.vertex_groups['chest'].add(list(range(len(tunic.data.vertices))),1,'REPLACE')
# The broad back panel follows the chest, avoiding spurious arm influences at its shoulder seam.
for group in cape.vertex_groups:
    if group.name in [bone.name for bone in rig.data.bones]:
        group.remove(list(range(len(cape.data.vertices))))
cape.vertex_groups['chest'].add(list(range(len(cape.data.vertices))),1,'REPLACE')
arm = [m for m in cape.modifiers if m.type == 'ARMATURE'][0]
bpy.context.view_layer.objects.active = cape
bpy.ops.object.modifier_move_up(modifier=arm.name)
assert len(rig.data.bones) == 19
`);
    const q=await h.query('rig');h.save('rig.json',q);
    for(const item of q.items.filter(i=>i.type==='MESH')){assert.equal(item.rig.unweightedVertices,0);assert.ok(item.rig.maxWeightNormalizationDeviation<1e-5);}
    await h.verify('rig-bind',['Body','Tunic','Cape'].map((subject,i)=>({id:`rig_${i}`,kind:'rig',subject,expected:{unweightedVertices:0}})));return true;
  });
  if(!bound)return;
  await h.check('rest-pose',()=>h.capture('inspection_sheet','rest-pose-four-views',{views:['front','right','back','iso_3_4']}));
  await h.check('animation-60-frames',async()=>{
    await h.script('keyframes',`
rig = bpy.data.objects['OrganicRig']
for frame in range(1,61):
    phase = 2*math.pi*(frame-1)/59
    kit.anim.set_pose_bone_rotation(rig,'upper_arm.L',(0,15*math.sin(phase),-20*math.sin(phase)),frame)
    kit.anim.set_pose_bone_rotation(rig,'forearm.L',(12+12*math.sin(phase),0,0),frame)
    kit.anim.set_pose_bone_rotation(rig,'head',(0,0,8*math.sin(phase)),frame)
    kit.anim.keyframe_object_transform(rig,frame,location=(0,0,0),rotation_euler=(0,0,3*math.sin(phase)))
result = kit.anim.sample_pose_frames([1,16,30,45,60])
assert len(result['sampledFrames']) == 5, str(result['sampledFrames'])
assert any(sample['worldTransformDelta'] > 0.01 for sample in result['frames'][1:])
bpy.context.scene.frame_set(1)
`);
    const q=await h.query('animation',{ids:['OrganicRig'],sampleFrames:[1,16,30,45,60]});h.save('animation.json',q);assert.ok(q.items[0].keyframeCount>=60);
    return h.verify('animation-60-frames',[{id:'motion',kind:'animation',subject:'OrganicRig',expected:{frameStart:1,frameEnd:60,minKeyframes:60,sampleFrames:[1,16,45,60],boneName:'upper_arm.L',minRotationRadians:0.1}}]);
  });
  await h.check('controlled-clothing-physics',async()=>{
    await h.script('cloth-step',`
result = kit.physics.step_simulation_bounded(1,16,max_ms=10000)
assert not result['truncated'],str(result)
assert result['advancedFrames'] == 16
`);
    const q=await h.query('physics',{ids:['Cape','Body']});h.save('clothing-physics.json',q);return q;
  });
  await h.check('local-surface-contact',async()=>{
    await h.script('local-surface-contact',`
depsgraph = bpy.context.evaluated_depsgraph_get()
for source_name,target_name in [('Tunic','Body'),('Cape','Tunic')]:
    source = bpy.data.objects[source_name].evaluated_get(depsgraph)
    target = bpy.data.objects[target_name].evaluated_get(depsgraph)
    distances = []
    for vertex in source.data.vertices:
        world = source.matrix_world @ vertex.co
        point = target.matrix_world.inverted() @ world
        hit,nearest,normal,index = target.closest_point_on_mesh(point)
        if hit:
            distances.append((target.matrix_world @ nearest-world).length)
    assert distances, source_name+' no surface evidence'
    minimum = min(distances)
    print('CLOTHING_SURFACE_DISTANCE',source_name,target_name,minimum,max(distances))
    assert minimum <= 0.02, source_name+' local attachment gap '+str(minimum)
`);
    return {method:'evaluated closest_point_on_mesh',maxAttachmentGapMeters:0.02,rawEvidence:'runtime.stdout.log CLOTHING_SURFACE_DISTANCE'};
  });
  await h.check('topology-material-assembly',()=>h.verify('topology-material-assembly',[
    {id:'body_grounded',kind:'grounded',subject:'Body',expected:true,tolerance:{value:0.002,unit:'m'}},
    {id:'body_topology',kind:'topology',subject:'Body',expected:{nonManifoldEdges:0,looseParts:1,maxTriangles:100000}},
    {id:'tunic_topology',kind:'topology',subject:'Tunic',expected:{nonManifoldEdges:0,looseParts:1,maxTriangles:20000}},
    {id:'cape_topology',kind:'topology',subject:'Cape',expected:{looseParts:1,maxTriangles:20000}},
    {id:'tunic_body_clearance',kind:'clearance',subject:'Tunic',reference:'Body',expected:0,tolerance:{value:0.002,unit:'m'}},
    ...['Body','Tunic','Cape'].map((subject,i)=>({id:`smooth_${i}`,kind:'material',subject,expected:{materialSlotCount:1,emptySlotCount:0,minSmoothRatio:0.99}}))
  ]));
  // Whole-body envelopes cannot decide local fitted-garment attachments. Preserve the limitation.
  const assemblyObservation=await h.query('full',{ids:['Body','Tunic','Cape'],relations:true});
  h.save('assembly-observation.json',assemblyObservation);
  h.unknown('assembly','envelope-only: whole-object AABB does not decide fitted clothing attachment; support is not inferred from containment',{observation:'assembly-observation.json',alternativeEvidence:['rig.json','clothing-physics.json','verify-topology-material-assembly.json']});
  for(const frame of [1,16,45,60])await h.check(`pose-${frame}`,async()=>{
    await h.script(`pose-${frame}`,`bpy.context.scene.frame_set(params['frame'])\n`,{frame});
    const q=await h.query('animation',{ids:['OrganicRig'],sampleFrames:[frame]});h.save(`pose-${frame}.json`,q);
    await h.capture('inspection_sheet',`pose-${frame}-four-views`,{views:['front','right','back','iso_3_4']});
    return h.capture('render',`pose-${frame}-render`);
  });
  await h.check('beauty',()=>h.capture('render','beauty'));
  await h.script('export-rest-frame',`bpy.context.scene.frame_set(1)\n`);
  const saved=await h.check('save-blend',()=>h.saveBlend());
  if(saved)await h.check('roundtrip-glb',()=>h.roundtrip('glb',['Body','Tunic','Cape','OrganicRig'],{animation:true}));
});
