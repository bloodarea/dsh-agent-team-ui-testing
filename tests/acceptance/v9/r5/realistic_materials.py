"""R5-02: realistic material layering — categories, two lighting sets, GLB round-trip.

Run:
  blender -b --factory-startup --python-exit-code 1 --python realistic_materials.py -- \
      --blend tests/acceptance/runs/v9-realistic-I04/candidate.blend \
      --out tests/acceptance/runs/v9-r5-realistic-materials-v1
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))

import bpy
from mathutils import Vector


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def classify(name):
    if name.startswith('Skin.'):
        return '皮肤'
    if name in ('Cloth.CardiganBurgundy', 'Cloth.ShirtWhite'):
        return '针织/上衣'
    if name.startswith('Cloth.Denim'):
        return '牛仔'
    if name.startswith('Cloth.Boot'):
        return '皮革(靴)'
    if name.startswith('Cloth.Tights'):
        return '丝袜(织物)'
    if name.startswith('Cloth.Belt'):
        return '辅料(腰带)'
    if name.startswith('Glasses'):
        return '眼镜'
    if name.startswith('Metal.'):
        return '金属'
    if name.startswith('Hair'):
        return '头发'
    if name.startswith('Eyes'):
        return '眼睛'
    if name.startswith('Face'):
        return '面部细节'
    return '其他'


def material_row(m):
    bsdf = None
    if m.use_nodes:
        for n in m.node_tree.nodes:
            if n.type == 'BSDF_PRINCIPLED':
                bsdf = n
                break
    if bsdf is None:
        return {'name': m.name, 'category': classify(m.name), 'principled': False}
    bc = bsdf.inputs['Base Color'].default_value[:3]
    return {'name': m.name, 'category': classify(m.name), 'principled': True,
            'baseColorLinear': [round(c, 4) for c in bc],
            'roughness': round(float(bsdf.inputs['Roughness'].default_value), 3),
            'metallic': round(float(bsdf.inputs['Metallic'].default_value), 3)}


def set_lights(scene, mode):
    table = {
        'neutral': {'Studio.Key': (420, (1.0, 1.0, 1.0)),
                    'Studio.Fill': (220, (1.0, 1.0, 1.0)),
                    'Studio.Rim': (300, (1.0, 1.0, 1.0))},
        'target': {'Studio.Key': (520, (1.0, 0.82, 0.62)),
                   'Studio.Fill': (120, (0.72, 0.80, 1.0)),
                   'Studio.Rim': (260, (0.9, 0.9, 1.0))},
    }[mode]
    for obj in scene.objects:
        if obj.type == 'LIGHT' and obj.name in table:
            energy, color = table[obj.name]
            obj.data.energy = energy
            obj.data.color = color


def render_views(scene, cam, out_dir, prefix, H):
    cam_data = cam.data
    cam_data.type = 'ORTHO'
    center_z = H * .5
    cam_data.ortho_scale = H * 1.10
    views = {'front': ((0, -5, center_z), (0, 0, center_z)),
             'three_quarter': ((5 * .62, -5 * .78, center_z + H * .12), (0, 0, center_z))}
    paths = {}
    for name, (loc, at) in views.items():
        cam.location = loc
        look_at(cam, at)
        fp = out_dir / f'{prefix}_{name}.png'
        scene.render.filepath = str(fp)
        bpy.ops.render.render(write_still=True)
        paths[name] = fp.name
    return paths


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--blend', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    opt = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = opt.out.resolve()
    out.mkdir(parents=True, exist_ok=False)

    bpy.ops.wm.open_mainfile(filepath=str(opt.blend.resolve()))
    scene = bpy.context.scene
    H = 1.68
    cam = next(o for o in scene.objects if o.type == 'CAMERA')

    # add one true metal slot: a buckle on the front of the belt
    # (the figure had no metal material; the glasses frame is only metallic 0.2)
    belt = next(o for o in scene.objects if o.type == 'MESH' and o.name == 'Cloth.Belt')
    bc = [belt.matrix_world @ Vector(c) for c in belt.bound_box]
    bx0, by0, bz0 = (min(v[i] for v in bc) for i in range(3))
    bx1, by1, bz1 = (max(v[i] for v in bc) for i in range(3))
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0.0, by0 - 0.009, (bz0 + bz1) / 2))
    buckle = bpy.context.active_object
    buckle.name = 'Metal.Buckle'
    buckle.scale = (0.045, 0.018, 0.034)
    metal = bpy.data.materials.new('Metal.Buckle')
    metal.use_nodes = True
    bsdf = next(n for n in metal.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    bsdf.inputs['Base Color'].default_value = (0.55, 0.57, 0.60, 1.0)
    bsdf.inputs['Metallic'].default_value = 0.9
    bsdf.inputs['Roughness'].default_value = 0.3
    buckle.data.materials.append(metal)
    bpy.context.view_layer.update()

    rows = [material_row(m) for m in bpy.data.materials]
    categories = {}
    for r in rows:
        categories.setdefault(r['category'], []).append(r['name'])
    (out / 'materials-map.json').write_text(
        json.dumps({'schema': 'v9_material_map.v1', 'source': str(opt.blend),
                    'materials': rows, 'categories': categories}, ensure_ascii=False, indent=2),
        encoding='utf-8')

    renders = {}
    for mode in ('neutral', 'target'):
        set_lights(scene, mode)
        renders[mode] = render_views(scene, cam, out, mode, H)

    # GLB export -> fresh import -> names / counts
    meshes = [o for o in scene.objects if o.type == 'MESH']
    before_mats = sorted(m.name for m in bpy.data.materials)
    before_objs = len(meshes)
    before_slots = sum(len(o.data.materials) for o in meshes)
    glb = out / 'realistic-materials.glb'
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.export_scene.gltf(filepath=str(glb), export_format='GLB', use_selection=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    after_meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    after_mats = sorted(m.name for m in bpy.data.materials)
    after_slots = sum(len(o.data.materials) for o in after_meshes)
    receipt = {
        'before': {'meshObjects': before_objs, 'materialSlots': before_slots,
                   'materialNames': before_mats},
        'after': {'meshObjects': len(after_meshes), 'materialSlots': after_slots,
                  'materialNames': after_mats},
        'namesMatch': before_mats == after_mats,
        'objectsMatch': before_objs == len(after_meshes),
        'slotsMatch': before_slots == after_slots,
        'glbSha256': hashlib.sha256(glb.read_bytes()).hexdigest(),
    }
    (out / 'glb-roundtrip.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2),
                                             encoding='utf-8')
    report = {'schema': 'v9_r5_realistic_materials.v1', 'source': str(opt.blend),
              'materials': len(rows), 'categories': {k: len(v) for k, v in categories.items()},
              'renders': renders, 'roundTrip': {k: receipt[k] for k in
                                                 ('namesMatch', 'objectsMatch', 'slotsMatch')}}
    (out / 'render-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                             encoding='utf-8')
    print('R5_REALISTIC_MATERIALS_OK', json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
