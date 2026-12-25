"""R5 eyes experiment - step 2: parametric eye rebuild on the generated heads.

Realistic: remove the fused thick eyewear in the eye discs, cut a lid opening, drop in
           eyeballs + iris + pupil, and rebuild thin round frames (rim torus + bridge +
           temples) sized from the measured lens radius.
Anime    : keep the existing convex eye area and add separate sclera shell + iris +
           pupil + highlight + lash arc (colours sampled from the 41f2 plate).

Anchors are CLI parameters measured in step 1 (eyes_probe / eyes_refmeasure):
  --ipd / --z-eye / --eye-r / --lens-r

CLI:
  blender -b --factory-startup --python-exit-code 1 --python eyes_build.py -- \
      --style realistic --ipd 0.20 --z-eye 0.62 --eye-r 0.052 --lens-r 0.075
"""
import sys
sys.dont_write_bytecode = True

import argparse
import json
import math
from pathlib import Path

import bpy
import bmesh
import numpy as np
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / 'tests/acceptance/runs/v9-r5-head-gen-v2'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-eyes-v1'

COLORS = {   # (rgb linear-ish, sampled from the plates by eye/material probe)
    'sclera': (0.90, 0.88, 0.86),
    'iris_anime': (0.62, 0.26, 0.05),
    'iris_real': (0.30, 0.16, 0.07),
    'pupil': (0.02, 0.015, 0.012),
    'highlight': (1.0, 1.0, 1.0),
    'frame': (0.045, 0.045, 0.05),
    'lash': (0.03, 0.02, 0.02),
}


def mat(name, color, rough=0.45, metal=0.0, emit=0.0):
    m = bpy.data.materials.get(name)
    if m:
        return m
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (*color, 1)
    b.inputs['Roughness'].default_value = rough
    b.inputs['Metallic'].default_value = metal
    if emit:
        b.inputs['Emission Color'].default_value = (*color, 1)
        b.inputs['Emission Strength'].default_value = emit
    return m


def surface_y(world, x, z, y_from=-3.0):
    """first front-facing hit along +Y at (x,z)."""
    band = (np.abs(world[:, 0] - x) < 0.006) & (np.abs(world[:, 2] - z) < 0.006)
    if band.sum() < 3:
        band = (np.abs(world[:, 0] - x) < 0.02) & (np.abs(world[:, 2] - z) < 0.02)
    sub = world[band]
    if not len(sub):
        return y_from
    return float(sub[:, 1].min())


def add_uv_sphere(loc, radius, name, material, segs=32, rings=16, scale=(1, 1, 1)):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=segs, ring_count=rings, radius=radius, location=loc)
    o = bpy.context.active_object
    o.name = name
    o.scale = scale
    o.data.materials.append(material)
    for p in o.data.polygons:
        p.use_smooth = True
    return o


def add_torus(loc, major, minor, name, material, rot=(math.pi / 2, 0, 0)):
    bpy.ops.mesh.primitive_torus_add(location=loc, major_radius=major, minor_radius=minor,
                                     major_segments=64, minor_segments=12, rotation=rot)
    o = bpy.context.active_object
    o.name = name
    o.data.materials.append(material)
    for p in o.data.polygons:
        p.use_smooth = True
    return o


def add_cyl(p1, p2, radius, name, material, verts=16):
    p1, p2 = Vector(p1), Vector(p2)
    d = p2 - p1
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=radius, depth=d.length,
                                        location=(p1 + p2) / 2)
    o = bpy.context.active_object
    o.name = name
    o.rotation_euler = d.to_track_quat('Z', 'Y').to_euler()
    o.data.materials.append(material)
    for p in o.data.polygons:
        p.use_smooth = True
    return o


def cut_disc(obj, cx, cz, radius, y_max, world):
    """delete faces inside a front-facing disc (lid opening / eyewear removal)."""
    return cut_ring(obj, cx, cz, 0.0, radius, y_max)


