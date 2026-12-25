"""R5-04: six-scene studio vs target-light renders (same camera / resolution).

Run:
  blender -b --factory-startup --python r5_scene_lighting_all.py -- --out DIR --report FILE

For every campus scene candidate: render studio_iso / studio_closeup with the
blend's own neutral studio rig, then apply the same target light recipe used for
the classroom (Target.Sun 3.2 warm + key/fill/rim rebalanced + dim warm world)
and render target_iso / target_closeup with the same cameras.
"""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]

import bpy
from mathutils import Vector

SCENES = {
    'dorm-interior': 'tests/acceptance/runs/v9-dorm-interior-I01/candidate.blend',
    'dorm-building': 'tests/acceptance/runs/v9-dorm-building-I01/candidate.blend',
    'classroom': 'tests/acceptance/runs/v9-classroom-I02/candidate.blend',
    'canteen': 'tests/acceptance/runs/v9-canteen-I01/candidate.blend',
    'sports-field': 'tests/acceptance/runs/v9-sports-field-I01/candidate.blend',
    'teaching-building': 'tests/acceptance/runs/v9-teaching-building-I01/candidate.blend',
}
# same views as build_character.render_set() for scene targets
VIEWS = {
    'iso': ((10, -12, 8.8), (0, 0, 1.1), 42),
    'closeup': ((3.4, -4.8, 3.0), (1.2, .6, 1.55), 58),
}
TARGET_LIGHT = {
    'Studio.Key': {'energy': 140, 'color': [1.0, 0.90, 0.78]},
    'Studio.Fill': {'energy': 70, 'color': [0.78, 0.86, 1.0]},
    'Studio.Rim': {'energy': 90, 'color': [1.0, 0.92, 0.82]},
    'Target.Sun': {'type': 'SUN', 'energy': 3.2, 'color': [1.0, 0.84, 0.64],
                   'angle': 0.06, 'travelDirection': [0.28, 0.42, -1.0],
                   'location': [-6, -9, 10]},
    'world': {'strength': 0.35, 'color': [0.40, 0.36, 0.30]},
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
    allp = {'schema': 'v9_scene_lighting_params_r5.v1', 'scenes': {}}

    for name, rel in SCENES.items():
        bpy.ops.wm.open_mainfile(filepath=str((ROOT / rel).resolve()))
        scene = bpy.context.scene
        scene.render.engine = next(e for e in ('BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE')
                                   if e in [i.identifier for i in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items])
        scene.render.resolution_x, scene.render.resolution_y = 1280, 720
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = 'PNG'
        cam = scene.camera
        if cam is None:
            cam_data = bpy.data.cameras.new('StudyCamera')
            cam = bpy.data.objects.new('StudyCamera', cam_data)
            scene.collection.objects.link(cam)
            scene.camera = cam
        cam.data.type = 'PERSP'
        lights = [o for o in scene.objects if o.type == 'LIGHT']
        if not lights:
            for role, pos, energy, size in [
                    ('Key', (-2.5, -4, 3.4), 420, 2.0), ('Fill', (2.6, -3.5, 2.4), 220, 2.5),
                    ('Rim', (.5, 2.7, 3.4), 300, 1.6)]:
                d = bpy.data.lights.new('Studio.' + role, 'AREA')
                d.energy, d.size = energy, size
                d.color = (1, .95, .9) if role == 'Key' else (.9, .95, 1)
                lo = bpy.data.objects.new('Studio.' + role, d)
                scene.collection.objects.link(lo)
                lo.location = pos
                look_at(lo, (0, 0, 1.2))
            lights = [o for o in scene.objects if o.type == 'LIGHT']

        studio = {}
        for o in lights:
            studio[o.name] = {'type': o.data.type, 'energy': o.data.energy,
                              'color': [round(c, 3) for c in o.data.color],
                              'location': [round(c, 2) for c in o.location],
                              'size': getattr(o.data, 'size', None)}
        world = scene.world
        ws = wc = None
        if world and world.use_nodes:
            for n in world.node_tree.nodes:
                if n.type == 'BACKGROUND':
                    ws = round(n.inputs['Strength'].default_value, 3)
                    wc = [round(c, 3) for c in n.inputs['Color'].default_value[:3]]

        sdir = out / name
        sdir.mkdir(parents=True, exist_ok=False)
        for view in VIEWS:
            render(scene, cam, view, sdir / f'studio_{view}.png')

        for o in lights:
            spec = TARGET_LIGHT.get(o.name)
            if spec:
                o.data.energy = spec['energy']
                o.data.color = spec['color']
        sun_data = bpy.data.lights.new('Target.Sun', 'SUN')
        sun_data.energy = 3.2
        sun_data.color = (1.0, 0.84, 0.64)
        sun_data.angle = 0.06
        sun = bpy.data.objects.new('Target.Sun', sun_data)
        scene.collection.objects.link(sun)
        travel = Vector((0.28, 0.42, -1.0)).normalized()
        sun.rotation_euler = travel.to_track_quat('-Z', 'Y').to_euler()
        sun.location = (-6, -9, 10)
        if world and world.use_nodes:
            for n in world.node_tree.nodes:
                if n.type == 'BACKGROUND':
                    n.inputs['Strength'].default_value = 0.35
                    n.inputs['Color'].default_value = (0.40, 0.36, 0.30, 1.0)
        for view in VIEWS:
            render(scene, cam, view, sdir / f'target_{view}.png')

        allp['scenes'][name] = {
            'blend': rel, 'resolution': [1280, 720],
            'camera': {'name': cam.name, 'type': cam.data.type,
                       'views': {k: {'location': list(v[0]), 'target': list(v[1]), 'lens': v[2]}
                                 for k, v in VIEWS.items()}},
            'studio': {'lights': studio, 'world': {'strength': ws, 'color': wc}},
            'targetLight': TARGET_LIGHT,
            'files': sorted(p.name for p in sdir.glob('*.png')),
        }
        print('SCENE_LIGHTING_OK', name, sorted(p.name for p in sdir.glob('*.png')))

    opt.report.parent.mkdir(parents=True, exist_ok=True)
    opt.report.write_text(json.dumps(allp, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
