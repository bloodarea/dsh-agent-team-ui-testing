// Real GUI acceptance: node tests/acceptance/blender-v5-target-scene.mjs [--minimal]
// Writes only this harness and tests/acceptance/runs; no --background.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdirSync, writeFileSync, readFileSync, appendFileSync } from 'node:fs';
import { join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';
import { setTimeout as delay } from 'node:timers/promises';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderCoordinator } from '../../targets/three-d/environment.js';
import { createBlenderTools } from '../../targets/three-d/tools.js';
import { ArtifactStore } from '../../targets/three-d/spec/artifact-store.js';
import { validateToolOutput } from '../../tools/blender/schema.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const runDir = join(root, 'tests/acceptance/runs', `blender-v5-target-scene-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const sha256 = bytes => createHash('sha256').update(bytes).digest('hex');
const save = (name, value) => writeFileSync(join(runDir, name), JSON.stringify(value, null, 2));
const log = text => { console.log(text); appendFileSync(join(runDir, 'output.log'), text + '\n'); };
const signal = AbortSignal.timeout(900000);
const workspaceKey = `target-scene-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceId: workspaceKey, workspaceRoot: root, owner: `target-scene-${process.pid}` };
const viewport = createBlenderViewport({ blenderExecutable: 'D:/Blender 5.3/blender.exe', commandTimeoutMs: 180000,
  spawnProcess(exe, args, options) {
    assert.ok(!args.includes('--background'));
    const child = spawn(exe, args, options);
    save('launch.json', { exe, args, pid: child.pid });
    child.stdout?.on('data', bytes => appendFileSync(join(runDir, 'runtime.stdout.log'), bytes));
    child.stderr?.on('data', bytes => appendFileSync(join(runDir, 'runtime.stderr.log'), bytes));
    return child;
  } });
const artifactStore = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: request => request.authorizeStore?.(request) ?? false });
const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
const tools = new Map(createBlenderTools({ getViewport: () => viewport, coordinator, resolveContext: async () => context, artifactStore }).map(t => [t.name, t]));
let seq = 0, live;
const checks = [], files = [];
async function invoke(name, args) {
  const id = ++seq;
  try {
    let result = await tools.get(name).execute(args, { signal });
    save(`tool-${id}.json`, { name, args, result });
    assert.deepEqual(validateToolOutput(name, result), { valid: true, errors: [] });
    if (result.data?.jobId && ['queued', 'running'].includes(result.data.status)) {
      const jobId = result.data.jobId;
      for (;;) {
        await delay(500, undefined, { signal });
        const job = await tools.get('blender_job').execute({ action: 'status', jobId }, { signal });
        if (['queued', 'running'].includes(job.data.status)) continue;
        save(`job-${jobId}.json`, job);
        assert.equal(job.data.state, 'succeeded', JSON.stringify(job));
        const completed = await tools.get('blender_job').execute({ action: 'result', jobId }, { signal });
        save(`job-${jobId}-result.json`, completed);
        result = { ...result, data: completed.data.result };
        break;
      }
    }
    return result;
  } catch (error) { save(`tool-${id}-error.json`, { name, args, code: error.code, message: error.message, stack: error.stack, details: error.details }); throw error; }
}
async function check(id, fn) {
  const started = Date.now();
  try { const detail = await fn(); checks.push({ id, status: 'PASS', elapsedMs: Date.now() - started, detail }); log(`PASS ${id} ${JSON.stringify(detail)}`); return detail; }
  catch (error) { checks.push({ id, status: 'FAIL', message: error.message, code: error.code, stack: error.stack }); throw error; }
  finally { save('report.json', { taskId: 'V5-W7-TARGET-2', runDir, checks, files }); }
}
async function apply(label, code, ops = []) {
  // Render/save may leave the timer callback without an operator-compatible area.
  // Use Blender's public context override to keep subsequent modeling in VIEW_3D.
  const scopedCode = `import bpy\nwindow = next(w for w in bpy.context.window_manager.windows if any(a.type == 'VIEW_3D' for a in w.screen.areas))\narea = next(a for a in window.screen.areas if a.type == 'VIEW_3D')\nregion = next(r for r in area.regions if r.type == 'WINDOW')\nwith bpy.context.temp_override(window=window, area=area, region=region):\n` + code.split('\n').map(line => '    ' + line).join('\n');
  const result = await invoke('blender_scene_apply', { action: 'apply', mode: 'apply', ...live,
    ops: [{ opId: 'script.exec', opVersion: 1, stepId: `scene_${++seq}_${label}`, args: { code: scopedCode, rollbackOnError: false, limits: { timeoutMs: 90000, maxTriangles: 150000 } } }, ...ops] });
  assert.equal(result.effectState, 'committed');
  return result.data;
}
async function query() { return (await invoke('blender_scene_query', { action: 'query', ...live, kind: 'full', includeUnmanaged: true, evaluated: true, relations: true, limit: 1000 })).data; }
async function verify(name, assertions) {
  assertions = assertions.map(row => ({ ...row, id: row.id.toLowerCase() }));
  // Each batch stays below the public assertion limit.
  const result = await invoke('blender_verify', { action: 'verify', source: 'live', ...live, assertions });
  save(`${name}.json`, result.data);
  assert.equal(result.data.status, 'pass', JSON.stringify(result.data));
  return result.data;
}
function recordFile(name) {
  const path = join(runDir, name), bytes = readFileSync(path);
  const entry = { name, path, bytes: bytes.length, sha256: sha256(bytes) }; files.push(entry); return entry;
}
async function capture(name, args) {
  const value = (await invoke('blender_capture', { action: 'capture', ...live, ...args, timeoutMs: 180000 })).data;
  const stored = await artifactStore.get({ workspaceId: workspaceKey, actor: context.owner, authorizeStore: () => true, artifactId: value.artifactId });
  const bytes = stored.bytes;
  assert.equal(bytes.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  writeFileSync(join(runDir, name), bytes);
  const file = recordFile(name); file.width = bytes.readUInt32BE(16); file.height = bytes.readUInt32BE(20);
  assert.equal(file.sha256, value.sha256); return file;
}
const helpers = `import bpy
import math
import dsh_blender_kit as kit
from mathutils import Vector

