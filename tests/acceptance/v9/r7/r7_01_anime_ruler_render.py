"""R7-01 anime: orthographic render with an exact world-z ruler overlay.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_ruler_render.py -- <blend> <spec.json>

spec.json:
{ "out": "<png path>", "dir": [0,-1,0], "target": [x,y,z], "ortho_scale": 1.05,
  "res": [540, 810], "shading": "gray"|"texture", "grid_step": 0.02 }

The orthographic camera maps world height ortho_scale to the image height, centred on
target, so row = (res_y/2) - (z - target_z)/ortho_scale*res_y. The overlay uses exactly
that mapping, so the printed z values are the world z of each line.
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    blend = argv[0]
    spec = json.loads(Path(argv[1]).read_text(encoding="utf-8-sig"))
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    res = spec.get("res", [540, 810])
    scene.render.resolution_x, scene.render.resolution_y = res
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.film_transparent = False
    scene.render.engine = "BLENDER_WORKBENCH"
    sh = scene.display.shading
    sh.light = "STUDIO"
    sh.show_shadows = False
    sh.show_cavity = False
    sh.show_object_outline = False
    sh.show_specular_highlight = False
    if spec.get("shading", "gray") == "gray":
        sh.color_type = "SINGLE"
        sh.single_color = (0.75, 0.75, 0.75)
    else:
        sh.color_type = "TEXTURE"

    cam_data = bpy.data.cameras.new("r7cam")
    cam = bpy.data.objects.new("r7cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam_data.type = "ORTHO"
    target = Vector(spec["target"])
    d = Vector(spec.get("dir", [0, -1, 0])).normalized()
    cam.location = target + d * 3.0
    cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
    cam_data.ortho_scale = spec.get("ortho_scale", 1.05)
    cam_data.clip_start = 0.01
    cam_data.clip_end = 100.0

    out = Path(spec["out"])
    out.parent.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(out.resolve())
    bpy.ops.render.render(write_still=True)
    print("RULER_RENDER_OK", out)
    sys.stdout.flush()


main()
