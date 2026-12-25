"""Background Blender fixture. No files loaded, no scene saved, no rendering."""
import sys
sys.dont_write_bytecode = True

import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))
from deformation_probe import probe, write_report

POSES = [(1, 'rest'), (2, 'middle'), (3, 'bend')]
A = [(-1, -1, 0), (1, -1, 0), (0, 1, 0)]
B = [(-.55, 0, -.6), (.55, 0, -.6), (0, .25, .6)]


def add(name, data):
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def mesh(name, coords, faces=((0, 1, 2),)):
    data = bpy.data.meshes.new(name)
    data.from_pydata(coords, [], faces)
    data.update()
    return add(name, data)


def rigged_triangle(name, middle):
    rig = add(name+'Rig', bpy.data.armatures.new(name+'Bones'))
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    root = rig.data.edit_bones.new('Root')
    root.head, root.tail = (0, -1, 0), (0, 0, 0)
    child = rig.data.edit_bones.new('Elbow')
    child.head, child.tail, child.parent = (0, 0, 0), (0, 1, 0), root
    bpy.ops.object.mode_set(mode='OBJECT')
    rig.select_set(False)
    bone = rig.pose.bones['Elbow']
    bone.rotation_mode = 'XYZ'
    for frame, x, angle in [(1, 1.8, 0), (2, middle, 0), (3, 1.8, 45)]:
        bone.location.x, bone.rotation_euler.z = x, math.radians(angle)
        bone.keyframe_insert(data_path='location', frame=frame)
        bone.keyframe_insert(data_path='rotation_euler', frame=frame)
    obj = mesh(name, B)
    group = obj.vertex_groups.new(name='Elbow')
    group.add([0, 1, 2], 1., 'REPLACE')
    obj.modifiers.new(name='Skin', type='ARMATURE').object = rig
    return obj, rig


def main():
    if not bpy.app.background or bpy.data.filepath:
        raise RuntimeError('use only --background --factory-startup without a project')
    target = ROOT / 'tests/acceptance/evidence/v9/motion' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    scene = bpy.context.scene
    scene.render.resolution_x = scene.render.resolution_y = 640
    scene.render.resolution_percentage = 100
    scene.frame_set(7, subframe=.25)
    camera = add('ProbeCamera', bpy.data.cameras.new('Ortho'))
    camera.data.type, camera.data.ortho_scale = 'ORTHO', 7
    camera.location.z = 8
    base = mesh('Base', A)
    shield = mesh('Shield', [(-2, -2, 2), (2, -2, 2), (2, 2, 2), (-2, 2, 2)], [(0, 1, 2, 3)])
    results = {}

    def run(name, subjects, *, expect, **kw):
        report = probe(subjects, POSES, camera, **kw)
        assert (scene.frame_current, scene.frame_subframe) == (7, .25)
        assert report['ok'] is expect, (name, report)
        assert [s['frame'] for s in report['samples']] == [1, 2, 3]
        write_report(report, target / name)
        results[name] = {'ok': report['ok'], 'reportSha256': hashlib.sha256(
            (target/name/'report.json').read_bytes()).hexdigest()}
        return report['samples']

    for name, middle, good in [('clear', 1.5, True), ('weighted-crossing', 0., False)]:
        blade, rig = rigged_triangle(name, middle)
        sums = [sum(g.weight for g in v.groups) for v in blade.data.vertices]
        assert sums == [1., 1., 1.]
        samples = run(name, [base, blade], expect=good, joints=[(rig, 'Elbow')])
        results[name]['vertexWeightSums'] = sums
        assert abs(samples[2]['joints'][0]['angleDeg']-45) < .01
        assert [s['cross']['visible'] for s in samples] == [0, int(not good), 0]
        assert all(not s['self']['pairs'] for s in samples)
        if not good:
            blocked = run('blocked', [base, blade], expect=False, occluders=[shield])
            assert blocked[1]['cross']['occluded'] == 1 and not blocked[1]['cross']['visible']
            assert blocked[1]['cross']['pairs'][0]['sample']['blocker'] == shield.name

    # Both within one object: disjoint triangles vs a strip joining the two.
    for connected in [True, False]:
        faces = [(0, 1, 2), (3, 4, 5)] + ([(0, 1, 3), (1, 4, 3)] if connected else [])
        obj = mesh('Fold' if connected else 'Loose', A+B, faces)
        obj.location.x = .1
        obj.keyframe_insert(data_path='location', frame=3)
        obj.location.x = 0
        obj.keyframe_insert(data_path='location', frame=1)
        kind = 'self' if connected else 'cross'
        samples = run(kind, [obj], expect=False)
        assert all(s[kind]['visible'] == 1 and not s['cross' if connected else 'self']['pairs']
                   for s in samples)

    camera.data.type = 'PERSP'
    for name, path, peak, check in [('crop', 'location', (6, 0, 0), 'inFrame'),
                                    ('behind', 'location', (0, 0, 9), 'inFrame'),
                                    ('collapse', 'scale', (.01, 1, 1), 'area'),
                                    ('stretch', 'scale', (4, 1, 1), 'stretch')]:
        obj = mesh(name, A)
        obj.keyframe_insert(data_path=path, frame=1)
        obj.keyframe_insert(data_path=path, frame=3)
        setattr(obj, path, peak)
        obj.keyframe_insert(data_path=path, frame=2)
        samples = run(name, [obj], expect=False)
        assert [s['checks'][check] for s in samples] == [True, False, True]
        if name == 'crop':
            assert samples[1]['meshes'][obj.name]['maxAbsNDC'] > 1.
        if name == 'behind':
            assert samples[1]['meshes'][obj.name]['depthClipped'] == 3

    for poses, kw, error in [(POSES[:1], {}, ValueError), (POSES, {'joints': [(rig, 'missing')]}, KeyError)]:
        try:
            probe([base], poses, camera, **kw)
        except error:
            assert (scene.frame_current, scene.frame_subframe) == (7, .25)
        else:
            raise AssertionError('unexpected acceptance of invalid arguments')
    receipt = {'blender': bpy.app.version_string, 'cases': results,
               'fixtureSha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
               'singleFrameRejected': True, 'stateRestoredAfterError': True}
    (target/'receipt.json').write_text(json.dumps(receipt, indent=2), encoding='utf-8')
    print('DEFORMATION_FIXTURE_OK', target, json.dumps(receipt))


if __name__ == '__main__':
    main()