def material(obj, mat):
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    return obj

def box(name, size, location, mat, bevel=0.01):
    obj = kit.geo.make_box(size, name=name, location=location)
    material(obj, mat)
    if bevel > 0:
        kit.geo.hard_surface_bevel_cut(obj, width=bevel, segments=3, apply=True)
    return obj

def combine(name, parts):
    for obj in bpy.context.scene.objects:\n        obj.select_set(False)
    for obj in parts:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    bpy.ops.object.join()
    obj = parts[0]
    obj.name = name
    return obj

def aim(obj, point):
    obj.rotation_euler = (Vector(point) - obj.location).to_track_quat('-Z', 'Y').to_euler()
`;
const minimalCode = helpers + `
bpy.context.scene.unit_settings.system = 'METRIC'
wood = kit.material.pbr_wood('Walnut', (0.25,0.105,0.042), roughness=0.44, bump_strength=0.06)
paint = kit.material.pbr_painted('Sage plaster', (0.19,0.29,0.23), roughness=0.74, coat=0.04, wear=0)
cream = kit.material.pbr_painted('Warm limestone', (0.64,0.57,0.44), roughness=0.8, coat=0.02, wear=0)
metal = kit.material.pbr_metal('Espresso bronze', (0.085,0.065,0.04), roughness=0.3)
fabric = kit.material.pbr_fabric('Saffron cushion', (0.48,0.23,0.055), roughness=0.83, bump_strength=0.04)
shade = kit.material.pbr_painted('Lamp cream', (0.85,0.69,0.38), roughness=0.4, coat=0.1, wear=0)
floor = box('Floor', (4,4,0.1), (0,0,0), cream, 0)
kit.qa.place_on(floor, 0)
wall = box('Wall_Back', (4,0.08,2.7), (0,1.96,0), paint, 0)
kit.qa.place_on(wall, floor)
# All table parts meet face-to-face; aggregate has exact support bottom and tabletop top.
parts = [box('TableTop', (1.2,0.85,0.075), (0,0,0.7225), wood, 0.018)]
for x in [-0.49,0.49]:
    for y in [-0.32,0.32]:
        parts.append(box('TableLeg', (0.065,0.065,0.685), (x,y,0.3425), metal, 0.008))
