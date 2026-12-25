"""R5-03 v8: quick textured preview of the new tripo anime body (4 views)."""
import sys
sys.dont_write_bytecode = True

import math
from pathlib import Path

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v8'
SRC = ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_anime_body_meshopt.glb'


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(SRC))
    sc = bpy.context.scene
    sc.render.engine = 'BLENDER_EEVEE'
    sc.eevee.taa_render_samples = 8
    sc.render.resolution_x = 540
    sc.render.resolution_y = 960
    sc.render.film_transparent = True
    sc.view_settings.view_transform = 'Standard'
    sc.world = bpy.data.worlds.new('W'); sc.world.use_nodes = True
    sc.world.node_tree.nodes['Background'].inputs[0].default_value = (0.9, 0.9, 0.9, 1)
    cd = bpy.data.cameras.new('C'); cam = bpy.data.objects.new('C', cd)
    sc.collection.objects.link(cam); sc.camera = cam
    cd.type = 'ORTHO'; cd.ortho_scale = 1.05
    for role, off, en, sz in (('K', (-1.2, -1.8, 1.2), 120.0, 2.2), ('F', (1.4, -1.4, 0.5), 50.0, 2.4)):
        ld = bpy.data.lights.new(role, 'AREA'); ld.energy = en; ld.size = sz
        l = bpy.data.objects.new(role, ld); sc.collection.objects.link(l)
        l.location = off
        l.rotation_euler = (Vector((0, 0, 0)) - Vector(off)).to_track_quat('-Z', 'Y').to_euler()
    for name, az in (('front', 90.0), ('45', 45.0), ('side', 0.0), ('back', -90.0)):
        a = math.radians(az)
        cam.location = (4 * math.sin(a), -4 * math.cos(a), 0.0)
        cam.rotation_euler = (Vector((0, 0, 0)) - cam.location).to_track_quat('-Z', 'Y').to_euler()
        sc.render.filepath = str(OUT / 'preview' / f'{name}.png')
        import os
        os.makedirs(OUT / 'preview', exist_ok=True)
        bpy.ops.render.render(write_still=True)
    print('PREVIEW_OK')


if __name__ == '__main__':
    main()

