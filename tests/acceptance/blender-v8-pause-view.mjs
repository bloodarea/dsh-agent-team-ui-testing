// Offline V8 M0-03 regression: human panel frames and Agent commands have different principals.
// Run: node tests/acceptance/blender-v8-pause-view.mjs (Python always uses -B).
import test, { after } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { registerHooks } from 'node:module';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const seam = Symbol.for('dsh.acceptance.v8-pause-view');
const runtimeUrl = new URL('../../targets/three-d/runtime.js', import.meta.url).href;
let viewport;
globalThis[seam] = () => viewport;
const hooks = registerHooks({
  load(url, context, nextLoad) {
    if (url !== runtimeUrl) return nextLoad(url, context);
    const source = readFileSync(new URL(url), 'utf8');
    const marker = 'export function createBlenderViewport(options = {}) {';
    assert.equal(source.split(marker).length, 2);
    return { format: 'module', shortCircuit: true,
      source: source.replace(marker, 'function unusedProductionViewport(options = {}) {')
        + '\nexport function createBlenderViewport() { return globalThis[Symbol.for("dsh.acceptance.v8-pause-view")](); }\n' };
  },
});
const { createHarness, createFakeConnectionService, startPluginHttpServer } = await import('./harness.mjs');
after(() => { hooks.deregister(); delete globalThis[seam]; });

