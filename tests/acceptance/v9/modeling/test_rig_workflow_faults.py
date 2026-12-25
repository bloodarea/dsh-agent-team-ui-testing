"""Fault-case checks for tests/acceptance/v9/_internal_tools/rig_workflow.py (background Blender).

Run:
  blender -b --factory-startup --python-exit-code 1 --python test_rig_workflow_faults.py -- OUT.json
"""
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'targets/three-d'))
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))

import bpy
import bmesh
from mathutils import Vector
import dsh_blender_kit as kit
import rig_workflow as rw

out = Path(sys.argv[sys.argv.index('--') + 1])
results = []


def check(name, fn):
    try:
        fn()
        results.append({'case': name, 'raised': False, 'ok': False})
    except Exception as exc:  # noqa: BLE001 - fault case: any explicit failure is the point
        results.append({'case': name, 'raised': True, 'ok': True,
                        'error': type(exc).__name__ + ': ' + str(exc)[:120]})


def check_ok(name, fn):
    try:
        fn()
        results.append({'case': name, 'raised': False, 'ok': True})
    except Exception as exc:  # noqa: BLE001 - normal path must not raise
        results.append({'case': name, 'raised': True, 'ok': False,
                        'error': type(exc).__name__ + ': ' + str(exc)[:120]})


def empty_scene():
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)


empty_scene()
body = kit.character.build_organic_base(height=1.68, name='FaultBody')
anchors = {k: tuple(v) for k, v in body['kit.anchors'].items()
           if k in {'pelvis', 'spine', 'chest', 'neck', 'head', 'head_tip'}
           or k.endswith(('.L', '.R')) and k.split('.')[0] in {
               'shoulder', 'elbow', 'wrist', 'hand', 'hip', 'knee', 'ankle', 'toe'}}
rig = kit.character.create_rig_from_anchors(anchors, name='FaultRig')
kit.character.bind_automatic_weights_clean([body], rig)

check('missing bone name', lambda: rw.aim_bone(rig, 'no_such_bone', (1, 0, 0), 1))
check('non-finite direction', lambda: rw.aim_bone(rig, 'upper_arm.L', (float('nan'), 0, 0), 1))
check('zero direction', lambda: rw.aim_bone(rig, 'upper_arm.L', (0, 0, 0), 1))
check('empty garment band', lambda: rw.offset_garment(body, rig, z0=5.0, z1=5.1, x_max=0.1))
check('non-finite smooth iterations', lambda: rw.smooth_weights(body, iterations=-1))


def smooth_once():
    rw.smooth_weights(body, iterations=1, factor=0.5)
    before = rw.max_influences(body)
    rw.limit_influences(body, 4)
    after = rw.max_influences(body)
    assert after <= 4, (before, after)


check_ok('normal path: smooth then limit to 4', smooth_once)
check('negative limit_influences limit', lambda: rw.limit_influences(body, 4.5))

out.write_text(json.dumps({'cases': results,
                           'ok': all(r['ok'] for r in results)}, ensure_ascii=False, indent=2),
               encoding='utf-8')
print('RIG_WORKFLOW_FAULTS_OK', sum(r['ok'] for r in results), '/', len(results))
