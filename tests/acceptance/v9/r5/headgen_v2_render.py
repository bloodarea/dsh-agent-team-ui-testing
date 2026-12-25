"""R5 v2 head generation - gray-model renders for reference comparison.

Two framings per azimuth:
  full_<az>.png : whole bust, ortho scale = max(H, W) * 1.05   (proportion check)
  head_<az>.png : head-framed, chin/neck at the lower third      (face-to-face comparison)

Azimuth convention: az = 0 -> camera on -Y (front).  az > 0 -> camera swings to +X.
  az = 0    front                    az = -90  right profile, face points frame-RIGHT
  az = +90  face points frame-left   az = 180  back

CLI:
  blender -b --factory-startup --python-exit-code 1 --python headgen_v2_render.py -- \
      --style realistic --azs 0,25,-25,90,-90,180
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
RUN = ROOT / 'tests/acceptance/runs/v9-r5-head-gen-v2'


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def neck_z(co, nbins=260):
    """z of the narrowest *central* x-run in the middle band of the bust.

    The plain bbox width per slice is dominated by hair, so measure the contiguous
    x-interval that contains x = 0 (the neck is the only place where the body
    cross-section through the midline is narrow).
    """
    zlo, zhi = float(co[:, 2].min()), float(co[:, 2].max())
    xlo, xhi = float(co[:, 0].min()), float(co[:, 0].max())
    bw = (xhi - xlo) / nbins
    best = None
    for i in range(25, 70):
        a = zlo + (zhi - zlo) * i / 100.0
        b = zlo + (zhi - zlo) * (i + 1) / 100.0
        sub = co[(co[:, 2] >= a) & (co[:, 2] < b)]
        if len(sub) < 80:
            continue
        occ = np.zeros(nbins, dtype=bool)
        idx = np.clip(((sub[:, 0] - xlo) / bw).astype(int), 0, nbins - 1)
        occ[idx] = True
        c = int(np.clip((0.0 - xlo) / bw, 0, nbins - 1))
        if not occ[c]:
            continue
        l = c
        while l > 0 and occ[l - 1]:
            l -= 1
        r = c
        while r < nbins - 1 and occ[r + 1]:
            r += 1
        w = (r - l + 1) * bw
        if best is None or w < best[1]:
            best = (float((a + b) / 2), float(w))
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--style', required=True)
    ap.add_argument('--azs', default='0,25,-25,90,-90,180')
    ap.add_argument('--res', type=int, default=900)
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])

    out = RUN / args.style
    glb = out / 'head.glb'
    if not glb.exists():
        raise SystemExit('missing ' + str(glb))

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    main_obj = max(meshes, key=lambda o: len(o.data.polygons))
    for o in meshes:
        if o is not main_obj:
            o.select_set(True)
    bpy.context.view_layer.objects.active = main_obj
    if len(meshes) > 1:
        bpy.ops.object.join()

    me = main_obj.data
    for p in me.polygons:
        p.use_smooth = True

    co = np.empty(len(me.vertices) * 3, dtype=np.float64)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    M = np.array(main_obj.matrix_world)
    w = co @ M[:3, :3].T + M[:3, 3]
    lo, hi = w.min(axis=0), w.max(axis=0)
    ctr = (lo + hi) / 2.0
    width, depth, height = (float(v) for v in (hi - lo).tolist())

    main_obj.location.x -= ctr[0]
    main_obj.location.y -= ctr[1]
    main_obj.location.z -= lo[2]
    bpy.context.view_layer.update()

    nz = neck_z(w)
    # convert to the post-move frame (the object was shifted so that lo[2] -> 0)
    neck_center, neck_width = (nz if nz else (height * 0.72 + lo[2], 0.0))
    neck_center = float(neck_center - lo[2])
    head_h = height - neck_center

    g = bpy.data.materials.new('GrayModel')
    g.use_nodes = True
    b = next(n for n in g.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (0.60, 0.59, 0.57, 1)
    b.inputs['Roughness'].default_value = 0.55
    me.materials.clear()
    me.materials.append(g)

    sc = bpy.context.scene
    sc.render.engine = 'BLENDER_EEVEE'
    sc.render.resolution_x = args.res
    sc.render.resolution_y = args.res
    sc.render.film_transparent = True
    sc.render.image_settings.file_format = 'PNG'
    sc.render.image_settings.color_mode = 'RGBA'
    sc.view_settings.view_transform = 'AgX'
    if sc.world is None:
        sc.world = bpy.data.worlds.new('W')
    sc.world.use_nodes = True
    sc.world.node_tree.nodes['Background'].inputs[0].default_value = (0.045, 0.046, 0.05, 1)

    H = max(height, width)
    k = H / 1.7
    for role, pos, energy in [('Key', (-2.4 * k, -3.6 * k, 3.2 * k), 460 * k * k),
                              ('Fill', (2.5 * k, -3.2 * k, 2.2 * k), 240 * k * k),
                              ('Rim', (0.6 * k, 2.6 * k, 3.2 * k), 320 * k * k)]:
        ld = bpy.data.lights.new('L.' + role, 'AREA')
        ld.energy, ld.size = energy, 2.0 * k
        o = bpy.data.objects.new('L.' + role, ld)
        sc.collection.objects.link(o)
        o.location = Vector((pos[0], pos[1], height * 0.5 + pos[2]))
        look_at(o, (0, 0, height * 0.5))

    cd = bpy.data.cameras.new('Cam')
    cam = bpy.data.objects.new('Cam', cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = 'ORTHO'
    R = 8.0 * k

    frames = {
        'full': {'center_z': height * 0.5, 'scale': H * 1.05},
        'head': {'center_z': neck_center + head_h * 0.50, 'scale': head_h * 1.45},
    }

    shots = {}
    for fname, f in frames.items():
        cd.ortho_scale = f['scale']
        for az in [float(a) for a in args.azs.split(',')]:
            a = math.radians(az)
            center = Vector((0.0, 0.0, f['center_z']))
            cam.location = (center.x + R * math.sin(a), center.y - R * math.cos(a), center.z)
            look_at(cam, center)
            tag = ('%+d' % az).replace('+', 'p').replace('-', 'm')
            name = '%s_%s.png' % (fname, tag)
            sc.render.filepath = str(out / name)
            bpy.ops.render.render(write_still=True)
            shots['%s@%g' % (fname, az)] = name

    def alpha_stats(path):
        img = bpy.data.images.load(str(path), check_existing=False)
        px = np.array(img.pixels[:], dtype=np.float32).reshape(img.size[1], img.size[0], 4)
        bpy.data.images.remove(img)
        a = px[..., 3] > 0.5
        if not a.any():
            return None
        ys, xs = np.nonzero(a)
        hh, ww = a.shape
        return {
            'bbox_px': [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())],
            'bbox_h_frac': round(float((ys.max() - ys.min() + 1) / hh), 4),
            'bbox_w_frac': round(float((xs.max() - xs.min() + 1) / ww), 4),
            'area_frac': round(float(a.mean()), 4),
            'com_x_norm': round(float((xs.mean() / (ww - 1)) * 2 - 1), 4),
        }

    stats = {
        'style': args.style,
        'source': str(glb.relative_to(ROOT)),
        'faces': int(len(me.polygons)),
        'verts': int(len(me.vertices)),
        'bbox_extents_zup': [round(float(v), 4) for v in (hi - lo).tolist()],
        'height': round(height, 4),
        'width': round(width, 4),
        'depth': round(depth, 4),
        'neck': {'z': round(neck_center, 4), 'width': round(neck_width, 4),
                 'head_height_est': round(head_h, 4),
                 'head_height_over_total': round(head_h / height, 4)},
        'shots': shots,
        'silhouette': {key: alpha_stats(out / name) for key, name in shots.items()},
    }
    (out / 'render-stats.json').write_text(json.dumps(stats, indent=2), encoding='utf-8')
    print('RENDER_OK ' + json.dumps({k: v for k, v in stats.items() if k != 'silhouette'}))


if __name__ == '__main__':
    main()
