"""R5 projection experiment (anime face): front camera, face mask, single-view projection.

Steps (Blender):
  1. import anime textured.glb, C(1e-6) weld + smooth
  2. render the front face-closeup camera with the ORIGINAL texture  -> orig_front.png
  3. create UV 'ProjFront' = planar front projection calibrated to the reference crop bbox
  4. assign the projected reference ONLY to the eye/mouth face mask  -> proj_front.png
  5. render 45 degree to check  -> proj_45.png
Also writes calibration.json (camera, ortho, bbox) for the overlay builder.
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
    opt = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = opt.out.resolve()
    out.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(GLB))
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

    # scene / camera (same rig as material samples face_closeup)
    k = H / 1.68
    scene.render.engine = 'BLENDER_EEVEE'
    scene.render.resolution_x = 720
    scene.render.resolution_y = 1080
    scene.render.image_settings.file_format = 'PNG'
    scene.render.film_transparent = True
    scene.view_settings.view_transform = 'AgX'
    if scene.world is None:
        scene.world = bpy.data.worlds.new('ProjWorld')
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get('Background')
    if bg:
        bg.inputs[0].default_value = (0.05, 0.05, 0.06, 1)
    for role, pos, energy in [('Key', (-2.5 * k, -4 * k, 3.4 * k), 420 * k * k),
                              ('Fill', (2.6 * k, -3.5 * k, 2.4 * k), 220 * k * k),
                              ('Rim', (.5 * k, 2.7 * k, 3.4 * k), 300 * k * k)]:
        ld = bpy.data.lights.new('Pr.' + role, 'AREA')
        ld.energy, ld.size = energy, 2.0 * k
        o = bpy.data.objects.new('Pr.' + role, ld)
        scene.collection.objects.link(o)
        o.location = (cx + pos[0], cy + pos[1], pos[2])
        look_at(o, (cx, cy, (lo.z + hi.z) / 2 + H * 0.05))
    cam_d = bpy.data.cameras.new('ProjCam')
    cam = bpy.data.objects.new('ProjCam', cam_d)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam_d.type = 'ORTHO'

    cz = hi.z - H * 0.10
    S = H * 0.30
    cam.location = (cx, cy - 4, cz)
    look_at(cam, (cx, cy, cz))
    cam_d.ortho_scale = S

    scene.render.filepath = str(out / 'orig_front.png')
    bpy.ops.render.render(write_still=True)

    # ---- calibration: pixel <-> world (ortho: S spans 1080 px vertically) ----
    upp = S / 1080.0

    def px_of(x, z):
        return 360 + (x - cx) / upp, 540 - (z - cz) / upp

    # ---- reference bbox (foreground via corner-bg diff, reused idea from measure_r2_landmarks)
    img = bpy.data.images.load(str(REF))
    w, h = img.size
    arr = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)[::-1, :, :3]  # top-left

    # ---- ProjFront UV map: map render pixel -> reference image pixel ----
    # The reference crop covers the same head closeup. Use a simple affine fit to the
    # frame: reference full image <-> the whole face_closeup frame.
    uvlay = me.uv_layers.new(name='ProjFront')
    # use exact frame mapping (reference resized to the same 720x1080 frame)
    for li, loop in enumerate(me.loops):
        v = me.vertices[loop.vertex_index].co
        px, py = px_of(v.x, v.z)
        uvlay.data[li].uv = (min(1, max(0, px / 720.0)), 1.0 - min(1, max(0, py / 1080.0)))

    # ---- face (eye/mouth) mask: front-facing polygons inside the central face box ----
    # face box derived from the frame: central x in [0.30,0.70] of width, z in [0.45,0.72] of height
    nface = 0
    for p in me.polygons:
        c = obj.matrix_world @ p.center
        n = p.normal
        in_box = (abs(c.x - cx) < 0.095) and (0.74 < c.z < 0.90) and (c.y < cy)
        if in_box and n.y < 0.0:
            p.material_index = 1
            nface += 1
        else:
            p.material_index = 0
    # material 0 = original, material 1 = projection material (reference texture)
    proj_mat = bpy.data.materials.new('ProjFaceAnime')
    proj_mat.use_nodes = True
    nt = proj_mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    tex = nt.nodes.new('ShaderNodeTexImage')
    tex.image = img
    tex.extension = 'CLIP'
    nt.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
    bsh = bsdf.inputs.get('Emission Strength')
    if bsh is not None:
        bsh.default_value = 0.0
    me.materials.append(proj_mat)

    scene.render.filepath = str(out / 'proj_front.png')
    bpy.ops.render.render(write_still=True)

    # 45 degree check
    import math
    cam.location = (cx + 4 * math.sin(math.radians(45)), cy - 4 * math.cos(math.radians(45)), cz)
    look_at(cam, (cx, cy, cz))
    scene.render.filepath = str(out / 'proj_45.png')
    bpy.ops.render.render(write_still=True)

    cal = {'target': 'anime', 'pixelPerMetre': round(1.0 / upp, 2), 'orthoScale': S,
           'camCenter': [cx, cy, cz], 'refSize': [w, h], 'frame': [720, 1080],
           'faceMaskPolygons': nface, 'faceBox': '|x-cx|<0.095, 0.74<z<0.90, y<cy, n.y<0'}
    (out / 'calibration.json').write_text(json.dumps(cal, ensure_ascii=False, indent=2),
                                           encoding='utf-8')
    print('PROJ_OK', json.dumps(cal))


if __name__ == '__main__':
    main()
