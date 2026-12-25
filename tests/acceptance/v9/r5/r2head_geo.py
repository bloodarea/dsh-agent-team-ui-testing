"""R5: geometry identification of the R2 realistic head (pre-projection gray mesh)
vs the R3 realistic C-base head.

Renders gray-clay views from a fixed camera rig: front, left/right 45, left/right 90, back
(+ face closeup) for both candidates.
"""
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True

import bpy
import bmesh
import math
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[4]
R2_WHITE = ROOT / 'tests/acceptance/evidence/v9/heads/r2/realistic-generate/white.glb'
R3_GLB = ROOT / 'tests/acceptance/evidence/v9/bodies/r3/realistic-paint/textured.glb'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-r2head-geo-v1'

VIEWS = [('front', 0), ('left45', -45), ('right45', 45), ('left90', -90), ('right90', 90),
         ('back', 180)]


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def setup_scene():
    scene = bpy.context.scene
    scene.render.engine = 'BLENDER_EEVEE'
    scene.render.resolution_x = 720
    scene.render.resolution_y = 720
    scene.render.image_settings.file_format = 'PNG'
    scene.render.film_transparent = True
    scene.view_settings.view_transform = 'AgX'
    if scene.world is None:
        scene.world = bpy.data.worlds.new('W')
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get('Background')
    if bg:
        bg.inputs[0].default_value = (0.05, 0.05, 0.06, 1)
    return scene


def bbox_of(obj):
    bb = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    lo = Vector((min(p.x for p in bb), min(p.y for p in bb), min(p.z for p in bb)))
    hi = Vector((max(p.x for p in bb), max(p.y for p in bb), max(p.z for p in bb)))
    return lo, hi


def render_sets(tag, frame_frac=0.36):
    scene = setup_scene()
    obj = next(o for o in scene.objects if o.type == 'MESH')
    lo, hi = bbox_of(obj)
    H0 = hi.z - lo.z
    lo2 = Vector((lo.x, lo.y, hi.z - H0 * frame_frac))
    hi2 = hi.copy()
    c = (lo2 + hi2) / 2
    size = hi2.z - lo2.z

    # lights scaled to object size
    k = size / 0.62
    for role, pos, energy in [('Key', (-2.5 * k, -4 * k, 3.4 * k), 420 * k * k),
                              ('Fill', (2.6 * k, -3.5 * k, 2.4 * k), 220 * k * k),
                              ('Rim', (.5 * k, 2.7 * k, 3.4 * k), 300 * k * k)]:
        ld = bpy.data.lights.new(f'{tag}.{role}', 'AREA')
        ld.energy, ld.size = energy, 2.0 * k
        o = bpy.data.objects.new(f'{tag}.{role}', ld)
        scene.collection.objects.link(o)
        o.location = (c.x + pos[0], c.y + pos[1], c.z + pos[2])
        look_at(o, (c.x, c.y, c.z))

    cam_d = bpy.data.cameras.new(f'{tag}.Cam')
    cam = bpy.data.objects.new(f'{tag}.Cam', cam_d)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam_d.type = 'ORTHO'

    out = OUT / tag
    out.mkdir(parents=True, exist_ok=True)
    for name, az in VIEWS:
        rad = math.radians(az)
        cam.location = (c.x + 5 * math.sin(rad), c.y - 5 * math.cos(rad), c.z)
        look_at(cam, (c.x, c.y, c.z))
        cam_d.ortho_scale = size * 1.05
        scene.render.filepath = str(out / f'{name}.png')
        bpy.ops.render.render(write_still=True)
    # face closeup (front, upper part)
    cz2 = hi.z - (hi.z - lo.z) * 0.12
    cam.location = (c.x, c.y - 5, cz2)
    look_at(cam, (c.x, c.y, cz2))
    cam_d.ortho_scale = (hi.z - lo.z) * 0.25
    scene.render.filepath = str(out / 'face_closeup.png')
    bpy.ops.render.render(write_still=True)

    stats = {'bounds': [round(x, 4) for x in (*lo, *hi)],
             'size': [round(hi.x - lo.x, 4), round(hi.y - lo.y, 4), round(hi.z - lo.z, 4)],
             'verts': len(obj.data.vertices), 'faces': len(obj.data.polygons)}
    return stats


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    allst = {}

    # ---- R2 head (pre-projection white mesh): apply the same cleanup as build_headshot.py
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(R2_WHITE))
    obj = next(o for o in bpy.context.scene.objects if o.type == 'MESH')
    # component cleanup (should_keep_component: >= max(16, 0.4% faces))
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.faces.ensure_lookup_table()
    visited = set()
    keep = set()
    for f in bm.faces:
        if f.index in visited:
            continue
        stack = [f]
        comp = []
        visited.add(f.index)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for e in cur.edges:
                for nf in e.link_faces:
                    if nf.index not in visited:
                        visited.add(nf.index)
                        stack.append(nf)
        if len(comp) >= max(16, len(bm.faces) * 0.004):
            keep.update(x.index for x in comp)
    drop = [f for f in bm.faces if f.index not in keep]
    for f in drop:
        bm.faces.remove(f)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()

    gray = bpy.data.materials.new('GrayClayR2')
    gray.use_nodes = True
    b = next(n for n in gray.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (0.55, 0.55, 0.55, 1)
    b.inputs['Roughness'].default_value = 0.6
    obj.data.materials.clear()
    obj.data.materials.append(gray)
    for p in obj.data.polygons:
        p.use_smooth = True
    allst['R2'] = render_sets('R2', 0.36)

    # ---- R3 C head: realistic painted glb, weld 1e-6 + smooth
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(R3_GLB))
    obj = next(o for o in bpy.context.scene.objects if o.type == 'MESH')
    me = obj.data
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
    gray = bpy.data.materials.new('GrayClayR3')
    gray.use_nodes = True
    b = next(n for n in gray.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (0.55, 0.55, 0.55, 1)
    b.inputs['Roughness'].default_value = 0.6
    me.materials.clear()
    me.materials.append(gray)
    allst['R3C'] = render_sets('R3C', 0.136)

    (OUT / 'geo-stats.json').write_text(json.dumps(allst, ensure_ascii=False, indent=2),
                                         encoding='utf-8')
    print('R2HEAD_GEO_OK', json.dumps({k: v['size'] for k, v in allst.items()}))


if __name__ == '__main__':
    main()
