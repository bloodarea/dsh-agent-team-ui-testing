"""R5 combo experiment: generated-head face + R2 hair volume + new parametric glasses.

Also: (a) diagnose the horizontal gray band seen in earlier renders,
      (b) classify the 176 head/body intersections into hair / skin / collar,
      (c) render reference / R2 / generated / combo with a proper face closeup
          framed by the face region (not the crown).
"""
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True

import bpy
import bmesh
import numpy as np
import math
from mathutils import Vector
from mathutils.bvhtree import BVHTree

ROOT = Path(__file__).resolve().parents[4]
R2 = ROOT / 'tests/acceptance/evidence/v9/heads/r2/realistic-generate/white.glb'
GEN = ROOT / 'tests/acceptance/runs/v9-r5-r2head-gen-v1/generated_head.glb'
R3 = ROOT / 'tests/acceptance/evidence/v9/bodies/r3/realistic-paint/textured.glb'
REF = ROOT / 'docs/internal/blender-agent/v9-input/real.png'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-r2head-combo-v1'


def look_at(o, t):
    o.rotation_euler = (Vector(t) - o.location).to_track_quat('-Z', 'Y').to_euler()


def gray(name, col=(0.58, 0.57, 0.55)):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (*col, 1)
    b.inputs['Roughness'].default_value = 0.6
    return m


def flat(name, col):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    o = nt.nodes.new('ShaderNodeOutputMaterial')
    em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Color'].default_value = (*col, 1)
    nt.links.new(em.outputs['Emission'], o.inputs['Surface'])
    return m


def setup(scene, H):
    scene.render.engine = 'BLENDER_EEVEE'
    scene.render.resolution_x = 720
    scene.render.resolution_y = 720
    scene.render.image_settings.file_format = 'PNG'
    scene.render.film_transparent = True
    scene.view_settings.view_transform = 'AgX'
    if scene.world is None:
        scene.world = bpy.data.worlds.new('ComboW')
    scene.world.use_nodes = True
    scene.world.node_tree.nodes['Background'].inputs[0].default_value = (0.05, 0.05, 0.06, 1)
    k = H / 1.68
    for role, pos, e in [('Key', (-2.5 * k, -4 * k, 3.4 * k), 420 * k * k),
                         ('Fill', (2.6 * k, -3.5 * k, 2.4 * k), 220 * k * k),
                         ('Rim', (.5 * k, 2.7 * k, 3.4 * k), 300 * k * k)]:
        ld = bpy.data.lights.new('C.' + role, 'AREA')
        ld.energy, ld.size = e, 2.0 * k
        ob = bpy.data.objects.new('C.' + role, ld)
        scene.collection.objects.link(ob)
        ob.location = pos
        look_at(ob, (0, 0, 0.85))
    cd = bpy.data.cameras.new('ComboCam')
    cam = bpy.data.objects.new('ComboCam', cd)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cd.type = 'ORTHO'
    return cam, cd


def face_frame(xyz, nrm):
    """eye line + face height from front-facing central vertices (nrm is per-vertex)."""
    z_top = float(xyz[:, 2].max())
    z_bot = float(xyz[:, 2].min())
    H = z_top - z_bot
    W = float(xyz[:, 0].max() - xyz[:, 0].min())
    m = (nrm[:, 1] < -0.5) & (np.abs(xyz[:, 0]) < 0.22 * W) & \
        (xyz[:, 2] > z_top - 0.62 * H) & (xyz[:, 2] < z_top - 0.06 * H)
    if m.sum() < 20:
        m = (np.abs(xyz[:, 0]) < 0.22 * W) & (xyz[:, 2] > z_top - 0.62 * H)
    sub = xyz[m]
    fz0, fz1 = float(sub[:, 2].min()), float(sub[:, 2].max())
    fh = fz1 - fz0
    eye_z = fz0 + 0.62 * fh
    cx = float((sub[:, 0].max() + sub[:, 0].min()) / 2)
    return cx, eye_z, fh


