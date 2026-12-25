"""R8-03 read-only face diagnostics. Use R7-04 framing, separate each pass.

The UV EXR is a data pass, not a photographic comparison. R/G encode the
actual active UV map, B encodes material ID. Source images are copied from
packed bytes. Emission is linked to the original base-color socket so any
upstream texture/vector mapping remains intact.
"""
import argparse
import json
import os
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'r7'))
import r7_04_capture as cap


def inspect_materials(objs, out):
    materials = sorted({slot.material for ob in objs for slot in ob.material_slots
                        if slot.material}, key=lambda m: m.name)
    images = {}
    graph = []
    for material in materials:
        tree = material.node_tree
        nodes = []
        for node in tree.nodes:
            elem = {'name': node.name, 'type': node.type}
            if node.type == 'TEX_IMAGE' and node.image:
                image = node.image
                elem.update(image=image.name, interpolation=node.interpolation,
                            extension=node.extension)
                if image.name not in images:
                    info = {'name': image.name, 'size': list(image.size),
                            'colorspace': image.colorspace_settings.name,
                            'packed': bool(image.packed_file), 'filepath': image.filepath}
                    if image.packed_file and 'Color_' in image.name:
                        raw = image.packed_file.data
                        image_path = out / (image.name + '.packed')
                        image_path.write_bytes(raw)
                        info.update(packedFile=str(image_path), packedSha256=cap.sha256_file(image_path))
                    images[image.name] = info
            nodes.append(elem)
        links = [{'from': [link.from_node.name, link.from_socket.name],
                  'to': [link.to_node.name, link.to_socket.name]} for link in tree.links]
        graph.append({'name': material.name, 'nodes': nodes, 'links': links,
                      'backfaceCulling': material.use_backface_culling})
    objects = []
    for ob in objs:
        me = ob.data
        values = np.empty(len(me.polygons), np.int32)
        me.polygons.foreach_get('material_index', values)
        objects.append({'name': ob.name, 'faces': len(values),
                        'materialSlots': [s.material.name if s.material else None for s in ob.material_slots],
                        'slotFaceCounts': np.bincount(values).tolist(),
                        'uvLayers': [u.name for u in me.uv_layers],
                        'activeUV': me.uv_layers.active.name if me.uv_layers.active else None,
                        'modifiers': [{'name': m.name, 'type': m.type} for m in ob.modifiers]})
    return materials, {'materials': graph, 'images': list(images.values()), 'objects': objects}


