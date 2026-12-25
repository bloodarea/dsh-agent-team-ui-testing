"""R5-03 v6 renders: front / 45 / side / face closeup (head-framed) + zone map, with/without outline."""
import sys
sys.dont_write_bytecode = True

import argparse
import json
import math
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v7'
FRONT_AZ = 0.0
FLAT = {'NPR_hair': (0.92, 0.40, 0.10), 'NPR_skin': (1.0, 0.84, 0.74), 'NPR_sclera': (0.99, 0.99, 0.99),
        'NPR_iris': (0.62, 0.36, 0.10), 'NPR_pupil': (0.05, 0.04, 0.05), 'NPR_lip': (0.86, 0.32, 0.34),
        'NPR_brow': (0.30, 0.12, 0.07), 'NPR_flower': (0.98, 0.72, 0.14), 'NPR_ribbon': (0.09, 0.08, 0.09),
        'NPR_dress': (0.90, 0.88, 0.84), 'NPR_boots': (0.16, 0.11, 0.09)}


def look_at(o, t):
    o.rotation_euler = (Vector(t) - o.location).to_track_quat('-Z', 'Y').to_euler()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--outline', default='1')
    ap.add_argument('--mode', default='render', choices=['render', 'zonemap'])
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])

    bpy.ops.wm.open_mainfile(filepath=str(OUT / 'anime_npr_v7.blend'))
    sc = bpy.context.scene
    obj = [o for o in sc.objects if o.type == 'MESH' and not o.name.startswith(('OUTLINE', 'eye_highlight'))][0]
    hull = next((o for o in sc.objects if o.name.startswith('OUTLINE')), None)
    me = obj.data
    if args.mode == 'zonemap':
        if hull is not None:
            hull.hide_render = True
        for i in range(len(me.materials)):
            old = me.materials[i]
            col = FLAT.get(old.name, (0.5, 0.5, 0.5))
            nm = bpy.data.materials.new('Z_' + old.name)
            nm.use_nodes = True
            b = next(n for n in nm.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
            b.inputs['Base Color'].default_value = (*col, 1)
            b.inputs['Emission Color'].default_value = (*col, 1)
            b.inputs['Emission Strength'].default_value = 0.8
            me.materials[i] = nm
    elif hull is not None:
        hull.hide_render = (args.outline != '1')

    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    M = np.array(obj.matrix_world)
    w = co @ M[:3, :3].T + M[:3, 3]
    lo, hi = w.min(0), w.max(0)
    ctr = (lo + hi) / 2
    H = float(hi[2] - lo[2])
    head_h = 0.175 * H
    head_z0 = float(hi[2]) - head_h

    sc.render.engine = 'BLENDER_EEVEE'
    sc.render.resolution_x = 1080
    sc.render.resolution_y = 1080
    sc.render.film_transparent = False
    sc.render.image_settings.file_format = 'PNG'
    sc.view_settings.view_transform = 'Standard'
    if sc.world is None:
        sc.world = bpy.data.worlds.new('W')
    sc.world.use_nodes = True
    sc.world.node_tree.nodes['Background'].inputs[0].default_value = (0.93, 0.93, 0.93, 1)

    cd = bpy.data.cameras.new('Cam')
    cam = bpy.data.objects.new('Cam', cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = 'ORTHO'
    R = 8.0
    mid = Vector((float(ctr[0]), float(ctr[1]), float(ctr[2])))
    for role, off, en, sz in (('Key', (-2.2, -3.2, 2.8), 420.0, 3.0), ('Fill', (2.4, -2.6, 1.8), 220.0, 3.2)):
        ld = bpy.data.lights.new('.' + role, 'AREA')
        ld.energy = en
        ld.size = sz
        o = bpy.data.objects.new(role, ld)
        sc.collection.objects.link(o)
        o.location = (mid.x + off[0], mid.y + off[1], mid.z + off[2])
        look_at(o, mid)

    def shoot(tag, az_rel, scale, zc):
        a = math.radians(FRONT_AZ + az_rel)
        c = Vector((mid.x, mid.y, zc))
        cam.location = (c.x + R * math.sin(a), c.y - R * math.cos(a), c.z)
        look_at(cam, c)
        cd.ortho_scale = scale
        sc.render.filepath = str(OUT / tag)
        bpy.ops.render.render(write_still=True)

    if args.mode == 'zonemap':
        shoot('zmap_front.png', 0.0, H * 1.08, mid.z)
        shoot('zmap_face.png', 0.0, 0.95 * head_h, head_z0 + 0.55 * head_h)
        print('V6_ZMAP_OK')
        return
    t = 'outline' if args.outline == '1' else 'nooutline'
    shoot(f'npr_{t}_front.png', 0.0, H * 1.08, mid.z)
    shoot(f'npr_{t}_45.png', -45.0, H * 1.08, mid.z)
    shoot(f'npr_{t}_side.png', -90.0, H * 1.08, mid.z)
    shoot(f'npr_{t}_face.png', 0.0, 0.95 * head_h, head_z0 + 0.55 * head_h)
    print('V6_RENDER_OK ' + t)


if __name__ == '__main__':
    main()

