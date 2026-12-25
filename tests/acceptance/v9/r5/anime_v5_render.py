"""R5-03 v2 renders: front / 45 / side / face closeup, with and without the outline."""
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
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v5'
FRONT_AZ = 0.0


def look_at(o, t):
    o.rotation_euler = (Vector(t) - o.location).to_track_quat('-Z', 'Y').to_euler()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--outline', default='1')
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])

    bpy.ops.wm.open_mainfile(filepath=str(OUT / 'anime_npr_v5.blend'))
    sc = bpy.context.scene
    obj = [o for o in sc.objects if o.type == 'MESH' and not o.name.startswith(('OUTLINE', 'eye_highlight'))][0]
    hull = next((o for o in sc.objects if o.name.startswith('OUTLINE')), None)
    if hull is not None:
        hull.hide_render = (args.outline != '1')
    me = obj.data
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    M = np.array(obj.matrix_world)
    w = co @ M[:3, :3].T + M[:3, 3]
    lo, hi = w.min(0), w.max(0)
    ctr = (lo + hi) / 2
    H = float(hi[2] - lo[2])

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

    def shoot(tag, az_rel, scale, z_shift=0.0):
        a = math.radians(FRONT_AZ + az_rel)
        c = Vector((mid.x, mid.y, mid.z + z_shift))
        cam.location = (c.x + R * math.sin(a), c.y - R * math.cos(a), c.z)
        look_at(cam, c)
        cd.ortho_scale = scale
        sc.render.filepath = str(OUT / tag)
        bpy.ops.render.render(write_still=True)

    t = 'outline' if args.outline == '1' else 'nooutline'
    shoot(f'npr_{t}_front.png', 0.0, H * 1.10)
    shoot(f'npr_{t}_45.png', -45.0, H * 1.10)
    shoot(f'npr_{t}_side.png', -90.0, H * 1.10)
    head_z = float(hi[2]) - 0.07 * H
    shoot(f'npr_{t}_face.png', 0.0, 0.30 * H, z_shift=head_z - mid.z)
    shots = [f'npr_{t}_{v}.png' for v in ('front', '45', 'side', 'face')]
    (OUT / f'render_{t}.json').write_text(json.dumps({'shots': shots}, ensure_ascii=False, indent=2), encoding='utf-8')
    print('V2_RENDER_OK ' + t + ' ' + json.dumps(shots))


if __name__ == '__main__':
    main()



