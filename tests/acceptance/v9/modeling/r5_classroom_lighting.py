"""R5-04: classroom target-light render (same camera / same resolution as studio).

Run:
  blender -b --factory-startup --python r5_classroom_lighting.py -- --out DIR --report FILE

Reads tests/acceptance/runs/v9-classroom-I02/candidate.blend and renders:
  studio_iso.png    - the original neutral studio rig, iso classroom camera
  target_iso.png    - warm sun key + cool fill + dim ambient (target light)
  studio_closeup.png / target_closeup.png - same pair at the closeup camera
"""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]

import bpy
from mathutils import Vector

SRC = ROOT / 'tests/acceptance/runs/v9-classroom-I02/candidate.blend'
VIEWS = {
    'iso': ((10, -12, 8.8), (0, 0, 1.1), 42),
    'closeup': ((3.4, -4.8, 3.0), (1.2, .6, 1.55), 58),
}


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def render(scene, cam, view, path):
    loc, at, lens = VIEWS[view]
    cam.location = loc
    look_at(cam, at)
    cam.data.lens = lens
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--report', type=Path, required=True)
    opt = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = opt.out.resolve()
    out.mkdir(parents=True, exist_ok=False)

    bpy.ops.wm.open_mainfile(filepath=str(SRC))
    scene = bpy.context.scene
    scene.render.engine = next(e for e in ('BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE')
                               if e in [i.identifier for i in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items])
    scene.render.resolution_x, scene.render.resolution_y = 1280, 720
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    cam = scene.camera
    cam.data.type = 'PERSP'

    studio_params = {}
    for o in scene.objects:
        if o.type == 'LIGHT':
            studio_params[o.name] = {'type': o.data.type, 'energy': o.data.energy,
                                     'color': [round(c, 3) for c in o.data.color],
                                     'location': [round(c, 2) for c in o.location],
                                     'size': getattr(o.data, 'size', None)}
    world = scene.world
    w_strength = None
    w_color = None
    if world and world.use_nodes:
        for n in world.node_tree.nodes:
            if n.type == 'BACKGROUND':
                w_strength = round(n.inputs['Strength'].default_value, 3)
                w_color = [round(c, 3) for c in n.inputs['Color'].default_value[:3]]

    for view in ('iso', 'closeup'):
        render(scene, cam, view, out / f'studio_{view}.png')

    # --- target light: warm sun key from upper-front-left (same side as studio key),
    # dimmer cool fill, dim warm ambient.
    for name, o in [(o.name, o) for o in scene.objects if o.type == 'LIGHT']:
        if name == 'Studio.Key':
            o.data.energy, o.data.color = 140, (1.0, 0.90, 0.78)
        elif name == 'Studio.Fill':
            o.data.energy, o.data.color = 70, (0.78, 0.86, 1.0)
        elif name == 'Studio.Rim':
            o.data.energy, o.data.color = 90, (1.0, 0.92, 0.82)
    sun_data = bpy.data.lights.new('Target.Sun', 'SUN')
    sun_data.energy = 3.2
    sun_data.color = (1.0, 0.84, 0.64)
    sun_data.angle = 0.06
    sun = bpy.data.objects.new('Target.Sun', sun_data)
    scene.collection.objects.link(sun)
    travel = Vector((0.28, 0.42, -1.0)).normalized()   # from upper-front-left toward scene
    sun.rotation_euler = travel.to_track_quat('-Z', 'Y').to_euler()
    sun.location = (-6, -9, 10)
    if world and world.use_nodes:
        for n in world.node_tree.nodes:
            if n.type == 'BACKGROUND':
                n.inputs['Strength'].default_value = 0.35
                n.inputs['Color'].default_value = (0.40, 0.36, 0.30, 1.0)

    target_params = {'Studio.Key': {'energy': 140, 'color': [1.0, 0.90, 0.78]},
                     'Studio.Fill': {'energy': 70, 'color': [0.78, 0.86, 1.0]},
                     'Studio.Rim': {'energy': 90, 'color': [1.0, 0.92, 0.82]},
                     'Target.Sun': {'type': 'SUN', 'energy': 3.2, 'color': [1.0, 0.84, 0.64],
                                    'angle': 0.06, 'travelDirection': [0.28, 0.42, -1.0],
                                    'location': [-6, -9, 10]},
                     'world': {'strength': 0.35, 'color': [0.40, 0.36, 0.30]}}
    for view in ('iso', 'closeup'):
        render(scene, cam, view, out / f'target_{view}.png')

    params = {'source': str(SRC), 'blender': bpy.app.version_string,
              'resolution': [scene.render.resolution_x, scene.render.resolution_y],
              'camera': {'name': cam.name, 'type': cam.data.type, 'lensByView': {k: v[2] for k, v in VIEWS.items()},
                         'locations': {k: list(v[0]) for k, v in VIEWS.items()}},
              'studio': {'lights': studio_params, 'world': {'strength': w_strength, 'color': w_color}},
              'targetLight': target_params,
              'views': ['iso', 'closeup'],
              'files': sorted(p.name for p in out.glob('*.png'))}
    opt.report.parent.mkdir(parents=True, exist_ok=True)
    opt.report.write_text(json.dumps(params, ensure_ascii=False, indent=2), encoding='utf-8')
    print('R5_CLASSROOM_LIGHTING_OK', sorted(p.name for p in out.glob('*.png')))


if __name__ == '__main__':
    main()
