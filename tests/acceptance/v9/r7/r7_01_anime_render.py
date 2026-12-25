"""R7-01 anime: deterministic orthographic workbench renders for inspection / evidence.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_render.py -- <blend> <spec.json>

spec.json:
{
  "out_dir": "...",
  "shots": [
    {"name": "front", "target": [0,0,0], "dir": [0,-1,0], "ortho_scale": 1.04,
     "res": [540, 810], "shading": "texture"|"gray", "background": "studio"|"dark"|"transparent"}
  ],
  "only": ["object name", ...]   # optional: hide all other mesh/camera/light objects
}
"""
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    blend = argv[0]
    spec = json.loads(Path(argv[1]).read_text(encoding="utf-8-sig"))
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    out_dir = Path(spec["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)

    only = spec.get("only")
    if only:
        names = set(only)
        for ob in list(bpy.data.objects):
            if ob.name not in names and ob.type in {"MESH", "CURVE", "SURFACE", "META"}:
                ob.hide_render = True

    scene.render.engine = "BLENDER_WORKBENCH"
    sh = scene.display.shading
    sh.light = "STUDIO"
    sh.show_shadows = False
    sh.show_cavity = False
    sh.show_object_outline = False
    sh.show_specular_highlight = False

    # camera
    cam_data = bpy.data.cameras.new("r7cam")
    cam = bpy.data.objects.new("r7cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam_data.type = "ORTHO"

    results = []
    for shot in spec["shots"]:
        res = shot.get("res", [540, 810])
        scene.render.resolution_x = res[0]
        scene.render.resolution_y = res[1]
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = "PNG"
        scene.render.film_transparent = shot.get("background") == "transparent"
        if shot.get("background") == "dark":
            scene.display.shading.studio_light = "studio.sl"
        mode = shot.get("shading", "texture")
        if mode == "gray":
            sh.color_type = "SINGLE"
            sh.single_color = (0.75, 0.75, 0.75)
        else:
            sh.color_type = "TEXTURE"
        target = Vector(shot["target"])
        d = Vector(shot["dir"]).normalized()
        dist = shot.get("dist", 3.0)
        cam.location = target + d * dist
        cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
        cam_data.ortho_scale = shot.get("ortho_scale", 1.05)
        cam_data.clip_start = 0.01
        cam_data.clip_end = 100.0
        fp = str(out_dir / (shot["name"] + ".png"))
        scene.render.filepath = fp
        bpy.ops.render.render(write_still=True)
        results.append(fp)
        print("RENDERED", fp)
    print("RENDER_OK", len(results))
    sys.stdout.flush()


main()