// Real Host HTTP authorization/routes, schemas, tools and coordinator; only Blender I/O is doubled.
test('paused human panel frame succeeds while Agent scene/project/view writes have zero effects; resume permits the same write', async t => {
  const generation = 'a'.repeat(32);
  const calls = [];
  const state = { paused: false, objects: [{ name: 'Cube', type: 'MESH', managedBy: 'external' }], distance: 10 };
  const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aT1sAAAAASUVORK5CYII=', 'base64');
  viewport = {
    status: () => ({ connection: { connected: true, runtimeGeneration: generation, hello: { version: '5.3.0' } } }),
    listRunning: () => [],
    async command(request) {
      calls.push(structuredClone(request));
      const { op, payload } = request;
      if (op === 'control.state') { state.paused = payload.paused; return { paused: state.paused }; }
      if (op === 'control.status') return { checkpoints: [] };
      if (op === 'view.get') return { workspace: 'layout', shading: 'SOLID', projection: 'PERSP',
        rotation: [1, 0, 0, 0], location: [0, 0, 0], distance: state.distance,
        humanControlState: state.paused ? 'paused' : 'idle' };
      if (op === 'scene.query') return { objects: structuredClone(state.objects), truncated: false };
      if (op === 'scene.apply') {
        assert.equal(state.paused, false, 'Paused Agent write reached the runtime');
        state.objects.push({ name: 'ResumeOnly', type: 'EMPTY', managedBy: 'dsh-agent' });
        return { results: payload.ops.map(step => ({ stepId: step.stepId, opId: step.opId, status: 'committed', createdObjects: ['ResumeOnly'] })) };
      }
      throw new Error(`Unexpected runtime command ${op}`);
    },
    async frame(request) {
      calls.push({ op: 'human.frame', request: structuredClone(request), paused: state.paused });
      // The separate test below runs the real Python apply_request method for this boundary.
      if (request.input.length) state.distance = 7;
      return { png, generation, content: [0, 0, ...request.size], workspace: 'layout', shading: 'SOLID' };
    },
    async probe() { throw new Error('Offline acceptance must not launch/probe Blender'); },
    async release() {}, async dispose() {},
  };
  const agent = { id: 'pause-panel-session', session: { header: { cwd: process.cwd() } } };
  const workspace = { id: 'pause-panel-workspace', path: process.cwd(), sessionIds: [agent.id] };
  const peer = { id: 'pause-panel-peer' };
  const harness = await createHarness({ connection: createFakeConnectionService({ admit: () => ({ peer }), browserPeer: peer }),
    services: { agents: { get: id => id === agent.id ? agent : undefined } },
    workspaceRegistry: { list: () => [workspace], get: id => id === workspace.id ? workspace : undefined, resolveByPath: () => workspace } });
  const config = await harness.request({ method: 'PUT', path: '/plugins/ui-testing/config', body: { expectedRevision: 0, scope: 'global', patch: {
    view: 'three-d', environment: 'three-d', enabledEnvironments: ['three-d'],
    environments: { 'three-d': { enabled: true, providers: { blender: { enabled: true } } } },
  } } });
  assert.equal(config.statusCode, 200, config.body);
  const server = await startPluginHttpServer(harness);
  t.after(async () => { await server.close(); await harness.dispose(); });
  const exec = { agent, signal: new AbortController().signal };
  const invoke = async (name, args) => {
    const result = await harness.invoke(name, args, exec);
    assert.equal(result.ok, true, JSON.stringify(result));
    return result.value.data;
  };
  const live = (await invoke('blender_project', { action: 'list' })).projects[0].live;
  const query = () => invoke('blender_scene_query', { action: 'query', live, kind: 'scene', includeUnmanaged: true, limit: 100 });
  const panel = async (route, body) => {
    const response = await fetch(`${server.url}/plugins/ui-testing/blender/${route}`, {
      method: 'POST', headers: { 'content-type': 'application/json', 'x-ui-testing-scope-version': '1', 'x-ui-testing-session-id': agent.id }, body: JSON.stringify(body),
    });
    const result = { status: response.status, controlState: response.headers.get('x-dsh-blender-control-state'), bytes: (await response.arrayBuffer()).byteLength };
    assert.equal(result.status, 200, JSON.stringify(result));
    return result;
  };
  const baseline = await query();
  const write = { action: 'apply', ...live, ops: [{ opId: 'object.ensure', stepId: 'resume_only', args: { sceneId: 'scn_pause', stableId: 'obj_resume_only', label: 'ResumeOnly', kind: 'empty' } }] };
  await panel('control', { action: 'pause' });
  const callsBefore = calls.length;
  for (const [name, args] of [
    ['blender_scene_apply', write],
    ['blender_project', { action: 'new', ...live }],
    ['blender_view', { action: 'set', ...live, changes: { distance: 7 } }],
    ['blender_view', { action: 'preset', ...live, preset: 'front' }],
  ]) {
    const denied = await harness.invoke(name, args, exec);
    assert.equal(denied.error?.code, 'CONTROL_PAUSED', JSON.stringify(denied));
    assert.equal(denied.error?.details?.effectState, 'none');
    assert.equal(denied.error?.retryable, false);
  }
  assert.equal(calls.length, callsBefore, 'Paused writes must fail before runtime dispatch');
  assert.deepEqual(await query(), baseline, 'Revision, inventory and complete query snapshot must remain unchanged');
  assert.equal((await invoke('blender_view', { action: 'get', live })).humanControlState, 'paused');
  assert.equal((await invoke('blender_control', { action: 'status', resource: 'scene', live })).paused, true);
  const humanFrame = await panel('frame', { input: [{ kind: 'wheel', x: 0.5, y: 0.5, delta: -1 }], size: [200, 200], generation });
  assert.equal(humanFrame.controlState, 'paused');
  assert.ok(humanFrame.bytes > 0);
  assert.equal(state.paused, true, 'A human frame must never temporarily resume the Agent');
  assert.equal((await invoke('blender_view', { action: 'get', live })).distance, 7);
  assert.deepEqual(await query(), baseline);
  await panel('control', { action: 'resume' });
  const applied = await invoke('blender_scene_apply', write);
  assert.equal(applied.status, 'committed');
  const after = await query();
  assert.equal(after.sceneRevision, baseline.sceneRevision + 1);
  assert.equal(after.items.length, baseline.items.length + 1);
  assert.equal((await invoke('blender_view', { action: 'get', live })).distance, 7);
  console.log('OFFLINE receipt', JSON.stringify({ pausedWrite: { code: 'CONTROL_PAUSED', effectState: 'none', runtimeDispatches: 0 },
    readonly: ['scene.query', 'view.get', 'control.status'], humanFrame, before: { revision: baseline.sceneRevision, objects: baseline.items.length }, after: { revision: after.sceneRevision, objects: after.items.length } }));
});

