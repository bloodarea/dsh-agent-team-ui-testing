import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const schemaRoot = path.join(root, 'schemas/blender');
const toolRoot = path.join(schemaRoot, 'tools/v1');
const opsRoot = path.join(schemaRoot, 'operations/v1');
const commonId = 'urn:dsh:blender:common:1';
const ref = (name) => ({ $ref: `${commonId}#/$defs/${name}` });
const obj = (properties, required = Object.keys(properties)) => ({
  type: 'object', properties, required, additionalProperties: false
});
const str = (maxLength = 1024) => ({ type: 'string', minLength: 1, maxLength });
const arr = (items, minItems = 0, maxItems = 128) => ({ type: 'array', items, minItems, maxItems });
const enumS = (...values) => ({ enum: values });
const nullable = (schema) => ({ anyOf: [schema, { type: 'null' }] });
const changed = [];
const writeJson = async (filename, schema) => {
  const content = JSON.stringify(schema, null, 2) + String.fromCharCode(10);
  const previous = await fs.readFile(filename, 'utf8').catch(error => {
    if (error.code === 'ENOENT') return null;
    throw error;
  });
  if (previous !== content) {
    await fs.writeFile(filename, content);
    changed.push(path.relative(schemaRoot, filename).split(path.sep).join('/'));
  }
};
const objectName = () => str(1024);
const selectorList = (minItems = 1) => arr(ref('objectSelector'), minItems, 1024);
const positive = { type: 'number', exclusiveMinimum: 0 };
const nonNegative = { type: 'number', minimum: 0 };
const normalizedAnchor = obj({ sourceId:{type:'string',pattern:'^src_[a-z][a-z0-9_]{0,47}$'},
  p1:{type:'array',items:{type:'number',minimum:0,maximum:1},minItems:2,maxItems:2},
  p2:{type:'array',items:{type:'number',minimum:0,maximum:1},minItems:2,maxItems:2},
  lengthMeters:positive,toleranceMeters:positive },['sourceId','p1','p2','lengthMeters']);
const legacyAnchor = obj({sourceId:{type:'string',pattern:'^src_[a-z][a-z0-9_]{0,47}$'},pointsPx:{type:'array',items:ref('vec3'),minItems:2,maxItems:2},distanceM:positive,toleranceM:positive,sourceNoteArtifactId:ref('artifactId')},['sourceId','pointsPx','distanceM','toleranceM','sourceNoteArtifactId']);
const referenceDiffExpected = obj({minIoU:{type:'number',minimum:0,maximum:1},tolerance:nonNegative,
  background:{type:'array',prefixItems:Array.from({length:3},()=>({type:'integer',minimum:0,maximum:255})),items:false,minItems:3,maxItems:3},
  thresholds:arr(nonNegative,1,8)},['minIoU','tolerance']);
const segmentCount = { type: 'integer', minimum: 3, maximum: 256 };
const mutation = {
  targetId: ref('targetId'), generation: ref('generation'),
  expectSceneRevision: ref('revision'), expectViewRevision: ref('revision'), expectControlRevision: ref('revision'),
  leaseId: str(128), grantId: str(256), planId: str(128), idemKey: str(128)
};
const projectTarget = { ...mutation, live: ref('live'), write: ref('write') };
const costProfileSchema = obj({
  callOverhead: enumS('single','batched','polling'),
  latencyClass: { ...enumS('instant','interactive','heavy','async'), description: 'Estimated baseline: instant (<100ms), interactive (0.1-2s), heavy (2-30s), async (>30s). These are routing estimates, not measured guarantees.' },
  contextTokenWeight: enumS('low','medium','high'),
  computeResource: enumS('cpu-light','cpu-heavy','gpu-viewport','gpu-cycles'),
  mutationRisk: enumS('none','reversible-scene','view-only','workspace-disk'),
  recoveryCost: enumS('none','view-restore','auto-undo','manual-file-overwrite')
});
const costProfileVariantSchema = obj({
  when: { ...obj({ source: str(64), engine: enumS('CYCLES','EEVEE'), kind: str(64), filters: enumS('none','ids-or-fields'), mode: enumS('plan','apply'), async: {type:'boolean'} }, []), minProperties: 1,
    description: 'Match all predicates against tool input. filters=none means ids and fields are absent or empty; ids-or-fields means either array is non-empty. Ordered variants use the first match, otherwise use the action default costProfile. An omitted engine or async predicate matches either value.' },
  costProfile: ref('costProfile')
});
const costProfileCatalog = (entry) => ({ type: 'object', propertyNames: {pattern:'^blender_[a-z_]+$'}, additionalProperties: { type:'object', additionalProperties: entry } });
const common = {
  $schema: 'https://json-schema.org/draft/2020-12/schema', $id: commonId,
  title: 'Blender shared closed schema primitives',
  $defs: {
    id: { type: 'string', pattern: '^[a-z][a-z0-9_]{1,95}$' },
    targetId: { type: 'string', pattern: '^target_[a-z][a-z0-9_]{0,47}$' },
    sceneId: { type: 'string', pattern: '^scn_[a-z][a-z0-9_]{0,47}$' },
    objectId: { type: 'string', pattern: '^obj_[a-z][a-z0-9_]{0,47}$' },
    partId: { type: 'string', pattern: '^part_[a-z][a-z0-9_]{0,47}$' },
    materialId: { type: 'string', pattern: '^mat_[a-z][a-z0-9_]{0,47}$' },
    artifactId: { type: 'string', pattern: '^art_[a-z][a-z0-9_]{0,47}$' },
    evidenceId: { type: 'string', pattern: '^ev_[a-z][a-z0-9_]{0,47}$' },
    digest: { type: 'string', pattern: '^[a-f0-9]{64}$' },
    generation: { type: 'integer', minimum: 1, maximum: Number.MAX_SAFE_INTEGER },
    revision: { type: 'integer', minimum: 0, maximum: Number.MAX_SAFE_INTEGER },
    positiveInteger: { type: 'integer', minimum: 1, maximum: Number.MAX_SAFE_INTEGER },
    finiteNumber: { type: 'number' },
    objectSelector: { ...objectName(), description: 'Blender object name or dsh stableId, including externally created objects.' },
    stableId: { type: 'string', pattern: '^(part|obj|mat|lig|cam|mod)_[a-z][a-z0-9_]{0,47}$' },
    target: { oneOf: [obj({stableId:ref('stableId')}),obj({name:ref('objectSelector')}),obj({stableIds:arr(ref('stableId'),1,1024)})] },
    colorLinear: { type:'array',items:{type:'number',minimum:0,maximum:1},minItems:3,maxItems:3 },
    planeSize: { oneOf: [ref('positiveVec3'),{type:'array',items:{type:'number',exclusiveMinimum:0},minItems:2,maxItems:2}] },
    workspace: enumS('layout','modeling','sculpting','uv-editing','texture-paint','shading','animation','rendering','compositing'),
    shading: enumS('WIREFRAME','SOLID','MATERIAL','RENDERED'),
    viewPreset: enumS('front','back','left','right','top','bottom','iso_3_4'),
    projection: enumS('perspective','orthographic','camera','PERSP','ORTHO','CAMERA'),
    overlays: obj({ showWireframes: {type:'boolean'}, showFaceOrientation: {type:'boolean'}, showOverlays: {type:'boolean'}, showAxis: {type:'boolean'}, showStats: {type:'boolean'} }, []),
    costProfile: costProfileSchema,
    costProfileVariant: costProfileVariantSchema,
    humanControlState: enumS('idle','interacting','paused'),
    bboxWorld: obj({ min: ref('vec3'), max: ref('vec3'), center: ref('vec3'), dimensions: ref('vec3') }),
    resolution: obj({ width: {type:'integer',minimum:1,maximum:8192}, height: {type:'integer',minimum:1,maximum:8192} }),
    executionTimeoutMs: { type: 'integer', minimum: 100, maximum: 3600000 },
    assetFormat: enumS('glb','gltf','fbx','obj'),
    axis: enumS('Y-up','Z-up'),
    modifierType: enumS('SUBSURF','BEVEL','MIRROR','SOLIDIFY','ARRAY','BOOLEAN','SHRINKWRAP','WEIGHTED_NORMAL'),
    vec3: { type: 'array', items: { type: 'number' }, minItems: 3, maxItems: 3 },
    positiveVec3: { type: 'array', items: { type: 'number', exclusiveMinimum: 0 }, minItems: 3, maxItems: 3 },
    quatWxyz: { type: 'array', items: { type: 'number' }, minItems: 4, maxItems: 4, unitQuaternion: true },
    live: obj({ targetId: ref('targetId'), generation: ref('generation') }),
    write: obj({
      targetId: ref('targetId'), generation: ref('generation'), expectSceneRevision: ref('revision'),
      leaseId: str(128), expectControlRevision: ref('revision'), idemKey: str(128), grantId: str(256), planId: str(128)
    }, ['targetId','generation']),
    viewWrite: obj({
      targetId: ref('targetId'), generation: ref('generation'), expectViewRevision: ref('revision'),
      leaseId: str(128), expectControlRevision: ref('revision'), idemKey: str(128), grantId: str(256), planId: str(128)
    }, ['targetId','generation']),
    sceneOp: { oneOf: [] },
    envelope: obj({
      ok: { const: true }, data: { type: 'object' },
      evidenceIds: arr(ref('evidenceId'), 0, 128),
      effectState: enumS('none','partial','committed','unknown')
    }, ['ok','data','evidenceIds','effectState']),
    unitBudget: obj({ maxTotalPixels: { type: 'integer', minimum: 1, maximum: 100000000 }, maxOutputBytes: { type: 'integer', minimum: 1, maximum: 536870912 } }),
    timeoutMs: { type: 'integer', minimum: 100, maximum: 30000 }
  }
};
await fs.mkdir(toolRoot, { recursive: true });
await fs.mkdir(opsRoot, { recursive: true });
// Write shared definitions after the operation registry has populated sceneOp.

