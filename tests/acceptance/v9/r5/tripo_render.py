"""R5 target inspection - Tripo head renders (clay + textured).

stage=probe : one ortho front render (textured) + camera parameters in JSON, used to
              locate the eyes in image space (second pass converts px -> model space).
stage=final : clay pass and textured pass, views front / +-45 / side(-90) / back / face
              closeup framed by the measured eye centres + IPD.

Fixed rig (recorded in the JSON): 3-point area lights, ortho camera, ortho_scale =
max(W, H) * 1.05, film_transparent, AgX, EEVEE.

CLI:
  blender -b --factory-startup --python-exit-code 1 --python tripo_render.py -- --stage probe
  blender -b --factory-startup --python-exit-code 1 --python tripo_render.py -- --stage final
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
SRC = ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_head.blend'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-tripo-inspect-v1'


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def setup(res):
    obj = [o for o in bpy.context.scene.objects if o.type == 'MESH'][0]
    me = obj.data
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    M = np.array(obj.matrix_world)
    w = co @ M[:3, :3].T + M[:3, 3]
    lo, hi = w.min(axis=0), w.max(axis=0)
    ctr = (lo + hi) / 2.0
    H = float(hi[2] - lo[2])
    W = float(hi[0] - lo[0])

    sc = bpy.context.scene
    sc.render.engine = 'BLENDER_EEVEE'
    sc.render.resolution_x = res
    sc.render.resolution_y = res
    sc.render.film_transparent = True
    sc.render.image_settings.file_format = 'PNG'
    sc.render.image_settings.color_mode = 'RGBA'
    sc.view_settings.view_transform = 'AgX'
    if sc.world is None:
        sc.world = bpy.data.worlds.new('W')
    sc.world.use_nodes = True
    sc.world.node_tree.nodes['Background'].inputs[0].default_value = (0.045, 0.046, 0.05, 1)

    k = H / 1.7
    mid = Vector((float(ctr[0]), float(ctr[1]), float(ctr[2])))
    lights = []
    for role, pos, energy, size in [('Key', (-2.4 * k, -3.4 * k, 3.0 * k), 460 * k * k, 2.0 * k),
                                    ('Fill', (2.4 * k, -3.0 * k, 2.2 * k), 230 * k * k, 2.4 * k),
                                    ('Rim', (0.6 * k, 2.6 * k, 3.0 * k), 300 * k * k, 2.0 * k)]:
        ld = bpy.data.lights.new('L.' + role, 'AREA')
        ld.energy, ld.size = energy, size
        o = bpy.data.objects.new('L.' + role, ld)
        sc.collection.objects.link(o)
        o.location = mid + Vector(pos)
        look_at(o, mid)
        lights.append({'name': role, 'pos': [round(float(v), 4) for v in o.location],
                       'energy_W': round(float(energy), 1), 'size': round(float(size), 3)})

    cd = bpy.data.cameras.new('Cam')
    cam = bpy.data.objects.new('Cam', cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = 'ORTHO'
    cd.ortho_scale = max(W, H) * 1.05
    cd.clip_start, cd.clip_end = 0.01, 100.0
    return obj, {'bbox': [[round(float(v), 4) for v in lo], [round(float(v), 4) for v in hi]],
                 'center': [round(float(v), 4) for v in ctr],
                 'size': [round(float(v), 4) for v in (hi - lo)],
                 'ortho_scale': round(float(cd.ortho_scale), 4),
                 'resolution': [res, res],
                 'lights': lights,
                 'engine': 'BLENDER_EEVEE', 'view_transform': 'AgX', 'film_transparent': True}


def place_cam(cam, center, dist, az_deg):
    a = math.radians(az_deg)
    cam.location = (center[0] + dist * math.sin(a), center[1] - dist * math.cos(a), center[2])
    look_at(cam, center)


def gray_mat():
    m = bpy.data.materials.new('Clay')
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (0.62, 0.61, 0.59, 1)
    b.inputs['Roughness'].default_value = 0.52
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', required=True, choices=['probe', 'final'])
    ap.add_argument('--front-az', type=float, default=90.0, help='asset yaw that puts the face towards the camera')
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])

    OUT.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(SRC))

    if args.stage == 'probe':
        obj, rig = setup(1200)
        sc = bpy.context.scene
        cam = sc.camera
        rig['stage'] = 'probe'
        place_cam(cam, rig['center'], 4.0, args.front_az)
        rig['front_az'] = args.front_az
        sc.render.filepath = str(OUT / 'probe_front.png')
        bpy.ops.render.render(write_still=True)
        (OUT / 'probe_rig.json').write_text(json.dumps(rig, ensure_ascii=False, indent=2), encoding='utf-8')
        print('TRIPO_PROBE_OK ' + json.dumps({'ortho_scale': rig['ortho_scale'], 'center': rig['center'],
                                             'size': rig['size']}))
        return

    obj, rig = setup(1100)
    anchored = json.loads((OUT / 'eye_anchors.json').read_text(encoding='utf-8')) if (OUT / 'eye_anchors.json').exists() else None
    sc = bpy.context.scene
    cam = sc.camera
    ctr = rig['center']
    H = rig['size'][2]
    dist = 4.0

    fa = args.front_az
    # side is chosen as fa-90 so the nose points to frame RIGHT (matches the user side plate)
    views = [('front', fa), ('p45', fa + 45.0), ('m45', fa - 45.0), ('m25', fa - 25.0), ('side', fa - 90.0), ('back', fa + 180.0)]
    shots = {}
    cam.data.ortho_scale = max(rig['size'][0], H) * 1.05
    for tag, az in views:
        place_cam(cam, ctr, dist, az)
        sc.render.filepath = str(OUT / f'tex_{tag}.png')
        bpy.ops.render.render(write_still=True)
        shots['tex_' + tag] = f'tex_{tag}.png'

    # face closeup: eye centres + IPD (never frames the top of the head)
    if anchored:
        ipd = float(anchored['eyes']['ipd_model'])
        ez = float(anchored['eyes']['eye_center_model'][2])
        ex = float(anchored['eyes']['eye_center_model'][0])
        ey = float(anchored['eyes']['eye_center_model'][1])
        cam.data.ortho_scale = ipd * 1.90
        center = (ex, ey, ez - ipd * 0.10)
        place_cam(cam, center, dist, args.front_az)
        sc.render.filepath = str(OUT / 'tex_face_closeup.png')
        bpy.ops.render.render(write_still=True)
        shots['tex_face_closeup'] = 'tex_face_closeup.png'
        rig['face_closeup'] = {'ortho_scale': round(float(cam.data.ortho_scale), 4),
                               'center': [round(float(v), 4) for v in center],
                               'rule': 'ortho_scale = 1.70 * IPD, centred 0.20*IPD below the eye line (chin..hairline, crown excluded)'}

    # clay pass
    clay = gray_mat()
    obj.data.materials.clear()
    obj.data.materials.append(clay)
    for p in obj.data.polygons:
        pass
    cam.data.ortho_scale = max(rig['size'][0], H) * 1.05
    for tag, az in views:
        place_cam(cam, ctr, dist, az)
        sc.render.filepath = str(OUT / f'clay_{tag}.png')
        bpy.ops.render.render(write_still=True)
        shots['clay_' + tag] = f'clay_{tag}.png'
    if anchored:
        ipd = float(anchored['eyes']['ipd_model'])
        ez = float(anchored['eyes']['eye_center_model'][2])
        cam.data.ortho_scale = ipd * 1.90
        place_cam(cam, (float(anchored['eyes']['eye_center_model'][0]), float(anchored['eyes']['eye_center_model'][1]),
                        ez - ipd * 0.10), dist, args.front_az)
        sc.render.filepath = str(OUT / 'clay_face_closeup.png')
        bpy.ops.render.render(write_still=True)
        shots['clay_face_closeup'] = 'clay_face_closeup.png'

    rig['stage'] = 'final'
    rig['front_az'] = args.front_az
    rig['shots'] = shots
    (OUT / 'render_rig.json').write_text(json.dumps(rig, ensure_ascii=False, indent=2), encoding='utf-8')
    print('TRIPO_RENDER_OK ' + json.dumps({'shots': list(shots)}))


if __name__ == '__main__':
    main()





