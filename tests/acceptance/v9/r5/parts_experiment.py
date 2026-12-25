"""R5 parts experiments: A) realistic head part + parametric glasses, B) anime flower/bow ornament.

Run:
  blender -b --factory-startup --python-exit-code 1 --python parts_experiment.py -- \
      --target realistic|anime --out tests/acceptance/runs/v9-r5-parts-<target>-v1
"""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True

import bpy
import bmesh
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[4]
GLBS = {'realistic': ROOT / 'tests/acceptance/evidence/v9/bodies/r3/realistic-paint/textured.glb',
        'anime': ROOT / 'tests/acceptance/evidence/v9/bodies/r3/anime-paint/textured.glb'}


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def add_mat(name, base, rough=0.5, metallic=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (*base, 1)
    b.inputs['Roughness'].default_value = rough
    b.inputs['Metallic'].default_value = metallic
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--target', required=True)
    ap.add_argument('--out', type=Path, required=True)
    opt = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    t = opt.target
    out = opt.out.resolve()
    (out / 'renders').mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(GLBS[t]))
    scene = bpy.context.scene
    obj = next(o for o in scene.objects if o.type == 'MESH')
    me = obj.data

    # C base: weld + smooth (+ anime drop fragments)
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    bv = [v for v in bm.verts if any(e.is_boundary for e in v.link_edges)]
    bmesh.ops.remove_doubles(bm, verts=bv, dist=1e-6)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    for f in bm.faces:
        f.smooth = True
    bm.to_mesh(me)
    bm.free()
    me.update()

    bb = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    lo = Vector((min(p.x for p in bb), min(p.y for p in bb), min(p.z for p in bb)))
    hi = Vector((max(p.x for p in bb), max(p.y for p in bb), max(p.z for p in bb)))
    H = hi.z - lo.z
    cx, cy = (lo.x + hi.x) / 2, (lo.y + hi.y) / 2

    # ---- scene / cameras / lights (same rig as diagnosis) ----
    k = H / 1.68
    scene.render.engine = 'BLENDER_EEVEE'
    scene.render.resolution_x = 720
    scene.render.resolution_y = 1080
    scene.render.image_settings.file_format = 'PNG'
    scene.render.film_transparent = True
    scene.view_settings.view_transform = 'AgX'
    if scene.world is None:
        scene.world = bpy.data.worlds.new('PartWorld')
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get('Background')
    if bg:
        bg.inputs[0].default_value = (0.05, 0.05, 0.06, 1)
        bg.inputs[1].default_value = 1.0
    for role, pos, energy in [('Key', (-2.5 * k, -4 * k, 3.4 * k), 420 * k * k),
                              ('Fill', (2.6 * k, -3.5 * k, 2.4 * k), 220 * k * k),
                              ('Rim', (.5 * k, 2.7 * k, 3.4 * k), 300 * k * k)]:
        ld = bpy.data.lights.new('P.' + role, 'AREA')
        ld.energy, ld.size = energy, 2.0 * k
        o = bpy.data.objects.new('P.' + role, ld)
        scene.collection.objects.link(o)
        o.location = (cx + pos[0], cy + pos[1], pos[2] + (lo.z + 0.84 * k - 0.84 * k))
        look_at(o, (cx, cy, (lo.z + hi.z) / 2 + H * 0.05))
    cam_d = bpy.data.cameras.new('PartCam')
    cam = bpy.data.objects.new('PartCam', cam_d)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam_d.type = 'ORTHO'

    def shoot(path, center, scale, az=0):
        import math
        rad = az * math.pi / 180
        cam.location = (center[0] + 4 * math.sin(rad), center[1] - 4 * math.cos(rad), center[2])
        look_at(cam, center)
        cam_d.ortho_scale = scale
        scene.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)

    made = {}
    if t == 'realistic':
        # --- head part: duplicate + cut below neck; keep the full body object intact
        z_cut = hi.z - 0.27
        head = obj.copy()
        head.data = obj.data.copy()
        scene.collection.objects.link(head)
        bm = bmesh.new()
        bm.from_mesh(head.data)
        bm.faces.ensure_lookup_table()
        kill = [f for f in bm.faces if f.calc_center_median().z < z_cut]
        bmesh.ops.delete(bm, geom=kill, context='FACES')
        bm.to_mesh(head.data)
        bm.free()
        head.data.update()
        made['headPart'] = {'zCut': round(z_cut, 3), 'faces': len(head.data.polygons)}
        head_center = (cx, cy, (z_cut + hi.z) / 2)
        head_scale = (hi.z - z_cut) * 1.15

        # --- parametric glasses
        mat_frame = add_mat('GlassesFrame', (0.03, 0.03, 0.035), 0.35, 0.8)
        mat_lens = add_mat('GlassesLens', (0.8, 0.85, 0.9), 0.05)
        eye_z = z_cut + (hi.z - z_cut) * 0.50
        eye_y = cy - 0.055
        half = 0.036
        r_major, r_minor = 0.028, 0.0028
        objs = []
        for sx in (-1, 1):
            bpy.ops.mesh.primitive_torus_add(
                major_radius=r_major, minor_radius=r_minor, major_segments=28, minor_segments=8,
                location=(cx + sx * half, eye_y, eye_z), rotation=(1.5708, 0, 0))
            o = bpy.context.active_object
            o.data.materials.append(mat_frame)
            objs.append(o)
            bpy.ops.mesh.primitive_circle_add(vertices=28, radius=r_major * 0.92,
                                              fill_type='NGON',
                                              location=(cx + sx * half, eye_y, eye_z),
                                              rotation=(1.5708, 0, 0))
            o2 = bpy.context.active_object
            o2.data.materials.append(mat_lens)
            objs.append(o2)
        bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=0.0028, depth=2 * (half - r_major),
                                             location=(cx, eye_y, eye_z), rotation=(0, 1.5708, 0))
        b = bpy.context.active_object
        b.data.materials.append(mat_frame)
        objs.append(b)
        for sx in (-1, 1):
            bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=0.0022, depth=0.13,
                                                 location=(cx + sx * (half + r_major), eye_y + 0.065,
                                                           eye_z), rotation=(1.5708, 0, 0))
            tp = bpy.context.active_object
            tp.data.materials.append(mat_frame)
            objs.append(tp)
        made['glasses'] = {'eyeZ': round(eye_z, 3), 'halfIPD': half,
                           'ringRadius': r_major, 'ringTube': r_minor,
                           'outerWidth': round(2 * (half + r_major), 3), 'objects': len(objs)}

        # glasses only
        head.hide_render = True
        obj.hide_render = True
        gcenter = (cx, eye_y + 0.01, eye_z)
        shoot(out / 'renders' / 'part_glasses_front.png', gcenter, 0.20, 0)
        shoot(out / 'renders' / 'part_glasses_45.png', gcenter, 0.20, 40)

        # head only
        for o in objs:
            o.hide_render = True
        head.hide_render = False
        shoot(out / 'renders' / 'part_head_front.png', head_center, head_scale, 0)

        # assembled closeups: head + glasses
        for o in objs:
            o.hide_render = False
        obj.hide_render = True
        shoot(out / 'renders' / 'assembled_closeup_front.png', head_center, head_scale, 0)
        shoot(out / 'renders' / 'assembled_closeup_45.png', head_center, head_scale, 45)
        shoot(out / 'renders' / 'assembled_closeup_side.png', head_center, head_scale, 90)

        # assembled full body: full model with glasses
        head.hide_render = True
        obj.hide_render = False
        shoot(out / 'renders' / 'assembled_full_front.png', (cx, cy, (lo.z + hi.z) / 2), H * 1.08, 0)

    else:
        # --- anime: flower ornament + black bow (procedural rebuild) ----------
        mat_gold = add_mat('OrnPetals', (0.95, 0.55, 0.12), 0.5)
        mat_center = add_mat('OrnCenter', (0.25, 0.15, 0.08), 0.6)
        mat_bow = add_mat('OrnBow', (0.02, 0.02, 0.025), 0.6)
        orn_x = cx + 0.115
        orn_z = hi.z - 0.16
        orn_y = cy - 0.02
        # petals
        for i in range(12):
            import math
            a = 2 * math.pi * i / 12
            bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=6, radius=1.0,
                                                  location=(orn_x + 0.03 * math.cos(a),
                                                            orn_y - 0.005,
                                                            orn_z + 0.03 * math.sin(a)))
            p = bpy.context.active_object
            p.scale = (0.019, 0.004, 0.007)
            p.rotation_euler = (0, -a, 0)
            p.data.materials.append(mat_gold)
        # centre disk
        bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=6, radius=1.0,
                                              location=(orn_x, orn_y - 0.012, orn_z))
        c = bpy.context.active_object
        c.scale = (0.016, 0.008, 0.016)
        c.data.materials.append(mat_center)
        # bow: two wings + knot
        for sx in (-1, 1):
            bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=6, radius=1.0,
                                                  location=(orn_x + sx * 0.035, orn_y - 0.004, orn_z - 0.028))
            w = bpy.context.active_object
            w.scale = (0.028, 0.004, 0.016)
            w.data.materials.append(mat_bow)
        bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=6, radius=1.0,
                                              location=(orn_x, orn_y - 0.01, orn_z - 0.028))
        kn = bpy.context.active_object
        kn.scale = (0.008, 0.008, 0.008)
        kn.data.materials.append(mat_bow)
        made['ornament'] = {'center': [round(orn_x, 3), round(orn_y, 3), round(orn_z, 3)],
                            'petals': 12, 'bowWings': 2}

        # render part alone
        obj.hide_render = True
        shoot(out / 'renders' / 'part_ornament_front.png', (orn_x, orn_y, orn_z - 0.01), 0.17, 0)
        obj.hide_render = False
        # assembled closeups
        head_center = (cx, cy, hi.z - H * 0.10)
        head_scale = H * 0.30
        shoot(out / 'renders' / 'assembled_closeup_front.png', head_center, head_scale, 0)
        shoot(out / 'renders' / 'assembled_closeup_45.png', head_center, head_scale, 45)
        shoot(out / 'renders' / 'assembled_closeup_side.png', head_center, head_scale, 90)
        shoot(out / 'renders' / 'assembled_full_front.png', (cx, cy, (lo.z + hi.z) / 2), H * 1.08, 0)

    rep = {'schema': f'v9_r5_parts_{t}.v1', 'target': t, 'glb': str(GLBS[t].relative_to(ROOT)),
           'height': round(H, 4), 'made': made,
           'renders': sorted(p.name for p in (out / 'renders').glob('*.png'))}
    (out / 'parts-report.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2),
                                            encoding='utf-8')
    print('PARTS_OK', t, json.dumps(made))


if __name__ == '__main__':
    main()