const actionSchema = (action, props = {}, required = []) => obj({ action: { const: action }, timeoutMs: ref('timeoutMs'), ...props }, ['action', ...required]);
const actionOneOf = (variants) => ({ $schema: 'https://json-schema.org/draft/2020-12/schema', oneOf: variants });
const tools = {};
const defineTool = async (name, group, actions, inputVariants, outputData) => {
  tools[name] = { name, group, actions };
  const inSchema = actionOneOf(inputVariants);
  inSchema.$id = `urn:dsh:blender:tool:${name}:input:v1`;
  inSchema.title = `${name} v1 input`;
  inSchema.$defs = { opStep: ref('sceneOp') };
  const outProps = { tool: { const: name }, action: { enum: actions }, ok: { const: true }, data: outputData, evidenceIds: arr(ref('evidenceId'), 0, 128), effectState: enumS('none','partial','committed','unknown') };
  const outSchema = obj(outProps, ['tool','action','ok','data','evidenceIds','effectState']);
  outSchema.$schema = 'https://json-schema.org/draft/2020-12/schema';
  outSchema.$id = `urn:dsh:blender:tool:${name}:output:v1`;
  outSchema.title = `${name} v1 output`;
  await writeJson(path.join(toolRoot, `${name}.input.schema.json`), inSchema);
  await writeJson(path.join(toolRoot, `${name}.output.schema.json`), outSchema);
};
const anyData = obj({ result: {} }, []);
const d = (props, req = []) => obj(props, req);
const actionData = (props, required = []) => ({ type: 'object', properties: props, required, additionalProperties: false });

