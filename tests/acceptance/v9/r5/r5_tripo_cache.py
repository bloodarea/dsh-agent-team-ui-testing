"""Cache the Tripo preview head into the workspace: stats + .blend + 4 renders.

Run:
  blender -b --factory-startup --python r5_tripo_cache.py -- --glb PATH --out DIR
"""
import argparse
import json
import math
from pathlib import Path
import sys

sys.dont_write_bytecode = True
import bpy
from mathutils import Vector


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--glb', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    opt = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = opt.out.resolve()
    out.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(opt.glb.resolve()))
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    bpy.context.view_layer.update()

    lo = Vector((1e9,) * 3)
    hi = Vector((-1e9,) * 3)
    verts = faces = tris = 0
    for o in meshes:
        verts += len(o.data.vertices)
        faces += len(o.data.polygons)
        o.data.calc_loop_triangles()
        tris += len(o.data.loop_triangles)
        for c in o.bound_box:
            w = o.matrix_world @ Vector(c)
            for i in range(3):
                lo[i] = min(lo[i], w[i])
                hi[i] = max(hi[i], w[i])

    images = []
    for img in bpy.data.images:
        if img.size[0] and img.size[1]:
            images.append({'name': img.name, 'width': int(img.size[0]),
                           'height': int(img.size[1]), 'colorspace': img.colorspace_settings.name})
    materials = [{'name': m.name, 'useNodes': bool(m.use_nodes)} for m in bpy.data.materials]

    blend_path = out / 'tripo_head.blend'
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))

    # simple 4-view studio render
    center = (lo + hi) / 2
    radius = max((hi - lo).length / 2, 0.5)
    scene = bpy.context.scene
    scene.render.engine = 'BLENDER_EEVEE_NEXT' if 'BLENDER_EEVEE_NEXT' in {e.identifier for e in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items} else 'BLENDER_EEVEE'
    scene.render.resolution_x = 720
    scene.render.resolution_y = 1080
    scene.render.film_transparent = False

    world = bpy.data.worlds.new('W') if not scene.world else scene.world
    scene.world = world
    world.use_nodes = True
    world.node_tree.nodes['Background'].inputs[0].default_value = (0.05, 0.05, 0.06, 1)
    world.node_tree.nodes['Background'].inputs[1].default_value = 1.0

    for name, loc, energy in (('key', (2.2, -3.0, 3.0), 900), ('fill', (-3.0, -1.5, 1.2), 300), ('rim', (0, 3.0, 2.5), 500)):
        ld = bpy.data.lights.new(name, 'AREA')
        ld.energy = energy
        ld.size = 3.0
        lo_ = bpy.data.objects.new(name, ld)
        lo_.location = Vector(loc) * max(radius, 1.0) * 0.9 + center
        d = center - lo_.location
        lo_.rotation_euler = d.to_track_quat('-Z', 'Y').to_euler()
        scene.collection.objects.link(lo_)

    cam_data = bpy.data.cameras.new('Cam')
    cam_data.lens = 60
    cam = bpy.data.objects.new('Cam', cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam

    views = {
        'front': (0, 1),
        'three_quarter': (0.7, 0.7),
        'side': (1, 0),
        'back': (0, -1),
    }
    dist = radius * 3.0
    written = []
    for name, (dx, dy) in views.items():
        cam.location = center + Vector((dx, dy, 0.12)).normalized() * dist
        cam.rotation_euler = (center - cam.location).to_track_quat('-Z', 'Y').to_euler()
        scene.render.filepath = str(out / f'tripo_{name}.png')
        bpy.ops.render.render(write_still=True)
        written.append(f'tripo_{name}.png')

    stats = {
        'schema': 'v9_tripo_cache.v1',
        'source': 'tripo studio preview (meshopt glb, downloaded from signed asset URL)',
        'glbBytes': opt.glb.stat().st_size,
        'objects': len(meshes),
        'vertices': verts,
        'faces': faces,
        'triangles': tris,
        'bbox': {'min': [round(v, 4) for v in lo], 'max': [round(v, 4) for v in hi]},
        'materials': materials,
        'images': images,
        'blend': blend_path.name,
        'renders': written,
    }
    (out / 'tripo_cache.json').write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding='utf-8')
    print('TRIPO_CACHE_OK', verts, faces, len(images))


if __name__ == '__main__':
    main()