def emission(material, mode, color=None, material_code=None):
    tree = material.node_tree
    output = next(n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL' and n.is_active_output)
    surface = output.inputs['Surface']
    prior = surface.links[0].from_socket
    emit = tree.nodes.new('ShaderNodeEmission')
    added = [emit]
    if mode == 'unlit':
        bsdf = next((n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        if bsdf is not None:
            base = bsdf.inputs['Base Color']
            if base.is_linked:
                tree.links.new(base.links[0].from_socket, emit.inputs['Color'])
            else:
                emit.inputs['Color'].default_value = base.default_value
        else:
            emit.inputs['Color'].default_value = material.diffuse_color
    elif mode == 'matid':
        emit.inputs['Color'].default_value = color
    elif mode == 'uv':
        tex = tree.nodes.new('ShaderNodeTexCoord')
        sep = tree.nodes.new('ShaderNodeSeparateXYZ')
        comb = tree.nodes.new('ShaderNodeCombineXYZ')
        added.extend([tex, sep, comb])
        tree.links.new(tex.outputs['UV'], sep.inputs[0])
        tree.links.new(sep.outputs['X'], comb.inputs['X'])
        tree.links.new(sep.outputs['Y'], comb.inputs['Y'])
        comb.inputs['Z'].default_value = material_code
        tree.links.new(comb.outputs[0], emit.inputs['Color'])
    tree.links.new(emit.outputs[0], surface)
    return tree, surface, prior, added


def restore(states):
    for tree, surface, prior, added in states:
        for n in added:
            tree.nodes.remove(n)
        tree.links.new(prior, surface)


def configure(manifest, label):
    scene = bpy.context.scene
    render = cap.setup_render(scene, 1024, 24, 0)
    scene.camera = None
    scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1
    scene.render.use_border = False
    bpy.context.view_layer.material_override = None
    ref = json.loads(manifest.read_text(encoding='utf-8'))
    lo, hi, _ = cap.world_bbox(cap.mesh_objects())
    plans, bbox = cap.plan_views(lo, hi, cap.VIEW_ORDER_ALL,
                                 tuple(ref['bbox']['face_band_fraction_from_bottom']),
                                 neck_band=tuple(ref['bbox']['neck_band_fraction_from_bottom']))
    reference = cap.match_framing(manifest, label, plans, bbox, render)
    cam = cap.ensure_camera(scene, plans[0]['clip_end'])
    lights = cap.ensure_lights(scene, ref['bbox']['bbox_center'], cap.scene_radius(lo, hi), 1.6)
    return scene, cam, plans, {'cameraReference': reference, 'render': render, 'lights': lights}


def camera(cam, plan):
    cam.location = Vector(plan['location'])
    cap.look_at(cam, plan['target'])
    cam.data.lens = plan['lens_mm']


def render_pass(scene, cam, plan, filename, data=False):
    camera(cam, plan)
    scene.render.filepath = str(filename)
    if data:
        scene.render.image_settings.file_format = 'OPEN_EXR'
        scene.render.image_settings.color_mode = 'RGB'
        scene.render.image_settings.color_depth = '32'
    else:
        scene.render.image_settings.file_format = 'PNG'
        scene.render.image_settings.color_mode = 'RGB'
        scene.render.image_settings.color_depth = '8'
    bpy.ops.render.render(write_still=True)
    if data:
        im = bpy.data.images.load(str(filename), check_existing=False)
        w, h = im.size
        pix = np.empty(w * h * 4, np.float32)
        im.pixels.foreach_get(pix)
        np.save(filename.with_suffix('.npy'), pix.reshape(h, w, 4)[::-1, :, :3].copy())
        bpy.data.images.remove(im)
    return {'file': filename.name, 'sha256': cap.sha256_file(filename), 'camera': plan}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--blend', type=Path, required=True)
    ap.add_argument('--expected-sha', required=True)
    ap.add_argument('--match-manifest', type=Path, required=True)
    ap.add_argument('--label', required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--passes', default='unlit,matid,uv')
    ap.add_argument('--views', default='face_closeup')
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    assert cap.sha256_file(args.blend) == args.expected_sha
    bpy.ops.wm.open_mainfile(filepath=str(args.blend), load_ui=False, use_scripts=False)
    bpy.context.view_layer.update()
    scene, cam, plans, meta = configure(args.match_manifest, args.label)
    objs = cap.mesh_objects()
    materials, inventory = inspect_materials(objs, args.out)
    tags = ['tex', 'clay', 'unlit', 'matid', 'uv']
    requested = args.passes.split(',')
    assert set(requested) <= set(tags)
    colors = [(1., 0., 0., 1.), (0., 1., 0., 1.), (0., 0., 1., 1.),
              (1., 1., 0., 1.), (1., 0., 1., 1.), (0., 1., 1., 1.)]
    color_ids = {}
    for i, mat in enumerate(materials):
        color_ids[mat.name] = {'linearRgb': list(colors[i % len(colors)]),
                               'uvCode': (i+1)/(len(materials)+1)}
    rec = {**meta, 'source': str(args.blend), 'sourceSha256': args.expected_sha,
           'inventory': inventory, 'materialIds': color_ids, 'files': []}
    report = args.out / 'probe.json'
    def save_report():
        report.write_text(json.dumps(rec, indent=2), encoding='utf-8')
    save_report()
    for tag in requested:
        states = []
        clay_saved = None
        scene.view_settings.view_transform = 'Standard' if tag in ('unlit', 'matid') else 'AgX'
        if tag == 'uv':
            scene.view_settings.view_transform = 'Raw'
        if tag == 'clay':
            _, clay_saved = cap.apply_clay(objs)
        if tag in ('unlit', 'matid', 'uv'):
            for mat in materials:
                values = color_ids[mat.name]
                states.append(emission(mat, tag, values['linearRgb'], values['uvCode']))
        try:
            for plan in plans:
                if plan['view'] not in args.views.split(','):
                    continue
                suffix = '.exr' if tag == 'uv' else '.png'
                rec['files'].append(render_pass(scene, cam, plan, args.out/f'{plan["view"]}_{tag}{suffix}',
                                                data=tag == 'uv'))
                save_report()
        finally:
            if states:
                restore(states)
            if clay_saved:
                cap.restore_materials(clay_saved)
    assert cap.sha256_file(args.blend) == args.expected_sha
    rec['sourceAfterSha256'] = args.expected_sha
    save_report()
    print('R8-03_PROBE_OK', flush=True)
    os._exit(0)


if __name__ == '__main__':
    main()