await defineTool('blender_tools','discovery',['status','activate'],[
  actionSchema('status'), actionSchema('activate',{ groups: arr(enumS('project','scene','view','reference','verify','jobs'),1,6)},['groups'])
], actionData({ enabledGroups: arr(enumS('project','scene','view','reference','verify','jobs'),0,6), availableTools: arr(str(80),0,32) }));
await defineTool('blender_capabilities','discovery',['status'],[
  actionSchema('status',{ opId: str(80) },[])
], actionData({ catalogVersion: str(64), blenderBaseline: { const: '5.3.0' }, operations: arr({type:'object'},0,64), declaration: {type:'object'}, readiness: {type:'object'}, limits: {type:'object'}, observed: nullable({type:'object'}), costProfile: { ...costProfileCatalog(ref('costProfile')), description:'Optional toolName -> action -> complete six-field default profile, copied from manifest actions.' }, costProfileVariants: { ...costProfileCatalog(arr(ref('costProfileVariant'),1,64)), description:'Optional toolName -> action -> ordered profiles copied from manifest actions. Use the first variant whose when predicates all match input, otherwise action.costProfile. filters=none means ids and fields are absent or empty; filters=ids-or-fields means either array is non-empty. Other predicates match input exactly; omitted predicates impose no constraint. A render without engine uses the conservative Cycles baseline.' } },['catalogVersion','blenderBaseline','operations','declaration','readiness','limits','observed']));
const controlTarget = { ...mutation, live: nullable(ref('live')), resource: enumS('project','view','scene') };
const controlReason = { ...controlTarget, reason: str(2048) };
await defineTool('blender_control','project',['status','pause','resume','checkpoint','rollback','acquire','renew','release'],[
  actionSchema('status',controlTarget),
  { ...actionSchema('pause',controlReason), description:'Pause shared control. 调用后 status 等于 controlState，不再出现 running；controlState 为 paused。' },
  { ...actionSchema('resume',controlReason), description:'Resume shared control. 调用后 status 等于 controlState，不再出现 running；controlState 为实时 idle 或 interacting。' },
  actionSchema('checkpoint',{ ...controlReason, label: str(256) }),
  actionSchema('rollback',{ ...controlReason, checkpointId: str(128) }),
  actionSchema('acquire',{ ...controlTarget, ttlMs: {type:'integer',minimum:1000,maximum:3600000} },['resource']),
  actionSchema('renew',{ ...controlTarget, ttlMs: {type:'integer',minimum:1000,maximum:3600000} },['resource']),
  actionSchema('release',controlTarget,['resource'])
], actionData({ resource: enumS('project','view','scene'), leaseId: str(128), controlRevision: ref('revision'), expiresAt: str(64), owner: str(256), status: { ...enumS('idle','interacting','paused','checkpointed','rolled_back'), description:'status/pause/resume: status equals controlState; pause -> paused; resume -> current idle or interacting. 调用后 status 等于 controlState，不再出现 running。checkpoint -> checkpointed; rollback -> rolled_back. Legacy lease actions also report controlState here; occupancy is exclusively leaseState.' }, controlState: { ...ref('humanControlState'), description:'Current control flow: idle, interacting or paused; independent of lease occupancy.' }, leaseState: enumS('acquired','available'), humanControlState: ref('humanControlState'), paused: {type:'boolean'}, reason: str(2048), checkpointId: str(128), sceneRevision: ref('revision'), checkpoints: arr({type:'object'},0,10), challenge:obj({grantId:str(256),resource:enumS('project','view','scene'),expiresAt:str(64)}) },['status']));
const assetOptions = {
  ...projectTarget, path: str(4096), format: ref('assetFormat'), selectedOnly: {type:'boolean'},
  applyModifiers: {type:'boolean'}, embedTextures: {type:'boolean'}, axis: ref('axis'), overwrite: {type:'boolean'}
};
await defineTool('blender_project','project',['list','status','start','new','open','save','saveAs','reload','close','import','export','loadAsset'],[
  actionSchema('list'), actionSchema('status',projectTarget),
  // `start` brings Blender up. Every other 3D action refuses without a running instance, so this
  // is the one explicit entry point that may run with no live target; it takes no grant because it
  // only launches the configured executable into a temporary profile.
  {...actionSchema('start',{ projectPath:str(4096) }), description:'Start the Blender instance for this workspace (explicit; no other action starts a process).'},
  actionSchema('new',{ ...projectTarget, keepDefaultObjects: {type:'boolean',default:false}, discardGrantId: str(256) }),
  actionSchema('open',{ ...projectTarget, path:str(4096), expectGeneration:nullable(ref('generation')) },['path']),
  actionSchema('save',{ ...projectTarget, expectedFileHash:ref('digest'), overwriteGrantId:str(256), overwrite:{type:'boolean'} }),
  actionSchema('saveAs',{ ...projectTarget, path:str(4096), expectedFileHash:ref('digest'), overwriteGrantId:str(256), overwrite:{type:'boolean'} },['path']),
  actionSchema('reload',{ ...projectTarget, discardGrantId:str(256) }),
  actionSchema('close',{ ...projectTarget, discardGrantId:str(256) }),
  actionSchema('import',assetOptions,['path','format']),
  actionSchema('export',{...assetOptions,async:{type:'boolean'}},['path','format']),
  { ...actionSchema('loadAsset',{...projectTarget,assetKind:enumS('image','hdri'),path:str(4096),colorspace:{...str(128),description:'Blender colorspace name, for example sRGB, Non-Color or Linear Rec.709; runtime checks installed colorspaces.'},name:str(64)},['assetKind','path']), description:'Register an authorized workspace image or HDRI for later datablock-name references; runtime validates paths, file types and size.' }
].map(variant => ({...variant,properties:{...variant.properties,timeoutMs:ref('executionTimeoutMs')}})), actionData({ projects:arr({type:'object'},0,1000),project:{type:'object'},live:ref('live'),sceneRevision:ref('revision'),fileHash:ref('digest'),sha256:ref('digest'),dirty:{type:'boolean'},path:str(4096),checkpointId:str(128),jobId:str(128),bytes:{type:'integer',minimum:0},status:enumS('open','closed','saved','reloaded','new','imported','exported','queued'),objects:arr({type:'object'},0,10000),importedObjects:arr({type:'object'},0,10000),bboxWorld:ref('bboxWorld'),format:ref('assetFormat'),loaded:{type:'boolean'},datablockName:str(1024),width:{type:'integer',minimum:0},height:{type:'integer',minimum:0},channels:{type:'integer',minimum:0},colorspace:str(128),sourceExt:str(32),assetKind:enumS('image','hdri'),started:{type:'boolean',description:'start only: the instance is up.'},generation:ref('generation'),connection:{type:'object',description:'start only: the live connection record for the started instance.'},handshake:{type:'object',description:'start only: present when the post-launch hello handshake did not complete; the instance is up but not yet usable for scene/view reads.'} },[]));
// 贴身服装：只对 `MASK` 隐去被遮挡皮肤后的**未遮挡体表 vs 衣物**校验 `intersectingPairs = 0`
// 单层水密整体壳：校验骨驱动弯折深度穿插 `<= 2.0 mm`
// 自由披风：身体—披风 `intersectingPairs = 0`，且**自身深穿插（> 2.0 mm）为 0**；不把折痕微米级浅表接触当失败
const bvhCriteriaDescription = [
  '贴身服装：只对 `MASK` 隐去被遮挡皮肤后的**未遮挡体表 vs 衣物**校验 `intersectingPairs = 0`',
  '单层水密整体壳：校验骨驱动弯折深度穿插 `<= 2.0 mm`',
  '自由披风：身体—披风 `intersectingPairs = 0`，且**自身深穿插（> 2.0 mm）为 0**；不把折痕微米级浅表接触当失败',
].join('；');
const bvhPairSchema = { ...obj({meshA:ref('objectSelector'),meshB:ref('objectSelector'),frames:arr({type:'integer'},1,250),toleranceMm:nonNegative,useEvaluated:{type:'boolean'},maxIntersectingPairs:{type:'integer',minimum:0,default:0},minSignedDistanceMm:{type:'number',default:0},maxNegativeVertices:{type:'integer',minimum:0,default:0}},['meshA','meshB']),description:bvhCriteriaDescription };
const bvhExpectedSchema = { ...obj({maxIntersectingPairs:{type:'integer',minimum:0,default:0},minSignedDistanceMm:{type:'number',default:0},maxNegativeVertices:{type:'integer',minimum:0,default:0},toleranceMm:nonNegative,frames:arr({type:'integer'},1,250)},[]),description:bvhCriteriaDescription };
const queryItem = {type:'object',properties:{
  animationSamples:arr({type:'object'},0,64),geometryNodes:{type:'array',items:{type:'object'}},physics:{type:'array',items:{type:'object'}},
  materialSlotCount:{type:'integer',minimum:0},emptyMaterialSlotCount:{type:'integer',minimum:0},emptySlotCount:{type:'integer',minimum:0},
  principledPresent:{type:'boolean'},smoothRatio:nullable({type:'number',minimum:0,maximum:1}),smoothRatioMethod:str(128),
  nodeCount:{type:'integer',minimum:0},materialFingerprint:{type:'string',maxLength:64},imageTextures:{type:'array',items:{type:'object'}},materialSlots:{type:'array',items:nullable({type:'object'})},
  geometryNodesTruncated:{type:'boolean'},physicsTruncated:{type:'boolean'},nodesTruncated:{type:'boolean'}
},additionalProperties:true};
await defineTool('blender_scene_query','scene',['query'],[
  actionSchema('query',{live:ref('live'),targetId:ref('targetId'),generation:ref('generation'),kind:enumS('scene','hierarchy','object','mesh','material','modifier','uv','rig','full','nodes','animation','physics'),ids:arr(ref('objectSelector'),0,256),fields:arr(str(128),0,128),limit:{type:'integer',minimum:1,maximum:1000},cursor:str(512),meshSource:enumS('original','evaluated'),includeUnmanaged:{type:'boolean'},evaluated:{type:'boolean'},relations:{type:'boolean'},sampleFrames:{...arr({type:'integer',minimum:0},1,32),description:'帧值会被 clamp 到场景时间轴，实际采样帧见输出 sampleFramesApplied'},bvhPairs:arr(bvhPairSchema,0,32)},['kind'])
], actionData({sceneRevision:ref('revision'),items:arr(queryItem,0,1000),bvhIntersections:{...arr({type:'object'},0,32),description:bvhCriteriaDescription},frameCurrent:nullable({type:'integer'}),frameStart:nullable({type:'integer',minimum:0}),frameEnd:nullable({type:'integer',minimum:0}),fps:nullable({type:'number'}),sampleFramesApplied:arr({type:'integer'},0,64),sampleFramesClamped:{type:'boolean'},relations:obj({noOverlap:{type:'object',additionalProperties:{type:'boolean'}},contact:{type:'object',additionalProperties:{type:'boolean'}},clearance:{type:'object',additionalProperties:{type:'number',minimum:0}},support:{type:'object',additionalProperties:nullable({type:'boolean'})},contains:{type:'object',additionalProperties:{type:'boolean'}},evidence:obj({method:str(128),toleranceM:{type:'number',minimum:0}},[]),limitations:arr({type:'string'},0,128)},[]),nextCursor:nullable(str(512)),truncated:{type:'boolean'}},['sceneRevision','items','truncated']));
await defineTool('blender_scene_apply','scene',['apply'],[
  actionSchema('apply',{...mutation,mode:enumS('plan','apply'),planHash:ref('digest'),approvalGrantId:str(256),ops:arr(ref('sceneOp'),1,100)},['targetId','generation','ops'])
], actionData({planId:str(128),planHash:ref('digest'),sceneRevision:ref('revision'),steps:arr({type:'object'},0,100),jobId:str(128),status:enumS('planned','committed','running'),checkpointId:str(128),createdObjects:selectorList(0),modifiedObjects:selectorList(0),deletedObjects:selectorList(0),totalTriangles:{type:'integer',minimum:0},bboxChanges:arr({type:'object'},0,10000)},[]));
const viewChanges = obj({ workspace:ref('workspace'),shading:ref('shading'),overlays:ref('overlays'),projection:ref('projection'),location:ref('vec3'),rotation:ref('quatWxyz'),distance:positive,lens:positive,cameraId:str(128) },[]);
await defineTool('blender_view','view',['get','set','focus','preset','restore'],[
  actionSchema('get',{live:ref('live'),targetId:ref('targetId'),generation:ref('generation')}),
  actionSchema('set',{...mutation,changes:viewChanges},['targetId','generation','changes']),
  actionSchema('focus',{...mutation,targets:selectorList(),padding:positive},['targetId','generation','targets']),
  actionSchema('preset',{...mutation,preset:ref('viewPreset'),target:{...ref('objectSelector'),description:'Object name or stableId; when omitted, frame the global scene.'}},['targetId','generation','preset']),
  {...actionSchema('restore',{...mutation,view:viewChanges,checkpointId:str(128)},['targetId','generation']),allOf:[{oneOf:[{required:['view']},{required:['checkpointId']}]}]}
], actionData({view:{type:'object'},viewRevision:ref('revision'),changed:{type:'boolean'},workspace:ref('workspace'),shading:ref('shading'),overlays:ref('overlays'),projection:ref('projection'),rotation:ref('quatWxyz'),location:ref('vec3'),distance:positive,humanControlState:ref('humanControlState'),viewAvailable:{type:'boolean'},viewWarning:{type:'string',maxLength:512},warning:{type:'string',maxLength:512}},[]));
const captureView = { label:ref('viewPreset'),cornerColor:str(8),rect:arr({type:'integer',minimum:0},4,4) };
const captureViewMetadata = { oneOf: [
  obj({...captureView,shading:ref('shading')}),
  obj({...captureView,shadingUnavailable:{const:true}})
] };
await defineTool('blender_capture','verify',['capture'],[
  actionSchema('capture',{...mutation,async:{type:'boolean'},source:enumS('live','inspection_sheet','render','agentView','humanView','checkpoint'),editorId:str(128),checkpointId:str(128),cameraId:str(128),size:ref('resolution'),sequence:obj({start:{type:'integer'},end:{type:'integer'},step:{type:'integer',minimum:1}},['start','end','step']),budget:ref('unitBudget'),views:arr(ref('viewPreset'),1,16),shading:ref('shading'),restoreWorkspaceOnCapture:{type:'boolean',description:'When inspection_sheet has no VIEW_3D region, temporarily switch to modeling and restore the original workspace after capture.'},annotate:{type:'boolean'},layout:{...enumS('2x2','1xN'),default:'2x2'},engine:enumS('CYCLES','EEVEE'),samples:{type:'integer',minimum:1,maximum:65536},resolution:ref('resolution'),timeoutMs:ref('executionTimeoutMs')},['targetId','generation','source'])
], actionData({artifactId:ref('artifactId'),sha256:ref('digest'),mediaType:str(128),width:{type:'integer',minimum:1},height:{type:'integer',minimum:1},checkpointId:str(128),frame:{type:'integer'},capturedAt:str(64),workspace:ref('workspace'),shading:ref('shading'),shadingUnavailable:{type:'boolean'},limitations:arr({type:'string'}),source:enumS('live','inspection_sheet','render','agentView','humanView','checkpoint'),layout:enumS('2x2','1xN'),views:arr(captureViewMetadata,1,16),engine:enumS('CYCLES','EEVEE'),samples:{type:'integer',minimum:1},jobId:str(128),status:enumS('complete','running','queued')},[]));
await defineTool('blender_verify','verify',['verify'],[
  actionSchema('verify',{targetId:ref('targetId'),generation:ref('generation'),source:enumS('live','checkpoint','artifact'),checkpointId:str(128),artifactId:ref('artifactId'),sha256:ref('digest'),assertions:arr({ ...obj({id:{type:'string',pattern:'^[a-z][a-z0-9_-]{0,63}$'},kind:enumS('exists','transform','dimension','material','relation','pixel','dimensions','grounded','contact','clearance','no_overlap','topology','rig','animation','assembly','reference_diff','bvh_intersection'),subject:ref('objectSelector'),reference:str(1024),referenceArtifactId:ref('artifactId'),captureArtifactId:ref('artifactId'),mode:enumS('silhouette','color_layout'),expected:{},tolerance:obj({value:{type:'number',minimum:0},unit:enumS('m','cm','mm','rad','deg','px','ratio')},['value','unit'])},['id','kind','subject','expected']),allOf:[{if:{properties:{kind:{const:'topology'}},required:['kind']},then:{properties:{expected:obj({vertices:{type:'integer',minimum:0},edges:{type:'integer',minimum:0},faces:{type:'integer',minimum:0},triangles:{type:'integer',minimum:0},maxTriangles:{type:'number',minimum:0},nonManifoldEdges:{type:'integer',minimum:0},looseParts:{type:'integer',minimum:0},hasNormalsFlipped:{type:'boolean'},uvLayers:arr(str(1024),0,1024),activeUvLayer:nullable(str(1024))},[])}}},{if:{properties:{kind:{const:'reference_diff'}},required:['kind']},then:{required:['referenceArtifactId','captureArtifactId','mode'],properties:{expected:referenceDiffExpected}}},{if:{properties:{kind:{const:'bvh_intersection'}},required:['kind']},then:{required:['reference'],properties:{expected:bvhExpectedSchema}}}]},1,64),grantId:str(256)},['source','assertions'])
], actionData({reportArtifactId:ref('artifactId'),status:enumS('pass','fail','inconclusive'),assertions:arr({type:'object'},1,64),summary:str(2048)},['status','assertions']));
await defineTool('blender_reference_analyze','reference',['analyze'],[
  actionSchema('analyze',{references:arr(obj({sourceId:{type:'string',pattern:'^src_[a-z][a-z0-9_]{0,47}$'},artifactId:ref('artifactId'),sha256:ref('digest'),frameIndex:{type:'integer',minimum:0},gallery:obj({runtimeGeneration:ref('generation'),itemId:ref('positiveInteger')},['runtimeGeneration','itemId'])},['sourceId']),1,8),profile:enumS('basic','spatial','multiview','whitebox_v2'),pipelineVersion:str(128),regions:arr(obj({sourceId:{type:'string',pattern:'^src_[a-z][a-z0-9_]{0,47}$'},regionId:{type:'string',pattern:'^[a-z][a-z0-9_-]{0,63}$'},rectPx:{type:'array',prefixItems:[{type:'integer',minimum:0},{type:'integer',minimum:0},{type:'integer',minimum:1},{type:'integer',minimum:1}],items:false,minItems:4,maxItems:4}},['sourceId','regionId','rectPx']),0,64),anchors:arr({oneOf:[normalizedAnchor,legacyAnchor]},0,32),budget:obj({wallMs:{type:'integer',minimum:1000,maximum:300000},maxOutputBytes:{type:'integer',minimum:1048576,maximum:134217728}},[]),grantId:str(256)},['references'])
], actionData({runId:str(128),profile:enumS('whitebox_v2'),resultArtifactId:ref('artifactId'),sha256:ref('digest'),status:enumS('complete','partial','calibrated-planar','undecidable'),completedStages:arr(str(128),0,128),unresolved:arr({type:'object'},0,256),jobId:str(128),mask:{type:'object'},edges:{type:'object'},bbox:nullable({type:'object'}),aspectRatio:nullable({type:'number'}),centroidPx:nullable({type:'array',items:{type:'number'},minItems:2,maxItems:2}),symmetryScore:{type:'object'},palette:arr({type:'object'},0,5),specularRatio:{type:'number',minimum:0,maximum:1},surfaceSuggestion:{type:'object'},calibration:{type:'object',properties:{status:enumS('calibrated-planar','undecidable'),metersPerPixel:nullable(positive),widthMeters:nullable(positive),heightMeters:nullable(positive),uncertaintyMeters:nullable(nonNegative)},additionalProperties:true},undecidable:arr(str(1024),0,32),elapsedMs:{type:'number',minimum:0}},[]));
await defineTool('blender_spec_revision','reference',['create','get','commit'],[
  actionSchema('create',{scene:{type:'object'},sceneJson:{type:'string',minLength:2,maxLength:16777216},artifactId:ref('artifactId'),grantId:str(256)},[]),
  actionSchema('get',{sceneId:ref('sceneId'),revision:ref('positiveInteger')},['sceneId']),
  actionSchema('commit',{patch:{type:'object'},patchJson:{type:'string',minLength:2,maxLength:16777216},grantId:str(256)},[])
], actionData({sceneId:ref('sceneId'),revision:ref('positiveInteger'),artifactId:ref('artifactId'),sha256:ref('digest'),receiptId:str(128),scene:{type:'object'},patch:{type:'object'}},[]));
await defineTool('blender_spec_apply','scene',['apply'],[
  actionSchema('apply',{mode:enumS('plan','apply'),targetId:ref('targetId'),generation:ref('generation'),expectSceneRevision:ref('revision'),leaseId:str(128),expectControlRevision:ref('revision'),idemKey:{type:'string',minLength:1,maxLength:128},grantId:str(256),scene:{type:'object'},artifactId:ref('artifactId'),planId:str(128),planHash:ref('digest'),approvalGrantId:str(256)},['targetId','generation'])
], actionData({planId:str(128),planHash:ref('digest'),sceneId:ref('sceneId'),specRevision:ref('positiveInteger'),sceneRevision:ref('revision'),steps:arr({type:'object'},0,1000),jobId:str(128),status:enumS('planned','committed','running')},[]));
await defineTool('blender_job','jobs',['status','result','cancel'],[
  actionSchema('status',{jobId:str(128)},['jobId']), actionSchema('result',{jobId:str(128)},['jobId']), actionSchema('cancel',{jobId:str(128),grantId:str(256)},['jobId'])
], actionData({jobId:str(128),state:enumS('queued','running','succeeded','failed','cancelled'),status:enumS('queued','running','complete','failed','cancelled'),progress:{type:'number',minimum:0,maximum:1},result:{type:'object'},error:{type:'object'},effectState:enumS('none','partial','committed','unknown')},['jobId','state']));