table = combine('Table', parts)
table.location.x -= 0.35
table.location.y -= 0.55
kit.qa.place_on(table, floor)
# Build one symmetric chair, then use a linked mesh copy in the full scene.
parts = [box('ChairSeat', (0.48,0.48,0.065), (0,0,0.4475), wood, 0.014),
         box('ChairCushion', (0.43,0.42,0.035), (0,-0.015,0.4975), fabric, 0.012),
         box('ChairBack', (0.48,0.055,0.36), (0,-0.2125,0.66), wood, 0.012)]
for x in [-0.19,0.19]:
    for y in [-0.19,0.19]:
        parts.append(box('ChairLeg', (0.045,0.045,0.415), (x,y,0.2075), metal, 0.005))
chair = combine('Chair_A', parts)
bpy.context.scene.cursor.location = (0,0,0)
bpy.context.view_layer.objects.active = chair
bpy.ops.object.origin_set(type='ORIGIN_CURSOR')
kit.geo.mirror_and_weld(chair, axis='X', bisect=True, apply=True)
chair.location = (-0.35,-1.38,0)
kit.qa.place_on(chair, floor)
parts = []
parts.append(material(kit.geo.lathe_profile([(0,0),(0.21,0),(0.21,0.04),(0.04,0.07),(0.025,0.07),(0.025,1.7),(0,1.7)], segments=32, name='LampStand'), metal))
parts.append(material(kit.geo.lathe_profile([(0.27,1.5),(0.27,1.53),(0.12,1.83),(0.11,1.83),(0.25,1.52)], segments=48, name='LampShade'), shade))
lamp = combine('FloorLamp', parts)
lamp.location = (1.35,-1.3,0)
kit.qa.place_on(lamp, floor)
kit.uv.smart_uv_project([o for o in bpy.context.scene.objects if o.type == 'MESH'], 66, 0.02)
# One real lamp for the minimal green gate, attached to its modeled fixture.
data = bpy.data.lights.new('Ambient', 'POINT')
data.energy = 95
data.color = (1,0.57,0.24)
data.shadow_soft_size = 0.22
obj = bpy.data.objects.new('Ambient', data)
bpy.context.scene.collection.objects.link(obj)
obj.location = (1.35,-1.3,1.75)
bpy.context.scene.world.color = (0.18,0.18,0.18)
# Initial perspective camera is kept for the final composition.
data = bpy.data.cameras.new('CafeCamera')
camera = bpy.data.objects.new('CafeCamera', data)
bpy.context.scene.collection.objects.link(camera)
camera.location = (6,-8,6.2)
camera.data.lens = 48
aim(camera, (0,0,1.05))
bpy.context.scene.camera = camera
bpy.context.scene.render.engine = 'CYCLES'
bpy.context.scene.cycles.samples = 24
`;
const expansionCode = helpers + `
for obj in bpy.context.scene.objects:
    if obj.mode != 'OBJECT':
        with bpy.context.temp_override(object=obj, active_object=obj):
            bpy.ops.object.mode_set(mode='OBJECT')
