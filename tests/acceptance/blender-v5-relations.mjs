import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { spawnSync } from 'node:child_process';
import { createBlenderCoordinator } from '../../targets/three-d/environment.js';
import { createBlenderTools } from '../../targets/three-d/tools.js';
import { validateToolOutput } from '../../tools/blender/schema.js';

const objects = [{ name: 'Box A', stableId: 'part_a' }, { name: 'Box B', stableId: 'part_b' }];
const pair = 'part_a|part_b';
function fixture(relations, items = objects) {
  const calls = []; const artifacts = new Map();
  const context = { workspaceKey: 'workspace:relations', owner: 'session_relations' };
  const viewport = {
    status: () => ({ connection: { connected: true, runtimeGeneration: 'a'.repeat(32), hello: { version: '5.3.0' } } }),
    command: async request => { calls.push(request); return { objects: items, truncated: false, ...(relations ? { relations } : {}) }; },
  };
  const artifactStore = {
    async put({ bytes }) {
      const data = Buffer.from(bytes); const artifactId = `art_relations_${artifacts.size}`;
      artifacts.set(artifactId, data);
      return { artifactId, sha256: createHash('sha256').update(data).digest('hex') };
    },
    async get({ artifactId }) { return { bytes: artifacts.get(artifactId), mediaType: 'application/json' }; },
  };
  const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
  const record = coordinator.record(context);
  const tools = new Map(createBlenderTools({ getViewport: () => viewport, coordinator, artifactStore,
    resolveContext: async () => context }).map(tool => [tool.name, tool]));
  const invoke = async (name, args) => {
    const result = await tools.get(name).execute(args, {});
    assert.deepEqual(validateToolOutput(name, result), { valid: true, errors: [] });
    return result.data;
  };
  const verify = assertions => invoke('blender_verify', { action: 'verify', source: 'live', targetId: record.targetId,
    generation: record.generation, assertions });
  return { calls, artifacts, invoke, verify, record };
}
const assertion = (kind, expected, extra = {}) => ({ id: 'relation', kind, subject: 'Box A', reference: 'Box B', expected, ...extra });

for (const [label, relations, input, status, actual] of [
  ['separated boxes', { noOverlap: { [pair]: true } }, assertion('no_overlap', true), 'pass', true],
  ['intersecting boxes', { noOverlap: { [pair]: false } }, assertion('no_overlap', true), 'fail', false],
  ['touching boxes', { contact: { [pair]: true } }, assertion('contact', true), 'pass', true],
  ['clearance inside interval', { clearance: { [pair]: 0.5 } }, assertion('clearance', [0.4, 0.6]), 'pass', 0.5],
  ['clearance outside interval', { clearance: { [pair]: 0.5 } }, assertion('clearance', [0.6, 0.8]), 'fail', 0.5],
  ['numeric clearance tolerance in cm', { clearance: { [pair]: 0.5 } }, assertion('clearance', 0.51, { tolerance: { value: 2, unit: 'cm' } }), 'pass', 0.5],
  ['missing relation', {}, assertion('no_overlap', true), 'unknown', null],
  ['missing second object', { noOverlap: { [pair]: true } }, assertion('no_overlap', true, { reference: undefined }), 'unknown', null],
  ['reverse stable selectors', { noOverlap: { [pair]: true } }, assertion('no_overlap', true, { subject: 'part_b', reference: 'part_a' }), 'pass', true],
  ['separated boxes do not contact', { contact: { [pair]: false } }, assertion('contact', true), 'fail', false],
  ['touching boxes do not overlap', { noOverlap: { [pair]: true } }, assertion('no_overlap', true), 'pass', true],
  ['contact with unobserved tolerance stays unknown', { contact: { [pair]: true } }, assertion('contact', true, { tolerance: { value: 1, unit: 'cm' } }), 'unknown', true],
  ['contact accepts the observed tolerance in mm', { contact: { [pair]: true } }, assertion('contact', true, { tolerance: { value: 2, unit: 'mm' } }), 'pass', true],
  ['touching clearance is zero', { clearance: { [pair]: 0 } }, assertion('clearance', 0), 'pass', 0],
]) {
  test(label, async () => {
    const f = fixture(relations); const report = await f.verify([input]);
    assert.equal(report.assertions[0].status, status);
    assert.equal(report.assertions[0].actual, actual);
    assert.equal(report.status, status === 'unknown' ? 'inconclusive' : status);
    assert.equal(f.calls[0].payload.relations, true);
    assert.ok(f.calls[0].payload.ids.includes(input.subject));
    if (input.reference) assert.ok(f.calls[0].payload.ids.includes(input.reference));
  });
}

test('unmanaged Unicode names use the runtime pair regardless of language sort order', async () => {
  const a = '\uE000', b = '\u{10000}';
  const f = fixture({ noOverlap: { [`${a}|${b}`]: true } }, [{ name: a }, { name: b }]);
  const report = await f.verify([assertion('no_overlap', true, { subject: b, reference: a })]);
  assert.equal(report.status, 'pass');
});