const modifierParams = {
  SUBSURF: obj({levels:{type:'integer',minimum:0,maximum:12},renderLevels:{type:'integer',minimum:0,maximum:12}},[]),
  BEVEL: obj({width:nonNegative,segments:{type:'integer',minimum:1,maximum:256},limitMethod:enumS('NONE','ANGLE','WEIGHT','VGROUP')},[]),
  MIRROR: obj({useAxisX:{type:'boolean'},useAxisY:{type:'boolean'},useAxisZ:{type:'boolean'},useClipping:{type:'boolean'}},[]),
  SOLIDIFY: obj({thickness:{type:'number'},offset:{type:'number',minimum:-1,maximum:1}},[]),
  ARRAY: obj({count:{type:'integer',minimum:1,maximum:10000},useRelativeOffset:{type:'boolean'},relativeOffset:ref('vec3')},[]),
  BOOLEAN: obj({operation:enumS('INTERSECT','UNION','DIFFERENCE'),solver:enumS('FAST','EXACT','MANIFOLD'),objectName:ref('objectSelector')},[]),
  SHRINKWRAP: obj({targetName:ref('objectSelector'),wrapMethod:enumS('NEAREST_SURFACEPOINT','PROJECT','NEAREST_VERTEX','TARGET_PROJECT'),offset:{type:'number'}},[]),
  WEIGHTED_NORMAL: obj({keepSharp:{type:'boolean'},weight:{type:'integer',minimum:1,maximum:100}},[])
};
const materialParams = {
  baseColor:nullable(ref('colorLinear')),metallic:{type:'number',minimum:0,maximum:1},roughness:{type:'number',minimum:0,maximum:1},
  ior:positive,transmission:{type:'number',minimum:0,maximum:1},emissionColor:ref('colorLinear'),emissionStrength:nonNegative
};
const materialPresets = ['pbr_metal','pbr_wood','pbr_fabric','pbr_glass','pbr_skin','pbr_painted','pbr_emissive','from_image_texture'];
const strokePoints = {type:'array',items:{type:'array',items:{type:'number',minimum:0,maximum:1},minItems:2,maxItems:2},minItems:1,maxItems:4096,
  description:'Normalized VIEW_3D window-region points [u, v] in 0..1, origin bottom-left. Points are resolved against the current VIEW_3D WINDOW region; no mouse or keyboard events are synthesized.'};
