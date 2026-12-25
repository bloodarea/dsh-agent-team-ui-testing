"""R5-02 head: render the zoned head (neutral + warm target light) and the zone map.

Same camera / same lights for both passes so the images are comparable.  Also exports
the zoned head to GLB and re-imports it to verify the material round-trip.

CLI:
  blender -b --factory-startup --python-exit-code 1 --python tripo_zones_render.py -- \
      --blend head_zones.blend --mode material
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
OUT = ROOT / 'tests/acceptance/runs/v9-r5-material-head-v1'   # overridden by --run
FRONT_AZ = 90.0     # the asset faces +X


def look_at(o, t):
    o.rotation_euler = (Vector(t) - o.location).to_track_quat('-Z', 'Y').to_euler()


def rot_off(off, az):
    """rotate a light offset (defined for a -Y facing model) into the +X facing frame."""
    a = math.radians(az - 0.0)
    x, y, z = off
    return (x * math.cos(a) + y * math.sin(a), -x * math.sin(a) + y * math.cos(a), z)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', default='material', choices=['material', 'zonemap'])
    ap.add_argument('--run', default='v9-r5-material-head-v1')
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])

    global OUT
    OUT = ROOT / 'tests/acceptance/runs' / args.run
    bpy.ops.wm.open_mainfile(filepath=str(OUT / 'head_zones.blend'))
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
    k = H / 1.7

    sc = bpy.context.scene
    sc.render.engine = 'BLENDER_EEVEE'
    sc.render.resolution_x = 1100
    sc.render.resolution_y = 1100
    sc.render.film_transparent = True
    sc.render.image_settings.file_format = 'PNG'
    sc.render.image_settings.color_mode = 'RGBA'
    sc.view_settings.view_transform = 'AgX'
    if sc.world is None:
        sc.world = bpy.data.worlds.new('W')
    sc.world.use_nodes = True
    sc.world.node_tree.nodes['Background'].inputs[0].default_value = (0.035, 0.036, 0.04, 1)

    cd = bpy.data.cameras.new('Cam')
    cam = bpy.data.objects.new('Cam', cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = 'ORTHO'
    R = 8.0 * k
    mid = Vector((float(ctr[0]), float(ctr[1]), float(ctr[2])))

    def rig(name, warm):
        ls = []
        base = [('Key', (-2.4, -3.4, 3.0), 300.0, 4.4),
                ('Fill', (2.4, -3.0, 2.2), 420.0, 3.6),
                ('Rim', (0.6, 2.6, 3.0), 300.0, 2.0)]
        for role, off, energy, size in base:
            ld = bpy.data.lights.new('.' + role, 'AREA')
            ld.energy = energy * k * k
            ld.size = size * k
            if warm and role == 'Key':
                ld.color = (1.0, 0.80, 0.60)
            elif warm and role == 'Fill':
                ld.color = (0.85, 0.90, 1.0)
            o = bpy.data.objects.new(role, ld)
            sc.collection.objects.link(o)
            ox, oy, oz = rot_off(off, FRONT_AZ)
            o.location = mid + Vector((ox * k, oy * k, oz * k))
            look_at(o, mid)
            ls.append(o)
        return ls

    def shoot(tag, az_rel, scale):
        a = math.radians(FRONT_AZ + az_rel)
        center = Vector((float(ctr[0]), float(ctr[1]), float(ctr[2])))
        cam.location = (center.x + R * math.sin(a), center.y - R * math.cos(a), center.z)
        look_at(cam, center)
        cd.ortho_scale = scale
        sc.render.filepath = str(OUT / tag)
        bpy.ops.render.render(write_still=True)

    shots = []
    if args.mode == 'zonemap':
        # replace slot materials IN PLACE: clearing me.materials would reset material_index
        FLAT = {'TZ_skin': (0.85, 0.62, 0.52), 'TZ_hair': (0.16, 0.08, 0.04),
                'TZ_frame': (0.02, 0.02, 0.03), 'TZ_lens': (0.20, 0.55, 0.90),
                'TZ_sclera': (0.97, 0.97, 0.95), 'TZ_iris': (0.60, 0.28, 0.05),
                'TZ_pupil': (0.0, 0.0, 0.0), 'TZ_lip': (0.80, 0.18, 0.22),
                'TZ_brow_lash': (0.06, 0.03, 0.02)}
        for i in range(len(me.materials)):
            old = me.materials[i]
            col = FLAT.get(old.name, (0.5, 0.5, 0.5))
            nm = bpy.data.materials.new('ZMAP_' + old.name)
            nm.use_nodes = True
            b = next(n for n in nm.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
            b.inputs['Base Color'].default_value = (*col, 1)
            b.inputs['Roughness'].default_value = 0.9
            b.inputs['Emission Color'].default_value = (*col, 1)
            b.inputs['Emission Strength'].default_value = 0.7
            me.materials[i] = nm
        for o in rig('neutral', False):
            pass
        shoot('zmap_front.png', 0.0, max(W, H) * 1.05)
        shoot('zmap_face.png', 0.0, 0.19 * 3.6)
        shots = ['zmap_front.png', 'zmap_face.png']
    else:
        for light in ('neutral', 'warm'):
            for o in [x for x in sc.objects if x.type == 'LIGHT']:
                bpy.data.objects.remove(o, do_unlink=True)
            rig(light, light == 'warm')
            shoot(f'mat_{light}_front.png', 0.0, max(W, H) * 1.05)
            shoot(f'mat_{light}_45.png', -45.0, max(W, H) * 1.05)
            shoot(f'mat_{light}_face.png', 0.0, 0.19 * 3.6)
            shots += [f'mat_{light}_front.png', f'mat_{light}_45.png', f'mat_{light}_face.png']
        # GLB export + re-import verification
        glb = OUT / 'head_zones.glb'
        for o in [x for x in sc.objects if x.type != 'MESH']:
            bpy.data.objects.remove(o, do_unlink=True)
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.export_scene.gltf(filepath=str(glb), export_format='GLB', use_selection=True)
        before = {'objects': 1, 'slots': [m.name for m in obj.data.materials],
                  'faces': len(obj.data.polygons)}
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(glb))
        objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
        after = {'objects': len(objs),
                 'slots': [m.name for m in objs[0].data.materials] if objs else [],
                 'faces': sum(len(o.data.polygons) for o in objs)}
        check = {'before': before, 'after': after,
                 'objects_match': before['objects'] == after['objects'],
                 'slot_count_match': len(before['slots']) == len(after['slots']),
                 'faces_match': before['faces'] == after['faces'],
                 'glb': str(glb.relative_to(ROOT))}
        (OUT / 'glb_roundtrip.json').write_text(json.dumps(check, ensure_ascii=False, indent=2), encoding='utf-8')
        print('GLB_ROUNDTRIP ' + json.dumps(check))
    (OUT / f'render_{args.mode}.json').write_text(json.dumps({'shots': shots, 'front_az': FRONT_AZ},
                                                             ensure_ascii=False, indent=2), encoding='utf-8')
    print('ZONES_RENDER_OK ' + json.dumps({'mode': args.mode, 'shots': shots}))


if __name__ == '__main__':
    main()