test('artifact relation verification reads frozen evidence and leaves malformed values unknown', async () => {
  const f = fixture();
  const artifactId = 'art_frozen_scene';
  f.artifacts.set(artifactId, Buffer.from(JSON.stringify({ items: objects, truncated: false,
    relations: { noOverlap: { [pair]: true }, clearance: { [pair]: '0.5' } } })));
  const report = await f.invoke('blender_verify', { action: 'verify', source: 'artifact', artifactId, sha256: 'a'.repeat(64),
    assertions: [assertion('no_overlap', true), assertion('clearance', 0.5, { id: 'gap' })] });
  assert.deepEqual(report.assertions.map(row => row.status), ['pass', 'unknown']);
  assert.equal(report.status, 'inconclusive'); assert.equal(f.calls.length, 0);
});

test('malformed live relation evidence is rejected by the output contract', async () => {
  const f = fixture({ clearance: { [pair]: '0.5' } });
  await assert.rejects(f.verify([assertion('clearance', 0.5)]), { code: 'EVIDENCE_INCOMPLETE' });
});

test('scene query relations are explicit and preserved; ordinary verification does not request them', async () => {
  const relations = { noOverlap: { [pair]: true }, contact: { [pair]: false }, clearance: { [pair]: 0.5 } };
  const f = fixture(relations);
  const query = await f.invoke('blender_scene_query', { action: 'query', targetId: f.record.targetId,
    generation: f.record.generation, kind: 'full', relations: true });
  assert.deepEqual(query.relations, relations);
  await f.verify([{ id: 'exists', kind: 'exists', subject: 'Box A', expected: true }]);
  assert.equal(f.calls.at(-1).payload.relations, undefined);
});

test('kernel computes relations from serialized world AABBs and gates the batch work', async () => {
  // Extract the production functions without importing bpy or starting Blender.
  const source = await readFile(new URL('../../targets/three-d/agent_runtime.py', import.meta.url), 'utf8');
  const python = String.raw`import ast, json, math, sys, types
source = sys.stdin.read()
tree = ast.parse(source)
names = {'_query', '_relations', '_support_mesh_raycast'}
selected = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
assert len(selected) == 3, 'Production relation batch helper is missing'
ns = {'math': math}
exec(compile(ast.Module(body=selected, type_ignores=[]), '<runtime-relations>', 'exec'), ns)
def box(name, low, high):
    return {'name': name, 'bboxWorld': {'min': low, 'max': high, 'center': [(a+b)/2 for a,b in zip(low,high)], 'dimensions': [b-a for a,b in zip(low,high)]}}
a = box('a', [0,0,0], [1,1,1])
def relation(low, high):
    return ns['_relations']([a, box('b', low, high)])
r = relation([1.5,0,0], [2.5,1,1])
assert r['evidence']['method'] == 'world-aabb+evaluated-mesh-bvh-raycast@0.005m'
assert r['noOverlap']['a|b'] is True and r['contact']['a|b'] is False
assert r['clearance']['a|b'] == 0.5
r = relation([0.5,0,0], [1.5,1,1])
assert r['noOverlap']['a|b'] is False and r['contact']['a|b'] is False
r = relation([1,0,0], [2,1,1])
assert r['noOverlap']['a|b'] is True and r['contact']['a|b'] is True
assert r['clearance']['a|b'] == 0
assert relation([1.001,0,0], [2.001,1,1])['contact']['a|b'] is True
assert relation([1,5,0], [2,6,1])['contact']['a|b'] is False
assert math.isclose(relation([2,2,0], [3,3,1])['clearance']['a|b'], math.sqrt(2))
r = ns['_relations']([a, {'name':'missing'}])
assert all(not r[name] for name in ('noOverlap', 'contact', 'clearance', 'support', 'contains'))
assert 'insufficient-bounds-evidence' in r['limitations']
class Obj(dict):
    def __init__(self, name):
        self.name = name
        self.type = 'MESH'
scene = types.SimpleNamespace(objects=[Obj('a'), Obj('b')])
ns.update({'bpy':types.SimpleNamespace(context=types.SimpleNamespace(scene=scene, view_layer=types.SimpleNamespace(update=lambda:None))), '_exact':lambda *args:None, '_fail':lambda text: (_ for _ in ()).throw(ValueError(text)), '_object_info':lambda obj,evaluated: a if obj.name=='a' else box('b',[1,0,0],[2,1,1])})
assert 'relations' not in ns['_query']({})
assert 'relations' not in ns['_query']({'relations':True,'kind':'mesh'})
assert ns['_query']({'relations':True,'kind':'full'})['relations']['contact']['a|b'] is True
try: ns['_query']({'relations':'yes'})
except ValueError: pass
else: raise AssertionError('relations must be boolean')
print(json.dumps({'status':'PASS','separated':0.5,'touching':True,'checks':15}))
`;
  const result = spawnSync(process.env.PYTHON || 'python', ['-c', python], { input: source, encoding: 'utf8' });
  assert.equal(result.status, 0, result.stderr || result.error?.message);
  assert.equal(JSON.parse(result.stdout).status, 'PASS');
});