const opArgs = {
  'collection.ensure': obj({sceneId:ref('sceneId')}),
  'object.ensure': obj({sceneId:ref('sceneId'),stableId:{type:'string',pattern:'^(obj|part)_[a-z][a-z0-9_]{0,47}$'},label:str(1024),kind:enumS('empty','mesh')}),
  'object.parent': obj({sceneId:ref('sceneId'),childId:{type:'string',pattern:'^(obj|part)_[a-z][a-z0-9_]{0,47}$'},parentId:nullable({type:'string',pattern:'^(obj|part)_[a-z][a-z0-9_]{0,47}$'})}),
  'object.transform': obj({sceneId:ref('sceneId'),stableId:{type:'string',pattern:'^(obj|part)_[a-z][a-z0-9_]{0,47}$'},translation:ref('vec3'),rotation:ref('quatWxyz'),scale:ref('positiveVec3')}),
  'mesh.primitive': obj({sceneId:ref('sceneId'),stableId:{type:'string',pattern:'^part_[a-z][a-z0-9_]{0,47}$'},shape:{oneOf:[
    obj({kind:{const:'cylinder'},radius:positive,height:positive,segments:segmentCount},['kind','radius','height']),
    obj({kind:{const:'frustum'},bottomRadius:nonNegative,topRadius:nonNegative,height:positive,segments:segmentCount},['kind','bottomRadius','topRadius','height']),
    obj({kind:{const:'box'},size:ref('positiveVec3')},['kind','size']),
    obj({kind:{const:'sphere'},radius:positive,segments:segmentCount,rings:{type:'integer',minimum:3,maximum:256}},['kind','radius']),
    obj({kind:{const:'icosphere'},radius:positive,subdivisions:{type:'integer',minimum:1,maximum:8}},['kind','radius']),
    obj({kind:{const:'cone'},radius1:nonNegative,radius2:nonNegative,depth:positive,segments:segmentCount},['kind','radius1','radius2','depth']),
    obj({kind:{const:'torus'},majorRadius:positive,minorRadius:positive,majorSegments:segmentCount,minorSegments:segmentCount},['kind','majorRadius','minorRadius']),
    obj({kind:{const:'plane'},size:ref('planeSize'),segments:{type:'integer',minimum:1,maximum:256}},['kind','size']),
    obj({kind:{const:'grid'},size:ref('planeSize'),xSegments:{type:'integer',minimum:2,maximum:256},ySegments:{type:'integer',minimum:2,maximum:256}})
  ]}}),
  'object.remove': obj({sceneId:ref('sceneId'),stableId:{type:'string',pattern:'^(obj|part)_[a-z][a-z0-9_]{0,47}$'},expectedManagedHash:ref('digest'),cascadeIds:arr({type:'string',pattern:'^(obj|part)_[a-z][a-z0-9_]{0,47}$'},0,1024)}),
  'material.ensure': obj({sceneId:ref('sceneId'),stableId:{type:'string',pattern:'^mat_[a-z][a-z0-9_]{0,47}$'},label:str(1024),roughness:{type:'number',minimum:0,maximum:1},metallic:{type:'number',minimum:0,maximum:1},opacity:{type:'number',minimum:0,maximum:1},baseColorLinear:{type:'array',items:{type:'number',minimum:0,maximum:1},minItems:3,maxItems:3}},['sceneId','stableId','label']),
  'material.assign': obj({sceneId:ref('sceneId'),targetStableId:{type:'string',pattern:'^part_[a-z][a-z0-9_]{0,47}$'},materialId:{type:'string',pattern:'^mat_[a-z][a-z0-9_]{0,47}$'},slot:{type:'integer',minimum:0,maximum:63}}),
  'script.exec': obj({
    code:{...str(65536),description:'Restricted Python source; validated by the AST sandbox before execution.'},
    params:{type:'object'},allowUnmanaged:{type:'boolean',default:false},targetObjects:selectorList(0),rollbackOnError:{type:'boolean',default:true},
    limits:obj({maxTriangles:{type:'integer',minimum:1,maximum:Number.MAX_SAFE_INTEGER},timeoutMs:ref('executionTimeoutMs')},[])
  },['code']),
  'modifier.ensure': obj({sceneId:ref('sceneId'),target:ref('target'),modifier:{oneOf:Object.entries(modifierParams).map(([type,params]) => obj({name:str(256),type:{const:type},showViewport:{type:'boolean'},showRender:{type:'boolean'},params},['type','params']))},index:{type:'integer',minimum:0,maximum:1023}},['sceneId','target','modifier']),
  'modifier.apply': obj({sceneId:ref('sceneId'),target:ref('target'),modifierName:str(256)}),
  'uv.unwrap': obj({sceneId:ref('sceneId'),target:ref('target'),method:enumS('SMART_PROJECT','CUBE_PROJECT','ANGLE_BASED'),angleLimit:{type:'number',minimum:0,maximum:89},islandMargin:{type:'number',minimum:0,maximum:1},packIslands:{type:'boolean'}},['sceneId','target','method']),
  'material.preset': {oneOf:materialPresets.map(preset => obj({
    sceneId:ref('sceneId'),stableId:ref('materialId'),preset:{const:preset},
    params:obj({...materialParams,...(preset === 'from_image_texture' ? {imageName:{...str(1024),description:'Registered bpy image name, not a filesystem path.'}} : {})},[]),assignTo:ref('target')
  },['sceneId','stableId','preset']))},
  'light.ensure': obj({sceneId:ref('sceneId'),stableId:{type:'string',pattern:'^lig_[a-z][a-z0-9_]{0,47}$'},lightType:enumS('AREA','POINT','SUN','SPOT','HDRI'),location:ref('vec3'),rotation:ref('quatWxyz'),energy:nonNegative,color:ref('colorLinear'),size:positive,sizeY:positive,spotSize:{type:'number',exclusiveMinimum:0,maximum:180},spotBlend:{type:'number',minimum:0,maximum:1},hdriName:{...str(1024),description:'Registered bpy image name for the HDRI environment.'},strength:nonNegative},['sceneId','stableId','lightType']),
  'camera.ensure': obj({sceneId:ref('sceneId'),stableId:{type:'string',pattern:'^cam_[a-z][a-z0-9_]{0,47}$'},location:ref('vec3'),rotation:ref('quatWxyz'),lens:positive,sensorWidth:positive,clipStart:positive,clipEnd:positive,makeActive:{type:'boolean'}},['sceneId','stableId']),
  'sculpt.stroke': obj({sceneId:ref('sceneId'),target:ref('target'),stroke:strokePoints,
    brush:{type:'string',minLength:1,maxLength:32,description:'Sculpt brush type (Brush.sculpt_brush_type), for example SMOOTH, DRAW, INFLATE or GRAB.'},
    size:{type:'number',exclusiveMinimum:0,maximum:1000},strength:{type:'number',minimum:0,maximum:1},
    maskVertexGroup:{type:'string',minLength:1,maxLength:64,description:'Vertex group name. When present, group members stay editable while every other vertex is masked through the .sculpt_mask attribute.'}},
    ['sceneId','target','stroke']),
  'paint.image_stroke': obj({sceneId:ref('sceneId'),target:ref('target'),
    image:{type:'string',minLength:1,maxLength:1024,description:'Registered bpy.data.images name used as the texture paint canvas.'},
    stroke:strokePoints,color:ref('colorLinear'),size:{type:'number',exclusiveMinimum:0,maximum:1000},strength:{type:'number',minimum:0,maximum:1}},
    ['sceneId','target','image','stroke'])
};
const opWrites = [];
const opsManifest = Object.entries(opArgs).map(([opId, schema]) => {
  const file = `${opId}.schema.json`;
  schema.$schema = 'https://json-schema.org/draft/2020-12/schema';
  schema.$id = `urn:dsh:blender:operation:${opId}:v1`;
  schema.title = `${opId} v1 args`;
  schema.description = 'Closed operation arguments; contract unit is the Blender scene unit unless otherwise specified.';
  opWrites.push(writeJson(path.join(opsRoot, file), schema));
  return { opId, opVersion: 1, schemaRef: `operations/v1/${file}`, support: 'supported', executionClass: 'blender-scene-write', sideEffectClass: 'scene-write', timeoutMs: opId === 'script.exec' ? 30000 : 10000 };
});
await Promise.all(opWrites);
// Load the public registry only after new op files exist: schema.js also exposes eager consumer metadata.
const { TOOL_NAMES, OP_IDS } = await import('./schema.js');
const assertRegistry = (expected, generated, label) => {
  if (expected.length !== generated.length || expected.some(name => !generated.includes(name))) {
    throw new Error(`${label} definitions differ from the SSOT registry in schema.js`);
  }
};
assertRegistry(TOOL_NAMES,Object.keys(tools),'Tool');
assertRegistry(OP_IDS,Object.keys(opArgs),'Operation');
common.$defs.sceneOp.oneOf = OP_IDS.map(opId => obj({
  opId:{const:opId},opVersion:{const:1},args:{$ref:`urn:dsh:blender:operation:${opId}:v1`},
  stepId:{type:'string',pattern:'^[a-z][a-z0-9_-]{0,63}$'}
},['opId','args']));
await writeJson(path.join(toolRoot,'common.schema.json'),common);

