"""R5-02 final: one project = cloth-covered Body vertices masked + Metal.Buckle kept.

Renders neutral/target x front/three_quarter into a new run dir, exports GLB and
checks the round-trip (mesh objects / material names / material slots).
Run:
  blender -b --factory-startup --python-exit-code 1 --python final_masked_materials.py -- \
      --blend tests/acceptance/runs/v9-realistic-I04/candidate.blend \
      --out tests/acceptance/runs/v9-r5-realistic-masked-v3
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True

import bpy
import bmesh
from mathutils import Vector
from mathutils.bvhtree import BVHTree

THRESH_M = 0.010


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def mesh(obj, dg):
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    v = [mw @ x.co for x in me.vertices]
    f = [tuple(p.vertices) for p in me.polygons]
    ev.to_mesh_clear()
    return v, f


def set_lights(scene, mode):
    table = {
        'neutral': {'Studio.Key': (420, (1.0, 1.0, 1.0)),
                    'Studio.Fill': (220, (1.0, 1.0, 1.0)),
                    'Studio.Rim': (300, (1.0, 1.0, 1.0))},
        'target': {'Studio.Key': (520, (1.0, 0.82, 0.62)),
                   'Studio.Fill': (120, (0.72, 0.80, 1.0)),
                   'Studio.Rim': (260, (0.9, 0.9, 1.0))},
    }[mode]
    for obj in scene.objects:
        if obj.type == 'LIGHT' and obj.name in table:
            e, c = table[obj.name]
            obj.data.energy = e
            obj.data.color = c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--blend', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--threshold', type=float, default=THRESH_M)
    ap.add_argument('--arm-threshold', type=float, default=0.03,
                    help='larger cloth distance mask inside the arm/sleeve band')
    ap.add_argument('--keep-wrist-x', type=float, default=0.30,
                    help='never mask Body beyond this |x| (wrist/hand skin stays)')
    ap.add_argument('--keep-foot-z', type=float, default=0.17,
                    help='never mask Body below this z (foot/ankle skin stays)')
    opt = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = opt.out.resolve()
    out.mkdir(parents=True, exist_ok=False)

    bpy.ops.wm.open_mainfile(filepath=str(opt.blend.resolve()))
    scene = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()
    body = bpy.data.objects['Body']

    # --- add the metal buckle (same as v2 materials run) ---
    belt = next(o for o in scene.objects if o.type == 'MESH' and o.name == 'Cloth.Belt')
    bc = [belt.matrix_world @ Vector(c) for c in belt.bound_box]
    bx0, by0, bz0 = (min(v[i] for v in bc) for i in range(3))
    bx1, by1, bz1 = (max(v[i] for v in bc) for i in range(3))
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0.0, by0 - 0.009, (bz0 + bz1) / 2))
    buckle = bpy.context.active_object
    buckle.name = 'Metal.Buckle'
    buckle.scale = (0.045, 0.018, 0.034)
    metal = bpy.data.materials.new('Metal.Buckle')
    metal.use_nodes = True
    bsdf = next(n for n in metal.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    bsdf.inputs['Base Color'].default_value = (0.55, 0.57, 0.60, 1.0)
    bsdf.inputs['Metallic'].default_value = 0.9
    bsdf.inputs['Roughness'].default_value = 0.3
    buckle.data.materials.append(metal)
    bpy.context.view_layer.update()

    # --- cloth-union BVH and body distance mask ---
    allv, allf = [], []
    for o in scene.objects:
        if o.type == 'MESH' and o.name.startswith('Cloth.'):
            v, f = mesh(o, dg)
            off = len(allv)
            allv += v
            allf += [tuple(i + off for i in face) for face in f]
    bt = BVHTree.FromPolygons(allv, allf)
    bv = [body.matrix_world @ v.co for v in body.data.vertices]
    bf = [tuple(p.vertices) for p in body.data.polygons]
    pairs_before = len(BVHTree.FromPolygons(bv, bf).overlap(bt))
    dists = []
    for v in bv:
        hit = bt.find_nearest(v)
        dists.append(hit[3] if hit and hit[0] is not None else 1e9)

    bm = bmesh.new()
    bm.from_mesh(body.data)
    bm.verts.ensure_lookup_table()

    # elbow zone: no explicit sphere clearing any more — the sphere cut removed
    # Body under the sleeve and exposed its interior as a black seam (v4 review).
    # Keep only the covered-by-cloth rule (10 mm + arm-band 30 mm).
    ELBOW_PTS = [Vector((0.291, 0.0, 1.109)), Vector((-0.291, 0.0, 1.109))]
    ELBOW_R = 0.05

    def elbow_near(p):
        return min((p - q).length for q in ELBOW_PTS) < ELBOW_R

    def arm_band(p):
        # sleeve/cuff area: Body verts under the sleeve can sit up to ~27 mm from
        # the cloth (probe: median 12 mm in the patch near the cuff) -> larger mask
        return abs(p.x) >= 0.19 and p.z <= 1.25

    def covered_by_mask(i):
        p = bv[i]
        d = dists[i]
        if p.z < opt.keep_foot_z:
            return False          # foot/ankle skin: keep (boot--foot boundary)
        if abs(p.x) > opt.keep_wrist_x:
            # wrist/hand skin: only the plain 10 mm cloth mask (no arm-band)
            return d <= opt.threshold
        return d <= opt.threshold or (arm_band(p) and d <= opt.arm_threshold)

    covered = [v for v in bm.verts if v.index < len(dists) and covered_by_mask(v.index)]
    extra_elbow = 0
    n_cov = len(covered)
    bmesh.ops.delete(bm, geom=covered, context='VERTS')
    n_v_after = len(bm.verts)
    n_f_after = len(bm.faces)
    bm.to_mesh(body.data)
    bm.free()
    body.data.update()
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()

    bv2, bf2 = mesh(body, dg)
    pairs_after = len(BVHTree.FromPolygons(bv2, bf2).overlap(bt))

    # elbow region check: vertex count near the (arms-down) elbow anchors
    def elb_stats():
        # elbow anchors from kit.anchors (T-pose values); arms_down rotates 72 deg
        # around shoulder => approximate elbow at (0.291, 0, 1.109) for H=1.68
        pts = [Vector((0.291, 0.0, 1.109)), Vector((-0.291, 0.0, 1.109))]
        cnt = 0
        for p in bv2:
            if min((p - q).length for q in pts) < 0.05:
                cnt += 1
        return cnt

    elbow_after = elb_stats()

    # --- renders: neutral/target x front/three_quarter ---
    cam = next(o for o in scene.objects if o.type == 'CAMERA')
    cam.data.type = 'ORTHO'
    H = 1.68
    center_z = H * .5
    cam.data.ortho_scale = H * 1.10
    views = {'front': ((0, -5, center_z), (0, 0, center_z)),
             'three_quarter': ((5 * .62, -5 * .78, center_z + H * .12), (0, 0, center_z))}
    renders = {}
    for mode in ('neutral', 'target'):
        set_lights(scene, mode)
        renders[mode] = {}
        for view, (loc, at) in views.items():
            cam.location = loc
            look_at(cam, at)
            fp = out / f'{mode}_{view}.png'
            scene.render.filepath = str(fp)
            bpy.ops.render.render(write_still=True)
            renders[mode][view] = fp.name

    # --- GLB export / import round-trip ---
    before_meshes = [o for o in scene.objects if o.type == 'MESH']
    before_names = sorted(m.name for m in bpy.data.materials)
    before_objs = len(before_meshes)
    before_slots = sum(len(o.data.materials) for o in before_meshes)
    glb = out / 'realistic-masked-materials.glb'
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.export_scene.gltf(filepath=str(glb), export_format='GLB', use_selection=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    after_meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    after_names = sorted(m.name for m in bpy.data.materials)
    receipt = {
        'before': {'meshObjects': before_objs, 'materialSlots': before_slots,
                   'materialNames': before_names},
        'after': {'meshObjects': len(after_meshes),
                  'materialSlots': sum(len(o.data.materials) for o in after_meshes),
                  'materialNames': after_names},
        'namesMatch': before_names == after_names,
        'objectsMatch': before_objs == len(after_meshes),
        'slotsMatch': before_slots == sum(len(o.data.materials) for o in after_meshes),
        'glbSha256': hashlib.sha256(glb.read_bytes()).hexdigest(),
    }
    (out / 'glb-roundtrip.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2),
                                             encoding='utf-8')
    rep = {'schema': 'v9_r5_realistic_masked_final.v1', 'blend': str(opt.blend),
           'thresholdM': opt.threshold, 'armBandThresholdM': opt.arm_threshold,
           'keepWristX': opt.keep_wrist_x, 'keepFootZ': opt.keep_foot_z,
           'bodyVertsBefore': len(bv), 'bodyVertsRemoved': n_cov, 'bodyVertsAfter': n_v_after,
           'bodyFacesAfter': n_f_after,
           'bvhPairsBefore': pairs_before, 'bvhPairsAfter': pairs_after,
           'elbowClearRadiusM': ELBOW_R, 'extraElbowVerticesRemoved': extra_elbow,
           'elbowRegionBodyVertsAfterMask': elbow_after,
           'renders': renders,
           'roundTrip': {k: receipt[k] for k in ('namesMatch', 'objectsMatch', 'slotsMatch')},
           'meshObjects': before_objs, 'materialSlots': before_slots}
    (out / 'mask-report.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2),
                                           encoding='utf-8')
    print('MASKED_FINAL_OK', json.dumps(rep, ensure_ascii=False))


if __name__ == '__main__':
    main()
