"""R8-02 real selected-to-active Cycles CPU bake, head-region working copy.

All geometry is in world meters. Source crop matches the all-vertices head
scope of r8_02_uv_stats. An alternate already aligned low object can be
appended via --low-blend / --low-object. Original input is never saved.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sys
import time
import traceback

import bpy
from mathutils import Vector
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from r8_02_dump import get, image_row, material_row


def stage(message):
    print(f'R8-02 {message}', flush=True)


def save_json(path, obj):
    path.write_text(json.dumps(obj, indent=2, allow_nan=False), encoding='utf-8')


def clear_selection(active, *selected):
    bpy.ops.object.select_all(action='DESELECT')
    for ob in (active, *selected):
        ob.hide_set(False)
        ob.select_set(True)
    bpy.context.view_layer.objects.active = active


def make_head(source, chin, name):
    mesh = source.data
    mesh.calc_loop_triangles()
    tris = get(mesh.loop_triangles, 'vertices', (len(mesh.loop_triangles), 3), np.int32)
    tri_loops = get(mesh.loop_triangles, 'loops', tris.shape, np.int32)
    tri_faces = get(mesh.loop_triangles, 'polygon_index', len(tris), np.int32)
    co = get(mesh.vertices, 'co', (len(mesh.vertices), 3), np.float32)
    transform = np.array(source.matrix_world, dtype=np.float32)
    co = co @ transform[:3, :3].T + transform[:3, 3]
    mask = np.all(co[tris, 2] >= chin, axis=1)
    if not np.any(mask):
        raise ValueError(f'{source.name}: source has no triangles above z={chin}')
    selected = tris[mask]
    vertices, remapped = np.unique(selected.ravel(), return_inverse=True)
    uv = None
    if mesh.uv_layers.active:
        original_uv = get(mesh.uv_layers.active.uv, 'vector', (len(mesh.loops), 2), np.float32)
        uv = original_uv[tri_loops[mask]]
    faces = tri_faces[mask]
    material_indices = get(mesh.polygons, 'material_index', len(mesh.polygons), np.int32)[faces]
    smooth = get(mesh.polygons, 'use_smooth', len(mesh.polygons), np.bool_)[faces]
    out_mesh = bpy.data.meshes.new(name)
    out_mesh.vertices.add(len(vertices))
    out_mesh.vertices.foreach_set('co', co[vertices].ravel())
    out_mesh.loops.add(len(selected) * 3)
    out_mesh.loops.foreach_set('vertex_index', remapped.astype(np.int32))
    out_mesh.polygons.add(len(selected))
    out_mesh.polygons.foreach_set('loop_start', np.arange(0, len(selected) * 3, 3, dtype=np.int32))
    out_mesh.polygons.foreach_set('use_smooth', smooth)
    out_mesh.update(calc_edges=True)
    if uv is not None:
        layer = out_mesh.uv_layers.new(name=mesh.uv_layers.active.name)
        layer.uv.foreach_set('vector', uv.ravel())
    for material in mesh.materials:
        out_mesh.materials.append(material)
    out_mesh.polygons.foreach_set('material_index', material_indices)
    out_mesh.update()
    ob = bpy.data.objects.new(name, out_mesh)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def mesh_from_atlas(root):
    co, faces, uv = (np.load(root / f'{key}.npy') for key in ('co', 'faces', 'uv'))
    mesh = bpy.data.meshes.new('Atlas low head')
    mesh.vertices.add(len(co))
    mesh.vertices.foreach_set('co', co.ravel())
    mesh.loops.add(len(faces) * 3)
    mesh.loops.foreach_set('vertex_index', faces.ravel())
    mesh.polygons.add(len(faces))
    mesh.polygons.foreach_set('loop_start', np.arange(0, len(faces) * 3, 3, dtype=np.int32))
    mesh.polygons.foreach_set('use_smooth', np.ones(len(faces), np.bool_))
    mesh.update(calc_edges=True)
    layer = mesh.uv_layers.new(name='BakeUV')
    layer.uv.foreach_set('vector', uv.ravel())
    mesh.update()
    changed = mesh.validate(verbose=True, clean_customdata=False)
    if changed or len(mesh.polygons) != len(faces):
        raise RuntimeError('Atlas low mesh changed during Blender validation; cannot trust loop UV mapping')
    ob = bpy.data.objects.new('LOW_HEAD', mesh)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def dump_low(ob, dest, chin):
    dest.mkdir(parents=True, exist_ok=True)
    mesh = ob.data
    prefix = 'mesh00'
    count = len(mesh.polygons)
    if not np.all(get(mesh.polygons, 'loop_total', count, np.int32) == 3):
        raise RuntimeError('low mesh must be triangulated')
    co = get(mesh.vertices, 'co', (len(mesh.vertices), 3), np.float32)
    arrays = {'co': co, 'verts': get(mesh.loops, 'vertex_index', (count, 3), np.int32),
              'edges': get(mesh.loops, 'edge_index', (count, 3), np.int32),
              'material': get(mesh.polygons, 'material_index', count, np.int32),
              'seams': get(mesh.edges, 'use_seam', len(mesh.edges), np.bool_)}
    for key, arr in arrays.items():
        np.save(dest / f'{prefix}_{key}.npy', arr)
    layers = []
    for i, layer in enumerate(mesh.uv_layers):
        path = f'{prefix}_uv{i:02d}.npy'
        np.save(dest / path, get(layer.uv, 'vector', (count, 3, 2), np.float32))
        layers.append({'name': layer.name, 'path': path, 'active': layer.active,
                       'activeRender': layer.active_render})
    mats = [m for m in mesh.materials if m]
    images = {n.image.name: n.image for m in mats if m.use_nodes for n in m.node_tree.nodes
              if n.type == 'TEX_IMAGE' and n.image}
    obj = {'name': ob.name, 'prefix': prefix, 'vertices': len(co), 'faces': count,
           'edges': len(mesh.edges), 'worldBounds': [co.min(axis=0).tolist(), co.max(axis=0).tolist()],
           'materialSlots': [m.name if m else None for m in mesh.materials], 'uvLayers': layers}
    save_json(dest / 'manifest.json', {'input': 'working low mesh', 'sha256': None, 'chinZ': None,
              'objects': [obj], 'images': [image_row(i) for i in images.values()],
              'materials': [material_row(m) for m in mats]})


@contextmanager
def emission_source(materials, mode):
    """Temporarily replace the surface with an existing base-color/ORM or white output."""
    changes = []
    try:
        for mat in materials:
            tree = mat.node_tree
            output = next(n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL' and n.is_active_output)
            bsdf = next(n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED')
            old = output.inputs['Surface'].links[0].from_socket
            emit = tree.nodes.new('ShaderNodeEmission')
            changes.append((tree, output, old, emit))
            if mode == 'BaseColor':
                base = bsdf.inputs['Base Color']
                if base.is_linked:
                    tree.links.new(base.links[0].from_socket, emit.inputs['Color'])
                else:
                    emit.inputs['Color'].default_value = base.default_value
            elif mode == 'ORM':
                node = next(n for n in tree.nodes if n.type == 'TEX_IMAGE' and n.image
                            and 'ORM' in n.image.name.upper())
                tree.links.new(node.outputs['Color'], emit.inputs['Color'])
            else:
                emit.inputs['Color'].default_value = (1, 1, 1, 1)
            tree.links.new(emit.outputs['Emission'], output.inputs['Surface'])
        yield
    finally:
        for tree, output, old, emit in changes:
            tree.nodes.remove(emit)
            tree.links.new(old, output.inputs['Surface'])


def make_image(mode, size):
    image = bpy.data.images.new(f'R8_{mode}', width=size, height=size, alpha=True, float_buffer=False)
    image.colorspace_settings.name = 'sRGB' if mode == 'BaseColor' else 'Non-Color'
    image.generated_color = (0, 0, 0, 0)
    return image


def image_pixels(image):
    width, height = image.size
    arr = np.empty((height, width, 4), dtype=np.float32)
    image.pixels.foreach_get(arr.ravel())
    return np.ascontiguousarray(arr[::-1])


def bake_modes(high, low, material, args, report):
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = args.samples
    scene.cycles.seed = 0
    scene.cycles.use_denoising = False
    scene.render.threads_mode = 'FIXED'
    scene.render.threads = 4
    settings = scene.render.bake
    settings.use_selected_to_active = True
    settings.use_clear = True
    settings.use_cage = False
    settings.cage_extrusion = args.extrusion
    settings.max_ray_distance = args.ray_distance
    settings.margin_type = 'EXTEND'
    settings.normal_space = 'TANGENT'
    settings.normal_r = 'POS_X'
    settings.normal_g = 'POS_Y'
    settings.normal_b = 'POS_Z'
    report['settings'] = {'engine': scene.render.engine, 'device': scene.cycles.device,
                          'samples': scene.cycles.samples, 'threads': scene.render.threads,
                          'marginPixels': args.margin, 'marginType': settings.margin_type,
                          'selectedToActive': settings.use_selected_to_active,
                          'useCage': settings.use_cage, 'cageObject': None,
                          'cageExtrusionMeters': settings.cage_extrusion,
                          'maxRayDistanceMeters': settings.max_ray_distance,
                          'normalSpace': settings.normal_space, 'normalSwizzle': ['POS_X', 'POS_Y', 'POS_Z'],
                          'size': [args.size, args.size], 'aoScope': 'isolated high SKIN head (no other parts)'}
    tree = material.node_tree
    node = tree.nodes.new('ShaderNodeTexImage')
    mats = [m for m in high.data.materials if m]
    baked = {}
    modes = [('Normal', 'NORMAL'), ('AO', 'AO'), ('BaseColor', 'EMIT'), ('ORM', 'EMIT'), ('HitMask', 'EMIT')]
    for mode, bake_type in modes:
        stage(f'bake {mode}')
        started = time.monotonic()
        image = make_image(mode, args.size)
        node.image = image
        for n in tree.nodes:
            n.select = False
        node.select = True
        tree.nodes.active = node
        settings.margin = 0 if mode == 'HitMask' else args.margin
        high.hide_render = False
        low.hide_render = False
        clear_selection(low, high)
        entry = {'mode': mode, 'bakeType': bake_type, 'image': image.name,
                 'colorspace': image.colorspace_settings.name, 'floatBuffer': image.is_float,
                 'marginPixels': settings.margin, 'status': 'running'}
        report['bakes'].append(entry)
        save_json(args.output / 'bake-parameters.json', report)
        try:
            if bake_type == 'EMIT':
                with emission_source(mats, mode):
                    result = bpy.ops.object.bake(type=bake_type)
            else:
                result = bpy.ops.object.bake(type=bake_type)
            entry['operatorResult'] = sorted(result)
            if 'FINISHED' not in result:
                raise RuntimeError(f'bake result {result}')
            entry['status'] = 'finished'
        except Exception as exc:
            entry['status'] = 'failed'
            entry['error'] = repr(exc)
            traceback.print_exc()
        pixels = image_pixels(image)
        entry['bufferRange'] = [float(pixels.min()), float(pixels.max())]
        entry['nonzeroRgbPixels'] = int(np.any(pixels[:, :, :3] > 0, axis=2).sum())
        np.save(args.output / f'{mode}.npy', pixels)
        image.filepath_raw = str(args.output / f'{mode}.png')
        image.file_format = 'PNG'
        image.save()
        entry['seconds'] = time.monotonic() - started
        entry['png'] = image.filepath_raw
        entry['pngSha256'] = hashlib.file_digest(Path(image.filepath_raw).open('rb'), 'sha256').hexdigest()
        baked[mode] = image
        save_json(args.output / 'bake-parameters.json', report)
    tree.nodes.remove(node)
    return baked


def setup_baked_material(material, images):
    tree = material.node_tree
    bsdf = next(n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED')
    textures = {}
    for mode in ('Normal', 'AO', 'BaseColor', 'ORM'):
        node = tree.nodes.new('ShaderNodeTexImage')
        node.label = mode
        node.name = f'Baked {mode}'
        node.image = images[mode]
        textures[mode] = node
    tree.links.new(textures['BaseColor'].outputs['Color'], bsdf.inputs['Base Color'])
    normal = tree.nodes.new('ShaderNodeNormalMap')
    normal.space = 'TANGENT'
    tree.links.new(textures['Normal'].outputs['Color'], normal.inputs['Color'])
    tree.links.new(normal.outputs['Normal'], bsdf.inputs['Normal'])
    split = tree.nodes.new('ShaderNodeSeparateColor')
    tree.links.new(textures['ORM'].outputs['Color'], split.inputs['Color'])
    tree.links.new(split.outputs['Green'], bsdf.inputs['Roughness'])
    tree.links.new(split.outputs['Blue'], bsdf.inputs['Metallic'])
    # Blender's glTF exporter recognizes this node group for a separate occlusion channel.
    group = bpy.data.node_groups.new('glTF Material Output', 'ShaderNodeTree')
    group.interface.new_socket(name='Occlusion', in_out='INPUT', socket_type='NodeSocketFloat')
    node = tree.nodes.new('ShaderNodeGroup')
    node.node_tree = group
    tree.links.new(textures['AO'].outputs['Color'], node.inputs['Occlusion'])


def compare_renders(high, low, args, report):
    scene = bpy.context.scene
    bounds = np.asarray([tuple(high.matrix_world @ Vector(corner)) for corner in high.bound_box])
    center = Vector(tuple((bounds.min(axis=0) + bounds.max(axis=0)) / 2))
    side = float((bounds.max(axis=0) - bounds.min(axis=0)).max())
    camera_data = bpy.data.cameras.new('Comparison camera')
    camera = bpy.data.objects.new('Comparison camera', camera_data)
    scene.collection.objects.link(camera)
    camera.location = center + Vector((0.65, 0.0, 0.0))
    camera.rotation_euler = (center - camera.location).to_track_quat('-Z', 'Y').to_euler()
    camera_data.type = 'ORTHO'
    camera_data.ortho_scale = side / 0.72
    scene.camera = camera
    lamps = []
    for label, direction, power in [('key', (4, -3, 4), 2.5), ('fill', (3, 4, 1), 0.9),
                                    ('rim', (-4, 1, 3), 1.2)]:
        lamp_data = bpy.data.lights.new(f'Comparison {label}', 'SUN')
        lamp_data.energy = power
        lamp_data.angle = 0.12
        lamp = bpy.data.objects.new(f'Comparison {label}', lamp_data)
        scene.collection.objects.link(lamp)
        lamp.rotation_euler = (-Vector(direction)).to_track_quat('-Z', 'Y').to_euler()
        lamps.append({'name': lamp.name, 'rotationEuler': list(lamp.rotation_euler), 'energy': power, 'angle': lamp_data.angle})
    scene.world = bpy.data.worlds.new('Comparison world')
    scene.world.use_nodes = True
    scene.world.node_tree.nodes['Background'].inputs['Color'].default_value = (0.3, 0.3, 0.3, 1)
    scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value = 0.4
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.exposure = 0
    scene.view_settings.gamma = 1
    scene.cycles.samples = args.render_samples
    scene.cycles.use_denoising = True
    scene.render.resolution_x = scene.render.resolution_y = args.render_size
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    scene.render.film_transparent = True
    report['comparison'] = {'engine': scene.render.engine, 'device': scene.cycles.device,
                            'size': [args.render_size, args.render_size], 'samples': scene.cycles.samples,
                            'seed': scene.cycles.seed, 'denoise': scene.cycles.use_denoising,
                            'viewTransform': scene.view_settings.view_transform, 'look': scene.view_settings.look,
                            'orthographicScale': camera_data.ortho_scale, 'cameraLocation': list(camera.location),
                            'cameraRotationEuler': list(camera.rotation_euler), 'target': list(center),
                            'worldStrength': 0.4, 'worldColor': [0.3, 0.3, 0.3], 'lights': lamps,
                            'scope': 'isolated SKIN head; source with original material, low with baked material',
                            'renderTimesSeconds': {}}
    for label, ob, hidden in [('high', high, low), ('low', low, high)]:
        stage(f'render {label}')
        ob.hide_render = False
        hidden.hide_render = True
        scene.render.filepath = str(args.output / f'{label}.png')
        started = time.monotonic()
        bpy.ops.render.render(write_still=True)
        report['comparison']['renderTimesSeconds'][label] = time.monotonic() - started
        save_json(args.output / 'bake-parameters.json', report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--chin', type=float, required=True)
    parser.add_argument('--high-object', default='SKIN')
    parser.add_argument('--low-blend', type=Path)
    parser.add_argument('--low-object', default='SKIN')
    parser.add_argument('--preserve-low-uv', action='store_true', help='preserve UVs on the supplied alternate low object')
    parser.add_argument('--low-atlas', type=Path, help='cleaned, precomputed world-space low geometry and loop UVs from r8_02_xatlas.py')
    parser.add_argument('--target-faces', type=int, default=24000)
    parser.add_argument('--size', type=int, default=1024)
    parser.add_argument('--samples', type=int, default=16)
    parser.add_argument('--margin', type=int, default=8)
    parser.add_argument('--extrusion', type=float, default=.0025)
    parser.add_argument('--ray-distance', type=float, default=.008)
    parser.add_argument('--render-size', type=int, default=640)
    parser.add_argument('--render-samples', type=int, default=16)
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    args.output.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    with args.source.open('rb') as source:
        source_hash = hashlib.file_digest(source, 'sha256').hexdigest()
    report = {'source': str(args.source), 'sourceSha256': source_hash, 'blender': bpy.app.version_string,
              'chinZ': args.chin, 'scope': 'triangles with all world vertices at/above chinZ', 'bakes': []}
    try:
        bpy.ops.wm.open_mainfile(filepath=str(args.source), load_ui=False, use_scripts=False)
        source = bpy.data.objects[args.high_object]
        high = make_head(source, args.chin, 'HIGH_HEAD')
        report['high'] = {'faces': len(high.data.polygons), 'vertices': len(high.data.vertices),
                          'materialSlots': [m.name for m in high.data.materials],
                          'sourceCustomNormals': source.data.has_custom_normals,
                          'sourceObject': source.name}
        stage(f'high head {report["high"]}')
        for ob in list(bpy.context.scene.objects):
            if ob != high:
                bpy.data.objects.remove(ob, do_unlink=True)
        for mesh in list(bpy.data.meshes):
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
        if args.low_atlas:
            low = mesh_from_atlas(args.low_atlas)
            report['lowSource'] = {'type': 'validated decimated low head arrays with external atlas',
                                   'atlasDirectory': str(args.low_atlas),
                                   'atlas': json.loads((args.low_atlas / 'atlas.json').read_text(encoding='utf-8'))}
        elif args.low_blend:
            with bpy.data.libraries.load(str(args.low_blend), link=False) as (available, loaded):
                if args.low_object not in available.objects:
                    raise ValueError(f'low object {args.low_object} absent')
                loaded.objects = [args.low_object]
            candidate = loaded.objects[0]
            bpy.context.scene.collection.objects.link(candidate)
            low = make_head(candidate, args.chin, 'LOW_HEAD')
            bpy.data.objects.remove(candidate, do_unlink=True)
            report['lowSource'] = {'type': 'external aligned mesh cropped and triangulated',
                                   'file': str(args.low_blend), 'object': args.low_object}
        else:
            low = high.copy()
            low.data = high.data.copy()
            low.name = 'LOW_HEAD'
            bpy.context.scene.collection.objects.link(low)
            clear_selection(low)
            mod = low.modifiers.new('Head decimation', 'DECIMATE')
            mod.decimate_type = 'COLLAPSE'
            mod.ratio = min(1.0, args.target_faces / len(high.data.polygons))
            mod.use_collapse_triangulate = True
            stage(f'decimate ratio={mod.ratio}')
            t = time.monotonic()
            bpy.ops.object.modifier_apply(modifier=mod.name)
            report['lowSource'] = {'type': 'Blender Decimate collapse of same cropped high source',
                                   'targetFaces': args.target_faces, 'seconds': time.monotonic() - t}
        report['low'] = {'faces': len(low.data.polygons), 'vertices': len(low.data.vertices)}
        stage(f'low head {report["low"]}')
        if not args.low_atlas and not args.preserve_low_uv:
            dump_low(low, args.output / 'low-before-uv', args.chin)
            for layer in list(low.data.uv_layers):
                low.data.uv_layers.remove(layer)
            low.data.uv_layers.new(name='BakeUV')
            clear_selection(low)
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.uv.smart_project(angle_limit=1.151917306, island_margin=.006, margin_method='FRACTION',
                                     area_weight=0.2, correct_aspect=False, scale_to_bounds=True)
            bpy.ops.object.mode_set(mode='OBJECT')
            report['uv'] = {'method': 'Smart UV Project then packing', 'angleLimitDegrees': 66.0,
                            'marginFraction': .006, 'areaWeight': .2, 'targetLayer': 'BakeUV'}
        else:
            report['uv'] = {'method': ('external validated chart and pack, exact loop mapping checked' if args.low_atlas
                                       else 'preserved UV chart of explicitly supplied low blend object'),
                            'targetLayer': 'BakeUV'}
        for edge in low.data.edges:
            edge.use_seam = False
        for face in low.data.polygons:
            face.use_smooth = True
        material = bpy.data.materials.new('R8 baked head')
        material.use_nodes = True
        low.data.materials.clear()
        low.data.materials.append(material)
        low.data.polygons.foreach_set('material_index', np.zeros(len(low.data.polygons), dtype=np.int32))
        baked = bake_modes(high, low, material, args, report)
        setup_baked_material(material, baked)
        dump_low(low, args.output / 'low-after-uv', args.chin)
        # Dump actual material graph's image refs on the object that will be exported.
        material_dump = material_row(material)
        for row in material_dump['nodes']:
            if row.get('image'):
                image = bpy.data.images[row['image']]
                row['image'] = {'name': image.name, 'filepath': image.filepath_raw,
                                'colorspace': image.colorspace_settings.name, 'size': list(image.size)}
        save_json(args.output / 'material-nodes.json', {'schema': 'material_nodes.v1',
                  'source': 'actual baked low object material graph', 'materials': [material_dump]})
        clear_selection(low)
        stage('export GLB')
        result = bpy.ops.export_scene.gltf(filepath=str(args.output / 'baked-low.glb'),
                                           export_format='GLB', use_selection=True, export_image_format='AUTO')
        report['glbExportResult'] = sorted(result)
        save_json(args.output / 'bake-parameters.json', report)
        compare_renders(high, low, args, report)
        bpy.ops.wm.save_as_mainfile(filepath=str(args.output / 'baked-head-comparison.blend'),
                                    compress=True)
        report['scriptFinished'] = True
    except BaseException as exc:
        report['fatalError'] = repr(exc)
        raise
    finally:
        report['elapsedSeconds'] = time.monotonic() - started
        save_json(args.output / 'bake-parameters.json', report)


if __name__ == '__main__':
    main()
