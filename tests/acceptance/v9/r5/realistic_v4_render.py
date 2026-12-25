"""R5-02 v3 renders: neutral light + target light x front/45/side/face (body & head)."""
import sys
sys.dont_write_bytecode = True

import json
import math
from pathlib import Path

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-realistic-materials-v4'


def look_at(o, t):
    o.rotation_euler = (Vector(t) - o.location).to_track_quat('-Z', 'Y').to_euler()


def setup_lights(sc, kind, mid):
    for o in list(sc.objects):
        if o.type == 'LIGHT':
            bpy.data.objects.remove(o, do_unlink=True)
    if kind == 'neutral':
        sc.world.node_tree.nodes['Background'].inputs[0].default_value = (0.55, 0.55, 0.55, 1)
        spec = [('K', (-2.0, -2.8, 2.4), 380.0, (1, 1, 1)), ('F', (2.2, -2.4, 1.2), 200.0, (1, 1, 1)),
                ('R', (0.4, 2.4, 2.2), 220.0, (1, 1, 1))]
    else:
        sc.world.node_tree.nodes['Background'].inputs[0].default_value = (0.10, 0.09, 0.11, 1)
        spec = [('K', (-2.0, -2.8, 2.4), 420.0, (1.0, 0.82, 0.64)),
                ('F', (2.2, -2.4, 1.2), 160.0, (0.72, 0.84, 1.0)),
                ('R', (0.4, 2.4, 2.2), 260.0, (1.0, 0.9, 0.8))]
    for role, off, en, col in spec:
        ld = bpy.data.lights.new(role, 'AREA')
        ld.energy = en; ld.size = 2.6; ld.color = col
        o = bpy.data.objects.new(role, ld)
        sc.collection.objects.link(o)
        o.location = (mid.x + off[0], mid.y + off[1], mid.z + off[2])
        look_at(o, mid)


def main():
    for tag in ('body', 'head'):
        bpy.ops.wm.open_mainfile(filepath=str(OUT / f'realistic_v4_{tag}.blend'))
        sc = bpy.context.scene
        obj = [o for o in sc.objects if o.type == 'MESH'][0]
        me = obj.data
        sc.render.engine = 'BLENDER_EEVEE'
        sc.eevee.taa_render_samples = 16
        sc.render.resolution_x = 1080
        sc.render.resolution_y = 1080
        sc.render.film_transparent = False
        sc.view_settings.view_transform = 'Filmic' if False else 'Standard'
        if sc.world is None:
            sc.world = bpy.data.worlds.new('W')
        sc.world.use_nodes = True
        cd = bpy.data.cameras.new('C'); cam = bpy.data.objects.new('C', cd)
        sc.collection.objects.link(cam); sc.camera = cam
        cd.type = 'ORTHO'

        import numpy as np
        co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get('co', co)
        co = co.reshape(-1, 3)
        M = np.array(obj.matrix_world)
        w = co @ M[:3, :3].T + M[:3, 3]
        lo, hi = w.min(0), w.max(0)
        H = float(hi[2] - lo[2])
        mid = Vector(((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2))

        if tag == 'body':
            face_c = Vector((mid.x, mid.y, lo[2] + 0.905 * H)); face_ortho = 0.30
        else:
            face_c = Vector((mid.x, mid.y, lo[2] + 0.80 * H)); face_ortho = 0.46

        for light in ('neutral', 'target'):
            setup_lights(sc, light, mid)
            for vname, az, scale, c in (
                    ('front', 90.0, H * 1.05, mid),
                    ('45', 45.0, H * 1.05, mid),
                    ('side', 0.0, H * 1.05, mid),
                    ('face', 90.0, face_ortho, face_c)):
                a = math.radians(az)
                cam.location = (c.x + 6 * math.sin(a), c.y - 6 * math.cos(a), c.z)
                look_at(cam, c)
                cd.ortho_scale = scale
                sc.render.filepath = str(OUT / f'{tag}_{light}_{vname}.png')
                bpy.ops.render.render(write_still=True)
        print('RENDER_OK', tag)


if __name__ == '__main__':
    main()

