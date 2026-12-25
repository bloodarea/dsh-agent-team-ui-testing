"""R5 geometry/normal diagnosis on the R3 painted targets (A / B / C versions).

A = as imported; B = shade smooth only; C = copy + selective boundary-vertex weld
(eps 1e-6 / 1e-5 / 1e-4) + recalc normals + shade smooth, original UV kept.

Run:
  blender -b --factory-startup --python-exit-code 1 --python diagnose_painted_geometry.py -- \
      --glb <textured.glb> --target realistic|anime --out tests/acceptance/runs/v9-r5-geometry-diagnose-v1
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True

import bpy
import bmesh
from mathutils import Vector

EPS_LIST = (1e-6, 1e-5, 1e-4)
VIEWS = ('face_closeup', '45deg', 'side', 'back')


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def glb_has_normal(path):
    d = Path(path).read_bytes()
    n = int.from_bytes(d[12:16], 'little')
    j = json.loads(d[20:20 + n].decode('utf-8'))
    attrs = set()
    for m in j.get('meshes', []):
        for p in m.get('primitives', []):
            attrs |= set(p.get('attributes', {}).keys())
    return sorted(attrs)


def bm_stats(bm, me):
    nv, nf, ne = len(bm.verts), len(bm.faces), len(bm.edges)
    boundary = sum(1 for e in bm.edges if len(e.link_faces) == 1)
    nonman = sum(1 for e in bm.edges if len(e.link_faces) != 2)
    wire = sum(1 for e in bm.edges if len(e.link_faces) == 0)
    degen = sum(1 for f in bm.faces if f.calc_area() < 1e-10)
    # connected components + largest component area share
    parent = list(range(nv))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for e in bm.edges:
        a, b = find(e.verts[0].index), find(e.verts[1].index)
        if a != b:
            parent[a] = b
    comp_of = {}
    comps = 0
    for i in range(nv):
        r = find(i)
        if r not in comp_of:
            comp_of[r] = comps
            comps += 1
    area = {}
    total = 0.0
    for f in bm.faces:
        c = comp_of[find(f.verts[0].index)]
        a = f.calc_area()
        area[c] = area.get(c, 0.0) + a
        total += a
    largest = max(area.values()) if area else 0.0
    uv = {'uvLayers': len(me.uv_layers),
          'uvName': me.uv_layers.active.name if me.uv_layers.active else None,
          'loops': len(me.loops),
          'hasCustomNormals': bool(getattr(me, 'has_custom_normals', False)),
          'smoothPolygons': sum(1 for p in me.polygons if p.use_smooth),
          'polygons': nf}
    return {'verts': nv, 'edges': ne, 'faces': nf,
            'components': comps,
            'largestComponentAreaShare': round(largest / total, 4) if total else None,
            'boundaryEdges': boundary, 'nonManifoldEdges': nonman, 'wireEdges': wire,
            'degenerateFaces': degen,
            'totalArea': round(total, 5),
            'uv': uv}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--glb', type=Path, required=True)
    ap.add_argument('--target', required=True)
    ap.add_argument('--out', type=Path, required=True)
    opt = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = opt.out.resolve() / opt.target
    out.mkdir(parents=True, exist_ok=True)

    attrs = glb_has_normal(opt.glb)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(opt.glb.resolve()))
    scene = bpy.context.scene
    obj = next(o for o in scene.objects if o.type == 'MESH')
    me = obj.data
    orig_mats = list(me.materials)

    # ---------- stats A (as imported) ----------
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    stats = {'glbAttributes': attrs, 'A': bm_stats(bm, me)}
    bm.free()
    orig_mesh = me.copy()

    # ---------- bounds / camera / lights (fixed) ----------
    lo = Vector((1e9, 1e9, 1e9))
    hi = Vector((-1e9, -1e9, -1e9))
    for c in obj.bound_box:
        w = obj.matrix_world @ Vector(c)
        lo.x, lo.y, lo.z = min(lo.x, w.x), min(lo.y, w.y), min(lo.z, w.z)
        hi.x, hi.y, hi.z = max(hi.x, w.x), max(hi.y, w.y), max(hi.z, w.z)
    cx, cy, cz = (lo.x + hi.x) / 2, (lo.y + hi.y) / 2, (lo.z + hi.z) / 2
    H = hi.z - lo.z
    k = H / 1.68

    scene.render.engine = 'BLENDER_EEVEE'
    scene.render.resolution_x = 720
    scene.render.resolution_y = 1080
    scene.render.image_settings.file_format = 'PNG'
    scene.render.film_transparent = True
    try:
        scene.eevee.taa_render_samples = 16
    except AttributeError:
        pass
    scene.view_settings.view_transform = 'AgX'
    if scene.world is None:
        scene.world = bpy.data.worlds.new('DiagWorld')
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get('Background')
    if bg:
        bg.inputs[0].default_value = (0.05, 0.05, 0.06, 1)
        bg.inputs[1].default_value = 1.0

    for role, pos, energy in [('Key', (-2.5 * k, -4 * k, 3.4 * k), 420 * k * k),
                              ('Fill', (2.6 * k, -3.5 * k, 2.4 * k), 220 * k * k),
                              ('Rim', (.5 * k, 2.7 * k, 3.4 * k), 300 * k * k)]:
        ld = bpy.data.lights.new('Diag.' + role, 'AREA')
        ld.energy, ld.size = energy, 2.0 * k
        lo_ = bpy.data.objects.new('Diag.' + role, ld)
        scene.collection.objects.link(lo_)
        lo_.location = (cx + pos[0], cy + pos[1], pos[2] + (cz - 0.84 * k))
        look_at(lo_, (cx, cy, cz + H * 0.05))

    cam_d = bpy.data.cameras.new('DiagCam')
    cam = bpy.data.objects.new('DiagCam', cam_d)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam_d.type = 'ORTHO'

    def set_view(view):
        if view == 'face_closeup':
            cz2 = hi.z - H * 0.10
            cam_d.ortho_scale = H * 0.30
            cam.location = (cx, cy - 4, cz2)
            look_at(cam, (cx, cy, cz2))
            return
        az = {'45deg': 45, 'side': 90, 'back': 180}[view]
        rad = az * 3.141592653589793 / 180
        cam_d.ortho_scale = H * 1.08
        cam.location = (cx + 4 * __import__('math').sin(rad), cy - 4 * __import__('math').cos(rad), cz)
        look_at(cam, (cx, cy, cz))

    gray = bpy.data.materials.new('DiagGray')
    gray.use_nodes = True
    bs = next(n for n in gray.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    bs.inputs['Base Color'].default_value = (0.55, 0.55, 0.55, 1)
    bs.inputs['Roughness'].default_value = 0.6

    def set_gray():
        me.materials.clear()
        me.materials.append(gray)

    def set_basecolor():
        src = None
        for m in orig_mats:
            if m is None:
                continue
            for n in m.node_tree.nodes:
                if n.type == 'TEX_IMAGE' and n.image is not None:
                    src = n.image
                    break
            if src:
                break
        m2 = bpy.data.materials.new('DiagBaseColor')
        m2.use_nodes = True
        nt = m2.node_tree
        nt.nodes.clear()
        o2 = nt.nodes.new('ShaderNodeOutputMaterial')
        em = nt.nodes.new('ShaderNodeEmission')
        em.inputs['Strength'].default_value = 1.0
        if src is not None:
            t = nt.nodes.new('ShaderNodeTexImage')
            t.image = src
            nt.links.new(t.outputs['Color'], em.inputs['Color'])
        nt.links.new(em.outputs['Emission'], o2.inputs['Surface'])
        me.materials.clear()
        me.materials.append(m2)

    renders = {}

    def render_set(prefix, mode):
        renders[prefix] = {}
        for view in VIEWS:
            set_view(view)
            fp = out / f'{prefix}_{view}.png'
            scene.render.filepath = str(fp)
            bpy.ops.render.render(write_still=True)
            renders[prefix][view] = fp.name

    # --- A gray + unlit base texture
    set_gray()
    render_set('A_gray', 'gray')
    set_basecolor()
    render_set('basecolor', 'basecolor')
    me.materials.clear()
    for m in orig_mats:
        me.materials.append(m)

    # --- B: shade smooth only
    me.polygons.foreach_set('use_smooth', [True] * len(me.polygons))
    me.update()
    bm = bmesh.new()
    bm.from_mesh(me)
    stats['B'] = bm_stats(bm, me)
    bm.free()
    set_gray()
    render_set('B_gray', 'gray')

    # --- C: weld only coincident boundary vertices, for each eps (fresh from A geometry)
    for eps in EPS_LIST:
        obj.data = orig_mesh.copy()
        me = obj.data
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.verts.ensure_lookup_table()
        bverts = [v for v in bm.verts if any(e.is_boundary for e in v.link_edges)]
        n_before = len(bverts)
        bmesh.ops.remove_doubles(bm, verts=bverts, dist=eps)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
        for f in bm.faces:
            f.smooth = True
        bm.to_mesh(me)
        bm.free()
        me.update()
        key = f'C_{eps:g}'
        bm = bmesh.new()
        bm.from_mesh(me)
        stats[key] = bm_stats(bm, me)
        stats[key]['boundaryVertsBeforeWeld'] = n_before
        bm.free()
        set_gray()
        render_set(key + '_gray', 'gray')

    stats['renders'] = renders
    (out / 'geometry-stats.json').write_text(json.dumps(stats, ensure_ascii=False, indent=2),
                                              encoding='utf-8')
    print('GEO_DIAG_OK', opt.target, 'A', stats['A']['components'], 'B', stats['B']['components'],
          'C1e-4', stats['C_0.0001']['components'])


if __name__ == '__main__':
    main()
