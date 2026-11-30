import test from 'node:test';
import assert from 'node:assert/strict';
import {
  TOOL_NAMES, blenderManifest, getSchema, validateSchema,
  validateToolInput, validateToolOutput, toolInputSchemaRef, toolOutputSchemaRef
} from './schema.js';

const fields = {
  callOverhead: ['single', 'batched', 'polling'],
  latencyClass: ['instant', 'interactive', 'heavy', 'async'],
  contextTokenWeight: ['low', 'medium', 'high'],
  computeResource: ['cpu-light', 'cpu-heavy', 'gpu-viewport', 'gpu-cycles'],
  mutationRisk: ['none', 'reversible-scene', 'view-only', 'workspace-disk'],
  recoveryCost: ['none', 'view-restore', 'auto-undo', 'manual-file-overwrite']
};
const live = { targetId: 'target_validation', generation: 1 };
const actionFor = (name, action) => blenderManifest.tools.find(tool => tool.toolName === name).actions.find(entry => entry.action === action);
const profileRef = 'urn:dsh:blender:common:1#/$defs/costProfile';
const variantRef = 'urn:dsh:blender:common:1#/$defs/costProfileVariant';
const profileCatalog = Object.fromEntries(blenderManifest.tools.map(tool => [tool.toolName, Object.fromEntries(tool.actions.map(action => [action.action, action.costProfile]))]));
const variantCatalog = Object.fromEntries(blenderManifest.tools.filter(tool => tool.actions.some(action => action.costProfileVariants)).map(tool => [tool.toolName, Object.fromEntries(tool.actions.filter(action => action.costProfileVariants).map(action => [action.action, action.costProfileVariants]))]));
const check = (result, expected = true) => assert.equal(result.valid, expected, JSON.stringify(result.errors));
const envelope = (tool, action, data) => ({tool, action, ok: true, data, evidenceIds: [], effectState: 'none'});
const outputSamples = [
  ['blender_view','set',{
    workspace:'compositing',viewRevision:2,humanControlState:'idle',viewAvailable:false,
    viewWarning:'workspace has no VIEW_3D region',warning:'workspace has no VIEW_3D region'
  }],
  ['blender_scene_query','query',{
    sceneRevision:3,frameCurrent:1,frameStart:0,frameEnd:120,fps:24,
    sampleFramesApplied:[0,60,120],sampleFramesClamped:true,nextCursor:null,truncated:false,
    items:[{name:'Armature',actionName:'Wave',keyframeCount:3,boneConstraintsCount:0,
      animationSamples:[{frame:0,worldLocation:[0,0,0],rotationWxyz:[1,0,0,0],bones:[],truncated:false},
        {frame:60,worldLocation:[1,0,0],rotationWxyz:[1,0,0,0],bones:[{name:'Hand',worldLocation:[1,0,1],rotationWxyz:[1,0,0,0]}],truncated:false}],
      geometryNodes:[],physics:[],materialSlotCount:1,emptyMaterialSlotCount:0,emptySlotCount:0,
      principledPresent:true,smoothRatio:1,smoothRatioMethod:'face-count',nodeCount:2,
      materialFingerprint:'b'.repeat(64),imageTextures:[],materialSlots:[{name:'Body',principledPresent:true}],
      geometryNodesTruncated:false,physicsTruncated:false,nodesTruncated:false}],
    relations:{noOverlap:{},contact:{},clearance:{},support:{'Hand|Body':null},contains:{'Body|Hand':true},
      evidence:{method:'world-aabb',toleranceM:0.002},limitations:['envelope-only']}
  }],
  ['blender_project','loadAsset',{
    loaded:true,datablockName:'tex_reference',width:32,height:32,channels:4,colorspace:'sRGB',
    sha256:'a'.repeat(64),bytes:4096,sourceExt:'.png',assetKind:'image'
  }]
];
for (const [tool,action,data] of outputSamples) {
  test(`V6 output sample ${tool}: Ajv accepts runtime data`, () => {
    check(validateToolOutput(tool,envelope(tool,action,data)));
  });
  test(`V6 output sample ${tool}: Ajv rejects extra data field`, () => {
    const result = validateToolOutput(tool,envelope(tool,action,{...data,invented:true}));
    check(result,false);
    assert.ok(result.errors.some(error => error.keyword === 'additionalProperties'));
  });
}

