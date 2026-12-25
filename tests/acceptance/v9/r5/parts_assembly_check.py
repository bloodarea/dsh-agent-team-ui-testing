"""R5 v2 assembly check: same camera/light, new part hidden / shown / red-highlight.

Run:
  blender -b --factory-startup --python-exit-code 1 --python parts_assembly_check.py -- \
      --target realistic|anime --out tests/acceptance/runs/v9-r5-parts-<t>-v2
"""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True

import bpy
import bmesh
import numpy as np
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
    out = opt.out.resolve() / 'assembly'
    out.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(GLBS[t]))
    scene = bpy.context.scene
    obj = next(o for o in scene.objects if o.type == 'MESH')
    me = obj.data

    # C base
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

    def front_y(x0, z0, r):
        ys = [v.co.y for v in me.vertices if abs(v.co.x - x0) < r and abs(v.co.z - z0) < r]
        return min(ys) if ys else cy

    # scene / camera / light same rig
    k = H / 1.68
    scene.render.engine = 'BLENDER_EEVEE'
    scene.render.resolution_x = 720
    scene.render.resolution_y = 1080
    scene.render.image_settings.file_format = 'PNG'
    scene.render.film_transparent = True
    scene.view_settings.view_transform = 'AgX'
    if scene.world is None:
        scene.world = bpy.data.worlds.new('AsmWorld')
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get('Background')
    if bg:
        bg.inputs[0].default_value = (0.05, 0.05, 0.06, 1)
    for role, pos, energy in [('Key', (-2.5 * k, -4 * k, 3.4 * k), 420 * k * k),
                              ('Fill', (2.6 * k, -3.5 * k, 2.4 * k), 220 * k * k),
                              ('Rim', (.5 * k, 2.7 * k, 3.4 * k), 300 * k * k)]:
        ld = bpy.data.lights.new('A.' + role, 'AREA')
        ld.energy, ld.size = energy, 2.0 * k
        o = bpy.data.objects.new('A.' + role, ld)
        scene.collection.objects.link(o)
        o.location = (cx + pos[0], cy + pos[1], pos[2])
        look_at(o, (cx, cy, (lo.z + hi.z) / 2 + H * 0.05))
    cam_d = bpy.data.cameras.new('AsmCam')
    cam = bpy.data.objects.new('AsmCam', cam_d)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam_d.type = 'ORTHO'

    made = {}
    part_objs = []
    if t == 'realistic':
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
        mat_frame = add_mat('GlassesFrame', (0.03, 0.03, 0.035), 0.35, 0.8)
        mat_lens = add_mat('GlassesLens', (0.8, 0.85, 0.9), 0.05)
        eye_z = z_cut + (hi.z - z_cut) * 0.50
        eye_y = front_y(0.0, eye_z, 0.06) - 0.006
        half = 0.036
        r_major, r_minor = 0.028, 0.0028
        for sx in (-1, 1):
            bpy.ops.mesh.primitive_torus_add(
                major_radius=r_major, minor_radius=r_minor, major_segments=28, minor_segments=8,
                location=(cx + sx * half, eye_y, eye_z), rotation=(1.5708, 0, 0))
            o = bpy.context.active_object
            o.data.materials.append(mat_frame)
            part_objs.append(o)
            bpy.ops.mesh.primitive_circle_add(vertices=28, radius=r_major * 0.92, fill_type='NGON',
                                              location=(cx + sx * half, eye_y, eye_z),
                                              rotation=(1.5708, 0, 0))
            o2 = bpy.context.active_object
            o2.data.materials.append(mat_lens)
            part_objs.append(o2)
        bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=0.0028, depth=2 * (half - r_major),
                                             location=(cx, eye_y, eye_z), rotation=(0, 1.5708, 0))
        b = bpy.context.active_object
        b.data.materials.append(mat_frame)
        part_objs.append(b)
        for sx in (-1, 1):
            bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=0.0022, depth=0.13,
                                                 location=(cx + sx * (half + r_major), eye_y + 0.065,
                                                           eye_z), rotation=(1.5708, 0, 0))
            tp = bpy.context.active_object
            tp.data.materials.append(mat_frame)
            part_objs.append(tp)
        head.hide_render = True
        view_center = (cx, cy, (z_cut + hi.z) / 2)
        view_scale = (hi.z - z_cut) * 1.15
        made = {'headPartFaces': len(head.data.polygons), 'eyeZ': round(eye_z, 3),
                'halfIPD': half, 'outerWidth': round(2 * (half + r_major), 3),
                'partObjects': len(part_objs)}
    else:
        mat_gold = add_mat('OrnPetals', (0.95, 0.55, 0.12), 0.5)
        mat_center = add_mat('OrnCenter', (0.25, 0.15, 0.08), 0.6)
        mat_bow = add_mat('OrnBow', (0.02, 0.02, 0.025), 0.6)
        orn_x, orn_z = cx + 0.115, hi.z - 0.16
        orn_y = front_y(orn_x, orn_z, 0.05) - 0.012
        import math
        for i in range(12):
            a = 2 * math.pi * i / 12
            bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=6, radius=1.0,
                                                  location=(orn_x + 0.03 * math.cos(a), orn_y - 0.005,
                                                            orn_z + 0.03 * math.sin(a)))
            p = bpy.context.active_object
            p.scale = (0.019, 0.004, 0.007)
            p.rotation_euler = (0, -a, 0)
            p.data.materials.append(mat_gold)
            part_objs.append(p)
        bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=6, radius=1.0,
                                              location=(orn_x, orn_y - 0.012, orn_z))
        c = bpy.context.active_object
        c.scale = (0.016, 0.008, 0.016)
        c.data.materials.append(mat_center)
        part_objs.append(c)
        for sx in (-1, 1):
            bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=6, radius=1.0,
                                                  location=(orn_x + sx * 0.035, orn_y - 0.004, orn_z - 0.028))
            w = bpy.context.active_object
            w.scale = (0.028, 0.004, 0.016)
            w.data.materials.append(mat_bow)
            part_objs.append(w)
        bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=6, radius=1.0,
                                              location=(orn_x, orn_y - 0.01, orn_z - 0.028))
        kn = bpy.context.active_object
        kn.scale = (0.008, 0.008, 0.008)
        kn.data.materials.append(mat_bow)
        part_objs.append(kn)
        view_center = (cx, cy, hi.z - H * 0.10)
        view_scale = H * 0.30
        made = {'ornamentCenter': [round(orn_x, 3), round(orn_y, 3), round(orn_z, 3)],
                'partObjects': len(part_objs)}

    cam.location = (view_center[0], view_center[1] - 4, view_center[2])
    look_at(cam, view_center)
    cam_d.ortho_scale = view_scale

    def render(name):
        scene.render.filepath = str(out / name)
        bpy.ops.render.render(write_still=True)

    # 1) hidden: move the part far away (hide_render proved ineffective in this build)
    saved = [(o, o.location.copy()) for o in part_objs]
    for o, _ in saved:
        o.location.x += 1000.0
    render('hidden.png')
    # 2) shown
    for o, loc in saved:
        o.location = loc
    render('shown.png')
    # 3) red highlight
    red = bpy.data.materials.new('RedHighlight')
    red.use_nodes = True
    nt = red.node_tree
    nt.nodes.clear()
    o_ = nt.nodes.new('ShaderNodeOutputMaterial')
    em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Color'].default_value = (1, 0, 0, 1)
    em.inputs['Strength'].default_value = 1.0
    nt.links.new(em.outputs['Emission'], o_.inputs['Surface'])
    for o in part_objs:
        o.data.materials.clear()
        o.data.materials.append(red)
    render('red.png')

    (out / 'assembly-report.json').write_text(json.dumps({'target': t, 'made': made,
                                                            'viewScale': round(view_scale, 4)},
                                                           ensure_ascii=False, indent=2), encoding='utf-8')
    print('ASSEMBLY_CHECK_OK', t, json.dumps(made))


if __name__ == '__main__':
    main()