const errorRows = [
 ['CONTROL_PAUSED','state',false,'Wait for the human to resume shared Blender control before writing or changing the view.'],
 ['AUTHORIZATION_REQUIRED','authorization',false,'Request a human grant for the required scope.'],['GRANT_INVALID','authorization',false,'Obtain a grant bound to the current principal, workspace, target, and plan.'],['GRANT_EXPIRED','authorization',false,'Obtain a fresh grant.'],['GRANT_SCOPE_MISMATCH','authorization',false,'Obtain a grant with the required scope.'],['LEASE_REQUIRED','authorization',false,'Acquire the required resource lease.'],['LEASE_LOST','state',false,'Stop writes, read current state, and create a new plan.'],['BUSY','state',true,'Inspect current job or lease, wait, then retry.'],['REVISION_CONFLICT','state',false,'Read the current revision and rebuild the patch.'],['PLAN_STALE','state',false,'Read current scene/spec state and re-plan.'],['IDEMPOTENCY_CONFLICT','state',false,'Check the prior result and use a new idempotency key for a different request.'],['PROJECT_DIRTY','state',false,'Save, or explicitly authorize discarding the dirty project.'],['PROJECT_CONFLICT','state',false,'Resolve the on-disk hash conflict.'],['SCHEMA_INVALID','input',false,'Correct input using the reported instancePath.'],['SEMANTIC_INVALID','input',false,'Correct related references and semantic violations.'],['UNSUPPORTED_SCHEMA_VERSION','capability',false,'Preserve the payload and use a supported decoder or explicit migration.'],['PATCH_ID_CONFLICT','state',false,'Query the receipt using the original patchId; use a new ID for different content.'],['PATH_OUTSIDE_WORKSPACE','authorization',false,'Choose a path inside the authorized workspace.'],['OUTPUT_LIMIT','resource',false,'Reduce output size, frames, or declared budget.'],['OPERATION_TIMEOUT','state',false,'Reconcile using effectState; do not replay if the effect is unknown.'],['WORKER_LOST','state',false,'Reconcile the operation and effectState before recovery.'],['ASSET_DIGEST_MISMATCH','evidence',false,'Freeze and verify the original asset again.'],['GENERATION_MISMATCH','state',false,'Rebind to the current target generation.'],['DEPENDENCY_MISSING','dependency',false,'Install or configure the declared dependency.'],['CAPABILITY_UNAVAILABLE','capability',false,'Use an available operation or wait for capability support.'],['EVIDENCE_INCOMPLETE','evidence',false,'Capture the missing evidence and verify again.'],['CONFIG_STALE','state',false,'Refresh the config snapshot and retry discovery.']
];
const capabilityByTool = {
  blender_tools: 'three-d.targets', blender_capabilities: 'three-d.targets', blender_control: 'three-d.targets',
  blender_project: 'three-d.project', blender_scene_query: 'three-d.scene.query', blender_scene_apply: 'three-d.scene.apply',
  blender_view: 'three-d.view', blender_capture: 'three-d.capture', blender_verify: 'three-d.verify',
  blender_reference_analyze: 'three-d.reference.basic', blender_spec_revision: 'three-d.spec.write',
  blender_spec_apply: 'three-d.scene.apply', blender_job: 'three-d.jobs'
};
const executionClassFor = (toolName, action) => {
  // Starting the instance launches a configured executable into a temporary profile: it writes no
  // workspace file, so it is not a project-lifecycle write and needs no project grant.
  if (toolName === 'blender_project' && action === 'start') return 'cold-read';
  if (toolName === 'blender_project' && !['list','status'].includes(action)) return 'project-lifecycle';
  if (toolName === 'blender_scene_apply' || toolName === 'blender_spec_apply') return 'blender-scene-write';
  if (toolName === 'blender_control' && action === 'status') return 'blender-main-read';
  if (toolName === 'blender_control' && ['checkpoint','rollback'].includes(action)) return 'blender-scene-write';
  if (toolName === 'blender_control' && ['pause','resume','acquire','renew','release'].includes(action)) return 'job-control';
  if (toolName === 'blender_view' && action !== 'get') return 'blender-view-write';
  if (toolName === 'blender_scene_query' || toolName === 'blender_view' || toolName === 'blender_capture') return 'blender-main-read';
  if (['blender_reference_analyze','blender_spec_revision','blender_verify'].includes(toolName)) return 'offline-worker';
  if (toolName === 'blender_job') return 'job-control';
  return 'cold-read';
};
const scopesFor = (toolName, action) => {
  if (toolName === 'blender_scene_apply' && action === 'apply') return ['scene:write'];
  if (toolName === 'blender_spec_apply' && action === 'plan') return ['spec:read','scene:read'];
  if (toolName === 'blender_spec_apply' && action === 'apply') return ['spec:read','scene:write'];
  if (toolName === 'blender_spec_revision') return [action === 'get' ? 'spec:read' : 'spec:write'];
  if (toolName === 'blender_reference_analyze' || toolName === 'blender_verify' || toolName === 'blender_capture') return ['artifact:write'];
  if (toolName === 'blender_project' && action === 'start') return [];
  if (toolName === 'blender_project' && !['list','status'].includes(action)) return ['project:write'];
  if (toolName === 'blender_job' && action === 'cancel') return ['job:control'];
  return [];
};
const leaseFor = (toolName, action) => {
  if (toolName === 'blender_scene_apply' || toolName === 'blender_spec_apply') return action === 'plan' ? 'scene:read' : 'scene:write';
  if (toolName === 'blender_view' && action !== 'get') return 'view:write';
  if (toolName === 'blender_project' && action === 'start') return null;
  if (toolName === 'blender_project' && !['list','status'].includes(action)) return 'project:write';
  return null;
};
// Cost is independent of capability/execution/side-effect classes. Profiles are
// routing estimates; input-dependent variants carry complete profiles, not patches.
const profile = (overrides = {}) => ({
  callOverhead:'single', latencyClass:'instant', contextTokenWeight:'low',
  computeResource:'cpu-light', mutationRisk:'none', recoveryCost:'none', ...overrides
});
const sceneWriteProfile = () => profile({callOverhead:'batched',latencyClass:'heavy',contextTokenWeight:'medium',computeResource:'cpu-heavy',mutationRisk:'reversible-scene',recoveryCost:'auto-undo'});
const viewportProfile = (overrides = {}) => profile({latencyClass:'interactive',contextTokenWeight:'medium',computeResource:'gpu-viewport',...overrides});
const cyclesProfile = () => profile({latencyClass:'async',contextTokenWeight:'medium',computeResource:'gpu-cycles'});
const costProfileFor = (toolName, action) => {
  switch (toolName) {
    case 'blender_tools':
    case 'blender_capabilities': return profile();
    case 'blender_control':
      if (action === 'rollback') return profile({latencyClass:'heavy',computeResource:'cpu-heavy',mutationRisk:'reversible-scene',recoveryCost:'auto-undo'});
      if (action === 'checkpoint') return profile({latencyClass:'heavy',computeResource:'cpu-heavy',mutationRisk:'workspace-disk'});
      return profile();
    case 'blender_project':
      if (action === 'start') return profile({latencyClass:'heavy',computeResource:'cpu-heavy',mutationRisk:'none',recoveryCost:'none'});
      if (['list','status'].includes(action)) return profile();
      if (['import','loadAsset'].includes(action)) return profile({latencyClass:'heavy',contextTokenWeight:'medium',computeResource:'cpu-heavy',mutationRisk:'reversible-scene',recoveryCost:'auto-undo'});
      return profile({latencyClass:'heavy',computeResource:'cpu-heavy',mutationRisk:'workspace-disk',recoveryCost:'manual-file-overwrite'});
    case 'blender_scene_query': return profile({latencyClass:'interactive',contextTokenWeight:'medium'});
    case 'blender_scene_apply':
    case 'blender_spec_apply': return sceneWriteProfile();
    case 'blender_view': return action === 'get' ? profile({latencyClass:'interactive'}) : viewportProfile({contextTokenWeight:'low',mutationRisk:'view-only',recoveryCost:'view-restore'});
    case 'blender_capture': return viewportProfile();
    case 'blender_verify': return profile({callOverhead:'batched',latencyClass:'heavy',contextTokenWeight:'medium',computeResource:'cpu-heavy'});
    case 'blender_reference_analyze': return profile({callOverhead:'batched',latencyClass:'heavy',contextTokenWeight:'medium',computeResource:'cpu-heavy'});
    case 'blender_spec_revision': return action === 'get' ? profile({contextTokenWeight:'medium'}) : profile({latencyClass:'interactive',contextTokenWeight:'medium',mutationRisk:'workspace-disk'});
    case 'blender_job': return action === 'status' ? profile({callOverhead:'polling'}) : profile({latencyClass:action === 'result' ? 'interactive' : 'instant',contextTokenWeight:action === 'result' ? 'medium' : 'low'});
    default: throw new Error(`Missing costProfile for ${toolName}.${action}`);
  }
};
const variant = (when, costProfile) => ({when,costProfile});
const costProfileVariantsFor = (toolName, action) => {
  if (toolName === 'blender_capture') return [
    variant({source:'live'},viewportProfile()),
    variant({source:'inspection_sheet'},viewportProfile({callOverhead:'batched',mutationRisk:'view-only',recoveryCost:'view-restore'})),
    variant({source:'render',engine:'EEVEE'},viewportProfile()),
    variant({source:'render',engine:'CYCLES'},cyclesProfile()),
    // Omitted render engine defaults conservatively to the Cycles baseline.
    variant({source:'render'},cyclesProfile()),
    variant({source:'agentView'},viewportProfile()),
    variant({source:'humanView'},viewportProfile()),
    variant({source:'checkpoint'},profile({latencyClass:'interactive',contextTokenWeight:'medium'}))
  ];
  if (toolName === 'blender_scene_query') return [
    variant({filters:'ids-or-fields'},profile({latencyClass:'interactive',contextTokenWeight:'low'})),
    variant({kind:'full',filters:'none'},profile({latencyClass:'heavy',contextTokenWeight:'high',computeResource:'cpu-heavy'})),
    ...['scene','hierarchy','object','mesh','material','modifier','uv','rig','nodes','animation','physics'].map(kind => variant({kind,filters:'none'},profile({latencyClass:'interactive',contextTokenWeight:['scene','object'].includes(kind) ? 'low' : 'medium'})))
  ];
  if (['blender_scene_apply','blender_spec_apply'].includes(toolName)) return [
    variant({mode:'plan'},profile({callOverhead:'batched',latencyClass:'interactive',contextTokenWeight:'medium'})),
    variant({mode:'apply'},sceneWriteProfile())
  ];
  if (toolName === 'blender_project' && action === 'export') return [
    variant({async:true},{...costProfileFor(toolName,action),latencyClass:'async'})
  ];
  return [];
};
const costProfileSelection = 'Use the first matching costProfileVariants entry, otherwise action.costProfile. Every when predicate must match input exactly; filters=none means ids and fields are absent or empty, filters=ids-or-fields means either array is non-empty. Omitted predicates impose no constraint; a render without engine uses the conservative Cycles baseline. Latency classes estimate instant (<100ms), interactive (0.1-2s), heavy (2-30s), async (>30s).';
const manifest = {
  $schema: 'https://json-schema.org/draft/2020-12/schema', catalogVersion: '1.0.0', contractVersion: '1', blenderBaseline: '5.3.0',
  schemaDialect: 'https://json-schema.org/draft/2020-12/schema',
  description: costProfileSelection,
  tools: TOOL_NAMES.map(toolName => ({ toolName, group: tools[toolName].group, actions: tools[toolName].actions.map(action => ({
    action, capabilityId: toolName === 'blender_spec_revision' && action === 'get' ? 'three-d.spec.read' : capabilityByTool[toolName],
    executionClass: executionClassFor(toolName, action),
    sideEffectClass: (toolName === 'blender_view' && action !== 'get') || ['apply','new','open','close','save','saveAs','reload','import','export','loadAsset','commit','pause','resume','checkpoint','rollback','acquire','renew','release'].includes(action) ? 'write' : 'read',
    inputSchemaRef: `tools/v1/${toolName}.input.schema.json`, outputSchemaRef: `tools/v1/${toolName}.output.schema.json`,
    grantScopes: scopesFor(toolName, action), leaseResource: leaseFor(toolName, action),
    costProfile: costProfileFor(toolName, action),
    ...(costProfileVariantsFor(toolName, action).length ? {costProfileVariants:costProfileVariantsFor(toolName, action)} : {}),
    timeoutPolicy: { defaultMs: 10000, minMs: 100, maxMs: ['blender_capture','blender_project'].includes(toolName) ? 3600000 : 30000, asyncOverBudget: true }
  })) })),
  operations: OP_IDS.map(opId => opsManifest.find(operation => operation.opId === opId)),
  errorCodes: errorRows.map(([code, category, retryable, recovery]) => ({ code, category, retryable, recovery }))
};
await writeJson(path.join(schemaRoot, 'manifest.v1.json'), manifest);
await writeJson(path.join(schemaRoot, 'errors.v1.json'), { $schema:'https://json-schema.org/draft/2020-12/schema', errorCodes: manifest.errorCodes });