test('V6 output field constraints preserve degraded views and bounded animation evidence', () => {
  const [viewTool,viewAction,view] = outputSamples[0];
  for (const patch of [{viewWarning:'x'.repeat(513)},{warning:'x'.repeat(513)},{viewAvailable:'false'},{rotation:[1,null,null,null]}]) {
    check(validateToolOutput(viewTool,envelope(viewTool,viewAction,{...view,...patch})),false);
  }
  const [queryTool,queryAction,query] = outputSamples[1];
  check(validateToolOutput(queryTool,envelope(queryTool,queryAction,{...query,frameCurrent:null,frameStart:null,frameEnd:null,fps:null})));
  for (const patch of [{frameStart:-1},{fps:'24'},{sampleFramesApplied:Array(65).fill(1)},{sampleFramesApplied:[1.5]},{sampleFramesClamped:1},
    {items:[{animationSamples:Array(65).fill({})}]},{items:[{smoothRatio:1.1}]},{items:[{materialFingerprint:'x'.repeat(65)}]}]) {
    check(validateToolOutput(queryTool,envelope(queryTool,queryAction,{...query,...patch})),false);
  }
  const [projectTool,projectAction,project] = outputSamples[2];
  check(validateToolOutput(projectTool,envelope(projectTool,projectAction,{...project,width:0,height:0,channels:0,bytes:0,assetKind:'hdri'})));
  for (const patch of [{width:-1},{height:0.5},{channels:-1},{bytes:-1},{assetKind:'video'},{sha256:'invalid'}]) {
    check(validateToolOutput(projectTool,envelope(projectTool,projectAction,{...project,...patch})),false);
  }
});

for (const [kind,actual] of [
  ['animation',{samples:[{frame:1,worldLocation:[0,0,0]}],frameStart:0,frameEnd:120}],
  ['assembly',{support:{'Hand|Body':null},contains:{'Body|Hand':true},limitations:['envelope-only']}],
  ['reference_diff',{silhouetteIoU:0.9,aspectRatioDelta:0.01,centroidShift:[0.01,0],paletteDistance:2,diffArtifactId:'art_diff'}]
]) test(`V6 verify ${kind}: open assertion actual accepts domain evidence`, () => {
  check(validateToolOutput('blender_verify',envelope('blender_verify','verify',{
    status:'pass',assertions:[{id:'domain_check',kind,status:'pass',actual}]
  })));
});

const capabilitiesData = () => ({catalogVersion: '1.0.0', blenderBaseline: '5.3.0', operations: [], declaration: {}, readiness: {}, limits: {}, observed: null});

// Interpret only the manifest's documented predicates, so tests exercise the
// public data rather than importing the generator's profile construction code.
function selectProfile(name, action, input) {
  const entry = actionFor(name, action);
  const hasFilters = Boolean(input.ids?.length || input.fields?.length);
  return entry.costProfileVariants?.find(({when}) => Object.entries(when).every(([key, value]) =>
    key === 'filters' ? value === (hasFilters ? 'ids-or-fields' : 'none') : input[key] === value
  ))?.costProfile ?? entry.costProfile;
}

test('manifest covers exactly the 13 SSOT tools and every declared action', () => {
  assert.equal(TOOL_NAMES.length, 13);
  assert.deepEqual(blenderManifest.tools.map(tool => tool.toolName), TOOL_NAMES);
  for (const tool of blenderManifest.tools) {
    const input = getSchema(toolInputSchemaRef(tool.toolName));
    const output = getSchema(toolOutputSchemaRef(tool.toolName));
    const actions = tool.actions.map(entry => entry.action);
    assert.deepEqual(actions, input.oneOf.map(entry => entry.properties.action.const));
    assert.deepEqual(actions, output.properties.action.enum);
  }
  assert.match(blenderManifest.description, /first matching/);
  assert.match(blenderManifest.description, /ids-or-fields/);
});

