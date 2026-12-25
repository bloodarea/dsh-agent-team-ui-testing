"""R5 material samples on the C(1e-6) welded base.

realistic: 皮肤 / 针织 / 牛仔  three zone materials
anime:     眼睛 / 头发 / 裙装  three toon materials
Renders 原版(A) vs 修复版(C) vs 材质版(C+zones) at front / 45deg / face_closeup.
"""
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
OUT = ROOT / 'tests/acceptance/runs/v9-r5-material-samples-v1'
VIEWS = ('front', '45deg', 'face_closeup')


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def make_toon(name, base, mult=(0.42, 0.72, 1.0)):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    d = nt.nodes.new('ShaderNodeBsdfDiffuse')
    d.inputs['Color'].default_value = (1, 1, 1, 1)
    s2r = nt.nodes.new('ShaderNodeShaderToRGB')
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    cr = ramp.color_ramp
    cr.interpolation = 'CONSTANT'
    stops = [(0.0, mult[0]), (0.32, mult[1]), (0.62, mult[2])]
    cr.elements[0].position = stops[0][0]
    cr.elements[0].color = (*[c * stops[0][1] for c in base], 1)
    cr.elements[1].position = stops[2][0]
    cr.elements[1].color = (*[min(1.0, c * stops[2][1]) for c in base], 1)
    mid = cr.elements.new(stops[1][0])
    mid.color = (*[min(1.0, c * stops[1][1]) for c in base], 1)
    em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Strength'].default_value = 1.0
    nt.links.new(d.outputs['BSDF'], s2r.inputs['Shader'])
    nt.links.new(s2r.outputs['Color'], ramp.inputs['Fac'])
    nt.links.new(ramp.outputs['Color'], em.inputs['Color'])
    nt.links.new(em.outputs['Emission'], out.inputs['Surface'])
    return m


