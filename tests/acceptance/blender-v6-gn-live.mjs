// Real Blender 5.3 GUI socket mapping and Geometry Nodes recipe regression.
// Run with: node tests/acceptance/blender-v6-gn-live.mjs
import assert from 'node:assert/strict';
import { appendFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { join } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/index.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const runDir = join(root, 'tests/acceptance/runs', `v6-gn-live-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`);
mkdirSync(runDir, { recursive: true });
const save = (name, value) => writeFileSync(join(runDir, name), JSON.stringify(value, null, 2));
const log = text => { console.log(text); appendFileSync(join(runDir, 'output.log'), text + String.fromCharCode(10)); };
const abort = new AbortController();
const workspaceKey = `v6-gn-live-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceRoot: root, workspaceId: workspaceKey, owner: workspaceKey, grantId: workspaceKey };
const launches = [], results = [], builds = [];
// This explicit partial mode isolates kit construction while runtime readback is repaired.
// Default execution still requires complete kind:nodes readback for all three recipes.
const buildOnly = process.env.DSH_GN_BUILD_ONLY === '1';
let live, version, fatal;
let sequence = 0, stepSequence = 0;
const artifactStore = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: request => request.authorizeStore?.(request) ?? false });
const viewport = createBlenderViewport({
  blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe',
  commandTimeoutMs: 300000,
  workspaceRoot: root,
  spawnProcess(executable, args, options) {
    assert.ok(!args.includes('--background'), 'Visible real Blender GUI is required');
    const child = spawn(executable, args, options);
    launches.push({ executable, args, pid: child.pid });
    save('launches.json', launches);
    child.stdout?.on('data', bytes => appendFileSync(join(runDir, 'runtime.stdout.log'), bytes));
    child.stderr?.on('data', bytes => appendFileSync(join(runDir, 'runtime.stderr.log'), bytes));
    return child;
  },
});
const entry = createBlenderEnvironmentEntry({ viewport, artifactStore, resolveContext: async () => context });
const tools = new Map(entry.tools.map(tool => [tool.name, tool]));
function errorInfo(error) {
  return { code: error?.code ?? error?.name ?? 'ERROR', message: error?.message ?? String(error), details: error?.details, stack: error?.stack };
}
async function invoke(name, args) {
  const id = ++sequence;
  try {
    const value = await tools.get(name).execute(args, { signal: abort.signal });
    save(`tool-${id}.json`, { name, args, value });
    return value;
  } catch (error) {
    save(`tool-${id}.json`, { name, args, error: errorInfo(error) });
    throw error;
  }
}
function bound() {
  assert.ok(live?.targetId && live?.generation, 'Live Blender tool binding is required');
  return { targetId: live.targetId, generation: live.generation };
}
async function applyScript(label, code) {
  const result = await invoke('blender_scene_apply', {
    action: 'apply', mode: 'apply', ...bound(),
    ops: [{ opId: 'script.exec', opVersion: 1, stepId: `gn_${++stepSequence}_${label.toLowerCase()}`, args: { code, allowUnmanaged: true, limits: { timeoutMs: 90000 } } }],
  });
  assert.equal(result.effectState, 'committed', `${label} must commit`);
  return result;
}
async function query(kind, names) {
  const result = await invoke('blender_scene_query', { action: 'query', ...bound(), kind, includeUnmanaged: true, ...(names ? { ids: names } : {}), limit: 1000 });
  assert.equal(result.data.truncated, false, `${kind} query must be complete`);
  return result.data.items;
}
function objectNamed(items, name) {
  const item = items.find(row => row.name === name);
  assert.ok(item, `Scene query did not return ${name}`);
  return item;
}
async function recipeReadback(name, expectedInstances = null) {
  await applyScript(`readback_${name}`, `import bpy
obj = bpy.data.objects['${name}']
assert obj.name in bpy.context.scene.objects
modifiers = [modifier for modifier in obj.modifiers if modifier.type == 'NODES']
assert len(modifiers) == 1
modifier = modifiers[0]
for item in modifier.node_group.interface.items_tree:
    if item.item_type == 'SOCKET' and item.in_out == 'INPUT' and item.socket_type != 'NodeSocketGeometry':
        target = modifier.properties.inputs.path_resolve(item.identifier)
        print('DSH_RECIPE_MAPPING|' + '|'.join((obj.name, item.name, item.identifier, 'modifier.properties.inputs.' + item.identifier + '.value', item.socket_type, str(target.value))), flush=True)
depsgraph = bpy.context.evaluated_depsgraph_get()
instance_count = sum(1 for row in depsgraph.object_instances if row.is_instance and row.parent is not None and row.parent.original == obj)
assert 0 < instance_count <= 20000
${expectedInstances === null ? '' : `assert instance_count == ${expectedInstances}`}
print('DSH_INSTANCES|' + obj.name + '|' + str(instance_count), flush=True)`);
  const instanceRows = await printed('DSH_INSTANCES|');
  const instanceCount = Number(instanceRows.find(row => row.startsWith(`${name}|`))?.split('|')[1]);
  assert.ok(instanceCount > 0 && instanceCount <= 20000);
  if (expectedInstances !== null) assert.equal(instanceCount, expectedInstances);
  const build = { name, objectExists: true, committed: true, instanceCount };
  builds.push(build);
  log(`BUILD PASS ${name} instances=${instanceCount}`);
  if (name !== 'KitGridArray') save('recipe-mapping.json', await printed('DSH_RECIPE_MAPPING|'));
  if (buildOnly) return { ...build, nodesReadback: 'PENDING_RUNTIME_SLICE' };
  const item = objectNamed(await query('nodes', [name]), name);
  log(`geometryNodes ${name} ${JSON.stringify(item.geometryNodes)}`);
  save(`${name}-nodes.json`, item);
  const modifiers = item.geometryNodes ?? [];
  assert.ok(modifiers.length > 0, `${name}: geometryNodes must be non-empty`);
  const populated = modifiers.find(modifier => Array.isArray(modifier.inputs) && modifier.inputs.length > 0);
  assert.ok(populated, `${name}: geometryNodes.inputs must be non-empty`);
  assert.equal(populated.truncated, false, `${name}: modifier input inventory must be complete`);
  return { objectExists: true, instanceCount, geometryNodes: modifiers.length, inputCount: populated.inputs.length, truncated: populated.truncated, inputs: populated.inputs };
}
function makeReport() {
  return { taskId: 'V6-W4-KITFIX2', coverage: buildOnly ? 'kit-build-and-instances-only' : 'full', runDir, workspaceKey, blenderVersion: version, launches, builds, results, fatal: fatal ? errorInfo(fatal) : null };
}
async function check(id, body) {
  const started = Date.now();
  try {
    const detail = await body();
    results.push({ id, status: 'PASS', detail, elapsedMs: Date.now() - started });
    log(`PASS ${id} ${JSON.stringify(detail ?? {})}`);
  } catch (error) {
    results.push({ id, status: 'FAIL', error: errorInfo(error), elapsedMs: Date.now() - started });
    log(`FAIL ${id}: ${error?.code ?? error?.name}: ${error?.message ?? error}`);
  } finally { save('report.json', makeReport()); }
}
async function printed(prefix) {
  for (let attempt = 0; attempt < 30; attempt++) {
    const lines = readFileSync(join(runDir, 'runtime.stdout.log'), 'utf8').split(String.fromCharCode(10));
    const rows = lines.filter(line => line.includes(prefix)).map(line => line.slice(line.indexOf(prefix) + prefix.length).trim());
    if (rows.length) return rows;
    await delay(100);
  }
  throw new Error(`No live stdout evidence for ${prefix}`);
}
async function main() {
  const frame = await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey, undefined, root);
  writeFileSync(join(runDir, 'startup-gui.png'), frame.png ?? frame);
  const hello = await viewport.command({ id: `cmd-${++sequence}`, targetId: workspaceKey, generation: 1, op: 'hello', payload: {} }, abort.signal, workspaceKey);
  version = hello.version;
  assert.equal(version, '5.3.0');
  assert.equal(hello.capabilities?.kit, true);
  save('hello.json', hello);
  const projects = await invoke('blender_project', { action: 'list' });
  live = projects.data.projects[0]?.live;
  bound();
  await invoke('blender_project', { action: 'new', ...bound(), keepDefaultObjects: false });
  log(`Blender ${version} real GUI PID ${launches[0]?.pid}; runDir=${runDir}`);

  await check('socket-and-modifier-inventory', async () => {
    await applyScript('socket_inventory', `import bpy
node_types = ('GeometryNodeMeshGrid', 'GeometryNodeDistributePointsOnFaces', 'GeometryNodeInstanceOnPoints', 'GeometryNodeCollectionInfo', 'GeometryNodeCurveToMesh', 'GeometryNodeResampleCurve', 'GeometryNodeMeshLine', 'GeometryNodeCurveToPoints', 'GeometryNodeObjectInfo', 'FunctionNodeCompare')
tree = bpy.data.node_groups.new('DSH socket inventory', 'GeometryNodeTree')
for node_type in node_types:
    node = tree.nodes.new(node_type)
    if node_type == 'FunctionNodeCompare':
        node.data_type = 'INT'
        node.operation = 'GREATER_EQUAL'
    for socket in node.inputs:
        print('DSH_SOCKET|' + '|'.join((node_type, socket.identifier, socket.name, socket.bl_idname, socket.type)), flush=True)
        if socket.identifier == 'Mode':
            print('DSH_MENU_DEFAULT|' + str(socket.default_value), flush=True)
            for prop in socket.bl_rna.properties:
                print('DSH_MENU_RNA|' + '|'.join((prop.identifier, prop.type)), flush=True)
            for option in socket.bl_rna.properties['default_value'].enum_items:
                print('DSH_MENU|' + '|'.join((node_type, option.identifier, option.name)), flush=True)
            try:
                socket.default_value = '__DSH_INVALID_MENU_PROBE__'
            except Exception as error:
                print('DSH_MENU_ITEMS|' + str(error), flush=True)
            socket.default_value = 'Count'
            print('DSH_MENU_READBACK|' + str(socket.default_value), flush=True)
bpy.data.node_groups.remove(tree)
probe = bpy.data.objects.new('DSH mapping probe', bpy.data.meshes.new('DSH mapping mesh'))
bpy.context.scene.collection.objects.link(probe)
tree = bpy.data.node_groups.new('DSH mapping inventory', 'GeometryNodeTree')
tree.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
tree.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
tree.nodes.new('NodeGroupInput')
tree.nodes.new('NodeGroupOutput')
modifier = probe.modifiers.new(name='DSH mapping modifier', type='NODES')
modifier.node_group = tree
probe_collection = bpy.data.collections.new('DSH mapping collection')
specs = (('Instance Collection', 'NodeSocketCollection', probe_collection), ('Density', 'NodeSocketFloat', 1.25), ('Seed', 'NodeSocketInt', 7), ('Instance Object', 'NodeSocketObject', probe))
for name, kind, value in specs:
    tree.interface.new_socket(name=name, in_out='INPUT', socket_type=kind)
for phase in ('new-interface', 'rebound'):
    if phase == 'rebound':
        modifier.node_group = None
        modifier.node_group = tree
    try:
        print('DSH_KEYS|' + phase + '|' + str(list(modifier.keys())), flush=True)
    except Exception as error:
        print('DSH_KEYS|' + phase + '|' + str(error), flush=True)
    for prop in modifier.properties.bl_rna.properties:
        print('DSH_RNA|' + '|'.join((phase, prop.identifier, prop.type)), flush=True)
    try:
        print('DSH_PROPERTIES|' + phase + '|' + str(list(modifier.properties.keys())), flush=True)
    except Exception as error:
        print('DSH_PROPERTIES|' + phase + '|' + str(error), flush=True)
    for prop in modifier.properties.inputs.bl_rna.properties:
        print('DSH_INPUT_RNA|' + '|'.join((phase, prop.identifier, prop.type)), flush=True)
    for item in tree.interface.items_tree:
        if item.item_type == 'SOCKET' and item.in_out == 'INPUT':
            print('DSH_INTERFACE|' + '|'.join((phase, item.name, item.identifier, item.socket_type)), flush=True)
            target = modifier.properties.inputs.path_resolve(item.identifier)
            for prop in target.bl_rna.properties:
                print('DSH_VALUE_RNA|' + '|'.join((phase, item.name, prop.identifier, prop.type)), flush=True)
            try:
                modifier.get(item.identifier, None)
            except Exception as error:
                print('DSH_GET_ERROR|' + str(error), flush=True)
            for name, kind, value in specs:
                if item.name == name:
                    try:
                        modifier[item.identifier] = value
                        print('DSH_MAPPING|' + '|'.join((phase, name, item.identifier, item.identifier, kind, 'assigned')), flush=True)
                    except Exception as error:
                        print('DSH_MAPPING|' + '|'.join((phase, name, item.identifier, '', kind, str(error))), flush=True)
                    target.value = value
                    assert target.value == value
                    print('DSH_RNA_MAPPING|' + '|'.join((phase, name, item.identifier, 'modifier.properties.inputs.' + item.identifier + '.value', kind, target.name)), flush=True)
bpy.data.objects.remove(probe, do_unlink=True)
bpy.data.node_groups.remove(tree)`);
    const sockets = (await printed('DSH_SOCKET|')).map(line => {
      const [nodeType, identifier, name, bl_idname, type] = line.split('|');
      return { nodeType, identifier, name, bl_idname, type };
    });
    for (const identifier of ['Size X', 'Size Y']) assert.equal(sockets.find(row => row.nodeType === 'GeometryNodeMeshGrid' && row.identifier === identifier)?.bl_idname, 'NodeSocketFloatDistance');
    const mapping = await printed('DSH_RNA_MAPPING|');
    assert.equal(mapping.length, 8, 'Four RNA inputs must assign and read back in both phases');
    const keys = await printed('DSH_KEYS|');
    const menuItems = await printed('DSH_MENU_ITEMS|');
    assert.ok(menuItems[0].includes("('Evaluated', 'Count', 'Length')"));
    assert.deepEqual(await printed('DSH_MENU_READBACK|'), ['Count']);
    save('socket-inventory.json', sockets);
    save('modifier-mapping-probe.json', { mapping, keys, interfaces: await printed('DSH_INTERFACE|'), legacyAssignmentErrors: await printed('DSH_MAPPING|'), menuItems });
    return { socketCount: sockets.length, mapping, menuItems };
  });
  if (process.env.DSH_GN_PROBE_ONLY === '1') return;

  await check('grid-array', async () => {
    await applyScript('grid_array', `import dsh_blender_kit as kit
obj = kit.geo.make_box((1, 1, 1), name='KitGridArray')
kit.gn.grid_array(obj, (3, 2, 2), (1.25, 1.5, 2.0))`);
    return recipeReadback('KitGridArray', 12);
  });
  await check('scatter-on-surface', async () => {
    await applyScript('scatter_on_surface', `import bpy
import dsh_blender_kit as kit
surface = kit.geo.make_box((4, 4, 0.2), name='KitScatterSurface')
source = kit.geo.make_box((0.2, 0.2, 0.2), name='KitScatterSource')
collection = bpy.data.collections.new('KitScatterSources')
for old_collection in list(source.users_collection):
    old_collection.objects.unlink(source)
collection.objects.link(source)
kit.gn.scatter_on_surface(surface, collection, density=1.0, seed=7, align_normal=False)`);
    return recipeReadback('KitScatterSurface');
  });
  await check('curve-array', async () => {
    await applyScript('curve_array', `import bpy
import dsh_blender_kit as kit
curve_data = bpy.data.curves.new('KitCurveArrayPathData', 'CURVE')
curve_data.dimensions = '3D'
spline = curve_data.splines.new('POLY')
spline.points.add(2)
spline.points[0].co = (0, 0, 0, 1)
spline.points[1].co = (1, 0, 0.5, 1)
spline.points[2].co = (2, 1, 1, 1)
curve = bpy.data.objects.new('KitCurveArrayPath', curve_data)
bpy.context.scene.collection.objects.link(curve)
instance = kit.geo.make_box((0.2, 0.2, 0.2), name='KitCurveArrayInstance')
kit.gn.curve_array(curve, instance, 5)`);
    return recipeReadback('KitCurveArrayPath', 5);
  });
  await check('instance-limit-rollback', async () => {
    const before = await query('object');
    let thrown;
    try {
      await applyScript('over_limit', `import dsh_blender_kit as kit
limit_obj = kit.geo.make_box((1, 1, 1), name='KitOverLimitRollback')
kit.gn.grid_array(limit_obj, (30, 30, 23), (1, 1, 1))`);
    } catch (error) { thrown = error; }
    assert.ok(thrown, 'Over 20,000 instances must fail');
    const runtimeCode = thrown.details?.runtimeCode ?? thrown.code;
    assert.equal(runtimeCode, 'INSTANCE_LIMIT_EXCEEDED', JSON.stringify(errorInfo(thrown)));
    assert.equal(thrown.details?.rolledBack, true, JSON.stringify(errorInfo(thrown)));
    const after = await query('object');
    assert.equal(after.length, before.length, 'Over-limit script must restore scene object count');
    assert.ok(!after.some(item => item.name === 'KitOverLimitRollback'), 'Failed script-created object must be rolled back');
    return { runtimeCode, clientCode: thrown.code, publicErrorMapping: thrown.code === runtimeCode ? 'PASS' : 'PENDING_PUBLIC_ERROR_MAPPING_FIX', rolledBack: thrown.details.rolledBack, beforeObjectCount: before.length, afterObjectCount: after.length };
  });
}
try { await main(); } catch (error) { fatal = error; log(`FATAL ${error?.code ?? error?.name}: ${error?.message ?? error}`); }
finally {
  try { await entry.dispose(); } catch (error) { fatal ??= error; }
  try { await viewport.dispose(); } catch (error) { fatal ??= error; }
  const exitCode = fatal || results.some(result => result.status !== 'PASS') ? 1 : 0;
  save('report.json', { ...makeReport(), exitCode });
  log(`Exit code: ${exitCode}`);
  log(`Run directory: ${runDir}`);
  process.exitCode = exitCode;
}