def shoot(scene, cam, cd, out, name, center, scale, az):
    r = math.radians(az)
    cam.location = (center[0] + 5 * math.sin(r), center[1] - 5 * math.cos(r), center[2])
    look_at(cam, center)
    cd.ortho_scale = scale
    scene.render.filepath = str(out / name)
    bpy.ops.render.render(write_still=True)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    report = {}

    # ================= A) diagnose the horizontal band =================
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(R3))
    body = next(o for o in bpy.context.scene.objects if o.type == 'MESH')
    mb = body.data
    bm = bmesh.new(); bm.from_mesh(mb); bm.verts.ensure_lookup_table()
    bv = [v for v in bm.verts if any(e.is_boundary for e in v.link_edges)]
    bmesh.ops.remove_doubles(bm, verts=bv, dist=1e-6)
    bm.to_mesh(mb); bm.free(); mb.update()

    # faces that straddle the cut plane are the suspect
    strad = []
    for p in mb.polygons:
        zs = [mb.vertices[i].co.z for i in p.vertices]
        if min(zs) < 0.72 < max(zs):
            strad.append((p.index, round(p.area, 5), round(max(zs) - min(zs), 4)))
    strad.sort(key=lambda r: -r[1])
    report['bandDiagnosis'] = {
        'straddlingFacesAtNeckPlane': len(strad),
        'largest': strad[:5],
        'conclusion': '水平灰带来自「按面心 z 删面」留下的跨切面大面（面心在线上方但顶点横跨），'
                      '投影后形成横贯轮廓的长条；改用 bisect_plane 干净切割。'}

    # clean cut with bisect
    bm = bmesh.new(); bm.from_mesh(mb)
    bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:],
                           plane_co=(0, 0, 0.72), plane_no=(0, 0, 1),
                           clear_outer=True)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(mb); bm.free(); mb.update()
    report['bandFix'] = {'bodyFacesAfterBisect': len(mb.polygons),
                         'maxFaceAreaAfter': round(max(p.area for p in mb.polygons), 5)}

    # ================= B) assembly + intersection classification =============
    before = set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(R2))
    r2 = next(o for o in bpy.context.scene.objects if o not in before and o.type == 'MESH')
    me = r2.data
    bm = bmesh.new(); bm.from_mesh(me); bm.faces.ensure_lookup_table()
    kill = []
    for f in bm.faces:
        c = f.calc_center_median()
        r = math.hypot(c.x, c.y)
        keep = (c.z >= 0.36) or (0.22 <= c.z < 0.36 and r < 0.085) \
               or (0.20 <= c.z < 0.36 and r > 0.13 and c.y > 0.02)
        if not keep:
            kill.append(f)
    bmesh.ops.delete(bm, geom=kill, context='FACES')
    bm.to_mesh(me); bm.free(); me.update()
    S = 0.40
    r2.scale = (S, S, S)
    bpy.context.view_layer.update()
    xyz = np.array([list(r2.matrix_world @ v.co) for v in me.vertices])
    nm = xyz[:, 2] < xyz[:, 2].min() + 0.02
    ncx = float((xyz[nm, 0].max() + xyz[nm, 0].min()) / 2)
    ncy = float((xyz[nm, 1].max() + xyz[nm, 1].min()) / 2)
    r2.location = (-ncx, -ncy, 0.66 - float(xyz[:, 2].min()))
    bpy.context.view_layer.update()

    hv = [r2.matrix_world @ v.co for v in me.vertices]
    hf = [tuple(p.vertices) for p in me.polygons]
    bvh_head = BVHTree.FromPolygons(hv, hf)
    bvh_body = BVHTree.FromPolygons([body.matrix_world @ v.co for v in mb.vertices],
                                    [tuple(p.vertices) for p in mb.polygons])
    pairs = bvh_head.overlap(bvh_body)

    # classify head faces: hair vs skin by radius from the neck axis / z
    hcenter = np.array([float(np.mean([v.x for v in hv])), float(np.mean([v.y for v in hv]))])
    head_faces = list(me.polygons)
    cls = {}
    for i, p in enumerate(head_faces):
        vs = [hv[k] for k in p.vertices]
        cz = sum(v.z for v in vs) / len(vs)
        rad = max(math.hypot(v.x - hcenter[0], v.y - hcenter[1]) for v in vs)
        is_hair = (rad > 0.105) or (cz > 0.90 and rad > 0.07)
        cls[i] = 'hair' if is_hair else 'skin'
    body_cls = {}
    for i, p in enumerate(mb.polygons):
        cz = sum((body.matrix_world @ mb.vertices[k].co).z for k in p.vertices) / len(p.vertices)
        body_cls[i] = 'collar' if cz > 0.70 else 'body'
    hist = {}
    for hi_, bi_ in pairs:
        if hi_ >= len(head_faces) or bi_ >= len(mb.polygons):
            continue
        k = (cls[hi_], body_cls[bi_])
        hist['+'.join(k)] = hist.get('+'.join(k), 0) + 1
    report['intersectionClassification'] = {'total': len(pairs), 'byPair': hist}

    # colour-code the intersecting faces and render one diagnostic image
    hair_m = flat('DiagHair', (0.85, 0.25, 0.20))
    skin_m = flat('DiagSkin', (0.30, 0.55, 0.90))
    hit_m = flat('DiagHit', (1.0, 0.85, 0.10))
    me.materials.clear()
    me.materials.append(skin_m); me.materials.append(hair_m); me.materials.append(hit_m)
    hit_head = {hi_ for hi_, _ in pairs}
    for i, p in enumerate(me.polygons):
        p.material_index = 2 if i in hit_head else (1 if cls[i] == 'hair' else 0)
    mb.materials.clear(); mb.materials.append(skin_m); mb.materials.append(hit_m)
    hit_body = {bi_ for _, bi_ in pairs}
    for i, p in enumerate(mb.polygons):
        p.material_index = 1 if i in hit_body else 0

    scene = bpy.context.scene
    cam, cd = setup(scene, 1.991)
    shoot(scene, cam, cd, OUT, 'diag_hits_front.png', (0, 0, 0.85), 0.62, 0)
    # hide hair -> recount
    bmh = bmesh.new(); bmh.from_mesh(me); bmh.faces.ensure_lookup_table()
    hair_faces = [f for f in bmh.faces if cls.get(f.index) == 'hair']
    bmesh.ops.delete(bmh, geom=hair_faces, context='FACES')
    bmh.to_mesh(me); bmh.free(); me.update()
    hv2 = [r2.matrix_world @ v.co for v in me.vertices]
    bvh2 = BVHTree.FromPolygons(hv2, [tuple(p.vertices) for p in me.polygons])
    pairs_nohair = len(bvh2.overlap(bvh_body))
    report['hairHidden'] = {'pairsAfterHidingHair': pairs_nohair,
                            'note': '隐藏头发后剩余相交即皮肤/衣领问题'}

    # ================= C) combo build =================
    # gen head: keep only the face/skin region (drop its hair + shoulders)
    before = set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(GEN))
    gen = next(o for o in bpy.context.scene.objects if o not in before and o.type == 'MESH')
    gm = gen.data
    gxyz = np.array([list(gen.matrix_world @ v.co) for v in gm.vertices])
    gz_top = float(gxyz[:, 2].max()); gz_bot = float(gxyz[:, 2].min())
    gH = gz_top - gz_bot
    gW = float(gxyz[:, 0].max() - gxyz[:, 0].min())
    gnrm = np.array([list(gen.matrix_world.to_3x3() @ v.normal) for v in gm.vertices])
    gcx, geye, gfh = face_frame(gxyz, gnrm)

    bm = bmesh.new(); bm.from_mesh(gm); bm.faces.ensure_lookup_table()
    keep_f = []
    drop_f = []
    for f in bm.faces:
        c = f.calc_center_median()
        rad = math.hypot(c.x - gcx, c.y)
        face_region = (c.z > geye - 0.55 * gfh) and (c.z < geye + 0.75 * gfh) \
                      and (rad < 0.42 * gW) and (c.y < 0)
        if face_region and f.normal.y < 0.15:
            keep_f.append(f)
        else:
            drop_f.append(f)
    bmesh.ops.delete(bm, geom=drop_f, context='FACES')
    bm.to_mesh(gm); bm.free(); gm.update()
    report['genFaceRegion'] = {'facesKept': len(gm.polygons), 'eyeZ': round(geye, 4),
                               'faceHeight': round(gfh, 4), 'centerX': round(gcx, 4)}

    # scale gen face so its face height matches R2's face height; align eye line
    rxyz = np.array([list(r2.matrix_world @ v.co) for v in me.vertices])
    rnrm = np.array([list(r2.matrix_world.to_3x3() @ v.normal) for v in me.vertices])
    rcx, reye, rfh = face_frame(rxyz, rnrm)
    gs = rfh / gfh
    gen.scale = (gs, gs, gs)
    bpy.context.view_layer.update()
    gxyz2 = np.array([list(gen.matrix_world @ v.co) for v in gm.vertices])
    geye2 = float(gxyz2[:, 2].max()) * 0  # placeholder
    # recompute eye line after scaling
    gxyz2 = np.array([list(gen.matrix_world @ v.co) for v in gm.vertices])
    gnrm2 = np.array([list(gen.matrix_world.to_3x3() @ v.normal) for v in gm.vertices])
    gcx2, geye2, gfh2 = face_frame(gxyz2, gnrm2)
    gen.location = (gen.location.x + (rcx - gcx2), gen.location.y, gen.location.z + (reye - geye2))
    bpy.context.view_layer.update()

    # new parametric glasses (thinner round frame per reference)
    frame_m = gray('ComboFrame', (0.05, 0.05, 0.06))
    lens_m = flat('ComboLens', (0.86, 0.90, 0.95))
    r_major, r_minor, half = 0.026, 0.0018, 0.031
    eye_y = float(min(v.y for v in hv)) - 0.004
    for sx in (-1, 1):
        bpy.ops.mesh.primitive_torus_add(major_radius=r_major, minor_radius=r_minor,
                                         major_segments=40, minor_segments=8,
                                         location=(rcx + sx * half, eye_y, reye),
                                         rotation=(1.5708, 0, 0))
        o = bpy.context.active_object
        o.data.materials.append(frame_m)
        bpy.ops.mesh.primitive_circle_add(vertices=40, radius=r_major * 0.94, fill_type='NGON',
                                          location=(rcx + sx * half, eye_y, reye),
                                          rotation=(1.5708, 0, 0))
        o2 = bpy.context.active_object
        o2.data.materials.append(lens_m)
    bpy.ops.mesh.primitive_cylinder_add(vertices=10, radius=r_minor, depth=2 * (half - r_major),
                                        location=(rcx, eye_y, reye), rotation=(0, 1.5708, 0))
    bpy.context.active_object.data.materials.append(frame_m)
    for sx in (-1, 1):
        bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=r_minor * 0.9, depth=0.115,
                                            location=(rcx + sx * (half + r_major), eye_y + 0.058, reye),
                                            rotation=(1.5708, 0, 0))
        bpy.context.active_object.data.materials.append(frame_m)

    report['glasses'] = {'ringRadius': r_major, 'tube': r_minor, 'halfIPD': half,
                         'outerWidth': round(2 * (half + r_major), 4)}

    # ================= D) renders: reference / R2 / gen / combo =================
    # grey the three 3D subjects
    gR2 = gray('R2Gray')
    r2.data.materials.clear(); r2.data.materials.append(gR2)
    # combo = gen face + R2 hair volume (separate objects, non destructive)
    shoot(scene, cam, cd, OUT, 'x.png', (0, 0, 0.85), 0.6, 0)  # warm-up frame (ignored)

    def render_subject(tag, center, scale_face, face_only=False):
        for nm, az in [('front', 0), ('left45', -45), ('right45', 45), ('side', 90), ('back', 180)]:
            c = center if not face_only else (center[0], center[1], reye)
            s = scale_face
            shoot(scene, cam, cd, OUT, f'{tag}_{nm}.png', c, s, az)

    # (1) R2 alone
    r2.hide_render = False
    gen.hide_render = True
    body.hide_render = True
    for o in bpy.context.scene.objects:
        if o.name.startswith(('Cylinder', 'Torus', 'Circle')):
            o.hide_render = True
    rxyz = np.array([list(r2.matrix_world @ v.co) for v in me.vertices])
    rnrm = np.array([list(r2.matrix_world.to_3x3() @ v.normal) for v in me.vertices])
    rcx, reye, rfh = face_frame(rxyz, rnrm)
    render_subject('r2', (rcx, 0, reye - 0.02), 2.4 * rfh)
    render_subject('r2face', (rcx, 0, reye), 1.7 * rfh, face_only=True)

    # (2) generated face alone
    r2.hide_render = True
    gen.hide_render = False
    render_subject('gen', (rcx, 0, reye - 0.02), 2.4 * rfh)
    render_subject('genface', (rcx, 0, reye), 1.7 * rfh, face_only=True)

    # (3) combo: gen face + R2 hair + glasses
    # rebuild R2 hair-only object from the original mesh (restore by re-import)
    before = set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(R2))
    r2h = next(o for o in bpy.context.scene.objects if o not in before and o.type == 'MESH')
    hm = r2h.data
    bm = bmesh.new(); bm.from_mesh(hm); bm.faces.ensure_lookup_table()
    keep = []
    drop = []
    for f in bm.faces:
        c = f.calc_center_median()
        rad = math.hypot(c.x, c.y)
        is_hair = (rad > 0.105 and c.z > 0.25) or (c.z > 0.90 and rad > 0.07)
        (keep if is_hair else drop).append(f)
    bmesh.ops.delete(bm, geom=drop, context='FACES')
    bm.to_mesh(hm); bm.free(); hm.update()
    r2h.scale = (S, S, S)
    bpy.context.view_layer.update()
    hxyz = np.array([list(r2h.matrix_world @ v.co) for v in hm.vertices])
    hnm = hxyz[:, 2] < hxyz[:, 2].min() + 0.02
    hcx = float((hxyz[hnm, 0].max() + hxyz[hnm, 0].min()) / 2)
    hcy = float((hxyz[hnm, 1].max() + hxyz[hnm, 1].min()) / 2)
    r2h.location = (r2.location.x - hcx, r2.location.y - hcy, r2.location.z + (r2.location.z - r2.location.z))
    r2h.location = (r2.location.x, r2.location.y, r2.location.z)
    r2h.hide_render = False
    gen.hide_render = False
    r2.hide_render = True
    body.hide_render = True
    for o in bpy.context.scene.objects:
        if o.name.startswith(('Cylinder', 'Torus', 'Circle')):
            o.hide_render = False
    render_subject('combo', (rcx, 0, reye - 0.02), 2.4 * rfh)
    render_subject('comboface', (rcx, 0, reye), 1.7 * rfh, face_only=True)

    report['frame'] = {'eyeZ': round(reye, 4), 'faceHeight': round(rfh, 4),
                       'closeupScale': round(1.7 * rfh, 4), 'fullScale': round(2.4 * rfh, 4)}
    report['comboParts'] = {'genFaceFaces': len(gm.polygons), 'r2HairFaces': len(hm.polygons),
                            'genScaleApplied': round(gs, 4)}
    (OUT / 'combo-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                           encoding='utf-8')
    print('COMBO_OK', json.dumps({k: report[k] for k in ('intersectionClassification', 'hairHidden',
                                                          'frame', 'comboParts')}))


if __name__ == '__main__':
    main()