test('actual Python human apply_request and Agent command gate remain separate during pause', () => {
  // AST extraction omits Blender startup only; the methods under test are production source.
  const python = String.raw`
import ast, copy, json, sys, time
from pathlib import Path
from types import SimpleNamespace as NS
from itertools import groupby
sys.path.insert(0, str(Path('targets/three-d').resolve()))
from agent_runtime_selftest import kernel
ns = kernel()
source = Path('targets/three-d/viewport.py').read_text(encoding='utf-8')
viewport_class = next(n for n in ast.parse(source).body if isinstance(n, ast.ClassDef) and n.name == 'Viewport')
method = next(n for n in viewport_class.body if isinstance(n, ast.FunctionDef) and n.name == 'apply_request')
cls = ast.ClassDef(name='HumanViewport', bases=[], keywords=[], body=[method], decorator_list=[])
module = ast.fix_missing_locations(ast.Module(body=[cls], type_ignores=[]))
human_ns = dict(time=time, groupby=groupby, TIMELINE='timeline')
exec(compile(module, 'viewport.py:apply_request', 'exec'), human_ns)
vp = human_ns['HumanViewport']()
view = NS(view_distance=10)
vp.space = NS(region_3d=view)
vp.workspaces = NS(current='layout')
vp.editor_names = lambda request: []
vp.editors = NS(prepare=lambda names: iter(()), sync=lambda names: False)
vp.find_main_view = lambda: None
seen = []
def dispatch(events):
    for event in events:
        seen.append(event)
        view.view_distance -= 1
vp.pointer = NS(buttons=set(), dispatch=dispatch)
runtime = ns['AgentRuntime'](vp)
vp.agent_runtime = runtime
runtime.paused = True
identity = dict(channel='command', id='paused-agent', targetId='target', generation=1, runtimeGeneration='a'*32)
for op, payload in [('view.set', {'changes': {'distance': 7}}), ('scene.apply', {'ops': []}), ('project.save', {})]:
    try:
        runtime.execute(dict(identity, op=op, payload=payload))
        raise AssertionError('Paused Agent command was admitted: ' + op)
    except ns['CommandError'] as error:
        assert error.code == 'CONTROL_PAUSED'
        assert error.details == {'retryable': False, 'effectState': 'none'}
before_objects = list(ns['bpy'].data.objects)
request = {'input': [{'kind': 'wheel', 'x': 100, 'y': 100, 'delta': -1}], 'generation': 'a'*32}
list(vp.apply_request(request))
assert seen == request['input']
assert view.view_distance == 9
assert runtime.paused is True
assert runtime.last_input_ts > 0
assert list(ns['bpy'].data.objects) == before_objects
assert runtime.execute(dict(identity, op='control.status', payload={}))['checkpoints'] == []
print(json.dumps({'actualMethods': ['Viewport.apply_request', 'AgentRuntime.execute'], 'paused': runtime.paused, 'humanEventsDispatched': len(seen), 'distanceBefore': 10, 'distanceAfter': view.view_distance, 'objectsBefore': len(before_objects), 'objectsAfter': len(ns['bpy'].data.objects), 'agentError': 'CONTROL_PAUSED', 'effectState': 'none'}))
`;
  const result = spawnSync(process.env.PYTHON || 'python', ['-B', '-c', python], {
    cwd: fileURLToPath(new URL('../../', import.meta.url)), encoding: 'utf8', env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1' },
  });
  assert.equal(result.status, 0, result.stderr || result.error?.message);
  const evidence = JSON.parse(result.stdout.trim());
  assert.equal(evidence.humanEventsDispatched, 1);
  console.log('PYTHON receipt', JSON.stringify(evidence));
});