def cut_ring(obj, cx, cz, r_in, r_out, y_max):
    """delete faces inside a front-facing annulus (r_in..r_out)."""
    me = obj.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    kill = []
    for f in bm.faces:
        c = f.calc_center_median()
        d = (c.x - cx) ** 2 + (c.z - cz) ** 2
        if r_in ** 2 <= d < r_out ** 2 and c.y < y_max:
            kill.append(f)
    bmesh.ops.delete(bm, geom=kill, context='FACES')
    bm.to_mesh(me)
    bm.free()
    me.update()
    return len(kill)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--style', required=True, choices=['realistic', 'anime'])
    ap.add_argument('--ipd', type=float, required=True)
    ap.add_argument('--z-eye', type=float, required=True)
    ap.add_argument('--eye-r', type=float, required=True)
    ap.add_argument('--lens-r', type=float, required=True)
    ap.add_argument('--cut', type=float, default=0.55, help='lid opening radius / eye radius')
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])

    out = OUT / args.style
    out.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(SRC / args.style / 'head.glb'))
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    head = max(meshes, key=lambda o: len(o.data.polygons))
    for o in meshes:
        if o is not head:
            o.select_set(True)
    bpy.context.view_layer.objects.active = head
    if len(meshes) > 1:
        bpy.ops.object.join()

    me = head.data
    co = np.empty(len(me.vertices) * 3, dtype=np.float64)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    M = np.array(head.matrix_world)
    world = co @ M[:3, :3].T + M[:3, 3]
    lo, hi = world.min(axis=0), world.max(axis=0)
    W = float(hi[0] - lo[0])
    H = float(hi[2] - lo[2])

    ex = args.ipd / 2.0
    z = args.z_eye
    yL = surface_y(world, -ex, z)
    yR = surface_y(world, ex, z)
    y_face = (yL + yR) / 2.0

    report = {'style': args.style, 'params': vars(args).copy() if False else {
        'ipd': args.ipd, 'z_eye': args.z_eye, 'eye_r': args.eye_r, 'lens_r': args.lens_r},
        'model': {'width': round(W, 4), 'height': round(H, 4),
                  'face_y_at_eye': round(y_face, 4),
                  'eye_centres': [[round(-ex, 4), round(yL, 4), round(z, 4)],
                                  [round(ex, 4), round(yR, 4), round(z, 4)]]},
        'ops': {}}

    m_sclera = mat('EyeSclera', COLORS['sclera'], 0.25)
    m_iris = mat('EyeIris', COLORS['iris_anime' if args.style == 'anime' else 'iris_real'], 0.35)
    m_pupil = mat('EyePupil', COLORS['pupil'], 0.3)
    m_hi = mat('EyeHighlight', COLORS['highlight'], 0.1, emit=1.2)
    m_frame = mat('Frame', COLORS['frame'], 0.35, metal=0.55)
    m_lash = mat('Lash', COLORS['lash'], 0.5)

    if args.style == 'realistic':
        # 1) fused eyewear removal: cut the thick FRAME RING only (keep the lid skin
        #    inside the lens so the eye socket does not become a rectangular hole)
        cut_glasses = 0.0
        for sgn in (-1, 1):
            cut_glasses += cut_ring(head, sgn * ex, z, args.lens_r * 0.55,
                                    args.lens_r * 1.20, y_face + 0.030)
        # 2) lid opening
        cut_lid = 0.0
        for sgn in (-1, 1):
            cut_lid += cut_disc(head, sgn * ex, z, args.eye_r * 0.80, y_face + 0.030, world)
        report['ops'].update({'faces_removed_eyewear': cut_glasses, 'faces_removed_lid': cut_lid})
        # 3) eyeballs + iris + pupil + highlight
        for sgn in (-1, 1):
            c = (sgn * ex, y_face + args.eye_r * 0.30, z)
            add_uv_sphere(c, args.eye_r, f'eyeball_{sgn}', m_sclera)
            add_uv_sphere((c[0], c[1] - args.eye_r * 0.86, c[2]), args.eye_r * 0.46,
                          f'iris_{sgn}', m_iris, 24, 12, scale=(1, 0.35, 1))
            add_uv_sphere((c[0], c[1] - args.eye_r * 1.02, c[2]), args.eye_r * 0.20,
                          f'pupil_{sgn}', m_pupil, 20, 10, scale=(1, 0.3, 1))
            add_uv_sphere((c[0] - args.eye_r * 0.22, c[1] - args.eye_r * 1.06, c[2] + args.eye_r * 0.22),
                          args.eye_r * 0.11, f'hi_{sgn}', m_hi, 16, 8, scale=(1, 0.4, 1))
        # 4) thin round frames + bridge + temples
        fr = args.lens_r
        for sgn in (-1, 1):
            add_torus((sgn * ex, y_face - fr * 0.30, z), fr, W * 0.0035, f'rim_{sgn}', m_frame)
        add_cyl((-ex + fr * 0.92, y_face - fr * 0.30, z), (ex - fr * 0.92, y_face - fr * 0.30, z),
                W * 0.0030, 'bridge', m_frame)
        for sgn in (-1, 1):
            p1 = (sgn * (ex + fr * 0.95), y_face - fr * 0.25, z + fr * 0.05)
            p2 = (sgn * (ex + fr * 1.9), y_face + W * 0.055, z + fr * 0.12)
            add_cyl(p1, p2, W * 0.0028, f'temple_{sgn}', m_frame)
    else:
        # anime: no cutting, add a lids/sclera shell + iris stack on the existing convex eye
        for sgn in (-1, 1):
            yS = surface_y(world, sgn * ex, z)
            c = (sgn * ex, yS - args.eye_r * 0.30, z)
            add_uv_sphere(c, args.eye_r, f'sclera_{sgn}', m_sclera, 40, 20, scale=(1.0, 0.55, 0.86))
            add_uv_sphere((c[0], c[1] - args.eye_r * 0.42, c[2] - args.eye_r * 0.02),
                          args.eye_r * 0.60, f'iris_{sgn}', m_iris, 32, 16, scale=(1, 0.30, 1))
            add_uv_sphere((c[0], c[1] - args.eye_r * 0.55, c[2] - args.eye_r * 0.02),
                          args.eye_r * 0.26, f'pupil_{sgn}', m_pupil, 24, 12, scale=(1, 0.25, 1))
            add_uv_sphere((c[0] - args.eye_r * 0.26, c[1] - args.eye_r * 0.62, c[2] + args.eye_r * 0.30),
                          args.eye_r * 0.15, f'hi_{sgn}', m_hi, 16, 8, scale=(1, 0.35, 1))
            # upper lash arc
            for i in range(7):
                t = -0.85 + 1.7 * i / 6.0
                lx = c[0] + t * args.eye_r * 0.95
                lz = z + args.eye_r * (0.62 - 0.30 * t * t)
                add_uv_sphere((lx, c[1] - args.eye_r * 0.34, lz), args.eye_r * 0.085,
                              f'lash_{sgn}_{i}', m_lash, 12, 6, scale=(1.0, 0.4, 0.55))

    bpy.ops.wm.save_as_mainfile(filepath=str(out / 'head_eyes.blend'))
    report['faces_after'] = int(sum(len(o.data.polygons) for o in bpy.context.scene.objects if o.type == 'MESH'))
    report['objects_added'] = [o.name for o in bpy.context.scene.objects if o.type == 'MESH' and o is not head]
    (out / 'build.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('EYES_BUILD_OK ' + json.dumps({k: report[k] for k in ('style', 'model', 'ops', 'faces_after')}))


if __name__ == '__main__':
    main()
