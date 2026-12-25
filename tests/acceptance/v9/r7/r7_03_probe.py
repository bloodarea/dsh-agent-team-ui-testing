"""R7-03 per-scene measurement probe (candidate baseline or fixed copy).

Run inside Blender, one scene per invocation:

  "D:/Blender 5.3/blender.exe" -b --factory-startup --python-exit-code 1 \
      --python tests/acceptance/v9/r7/r7_03_probe.py -- \
      --scene canteen --blend <path.blend> --tag baseline --out <dir> [--render]

Writes into ``--out/<tag>/``:
  measure.json   scale per panel (aggregate + per object), contact graph,
                 continuous passage path, per-object dims, panel status
  iso.png        same R5 iso camera  (with --render)
  closeup.png    same R5 closeup camera (with --render)

Read-only: the .blend is never saved.
"""
import argparse
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE))

import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402

import r7_03_common as C  # noqa: E402

VIEWS = {
    "iso": ((10, -12, 8.8), (0, 0, 1.1), 42),
    "closeup": ((3.4, -4.8, 3.0), (1.2, .6, 1.55), 58),
}


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def ensure_camera(scene):
    cam = scene.camera
    if cam is None:
        data = bpy.data.cameras.new("R703Camera")
        cam = bpy.data.objects.new("R703Camera", data)
        scene.collection.objects.link(cam)
        scene.camera = cam
    cam.data.type = "PERSP"
    return cam


def ensure_lights(scene):
    lights = [o for o in scene.objects if o.type == "LIGHT"]
    if lights:
        return [o.name for o in lights], "scene_rig"
    for role, pos, energy, size in (("Key", (-2.5, -4, 3.4), 420, 2.0),
                                    ("Fill", (2.6, -3.5, 2.4), 220, 2.5),
                                    ("Rim", (.5, 2.7, 3.4), 300, 1.6)):
        d = bpy.data.lights.new("Studio." + role, "AREA")
        d.energy, d.size = energy, size
        d.color = (1, .95, .9) if role == "Key" else (.9, .95, 1)
        lo = bpy.data.objects.new("Studio." + role, d)
        scene.collection.objects.link(lo)
        lo.location = pos
        look_at(lo, (0, 0, 1.2))
    return [o.name for o in scene.objects if o.type == "LIGHT"], "added_studio_rig"


def render_views(scene, cam, out_dir):
    scene.render.engine = next(e for e in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE")
                               if e in [i.identifier for i in
                                        bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items])
    scene.render.resolution_x, scene.render.resolution_y = 1280, 720
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    files = []
    for view, (loc, at, lens) in VIEWS.items():
        cam.location = loc
        look_at(cam, at)
        cam.data.lens = lens
        path = out_dir / (view + ".png")
        scene.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)
        files.append({"view": view, "path": path.name,
                      "camera": {"location": list(loc), "target": list(at), "lens": lens}})
    return files


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", required=True)
    ap.add_argument("--blend", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--render", action="store_true")
    opt = ap.parse_args(argv)
    blend = Path(opt.blend)
    if not blend.is_absolute():
        blend = (ROOT / blend).resolve()
    out_dir = opt.out if opt.out.is_absolute() else (ROOT / opt.out)
    tag_dir = out_dir / opt.tag
    tag_dir.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.open_mainfile(filepath=str(blend))
    scene = bpy.context.scene
    objs = C.scene_objects(scene)
    snaps = {o.name: C.mesh_snapshot(o) for o in objs}
    floor_z, floor_name = C.floor_surface(scene, objs)

    contact = C.contact_graph(scene, snaps, objs, floor_z)
    passage = C.passage_report(scene, snaps, objs, floor_z)
    panel_rows = C.scene_panel_rows(opt.scene)
    panels = C.panel_aggregates(scene, snaps, panel_rows)
    dims = C.object_dims(scene, snaps)

    cam = ensure_camera(scene)
    light_names, light_source = ensure_lights(scene)
    render_info = render_views(scene, cam, tag_dir) if opt.render else []

    payload = {
        "schema": "v9_r7_03_measure.v1",
        "task": "R7-03",
        "scene": opt.scene,
        "tag": opt.tag,
        "blend": str(blend),
        "blendSizeBytes": blend.stat().st_size if blend.is_file() else None,
        "blenderVersion": bpy.app.version_string,
        "meshObjectCount": len(objs),
        "floor": {"surfaceZ_m": round(floor_z, 4), "object": floor_name},
        "tolerances": C.TOL,
        "contact": contact,
        "passage": passage,
        "panels": panels,
        "objectDims": dims,
        "render": {"files": render_info, "lights": light_names, "lightSource": light_source,
                   "engine": scene.render.engine,
                   "resolution": [scene.render.resolution_x, scene.render.resolution_y]},
    }
    C.dump(tag_dir / "measure.json", payload)
    print("R7_03_PROBE_OK", opt.scene, opt.tag,
          "contact", contact["classCounts"],
          "floating", contact["floatingObjects"],
          "passage", passage["maxContinuousClearance_m"], passage["status"])
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
