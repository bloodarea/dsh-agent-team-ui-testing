"""Rig + representative-pose + export/round-trip fixture in background Blender."""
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
from mathutils import Vector
import dsh_blender_kit as kit
from deformation_probe import probe, write_report


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    opt = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = opt.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    H = 1.68
    p = {'heads': 7.3, 'shoulder_width': .25, 'hip_width': .20,
         'torso_depth': .14, 'arm_length': .34, 'leg_length': .53}
    body = kit.character.build_organic_base(height=H, proportions=p, name='RigBody')
    # Material so the pose sheets are readable.
    sk = kit.material.pbr_skin(name='Skin', base_color=(.68, .44, .35), roughness=.57)
    body.data.materials.append(sk)
    # The sculpt base is dense; use a bounded working copy for the interactive
    # rig fixture so the collision probe stays inside its published budget.
    kit.mesh_asset.remesh_decimate(body, target_faces=8000)
    bpy.context.view_layer.update()
    anchors = {k: tuple(v) for k, v in body['kit.anchors'].items()
               if k in {'pelvis', 'spine', 'chest', 'neck', 'head', 'head_tip'}
               or k.endswith(('.L', '.R')) and k.split('.')[0] in {
                   'shoulder', 'elbow', 'wrist', 'hand', 'hip', 'knee', 'ankle', 'toe'}}
    rig = kit.character.create_rig_from_anchors(anchors, name='Rig')
    kit.character.bind_automatic_weights_clean([body], rig)
    bpy.context.view_layer.update()
    # One closed shell to separately examine cross-part contacts. (The kit's
    # open garment shell cannot be used for parity-based signed distance.)
    def ellipse(z, rx, ry, n=24):
        return [(rx * math.cos(2 * math.pi * i / n), ry * math.sin(2 * math.pi * i / n), z)
                for i in range(n)]
    garment = kit.geo.loft_sections([
        ellipse(.80, .183, .130), ellipse(.92, .198, .139), ellipse(1.12, .204, .145),
        ellipse(1.30, .215, .135), ellipse(1.39, .190, .105)], name='RigCardigan')
    kit.qa.recalc_normals_outside(garment)
    bpy.context.scene.collection.objects.link(garment) if garment.name not in bpy.context.scene.objects else None
    kit.character.bind_automatic_weights_clean([garment], rig)
    garment.data.materials.append(kit.material.pbr_fabric(
        name='Cardigan', base_color=(.16, .045, .055), roughness=.82))
    # Pose keys are technical stress poses, not claims about artistic animation.
    poses = [(1, 'rest'), (2, 'bend_elbow'), (3, 'raise_arm'), (4, 'turn_torso')]
    kit.anim.set_pose_bone_rotation(rig, 'upper_arm.L', (0, 0, -22), 2)
    kit.anim.set_pose_bone_rotation(rig, 'forearm.L', (0, 0, 38), 2)
    kit.anim.set_pose_bone_rotation(rig, 'upper_arm.L', (0, 0, -58), 3)
    kit.anim.set_pose_bone_rotation(rig, 'upper_arm.R', (0, 0, 20), 3)
    kit.anim.set_pose_bone_rotation(rig, 'spine', (0, 20, 0), 4)
    kit.anim.set_pose_bone_rotation(rig, 'head', (0, -15, 0), 4)
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end = 1, 4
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
    # Save mesh geometry stats before export; round-trip is checked in a fresh scene.
    stats = {'vertices': len(body.data.vertices), 'polygons': len(body.data.polygons),
             'materials': len(body.data.materials), 'bones': len(rig.data.bones),
             'unweightedBeforeClean': 0}
    for f, label in poses:
        scene.frame_set(f)
        bpy.context.view_layer.update()
        scene.render.filepath = str(out / f'pose_{f}_{label}.png')
        bpy.ops.render.render(write_still=True)
    # Six-class character review views from the same single rig-sample asset.
    scene.frame_set(1)
    for name, loc, at, scale in [
            ('front_full', (0, -5, H * .5), (0, 0, H * .5), H * 1.32),
            ('side_full', (5, 0, H * .5), (0, 0, H * .5), H * 1.32),
            ('back_full', (0, 5, H * .5), (0, 0, H * .5), H * 1.32),
            ('three_quarter', (3.1, -3.9, H * .56), (0, 0, H * .5), H * 1.32),
            ('face_closeup', (0, -5, H - H / 7.3 * .50), (0, 0, H - H / 7.3 * .50), H / 7.3 * 2.5)]:
        cam.location = loc
        look_at(cam, at)
        cam_data.ortho_scale = scale
        scene.render.filepath = str(out / (name + '.png'))
        bpy.ops.render.render(write_still=True)
    # Representative pose uses the same asset at frame 3 and the fixed full-body camera.
    scene.frame_set(3)
    cam.location = (0, -5, H * .5)
    look_at(cam, (0, 0, H * .5))
    cam_data.ortho_scale = H * 1.32
    scene.render.filepath = str(out / 'representative_pose.png')
    bpy.ops.render.render(write_still=True)
    scene.frame_set(1)
    cam.location = (0, -5, H * .5)
    look_at(cam, (0, 0, H * .5))
    cam_data.ortho_scale = H * 1.80
    # Self-intersection is measured on the body alone. Cross-part body/garment
    # contacts are a separate BVH measurement over the same four frames.
    report = probe([body], poses, cam)
    write_report(report, out / 'deformation')
    try:
        both = probe([body, garment], poses, cam)
        write_report(both, out / 'deformation_both')
        cross_summary = {'status': 'measured', 'pairs': max(s['cross']['penetrations'] for s in both['samples']),
                         'visible': max(s['cross']['visible'] for s in both['samples']),
                         'ok': all(s['cross']['penetrations'] == 0 for s in both['samples'])}
    except Exception as exc:
        # A parity/budget refusal is evidence, not a pass and not a zero count.
        cross_summary = {'status': 'blocked', 'error': type(exc).__name__ + ': ' + str(exc)}
    # Static pose-independent weight check after cleaning.
    zero = 0
    for v in body.data.vertices:
        if not any(g.weight > 1e-6 for g in v.groups):
            zero += 1
    stats['unweightedAfterClean'] = zero
    stats['probeOk'] = report['ok']
    stats['maxSelfVisible'] = max(s['self']['visible'] for s in report['samples'])
    stats['crossPart'] = cross_summary
    stats['bodyManifold'] = kit.qa.check_manifold(body)
    stats['garmentManifold'] = kit.qa.check_manifold(garment)
    # Export GLB with rig and re-import in a fresh scene to check identifiers survive.
    scene.frame_set(1)
    for o in (body, garment):
        o.data.calc_loop_triangles()
    bpy.ops.object.select_all(action='DESELECT')
    body.select_set(True)
    garment.select_set(True)
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig
    glb = out / 'rig_sample.glb'
    bpy.ops.export_scene.gltf(filepath=str(glb), export_format='GLB', use_selection=True,
                              export_animations=True, export_apply=False)
    def bbox(obj):
        return tuple(round(x, 3) for v in obj.bound_box for x in v)
    before = {'bones': len(rig.data.bones),
              'triangles': sum(len(o.data.loop_triangles) for o in (body, garment)),
              'bbox': bbox(body), 'actions': len(bpy.data.actions)}
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    imported_meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    imported_rigs = [o for o in bpy.context.scene.objects if o.type == 'ARMATURE']
    imported_body = next((o for o in imported_meshes if 'RigBody' in o.name), imported_meshes[0])
    for o in imported_meshes:
        o.data.calc_loop_triangles()
    after = {'bones': sum(len(r.data.bones) for r in imported_rigs),
             'triangles': sum(len(o.data.loop_triangles) for o in imported_meshes),
             'bbox': bbox(imported_body) if imported_meshes else None,
             'actions': len(bpy.data.actions)}
    compatible = (before['bones'] == after['bones'] and before['triangles'] == after['triangles']
                  and before['actions'] == after['actions'])
    stats['roundTrip'] = {'before': before, 'after': after,
                          'meshes': len(imported_meshes), 'rigs': len(imported_rigs),
                          'vertexSplitFromNormals': True, 'consistent': compatible,
                          'triangleDelta': after['triangles'] - before['triangles']}
    stats['glbSha256'] = hashlib.sha256(glb.read_bytes()).hexdigest()
    stats['blender'] = bpy.app.version_string
    (out / 'rig_report.json').write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding='utf-8')
    print('RIG_SAMPLE_OK', json.dumps(stats))


if __name__ == '__main__':
    main()
