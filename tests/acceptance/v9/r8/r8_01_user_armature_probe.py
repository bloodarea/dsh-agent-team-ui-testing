"""Inspect supplied MMD armature/rest pose and identify limb bone candidates."""
import argparse
import json
from pathlib import Path
import sys

import bpy
import numpy as np


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    arm = bpy.data.objects['Kanade-Original-Skin-Base_arm']
    mesh_obj = bpy.data.objects['Kanade-Original-Skin-Base_mesh']
    deps = bpy.context.evaluated_depsgraph_get()
    ev = mesh_obj.evaluated_get(deps)
    me = ev.to_mesh()
    mw = np.array(ev.matrix_world, dtype=float)
    co = np.empty(len(me.vertices) * 3, dtype=np.float32); me.vertices.foreach_get('co', co)
    world = co.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]
    ev.to_mesh_clear()
    bones = []
    for b in arm.data.bones:
        h = arm.matrix_world @ b.head_local
        t = arm.matrix_world @ b.tail_local
        pb = arm.pose.bones.get(b.name)
        rot = pb.matrix_basis.to_quaternion() if pb else None
        moved = bool(pb and pb.matrix_basis != pb.matrix_basis.Identity(4))
        bones.append({'name': b.name, 'head': list(h), 'tail': list(t),
                      'parent': b.parent.name if b.parent else None, 'deform': b.use_deform,
                      'poseMoved': moved,
                      'basisRotationW': float(rot.w) if rot else None})
    interesting = [x for x in bones if any(tok in x['name'] for tok in (
        '腕', 'ひじ', '手首', '肩', '首', '頭', '足', 'ひざ', '足首', '上半身', '下半身',
        'arm', 'Arm', 'elbow', 'Elbow', 'wrist', 'Wrist', 'shoulder', 'Shoulder', 'hand', 'Hand'))]
    report = {'source': bpy.data.filepath, 'armature': arm.name, 'bones': len(bones),
              'posePosition': arm.data.pose_position, 'displayType': arm.data.display_type,
              'interestingBones': interesting, 'allPoseMovedCount': sum(x['poseMoved'] for x in bones),
              'evaluatedBoundsMin': world.min(0).tolist(), 'evaluatedBoundsMax': world.max(0).tolist(),
              'originalMeshDims': list(mesh_obj.dimensions),
              'armatureWorldMatrix': [list(r) for r in arm.matrix_world]}
    Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print('ARMATURE_PROBE', json.dumps({'bones': len(bones), 'moved': report['allPoseMovedCount'],
          'posePosition': arm.data.pose_position, 'evaluatedBoundsMin': world.min(0).round(3).tolist(),
          'evaluatedBoundsMax': world.max(0).round(3).tolist(), 'meshDims': [round(x, 3) for x in mesh_obj.dimensions]},
          ensure_ascii=False))
    for x in interesting[:30]:
        print('BONE', x['name'], [round(v, 3) for v in x['head']], x['parent'], round(x['basisRotationW'] or 0, 3))


if __name__ == '__main__':
    main()