for (const tool of blenderManifest.tools) for (const action of tool.actions) {
  test(`${tool.toolName}.${action.action}: complete default and variant profiles`, () => {
    const profiles = [action.costProfile, ...(action.costProfileVariants ?? []).map(variant => variant.costProfile)];
    for (const profile of profiles) {
      assert.deepEqual(Object.keys(profile).sort(), Object.keys(fields).sort());
      for (const [field, values] of Object.entries(fields)) assert.ok(values.includes(profile[field]), `${field}=${profile[field]}`);
      check(validateSchema(profileRef, profile));
    }
    for (const variant of action.costProfileVariants ?? []) check(validateSchema(variantRef, variant));
  });
}

for (const [field, values] of Object.entries(fields)) {
  test(`Ajv cost profile requires ${field} and rejects unknown enum values`, () => {
    const profile = {...actionFor('blender_tools', 'status').costProfile};
    delete profile[field];
    check(validateSchema(profileRef, profile), false);
    profile[field] = 'invalid-value';
    check(validateSchema(profileRef, profile), false);
    for (const value of values) check(validateSchema(profileRef, {...profile, [field]:value}));
  });
}

test('Ajv rejects extra profile fields and empty or invalid variant predicates', () => {
  const costProfile = actionFor('blender_tools', 'status').costProfile;
  check(validateSchema(profileRef, {...costProfile, invented: true}), false);
  for (const when of [{}, {filters:'all'}, {engine:'WORKBENCH'}, {async:'yes'}, {invented:true}]) {
    check(validateSchema(variantRef, {when,costProfile}), false);
  }
  check(validateSchema(variantRef, {when:{source:'render',engine:'CYCLES'},costProfile}));
});

for (const [input, expected] of [
  [{source:'live'}, {latencyClass:'interactive',computeResource:'gpu-viewport'}],
  [{source:'inspection_sheet'}, {callOverhead:'batched',latencyClass:'interactive',computeResource:'gpu-viewport',recoveryCost:'view-restore'}],
  [{source:'render',engine:'CYCLES'}, {latencyClass:'async',computeResource:'gpu-cycles'}],
  [{source:'render',engine:'EEVEE'}, {latencyClass:'interactive',computeResource:'gpu-viewport'}],
  [{source:'render'}, {latencyClass:'async',computeResource:'gpu-cycles'}],
  [{source:'agentView'}, {latencyClass:'interactive',computeResource:'gpu-viewport'}],
  [{source:'humanView'}, {latencyClass:'interactive',computeResource:'gpu-viewport'}]
]) test(`capture variant ${JSON.stringify(input)}`, () => {
  const actual = selectProfile('blender_capture', 'capture', input);
  for (const [field,value] of Object.entries(expected)) assert.equal(actual[field],value);
});

for (const [input, expected] of [
  [{kind:'full'}, 'high'],
  [{kind:'full',ids:[],fields:[]}, 'high'],
  [{kind:'full',ids:['Cube']}, 'low'],
  [{kind:'full',fields:['name']}, 'low'],
  [{kind:'mesh'}, 'medium'],
  [{kind:'object'}, 'low'],
  [{kind:'nodes'}, 'medium'],
  [{kind:'animation'}, 'medium'],
  [{kind:'physics'}, 'medium']
]) test(`scene query token weight ${JSON.stringify(input)}`, () => {
  assert.equal(selectProfile('blender_scene_query', 'query', input).contextTokenWeight, expected);
});

test('scene apply batches operations, plan has no mutation and async export is distinct', () => {
  assert.equal(actionFor('blender_scene_apply','apply').costProfile.callOverhead,'batched');
  assert.equal(selectProfile('blender_scene_apply','apply',{mode:'plan'}).mutationRisk,'none');
  assert.equal(selectProfile('blender_scene_apply','apply',{mode:'apply'}).recoveryCost,'auto-undo');
  assert.equal(selectProfile('blender_project','export',{async:true}).latencyClass,'async');
  assert.equal(selectProfile('blender_job','status',{}).callOverhead,'polling');
});

