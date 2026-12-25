"""Background Blender fixture: local quad sample with work-copy/QA/rollback.

Run: blender -b --factory-startup --python-exit-code 1 \
       --python blender_fixture.py -- --out <new evidence dir>

No render, no GPU workload.  The source .blend is saved once and never
modified; all edits happen in the adapter work copy.  Evaluated deformation
is computed with a two-bone armature in memory.
"""
import sys
sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import math
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests' / 'acceptance' / 'v9' / '_internal_tools'))
import retopo_adapter as ra  # noqa: E402


def surface(u, v):
    """A curved shoulder-like patch: 100 degree cylinder arc, height 0.8."""
    angle = (u - 0.5) * math.radians(100.0)
    return (0.35 * math.sin(angle), 0.35 * math.cos(angle) - 0.35, 0.8 * v)


def grid_mesh(nu, nv, triangulate=False):
    verts, quads = [], []
    for j in range(nv + 1):
        for i in range(nu + 1):
            verts.append(surface(i / nu, j / nv))
    def idx(i, j):
        return j * (nu + 1) + i
    for j in range(nv):
        for i in range(nu):
            a, b, c, d = idx(i, j), idx(i + 1, j), idx(i + 1, j + 1), idx(i, j + 1)
            if triangulate:
                quads.extend([[a, b, c], [a, c, d]])
            else:
                quads.append([a, b, c, d])
    return verts, quads


def new_mesh_object(name, verts, faces):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj, mesh