def make_pbr(name, base, rough):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (*base, 1)
    b.inputs['Roughness'].default_value = rough
    return m


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    all_stats = {}
    for t, glb in GLBS.items():
        out = OUT / t
        out.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(glb))
        scene = bpy.context.scene
        obj = next(o for o in scene.objects if o.type == 'MESH')
        me = obj.data
        orig_mats = list(me.materials)

        # --- scene setup
        lo = Vector((1e9,) * 3)
        hi = Vector((-1e9,) * 3)
        for c in obj.bound_box:
            w = obj.matrix_world @ Vector(c)
            for i in range(3):
                lo[i] = min(lo[i], w[i])
                hi[i] = max(hi[i], w[i])
        cx, cy, cz = (lo.x + hi.x) / 2, (lo.y + hi.y) / 2, (lo.z + hi.z) / 2
        H = hi.z - lo.z
        k = H / 1.68
        scene.render.engine = 'BLENDER_EEVEE'
        scene.render.resolution_x = 720
        scene.render.resolution_y = 1080
        scene.render.image_settings.file_format = 'PNG'
        scene.render.film_transparent = True
        scene.view_settings.view_transform = 'AgX'
        if scene.world is None:
            scene.world = bpy.data.worlds.new('MatWorld')
        scene.world.use_nodes = True
        bg = scene.world.node_tree.nodes.get('Background')
        if bg:
            bg.inputs[0].default_value = (0.05, 0.05, 0.06, 1)
            bg.inputs[1].default_value = 1.0
        for role, pos, energy in [('Key', (-2.5 * k, -4 * k, 3.4 * k), 420 * k * k),
                                  ('Fill', (2.6 * k, -3.5 * k, 2.4 * k), 220 * k * k),
                                  ('Rim', (.5 * k, 2.7 * k, 3.4 * k), 300 * k * k)]:
            ld = bpy.data.lights.new('MS.' + role, 'AREA')
            ld.energy, ld.size = energy, 2.0 * k
            o = bpy.data.objects.new('MS.' + role, ld)
            scene.collection.objects.link(o)
            o.location = (cx + pos[0], cy + pos[1], pos[2] + (cz - 0.84 * k))
            look_at(o, (cx, cy, cz + H * 0.05))
        cam_d = bpy.data.cameras.new('MSCam')
        cam = bpy.data.objects.new('MSCam', cam_d)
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
            az = {'front': 0, '45deg': 45}[view]
            rad = az * 3.141592653589793 / 180
            cam_d.ortho_scale = H * 1.08
            cam.location = (cx + 4 * np.sin(rad), cy - 4 * np.cos(rad), cz)
            look_at(cam, (cx, cy, cz))

        renders = {}

        def shoot(prefix):
            renders[prefix] = {}
            for v in VIEWS:
                set_view(v)
                fp = out / f'{prefix}_{v}.png'
                scene.render.filepath = str(fp)
                bpy.ops.render.render(write_still=True)
                renders[prefix][v] = fp.name

        # --- 原版 (A)
        shoot('original')

        # --- 修复版 (C): weld boundary + recalc normals + shade smooth
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.verts.ensure_lookup_table()
        bv = [v for v in bm.verts if any(e.is_boundary for e in v.link_edges)]
        bmesh.ops.remove_doubles(bm, verts=bv, dist=1e-6)
        if t == 'anime':
            # drop tiny fragments (same rule as anime_c_clean.py)
            bm.verts.ensure_lookup_table()
            parent = list(range(len(bm.verts)))

            def find(a):
                while parent[a] != a:
                    parent[a] = parent[parent[a]]
                    a = parent[a]
                return a

            for e in bm.edges:
                a, b = find(e.verts[0].index), find(e.verts[1].index)
                if a != b:
                    parent[a] = b
            comp = {}
            for f in bm.faces:
                comp.setdefault(find(f.verts[0].index), []).append(f)
            areas = {r: sum(f.calc_area() for f in fs) for r, fs in comp.items()}
            main = max(areas, key=areas.get)
            drop = [f for r, fs in comp.items() if r != main for f in fs]
            bmesh.ops.delete(bm, geom=drop, context='FACES')
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
        for f in bm.faces:
            f.smooth = True
        bm.to_mesh(me)
        bm.free()
        me.update()
        shoot('fixed')

        # --- 材质版: classify polygons by sampled base colour, assign zone materials
        img = next(i for i in bpy.data.images if i.size[0] > 0)
        w, h = img.size
        buf = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(buf)
        tex = buf.reshape(h, w, 4)[:, :, :3]
        uvl = me.uv_layers.active.data

        def sample(p):
            us = [uvl[i].uv[0] for i in range(p.loop_start, p.loop_start + p.loop_total)]
            vs = [uvl[i].uv[1] for i in range(p.loop_start, p.loop_start + p.loop_total)]
            u = (sum(us) / len(us)) % 1.0
            v = (sum(vs) / len(vs)) % 1.0
            return tex[min(h - 1, int(v * h)), min(w - 1, int(u * w))]

        def zone_of(p, c):
            r, g, b = float(c[0]), float(c[1]), float(c[2])
            if t == 'realistic':
                if r > 0.2 and r > 1.8 * g and r > 1.5 * b:
                    return 'knit'
                if r < 0.16 and g < 0.16 and b < 0.16:
                    return 'denim'
                if r > 0.42 and (r - b) > 0.06 and (r - g) < 0.22:
                    return 'skin'
                return None
            else:
                if r > 0.4 and r > 1.35 * g and g > b:
                    return 'hair'
                # eyes: front face box + bright or amber
                if p.center.y < -0.02 and p.center.z > 0.70 and abs(p.center.x) < 0.12:
                    if (r > 0.7 and g > 0.7 and b > 0.7) or (r > 0.45 and g > 0.30 and b < 0.30):
                        return 'eyes'
                return 'dress'

        names = ({'realistic': ['skin', 'knit', 'denim'], 'anime': ['eyes', 'hair', 'dress']}[t])
        cols = {}
        counts = {}
        zones = []
        for p in me.polygons:
            c = sample(p)
            z = zone_of(p, c)
            zones.append(z)
            if z:
                counts[z] = counts.get(z, 0) + 1
                cols.setdefault(z, []).append(c)
        mats = {}
        if t == 'realistic':
            mats['skin'] = make_pbr('Zone.Skin', (0.72, 0.60, 0.57), 0.45)
            mats['knit'] = make_pbr('Zone.Knit', (0.33, 0.13, 0.14), 0.85)
            mats['denim'] = make_pbr('Zone.Denim', (0.09, 0.09, 0.10), 0.80)
        else:
            for z in names:
                base = tuple(float(x) for x in np.mean(cols[z], axis=0)) if z in cols else (0.5, 0.5, 0.5)
                mats[z] = make_toon('Zone.Toon.' + z, base)
        # append zone materials to mesh (slot index: base = len(orig) + i)
        base_slot = len(me.materials)
        for z in names:
            me.materials.append(mats[z])
        idx = {z: base_slot + i for i, z in enumerate(names)}
        for i, p in enumerate(me.polygons):
            if zones[i]:
                p.material_index = idx[zones[i]]
        me.update()
        shoot('material')

        total = len(me.polygons)
        all_stats[t] = {'zonePolygonCounts': counts,
                        'zonePolygonShare': {z: round(c / total, 4) for z, c in counts.items()},
                        'materials': {z: {'type': 'pbr_zone' if t == 'realistic' else 'toon3',
                                          'baseColor': [round(float(x), 3) for x in
                                                        np.mean(cols[z], axis=0)] if z in cols else None}
                                      for z in names},
                        'renders': renders}
        (out / 'material-samples.json').write_text(json.dumps(all_stats[t], ensure_ascii=False, indent=2),
                                                     encoding='utf-8')
        print('MATERIAL_SAMPLES_OK', t, json.dumps(counts))

    (OUT / 'all-stats.json').write_text(json.dumps(all_stats, ensure_ascii=False, indent=2),
                                         encoding='utf-8')


if __name__ == '__main__':
    main()
