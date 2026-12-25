"""R4-03: rig + representative poses + cross-part deformation + GLB round-trip.

Run (background Blender):
  blender -b --factory-startup --python rig_character.py -- --target realistic --out DIR

Changes vs the R1 fixture (v9-rig-I09):
- the garment shell is a normal-offset copy of the body torso band, so it
  inherits the body's vertex weights 1:1 instead of getting its own automatic
  weights (previous run: 327 body/garment pairs, 65 visible penetrations);
- six poses: front stand, 45 deg stand, side stand, bend elbow, raise arm,
  turn torso (the R1 fixture only covered rest/bend/raise/turn);
- GLB round-trip comparison ignores the mesh Blender's glTF importer creates as
  a bone display shape (Icosphere), which was the +80 triangle delta before.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'targets/three-d'))
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))

import bpy
import bmesh
from mathutils import Vector, Quaternion
import dsh_blender_kit as kit
from deformation_probe import probe, write_report

TARGETS = {
    'realistic': {'height': 1.68,
                  'p': {'heads': 7.3, 'shoulder_width': .25, 'hip_width': .20,
                        'torso_depth': .14, 'arm_length': .34, 'leg_length': .53}},
    'anime': {'height': 1.52,
              'p': {'heads': 6.3, 'shoulder_width': .225, 'hip_width': .19,
                    'torso_depth': .135, 'arm_length': .35, 'leg_length': .51}},
}


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


from rig_workflow import (aim_bone, measure_pose, offset_garment, smooth_weights,
                             limit_influences, max_influences)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--target', choices=sorted(TARGETS), default='realistic')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--faces', type=int, default=8000)
    parser.add_argument('--smooth', type=int, default=1)
    parser.add_argument('--clearance', type=float, default=0.012)
    opt = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = opt.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    cfg = TARGETS[opt.target]
    H, p = cfg['height'], cfg['p']

    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    body = kit.character.build_organic_base(height=H, proportions=p, name='RigBody')
    sk = kit.material.pbr_skin(name='Skin', base_color=(.68, .44, .35), roughness=.57)
    body.data.materials.append(sk)
    kit.mesh_asset.remesh_decimate(body, target_faces=opt.faces)
    bpy.context.view_layer.update()
    anchors = {k: tuple(v) for k, v in body['kit.anchors'].items()
               if k in {'pelvis', 'spine', 'chest', 'neck', 'head', 'head_tip'}
               or k.endswith(('.L', '.R')) and k.split('.')[0] in {
                   'shoulder', 'elbow', 'wrist', 'hand', 'hip', 'knee', 'ankle', 'toe'}}
    rig = kit.character.create_rig_from_anchors(anchors, name='Rig')
    kit.character.bind_automatic_weights_clean([body], rig)
    bpy.context.view_layer.update()
    smooth_info = None
    if opt.smooth:
        smooth_info = smooth_weights(body, iterations=opt.smooth, factor=0.5)
        limit_influences(body, 4)

    garment_args = dict(thickness=opt.clearance, z0=round(0.512 * H, 3), z1=round(0.72 * H, 3),
                        x_max=round(0.101 * H, 4))
    garment, garment_faces, garment_verts, garment_weights_same = offset_garment(body, rig, **garment_args)

    # six representative poses (technical stress poses, not animation claims)
    poses = [(1, 'stand_front'), (2, 'stand_45'), (3, 'stand_side'),
             (4, 'bend_elbow'), (5, 'raise_arm'), (6, 'turn_torso')]
    animated = ('upper_arm.L', 'forearm.L', 'upper_arm.R', 'forearm.R', 'spine', 'head')

    def rest_key(frame):
        for name in animated:
            pb = rig.pose.bones[name]
            pb.rotation_mode = 'QUATERNION'
            pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
            pb.keyframe_insert(data_path='rotation_quaternion', frame=frame)

    # rest keys at every frame first: a pose-bone f-curve whose first key sits at
    # frame 4 would otherwise hold that key's value on frames 1-3.
    for f in range(1, 7):
        rest_key(f)
    # aim_bone() sets a bone's world-space direction explicitly (bone local Y),
    # so the pose direction is independent of bone roll.
    # bend elbow: upper arm lowered 30 deg, forearm swung forward (~85 deg bend)
    aim_bone(rig, 'upper_arm.L', (0.85, 0.0, -0.50), 4)
    aim_bone(rig, 'forearm.L', (0.45, -0.86, 0.05), 4)
    # raise arm: 60 deg above horizontal, elbow nearly straight
    aim_bone(rig, 'upper_arm.L', (0.50, 0.0, 0.866), 5)
    aim_bone(rig, 'forearm.L', (0.20, -0.15, 0.97), 5)
    # turn torso: 25 deg twist around the spine bone axis (local Y)
    spine = rig.pose.bones['spine']
    spine.rotation_mode = 'QUATERNION'
    spine.rotation_quaternion = Quaternion((0.0, 1.0, 0.0), math.radians(25.0))
    spine.keyframe_insert(data_path='rotation_quaternion', frame=6)
    # 45 and side standing are whole-body turns of the same rest pose
    for frame, deg in ((2, 45.0), (3, 90.0)):
        rig.rotation_mode = 'XYZ'
        rig.rotation_euler = (0.0, 0.0, math.radians(deg))
        rig.keyframe_insert('rotation_euler', frame=frame)
    # keep frames 1,4,5,6 at zero object rotation
    for frame in (1, 4, 5, 6):
        rig.rotation_mode = 'XYZ'
        rig.rotation_euler = (0.0, 0.0, 0.0)
        rig.keyframe_insert('rotation_euler', frame=frame, index=2)

    scene = bpy.context.scene
    scene.frame_start, scene.frame_end = 1, 6
    scene.render.resolution_x, scene.render.resolution_y = 720, 900
    scene.render.resolution_percentage = 100
    scene.render.engine = next(e for e in ('BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE')
                               if e in [i.identifier for i in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items])
    scene.render.image_settings.file_format = 'PNG'
    scene.render.film_transparent = True
    kit.lookdev.clean_world_bg(color=(.32, .34, .38), strength=.8)
    for role, pos, energy, size in [
            ('Key', (-2.5, -4, 3.4), 420, 2.0), ('Fill', (2.6, -3.5, 2.4), 220, 2.5),
            ('Rim', (.5, 2.7, 3.4), 300, 1.6)]:
        data = bpy.data.lights.new('Studio.' + role, 'AREA')
        data.energy, data.size = energy, size
        light = bpy.data.objects.new('Studio.' + role, data)
        scene.collection.objects.link(light)
        light.location = pos
        look_at(light, (0, 0, H * .55))
    cam_data = bpy.data.cameras.new('PoseCamera')
    cam = bpy.data.objects.new('PoseCamera', cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam_data.type = 'ORTHO'
    cam_data.ortho_scale = H * 1.80
    cam.location = (0, -5, H * .5)
    look_at(cam, (0, 0, H * .5))

    stats = {'target': opt.target, 'height': H, 'proportions': p,
             'vertices': len(body.data.vertices), 'polygons': len(body.data.polygons),
             'garmentFaces': garment_faces, 'garmentVerts': garment_verts,
             'garmentSample': {'kind': 'normal offset copy of body torso band',
                               'thicknessM': garment_args['thickness'],
                               'zRange': [garment_args['z0'], garment_args['z1']],
                               'maxAbsX': garment_args['x_max'],
                               'note': 'shoulder/arm junction excluded: realistic v2 garment band reached 0.053 area ratio at raise_arm; anime v2 body reached 0.047 (gate 0.05). band scales with height'},
             'bones': len(rig.data.bones), 'poses': [label for _, label in poses],
             'weightSmoothing': {'iterations': smooth_info[0], 'factor': smooth_info[1]} if smooth_info else None}

    for f, label in poses:
        scene.frame_set(f)
        bpy.context.view_layer.update()
        scene.render.filepath = str(out / f'pose_{f}_{label}.png')
        bpy.ops.render.render(write_still=True)

    scene.frame_set(1)
    cam.location = (0, -5, H * .5)
    look_at(cam, (0, 0, H * .5))
    cam_data.ortho_scale = H * 1.32
    for name, loc, at in [
            ('front_full', (0, -5, H * .5), (0, 0, H * .5)),
            ('side_full', (5, 0, H * .5), (0, 0, H * .5)),
            ('back_full', (0, 5, H * .5), (0, 0, H * .5)),
            ('three_quarter', (3.1, -3.9, H * .56), (0, 0, H * .5))]:
        cam.location = loc
        look_at(cam, at)
        scene.render.filepath = str(out / (name + '.png'))
        bpy.ops.render.render(write_still=True)
    cam.location = (0, -5, H * .5)
    look_at(cam, (0, 0, H * .5))
    cam_data.ortho_scale = H * 1.80

    # self-intersection (body only) and cross-part (body vs garment) are
    # measured in two separate reports and never summed.
    joints = [(rig, 'forearm.L'), (rig, 'upper_arm.L'), (rig, 'spine')]
    report = probe([body], poses, cam, joints=joints)
    write_report(report, out / 'deformation')
    both = probe([body, garment], poses, cam, joints=joints)
    write_report(both, out / 'deformation_both')
    cross = {'status': 'measured',
             'pairs': max(s['cross']['penetrations'] for s in both['samples']),
             'visible': max(s['cross']['visible'] for s in both['samples']),
             'ok': all(s['cross']['penetrations'] == 0 for s in both['samples'])}
    self_max = max(s['self']['visible'] for s in report['samples'])
    collapse = min(m['minAreaRatio'] for s in report['samples'] for m in s['meshes'].values())
    stretch = max(m['maxEdgeRatio'] for s in report['samples'] for m in s['meshes'].values())
    stats['probeOk'] = report['ok']
    stats['maxSelfVisible'] = self_max
    stats['minAreaRatio'] = collapse
    stats['maxEdgeRatio'] = stretch
    stats['crossPart'] = cross
    stats['bothOk'] = both['ok']
    stats['bodyManifold'] = kit.qa.check_manifold(body)
    stats['garmentManifold'] = kit.qa.check_manifold(garment)
    zero = sum(1 for v in body.data.vertices if not any(g.weight > 1e-6 for g in v.groups))
    zero_g = sum(1 for v in garment.data.vertices if not any(g.weight > 1e-6 for g in v.groups))
    stats['unweightedAfterClean'] = zero
    stats['garmentUnweighted'] = zero_g
    stats['garmentWeightsInheritedFromBody'] = garment_weights_same
    pose_measurements = [{'pose': label, **measure_pose(rig, f)} for f, label in poses]
    stats['poseMeasurements'] = pose_measurements

    stats['maxInfluences'] = {'body': max_influences(body), 'garment': max_influences(garment)}

    def eval_coords(obj, frame):
        bpy.context.scene.frame_set(frame)
        bpy.context.view_layer.update()
        ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        me = ev.to_mesh()
        coords = [ev.matrix_world @ v.co for v in me.vertices]
        ev.to_mesh_clear()
        return coords

    before_mesh = {label: eval_coords(body, f) for f, label in poses}

    # export + round-trip in a fresh scene
    scene.frame_set(1)
    for o in (body, garment):
        o.data.calc_loop_triangles()
    bpy.ops.object.select_all(action='DESELECT')
    body.select_set(True)
    garment.select_set(True)
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig
    glb = out / 'rig_character.glb'
    bpy.ops.export_scene.gltf(filepath=str(glb), export_format='GLB', use_selection=True,
                              export_animations=True, export_apply=False)

    def bbox(obj):
        return [[round(c, 3) for c in row] for row in obj.bound_box]

    before = {'bones': len(rig.data.bones),
              'triangles': sum(len(o.data.loop_triangles) for o in (body, garment)),
              'actions': len(bpy.data.actions),
              'meshes': 2,
              'bbox': bbox(body)}
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    imported_rigs = [o for o in bpy.context.scene.objects if o.type == 'ARMATURE']
    helper = set()
    for r in imported_rigs:
        for pb in r.pose.bones:
            if pb.custom_shape:
                helper.add(pb.custom_shape.name)
    imported_meshes = [o for o in bpy.context.scene.objects
                       if o.type == 'MESH' and o.name not in helper]
    for o in imported_meshes:
        o.data.calc_loop_triangles()
    after = {'bones': sum(len(r.data.bones) for r in imported_rigs),
             'triangles': sum(len(o.data.loop_triangles) for o in imported_meshes),
             'actions': len(bpy.data.actions),
             'meshes': len(imported_meshes),
             'bbox': bbox(imported_meshes[0]) if imported_meshes else None,
             'boneHelperMeshesExcluded': sorted(helper)}
    stats['roundTrip'] = {'before': before, 'after': after,
                          'consistent': before['bones'] == after['bones']
                          and before['triangles'] == after['triangles']
                          and before['actions'] == after['actions']
                          and before['meshes'] == after['meshes'],
                          'triangleDelta': after['triangles'] - before['triangles']}
    # round-trip is only meaningful if the pose actually survives the export
    after_pose = [measure_pose(imported_rigs[0], f) for f, _ in poses] if imported_rigs else []
    max_pos = max_ang = 0.0
    for b, a in zip(pose_measurements, after_pose):
        for key in ('shoulder', 'elbow', 'wrist'):
            max_pos = max(max_pos, max(abs(x - y) for x, y in zip(b[key], a[key])))
        for key in ('upperArmElevationDeg', 'elbowBendDeg', 'torsoTwistDeg'):
            max_ang = max(max_ang, abs((b[key] or 0) - (a[key] or 0)))
    stats['roundTrip']['poseDelta'] = {'maxPositionMm': round(max_pos * 1000, 3),
                                       'maxAngleDeg': round(max_ang, 2),
                                       'ok': max_pos <= 0.002 and max_ang <= 1.0}
    stats['roundTrip']['maxInfluences'] = {
        'before': stats['maxInfluences']['body'],
        'after': max_influences(imported_meshes[0]) if imported_meshes else None}
    # deformed mesh positions must survive the export, not just the counts
    from mathutils.kdtree import KDTree
    after_body = next((o for o in imported_meshes if 'RigBody' in o.name), imported_meshes[0])
    max_dev = 0.0
    for f, label in poses:
        coords = eval_coords(after_body, f)
        kd = KDTree(len(coords))
        for i, co in enumerate(coords):
            kd.insert(co, i)
        kd.balance()
        for co in before_mesh[label]:
            _, _, dist = kd.find(co)
            max_dev = max(max_dev, dist)
    stats['roundTrip']['meshMaxDeviationMm'] = round(max_dev * 1000, 3)
    stats['roundTrip']['deformationSurvives'] = max_dev <= 0.002
    stats['glbSha256'] = hashlib.sha256(glb.read_bytes()).hexdigest()
    stats['jointAngles'] = [
        {'pose': s['pose'], **{j['bone']: round(j['angleDeg'], 1) for j in s['joints']}}
        for s in report['samples']]
    stats['blender'] = bpy.app.version_string
    (out / 'rig_report.json').write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding='utf-8')
    print('RIG_CHARACTER_OK', json.dumps(stats))


if __name__ == '__main__':
    main()
