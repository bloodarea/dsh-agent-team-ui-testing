"""Quick textured preview of tripo realistic body + head (front / 45)."""
import sys
sys.dont_write_bytecode = True

import math
import os
from pathlib import Path

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-realistic-materials-v3' / 'preview'
SRC = {'body': ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_realistic_body_meshopt.glb',
       'head': ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_head_meshopt.glb'}


def main():
    os.makedirs(OUT, exist_ok=True)
    for tag, p in SRC.items():
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(p))
        sc = bpy.context.scene
        sc.render.engine = 'BLENDER_EEVEE'; sc.eevee.taa_render_samples = 8
        sc.render.resolution_x = 540; sc.render.resolution_y = 960
        sc.render.film_transparent = True
        sc.view_settings.view_transform = 'Standard'
        sc.world = bpy.data.worlds.new('W'); sc.world.use_nodes = True
        sc.world.node_tree.nodes['Background'].inputs[0].default_value = (0.9, 0.9, 0.9, 1)
        cd = bpy.data.cameras.new('C'); cam = bpy.data.objects.new('C', cd)
        sc.collection.objects.link(cam); sc.camera = cam
        cd.type = 'ORTHO'; cd.ortho_scale = 1.05
        for role, off, en in (('K', (-1.2, -1.8, 1.2), 120.0), ('F', (1.4, -1.4, 0.5), 50.0)):
            ld = bpy.data.lights.new(role, 'AREA'); ld.energy = en; ld.size = 2.2
            l = bpy.data.objects.new(role, ld); sc.collection.objects.link(l); l.location = off
            l.rotation_euler = (Vector((0, 0, 0)) - Vector(off)).to_track_quat('-Z', 'Y').to_euler()
        for name, az in (('front', 90.0), ('45', 45.0)):
            a = math.radians(az)
            cam.location = (4 * math.sin(a), -4 * math.cos(a), 0.0)
            cam.rotation_euler = (Vector((0, 0, 0)) - cam.location).to_track_quat('-Z', 'Y').to_euler()
            sc.render.filepath = str(OUT / f'{tag}_{name}.png')
            bpy.ops.render.render(write_still=True)
    print('PREVIEW_OK')


if __name__ == '__main__':
    main()
