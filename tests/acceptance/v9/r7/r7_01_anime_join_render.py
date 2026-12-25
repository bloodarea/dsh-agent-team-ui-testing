"""Render SHA-pinned working copies at the formal cameras and neck reverse/side views.

Run Blender CPU Cycles to avoid the observed Vulkan driver crash. Material backface
culling is also applied through a camera-backface transparency shader in Cycles.
The in-memory changes are render-only. Never save the source blend.
"""
import hashlib
import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector

src, manifest, out, engine = sys.argv[sys.argv.index('--') + 1:]
src, manifest, out = map(Path, (src, manifest, out))
out.mkdir(parents=True, exist_ok=False)
reference = json.loads(manifest.read_text(encoding='utf8'))
with src.open('rb') as fp:
    sha = hashlib.file_digest(fp, 'sha256').hexdigest()
bpy.ops.wm.open_mainfile(filepath=str(src.resolve()), load_ui=False, use_scripts=False)
scene = bpy.context.scene
scene.render.engine = engine
if engine == 'CYCLES':
    scene.cycles.device = 'CPU'
    scene.cycles.samples = 12
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 3
    scene.cycles.transparent_max_bounces = 8
    scene.cycles.seed = 0
    # The EEVEE source has material backface culling enabled. Reproduce it for
    # camera rays; leave indirect light and shadow visibility otherwise intact.
    for mat in bpy.data.materials:
        if not mat.use_nodes or not mat.use_backface_culling:
            continue
        tree = mat.node_tree
        output = next(n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL' and n.is_active_output)
        link = output.inputs['Surface'].links[0]
        surface = link.from_socket
        tree.links.remove(link)
        geo = tree.nodes.new('ShaderNodeNewGeometry')
        light = tree.nodes.new('ShaderNodeLightPath')
        product = tree.nodes.new('ShaderNodeMath')
        product.operation = 'MULTIPLY'
        tree.links.new(geo.outputs['Backfacing'], product.inputs[0])
        tree.links.new(light.outputs['Is Camera Ray'], product.inputs[1])
        transparent = tree.nodes.new('ShaderNodeBsdfTransparent')
        mix = tree.nodes.new('ShaderNodeMixShader')
        tree.links.new(product.outputs[0], mix.inputs[0])
        tree.links.new(surface, mix.inputs[1])
        tree.links.new(transparent.outputs[0], mix.inputs[2])
        tree.links.new(mix.outputs[0], output.inputs['Surface'])
else:
    scene.eevee.taa_render_samples = 24
scene.render.resolution_x = scene.render.resolution_y = 1024
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = 'PNG'
scene.render.image_settings.color_mode = 'RGB'
scene.render.film_transparent = False
scene.render.use_persistent_data = False
scene.view_settings.view_transform = 'AgX'
scene.view_settings.look = 'None'
scene.world.use_nodes = True
background = scene.world.node_tree.nodes.get('Background')
background.inputs[0].default_value = reference['render']['world_background_rgba']
background.inputs[1].default_value = reference['render']['world_strength']
for obj in list(scene.objects):
    if obj.type in {'LIGHT', 'CAMERA'}:
        bpy.data.objects.remove(obj, do_unlink=True)
for lamp in reference['lights']['lamps']:
    data = bpy.data.lights.new(lamp['role'], 'SUN')
    data.energy = lamp['irradiance_w_m2']
    data.angle = lamp['angle_rad']
    data.color = lamp['color_rgb']
    obj = bpy.data.objects.new(lamp['role'], data)
    scene.collection.objects.link(obj)
    obj.location = lamp['location']
    obj.rotation_euler = (Vector(lamp['target']) - obj.location).to_track_quat('-Z', 'Y').to_euler()
cam = bpy.data.objects.new('Review', bpy.data.cameras.new('Review'))
scene.collection.objects.link(cam)
scene.camera = cam
cam.data.clip_start = reference['cameraClip']['clip_start']
cam.data.clip_end = reference['cameraClip']['clip_end']
neck = next(x for x in reference['cameras'] if x['view'] == 'neck_closeup')
face = next(x for x in reference['cameras'] if x['view'] == 'face_closeup')
shots = [neck, face]
for label, direction in [('neck_back', (-1, 0, 0)), ('neck_left', (0, 1, 0)), ('neck_right', (0, -1, 0))]:
    target = Vector(neck['target'])
    location = target + Vector(direction) * neck['distance']
    shots.append(dict(neck, view=label, location=list(location)))
# Tight view of whole breastpin, with room for surrounding garment.
shots.append(dict(neck, view='brooch_closeup', location=[.30, 0, .310], target=[0, 0, .310]))
clay = bpy.data.materials.new('ReviewClay')
clay.use_nodes = True
bsdf = clay.node_tree.nodes.get('Principled BSDF')
bsdf.inputs['Base Color'].default_value = reference['clay']['baseColorLinear']
bsdf.inputs['Roughness'].default_value = reference['clay']['roughness']
bsdf.inputs['Metallic'].default_value = 0
# Clay override historically does not cull backfaces.
result = {'sha256': sha, 'source': str(src), 'engine': engine, 'samples': 12 if engine == 'CYCLES' else 24, 'shots': []}
for shot in shots:
    cam.location = shot['location']
    cam.rotation_euler = (Vector(shot['target']) - cam.location).to_track_quat('-Z', 'Y').to_euler()
    cam.data.lens = shot['lens_mm']
    cam.data.sensor_width = shot['sensor_width_mm']
    for mode in ('tex', 'clay'):
        bpy.context.view_layer.material_override = clay if mode == 'clay' else None
        scene.render.filepath = str(out / f"{shot['view']}_{mode}.png")
        print('START', scene.render.filepath, flush=True)
        bpy.ops.render.render(write_still=True)
        path = Path(scene.render.filepath)
        with path.open('rb') as fp:
            result['shots'].append({'camera': shot, 'mode': mode, 'path': path.name, 'sha256': hashlib.file_digest(fp, 'sha256').hexdigest()})
        (out/'manifest.partial.json').write_text(json.dumps(result, indent=2), encoding='utf8')
print('RENDER_OK', len(result['shots']), flush=True)
