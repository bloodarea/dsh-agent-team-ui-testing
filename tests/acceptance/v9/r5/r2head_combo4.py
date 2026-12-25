"""R5 combo v2 (clean): R2 hair volume + generated face + parametric glasses, one frame.

Fixes from v1: face frame is derived from the R2 head geometry (top/chin/eye ratio),
the generated face is scaled by face width and aligned on the nose tip + eye line,
and each subject is rendered in an isolated scene so no stray objects leak in.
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
OUT = ROOT / 'tests/acceptance/runs/v9-r5-r2head-combo-v4'
S = 0.40


def look_at(o, t):
    o.rotation_euler = (Vector(t) - o.location).to_track_quat('-Z', 'Y').to_euler()


def mat_gray(name, col=(0.58, 0.57, 0.55)):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (*col, 1)
    b.inputs['Roughness'].default_value = 0.6
    return m


def mat_flat(name, col):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    o = nt.nodes.new('ShaderNodeOutputMaterial')
    em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Color'].default_value = (*col, 1)
    nt.links.new(em.outputs['Emission'], o.inputs['Surface'])
    return m


def render_views(obj_list, out, tag, center, scale, views):
    """Render the given objects alone (others hidden) in a fresh camera rig."""
    scene = bpy.context.scene
    for o in scene.objects:
        o.hide_render = o not in obj_list and o.type == 'MESH'
    scene.render.engine = 'BLENDER_EEVEE'
    scene.render.resolution_x = 720
    scene.render.resolution_y = 720
    scene.render.image_settings.file_format = 'PNG'
    scene.render.film_transparent = True
    scene.view_settings.view_transform = 'AgX'
    if scene.world is None:
        scene.world = bpy.data.worlds.new('W')
    scene.world.use_nodes = True
    scene.world.node_tree.nodes['Background'].inputs[0].default_value = (0.05, 0.05, 0.06, 1)
    for o in list(scene.objects):
        if o.type in ('LIGHT', 'CAMERA'):
            bpy.data.objects.remove(o, do_unlink=True)
    k = scale / 0.30
    for role, pos, e in [('Key', (-2.2 * k, -3.6 * k, 3.0 * k), 380 * k * k),
                         ('Fill', (2.4 * k, -3.2 * k, 2.2 * k), 190 * k * k),
                         ('Rim', (.4 * k, 2.6 * k, 3.0 * k), 260 * k * k)]:
        ld = bpy.data.lights.new(role, 'AREA')
        ld.energy, ld.size = e, 1.8 * k
        ob = bpy.data.objects.new(role, ld)
        scene.collection.objects.link(ob)
        ob.location = (center[0] + pos[0], center[1] + pos[1], center[2] + pos[2])
        look_at(ob, center)
    cd = bpy.data.cameras.new('Cam')
    cam = bpy.data.objects.new('Cam', cd)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cd.type = 'ORTHO'
    cd.ortho_scale = scale
    for nm, az in views:
        r = math.radians(az)
        cam.location = (center[0] + 5 * math.sin(r), center[1] - 5 * math.cos(r), center[2])
        look_at(cam, center)
        scene.render.filepath = str(out / f'{tag}_{nm}.png')
        bpy.ops.render.render(write_still=True)


def head_metrics(xyz):
    """top / chin / eye-line / face width from a head mesh (Z-up, face toward -Y)."""
    top = float(xyz[:, 2].max())
    bot = float(xyz[:, 2].min())
    H = top - bot
    # chin: lowest point within the central 30% width band and front half
    cw = float(xyz[:, 0].max() - xyz[:, 0].min()) * 0.15
    m = (np.abs(xyz[:, 0]) < cw) & (xyz[:, 1] < 0)
    chin = float(xyz[m, 2].min()) if m.any() else bot + 0.02 * H
    head_h = top - chin
    # nose tip: most forward (min y) point in the middle third of the head height
    mm = (xyz[:, 2] > chin + 0.30 * head_h) & (xyz[:, 2] < chin + 0.65 * head_h)
    nose_y = float(xyz[mm, 1].min()) if mm.any() else float(xyz[:, 1].min())
    # eye line ~ 0.55 up from chin (typical); face width at that band
    eye_z = chin + 0.55 * head_h
    band = (xyz[:, 2] > eye_z - 0.02 * head_h) & (xyz[:, 2] < eye_z + 0.02 * head_h)
    face_w = float(xyz[band, 0].max() - xyz[band, 0].min()) if band.any() else 0.2 * head_h
    cx = float((xyz[:, 0].max() + xyz[:, 0].min()) / 2)
    return {'top': top, 'chin': chin, 'headHeight': head_h, 'eyeZ': eye_z,
            'noseY': nose_y, 'faceWidth': face_w, 'cx': cx}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rep = {}

    # ---------- R2 head ----------
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(R2))
    r2 = next(o for o in bpy.context.scene.objects if o.type == 'MESH')
    me = r2.data
    bm = bmesh.new(); bm.from_mesh(me); bm.faces.ensure_lookup_table()
    kill = []
    for f in bm.faces:
        c = f.calc_center_median()
        rad = math.hypot(c.x, c.y)
        keep = (c.z >= 0.36) or (0.22 <= c.z < 0.36 and rad < 0.085) \
               or (0.20 <= c.z < 0.36 and rad > 0.13 and c.y > 0.02)
        if not keep:
            kill.append(f)
    bmesh.ops.delete(bm, geom=kill, context='FACES')
    bm.to_mesh(me); bm.free(); me.update()
    r2.scale = (S, S, S)
    r2.location = (0, 0, 0)
    bpy.context.view_layer.update()
    xyz = np.array([list(r2.matrix_world @ v.co) for v in me.vertices])
    m = head_metrics(xyz)
    r2.location = (0, 0, 0.66 - m['chin'])   # chin/neck bottom sits at 0.66
    bpy.context.view_layer.update()
    xyz = np.array([list(r2.matrix_world @ v.co) for v in me.vertices])
    m = head_metrics(xyz)
    rep['r2'] = {k: round(v, 4) for k, v in m.items()}
    gm = mat_gray('R2Gray')
    me.materials.clear(); me.materials.append(gm)
    for p in me.polygons:
        p.use_smooth = True

    frame_center = (m['cx'], 0.0, m['eyeZ'] - 0.10 * m['headHeight'])
    frame_scale = 1.85 * m['headHeight']
    face_center = (m['cx'], 0.0, m['eyeZ'] - 0.03 * m['headHeight'])
    face_scale = 0.95 * m['headHeight']
    views = [('front', 0), ('left45', -45), ('right45', 45), ('side', 90), ('back', 180)]
    rep['frame'] = {'headCenter': [round(v, 4) for v in frame_center],
                    'headScale': round(frame_scale, 4),
                    'faceCenter': [round(v, 4) for v in face_center],
                    'faceScale': round(face_scale, 4)}

    render_views([r2], OUT, 'r2', frame_center, frame_scale, views)
    render_views([r2], OUT, 'r2face', face_center, face_scale, [('front', 0), ('left45', -45)])

    # ---------- generated face ----------
    before = set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(GEN))
    gen = next(o for o in bpy.context.scene.objects if o not in before and o.type == 'MESH')
    gme = gen.data
    bm = bmesh.new(); bm.from_mesh(gme); bm.faces.ensure_lookup_table()
    gxyz0 = np.array([list(gen.matrix_world @ v.co) for v in gme.vertices])
    gtop = float(gxyz0[:, 2].max()); gbot = float(gxyz0[:, 2].min())
    gH = gtop - gbot
    gW = float(gxyz0[:, 0].max() - gxyz0[:, 0].min())
    gcx = float((gxyz0[:, 0].max() + gxyz0[:, 0].min()) / 2)
    # keep: front-facing faces, central, in the mid-face band (drops its hair + shoulders)
    # keep the whole generated head (its hair sits inside the R2 hair shell)
    # remove the generated head's own thick glasses: front shell + temple arms
    bm = bmesh.new(); bm.from_mesh(gme); bm.faces.ensure_lookup_table()
    gz0 = min(v.co.z for v in bm.verts); gz1 = max(v.co.z for v in bm.verts)
    gHh = gz1 - gz0
    band0 = gz0 + 0.50 * gHh
    band1 = gz0 + 0.78 * gHh
    dropg = []
    for f in bm.faces:
        c = f.calc_center_median()
        if not (band0 < c.z < band1):
            continue
        if c.y < -0.575 or (abs(c.x - gcx) > 0.16 and c.y < -0.42):
            dropg.append(f)
    bmesh.ops.delete(bm, geom=dropg, context='FACES')
    bm.to_mesh(gme); bm.free(); gme.update()
    # remove the generated head's own thick glasses by per-band depth protrusion
    bm = bmesh.new(); bm.from_mesh(gme); bm.faces.ensure_lookup_table()
    gz0 = min(v.co.z for v in bm.verts); gz1 = max(v.co.z for v in bm.verts)
    gHh = gz1 - gz0
    band = 0.02 * gHh
    dropg = []
    nbands = int(1.0 / 0.02)
    for bi in range(nbands):
        z0 = gz0 + bi * band
        z1 = z0 + band
        sub = [f for f in bm.faces
               if z0 <= f.calc_center_median().z < z1
               and abs(f.calc_center_median().x - gcx) < 0.17
               and f.calc_center_median().y < 0.1]
        if len(sub) < 8:
            continue
        ys = np.array([f.calc_center_median().y for f in sub])
        y_ref = float(np.percentile(ys, 12))
        for f in sub:
            if f.calc_center_median().y < y_ref - 0.045:
                dropg.append(f)
    bmesh.ops.delete(bm, geom=dropg, context='FACES')
    bm.to_mesh(gme); bm.free(); gme.update()

    rep['genGlassesRemoved'] = len(dropg)
    rep['genFaceKept'] = len(gme.polygons)

    # both are head+hair busts: match bbox height and align top / centre / nose depth
    gxyz = np.array([list(gen.matrix_world @ v.co) for v in gme.vertices])
    g_h = float(gxyz[:, 2].max() - gxyz[:, 2].min())
    r_h = float(m['top'] - xyz[:, 2].min())
    s2 = r_h / g_h
    gen.scale = (s2, s2, s2)
    bpy.context.view_layer.update()
    gxyz = np.array([list(gen.matrix_world @ v.co) for v in gme.vertices])
    g_cx = float((gxyz[:, 0].max() + gxyz[:, 0].min()) / 2)
    mm = (gxyz[:, 2] > gxyz[:, 2].min() + 0.35 * g_h) & (gxyz[:, 2] < gxyz[:, 2].min() + 0.70 * g_h)
    g_nose = float(gxyz[mm, 1].min()) if mm.any() else float(gxyz[:, 1].min())
    gen.location = (gen.location.x + (m['cx'] - g_cx),
                    gen.location.y + (m['noseY'] - g_nose),
                    gen.location.z + (m['top'] - float(gxyz[:, 2].max())))
    bpy.context.view_layer.update()
    gxyz = np.array([list(gen.matrix_world @ v.co) for v in gme.vertices])
    rep['gen'] = {'scale': round(s2, 4), 'top': round(float(gxyz[:, 2].max()), 4),
                  'bottom': round(float(gxyz[:, 2].min()), 4),
                  'height': round(float(gxyz[:, 2].max() - gxyz[:, 2].min()), 4),
                  'cx': round(float((gxyz[:, 0].max() + gxyz[:, 0].min()) / 2), 4)}
    gmat = mat_gray('GenGray', (0.60, 0.60, 0.62))
    gme.materials.clear(); gme.materials.append(gmat)
    for p in gme.polygons:
        p.use_smooth = True

    render_views([gen], OUT, 'gen', frame_center, frame_scale, views)
    render_views([gen], OUT, 'genface', face_center, face_scale, [('front', 0), ('left45', -45)])

    # ---------- R2 hair volume only ----------
    before = set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(R2))
    r2h = next(o for o in bpy.context.scene.objects if o not in before and o.type == 'MESH')
    hm = r2h.data
    bm = bmesh.new(); bm.from_mesh(hm); bm.faces.ensure_lookup_table()
    drop = []
    for f in bm.faces:
        c = f.calc_center_median()
        rad = math.hypot(c.x, c.y)
        is_hair = (rad > 0.115 and c.z > 0.30) or (c.z > 0.92 and rad > 0.07)
        if not is_hair:
            drop.append(f)
    bmesh.ops.delete(bm, geom=drop, context='FACES')
    # keep only the largest connected component so R2's own glasses shells are dropped
    bm.faces.ensure_lookup_table()
    seen = set(); comps = []
    for f in bm.faces:
        if f.index in seen:
            continue
        st = [f]; comp = [f]; seen.add(f.index)
        while st:
            c = st.pop()
            for e in c.edges:
                for nf in e.link_faces:
                    if nf.index not in seen:
                        seen.add(nf.index); st.append(nf); comp.append(nf)
        comps.append(comp)
    if comps:
        main = max(comps, key=len)
        keepset = {x.index for x in main}
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.index not in keepset], context='FACES')
    bm.to_mesh(hm); bm.free(); hm.update()
    r2h.scale = (S, S, S)
    r2h.location = (r2.location.x, r2.location.y, r2.location.z)
    bpy.context.view_layer.update()
    hmat = mat_gray('R2HairGray', (0.52, 0.50, 0.49))
    hm.materials.clear(); hm.materials.append(hmat)
    for p in hm.polygons:
        p.use_smooth = True
    rep['hairFaces'] = len(hm.polygons)

    # ---------- new parametric glasses (thin round frame) ----------
    frame_m = mat_gray('ComboFrame', (0.06, 0.06, 0.07))
    lens_m = mat_flat('ComboLens', (0.88, 0.91, 0.95))
    r_major, r_minor, half = 0.024, 0.0016, 0.028
    eye_y = m['noseY'] - 0.006
    gparts = []
    for sx in (-1, 1):
        bpy.ops.mesh.primitive_torus_add(major_radius=r_major, minor_radius=r_minor,
                                         major_segments=44, minor_segments=8,
                                         location=(m['cx'] + sx * half, eye_y, m['eyeZ']),
                                         rotation=(1.5708, 0, 0))
        o = bpy.context.active_object
        o.data.materials.append(frame_m)
        gparts.append(o)
        bpy.ops.mesh.primitive_circle_add(vertices=44, radius=r_major * 0.95, fill_type='NGON',
                                          location=(m['cx'] + sx * half, eye_y, m['eyeZ']),
                                          rotation=(1.5708, 0, 0))
        o2 = bpy.context.active_object
        o2.data.materials.append(lens_m)
        gparts.append(o2)
    bpy.ops.mesh.primitive_cylinder_add(vertices=10, radius=r_minor, depth=2 * (half - r_major),
                                        location=(m['cx'], eye_y, m['eyeZ']),
                                        rotation=(0, 1.5708, 0))
    o = bpy.context.active_object
    o.data.materials.append(frame_m)
    gparts.append(o)
    for sx in (-1, 1):
        bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=r_minor * 0.95, depth=0.10,
                                            location=(m['cx'] + sx * (half + r_major),
                                                      eye_y + 0.05, m['eyeZ']),
                                            rotation=(1.5708, 0, 0))
        o = bpy.context.active_object
        o.data.materials.append(frame_m)
        gparts.append(o)
    rep['glasses'] = {'ringRadius': r_major, 'tube': r_minor, 'halfIPD': half,
                      'outerWidth': round(2 * (half + r_major), 4),
                      'eyeZ': round(m['eyeZ'], 4), 'eyeY': round(eye_y, 4)}

    # ---------- combo renders ----------
    # main combo: gen face (carries its own glasses) + R2 hair volume
    render_views([gen, r2h], OUT, 'combo', frame_center, frame_scale, views)
    render_views([gen, r2h], OUT, 'comboface', face_center, face_scale,
                 [('front', 0), ('left45', -45)])
    # variant with the new thin parametric frame drawn on top (shows the doubling issue)
    render_views([gen, r2h] + gparts, OUT, 'comboglass', frame_center, frame_scale,
                 [('front', 0), ('left45', -45)])
    render_views(gparts, OUT, 'glassonly', (m['cx'], 0.0, m['eyeZ']), 0.16, [('front', 0)])

    (OUT / 'combo-report.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2),
                                           encoding='utf-8')
    print('COMBO2_OK', json.dumps(rep))


if __name__ == '__main__':
    main()
