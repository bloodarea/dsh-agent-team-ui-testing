// M5-02: true GN staging, HDR environment, bounded rigid/cloth simulation.
// node tests/acceptance/blender-v6-target-b.mjs [--smoke]
// Focused continuation: --only=degradation,four-views --baseline=tests/acceptance/runs/v6-target-b-<timestamp>/report.json
import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { targetHarness,assert,pngMeanRGB,texturePng } from './blender-v6-target-common.mjs';
const onlyArg=process.argv.find(arg=>arg.startsWith('--only='));
const only=onlyArg?.slice(7).split(',').map(id=>id==='degradation'?'workspace-degradation':id);
if(only)assert.ok(only.length>0&&only.every(id=>['workspace-degradation','four-views'].includes(id)),'Only degradation,four-views are supported focused stages');
const baselineReport=process.argv.find(arg=>arg.startsWith('--baseline='))?.slice(11);
if(only)assert.ok(baselineReport,'Focused reruns require --baseline=<report.json> to preserve the complete B verdict');
const h=targetHarness('b',{only,baselineReport});
const shadingModes=['WIREFRAME','SOLID','MATERIAL','RENDERED'];
function captureMetadata(data,workspace,degraded){
  assert.equal(data.workspace,workspace);
  for(const item of [data,...(data.views??[])]){
    if(degraded){assert.equal(item.shadingUnavailable,true);assert.equal(Object.hasOwn(item,'shading'),false);}
    else {assert.ok(shadingModes.includes(item.shading),JSON.stringify(item));assert.equal(Object.hasOwn(item,'shadingUnavailable'),false);}
  }
  if(degraded)assert.ok(data.limitations?.some(text=>text.includes('no VIEW_3D region')),JSON.stringify(data));
}
async function captureChecks(){
  if(!only||only.includes('workspace-degradation'))await h.check('workspace-degradation',async()=>{
    const rows=[],errors=[];
    for(const workspace of ['compositing','rendering']){
      try{
        const set=await h.invoke('blender_view',{action:'set',...h.bound(),changes:{workspace}});
        const get=await h.invoke('blender_view',{action:'get',...h.bound()});
        assert.equal(get.data.viewAvailable??get.data.view?.viewAvailable,false);assert.equal(get.data.workspace,workspace);
        const capture=await h.capture('live',`workspace-${workspace}`);captureMetadata(capture.receipt,workspace,true);
        rows.push({workspace,set,get,capture});
      }catch(error){errors.push({workspace,message:error.message,code:error.code,details:error.details});}
    }
    h.save('workspace-degradation.json',{rows,errors});
    assert.equal(errors.length,0,JSON.stringify(errors));return rows;
  });
  if(!only||only.includes('four-views'))await h.check('four-views',async()=>{
    const rows=[],errors=[];
    for(const workspace of ['modeling','rendering']){
      try{
        await h.invoke('blender_view',{action:'set',...h.bound(),changes:{workspace,...(workspace==='modeling'?{shading:'SOLID'}:{})}});
        const get=await h.invoke('blender_view',{action:'get',...h.bound()});
        assert.equal(get.data.workspace,workspace);assert.equal(get.data.viewAvailable??get.data.view?.viewAvailable,workspace==='modeling');
        const capture=await h.capture('inspection_sheet',`four-views-${workspace}`,{views:['front','right','top','iso_3_4'],layout:'2x2'});
        captureMetadata(capture.receipt,workspace,workspace==='rendering');assert.equal(capture.receipt.views.length,4);
        assert.deepEqual(capture.receipt.views.map(view=>view.label),['front','right','top','iso_3_4']);
        rows.push({workspace,get,capture});
      }catch(error){errors.push({workspace,message:error.message,code:error.code,details:error.details});}
    }
    h.save('four-views.json',{rows,errors});
    assert.equal(errors.length,0,JSON.stringify(errors));return rows;
  });
  await h.invoke('blender_view',{action:'set',...h.bound(),changes:{workspace:'modeling'}});
}
await h.run(async()=>{
  if(only){
    await h.project('open',{path:h.rel(join(dirname(resolve(baselineReport)),'scene.blend'))});
    await captureChecks();return;
  }
  const built=await h.check('gn-staging',async()=>{
    await h.script('staging',`
floor = kit.geo.make_box((6,5,0.15),name='Floor',location=(0,0,-0.075))
assign(floor,kit.material.pbr_painted('FloorPaint',(0.12,0.18,0.22),wear=0))
kit.physics.setup_rigid_body(floor,'PASSIVE','BOX')
post = kit.geo.make_box((0.16,0.16,1.7),name='GridPosts',location=(0,1.7,0.85))
kit.geo.hard_surface_bevel_cut(post,0.025,3,apply=True)
smooth(post)
assign(post,kit.material.pbr_metal('Posts',(0.2,0.35,0.4),roughness=0.35))
kit.gn.grid_array(post,(4,1,1),(1.2,1,1))
# Up-facing scatter mesh, with native floor providing the actual support plane.
mesh = bpy.data.meshes.new('ScatterSurfaceMesh')
mesh.from_pydata([(-2.5,-1.8,0),(2.5,-1.8,0),(2.5,-0.9,0),(-2.5,-0.9,0)],[],[(0,1,2,3)])
surface = bpy.data.objects.new('ScatterSurface',mesh)
bpy.context.scene.collection.objects.link(surface)
collection = bpy.data.collections.new('PebbleSource')
# Not linked to scene: source only, GN instances are the deliverable.
pebble = smooth(kit.geo.lathe_profile([(0.09,0),(0.12,0.04),(0.08,0.11),(0,0.14)],24,name='Pebble'))
for col in list(pebble.users_collection):
    col.objects.unlink(pebble)
collection.objects.link(pebble)
assign(pebble,kit.material.pbr_painted('PebblePaint',(0.3,0.2,0.08),wear=0))
kit.gn.scatter_on_surface(surface,collection,3.0,19,False)
beam = kit.geo.make_box((4,0.18,0.18),name='Beam',location=(0,1.7,1.79))
assign(beam,kit.material.pbr_painted('BeamPaint',(0.3,0.2,0.08),wear=0))
ball = smooth(kit.geo.make_sphere(0.22,32,16,name='FallingBall',location=(-0.8,0,1.6)))
assign(ball,kit.material.pbr_painted('BallPaint',(0.5,0.12,0.045),wear=0))
kit.physics.setup_rigid_body(ball,'ACTIVE','CONVEX_HULL',1)
ball.rigid_body.use_margin = True
ball.rigid_body.collision_margin = 0.002
# Cloth starts horizontal behind beam, two front edge corners pinned to beam.
n = 12
verts = [(-0.7+1.4*x/n,1.7+0.9*y/n,1.88) for y in range(n+1) for x in range(n+1)]
faces = [(y*(n+1)+x,y*(n+1)+x+1,(y+1)*(n+1)+x+1,(y+1)*(n+1)+x) for y in range(n) for x in range(n)]
mesh = bpy.data.meshes.new('BannerMesh')
mesh.from_pydata(verts,[],faces)
cloth = bpy.data.objects.new('Banner',mesh)
bpy.context.scene.collection.objects.link(cloth)
smooth(cloth)
assign(cloth,kit.material.pbr_fabric('BannerFabric',(0.1,0.3,0.4)))
pin = cloth.vertex_groups.new(name='Pin')
pin.add([0,n],1,'REPLACE')
mod = kit.physics.setup_cloth_with_pin(cloth,'Pin',20)
mod.settings.quality = 5
mod.point_cache.frame_start = 1
mod.point_cache.frame_end = 60
for obj in [floor,beam]:
    obj.modifiers.new('Collision','COLLISION')
bpy.context.scene.frame_start = 1
bpy.context.scene.frame_end = 60
bpy.context.scene.render.fps = 24
bpy.context.scene.rigidbody_world.point_cache.frame_end = 60
camera_at((6,-8,5),(0,0.4,0.8),7.2)
bpy.context.scene.world.use_nodes = True
bpy.context.scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value = 0.02
`);
    const nodes=await h.query('nodes',{ids:['GridPosts','ScatterSurface']});h.save('nodes.json',nodes);
    assert.equal(nodes.items.length,2);assert.ok(nodes.items.every(i=>i.geometryNodes?.length>0),JSON.stringify(nodes));
    await h.script('gn-instance-counts',`
depsgraph = bpy.context.evaluated_depsgraph_get()
for name in ['GridPosts','ScatterSurface']:
    obj = bpy.data.objects[name]
    count = sum(1 for row in depsgraph.object_instances if row.is_instance and row.parent is not None and row.parent.original == obj)
    assert 0 < count <= 20000, name+': '+str(count)
    if name == 'GridPosts':
        assert count == 4, str(count)
    print('TARGET_B_INSTANCES|'+name+'|'+str(count),flush=True)
`);
    const instanceCounts=Object.fromEntries(readFileSync(join(h.runDir,'runtime.stdout.log'),'utf8').split(String.fromCharCode(10)).filter(line=>line.includes('TARGET_B_INSTANCES|')).map(line=>{const [name,count]=line.slice(line.indexOf('TARGET_B_INSTANCES|')+19).trim().split('|');return [name,Number(count)];}));
    assert.equal(instanceCounts.GridPosts,4);assert.ok(instanceCounts.ScatterSurface>0&&instanceCounts.ScatterSurface<=20000);h.save('gn-instance-counts.json',instanceCounts);
    return {instanceCounts,geometryNodes:nodes.items.map(i=>({name:i.name,geometryNodes:i.geometryNodes})),evidence:['nodes.json','gn-instance-counts.json','runtime.stdout.log']};
  });
  if(!built)return;
  await h.check('gn-instance-limit-rollback',async()=>{
    const before=await h.query('object');let thrown;
    try{await h.script('over-limit',`limit_obj = kit.geo.make_box((1,1,1),name='TargetBOverLimit')
kit.gn.grid_array(limit_obj,(30,30,23),(1,1,1))`);}catch(error){thrown=error;}
    assert.ok(thrown,'Over 20000 GN instances must fail');
    assert.equal(thrown.details?.runtimeCode,'INSTANCE_LIMIT_EXCEEDED');assert.equal(thrown.details?.rolledBack,true);
    const after=await h.query('object');assert.equal(after.items.length,before.items.length);assert.ok(!after.items.some(item=>item.name==='TargetBOverLimit'));
    const detail={runtimeCode:thrown.details.runtimeCode,clientCode:thrown.code,rolledBack:thrown.details.rolledBack,beforeObjectCount:before.items.length,afterObjectCount:after.items.length};h.save('gn-instance-limit-rollback.json',detail);return detail;
  });
  await h.check('external-texture',async()=>{
    const path=join(h.runDir,'banner-albedo.png');writeFileSync(path,texturePng());
    const asset=await h.project('loadAsset',{assetKind:'image',path:h.rel(path),colorspace:'sRGB',name:'BannerAlbedo'});
    await h.script('banner-texture',`obj = bpy.data.objects['Banner']\nkit.uv.smart_uv_project([obj])\nassign(obj,kit.material.pbr_pbr_maps(params['image'],name='BannerPBR',roughness=0.8))\n`,{image:asset.datablockName});return asset;
  });
  await h.check('hdri-lighting',async()=>{
    const before=await h.capture('render','lighting-before');
    // Small genuine linear RGBE equirectangular environment, bright warm sky strip.
    const width=16,height=8,rgbe=Buffer.alloc(width*height*4);
    for(let y=0;y<height;y++)for(let x=0;x<width;x++)rgbe.set(y<3?[180,160,125,132]:[90,125,180,129],(y*width+x)*4);
    const path=join(h.runDir,'studio.hdr');writeFileSync(path,Buffer.concat([Buffer.from(`#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y ${height} +X ${width}\n`),rgbe]));
    const asset=await h.project('loadAsset',{assetKind:'hdri',path:h.rel(path),colorspace:'Linear Rec.709',name:'TargetStudioHDRI'});
    await h.script('world-hdri',`
world = bpy.context.scene.world
world.use_nodes = True
tree = world.node_tree
tree.nodes.clear()
env = tree.nodes.new('ShaderNodeTexEnvironment')
env.image = bpy.data.images[params['image']]
background = tree.nodes.new('ShaderNodeBackground')
background.inputs['Strength'].default_value = 0.6
output = tree.nodes.new('ShaderNodeOutputWorld')
tree.links.new(env.outputs['Color'],background.inputs['Color'])
tree.links.new(background.outputs['Background'],output.inputs['Surface'])
assert len(env.image.pixels) > 0
`,{image:asset.datablockName});
    const after=await h.capture('render','lighting-after');assert.notEqual(before.sha256,after.sha256,'Lighting must change rendered pixels');
    const mean=async cap=>pngMeanRGB((await h.artifact(cap.artifactId)).bytes);
    const a=await mean(before),b=await mean(after);assert.ok(b>a+5,`${a} -> ${b}`);return{asset,meanBefore:a,meanAfter:b};
  });
  const samples=[];
  await h.check('bounded-physics',async()=>{
    for(const [start,end] of [[1,1],[2,20],[21,60]]){
      await h.script(`step-${end}`,`
step = kit.physics.step_simulation_bounded(params['start'],params['end'],max_ms=10000)
assert not step['truncated'], str(step)
assert step['frames'][-1] == params['end']
`,{start,end});
      const q=await h.query('full',{ids:['FallingBall','Banner'],evaluated:true});h.save(`physics-frame-${end}.json`,q);
      samples.push({frame:end,items:q.items.map(i=>({name:i.name,bboxWorld:i.bboxWorld,location:i.location}))});
      await h.invoke('blender_view',{action:'preset',...h.bound(),preset:'iso_3_4'});
      await h.invoke('blender_view',{action:'focus',...h.bound(),targets:['Floor','Beam','FallingBall','Banner'],padding:1.15});
      await h.capture('live',`physics-frame-${end}`);
    }
    h.save('physics-position-table.json',samples);
    const initial=samples[0].items.find(i=>i.name==='FallingBall'),final=samples.at(-1).items.find(i=>i.name==='FallingBall');
    assert.ok(initial.bboxWorld.min[2]-final.bboxWorld.min[2]>1,'Rigid body must fall >1m');
    const clothStart=samples[0].items.find(i=>i.name==='Banner'),clothEnd=samples.at(-1).items.find(i=>i.name==='Banner');assert.ok(clothStart.bboxWorld.min[2]-clothEnd.bboxWorld.min[2]>0.1,'Cloth must sag');
    const physics=await h.query('physics',{ids:['Floor','FallingBall','Banner']});h.save('physics.json',physics);return samples;
  });
  await h.check('connections',async()=>{
    await h.script('banner-pin-contact',`
cloth = bpy.data.objects['Banner'].evaluated_get(bpy.context.evaluated_depsgraph_get())
beam = bpy.data.objects['Beam'].evaluated_get(bpy.context.evaluated_depsgraph_get())
for index in [0,12]:
    world = cloth.matrix_world @ cloth.data.vertices[index].co
    local = beam.matrix_world.inverted() @ world
    hit,nearest,normal,face = beam.closest_point_on_mesh(local)
    assert hit
    distance = (beam.matrix_world @ nearest-world).length
    print('BANNER_PIN_DISTANCE',index,distance)
    assert distance <= 0.002,'Hanging banner seam detached: '+str(distance)
`);
    return h.verify('connections',[
    {id:'floor_ground',kind:'grounded',subject:'Floor',expected:true,tolerance:{value:0.001,unit:'m'}},
    {id:'posts_ground',kind:'grounded',subject:'GridPosts',expected:true,tolerance:{value:0.002,unit:'m'}},
    {id:'ball_ground',kind:'grounded',subject:'FallingBall',expected:true,tolerance:{value:0.01,unit:'m'}},
    {id:'posts_floor',kind:'contact',subject:'GridPosts',reference:'Floor',expected:true},
    {id:'beam_posts',kind:'contact',subject:'Beam',reference:'GridPosts',expected:true}
  ]);
  });
  await h.check('assembly-support',()=>h.verify('assembly-support',[
    {id:'posts_support',kind:'assembly',subject:'GridPosts',reference:'Floor',expected:{support:true}},
    {id:'beam_support',kind:'assembly',subject:'Beam',reference:'GridPosts',expected:{support:true}}
  ]));
  h.unknown('hanging-banner-assembly','envelope-only upward-support predicate does not decide a hanging cloth attachment; native pin-contact result is recorded separately against 0.002m',{evidence:['script-banner-pin-contact.json','runtime.stdout.log','physics-position-table.json']});
  await captureChecks();
  await h.check('beauty',()=>h.capture('render','beauty'));
  await h.check('save-blend',()=>h.saveBlend());
  for(const format of ['glb','fbx'])await h.check(`export-${format}`,async()=>{
    const name=`asset.${format}`;
    const receipt=await h.project('export',{path:h.rel(join(h.runDir,name)),format,selectedOnly:false,applyModifiers:true,embedTextures:true});
    const file=await h.fileReceipt(name,format);return {receipt,file};
  });
});
