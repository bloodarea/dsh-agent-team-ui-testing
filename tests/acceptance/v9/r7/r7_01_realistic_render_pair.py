"""R7-01 realistic: before/after close-ups on an identical camera.

Same rig as r7_01_realistic_render.py but the framing is given EXPLICITLY (centre +
orthographic scale) so the before and the after shot use the exact same camera.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_realistic_render_pair.py -- \
      <blend> <out_dir> <tag> <cx> <cy> <cz> <ortho_scale> <views> <tex|clay|both> [res]

views: comma list of front (az=90, i.e. camera at +x looking -x), side (az=0), back (az=270),
       threequarter (az=45), neckhigh (az=90 with a 20 deg downward tilt).
Output files: <tag>_<view>_<tex|clay>.png  (absolute paths, never saves the .blend)
"""
import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def main():
    a = sys.argv[sys.argv.index("--") + 1:]
    blend, out_dir, tag = a[0], a[1], a[2]
    cx, cy, cz, ortho = float(a[3]), float(a[4]), float(a[5]), float(a[6])
    views = a[7].split(",") if a[7] != "-" else ["front"]
    mode = a[8] if len(a) > 8 else "both"
    res = int(a[9]) if len(a) > 9 else 900
    if "//" in blend or not Path(blend).is_absolute():
        raise SystemExit(f"blend path must be absolute: {blend}")
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)

    objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    ob = objs[0]
    print("PAIR_RENDER", blend, "objects", len(objs), "verts", len(ob.data.vertices))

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
    sc.world.node_tree.nodes['Background'].inputs[0].default_value = (0.17, 0.175, 0.19, 1)

    # 3-point area lights, distance-scaled with the ortho scale
    d = ortho * 2.2
    for name, loc, energy, size in (
        ("key", (d * 0.75, -d * 0.65, d * 0.85), 900, ortho * 1.4),
        ("fill", (-d * 0.85, -d * 0.45, d * 0.25), 320, ortho * 1.8),
        ("rim", (-d * 0.25, d * 0.95, d * 0.65), 520, ortho * 1.2),
    ):
        if name in bpy.data.objects:
            continue
        lt = bpy.data.lights.new(name, 'AREA')
        lt.energy = energy
        lt.size = size
        lo = bpy.data.objects.new(name, lt)
        lo.location = (cx + loc[0], cy + loc[1], cz + loc[2])
        look_at(lo, (cx, cy, cz))
        sc.collection.objects.link(lo)

    cam_d = bpy.data.cameras.new("cam")
    cam_d.type = 'ORTHO'
    cam_d.ortho_scale = ortho
    cam = bpy.data.objects.new("cam", cam_d)
    sc.collection.objects.link(cam)
    sc.camera = cam

    view_spec = {
        "front": (90.0, 0.0),
        "side": (0.0, 0.0),
        "back": (270.0, 0.0),
        "threequarter": (45.0, 0.0),
        "neckhigh": (90.0, 20.0),
        "neckside": (0.0, 20.0),
    }
    target = Vector((cx, cy, cz))
    dist = ortho * 3.0
    produced = []
    for m in (["tex", "clay"] if mode == "both" else [mode]):
        if m == "clay":
            clay = bpy.data.materials.new("Clay")
            clay.use_nodes = True
            b = next(n for n in clay.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
            b.inputs['Base Color'].default_value = (0.62, 0.61, 0.59, 1)
            b.inputs['Roughness'].default_value = 0.52
            ob.data.materials.clear()
            ob.data.materials.append(clay)
        for v in views:
            az, elev = view_spec[v]
            azr = az if az <= 180 else az - 360
            import math
            a_r = math.radians(azr)
            e_r = math.radians(elev)
            cam.location = (cx + dist * math.sin(a_r) * math.cos(e_r),
                            cy - dist * math.cos(a_r) * math.cos(e_r),
                            cz + dist * math.sin(e_r))
            look_at(cam, target)
            out = str(Path(out_dir).resolve() / f"{tag}_{v}_{m}.png")
            sc.render.filepath = out
            bpy.ops.render.render(write_still=True)
            produced.append(out)
            print("RENDERED", out)
    print("PAIR_RENDER_DONE", json.dumps(produced))


main()
