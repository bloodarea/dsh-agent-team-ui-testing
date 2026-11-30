// Isolated real Blender 5.3 material regression. Never attaches to the shared UI instance.
// Run: node tests/acceptance/blender-v7-material-live.mjs
import assert from 'node:assert/strict';
import { appendFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { createHash } from 'node:crypto';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';
import { ArtifactStore } from '../../targets/three-d/spec/index.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const runId = `${process.argv.includes('--bakefix-final') ? 'bakefix' : 'run'}-${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`;
const reportOnly = process.argv[2] === '--report-only';
const resumeIndex = process.argv.indexOf('--resume-reimport');
const resumeReimport = resumeIndex >= 0;
const evidenceOnly = process.argv.includes('--evidence-only');
const bakefixEmitCheck = process.argv.includes('--bakefix-emit-check');
const bakefixCancelCheck = process.argv.includes('--bakefix-cancel-check');
const bakefixFinal = process.argv.includes('--bakefix-final');
const bakefixRecipes = ['metal', 'wood', 'fabric', 'painted', 'ceramic', 'stone'];
const allMaterialRecipes = [...bakefixRecipes, 'glass', 'skin', 'emissive', 'image'];
const selectedRecipes = allMaterialRecipes;
const selectedRecipesPython = `(${selectedRecipes.map(name => `'${name}'`).join(', ')})`;
const relative = reportOnly ? process.argv[3] : resumeReimport ? process.argv[resumeIndex + 1] : `output/blender-v7/material/${runId}`;
assert.ok(relative && relative.startsWith('output/blender-v7/material/'), 'Report path must stay under material evidence');
const out = join(root, relative);
mkdirSync(out, { recursive: true });
const save = (name, value) => writeFileSync(join(out, name), JSON.stringify(value, null, 2));
const log = value => { console.log(value); appendFileSync(join(out, 'output.log'), value + '\n'); };
const workspaceKey = `v7-material-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceId: workspaceKey, workspaceRoot: root, owner: workspaceKey };
const abort = new AbortController();
const store = new ArtifactStore({ rootDir: join(out, 'artifacts'), authorize: r => r.authorizeStore?.(r) ?? false });
const report = reportOnly || resumeReimport ? JSON.parse(readFileSync(join(out, 'report.json'), 'utf8')) : { taskId: bakefixFinal ? 'V7-W2-BAKEFIX' : 'V7-W1-MATERIAL', runId, out, relative, captures: [], bakes: [], launches: [], limitations: [] };
if (resumeReimport) {
  save('report-before-resume.json', report);
  report.attempts ??= [];
  report.attempts.push({ phase: 'initial-full-run', fatal: report.fatal, runtime: report.runtime });
  delete report.fatal;
  delete report.cleanupError;
  report.resumedReimport = true;
}
const viewport = createBlenderViewport({
  blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe',
  commandTimeoutMs: 300000, workspaceRoot: root,
  spawnProcess(executable, args, options) {
    assert.ok(!args.includes('--background'), 'Real visible Blender process required');
    const child = spawn(executable, args, options);
    report.launches.push({ executable, args, pid: child.pid });
    child.stdout?.on('data', b => appendFileSync(join(out, 'runtime.stdout.log'), b));
    child.stderr?.on('data', b => appendFileSync(join(out, 'runtime.stderr.log'), b));
    return child;
  },
});
const entry = createBlenderEnvironmentEntry({ viewport, artifactStore: store, resolveContext: async () => context });
const tools = new Map(entry.tools.map(t => [t.name, t]));
let live, sequence = resumeReimport ? 10000 : 0, step = 0;
const persist = () => save('report.json', report);
async function invoke(name, args) {
  const id = ++sequence;
  try {
    const result = await tools.get(name).execute(args, { signal: abort.signal });
    save(`tool-${id}.json`, { name, args, result });
    assert.notEqual(result.ok, false, JSON.stringify(result));
    return result;
  } catch (e) { save(`tool-${id}.json`, { name, args, error: { code: e.code, message: e.message, details: e.details } }); throw e; }
}
async function script(label, code) {
  const result = await invoke('blender_scene_apply', { action: 'apply', ...live, ops: [{
    opId: 'script.exec', opVersion: 1, stepId: `mat_${++step}_${label}`,
    args: { code, allowUnmanaged: true, limits: { timeoutMs: 90000, maxTriangles: 1000000 } },
  }] });
  assert.equal(result.effectState, 'committed', label);
  log(`PASS script ${label}`);
  return result;
}
async function capture(label, engine, resolution) {
  if (engine === 'CYCLES') await script('cycles_subset', `import bpy
names = ('metal', 'wood', 'fabric', 'painted', 'ceramic', 'stone', 'glass', 'skin', 'emissive', 'image')
selected = ${bakefixFinal ? selectedRecipesPython : "('metal', 'ceramic', 'stone')"}
for name in names:
    obj = bpy.data.objects['V7MaterialBall_' + name]
    text = bpy.data.objects['V7MaterialLabel_' + name]
    obj.hide_render = name not in selected
    text.hide_render = name not in selected
    if name in selected:
        obj.location.x = (selected.index(name) - ${bakefixFinal ? 4.5 : 1}) * 2.6
        text.location.x = obj.location.x
for obj in bpy.context.scene.objects:
    if obj.name.startswith('V7MaterialGlassWitness'):
        obj.hide_render = True
bpy.context.scene.camera.data.ortho_scale = ${bakefixFinal ? 27.0 : 8.7}
`);
  let result = await invoke('blender_capture', { action: 'capture', ...live, source: 'render', engine,
    resolution: resolution ?? (engine === 'CYCLES' && !bakefixFinal ? { width: 1600, height: 600 } : { width: 3000, height: 720 }), samples: engine === 'CYCLES' ? 16 : 32, timeoutMs: 300000 });
  if (result.data?.jobId) {
    const jobId = result.data.jobId;
    for (;;) {
      await delay(1000);
      const state = await invoke('blender_job', { action: 'status', jobId });
      if (['succeeded', 'failed', 'cancelled'].includes(state.data?.state ?? state.data?.job?.state)) {
        result = await invoke('blender_job', { action: 'result', jobId }); break;
      }
    }
  }
  const data = result.data?.result ?? result.data;
  assert.ok(data.artifactId, JSON.stringify(result));
  const item = await store.get({ workspaceId: workspaceKey, actor: workspaceKey, authorizeStore: () => true, artifactId: data.artifactId });
  assert.equal(item.bytes.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  const path = join(out, label + '.png');
  writeFileSync(path, item.bytes);
  report.captures.push({ label, engine, path, sha256: createHash('sha256').update(item.bytes).digest('hex'), width: item.bytes.readUInt32BE(16), height: item.bytes.readUInt32BE(20) });
  persist(); log(`PASS render ${label}: ${path}`);
  if (engine === 'CYCLES') await script('restore_row', `import bpy
names = ('metal', 'wood', 'fabric', 'painted', 'ceramic', 'stone', 'glass', 'skin', 'emissive', 'image')
for i, name in enumerate(names):
    for prefix in ('V7MaterialBall_', 'V7MaterialLabel_'):
        obj = bpy.data.objects[prefix + name]
        obj.hide_render = False
        obj.location.x = (i - 4.5) * 2.6
for obj in bpy.context.scene.objects:
    if obj.name.startswith('V7MaterialGlassWitness'):
        obj.hide_render = False
bpy.context.scene.camera.data.ortho_scale = 27.0
`);
}
const socketsCode = stage => `
for obj in bpy.context.scene.objects:
    if obj.name.startswith('V7MaterialBall_'):
        mat = obj.data.materials[0]
        shader = next(n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        for identifier in ('Base Color', 'Metallic', 'Roughness', 'Normal', 'Coat Weight', 'Coat Roughness', 'Coat Normal', 'Sheen Weight', 'Sheen Roughness', 'Anisotropic', 'Transmission Weight', 'Subsurface Weight', 'Emission Strength'):
            socket = next(s for s in shader.inputs if s.identifier == identifier)
            extent = ''
            if socket.is_linked:
                source = socket.links[0].from_node
                if source.type == 'VALTORGB':
                    extent = str(tuple(source.color_ramp.elements[0].color)) + ':' + str(tuple(source.color_ramp.elements[1].color))
            value = tuple(socket.default_value) if socket.type in ('RGBA', 'VECTOR') else socket.default_value
            source_name = socket.links[0].from_node.type + ':' + socket.links[0].from_socket.identifier if socket.is_linked else ''
            print('V7SOCKET|${stage}|' + mat.name + '|' + identifier + '|' + str(value) + '|' + str(socket.is_linked) + '|' + extent + '|' + source_name, flush=True)
`;
async function main() {
  await viewport.frame({ input: [], size: [960, 540], editors: [] }, abort.signal, workspaceKey, undefined, root);
  const hello = await viewport.command({ id: 'hello-material', targetId: workspaceKey, generation: 1, op: 'hello', payload: {} }, abort.signal, workspaceKey);
  assert.equal(hello.version, '5.3.0');
  report.version = hello.version;
  const runtime = viewport.status(workspaceKey);
  assert.notEqual(runtime.pid, 42228, 'Shared Blender instance is forbidden');
  report.runtime = { state: runtime.state, pid: runtime.pid, connected: runtime.connection?.connected, runtimeGeneration: runtime.connection?.runtimeGeneration };
  live = (await invoke('blender_project', { action: 'list' })).data.projects[0].live;
  report.live = live; persist();
  await script('build', `import bpy
import math
import mathutils
import dsh_blender_kit as kit
# This is a new isolated runtime; preserve any default data by hiding it.
for obj in bpy.context.scene.objects:
    obj.hide_render = True
    obj.hide_set(True)
scene = bpy.context.scene
scene.render.resolution_x = 4200
scene.render.resolution_y = 1000
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = 'PNG'
scene.cycles.samples = 16
scene.cycles.use_denoising = True
scene.eevee.use_raytracing = True
scene.world = bpy.data.worlds.new('V7MaterialWorld')
scene.world.use_nodes = True
scene.world.node_tree.nodes['Background'].inputs[0].default_value = (0.16, 0.18, 0.22, 1)
scene.world.node_tree.nodes['Background'].inputs[1].default_value = 0.5
recipes = [('metal', kit.material.pbr_metal(name='V7Material_metal')),
           ('wood', kit.material.pbr_wood(name='V7Material_wood')),
           ('fabric', kit.material.pbr_fabric(name='V7Material_fabric')),
           ('painted', kit.material.pbr_painted(name='V7Material_painted')),
           ('ceramic', kit.material.pbr_ceramic(name='V7Material_ceramic')),
           ('stone', kit.material.pbr_stone(name='V7Material_stone')),
           ('glass', kit.material.pbr_glass(name='V7Material_glass')),
           ('skin', kit.material.pbr_skin(name='V7Material_skin')),
           ('emissive', kit.material.pbr_emissive(name='V7Material_emissive', base_color=(0.5, 0.15, 0.03), emission_strength=0.8))]
image = bpy.data.images.new('V7MaterialGeneratedImage', width=256, height=256)
image.pixels[:] = [c for y in range(256) for x in range(256) for c in (0.12 + 0.3 * x / 255, 0.18 + 0.2 * math.sin(x * 0.03 + y * 0.01) ** 2, 0.08 + 0.12 * y / 255, 1.0)]
image.pack()
recipes.append(('image', kit.material.from_image_texture(image, name='V7Material_image')))
for i, (label, mat) in enumerate(recipes):
    x = (i - 4.5) * 2.6
    bpy.ops.mesh.primitive_uv_sphere_add(segments=96, ring_count=64, radius=1, location=(x, 0, 1.25))
    obj = bpy.context.object
    obj.name = 'V7MaterialBall_' + label
    obj.data.name = 'V7MaterialMesh_' + label
    obj.data.materials.append(mat)
    for poly in obj.data.polygons:
        poly.use_smooth = True
    text = bpy.data.curves.new('V7MaterialLabel_' + label, 'FONT')
    text.body = label.upper()
    text.align_x = 'CENTER'
    text.size = 0.24
    label_obj = bpy.data.objects.new('V7MaterialLabel_' + label, text)
    scene.collection.objects.link(label_obj)
    label_obj.location = (x, -0.2, -0.14)
    label_obj.rotation_euler = (math.radians(90), 0, 0)
# A red/blue witness behind glass distinguishes actual transmission from reflections.
for label, x, color in [('Red', 3.25, (0.65, 0.025, 0.015)), ('Blue', 4.25, (0.02, 0.12, 0.7))]:
    bpy.ops.mesh.primitive_cube_add(size=1, location=(x, 1.6, 1.25))
    witness = bpy.context.object
    witness.name = 'V7MaterialGlassWitness' + label
    witness.data.name = 'V7MaterialGlassWitnessMesh' + label
    witness.scale = (0.9, 0.08, 1.8)
    witness.data.materials.append(kit.material.pbr_painted(name='V7MaterialGlassWitnessMat' + label, base_color=color, roughness=0.65, coat=0, wear=0))
print('V7GLASS|raytracing=' + str(scene.eevee.use_raytracing) + '|refraction=' + str(recipes[6][1].use_raytrace_refraction), flush=True)
bpy.ops.mesh.primitive_plane_add(size=200, location=(0, 0, -0.5))
floor = bpy.context.object
floor.name = 'V7MaterialFloor'
floor.data.name = 'V7MaterialFloorMesh'
floor.data.materials.append(kit.material.pbr_painted(name='V7MaterialFloorMat', base_color=(0.035, 0.04, 0.055), roughness=0.65, coat=0, wear=0))
cam_data = bpy.data.cameras.new('V7MaterialCamera')
cam = bpy.data.objects.new('V7MaterialCamera', cam_data)
scene.collection.objects.link(cam)
cam.location = (0, -30, 8.0)
cam.rotation_euler = (mathutils.Vector((0, 0, 1.0)) - cam.location).to_track_quat('-Z', 'Y').to_euler()
cam_data.type = 'ORTHO'
cam_data.ortho_scale = 27.0
scene.camera = cam
for name, position, energy, size in [('Key', (-5, -7, 9), 3500, 10), ('Fill', (9, -2, 6), 1700, 8), ('Rim', (-2, 5, 6), 3000, 9)]:
    data = bpy.data.lights.new('V7Material' + name, 'AREA')
    data.energy = energy
    data.shape = 'RECTANGLE'
    data.size = size
    data.size_y = 3
    light = bpy.data.objects.new('V7Material' + name, data)
    scene.collection.objects.link(light)
    light.location = position
    light.rotation_euler = (mathutils.Vector((0, 0, 1)) - light.location).to_track_quat('-Z', 'Y').to_euler()
${socketsCode('original')}
`);
  const inventory = await invoke('blender_scene_query', { action: 'query', ...live, kind: 'nodes', includeUnmanaged: true, limit: 100 });
  save('original-nodes.json', inventory);
  if (!resumeReimport) {
  if (evidenceOnly) {
    await script('focus_material_pair', `import bpy
names = ('metal', 'wood', 'fabric', 'painted', 'ceramic', 'stone', 'glass', 'skin', 'emissive', 'image')
selected = ('metal', 'ceramic')
for name in names:
    for prefix in ('V7MaterialBall_', 'V7MaterialLabel_'):
        obj = bpy.data.objects[prefix + name]
        obj.hide_render = name not in selected
        if name in selected:
            obj.location.x = (selected.index(name) - 0.5) * 3.0
for obj in bpy.context.scene.objects:
    if obj.name.startswith('V7MaterialGlassWitness'):
        obj.hide_render = True
bpy.context.scene.camera.data.ortho_scale = 8.0
`);
    await capture('strengthened-metal-ceramic-eevee', 'EEVEE', { width: 1600, height: 600 });
    // Compare the exact bake calls against controls without modifying texture.py.
    for (const [label, recipe, channel, metallic, earlySpace, repeatAssign] of [
      ['metal-diffuse-m1', 'metal', 'DIFFUSE', 1, false, false],
      ['metal-diffuse-m0', 'metal', 'DIFFUSE', 0, false, false],
      ['wood-rough-late', 'wood', 'ROUGHNESS', 0, false, false],
      ['wood-rough-early', 'wood', 'ROUGHNESS', 0, true, false],
      ['wood-rough-repeat', 'wood', 'ROUGHNESS', 0, true, true],
      ['wood-normal-late', 'wood', 'NORMAL', 0, false, false],
      ['wood-normal-early', 'wood', 'NORMAL', 0, true, false],
    ]) {
      await script(`probe_${label}`, `import bpy
import statistics
obj = bpy.data.objects['V7MaterialBall_${recipe}']
obj.hide_render = False
for selected in bpy.context.selected_objects:
    selected.select_set(False)
obj.select_set(True)
bpy.context.view_layer.objects.active = obj
bpy.context.scene.render.engine = 'CYCLES'
bpy.context.scene.cycles.samples = 1
mat = obj.data.materials[0]
tree = mat.node_tree
shader = next(n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED')
previous_metallic = shader.inputs['Metallic'].default_value
shader.inputs['Metallic'].default_value = ${metallic}
image = bpy.data.images.new('V7MaterialProbe_${label}', width=64, height=64, alpha=${channel === 'DIFFUSE' ? 'True' : 'False'}, float_buffer=${channel === 'NORMAL' ? 'True' : 'False'})
image.generated_type = 'BLANK'
${earlySpace ? "image.colorspace_settings.name = 'Non-Color'" : ''}
for node in tree.nodes:
    node.select = False
target = tree.nodes.new('ShaderNodeTexImage')
target.image = image
target.select = True
tree.nodes.active = target
result = bpy.ops.object.bake(type='${channel}', use_clear=True${channel === 'DIFFUSE' ? ", pass_filter={'COLOR'}" : channel === 'NORMAL' ? ", normal_space='TANGENT'" : ''})
print('V7PROBE|${label}|return|' + str(result), flush=True)
for stage in ('before-colorspace-change', 'after-colorspace-change'):
    if (stage == 'after-colorspace-change' and '${channel}' != 'DIFFUSE' and ${!earlySpace || repeatAssign ? 'True' : 'False'}):
        image.colorspace_settings.name = 'Non-Color'
    for component in range(3):
        values = list(image.pixels[component::4])
        print('V7PROBE|${label}|' + stage + '|' + str(component) + '|' + image.colorspace_settings.name + '|' + str(min(values)) + '|' + str(max(values)) + '|' + str(statistics.pstdev(values)), flush=True)
shader.inputs['Metallic'].default_value = previous_metallic
tree.nodes.remove(target)
`);
    }
    if (bakefixEmitCheck) {
      await script('emit_lighting_and_failure_checks', `import bpy
import statistics
import dsh_blender_kit as kit
scene = bpy.context.scene
scene.render.engine = 'CYCLES'
scene.cycles.samples = 1
source = bpy.data.objects['V7MaterialBall_metal']
lights = [(obj.data, float(obj.data.energy)) for obj in scene.objects if obj.type == 'LIGHT']
background = scene.world.node_tree.nodes['Background'].inputs[1]
background_energy = float(background.default_value)
def clone_probe(label, metallic=None, material=None):
    obj = source.copy()
    obj.data = source.data.copy()
    obj.name = 'V7MaterialEmitProbeObj_' + label
    scene.collection.objects.link(obj)
    obj.hide_render = False
    obj.hide_set(False)
    assigned = material if material is not None else source.data.materials[0].copy()
    assigned.name = 'V7MaterialEmitProbeMat_' + label
    obj.data.materials.clear()
    obj.data.materials.append(assigned)
    shader = next(node for node in assigned.node_tree.nodes if node.type == 'BSDF_PRINCIPLED')
    if metallic is not None:
        shader.inputs['Metallic'].default_value = metallic
    return obj, assigned
def remove_probe(obj, material):
    image_refs = [node.image for node in material.node_tree.nodes if node.type == 'TEX_IMAGE' and node.image]
    mesh = obj.data
    bpy.data.objects.remove(obj, do_unlink=True)
    if mesh.users == 0:
        bpy.data.meshes.remove(mesh)
    if material.users == 0:
        bpy.data.materials.remove(material)
    for image in image_refs:
        if image.users == 0:
            bpy.data.images.remove(image)
metallic_reference = None
for metallic in (0.0, 0.5, 1.0):
    results = []
    for level in (0.1, 6.0):
        for light, energy in lights:
            light.energy = energy * level
        background.default_value = background_energy * level
        obj, material = clone_probe('m' + str(metallic) + '_l' + str(level), metallic=metallic)
        try:
            result = kit.texture.bake_procedural_pbr(obj, size=64, channels=('BASE_COLOR',))
            values = list(result['images']['BASE_COLOR'].pixels[:])
            sigma = statistics.pstdev(values[0::4])
            print('V7EMITLIGHT|' + str(metallic) + '|' + str(level) + '|' + str(sigma), flush=True)
            results.append(values)
        finally:
            remove_probe(obj, material)
    difference = max(abs(a - b) for a, b in zip(results[0], results[1]))
    print('V7EMITLIGHTDIFF|' + str(metallic) + '|' + str(difference), flush=True)
    assert difference == 0.0, 'EMIT Base Color changed with lighting at Metallic=' + str(metallic)
    if metallic_reference is None:
        metallic_reference = results[0]
    metallic_difference = max(abs(a - b) for a, b in zip(metallic_reference, results[0]))
    assert metallic_difference == 0.0, 'EMIT Base Color changed with Metallic'
    print('V7EMITMETALLICDIFF|' + str(metallic) + '|' + str(metallic_difference), flush=True)
for light, energy in lights:
    light.energy = energy
background.default_value = background_energy

# Live unlinked constant branch: the channel image is constant and matches the
# linear Principled color after the sRGB encoding required by a color texture.
constant_material = bpy.data.materials.new('V7MaterialEmitProbeConstant')
constant_material.use_nodes = True
constant_shader = next(node for node in constant_material.node_tree.nodes if node.type == 'BSDF_PRINCIPLED')
constant_socket = constant_shader.inputs['Base Color']
for link in list(constant_socket.links):
    constant_material.node_tree.links.remove(link)
constant_color = (0.22, 0.44, 0.66, 1.0)
constant_socket.default_value = constant_color
constant_obj, constant_material = clone_probe('unlinked', material=constant_material)
try:
    constant_result = kit.texture.bake_procedural_pbr(constant_obj, size=64, channels=('BASE_COLOR',))
    constant_image = constant_result['images']['BASE_COLOR']
    values = list(constant_image.pixels)
    expected = tuple((12.92 * value if value <= 0.0031308 else 1.055 * (value ** (1.0 / 2.4)) - 0.055) for value in constant_color[:3])
    observed = tuple(values[:3])
    error = max(abs(a - b) for a, b in zip(observed, expected))
    sigma = statistics.pstdev(values[0::4])
    assert error < 0.005 and sigma < 0.002, 'Unlinked Base Color did not remain a constant texel value'
    print('V7UNLINKED|' + str(observed) + '|' + str(expected) + '|' + str(error) + '|' + str(sigma), flush=True)
finally:
    remove_probe(constant_obj, constant_material)
`);
    }
    if (bakefixCancelCheck) {
      await script('cancelled_bake_render_restoration', `import bpy
import statistics
import dsh_blender_kit as kit
scene = bpy.context.scene
source = bpy.data.objects['V7MaterialBall_metal']
obj = source.copy()
obj.data = source.data.copy()
obj.name = 'V7MaterialCancelProbeObj'
scene.collection.objects.link(obj)
obj.location = (0.0, 0.0, 1.25)
obj.hide_render = False
obj.hide_set(False)
material = source.data.materials[0].copy()
material.name = 'V7MaterialCancelProbeMat'
obj.data.materials.clear()
obj.data.materials.append(material)
output = next(node for node in material.node_tree.nodes if node.type == 'OUTPUT_MATERIAL')
shader = next(node for node in material.node_tree.nodes if node.type == 'BSDF_PRINCIPLED')
original_surface = output.inputs['Surface'].links[0].from_socket
original_color = shader.inputs['Base Color'].links[0].from_socket
visibility = [(item, item.hide_render) for item in scene.objects]
old_render = (scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage, scene.render.engine, scene.cycles.samples, scene.camera.data.ortho_scale)
try:
    for item in scene.objects:
        if item.type not in ('CAMERA', 'LIGHT') and item is not obj:
            item.hide_render = True
    scene.render.resolution_x = 64
    scene.render.resolution_y = 64
    scene.render.resolution_percentage = 100
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 1
    scene.camera.data.ortho_scale = 5.5
    bpy.ops.render.render()
    before = list(bpy.data.images['Render Result'].pixels[:])
    assert max(before[0::4]) > 0.02, 'Original material rendered black before cancellation'
    original_bake = bpy.ops.object.bake
    try:
        setattr(bpy.ops.object, 'bake', lambda **kwargs: {'CANCELLED'})
        try:
            kit.texture.bake_procedural_pbr(obj, size=64, channels=('BASE_COLOR',))
        except RuntimeError as error:
            assert 'CANCELLED' in str(error) and 'BASE_COLOR' in str(error), str(error)
        else:
            raise AssertionError('Cancelled bake was reported as successful')
    finally:
        setattr(bpy.ops.object, 'bake', original_bake)
    output = next(node for node in material.node_tree.nodes if node.type == 'OUTPUT_MATERIAL')
    shader = next(node for node in material.node_tree.nodes if node.type == 'BSDF_PRINCIPLED')
    assert output.inputs['Surface'].links[0].from_socket == original_surface
    assert shader.inputs['Base Color'].links[0].from_socket == original_color
    assert not any(node.type in ('EMISSION', 'TEX_IMAGE') for node in material.node_tree.nodes)
    bpy.ops.render.render()
    after = list(bpy.data.images['Render Result'].pixels[:])
    difference = max(abs(a - b) for a, b in zip(before, after))
    assert difference < 1e-6, 'Original material render changed after cancelled bake'
    print('V7CANCELRENDER|' + str(difference) + '|' + str(statistics.pstdev(after[0::4])), flush=True)
finally:
    for item, hide_render in visibility:
        item.hide_render = hide_render
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage, scene.render.engine, scene.cycles.samples, scene.camera.data.ortho_scale = old_render
    mesh = obj.data
    bpy.data.objects.remove(obj, do_unlink=True)
    if mesh.users == 0:
        bpy.data.meshes.remove(mesh)
    if material.users == 0:
        bpy.data.materials.remove(material)
`);
    }
  } else {
    if (bakefixFinal) await script('focus_bakefix_row', `import bpy
selected = ${selectedRecipesPython}
for name in ('metal', 'wood', 'fabric', 'painted', 'ceramic', 'stone', 'glass', 'skin', 'emissive', 'image'):
    for prefix in ('V7MaterialBall_', 'V7MaterialLabel_'):
        obj = bpy.data.objects[prefix + name]
        obj.hide_render = name not in selected
        if name in selected:
            obj.location.x = (selected.index(name) - 4.5) * 2.6
bpy.context.scene.camera.data.ortho_scale = 27.0
`);
    await capture('procedural-eevee', 'EEVEE');
    await capture('procedural-cycles', 'CYCLES');
  }
  for (const name of (evidenceOnly ? bakefixRecipes : selectedRecipes)) {
    await script(`bake_${name}`, `import bpy
import statistics
import dsh_blender_kit as kit
scene = bpy.context.scene
scene.render.engine = 'CYCLES'
scene.cycles.samples = 4
obj = bpy.data.objects['V7MaterialBall_${name}']
obj.hide_render = False
mat = obj.data.materials[0]
original_nodes = list(mat.node_tree.nodes)
shader = next(n for n in original_nodes if n.type == 'BSDF_PRINCIPLED')
coat_sources = {name: [(link.from_socket, link.to_socket) for link in shader.inputs[name].links] for name in ('Coat Weight', 'Coat Roughness', 'Coat Normal')}
result = kit.texture.bake_procedural_pbr(obj, size=${evidenceOnly ? 64 : 1024})
assert all(node in list(mat.node_tree.nodes) for node in original_nodes), 'Original node removed'
print('V7GRAPHCOUNT|${name}|' + str(len(original_nodes)) + '|' + str(len(mat.node_tree.nodes)) + '|' + str([n.bl_idname for n in mat.node_tree.nodes if n not in original_nodes]), flush=True)
assert len(mat.node_tree.nodes) == len(original_nodes) + 5, 'Unexpected rebuilt/temporary nodes: ' + str(len(original_nodes)) + ' -> ' + str(len(mat.node_tree.nodes))
for name, links in coat_sources.items():
    assert [(link.from_socket, link.to_socket) for link in shader.inputs[name].links] == links, 'Coat upstream identity changed: ' + name
print('V7GRAPH|${name}|' + str(len(original_nodes)) + '|' + str(len(mat.node_tree.nodes)) + '|original-identities-and-coat-preserved', flush=True)
for channel, image in result['images'].items():
    image.name = 'V7MaterialBake_${name}_' + channel
    sample = list(image.pixels[0::64])
    print('V7BAKE|${name}|' + channel + '|' + str(tuple(image.size)) + '|' + str(min(sample)) + '|' + str(max(sample)) + '|' + str(statistics.pstdev(sample)), flush=True)
    pixel_values = list(image.pixels)
    for component in range(3):
        values = pixel_values[component::4]
        print('V7BAKECOMP|${name}|' + channel + '|' + str(component) + '|' + str(tuple(image.size)) + '|' + image.colorspace_settings.name + '|' + str(min(values)) + '|' + str(max(values)) + '|' + str(statistics.pstdev(values)), flush=True)
    image.pack()
    packed_values = list(image.pixels)
    for component in range(3):
        values = packed_values[component::4]
        print('V7BAKEPACKCOMP|${name}|' + channel + '|' + str(component) + '|' + str(tuple(image.size)) + '|' + image.colorspace_settings.name + '|' + str(min(values)) + '|' + str(max(values)) + '|' + str(statistics.pstdev(values)), flush=True)
`);
    report.bakes.push(name); persist();
  }
  await script('baked_sockets', `import bpy\n${socketsCode('baked')}`);
  save('baked-nodes.json', await invoke('blender_scene_query', { action: 'query', ...live, kind: 'nodes', includeUnmanaged: true, limit: 100 }));
  if (!evidenceOnly) {
    await capture('baked-cycles', 'CYCLES');
    await capture('baked-eevee', 'EEVEE');
  }
  }
  if (!resumeReimport) await script('select_export', `import bpy
for obj in bpy.context.selected_objects:
    obj.select_set(False)
for name in ${selectedRecipesPython}:
    bpy.data.objects['V7MaterialBall_' + name].select_set(True)
`);
  const glbPath = `${relative}/baked.glb`;
  if (!resumeReimport) report.export = await invoke('blender_project', { action: 'export', ...live, format: 'glb', path: glbPath, selectedOnly: true, embedTextures: true });
  await script('remove_exported_objects', `import bpy
for name in ${selectedRecipesPython}:
    bpy.data.objects.remove(bpy.data.objects['V7MaterialBall_' + name], do_unlink=True)
`);
  report.import = await invoke('blender_project', { action: 'import', ...live, format: 'glb', path: glbPath });
  await script('import_readback', `import bpy
import statistics
${socketsCode('reimported')}
for obj in bpy.context.scene.objects:
    if obj.name.startswith('V7MaterialBall_'):
        for mat in obj.data.materials:
            for node in mat.node_tree.nodes:
                if node.type == 'TEX_IMAGE':
                    image = node.image
                    source_name = image.name
                    recipe = obj.name.replace('V7MaterialBall_', '').split('.')[0]
                    channel = next((value for value in ('BASE_COLOR', 'ROUGHNESS', 'NORMAL') if value in source_name), None)
                    if recipe in ${selectedRecipesPython} and channel:
                        values = list(image.pixels)
                        for component in range(3):
                            pixels = values[component::64]
                            print('V7REIMPORTCOMP|' + recipe + '|' + channel + '|' + str(component) + '|' + str(tuple(image.size)) + '|' + image.colorspace_settings.name + '|' + str(min(pixels)) + '|' + str(max(pixels)) + '|' + str(statistics.pstdev(pixels)), flush=True)
                    image.name = 'V7MaterialImported_' + source_name
                    print('V7IMAGE|' + obj.name + '|' + mat.name + '|' + node.name + '|' + image.name + '|' + str(tuple(image.size)), flush=True)
`);
  save('reimported-nodes.json', await invoke('blender_scene_query', { action: 'query', ...live, kind: 'nodes', includeUnmanaged: true, limit: 100 }));
  if (!evidenceOnly) {
    await capture('reimported-cycles', 'CYCLES');
    await capture('reimported-eevee', 'EEVEE');
  }
  const glb = readFileSync(join(root, glbPath));
  assert.equal(glb.readUInt32LE(0), 0x46546c67);
  const gltf = JSON.parse(glb.subarray(20, 20 + glb.readUInt32LE(12)).toString('utf8'));
  report.glb = { path: glbPath, bytes: glb.length, materials: gltf.materials, images: gltf.images, textures: gltf.textures };
  report.pipelineExecuted = true;
  report.reimportPixelSampling = { stridePixels: 16, components: 'RGB', alphaExcluded: true };
}
try { if (!reportOnly) await main(); }
catch (error) { report.fatal = { code: error.code, message: error.message, details: error.details, stack: error.stack }; log(`FAIL ${error.stack}`); process.exitCode = 1; }
finally {
  if (live) {
    try {
      await script('cleanup', `import bpy
scene = bpy.context.scene
if scene.camera is not None and scene.camera.name.startswith('V7Material'):
    scene.camera = None
if scene.world is not None and scene.world.name.startswith('V7Material'):
    scene.world = None
for obj in list(bpy.data.objects):
    if obj.name.startswith('V7Material'):
        bpy.data.objects.remove(obj, do_unlink=True)
for blocks in (bpy.data.meshes, bpy.data.curves, bpy.data.materials, bpy.data.lights, bpy.data.cameras, bpy.data.worlds, bpy.data.images):
    for block in list(blocks):
        if block.name.startswith('V7Material'):
            blocks.remove(block)
assert not any(obj.name.startswith('V7Material') for obj in bpy.data.objects)
print('V7CLEAN|all prefixed objects and data removed', flush=True)
`);
      report.cleanup = await invoke('blender_scene_query', { action: 'query', ...live, kind: 'scene', includeUnmanaged: true, limit: 100 });
    } catch (error) { report.cleanupError = { message: error.message, code: error.code }; process.exitCode = 1; }
  }
  await viewport.dispose().catch(e => { report.disposeError = e.message; });
  await entry.dispose().catch(e => { report.entryDisposeError = e.message; });
  const text = readFileSync(join(out, 'runtime.stdout.log'), 'utf8');
  const socketRows = text.split(/\r?\n/).filter(s => s.includes('V7SOCKET|')).map(s => s.slice(s.indexOf('V7SOCKET|')).split('|').slice(1));
  report.socketRows = [...new Map(socketRows.map(row => [row.slice(0, 3).join('|'), row])).values()];
  report.imageRows = text.split(/\r?\n/).filter(s => s.includes('V7IMAGE|')).map(s => s.slice(s.indexOf('V7IMAGE|')).split('|').slice(1));
  report.bakeRows = text.split(/\r?\n/).filter(s => s.includes('V7BAKE|')).map(s => s.slice(s.indexOf('V7BAKE|')).split('|').slice(1));
  report.probeRows = text.split(/\r?\n/).filter(s => s.startsWith('V7PROBE|')).map(s => s.split('|').slice(1));
  report.evidenceOnly = evidenceOnly;
  if (report.runtime) delete report.runtime.internalToken;
  report.textureVarianceChecks = report.bakeRows.map(([recipe, channel, size, min, max, stddev]) => ({ recipe, channel, size, min: Number(min), max: Number(max), stddev: Number(stddev), status: Number(stddev) > 0.001 ? 'PASS' : 'FAIL' }));
  report.socketLosses = report.socketRows.filter(row => row[0] === 'original' && ['Metallic', 'Anisotropic', 'Coat Weight', 'Coat Roughness', 'Coat Normal', 'Sheen Weight', 'Sheen Roughness'].includes(row[2])).flatMap(original => {
    const baked = report.socketRows.find(row => row[0] === 'baked' && row[1] === original[1] && row[2] === original[2]);
    if (baked && original.slice(3).join('|') === baked.slice(3).join('|')) return [];
    return [{ material: original[1], socket: original[2], original: { value: original[3], linked: original[4], rampRange: original[5] }, baked: baked ? { value: baked[3], linked: baked[4] } : null }];
  });
  report.scalarPreservation = report.socketRows.filter(row => row[0] === 'original' && ['Metallic', 'Anisotropic', 'Coat Weight', 'Coat Roughness', 'Coat Normal', 'Sheen Weight', 'Sheen Roughness'].includes(row[2])).map(original => {
    const baked = report.socketRows.find(row => row[0] === 'baked' && row[1] === original[1] && row[2] === original[2]);
    const imported = report.socketRows.find(row => row[0] === 'reimported' && row[1].replace(/\.\d+$/, '') === original[1] && row[2] === original[2]);
    const equal = row => row && row.slice(3).join('|') === original.slice(3).join('|');
    const reimportedStatus = equal(imported) ? 'PASS' : original[2] === 'Metallic' && original[4] === 'False' && imported?.[4] === 'True' ? 'REPRESENTATION_CHANGED' : 'LOSS';
    return { material: original[1], socket: original[2], original: original.slice(3), baked: baked?.slice(3), reimported: imported?.slice(3), bakedStatus: equal(baked) ? 'PASS' : 'FAIL', reimportedStatus };
  });
  report.exportRepresentationChanges = report.scalarPreservation.filter(row => row.reimportedStatus === 'REPRESENTATION_CHANGED');
  report.exportLosses = report.scalarPreservation.filter(row => row.reimportedStatus === 'LOSS').map(row => ({ ...row, classification: 'GLB_EXPORT_LIMITATION' }));
  report.bakeComponentRows = text.split(/\r?\n/).filter(s => s.includes('V7BAKECOMP|')).map(s => s.slice(s.indexOf('V7BAKECOMP|')).split('|').slice(1));
  report.packedComponentRows = text.split(/\r?\n/).filter(s => s.includes('V7BAKEPACKCOMP|')).map(s => s.slice(s.indexOf('V7BAKEPACKCOMP|')).split('|').slice(1));
  report.graphRows = text.split(/\r?\n/).filter(s => s.includes('V7GRAPH|')).map(s => s.slice(s.indexOf('V7GRAPH|')).split('|').slice(1));
  report.bakeAcceptance = report.fatal ? 'FAIL' : report.socketLosses.length || report.textureVarianceChecks.filter(row => bakefixRecipes.includes(row.recipe)).some(row => row.status === 'FAIL') ? 'PARTIAL' : 'PASS';
  if (report.exportLosses.length) report.limitations.push('Native unbaked lobe graphs are retained after baking; glTF cannot encode arbitrary procedural Coat graphs. Reimport losses are listed separately in exportLosses. No additional bake channels requested.');
  report.acceptance = report.fatal ? 'FAIL' : report.bakeAcceptance === 'PARTIAL' || report.exportLosses.length ? 'PARTIAL' : 'PASS';
  if (report.acceptance === 'PARTIAL') process.exitCode = 2;
  persist(); log(`REPORT ${join(out, 'report.json')}`);
}
