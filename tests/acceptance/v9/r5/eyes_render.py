"""R5 eyes experiment - step 3: render the rebuilt eyes (gray + coloured) and compare.

Opens runs/v9-r5-eyes-v1/<style>/head_eyes.blend and renders, from one fixed camera:
  eye_view_{front,oblique}      - the rebuilt head with the coloured eyes
  eye_view_gray_{front,oblique} - the same head with every material replaced by gray

azimuth: -28 deg (realistic) / -40 deg (anime) = nose towards frame RIGHT, which is the
direction of the user's oblique plates (see head-gen-v2 evidence, view_convention).

CLI:
  blender -b --factory-startup --python-exit-code 1 --python eyes_render.py -- --style realistic
"""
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
OUT = ROOT / 'tests/acceptance/runs/v9-r5-eyes-v1'
AZ = {'realistic': -28.0, 'anime': -40.0}


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--style', required=True)
    ap.add_argument('--res', type=int, default=900)
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])

    out = OUT / args.style
    blend = out / 'head_eyes.blend'
    bpy.ops.wm.open_mainfile(filepath=str(blend))

    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    co_all = []
    for o in meshes:
        n = len(o.data.vertices)
        c = np.empty(n * 3)
        o.data.vertices.foreach_get('co', c)
        c = c.reshape(-1, 3)
        M = np.array(o.matrix_world)
        co_all.append(c @ M[:3, :3].T + M[:3, 3])
    co = np.vstack(co_all)
    lo, hi = co.min(axis=0), co.max(axis=0)
    ctr = (lo + hi) / 2
    H = float(hi[2] - lo[2])
    W = float(hi[0] - lo[0])
    # NOTE: do not translate anything (the glTF root empty would desync the new eye
    # objects); the camera is simply aimed at the bust centre in the original frame.

    sc = bpy.context.scene
    sc.render.engine = 'BLENDER_EEVEE'
    sc.render.resolution_x = args.res
    sc.render.resolution_y = args.res
    sc.render.film_transparent = True
    sc.render.image_settings.file_format = 'PNG'
    sc.render.image_settings.color_mode = 'RGBA'
    sc.view_settings.view_transform = 'AgX'
    if sc.world is None:
        sc.world = bpy.data.worlds.new('W')
    sc.world.use_nodes = True
    sc.world.node_tree.nodes['Background'].inputs[0].default_value = (0.045, 0.046, 0.05, 1)

    Hm = max(H, W)
    k = Hm / 1.7
    mid = Vector((float(ctr[0]), float(ctr[1]), float(ctr[2])))
    for role, pos, energy in [('Key', (-2.4 * k, -3.4 * k, 3.0 * k), 460 * k * k),
                              ('Fill', (2.4 * k, -3.0 * k, 2.2 * k), 230 * k * k),
                              ('Rim', (0.6 * k, 2.6 * k, 3.0 * k), 300 * k * k)]:
        ld = bpy.data.lights.new('L.' + role, 'AREA')
        ld.energy, ld.size = energy, 2.0 * k
        o = bpy.data.objects.new('L.' + role, ld)
        sc.collection.objects.link(o)
        o.location = mid + Vector(pos)
        look_at(o, mid)

    cd = bpy.data.cameras.new('Cam')
    cam = bpy.data.objects.new('Cam', cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = 'ORTHO'
    cd.ortho_scale = Hm * 1.05
    R = 8.0 * k

    shots = {}

    def shoot(tag, az):
        a = math.radians(az)
        center = mid
        cam.location = (center.x + R * math.sin(a), center.y - R * math.cos(a), center.z)
        look_at(cam, center)
        sc.render.filepath = str(out / f'{tag}.png')
        bpy.ops.render.render(write_still=True)
        shots[tag] = f'{tag}.png'

    shoot('eye_view_front', 0.0)
    shoot('eye_view_oblique', AZ[args.style])

    # gray pass: swap every material for flat gray
    gray = bpy.data.materials.new('GrayPass')
    gray.use_nodes = True
    b = next(n for n in gray.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (0.6, 0.59, 0.57, 1)
    b.inputs['Roughness'].default_value = 0.5
    for o in meshes:
        o.data.materials.clear()
        o.data.materials.append(gray)
        for p in o.data.polygons:
            p.use_smooth = True
    shoot('eye_view_gray_front', 0.0)
    shoot('eye_view_gray_oblique', AZ[args.style])

    (out / 'render.json').write_text(json.dumps({'style': args.style, 'shots': shots,
                                                 'az_oblique': AZ[args.style]}, indent=2), encoding='utf-8')
    print('EYES_RENDER_OK ' + json.dumps({'style': args.style, 'shots': list(shots)}))


if __name__ == '__main__':
    main()
