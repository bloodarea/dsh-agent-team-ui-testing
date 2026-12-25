"""R7-01 realistic: region render (textured + clay) for inspection.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_realistic_render.py -- \
      <blend> <out_dir> <tag> <zlo> <zhi> <views:front,side,back,threequarter> <mode:tex|clay|both> [res]

Renders an orthographic camera framed on the z-band [zlo,zhi] of the mesh.
Fixed rig: 3-point area lights, AgX, EEVEE, mid-grey world.  Never saves the .blend.
All output paths are absolute so they do not depend on Blender's relative-path rules.
"""
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def setup(res, zlo, zhi, clay, use_existing=False):
    ob = [o for o in bpy.context.scene.objects if o.type == 'MESH'][0]
    me = ob.data
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get('co', co)
    co = co.reshape(-1, 3)
    M = np.array(ob.matrix_world)
    w = co @ M[:3, :3].T + M[:3, 3]
    sel = w[(w[:, 2] >= zlo) & (w[:, 2] <= zhi)]
    lo, hi = sel.min(axis=0), sel.max(axis=0)
    ctr = (lo + hi) / 2.0
    H = float(hi[2] - lo[2])
    W = float(max(hi[0] - lo[0], hi[1] - lo[1]))

    sc = bpy.context.scene
    sc.render.engine = 'BLENDER_EEVEE'
    sc.render.resolution_x = res
    sc.render.resolution_y = res
    sc.render.film_transparent = False
    sc.render.image_settings.file_format = 'PNG'
    sc.render.image_settings.color_mode = 'RGB'
    sc.view_settings.view_transform = 'AgX'
    if sc.world is None:
        sc.world = bpy.data.worlds.new('W')
    sc.world.use_nodes = True
    sc.world.node_tree.nodes['Background'].inputs[0].default_value = (0.16, 0.165, 0.18, 1)

    if clay:
        m = bpy.data.materials.new('Clay')
        m.use_nodes = True
        b = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        b.inputs['Base Color'].default_value = (0.62, 0.61, 0.59, 1)
        b.inputs['Roughness'].default_value = 0.52
        me.materials.clear()
        me.materials.append(m)

    k = H / 0.30
    mid = Vector((float(ctr[0]), float(ctr[1]), float(ctr[2])))
    for role, pos, energy, size in [('Key', (-1.6 * k, -2.2 * k, 1.9 * k), 260 * k * k, 1.4 * k),
                                    ('Fill', (1.7 * k, -2.0 * k, 1.4 * k), 130 * k * k, 1.7 * k),
                                    ('Rim', (0.4 * k, 1.8 * k, 1.9 * k), 170 * k * k, 1.4 * k)]:
        ld = bpy.data.lights.new('L.' + role, 'AREA')
        ld.energy, ld.size = energy, size
        o = bpy.data.objects.new('L.' + role, ld)
        sc.collection.objects.link(o)
        o.location = mid + Vector(pos)
        look_at(o, mid)

    cd = bpy.data.cameras.new('Cam')
    cam = bpy.data.objects.new('Cam', cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = 'ORTHO'
    cd.ortho_scale = max(W, H) * 1.08
    cd.clip_start, cd.clip_end = 0.005, 100.0
    return cam, mid, cd.ortho_scale


def place_cam(cam, center, dist, az_deg):
    a = math.radians(az_deg)
    cam.location = (center[0] + dist * math.sin(a), center[1] - dist * math.cos(a), center[2])
    look_at(cam, center)


def main():
    a = sys.argv[sys.argv.index("--") + 1:]
    blend, out_dir, tag = a[0], Path(a[1]).resolve(), a[2]
    zlo, zhi = float(a[3]), float(a[4])
    views = a[5].split(",")
    mode = a[6]
    res = int(a[7]) if len(a) > 7 else 900
    out_dir.mkdir(parents=True, exist_ok=True)
    rec = {"blend": blend, "z": [zlo, zhi], "views": views, "res": res, "files": [], "passes": []}
    passes = [("tex", False), ("clay", True)] if mode == "both" else [(mode, mode == "clay")]
    for name, clay in passes:
        bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
        cam, mid, osc = setup(res, zlo, zhi, clay)
        for v in views:
            az = {"front": 90, "side": 0, "back": 270, "threequarter": 135}[v]
            place_cam(cam, mid, 3.0, az)
            p = out_dir / f"{tag}_{v}_{name}.png"
            bpy.context.scene.render.filepath = str(p)
            bpy.ops.render.render(write_still=True)
            rec["files"].append(str(p))
            print("RENDER_OK", p)
        rec["passes"].append({"name": name, "ortho_scale": round(float(osc), 4),
                              "center": [round(float(x), 4) for x in mid]})
    (out_dir / f"{tag}_render.json").write_text(json.dumps(rec, indent=1), encoding="utf-8")
    print("RENDER_DONE", len(rec["files"]))


main()
