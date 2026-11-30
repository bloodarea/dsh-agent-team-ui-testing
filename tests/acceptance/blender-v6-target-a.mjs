// M5-01: measured reference -> smooth lamp, external texture/bake, silhouette, exports.
// node tests/acceptance/blender-v6-target-a.mjs [--smoke]
import { writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { targetHarness, assert, encodeRgbaPng, texturePng, py } from './blender-v6-target-common.mjs';
const h=targetHarness('a');
await h.run(async()=>{
  const size=640,pixels=new Uint8Array(size*size*4).fill(255);
  const put=(x,y,c=[35,52,65,255])=>{if(x>=0&&x<size&&y>=0&&y<size)pixels.set(c,(y*size+x)*4);};
  // Independent CPU side elevation, 400 pixels/m, base width 1.20m.
  for(let y=40;y<=520;y++)for(let x=80;x<=560;x++){
    const z=(520-y)/400,r=Math.abs(x-320)/400;
    const base=z<=0.08&&r<=0.6,stem=z>=0.08&&z<=1.2&&r<=0.07;
    const shade=z>=0.72&&z<=1.2&&r<=0.42-(z-0.72)*0.3125;
    if(base||stem||shade)put(x,y);
  }
  // Metric ruler and compact bitmap text "1.20m"; retained in the source, excluded from subject ROI.
  for(let x=80;x<=560;x++)put(x,580);
  for(const x of [80,560])for(let y=570;y<=590;y++)put(x,y);
  const glyphs={'1':['010','110','010','010','111'],'.':['000','000','000','000','010'],'2':['111','001','111','100','111'],'0':['111','101','101','101','111'],'m':['000','111','111','101','101']};
  for(const [j,ch] of [...'1.20m'].entries())for(let y=0;y<5;y++)for(let x=0;x<3;x++)if(glyphs[ch][y][x]==='1')for(let a=0;a<3;a++)for(let b=0;b<3;b++)put(285+j*12+x*3+a,596+y*3+b);
  const png=encodeRgbaPng(size,size,pixels);writeFileSync(join(h.runDir,'reference-1.20m.png'),png);
  const cropped=new Uint8Array(512*512*4);for(let y=0;y<512;y++)cropped.set(pixels.subarray(((y+24)*640+64)*4,((y+24)*640+576)*4),y*512*4);
  const roi=await h.putArtifact(encodeRgbaPng(512,512,cropped));await h.artifact(roi.artifactId,'reference-subject-roi.png');
  const ref=await h.putArtifact(png);let metersPerPixel;
  await h.check('reference-calibration',async()=>{
    const anchors=[{sourceId:'src_lamp',p1:[80/640,580/640],p2:[560/640,580/640],lengthMeters:1.2}];h.save('anchors.json',anchors);
    const v=await h.invoke('blender_reference_analyze',{action:'analyze',profile:'whitebox_v2',references:[{sourceId:'src_lamp',artifactId:ref.artifactId,sha256:ref.sha256}],anchors});
    const report=JSON.parse((await h.artifact(v.data.resultArtifactId,'reference-analysis.json')).bytes.toString());
    const c=report.results[0].result.calibration;assert.equal(c.status,'calibrated-planar');
    for(const key of ['metersPerPixel','widthMeters','heightMeters','uncertaintyMeters'])assert.ok(Number.isFinite(c[key])&&c[key]>0,key);
    metersPerPixel=c.metersPerPixel;assert.ok(Math.abs(metersPerPixel-0.0025)<1e-5);return c;
  });
  assert.ok(metersPerPixel,'Calibration is a prerequisite');
  const built=await h.check('model',async()=>{
    await h.script('lamp-whitebox',`
base = smooth(kit.geo.lathe_profile([(0.59,0),(0.6,0.008),(0.6,0.072),(0.59,0.08)],64,name='Base'))
stem = smooth(kit.geo.lathe_profile([(0.07,0.08),(0.07,0.72)],64,name='Stem'))
shade = smooth(kit.geo.lathe_profile([(0.42,0.72),(0.27,1.2)],96,name='Shade',cap_ends=True))
bulb = smooth(kit.geo.make_sphere(0.105,48,24,name='Bulb',location=(0,0,0.825)))
for obj in [stem,shade,bulb]:
    obj.parent = base
unit = params['metersPerPixel']*400
for obj in [base,stem,shade,bulb]:
    for vertex in obj.data.vertices:
        vertex.co *= unit
    obj.location *= unit
    kit.qa.recalc_normals_outside(obj)
    assign(obj,kit.material.pbr_painted(name=obj.name+'Paint',base_color=(0.16,0.28,0.34),wear=0))
kit.uv.smart_uv_project([base,stem,shade,bulb])
# Clean white view with no floor/grid/light widgets for the independent silhouette test.
for area in bpy.context.screen.areas:
    if area.type == 'VIEW_3D':
        area.spaces.active.shading.background_type = 'WORLD'
        area.spaces.active.shading.color_type = 'SINGLE'
        area.spaces.active.shading.single_color = (0.16,0.23,0.3)
bpy.context.scene.world.color = (1,1,1)
`,{metersPerPixel});
    const q=await h.query('full');h.save('model.json',q);assert.equal(q.items.filter(i=>i.type==='MESH').length,4);return true;
  });
  if(!built)return;
  await h.check('silhouette',async()=>{
    await h.invoke('blender_view',{action:'set',...h.bound(),changes:{workspace:'layout'}});
    await h.invoke('blender_view',{action:'preset',...h.bound(),preset:'front'});
    await h.invoke('blender_view',{action:'focus',...h.bound(),targets:['Base','Stem','Shade','Bulb'],padding:1.15});
    await h.invoke('blender_view',{action:'set',...h.bound(),changes:{projection:'ORTHO',distance:2.5}});
    await h.script('silhouette-camera',`
camera_at((0,-4,0.6),(0,0,0.6),2.5)
bpy.context.scene.world.use_nodes = True
background = bpy.context.scene.world.node_tree.nodes['Background']
background.inputs['Color'].default_value = (1,1,1,1)
background.inputs['Strength'].default_value = 1
bpy.context.scene.render.film_transparent = False
bpy.context.scene.view_settings.view_transform = 'Standard'
`);
    const cap=await h.capture('render','front-render',{engine:'EEVEE',resolution:{width:640,height:360}});
    const frozen=await h.putArtifact(Buffer.from(JSON.stringify(await h.query('full'))),'application/json');
    return h.verify('silhouette',[{id:'silhouette',kind:'reference_diff',subject:'Shade',referenceArtifactId:roi.artifactId,captureArtifactId:cap.artifactId,mode:'silhouette',expected:{minIoU:0.80,tolerance:0.05,background:[255,255,255],thresholds:[16,32,64]}}],{source:'artifact',artifactId:frozen.artifactId,sha256:frozen.sha256});
  });
  await h.check('texture-bake',async()=>{
    const path=join(h.runDir,'albedo.png');writeFileSync(path,texturePng());
    const v=await h.project('loadAsset',{assetKind:'image',path:h.rel(path),colorspace:'sRGB',name:'LampAlbedo'});assert.equal(v.loaded,true);
    await h.script('texture-bake',`
shade = bpy.data.objects['Shade']
assign(shade,kit.material.pbr_pbr_maps(bpy.data.images[params['image']],name='LampPBR',roughness=0.55))
bpy.context.scene.render.engine = 'CYCLES'
bpy.context.scene.cycles.samples = 4
baked = kit.texture.bake_procedural_pbr(shade,size=params['size'],channels=('BASE_COLOR','ROUGHNESS'))
assert len(baked['images']) == 2
for image in baked['images'].values():
    assert image.size[0] == params['size'], image.name+' size mismatch'
    assert len(image.pixels) == params['size']*params['size']*4, image.name+' missing pixels'
    image.pack()
assert max(baked['images']['BASE_COLOR'].pixels[0::4]) > 0.01, 'Blank baked base color'
`,{image:v.datablockName,size:h.smoke?32:128});return h.query('nodes',{ids:['Shade']});
  });
  await h.check('geometry-material',()=>h.verify('geometry-material',[
    {id:'base_dimension',kind:'dimension',subject:'Base',expected:[1.2,1.2,0.08],tolerance:{value:0.002,unit:'m'}},
    {id:'grounded',kind:'grounded',subject:'Base',expected:true,tolerance:{value:0.001,unit:'m'}},
    ...['Base','Stem','Shade','Bulb'].flatMap((subject,i)=>[
      {id:`topology_${i}`,kind:'topology',subject,expected:{nonManifoldEdges:0,looseParts:1,maxTriangles:40000}},
      {id:`material_${i}`,kind:'material',subject,expected:{materialSlotCount:1,emptySlotCount:0,minSmoothRatio:0.99}}
    ])
  ]));
  await h.check('connections',()=>h.verify('connections',[
    {id:'bulb_in_shade',kind:'assembly',subject:'Bulb',reference:'Shade',expected:{contains:true}},
    {id:'base_stem_contact',kind:'contact',subject:'Stem',reference:'Base',expected:true},
    {id:'base_stem_clearance',kind:'clearance',subject:'Stem',reference:'Base',expected:0,tolerance:{value:0.002,unit:'m'}},
    {id:'stem_shade_contact',kind:'contact',subject:'Shade',reference:'Stem',expected:true},
    {id:'bulb_stem_contact',kind:'contact',subject:'Bulb',reference:'Stem',expected:true}
  ]));
  // Honest L3 gap: envelope contact cannot prove load-bearing mesh support.
  await h.check('assembly-support',()=>h.verify('assembly-support',[
    {id:'stem_supported',kind:'assembly',subject:'Stem',reference:'Base',expected:{support:true}},
    {id:'shade_supported',kind:'assembly',subject:'Shade',reference:'Stem',expected:{support:true}},
    {id:'bulb_nested',kind:'assembly',subject:'Bulb',reference:'Shade',expected:{contains:true}}
  ]));
  await h.check('four-views',()=>h.capture('inspection_sheet','four-views',{views:['front','right','top','iso_3_4'],layout:'2x2'}));
  await h.check('render',async()=>{
    await h.script('lighting',`
camera_at((2.5,-3.5,2.1),(0,0,0.62),2.0)
area_at('Key',(2,-3,4),(0,0,0.6),450,3)
area_at('Fill',(-2,-1,2),(0,0,0.6),180,2)
bpy.context.scene.world.color = (0.15,0.15,0.15)
`);return h.capture('render','beauty',{engine:'CYCLES',samples:h.smoke?4:24});
  });
  const saved=await h.check('save-blend',()=>h.saveBlend());
  if(saved)for(const format of ['glb','fbx'])await h.check(`roundtrip-${format}`,()=>h.roundtrip(format,['Base','Stem','Shade','Bulb']));
});
