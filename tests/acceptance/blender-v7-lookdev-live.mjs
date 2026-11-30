// Isolated real Blender GUI acceptance, uses the production tools/services.
// Run: node tests/acceptance/blender-v7-lookdev-live.mjs
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdirSync, writeFileSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderTools, createBlenderJobStore, createBlenderCapture } from '../../targets/three-d/tools.js';
import { createBlenderCoordinator } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/artifact-store.js';
import { normalizeCaptureImage } from '../../targets/three-d/spec/reference.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const runDir = join(root, 'output/blender-v7/lookdev', `${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const workspaceKey = `v7-lookdev-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceId: workspaceKey, workspaceRoot: root, owner: workspaceKey };
const viewport = createBlenderViewport({ blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe', commandTimeoutMs: 90000 });
const getViewport = () => viewport;
const artifactStore = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: request => request.authorizeStore?.(request) ?? false });
const coordinator = createBlenderCoordinator({ getViewport });
const jobStore = createBlenderJobStore();
const capture = createBlenderCapture({ getViewport, getArtifactStore: () => artifactStore });
const tools = new Map(createBlenderTools({ getViewport, coordinator, resolveContext: async () => context, artifactStore, jobStore, capture }).map(tool => [tool.name, tool]));
const report = { taskId: 'V7-W1-LOOKDEV', runDir, workspaceKey, status: 'RUNNING', results: [], sourceSha256: Object.fromEntries(['targets/three-d/dsh_blender_kit/lookdev.py', 'targets/three-d/ast_sandbox.py'].map(path => [path, createHash('sha256').update(readFileSync(join(root,path))).digest('hex')])) };
const save = () => writeFileSync(join(runDir, 'report.json'), JSON.stringify(report, null, 2));
let sequence = 0;
let live;
async function invoke(name, args) {
  let value;
  for (let attempt = 0; ; attempt++) {
    try { value = await tools.get(name).execute(args, {}); break; }
    catch (error) { if (!['BUSY','BLENDER_BUSY'].includes(error.code) || attempt >= 20) throw error; await delay(1500); }
  }
  writeFileSync(join(runDir, `receipt-${++sequence}.json`), JSON.stringify({ name, args, value }, null, 2));
  return value;
}
async function script(label, code) {
  const result = await invoke('blender_scene_apply', { action: 'apply', ...live, ops: [{ opId: 'script.exec', stepId: `lookdev_${label}_${sequence}`, args: { code, allowUnmanaged: true, limits: { timeoutMs: 30000, maxTriangles: 100000 } } }] });
  assert.equal(result.effectState, 'committed', JSON.stringify(result));
  return result;
}
async function query() {
  const result = await invoke('blender_scene_query', { action: 'query', ...live, kind: 'scene', includeUnmanaged: true, limit: 1000 });
  assert.equal(result.ok, true);
  return result.data.items;
}
const cleanCode = `import bpy
bpy.context.scene.camera = None
bpy.context.scene.world = None
for obj in list(bpy.data.objects):
    if obj.name.startswith('V7Lookdev'):
        bpy.data.objects.remove(obj, do_unlink=True)
for blocks in (bpy.data.meshes, bpy.data.cameras, bpy.data.lights, bpy.data.materials, bpy.data.worlds, bpy.data.collections):
    for block in list(blocks):
        if block.name.startswith('V7Lookdev') and block.users == 0:
            blocks.remove(block)
assert not [obj for obj in bpy.data.objects if obj.name.startswith('V7Lookdev')]
assert not [block for blocks in (bpy.data.meshes, bpy.data.cameras, bpy.data.lights, bpy.data.materials, bpy.data.worlds, bpy.data.collections) for block in blocks if block.name.startswith('V7Lookdev')]`;

function pixelFill(bytes) {
  const { pixels, widthPx: width, heightPx: height } = normalizeCaptureImage(bytes);
  const background = [...pixels.subarray(0,3)];
  let x0=width, x1=-1, y0=height, y1=-1, count=0;
  for (let y=0; y<height; y++) for (let x=0; x<width; x++) {
    const i=(y*width+x)*4;
    const distance=Math.sqrt(background.reduce((sum,v,c)=>sum+(pixels[i+c]-v)**2,0));
    if (distance>18) { x0=Math.min(x0,x); x1=Math.max(x1,x); y0=Math.min(y0,y); y1=Math.max(y1,y); count++; }
  }
  assert.ok(count>0, 'Foreground must exist');
  const spans=[(x1-x0+1)/width,(y1-y0+1)/height];
  return { method:'foreground RGB distance >18 from top-left background; max normalized bbox span', background, bboxPx:[x0,y0,x1-x0+1,y1-y0+1], spans, fillRatio:Math.max(...spans), foregroundPixelArea:count/(width*height) };
}
function projectedFill(bounds, camera) {
  const az=35*Math.PI/180, el=22*Math.PI/180;
  const right=[-Math.sin(az),Math.cos(az),0];
  const up=[-Math.sin(el)*Math.cos(az),-Math.sin(el)*Math.sin(az),Math.cos(el)];
  const forward=[-Math.cos(el)*Math.cos(az),-Math.cos(el)*Math.sin(az),-Math.sin(el)];
  const dot=(a,b)=>a.reduce((sum,v,i)=>sum+v*b[i],0);
  const points=[];
  for (const x of [bounds.min[0],bounds.max[0]]) for (const y of [bounds.min[1],bounds.max[1]]) for (const z of [bounds.min[2],bounds.max[2]]) {
    const delta=[x,y,z].map((v,i)=>v-camera.location[i]);
    const depth=dot(delta,forward);
    points.push([dot(delta,right)/(2*depth*18/50),dot(delta,up)/(2*depth*18/50/(960/540))]);
  }
  const spans=[0,1].map(i=>Math.max(...points.map(p=>p[i]))-Math.min(...points.map(p=>p[i])));
  return {method:'independent perspective projection of scene_query bboxWorld',spans,fillRatio:Math.max(...spans)};
}