floor = bpy.data.objects['Floor']
wall = bpy.data.objects['Wall_Back']
table = bpy.data.objects['Table']
wood = bpy.data.materials['Walnut']
metal = bpy.data.materials['Espresso bronze']
cream = bpy.data.materials['Warm limestone']
paint = bpy.data.materials['Sage plaster']
white = kit.material.pbr_painted('Ivory ceramic', (0.89,0.83,0.69), roughness=0.24, coat=0.3, wear=0)
glass = kit.material.pbr_glass('Blue window glass', (0.51,0.72,0.78), roughness=0.15)
leaf = kit.material.pbr_painted('Leaf green', (0.08,0.23,0.10), roughness=0.68, coat=0, wear=0)
terra = kit.material.pbr_painted('Terracotta', (0.5,0.17,0.09), roughness=0.78, coat=0, wear=0)
# The two chairs share one data block; geometry edits propagate to both modules.
chair = bpy.data.objects['Chair_A']
copy = bpy.data.objects.new('Chair_B', chair.data)
bpy.context.scene.collection.objects.link(copy)
copy.location = (-1.38,-0.55,0)
copy.rotation_euler.z = -math.pi / 2
kit.qa.place_on(copy, floor)
counter = combine('Counter', [box('CounterBody',(0.8,0.65,0.95),(1.35,0.95,0.475),paint,0.018),box('CounterTop',(0.88,0.73,0.065),(1.35,0.95,0.9825),wood,0.015)])
kit.qa.place_on(counter, floor, offset=0.00001)
# Door stands on the slab; its back meets the front wall plane at y=1.92.
door = combine('Door', [box('DoorPanel',(0.75,0.04,2.1),(-1.32,1.9,1.05),wood,0.008),box('DoorHandle',(0.04,0.055,0.15),(-1.06,1.8525,1.0),metal,0.008)])
kit.qa.place_on(door, floor)
# Window is a wall-mounted glass panel with four face-joined frame rails.
parts = [box('WindowPane',(1.22,0.025,0.95),(0.12,1.9075,1.78),glass,0)]
for x in [-0.53,0.77]:
    parts.append(box('WindowRail',(0.08,0.05,1.11),(x,1.895,1.78),wood,0.006))
for z in [1.265,2.295]:
    parts.append(box('WindowRail',(1.22,0.05,0.08),(0.12,1.895,z),wood,0.006))
window = combine('Window',parts)
# Ceramic mug with thick open lip and an attached curved handle.
mug = material(kit.geo.lathe_profile([(0,0),(0.055,0),(0.067,0.015),(0.07,0.13),(0.062,0.135),(0.058,0.025),(0,0.025)], segments=48, name='MugBody'), white)
handle = material(kit.geo.sweep_tube([(0.06,0,0.105),(0.105,0,0.105),(0.12,0,0.075),(0.105,0,0.04),(0.06,0,0.04)], radius=0.009, bevel=4, name='MugHandle'), white)
bpy.ops.object.select_all(action='DESELECT')
handle.select_set(True)
bpy.context.view_layer.objects.active = handle
bpy.ops.object.convert(target='MESH')
mug = combine('Mug',[mug,handle])
mug.location.x += -0.63
mug.location.y += -0.57
kit.qa.place_on(mug, table)
vase = material(kit.geo.lathe_profile([(0,0),(0.065,0),(0.09,0.06),(0.075,0.16),(0.04,0.22),(0.035,0.22),(0.055,0.08),(0,0.025)], segments=48, name='Vase'), terra)
vase.location = (-0.12,-0.4,0)
kit.qa.place_on(vase, table)
# A countertop canister makes the service area readable.
jar = material(kit.geo.lathe_profile([(0,0),(0.09,0),(0.09,0.22),(0.1,0.23),(0.1,0.25),(0,0.25)], segments=32, name='CoffeeJar'), metal)
jar.location = (1.35,0.95,0)
kit.qa.place_on(jar,counter)
# Plant stem is continuous from planter to the leaf cluster, hence supported.
parts = [material(kit.geo.lathe_profile([(0,0),(0.14,0),(0.19,0.34),(0.17,0.36),(0,0.34)],segments=40,name='PlanterPot'),terra),box('PlantStem',(0.025,0.025,0.7),(0,0,0.65),wood,0.005)]
for i in range(6):
    angle = i * math.pi/3
    obj = box('Leaf',(0.24,0.07,0.045),(0.09*math.cos(angle),0.09*math.sin(angle),0.63+i*0.06),leaf,0.02)
    obj.rotation_euler = (0,0.25,angle)
    parts.append(obj)
