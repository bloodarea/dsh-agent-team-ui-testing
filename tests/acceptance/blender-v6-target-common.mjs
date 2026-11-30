// Shared real-GUI infrastructure for V6 L3 targets. No mock or background Blender.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { appendFileSync, copyFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';
import { inflateSync } from 'node:zlib';
import { setTimeout as delay } from 'node:timers/promises';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/index.js';
import { encodeRgbaPng, normalizeReferenceImage } from '../../targets/three-d/spec/reference.js';
import { validateToolOutput } from '../../tools/blender/schema.js';
export { assert, encodeRgbaPng, normalizeReferenceImage };
export const root = fileURLToPath(new URL('../../', import.meta.url));
export const digest = bytes => createHash('sha256').update(bytes).digest('hex');
export const py = value => JSON.stringify(value);
export const commonPython = `import bpy
import math
import dsh_blender_kit as kit
from mathutils import Vector

def smooth(obj):
    if obj.type == 'MESH':
        for face in obj.data.polygons:
            face.use_smooth = True
    return obj

def assign(obj, mat):
    obj.data.materials.clear()
    obj.data.materials.append(mat)

def camera_at(location, target, scale=4):
    data = bpy.data.cameras.new('TargetCameraData')
    obj = bpy.data.objects.new('TargetCamera', data)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = location
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z','Y').to_euler()
    data.type = 'ORTHO'
    data.ortho_scale = scale
    bpy.context.scene.camera = obj
    return obj

def area_at(name, location, target, energy=300, size=3):
    data = bpy.data.lights.new(name, 'AREA')
    data.energy = energy
    data.shape = 'DISK'
    data.size = size
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = location
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z','Y').to_euler()
    return obj
`;
const errorInfo = e => ({ code: e?.code ?? e?.name ?? 'ERROR', message: e?.message ?? String(e), details: e?.details, stack: e?.stack });
export function targetHarness(letter, { only, baselineReport } = {}) {
  const baselinePath = baselineReport ? resolve(root, baselineReport) : null;
  const baseline = baselinePath ? JSON.parse(readFileSync(baselinePath, 'utf8')) : null;
  if (baseline) {
    assert.equal(baseline.target, letter);
    assert.ok(only?.length, 'A baseline requires explicit focused stages');
    for (const id of only) assert.ok(baseline.results.some(row => row.id === id), `Missing baseline stage ${id}`);
  }
  const smoke = process.argv.includes('--smoke');
  const runDir = join(root, 'tests/acceptance/runs', `v6-target-${letter}-${new Date().toISOString().replace(/[:.]/g,'-')}-${process.pid}`);
  mkdirSync(runDir, { recursive:true });
  const save = (name,value) => writeFileSync(join(runDir,name),JSON.stringify(value,null,2));
  if (baseline) {
    copyFileSync(baselinePath, join(runDir, 'baseline-report.json'));
    copyFileSync(join(dirname(baselinePath), 'capture-meta-blocker.json'), join(runDir, 'capture-meta-blocker.json'));
  }
  const log = text => { console.log(text); appendFileSync(join(runDir,'output.log'), text+'\n'); };
  const timeoutMs = Number(process.env.BLENDER_V6_TARGET_TIMEOUT_MS || 1800000);
  assert.ok(Number.isFinite(timeoutMs) && timeoutMs > 0);
  const workspaceKey = `v6-target-${letter}-${process.pid}-${Date.now()}`;
  const context = { workspaceKey, workspaceRoot:root, workspaceId:workspaceKey, owner:workspaceKey };
  const storeRequest = { workspaceId:workspaceKey, actor:workspaceKey, grantId:workspaceKey, authorizeStore:()=>true };
  const artifactStore = new ArtifactStore({ rootDir:join(runDir,'artifacts'), authorize:r=>r.authorizeStore?.(r) ?? false });
  const abort = new AbortController();
  const launches = [], results = [], frames = [], exports = [], verifications = [];
  const calls = {}; let live, seq=0, pid, runtimeGeneration, fatal, timer, started=Date.now();
  const viewport = createBlenderViewport({ blenderExecutable:process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe', commandTimeoutMs:300000, workspaceRoot:root,
    spawnProcess(executable,args,options) {
      assert.ok(!args.includes('--background'), 'Visible real Blender GUI required');
      const child=spawn(executable,args,options);
      launches.push({executable,args,pid:child.pid}); save('launches.json',launches);
      child.stdout?.on('data',b=>appendFileSync(join(runDir,'runtime.stdout.log'),b));
      child.stderr?.on('data',b=>appendFileSync(join(runDir,'runtime.stderr.log'),b));
      return child;
    }
  });
  const entry=createBlenderEnvironmentEntry({viewport,artifactStore,resolveContext:async()=>context});
  const tools=new Map(entry.tools.map(t=>[t.name,t]));
  const bound=()=>{ assert.ok(live?.targetId); return {targetId:live.targetId,generation:live.generation}; };
  const rel=path=>relative(root,path).replaceAll('\\','/');
  const report=()=>({taskId:'V6-W4-TARGETS2',continuesTaskId:'V6-W4-TARGETS',target:letter,mode:smoke?'smoke':'full',runDir,results,frames,exports,verifications,launches,fatal:fatal??null,
    gaps:results.filter(row=>row.status!=='PASS').map(row=>({id:row.id,status:row.status,reason:row.reason??row.error?.message??'See verification evidence',evidence:row.evidence??[`verify-${row.id}.json`],assertions:(verifications.find(v=>v.label===row.id)?.assertions??[]).filter(a=>a.status!=='pass').map(a=>({id:a.id,status:a.status,limitation:a.limitation,actual:a.actual}))})),
    telemetry:{elapsedMs:Date.now()-started,toolCalls:calls,verifyAssertions:verifications.flatMap(v=>v.assertions??[]).reduce((a,v)=>(a[v.status]=(a[v.status]??0)+1,a),{}),silhouetteIoU:verifications.flatMap(v=>v.assertions??[]).find(v=>v.kind==='reference_diff')?.actual?.silhouetteIoU??null}});
  const snapshot=()=>{
    const current=report();
    if (!baseline) return current;
    const merged=baseline.results.map(previous=>{
      if (!only.includes(previous.id)) return {...previous,evidenceRunDir:dirname(baselinePath),reused:true};
      const latest=results.find(row=>row.id===previous.id);
      return latest ? {...latest,rawStatus:previous.rawStatus??previous.status,history:[...(previous.history??[]),{...previous,evidenceRunDir:dirname(baselinePath)}]} : {...previous,pendingRerun:true};
    });
    const resolved=id=>only.some(stage=>id===stage||id.startsWith(stage+'-'));
    const gaps=[...(baseline.gaps??[]).filter(gap=>!(gap.target===letter&&resolved(gap.id))),...current.gaps.map(gap=>({...gap,target:letter}))];
    const counts=merged.reduce((out,row)=>(out[row.status]=(out[row.status]??0)+1,out),{});
    return {...current,taskId:'V6-W4-TARGETS3',continuesTaskId:baseline.taskId,mode:'focused',results:merged,gaps,
      inheritedFrames:baseline.frames,inheritedVerifications:baseline.verifications,
      baselineReport:baselinePath,baselineRunDir:dirname(baselinePath),rerunStages:only,
      statusCounts:counts,finalStatus:merged.some(row=>row.status==='FAIL')?'FAIL':merged.every(row=>row.status==='PASS')?'PASS':'INCONCLUSIVE',
      gapScope:'Unified A/B/C evidence gap table; only B capture-meta gaps refreshed by V6-W4-TARGETS3',
      evidenceReview:{taskId:'V6-W4-TARGETS3',reusedExistingRun:true,capturesRewritten:false,historicalEvidence:['baseline-report.json','capture-meta-blocker.json']}};
  };
  const persist=()=>save('report.json',snapshot());
  async function invoke(name,args) {
    abort.signal.throwIfAborted();
    if(pid){const now=viewport.status(workspaceKey);assert.equal(now.pid,pid);assert.equal(now.connection.runtimeGeneration,runtimeGeneration);}
    const id=++seq; calls[name]=(calls[name]??0)+1; const began=Date.now();
    try {
      const value=await tools.get(name).execute(args,{signal:abort.signal});
      save(`tool-${id}.json`,{name,args,elapsedMs:Date.now()-began,value});
      return value;
    } catch(e){save(`tool-${id}.json`,{name,args,error:errorInfo(e)});throw e;}
  }
  async function script(label,code,params={}) {
    save(`script-${label}.json`,{code:commonPython+code,params});
    return invoke('blender_scene_apply',{action:'apply',mode:'apply',...bound(),ops:[{opId:'script.exec',opVersion:1,stepId:`target_${++seq}`,args:{code:commonPython+code,params,allowUnmanaged:true,limits:{timeoutMs:30000,maxTriangles:500000}}}]});
  }
  async function query(kind='full',extra={}) {
    const v=await invoke('blender_scene_query',{action:'query',...bound(),kind,includeUnmanaged:true,limit:1000,...extra});
    assert.equal(v.data.truncated,false,'Target scene must fit complete query');return v.data;
  }
  async function artifact(artifactId,name) {
    const item=await artifactStore.get({...storeRequest,artifactId});
    if(name)writeFileSync(join(runDir,name),item.bytes);
    return item;
  }
  async function capture(source,label,extra={}) {
    const observed=source==='inspection_sheet' ? (await invoke('blender_view',{action:'get',...bound()})).data : null;
    if(source==='inspection_sheet' && (observed.viewAvailable??observed.view?.viewAvailable)!==false){
      const meshes=(await query('mesh')).items;const targets=meshes.map(i=>i.name);
      if(targets.length){
        const span=Math.max(...[0,1,2].map(axis=>Math.max(...meshes.map(i=>i.bboxWorld.max[axis]))-Math.min(...meshes.map(i=>i.bboxWorld.min[axis]))));
        await invoke('blender_view',{action:'focus',...bound(),targets,padding:1.1});
        await invoke('blender_view',{action:'set',...bound(),changes:{projection:'ORTHO',distance:span*1.4}});
      }
    }
    const args={action:'capture',...bound(),source,size:{width:640,height:360},...(source==='render'?{engine:'EEVEE',samples:smoke?8:32,resolution:{width:smoke?480:800,height:smoke?360:600},timeoutMs:300000}:{}),...extra};
    let v=await invoke('blender_capture',args);
    const ajv=validateToolOutput('blender_capture',v);
    save(`${label}-validation.json`,{args,ajv});
    assert.deepEqual(ajv,{valid:true,errors:[]});
    if(v.data?.jobId){
      const id=v.data.jobId;
      for(;;){
        await delay(250,undefined,{signal:abort.signal});
        const state=await invoke('blender_job',{action:'status',jobId:id});
        if(['succeeded','failed','cancelled'].includes(state.data?.state??state.data?.job?.state)){
          v=await invoke('blender_job',{action:'result',jobId:id});break;
        }
      }
    }
    const data=v.data?.result??v.data;assert.ok(data.artifactId,JSON.stringify(v));
    const item=await artifact(data.artifactId,`${label}.png`); const image={widthPx:item.bytes.readUInt32BE(16),heightPx:item.bytes.readUInt32BE(20)};
    let pngValidation;
    if (only) {
      const columns=source==='inspection_sheet' ? (args.layout==='1xN' ? args.views.length : 2) : 1;
      const rows=source==='inspection_sheet' ? (args.layout==='1xN' ? 1 : Math.ceil(args.views.length/2)) : 1;
      const expected={width:args.size.width*columns,height:args.size.height*rows};
      assert.ok(item.bytes.length>32);pngMeanRGB(item.bytes);
      assert.equal(image.widthPx,expected.width);assert.equal(image.heightPx,expected.height);
      assert.equal(data.width,expected.width);assert.equal(data.height,expected.height);
      assert.equal(digest(item.bytes),data.sha256,'Original artifact bytes must match capture receipt');
      pngValidation={valid:true,signature:true,idatInflated:true,expected,actual:{width:image.widthPx,height:image.heightPx},sha256MatchesReceipt:true,rewritten:false};
    }
    const row={label,source,file:join(runDir,`${label}.png`),artifactId:item.artifactId,sha256:digest(item.bytes),bytes:item.bytes.length,width:image.widthPx,height:image.heightPx,receipt:data,ajv,pngValidation};
    frames.push(row);save(`${label}.json`,row);persist();return row;
  }
  async function verify(label,assertions,sourceArgs={source:'live'}) {
    const v=await invoke('blender_verify',{action:'verify',...sourceArgs,...bound(),assertions});
    const data=v.data; verifications.push({label,...data});save(`verify-${label}.json`,data);persist();
    for(const a of data.assertions??[])if(a.actual?.diffArtifactId)await artifact(a.actual.diffArtifactId,`${label}-diff.png`);
    assert.equal(data.status,'pass',`${label}: ${JSON.stringify(data.assertions?.map(({id,status,limitation,actual})=>({id,status,limitation,actual})))}`);
    return data;
  }
  async function check(id,fn) {
    const began=Date.now();
    try {const detail=await fn();results.push({id,status:'PASS',elapsedMs:Date.now()-began,detail});log(`PASS ${id}`);return detail??true;}
    catch(e){const info=errorInfo(e);const last=verifications.at(-1);const unknown=last?.label===id && last.status==='inconclusive';results.push({id,status:unknown?'INCONCLUSIVE':'FAIL',elapsedMs:Date.now()-began,error:info});log(`${unknown?'INCONCLUSIVE':'FAIL'} ${id}: ${info.message}`);return null;}
    finally{persist();}
  }
  function unknown(id,reason,evidence={}){const row={id,status:'INCONCLUSIVE',reason,evidence};results.push(row);save(`${id}.json`,row);log(`INCONCLUSIVE ${id}: ${reason}`);persist();return row;}
  async function project(action,args={}){const v=await invoke('blender_project',{action,...bound(),...args});return v.data?.project??v.data;}
  async function fileReceipt(name,format){const path=join(runDir,name),bytes=readFileSync(path);assert.ok(bytes.length>0);const row={format,path,bytes:bytes.length,sha256:digest(bytes)};exports.push(row);save(`${name}.json`,row);persist();return row;}
  async function saveBlend(){await project('saveAs',{path:rel(join(runDir,'scene.blend'))});return fileReceipt('scene.blend','blend');}
  async function roundtrip(format,names,{animation=false}={}) {
    const original=(await query('full')).items.filter(i=>names.includes(i.name));assert.equal(original.length,names.length);
    await script(`select-${format}`,`for obj in bpy.context.scene.objects:\n    obj.select_set(obj.name in params['names'])\nbpy.context.view_layer.objects.active = bpy.data.objects[params['names'][0]]\n`,{names});
    const name=`asset.${format}`;await project('export',{path:rel(join(runDir,name)),format,selectedOnly:true,applyModifiers:!animation,embedTextures:true});
    const receipt=await fileReceipt(name,format);
    await project('new',{keepDefaultObjects:false});await project('import',{path:rel(join(runDir,name)),format});
    const imported=await query('full');save(`roundtrip-${format}.json`,{original,imported});
    const before=original.filter(i=>i.type==='MESH');
    const helpers=imported.items.filter(i=>i.type==='MESH'&&!before.some(b=>b.name===i.name));
    if(animation && helpers.length)await script('verify-import-helpers',`rigs = [obj for obj in bpy.context.scene.objects if obj.type == 'ARMATURE']\nfor name in params['names']:\n    obj = bpy.data.objects[name]\n    assert any(bone.custom_shape == obj for rig in rigs for bone in rig.pose.bones), 'Unexplained imported mesh '+name\n`,{names:helpers.map(i=>i.name)});
    const after=imported.items.filter(i=>i.type==='MESH'&&(!animation||!helpers.some(b=>b.name===i.name)));
    save(`roundtrip-${format}-classification.json`,{importedObjects:imported.items,sourceMeshNames:before.map(i=>i.name),comparedMeshes:after,displayHelpers:animation?helpers:[],helperRule:'Unexpected MESH must be referenced by a pose bone custom_shape; verified inside the real Blender GUI before exclusion'});
    assert.equal(after.length,before.length,'Mesh object count changed');
    for(const item of before){const other=after.find(i=>i.name===item.name);assert.ok(other,'Missing imported source mesh '+item.name);assert.equal(other.materialSlots.length,item.materialSlots.length,'Material slots '+item.name);for(const side of ['min','max'])for(let i=0;i<3;i++)assert.ok(Math.abs(item.bboxWorld[side][i]-other.bboxWorld[side][i])<0.015,'Per-object bbox '+item.name);}
    const extent=items=>({min:[0,1,2].map(a=>Math.min(...items.map(i=>i.bboxWorld.min[a]))),max:[0,1,2].map(a=>Math.max(...items.map(i=>i.bboxWorld.max[a])))});
    const a=extent(before),b=extent(after);for(const side of ['min','max'])for(let i=0;i<3;i++)assert.ok(Math.abs(a[side][i]-b[side][i])<0.015,`bbox ${JSON.stringify({a,b})}`);
    assert.deepEqual(before.map(i=>i.materialSlots.length).sort(),after.map(i=>i.materialSlots.length).sort(),'Material slot counts changed');
    if(animation){const q=await query('animation',{sampleFrames:[1,30,60]});save('roundtrip-animation.json',q);const rig=q.items.find(i=>i.type==='ARMATURE');assert.ok(rig?.keyframeCount>0 && rig.animationSamples?.length===3,'Imported action/samples missing');}
    await project('open',{path:rel(join(runDir,'scene.blend'))});
    return {receipt,bboxBefore:a,bboxAfter:b,meshCount:after.length};
  }
  async function run(body) {
    try{
      timer=setTimeout(()=>abort.abort(new Error(`Target deadline exceeded (${timeoutMs}ms)`)),timeoutMs);
      const first=await viewport.frame({input:[],size:[960,540],editors:[]},abort.signal,workspaceKey,undefined,root);
      writeFileSync(join(runDir,'startup-gui.png'),first.png??first);
      pid=viewport.status(workspaceKey).pid;runtimeGeneration=viewport.status(workspaceKey).connection.runtimeGeneration;
      assert.ok(pid>0);assert.match(runtimeGeneration,/^[a-f0-9]{32}$/);
      const list=await invoke('blender_project',{action:'list'});live=list.data.projects[0]?.live;bound();
      const caps=await invoke('blender_capabilities',{action:'status',opId:'script.exec'});save('capabilities.json',caps);
      await project('new',{keepDefaultObjects:false});
      await invoke('blender_view',{action:'set',...bound(),changes:{workspace:'modeling',shading:'SOLID',overlays:{showOverlays:false}}});
      log(`Target ${letter.toUpperCase()} real GUI PID ${pid}; runDir ${runDir}`);
      await body(api);
    }catch(e){fatal=errorInfo(e);log(`FATAL ${fatal.message}`);}
    finally{
      clearTimeout(timer);
      await viewport.dispose().catch(e=>{fatal??=errorInfo(e);});
      await entry.dispose().catch(e=>{fatal??=errorInfo(e);});
      const expectedStages={
        a:['reference-calibration','model','silhouette','texture-bake','geometry-material','connections','assembly-support','four-views','render','save-blend','roundtrip-glb','roundtrip-fbx'],
        b:['gn-staging','gn-instance-limit-rollback','external-texture','hdri-lighting','bounded-physics','connections','assembly-support','workspace-degradation','four-views','beauty','save-blend','export-glb','export-fbx'],
        c:['organic-model','external-texture','rig-bind','rest-pose','animation-60-frames','controlled-clothing-physics','local-surface-contact','topology-material-assembly','assembly','pose-1','pose-16','pose-45','pose-60','beauty','save-blend','roundtrip-glb']
      }[letter];
      for(const id of only??expectedStages)if(!results.some(row=>row.id===id))results.push({id,status:'NOT RUN',reason:'Prerequisite failed or target aborted; see prior failure'});
      const exitCode=fatal||results.some(r=>r.status!=='PASS')?1:0;
      save('report.json',{...snapshot(),exitCode,exitCodeScope:only?'focused rerun stages only':'all stages'});log(`Run directory: ${runDir}\nExit code: ${exitCode}`);process.exitCode=exitCode;
    }
  }
  const api={smoke,runDir,save,log,unknown,script,query,capture,verify,check,project,roundtrip,saveBlend,fileReceipt,invoke,bound,rel,artifact,putArtifact:async(bytes,mediaType='image/png')=>artifactStore.put({...storeRequest,bytes,mediaType}),run};
  return api;
}
// Relative encoded RGB mean for two renders from the same engine/profile; ICC chunks remain intact.
export function pngMeanRGB(bytes) {
  assert.equal(bytes.subarray(0,8).toString('hex'),'89504e470d0a1a0a');
  const width=bytes.readUInt32BE(16),height=bytes.readUInt32BE(20),depth=bytes[24],type=bytes[25];
  assert.ok([8,16].includes(depth)&&[2,6].includes(type)&&bytes[28]===0,'Expected noninterlaced RGB(A) PNG');
  const channels=type===6?4:3,bpc=depth/8,bpp=channels*bpc,stride=width*bpp,idat=[];
  for(let p=8;p<bytes.length;){const n=bytes.readUInt32BE(p);if(bytes.toString('ascii',p+4,p+8)==='IDAT')idat.push(bytes.subarray(p+8,p+8+n));p+=n+12;}
  const raw=inflateSync(Buffer.concat(idat)),pixels=Buffer.alloc(height*stride);assert.equal(raw.length,height*(stride+1));
  const paeth=(a,b,c)=>{const p=a+b-c,pa=Math.abs(p-a),pb=Math.abs(p-b),pc=Math.abs(p-c);return pa<=pb&&pa<=pc?a:pb<=pc?b:c;};
  for(let y=0;y<height;y++)for(let x=0;x<stride;x++){
    const filter=raw[y*(stride+1)],i=y*stride+x,a=x>=bpp?pixels[i-bpp]:0,b=y?pixels[i-stride]:0,c=y&&x>=bpp?pixels[i-stride-bpp]:0;
    assert.ok(filter<=4);const predictor=[0,a,b,Math.floor((a+b)/2),paeth(a,b,c)][filter];pixels[i]=(raw[y*(stride+1)+1+x]+predictor)&255;
  }
  let sum=0;for(let i=0;i<pixels.length;i+=bpp)sum+=pixels[i]+pixels[i+bpc]+pixels[i+2*bpc];
  return sum/(width*height*3);
}
export function texturePng(size=64) {
  const p=new Uint8Array(size*size*4);
  for(let y=0;y<size;y++)for(let x=0;x<size;x++){const i=(y*size+x)*4;const stripe=((x>>3)+(y>>3))%2;p.set(stripe?[44,108,123,255]:[186,156,96,255],i);}
  return encodeRgbaPng(size,size,p);
}