test('capabilities accepts complete manifest profiles verbatim and optional omission', () => {
  const data = capabilitiesData();
  check(validateToolOutput('blender_capabilities', envelope('blender_capabilities','status',data)));
  data.costProfile = profileCatalog;
  data.costProfileVariants = variantCatalog;
  check(validateToolOutput('blender_capabilities', envelope('blender_capabilities','status',data)));
  const description = getSchema(toolOutputSchemaRef('blender_capabilities')).properties.data.properties.costProfileVariants.description;
  assert.match(description, /first variant/);
  assert.match(description, /absent or empty/);
});

test('capabilities rejects incomplete or malformed optional profiles', () => {
  const validate = data => validateToolOutput('blender_capabilities',envelope('blender_capabilities','status',{...capabilitiesData(),...data}));
  check(validate({costProfile:{blender_capture:{capture:{latencyClass:'async'}}}}), false);
  check(validate({costProfile:{blender_capture:{capture:{...actionFor('blender_capture','capture').costProfile,computeResource:'gpu-unknown'}}}}), false);
  check(validate({costProfileVariants:{blender_capture:{capture:[{when:{source:'render'}}]}}}), false);
  check(validate({costProfileVariants:{blender_capture:{capture:[]}}}), false);
});

test('control preserves all eight actions and pause/resume describe compatibility semantics', () => {
  const actions = ['status','pause','resume','checkpoint','rollback','acquire','renew','release'];
  assert.deepEqual(actionFor('blender_control','status') && blenderManifest.tools.find(tool => tool.toolName === 'blender_control').actions.map(entry => entry.action), actions);
  const input = getSchema(toolInputSchemaRef('blender_control'));
  for (const action of actions) check(validateToolInput('blender_control',{action,...(['acquire','renew','release'].includes(action) ? {resource:'scene'} : {})}));
  check(validateToolInput('blender_control',{action:'running'}),false);
  for (const action of ['pause','resume']) assert.match(input.oneOf.find(entry => entry.properties.action.const === action).description,/调用后 status 等于 controlState，不再出现 running/);
});

for (const [action,status,controlState] of [
  ['status','idle','idle'], ['status','interacting','interacting'],
  ['pause','paused','paused'], ['resume','idle','idle'], ['resume','interacting','interacting'],
  ['checkpoint','checkpointed','idle'], ['rollback','rolled_back','paused']
]) test(`control output ${action}/${status}`, () => {
  for (const leaseState of ['available','acquired']) check(validateToolOutput('blender_control',envelope('blender_control',action,{status,controlState,leaseState})));
});

test('control rejects obsolete status and invalid control/lease states', () => {
  const validate = data => validateToolOutput('blender_control',envelope('blender_control','status',data));
  for (const status of ['running','available','acquired','unknown']) check(validate({status}),false);
  for (const controlState of ['running','available','checkpointed']) check(validate({status:'idle',controlState}),false);
  for (const leaseState of ['idle','paused','released']) check(validate({status:'idle',leaseState}),false);
  check(validate({controlState:'idle',leaseState:'available'}),false);
});

for (const assetKind of ['image','hdri']) test(`loadAsset ${assetKind} Ajv positive and negative examples`, () => {
  const request = {action:'loadAsset',assetKind,path:'assets/texture.png'};
  check(validateToolInput('blender_project',request));
  check(validateToolInput('blender_project',{...request,...live,colorspace:'Linear Rec.709',name:'tex_reference'}));
  for (const patch of [{assetKind:'video'},{path:''},{name:''},{name:'x'.repeat(65)},{colorspace:1},{invented:true}]) check(validateToolInput('blender_project',{...request,...patch}),false);
  check(validateToolInput('blender_project',{...request,name:'x'.repeat(64),colorspace:'sRGB'}));
  const noPath = {...request}; delete noPath.path;
  const noKind = {...request}; delete noKind.assetKind;
  check(validateToolInput('blender_project',noPath),false);
  check(validateToolInput('blender_project',noKind),false);
  check(validateToolOutput('blender_project',envelope('blender_project','loadAsset',{loaded:true,datablockName:'tex_reference',width:32,height:32,channels:4,colorspace:'sRGB',sha256:'a'.repeat(64)})));
});