def evaluate_coords(obj):
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    try:
        matrix = evaluated.matrix_world
        coords = np.array([tuple(matrix @ v.co) for v in mesh.vertices], dtype=np.float64)
    finally:
        evaluated.to_mesh_clear()
    return coords


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)
    if not bpy.app.background or bpy.data.filepath:
        raise RuntimeError('use only --background --factory-startup without a project')
    out = args.out.resolve()
    if out.exists():
        raise RuntimeError(f'output directory already exists: {out}')
    out.mkdir(parents=True)
    source_dir = out / 'source'
    source_dir.mkdir()
    source_blend = source_dir / 'shoulder_source.blend'

    # --- source model: coarser triangulated shoulder patch, saved before edits
    source_verts, source_faces = grid_mesh(4, 3, triangulate=True)
    obj, source_mesh = new_mesh_object('ShoulderSample', source_verts, source_faces)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(source_blend))
    obj.select_set(False)
    source_sha_before = sha(source_blend)
    qa_before = ra.mesh_qa(source_verts, source_faces,
                           gates={'minQuadRatio': 0.90, 'maxNonManifoldEdges': 0,
                                  'maxDegenerateFaces': 0})

    # --- working copy managed by adapter (source bytes copied, original read-only)
    workdir = out / 'workdir'
    prepared = ra.prepare_workcopy(source_blend, workdir)
    workcopy_path = Path(prepared['workcopy']['path'])

    # --- local quad rebuild in the work copy: finer quad grid + region groups
    quad_verts, quad_faces = grid_mesh(8, 6, triangulate=False)
    new_mesh = bpy.data.meshes.new('ShoulderSample_quads')
    new_mesh.from_pydata(quad_verts, [], quad_faces)
    new_mesh.update()
    obj.data = new_mesh
    bpy.data.meshes.remove(source_mesh)
    nu, nv = 8, 6
    def vid(i, j):
        return j * (nu + 1) + i
    boundary = sorted({vid(i, j) for j in range(nv + 1) for i in range(nu + 1)
                       if i in (0, nu) or j in (0, nv)})
    seam = sorted({vid(i, j) for j in range(nv + 1) for i in (0, nu)})
    ring = sorted({vid(i, j) for i in range(nu + 1) for j in (nv // 2,)})
    all_vertices = list(range(len(quad_verts)))
    groups = {
        'RG_shoulder': all_vertices,
        'LOCK': boundary,
        'FEATURE_seam': seam,
        'LOOP_shoulder_ring': ring,
        'ARC_shoulder_boundary': boundary,
    }
    for name, indices in groups.items():
        group = obj.vertex_groups.new(name=name)
        group.add(indices, 1.0, 'REPLACE')
    qa_after = ra.mesh_qa(quad_verts, quad_faces,
                          gates={'minQuadRatio': 1.0, 'maxNonManifoldEdges': 0,
                                 'maxDegenerateFaces': 0, 'maxPoleVertices': 0})
    group_check = ra.validate_vertex_groups(list(groups) + ['RG_shoulder_base', 'RG_shoulder_tip'])

    # --- two-bone armature: base + tip blends weights across the middle
    arm = bpy.data.armatures.new('ShoulderRig')
    rig = bpy.data.objects.new('ShoulderRig', arm)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    base = arm.edit_bones.new('RG_shoulder_base')
    base.head, base.tail = (0, 0, 0), (0, 0, 0.4)
    tip = arm.edit_bones.new('RG_shoulder_tip')
    tip.head, tip.tail, tip.parent, tip.use_connect = (0, 0, 0.4), (0, 0, 0.8), base, True
    bpy.ops.object.mode_set(mode='OBJECT')
    rig.select_set(False)
    g_base = obj.vertex_groups.new(name='RG_shoulder_base')
    g_tip = obj.vertex_groups.new(name='RG_shoulder_tip')
    for index, (_, _, z) in enumerate(quad_verts):
        w_tip = min(1.0, max(0.0, (z - 0.2) / 0.4))
        w_base = 1.0 - w_tip
        if w_base > 0:
            g_base.add([index], w_base, 'REPLACE')
        if w_tip > 0:
            g_tip.add([index], w_tip, 'REPLACE')
    modifier = obj.modifiers.new(name='Armature', type='ARMATURE')
    modifier.object = rig

    # --- save modified work copy and snapshot it (version 2)
    bpy.ops.wm.save_as_mainfile(filepath=str(workcopy_path))
    snapshot = ra.snapshot_workcopy(workdir, 'local_quad_patch')
    workcopy_sha_v2 = snapshot['sha256']

    # --- evaluated deformation: rest pose vs 35 degree tip bend (memory only)
    rig.pose.bones['RG_shoulder_tip'].rotation_mode = 'XYZ'
    rig.pose.bones['RG_shoulder_tip'].rotation_euler = (0.0, 0.0, 0.0)
    rest_coords = evaluate_coords(obj)
    rig.pose.bones['RG_shoulder_tip'].rotation_euler = (math.radians(35.0), 0.0, 0.0)
    bent_coords = evaluate_coords(obj)
    deformation = ra.deformation_stats(rest_coords, bent_coords, quad_faces)
    rig.pose.bones['RG_shoulder_tip'].rotation_euler = (0.0, 0.0, 0.0)

    # --- wireframes for source and rebuilt work copy
    wire_before = ra.wireframe_svg(source_verts, source_faces,
                                   out / 'wireframe_before_source.svg',
                                   title='source: triangulated shoulder patch')
    wire_after = ra.wireframe_svg(quad_verts, quad_faces,
                                  out / 'wireframe_after_workcopy.svg',
                                  title='workcopy: local quad rebuild')

    # --- rollback to version 1 and verify original untouched / workcopy restored
    rollback = ra.rollback_workcopy(workdir, 1)
    source_sha_after = sha(source_blend)
    verify = ra.verify_original(workdir)
    workcopy_sha_restored = sha(workcopy_path)
    checks = {
        'sourceUntouched': source_sha_before == source_sha_after,
        'sourceRejectedByQuadGate': not qa_before['ok'],
        'workcopyQaOk': qa_after['ok'],
        'vertexGroupsOk': group_check['ok'],
        'deformationOk': deformation['ok'],
        'rollbackOk': rollback['ok'] and rollback['workcopyMatchesSource'],
        'workcopyMatchesSourceAfterRollback': workcopy_sha_restored == source_sha_before,
        'verifyOriginalOk': verify['ok'],
    }
    report = {
        'schema': 'retopo_fixture.v1',
        'blender': bpy.app.version_string,
        'toolSha256': ra.tool_sha256(),
        'source': {'path': str(source_blend), 'sha256Before': source_sha_before,
                   'sha256After': source_sha_after},
        'workdir': str(workdir),
        'prepare': prepared,
        'snapshot': snapshot,
        'workcopyShaV2': workcopy_sha_v2,
        'rollback': rollback,
        'vertexGroups': group_check,
        'qaBeforeSource': qa_before,
        'qaAfterWorkcopy': qa_after,
        'wireframeBefore': wire_before,
        'wireframeAfter': wire_after,
        'deformation': deformation,
        'checks': checks,
        'ok': all(checks.values()),
        'notes': [
            'no render/GPU used; numerical deformation and wireframe SVG only',
            'visible wireframe/subd appearance still requires human review per contract',
        ],
    }
    ra.write_report(report, out / 'fixture_report.json')
    print('V9_RETOPO_FIXTURE_OK ' + json.dumps({
        'ok': report['ok'], 'checks': checks,
        'quadRatioAfter': qa_after['metrics']['quadRatio'],
        'deformAreaMin': deformation['metrics']['areaRatioMin'],
        'blender': bpy.app.version_string}))
    if not report['ok']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
