"""Additional R5 defect-space control. Cameras reproduce R5 render scripts.

R8 formal comparisons use R7-04 manifest; these controls isolate the original
R5 defect cause and have 1080 pixel resolution for exact historical framing.
"""
import argparse
import json
import os
from pathlib import Path
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from r8_03_probe import cap, emission, inspect_materials, restore


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--blend', type=Path, required=True)
    ap.add_argument('--line', choices=['real', 'anime'], required=True)
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    source_sha = cap.sha256_file(args.blend)
    bpy.ops.wm.open_mainfile(filepath=str(args.blend), load_ui=False, use_scripts=False)
    bpy.context.view_layer.update()
    objs = cap.mesh_objects()
    assert len(objs) == 1, [ob.name for ob in objs]
    mats, inventory = inspect_materials(objs, args.out)
    scene = bpy.context.scene
    render = cap.setup_render(scene, 1080, 24, 0)
    scene.camera = None
    scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1
    scene.render.use_border = False
    camera = cap.ensure_camera(scene, 100.)
    camera.data.type = 'ORTHO'
    lo, hi, _ = cap.world_bbox(objs)
    mid = (lo + hi)/2
    if args.line == 'real':
        center = Vector((mid[0], mid[1], lo[2] + .80*(hi[2]-lo[2])))
        camera.data.ortho_scale = .46
        camera.location = center + Vector((6, 0, 0))
        tags = ['unlit', 'matid']
    else:
        center = Vector((mid[0], mid[1], .385))
        camera.data.ortho_scale = .26
        camera.location = center + Vector((8, 0, 0))
        tags = ['unlit']
    cap.look_at(camera, center)
    scene.view_settings.view_transform = 'Standard'
    colors = [(1., 0., 0., 1.), (0., 1., 0., 1.), (0., 0., 1., 1.),
              (1., 1., 0., 1.), (1., 0., 1., 1.), (0., 1., 1., 1.)]
    records = []
    palette = {mat.name: list(colors[i % len(colors)]) for i, mat in enumerate(mats)}
    for tag in tags:
        states = [emission(mat, tag, palette[mat.name]) for mat in mats]
        name = f'R5_{args.line}_{tag}.png'
        scene.render.filepath = str(args.out / name)
        bpy.ops.render.render(write_still=True)
        records.append({'file': name, 'sha256': cap.sha256_file(args.out / name)})
        restore(states)
    assert cap.sha256_file(args.blend) == source_sha
    report = {'source': str(args.blend), 'sourceSha256': source_sha, 'inventory': inventory,
              'render': render, 'camera': {'location': list(camera.location), 'target': list(center),
                                           'orthoScale': camera.data.ortho_scale},
              'cameraRecipe': 'realistic_v4_render.py L70-85 / anime_v8_render.py L94-112',
              'diagnostic': 'R5 historical orthographic framing; Standard emission; 24 samples',
              'materialIdColors': palette, 'renders': records}
    (args.out/'historical.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('R8-03_HISTORICAL_OK', flush=True)
    os._exit(0)


if __name__ == '__main__':
    main()