// Optional GUI proof: node tests/acceptance/blender-v5-relations.mjs --live
// The default fixture run never imports the launcher or starts Blender.
if (process.argv.includes('--live')) test('real Blender GUI returns AABB relations consumed by verify', { timeout: 180000 }, async () => {
  const { mkdir, writeFile } = await import('node:fs/promises');
  const { fileURLToPath } = await import('node:url');
  const { join } = await import('node:path');
  const { createBlenderViewport } = await import('../../targets/three-d/runtime.js');
  const { createBlenderEnvironmentEntry } = await import('../../targets/three-d/environment.js');
  const { ArtifactStore } = await import('../../targets/three-d/spec/index.js');
  const root = fileURLToPath(new URL('../../', import.meta.url));
  const runDir = join(root, 'tests/acceptance/runs', `blender-v5-relations-${Date.now()}`);
  await mkdir(runDir, { recursive: true });
  const workspaceKey = `relations-live-${process.pid}`;
  const viewport = createBlenderViewport({ blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe', commandTimeoutMs: 60000 });
  const context = { workspaceKey, workspaceRoot: root, owner: `relations-${process.pid}` };
  const artifactStore = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: request => request.authorizeStore?.(request) ?? false });
  const entry = createBlenderEnvironmentEntry({ viewport, artifactStore, resolveContext: async () => context });
  const tools = new Map(entry.tools.map(tool => [tool.name, tool]));
  const signal = AbortSignal.timeout(150000);
  const invoke = async (name, args) => {
    const result = await tools.get(name).execute(args, { signal });
    assert.deepEqual(validateToolOutput(name, result), { valid: true, errors: [] });
    return result.data;
  };
  try {
    const probe = await viewport.probe(); assert.equal(probe.version, '5.3.0');
    const frame = await viewport.frame({ input: [], size: [640, 360], editors: [] }, signal, workspaceKey);
    await writeFile(join(runDir, 'gui.png'), frame.png || frame);
    const listed = await invoke('blender_project', { action: 'list' });
    const live = listed.projects[0].live;
    await invoke('blender_scene_apply', { action: 'apply', mode: 'apply', targetId: live.targetId, generation: live.generation,
      ops: [{ opId: 'script.exec', opVersion: 1, stepId: 'relations_seed', args: { code: [
        'kit.geo.make_box(size=(1,1,1), name="Relation A", location=(0,0,0))',
        'kit.geo.make_box(size=(1,1,1), name="Relation B", location=(1,0,0))',
        'kit.geo.make_box(size=(1,1,1), name="Relation C", location=(1.5,0,0))',
      ].join('\n') } }] });
    const observation = await invoke('blender_scene_query', { action: 'query', ...live, kind: 'full',
      ids: ['Relation A', 'Relation B', 'Relation C'], relations: true });
    const key = (a, b) => [a, b].map(name => {
      const item = observation.items.find(item => item.name === name); assert.ok(item, name);
      return item.stableId || item.name;
    }).sort().join('|');
    const touching = key('Relation A', 'Relation B'), separated = key('Relation A', 'Relation C'), intersecting = key('Relation B', 'Relation C');
    assert.equal(observation.relations.contact[touching], true);
    assert.equal(observation.relations.noOverlap[touching], true);
    assert.equal(observation.relations.clearance[touching], 0);
    assert.equal(observation.relations.noOverlap[separated], true);
    assert.equal(observation.relations.contact[separated], false);
    assert.equal(observation.relations.clearance[separated], 0.5);
    assert.equal(observation.relations.noOverlap[intersecting], false);
    const report = await invoke('blender_verify', { action: 'verify', source: 'live', ...live, assertions: [
      { id: 'touch', kind: 'contact', subject: 'Relation A', reference: 'Relation B', expected: true },
      { id: 'touch_clearance', kind: 'clearance', subject: 'Relation A', reference: 'Relation B', expected: 0 },
      { id: 'touch_no_overlap', kind: 'no_overlap', subject: 'Relation A', reference: 'Relation B', expected: true },
      { id: 'separate', kind: 'no_overlap', subject: 'Relation A', reference: 'Relation C', expected: true },
      { id: 'separate_no_contact', kind: 'contact', subject: 'Relation A', reference: 'Relation C', expected: false },
      { id: 'gap', kind: 'clearance', subject: 'Relation A', reference: 'Relation C', expected: [0.4, 0.6] },
      { id: 'intersect', kind: 'no_overlap', subject: 'Relation B', reference: 'Relation C', expected: false },
    ] });
    const evidence = { probe, runtime: viewport.status(workspaceKey), observation, report };
    await writeFile(join(runDir, 'report.json'), JSON.stringify(evidence, null, 2));
    assert.equal(report.status, 'pass'); assert.equal(report.assertions.length, 7);
    assert.ok(report.assertions.every(row => row.status === 'pass'));
    console.log(JSON.stringify({ runDir, relations: observation.relations, assertions: report.assertions }));
  } catch (error) {
    await writeFile(join(runDir, 'error.json'), JSON.stringify({ code: error.code, message: error.message, stack: error.stack }, null, 2));
    throw error;
  } finally { await viewport.dispose(); }
});
