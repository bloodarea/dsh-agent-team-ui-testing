"""R5 projection v2 (anime face): keypoint-registered single-view projection.

Blender part: C base -> face closeup render -> estimate eye keypoints from the
painted texture (amber/white eye polygons) -> write keypoints-render.json +
orig_front.png. (Registration fit & overlay happen in projection_v2_build.py;
then this script is re-run with --apply to project using the fitted transform.)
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
GLB = ROOT / 'tests/acceptance/evidence/v9/bodies/r3/anime-paint/textured.glb'
REF = ROOT / 'docs/internal/blender-agent/v9-input/crops/character_face.png'


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--apply', action='store_true')
    opt = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = opt.out.resolve()
    out.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(GLB))
    scene = bpy.context.scene
    obj = next(o for o in scene.objects if o.type == 'MESH')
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

    bb = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    lo = Vector((min(p.x for p in bb), min(p.y for p in bb), min(p.z for p in bb)))
    hi = Vector((max(p.x for p in bb), max(p.y for p in bb), max(p.z for p in bb)))
    H = hi.z - lo.z
    cx, cy = (lo.x + hi.x) / 2, (lo.y + hi.y) / 2

    k = H / 1.68
    scene.render.engine = 'BLENDER_EEVEE'
    scene.render.resolution_x = 720
    scene.render.resolution_y = 1080
    scene.render.image_settings.file_format = 'PNG'
    scene.render.film_transparent = True
    scene.view_settings.view_transform = 'AgX'
    if scene.world is None:
        scene.world = bpy.data.worlds.new('ProjWorld2')
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get('Background')
    if bg:
        bg.inputs[0].default_value = (0.05, 0.05, 0.06, 1)
    for role, pos, energy in [('Key', (-2.5 * k, -4 * k, 3.4 * k), 420 * k * k),
                              ('Fill', (2.6 * k, -3.5 * k, 2.4 * k), 220 * k * k),
                              ('Rim', (.5 * k, 2.7 * k, 3.4 * k), 300 * k * k)]:
        ld = bpy.data.lights.new('P2.' + role, 'AREA')
        ld.energy, ld.size = energy, 2.0 * k
        o = bpy.data.objects.new('P2.' + role, ld)
        scene.collection.objects.link(o)
        o.location = (cx + pos[0], cy + pos[1], pos[2])
        look_at(o, (cx, cy, (lo.z + hi.z) / 2 + H * 0.05))

    cam_d = bpy.data.cameras.new('ProjCam2')
    cam = bpy.data.objects.new('ProjCam2', cam_d)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam_d.type = 'ORTHO'
    cz = hi.z - H * 0.10
    S = H * 0.30
    cam.location = (cx, cy - 4, cz)
    look_at(cam, (cx, cy, cz))
    cam_d.ortho_scale = S
    upp = S / 1080.0

    def px_of(x, z):
        return 360 + (x - cx) / upp, 540 - (z - cz) / upp

    if not opt.apply:
        scene.render.filepath = str(out / 'orig_front.png')
        bpy.ops.render.render(write_still=True)

        # eye keypoints from painted texture per-polygon colours
        img = next(i for i in bpy.data.images if i.size[0] > 0)
        w, h = img.size
        buf = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(buf)
        tex = buf.reshape(h, w, 4)[:, :, :3]
        uvl = me.uv_layers.active.data
        pts = []
        for p in me.polygons:
            c = obj.matrix_world @ p.center
            if not (c.y < cy and abs(c.x - cx) < 0.095 and 0.74 < c.z < 0.90):
                continue
            us = [uvl[i].uv[0] for i in p.loop_indices]
            vs = [uvl[i].uv[1] for i in p.loop_indices]
            u = sum(us) / len(us) % 1.0
            v = sum(vs) / len(vs) % 1.0
            col = tex[min(h - 1, int(v * h)), min(w - 1, int(u * w))]
            r, g, b = map(float, col)
            if (r > 0.7 and g > 0.7 and b > 0.7) or (r > 0.45 and g > 0.30 and b < 0.30):
                pts.append((c.x, c.z, r, g, b))
        pts = np.array(pts)
        left = pts[pts[:, 0] < cx]
        right = pts[pts[:, 0] > cx]
        kp = {}
        for nm, grp in (('eyeL', left), ('eyeR', right)):
            if len(grp):
                mx, mz = grp[:, 0].mean(), grp[:, 1].mean()
                px, py = px_of(mx, mz)
                kp[nm] = [round(px, 1), round(py, 1)]
        cal = {'pixelPerMetre': round(1 / upp, 2), 'orthoScale': S,
               'camCenter': [cx, cy, cz], 'frame': [720, 1080],
               'eyePolygons': int(len(pts)), 'renderKeypoints': kp}
        (out / 'keypoints-render.json').write_text(json.dumps(cal, ensure_ascii=False, indent=2),
                                                      encoding='utf-8')
        print('KPT_RENDER_OK', json.dumps(cal))
        return

    # ---- apply: transform (2D similarity ref = s*render + t) from registration.json ----
    reg = json.loads((out / 'registration.json').read_text(encoding='utf-8'))
    import math as _m
    s, tx, ty = reg['s'], reg['tx'], reg['ty']
    th = reg.get('theta', 0.0)
    _c, _sn = _m.cos(th), _m.sin(th)
    ref_img = bpy.data.images.load(str(REF))
    rw, rh = ref_img.size

    uvlay = me.uv_layers.new(name='ProjFront')
    for li, loop in enumerate(me.loops):
        v = me.vertices[loop.vertex_index].co
        px, py = px_of(v.x, v.z)
        rx = s * (_c * px - _sn * py) + tx
        ry = s * (_sn * px + _c * py) + ty
        uvlay.data[li].uv = (min(1, max(0, rx / rw)), 1.0 - min(1, max(0, ry / rh)))

    # face mask: only eye/mouth band (front-facing) uses the projected reference
    nface = 0
    for p in me.polygons:
        c = obj.matrix_world @ p.center
        n = p.normal
        if c.y < cy and abs(c.x - cx) < 0.095 and 0.76 < c.z < 0.90 and n.y < 0:
            p.material_index = 1
            nface += 1
        else:
            p.material_index = 0

    proj_mat = bpy.data.materials.new('ProjFaceAnimeV2')
    proj_mat.use_nodes = True
    nt = proj_mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    tex = nt.nodes.new('ShaderNodeTexImage')
    tex.image = ref_img
    tex.extension = 'CLIP'
    nt.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
    me.materials.append(proj_mat)

    scene.render.filepath = str(out / 'proj_front.png')
    bpy.ops.render.render(write_still=True)

    import math
    cam.location = (cx + 4 * math.sin(math.radians(45)), cy - 4 * math.cos(math.radians(45)), cz)
    look_at(cam, (cx, cy, cz))
    scene.render.filepath = str(out / 'proj_45.png')
    bpy.ops.render.render(write_still=True)

    (out / 'apply-report.json').write_text(json.dumps(
        {'maskPolygons': nface, 's': s, 'tx': tx, 'ty': ty}, ensure_ascii=False, indent=2),
        encoding='utf-8')
    print('PROJ_V2_APPLY_OK', nface)


if __name__ == '__main__':
    main()