plant = combine('Planter',parts)
plant.location.x += -1.46
plant.location.y += 0.91
kit.qa.place_on(plant,floor)
# Cafe wall plaque uses real editable text, converted before joining its board.
board = box('SignBoard',(0.98,0.035,0.3),(0.12,1.9025,2.55),metal,0.008)
data = bpy.data.curves.new('CafeTitle','FONT')
data.body = 'CORNER COFFEE'
data.align_x = 'CENTER'
data.size = 0.103
data.extrude = 0.001
text = bpy.data.objects.new('CafeTitle',data)
bpy.context.scene.collection.objects.link(text)
text.location = (0.12,1.883,2.52)
text.rotation_euler = (math.pi/2,0,0)
material(text,white)
bpy.ops.object.select_all(action='DESELECT')
text.select_set(True)
bpy.context.view_layer.objects.active = text
bpy.ops.object.convert(target='MESH')
combine('CafeSign',[board,text])
if bpy.context.object and bpy.context.object.mode != 'OBJECT':\n    bpy.ops.object.mode_set(mode='OBJECT')\nkit.uv.smart_uv_project([o for o in bpy.context.scene.objects if o.type == 'MESH'],66,0.02)
# Warm ambient practical plus a broad daylight key and soft cool fill.
for name, position, power, color, size in [('Key',(0,-0.5,5.2),700,(1,0.86,0.67),4),('Fill',(-3,-2,3.5),350,(0.64,0.79,1),3)]:
    data = bpy.data.lights.new(name,'AREA')
    data.energy = power
    data.color = color
    data.shape = 'DISK'
    data.size = size
    obj = bpy.data.objects.new(name,data)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = position
    aim(obj,(0,0,0.8))