try {
  await viewport.frame({ input: [], size: [960,540], editors: [] }, undefined, workspaceKey);
  const hello = await viewport.command({ id:'hello', targetId:workspaceKey, generation:1, op:'hello', payload:{} }, undefined, workspaceKey);
  assert.equal(hello.version,'5.3.0');
  report.blenderVersion=hello.version;
  report.pid=viewport.status(workspaceKey).pid;
  const projects=await invoke('blender_project',{action:'list'});
  live=projects.data.projects[0].live;
  report.live=live;
  await script('hide_factory', `import bpy\nfor obj in bpy.context.scene.objects:\n    obj.hide_render=True`);
  for (const size of [.3,5]) {
    const label=size===.3?'small-0.3m':'large-5m';
    try {
      const receipt=await script(`build_${label.replaceAll('.','_').replaceAll('-','_')}`, `import bpy
import dsh_blender_kit.lookdev as lookdev
import dsh_blender_kit as kit
scene=bpy.context.scene
scene.render.resolution_x=960
scene.render.resolution_y=540
scene.render.resolution_percentage=100
scene.render.pixel_aspect_x=1
scene.render.pixel_aspect_y=1
scene.render.film_transparent=False
obj=kit.geo.make_box((${size}*.8,${size}*.6,${size}), name='V7Lookdev-Asset',location=(0,0,${size}/2))
kit.geo.hard_surface_bevel_cut(obj,width=${size}*.025,segments=4,apply=True)
mat=bpy.data.materials.new('V7Lookdev-Material')
mat.use_nodes=True
bsdf=mat.node_tree.nodes.get('Principled BSDF')
bsdf.inputs['Base Color'].default_value=(.045,.22,.4,1)
bsdf.inputs['Metallic'].default_value=.25
bsdf.inputs['Roughness'].default_value=.34
obj.data.materials.append(mat)
camera=lookdev.frame_camera([obj],name='V7Lookdev-Camera')
lights=lookdev.setup_lighting([obj])
world=lookdev.clean_world_bg()
assert scene.camera==camera
assert len(lights)==3
assert abs(lights['key'].data.energy-500*${size}*${size})<.01
assert abs(world.node_tree.nodes.get('Background').inputs['Strength'].default_value-.6)<1e-6`);
      const objects=await query();
      const asset=objects.find(o=>o.name==='V7Lookdev-Asset');
      const camera=objects.find(o=>o.name==='V7Lookdev-Camera');
      assert.ok(asset?.bboxWorld && camera?.location);
      let captured=await invoke('blender_capture',{action:'capture',...live,source:'render',engine:'EEVEE',resolution:{width:960,height:540},samples:64});
      if (captured.data.jobId) {
        const jobId=captured.data.jobId;
        for (;;) {
          await delay(1000);
          const status=await invoke('blender_job',{action:'status',jobId});
          if (status.data.state==='failed') throw new Error(JSON.stringify(status));
          if (status.data.state==='succeeded') { captured=await invoke('blender_job',{action:'result',jobId}); captured={data:captured.data.result}; break; }
        }
      }
      const image=captured.data;
      const stored=await artifactStore.get({workspaceId:workspaceKey,actor:context.owner,authorizeStore:()=>true,artifactId:image.artifactId});
      const path=join(runDir,`${label}.png`);
      writeFileSync(path,stored.bytes);
      assert.equal(stored.bytes.readUInt32BE(16),960);
      assert.equal(stored.bytes.readUInt32BE(20),540);
      const pixels=pixelFill(stored.bytes);
      const projected=projectedFill(asset.bboxWorld,camera);
      const result={label,sizeMeters:size,status:'PASS',effectState:receipt.effectState,bboxWorld:asset.bboxWorld,cameraLocation:camera.location,projected,pixels,render:{...image,path,width:960,height:540}};
      report.results.push(result); save();
      assert.ok(pixels.fillRatio>=.55 && pixels.fillRatio<=.75,JSON.stringify(result));
      assert.ok(Math.abs(projected.fillRatio-.65)<1e-6,JSON.stringify(projected));
      console.log(JSON.stringify(result));
    } finally {
      await script(`cleanup_${label.replaceAll('.','_').replaceAll('-','_')}`,cleanCode);
      const remaining=(await query()).filter(o=>o.name.startsWith('V7Lookdev'));
      assert.equal(remaining.length,0);
      report.results.at(-1)?.label===label && (report.results.at(-1).cleanup={remainingObjects:0,datablockAssertion:'PASS'});
      save();
    }
  }
  assert.equal(report.results.length,2);
  report.status='PASS';
} catch (error) {
  report.status='FAIL'; report.error={code:error.code,message:error.message,stack:error.stack,details:error.details}; process.exitCode=1;
} finally {
  save();
  viewport.dispose();
  console.log(JSON.stringify({status:report.status,report:join(runDir,'report.json'),results:report.results.length,error:report.error}));
}