for (const kind of ['nodes','animation','physics']) test(`scene query ${kind} accepts generic bounded filters`, () => {
  check(validateToolInput('blender_scene_query',{action:'query',...live,kind,ids:['Cube'],fields:['name'],limit:10}));
  check(validateToolInput('blender_scene_query',{action:'query',kind,ids:[1]}),false);
  check(validateToolInput('blender_scene_query',{action:'query',kind,fields:['']}),false);
});

test('animation sampleFrames input accepts bounded non-negative integer frames', () => {
  const request = {action:'query',kind:'animation',sampleFrames:[0,60,999]};
  check(validateToolInput('blender_scene_query',request));
  check(validateToolInput('blender_scene_query',{...request,sampleFrames:Array(32).fill(0)}));
  for (const sampleFrames of [[],Array(33).fill(0),[-1],[1.5],['1']]) {
    check(validateToolInput('blender_scene_query',{...request,sampleFrames}),false);
  }
  const input = getSchema(toolInputSchemaRef('blender_scene_query'));
  assert.match(input.oneOf[0].properties.sampleFrames.description,/sampleFramesApplied/);
});

test('reference_diff uses assertion source artifacts and closed expected comparison options', () => {
  const assertion = {id:'reference_check',kind:'reference_diff',subject:'Cube',
    referenceArtifactId:'art_reference',captureArtifactId:'art_capture',mode:'silhouette',
    expected:{minIoU:0.8,tolerance:0.05,background:[255,255,255],thresholds:[16,32]}};
  const request = candidate => ({action:'verify',source:'artifact',assertions:[candidate]});
  check(validateToolInput('blender_verify',request(assertion)));
  check(validateToolInput('blender_verify',request({...assertion,expected:{...assertion.expected,referenceArtifactId:'art_reference'}})),false);
  check(validateToolInput('blender_verify',request({...assertion,expected:{...assertion.expected,background:[300,0,0]}})),false);
  check(validateToolInput('blender_verify',request({...assertion,expected:{...assertion.expected,thresholds:[-1]}})),false);
});

test('verify reference_diff requires minIoU and tolerance in minimal expected', () => {
  const assertion = {id:'contract_case',kind:'reference_diff',subject:'Cube',
    referenceArtifactId:'art_reference',captureArtifactId:'art_capture',mode:'silhouette',
    expected:{minIoU:0.8,tolerance:0.05}};
  const request = candidate => ({action:'verify',source:'artifact',assertions:[candidate]});
  check(validateToolInput('blender_verify',request(assertion)));
  for (const field of ['minIoU','tolerance']) {
    const expected = {...assertion.expected}; delete expected[field];
    check(validateToolInput('blender_verify',request({...assertion,expected})),false);
  }
  check(validateToolInput('blender_verify',request({...assertion,expected:{...assertion.expected,futureDomainProperty:1}})),false);
  check(validateToolInput('blender_verify',request({...assertion,kind:'unknown'})),false);
  for (const field of ['id','kind','subject','expected','referenceArtifactId','captureArtifactId','mode']) {
    const incomplete = {...assertion}; delete incomplete[field];
    check(validateToolInput('blender_verify',request(incomplete)),false);
  }
  check(validateToolInput('blender_verify',request({...assertion,invented:true})),false);
});

for (const kind of ['material','animation','assembly']) test(`verify ${kind} accepts future expected data without inventing fields`, () => {
  const assertion = {id:'contract_case',kind,subject:'Cube',expected:{}};
  const request = {action:'verify',source:'live',...live,assertions:[assertion]};
  check(validateToolInput('blender_verify',request));
  check(validateToolInput('blender_verify',{...request,assertions:[{...assertion,expected:{futureDomainProperty:1}}]}));
  check(validateToolInput('blender_verify',{...request,assertions:[{...assertion,kind:'unknown'}]}),false);
  for (const required of ['id','kind','subject','expected']) {
    const incomplete = {...assertion}; delete incomplete[required];
    check(validateToolInput('blender_verify',{...request,assertions:[incomplete]}),false);
  }
  check(validateToolInput('blender_verify',{...request,assertions:[{...assertion,invented:true}]}),false);
});