bpy.context.scene.world.use_nodes = True
bpy.context.scene.world.node_tree.nodes['Background'].inputs['Color'].default_value = (0.14,0.18,0.22,1)
bpy.context.scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value = 0.45
bpy.context.scene.view_settings.view_transform = 'AgX'
`;
const coreAssertions = [
  { id:'floor_grounded',kind:'grounded',subject:'Floor',expected:true },
  { id:'chair_table_no_overlap',kind:'no_overlap',subject:'Chair_A',reference:'Table',expected:true },
  { id:'scene_dims',kind:'dimensions',subject:'Floor',expected:[4,4,0.1],tolerance:{value:0.001,unit:'m'} },
];
const furniture = ['Table','Chair_A','Chair_B','Counter','FloorLamp','Planter'];
const supportedBy = {Wall_Back:'Floor',Table:'Floor',Chair_A:'Floor',Chair_B:'Floor',Counter:'Floor',FloorLamp:'Floor',Planter:'Floor',Door:'Floor',Window:'Wall_Back',CafeSign:'Wall_Back',Mug:'Table',Vase:'Table',CoffeeJar:'Counter'};
async function saveProject(name) {
  const path = relative(root, join(runDir,name)).replaceAll('\\','/');
  const data = (await invoke('blender_project',{action:'saveAs',...live,path})).data;
  const file = recordFile(name); assert.equal(data.fileHash,file.sha256); return file;
}
async function main() {
  log(`RUN_DIR ${runDir}`);
  await check('startup',async () => {
    const frame = await viewport.frame({input:[],size:[960,540],editors:[]},signal,workspaceKey);
    writeFileSync(join(runDir,'initial.png'),frame.png || frame);
    const hello = await viewport.command({ id: `hello-${++seq}`, targetId: workspaceKey, generation: 1, op: 'hello', payload: {} }, signal, workspaceKey);
    save('hello.json', hello);
    const status = (await invoke('blender_project',{action:'list'})).data;
    live = status.projects[0].live;
    const caps = await invoke('blender_capabilities',{action:'status'}); save('capabilities.json',caps);
    assert.equal(caps.data.observed.version,'5.3.0');
    await invoke('blender_project',{action:'new',...live,keepDefaultObjects:false});
    return {version:caps.data.observed.version, live};
  });
  await check('minimal-build',async () => { await apply('minimal',minimalCode,[{opId:'camera.ensure',opVersion:1,stepId:'cafe_camera_macro',args:{sceneId:'scn_script',stableId:'cam_cafe',location:[6,-8,6.2],rotation:[0.80995834,0.49393064,0.16464356,0.26998618],lens:48,makeActive:true}}]); const data=await query(); save('minimal-query.json',data); assert.equal(data.items.filter(o=>o.type==='MESH').length,5); return {assets:5}; });
  await check('minimal-verify',async () => { const data=await verify('minimal-verify',coreAssertions); return {status:data.status,assertions:data.assertions}; });
  await check('minimal-full-chain',async () => {
    await invoke('blender_view',{action:'set',...live,changes:{workspace:'modeling',shading:'MATERIAL'}});
    await invoke('blender_view',{action:'focus',...live,targets:['Floor','Wall_Back','Table','Chair_A','FloorLamp'],padding:1.5});
    const image=await capture('minimal-render.png',{source:'render',engine:'EEVEE',samples:16,resolution:{width:640,height:480}});
    const blend=await saveProject('minimal.blend'); return {image,blend};
  });
  if(process.argv.includes('--minimal')) return;
  log('MINIMAL_GREEN expanding linked chair and cafe assets');
  await check('expanded-build',async () => { await apply('expanded',expansionCode); const data=await query(); save('scene-query.json',data); const meshes=data.items.filter(o=>o.type==='MESH'); assert.ok(meshes.length>=10); assert.equal(data.items.filter(o=>o.type==='LIGHT').length,3); return {meshAssets:meshes.length,lights:3,triangles:meshes.reduce((n,o)=>n+(o.triangles||0),0)}; });
  await check('required-verify',async()=> { const data=await verify('required-verify',[...coreAssertions,{id:'mug_table_contact',kind:'contact',subject:'Mug',reference:'Table',expected:true}]); return {status:data.status,assertions:data.assertions}; });
  await check('all-support-and-clearance',async()=> {
    const assertions=[];
    for(const [subject,reference] of Object.entries(supportedBy)) {
      assertions.push({id:`support_${subject}`,kind:'contact',subject,reference,expected:true});
      assertions.push({id:`penetration_${subject}`,kind:'no_overlap',subject,reference,expected:true});
    }
    for(let i=0;i<furniture.length;i++) {
      assertions.push({id:`wall_${furniture[i]}`,kind:'no_overlap',subject:furniture[i],reference:'Wall_Back',expected:true});
      for(let j=i+1;j<furniture.length;j++) assertions.push({id:`pair_${i}_${j}`,kind:'no_overlap',subject:furniture[i],reference:furniture[j],expected:true});
    }
    for(const subject of ['Wall_Back',...furniture,'Door']) assertions.push({id:`grounded_${subject}`,kind:'grounded',subject,expected:true,tolerance:{value:0.101,unit:'m'}});
    assertions.push({id:'mug_zero_gap',kind:'clearance',subject:'Mug',reference:'Table',expected:0,tolerance:{value:0.002,unit:'m'}});
    assertions.push({id:'mug_vase_separate',kind:'no_overlap',subject:'Mug',reference:'Vase',expected:true});
    const results=[];
    for(let offset=0;offset<assertions.length;offset+=24) results.push(await verify(`assembly-verify-${offset/24}`,assertions.slice(offset,offset+24)));
    return {status:'pass',assertionCount:assertions.length,groundedToleranceM:0.101,groundedReason:'Furniture rests on the 0.1m slab; contact/no_overlap independently prove exact support'};
  });
  await check('bbox-and-modularity',async()=> {
    const data=await query(); save('scene-query-final.json',data);
    const meshes=data.items.filter(o=>o.type==='MESH');
    const rows=meshes.map(o=>({name:o.name,bboxWorld:o.bboxWorld,vertices:o.vertices,triangles:o.triangles,passesMinZ:o.bboxWorld.min[2]>=-0.002,support:supportedBy[o.name]||'z=0'}));
    assert.ok(rows.every(o=>o.passesMinZ));
    const report={status:'pass',meshCount:rows.length,minZ:Math.min(...rows.map(o=>o.bboxWorld.min[2])),rows};
    save('bbox-report.json',report);
    await apply('module_readback',`import bpy\na=bpy.data.objects['Chair_A']\nb=bpy.data.objects['Chair_B']\nassert a.data == b.data\nassert a.data.users == 2\nprint({'chairSharedMesh':a.data.name,'users':a.data.users})`);
    return {meshCount:rows.length,minZ:report.minZ,chairSharedMeshUsers:2};
  });
  await check('material-view',async()=> {
    await invoke('blender_view',{action:'set',...live,changes:{workspace:'shading',shading:'MATERIAL'}});
    await invoke('blender_view',{action:'preset',...live,preset:'iso_3_4'});
    await invoke('blender_view',{action:'focus',...live,targets:Object.keys(supportedBy).concat('Floor'),padding:1.5});
    await invoke('blender_view',{action:'set',...live,changes:{distance:10,overlays:{showOverlays:false}}});
    const view=(await invoke('blender_view',{action:'get',...live})).data; save('material-view.json',view);
    return capture('material-view.png',{source:'live',resolution:{width:1280,height:720}});
  });
  await check('inspection-sheet',async()=> {
    await invoke('blender_view',{action:'set',...live,changes:{workspace:'modeling',shading:'MATERIAL',projection:'orthographic',location:[0,0,1.4],distance:7,overlays:{showOverlays:false}}});
    const file=await capture('inspection-sheet.png',{source:'inspection_sheet',layout:'2x2',shading:'MATERIAL',resolution:{width:960,height:540}});
    assert.equal(file.width,1920);assert.equal(file.height,1080);return file;
  });
  await check('perspective-render',()=>capture('cafe-eevee.png',{source:'render',engine:'EEVEE',samples:64,resolution:{width:1280,height:960}}));
  await check('rendered-view',async()=> {
    await invoke('blender_view',{action:'set',...live,changes:{workspace:'shading',shading:'RENDERED',distance:10,overlays:{showOverlays:false}}});
    await capture('rendered-warmup.png',{source:'live',resolution:{width:1280,height:720}});
    await delay(1500,undefined,{signal});
    const view=(await invoke('blender_view',{action:'get',...live})).data; save('rendered-view.json',view);
    return capture('rendered-view.png',{source:'live',resolution:{width:1280,height:720}});
  });
  await check('save-blend',()=>saveProject('corner-cafe.blend'));
  await check('export-glb',async()=> {
    const path=relative(root,join(runDir,'corner-cafe.glb')).replaceAll('\\','/');
    const result=await invoke('blender_project',{action:'export',...live,path,format:'glb',selectedOnly:false,applyModifiers:true,embedTextures:true,timeoutMs:180000});
    const file=recordFile('corner-cafe.glb');assert.equal(result.data.sha256,file.sha256);return file;
  });
  await check('reopen-project',async()=> {
    const before=(await query()).items.filter(o=>o.type==='MESH');
    await invoke('blender_project',{action:'open',...live,path:relative(root,join(runDir,'corner-cafe.blend')).replaceAll('\\','/')});
    const after=(await query()).items.filter(o=>o.type==='MESH');assert.equal(after.length,before.length);
    for(const a of after){const b=before.find(o=>o.name===a.name); assert.ok(b);a.bboxWorld.dimensions.forEach((v,i)=>assert.ok(Math.abs(v-b.bboxWorld.dimensions[i])<1e-5));}
    return {reopenedMeshCount:after.length,bboxDimensionsPreserved:true};
  });
  save('manifest.json',{taskId:'V5-W7-TARGET-2',status:'PASS',files});
}
try { await main(); log(`DONE ${checks.length} checks passed`); }
catch(error){save('fatal.json',{code:error.code,message:error.message,stack:error.stack,details:error.details});log(`FAIL ${error.code||error.name}: ${error.message}`);process.exitCode=1;}
finally {save('report.json',{taskId:'V5-W7-TARGET-2',status:checks.every(c=>c.status==='PASS')?'PASS':'FAIL',runDir,checks,files}); await viewport.dispose();}