const refRoot = path.join(schemaRoot, 'reference-analysis/v1');
await fs.mkdir(refRoot, { recursive: true });
const writeRef = async (filename, schema) => writeJson(path.join(refRoot, filename), {$schema:'https://json-schema.org/draft/2020-12/schema', ...schema});
await writeRef('request.schema.json', { $id:'urn:dsh:blender:reference-analysis:request:v1', title:'Reference analysis request v1', ...tools.blender_reference_analyze && { allOf:[{ $ref:'urn:dsh:blender:tool:blender_reference_analyze:input:v1#/oneOf/0' }] } });
// Provide self-contained request/result refs under the same SSOT: the public tool input remains authoritative for request validation.
await writeRef('result.schema.json', { $id:'urn:dsh:blender:reference-analysis:result:v1', title:'Reference analysis result v1', type:'object', properties:{runId:str(128),contractVersion:{const:1},profile:enumS('basic','spatial','multiview'),pipelineVersion:str(128),configSha256:ref('digest'),inputs:arr({type:'object'},1,8),products:arr({type:'object'},0,256),stages:arr({type:'object'},0,256),proposals:arr({type:'object'},0,1024),unresolved:arr({type:'object'},0,1024)},required:['runId','contractVersion','profile','pipelineVersion','configSha256','inputs','products','stages','proposals','unresolved'],additionalProperties:false });

// V5 retains the versioned Scene Specification SSOT unchanged; generation must not depend on internal documents.
const sceneSchema = JSON.parse(await fs.readFile(path.join(schemaRoot,'scene-specification/1.0.0.schema.json'),'utf8'));
if (sceneSchema.$id !== 'urn:dsh:blender:scene-specification:1.0.0') throw new Error('Unexpected canonical Scene Specification $id');
console.log(`Generated ${TOOL_NAMES.length} tool contracts, ${OP_IDS.length} ops, manifest, errors, and reference-analysis; retained canonical scene schema; changed=${JSON.stringify(changed.sort())}`);
