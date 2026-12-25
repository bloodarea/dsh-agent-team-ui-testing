"""R5-03 anime NPR renders: front / 45 / side / face closeup, with and without the outline."""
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
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v1'
FRONT_AZ = 0.0          # the anime head looks down -Y


def look_at(o, t):
    o.rotation_euler = (Vector(t) - o.location).to_track_quat('-Z', 'Y').to_euler()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--outline', default='1')
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])

    bpy.ops.wm.open_mainfile(filepath=str(OUT / 'anime_npr.blend'))
    sc = bpy.context.scene
    obj = [o for o in sc.objects if o.type == 'MESH' and not o.name.startswith('OUTLINE')][0]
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
    k = H / 1.7

    sc.render.engine = 'BLENDER_EEVEE'
    sc.render.resolution_x = 1080
    sc.render.resolution_y = 1080
    sc.render.film_transparent = False
    sc.render.image_settings.file_format = 'PNG'
    sc.view_settings.view_transform = 'Standard'      # NPR: no filmic roll-off
    if sc.world is None:
        sc.world = bpy.data.worlds.new('W')
    sc.world.use_nodes = True
    sc.world.node_tree.nodes['Background'].inputs[0].default_value = (0.93, 0.93, 0.93, 1)
    sc.world.node_tree.nodes['Background'].inputs[1].default_value = 1.0

    cd = bpy.data.cameras.new('Cam')
    cam = bpy.data.objects.new('Cam', cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = 'ORTHO'
    R = 8.0 * k
    mid = Vector((float(ctr[0]), float(ctr[1]), float(ctr[2])))

    for role, off, energy, size in (('Key', (-2.2, -3.2, 2.8), 420.0, 3.0),
                                    ('Fill', (2.4, -2.6, 1.8), 220.0, 3.2)):
        ld = bpy.data.lights.new('.' + role, 'AREA')
        ld.energy = energy * k * k
        ld.size = size * k
        o = bpy.data.objects.new(role, ld)
        sc.collection.objects.link(o)
        o.location = mid + Vector((off[0] * k, off[1] * k, off[2] * k))
        look_at(o, mid)

    def shoot(tag, az_rel, scale, z_shift=0.0):
        a = math.radians(FRONT_AZ + az_rel)
        c = Vector((mid.x, mid.y, mid.z + z_shift))
        cam.location = (c.x + R * math.sin(a), c.y - R * math.cos(a), c.z)
        look_at(cam, c)
        cd.ortho_scale = scale
        sc.render.filepath = str(OUT / tag)
        bpy.ops.render.render(write_still=True)

    tag = 'outline' if args.outline == '1' else 'nooutline'
    shots = []
    shoot(f'npr_{tag}_front.png', 0.0, max(hi[0] - lo[0], H) * 1.12)
    shoot(f'npr_{tag}_45.png', -45.0, max(hi[0] - lo[0], H) * 1.12)
    shoot(f'npr_{tag}_side.png', -90.0, max(hi[0] - lo[0], H) * 1.12)
    shoot(f'npr_{tag}_face.png', 0.0, 0.62, z_shift=0.12)
    shots = [f'npr_{tag}_{v}.png' for v in ('front', '45', 'side', 'face')]
    (OUT / f'render_{tag}.json').write_text(json.dumps({'shots': shots, 'outline': args.outline == '1'},
                                                       ensure_ascii=False, indent=2), encoding='utf-8')
    print('NPR_RENDER_OK ' + tag + ' ' + json.dumps(shots))


if __name__ == '__main__':
    main()
