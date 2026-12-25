"""R5: non-destructive trial fit of the R2 head (pre-projection bust) onto the R3 C body.

- R2 white.glb: cleanup, cut the head above the neck (keep its own hair/glasses),
  fit uniform scale + translation to the C head using silhouette anchors (ears / jaw / neck).
- R3 C body: hide/delete its own head above the neck (keep body + collar).
- render full-body + head-shoulder multi-angle, output stats (head/body ratio).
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

ROOT = Path(__file__).resolve().parents[4]
R2 = ROOT / 'tests/acceptance/evidence/v9/heads/r2/realistic-generate/white.glb'
R3 = ROOT / 'tests/acceptance/evidence/v9/bodies/r3/realistic-paint/textured.glb'
OUT = ROOT / 'tests/acceptance/runs/v9-r5-r2head-trial-v1'


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def mesh_xyz(me, mw):
    return np.array([list(mw @ v.co) for v in me.vertices])


def width_profile(xyz, nb=120):
    z = xyz[:, 2]
    edges = np.linspace(z.min(), z.max(), nb + 1)
    prof = []
    for i in range(nb):
        m = (z >= edges[i]) & (z < edges[i + 1])
        if not m.any():
            prof.append(0.0)
        else:
            xs = xyz[m, 0]
            prof.append(float(xs.max() - xs.min()))
    return edges, np.array(prof)


def find_neck(edges, prof):
    """head top -> width rises to head, then falls to a local min (neck), then rises (shoulders)."""
    n = len(prof)
    i = n - 1
    # go down from top while width increases (or stays)
    while i > 0 and prof[i - 1] >= prof[i] * 0.98:
        i -= 1
    # now walk down until a local min
    j = i
    while j > 0 and prof[j - 1] <= prof[j] * 1.02:
        j -= 1
    return float(edges[j])


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    stats = {}

    # ---------- R2 head ----------
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(R2))
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    print('R2 mesh objects', [o.name for o in meshes])
    if len(meshes) > 1:
        bpy.ops.object.select_all(action='DESELECT')
        for o in meshes:
            o.select_set(True)
        bpy.context.view_layer.objects.active = meshes[0]
        bpy.ops.object.join()
        meshes = [bpy.context.view_layer.objects.active]
    r2 = meshes[0]
    me = r2.data
    # component cleanup
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    seen = set(); keep = set()
    for f in bm.faces:
        if f.index in seen:
            continue
        st = [f]; comp = [f]; seen.add(f.index)
        while st:
            cur = st.pop()
            for e in cur.edges:
                for nf in e.link_faces:
                    if nf.index not in seen:
                        seen.add(nf.index); st.append(nf); comp.append(nf)
        if len(comp) >= max(16, len(bm.faces) * 0.004):
            keep.update(x.index for x in comp)
    drop = [f for f in bm.faces if f.index not in keep]
    for f in drop:
        bm.faces.remove(f)
    bm.to_mesh(me); bm.free(); me.update()

    xyz = mesh_xyz(me, r2.matrix_world)
    edges, prof = width_profile(xyz)
    neck_r2 = 0.30  # silhouette has no neck dip (hair covers); cut by inspection
    head_top = float(xyz[:, 2].max())
    stats['R2'] = {'faces': len(me.polygons), 'verts': len(me.vertices),
                   'neckZ': round(neck_r2, 4), 'top': round(head_top, 4),
                   'headHeight': round(head_top - neck_r2, 4)}

    # cut R2 to head-only (z >= neck - 0.01) : delete faces below
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    kill = [f for f in bm.faces if f.calc_center_median().z < neck_r2 - 0.01]
    bmesh.ops.delete(bm, geom=kill, context='FACES')
    bm.to_mesh(me); bm.free(); me.update()
    stats['R2']['headFacesAfterCut'] = len(me.polygons)

    xyz = mesh_xyz(me, r2.matrix_world)
    headWidth_r2 = float(xyz[:, 0].max() - xyz[:, 0].min())
    stats['R2']['headWidth'] = round(headWidth_r2, 4)

    # gray material
    grayr = bpy.data.materials.new('TrialGrayR2')
    grayr.use_nodes = True
    b = next(n for n in grayr.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (0.60, 0.58, 0.56, 1)
    b.inputs['Roughness'].default_value = 0.6
    me.materials.clear(); me.materials.append(grayr)
    for p in me.polygons:
        p.use_smooth = True

    # ---------- R3 C body ----------
    before_objs = set(bpy.context.scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(R3))
    body = next(o for o in bpy.context.scene.objects if o not in before_objs and o.type == 'MESH')
    meb = body.data
    bm = bmesh.new()
    bm.from_mesh(meb)
    bm.verts.ensure_lookup_table()
    bv = [v for v in bm.verts if any(e.is_boundary for e in v.link_edges)]
    bmesh.ops.remove_doubles(bm, verts=bv, dist=1e-6)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    for f in bm.faces:
        f.smooth = True
    bm.to_mesh(meb); bm.free(); meb.update()

    xyzc = mesh_xyz(meb, body.matrix_world)
    edgesc, profc = width_profile(xyzc)
    neck_c = 0.72   # known head cut (hi.z - 0.27)
    top_c = float(xyzc[:, 2].max())
    stats['R3C'] = {'neckZ': round(neck_c, 4), 'top': round(top_c, 4),
                    'headHeight': round(top_c - neck_c, 4),
                    'totalHeight': round(float(xyzc[:, 2].max() - xyzc[:, 2].min()), 4)}

    hm = xyzc[:, 2] > neck_c
    headw_c = float(xyzc[hm, 0].max() - xyzc[hm, 0].min())
    stats['R3C']['headWidth'] = round(headw_c, 4)

    # hide C head: delete faces above neck
    bm = bmesh.new()
    bm.from_mesh(meb)
    bm.faces.ensure_lookup_table()
    kill = [f for f in bm.faces if f.calc_center_median().z > neck_c]
    bmesh.ops.delete(bm, geom=kill, context='FACES')
    bm.to_mesh(meb); bm.free(); meb.update()
    stats['R3C']['bodyFacesAfterHeadRemoved'] = len(meb.polygons)

    grayc = bpy.data.materials.new('TrialGrayBody')
    grayc.use_nodes = True
    b2 = next(n for n in grayc.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b2.inputs['Base Color'].default_value = (0.52, 0.52, 0.55, 1)
    b2.inputs['Roughness'].default_value = 0.65
    meb.materials.clear(); meb.materials.append(grayc)

    # ---------- fit: scale + translation (anchors: head height & head top) ----------
    s = headw_c / stats['R2']['headWidth']  # match head width (crown width incl. hair)
    # align: R2 top -> C top, x centred on both centroids
    xc_c = float((xyzc[:, 0].max() + xyzc[:, 0].min()) / 2)
    xc_r2 = float((xyz[:, 0].max() + xyz[:, 0].min()) / 2)
    yc_c = float((xyzc[:, 1].max() + xyzc[:, 1].min()) / 2)
    yc_r2 = float((xyz[:, 1].max() + xyz[:, 1].min()) / 2)
    tx = xc_c - s * xc_r2
    ty = yc_c - s * yc_r2
    tz = top_c - s * float(xyz[:, 2].max())

    r2.location = (tx, ty, tz)
    r2.scale = (s, s, s)
    bpy.context.view_layer.update()

    # final numbers after transform
    xyz2 = np.array([[*(r2.matrix_world @ v.co)] for v in me.vertices])
    stats['fit'] = {'scale': round(s, 4), 'tx': round(tx, 4), 'ty': round(ty, 4),
                    'tz': round(tz, 4), 'anchors': 'head top + head height (crown->neck) + x/y centroid'}
    stats['after'] = {'assembledTop': round(float(xyz2[:, 2].max()), 4),
                      'assembledHeadHeight': round(float(xyz2[:, 2].max() - neck_c), 4),
                      'headBodyRatio': round(float(stats['R3C']['headHeight']) / stats['R3C']['totalHeight'], 4)}

    # ---------- render ----------
    scene = bpy.context.scene
    scene.render.engine = 'BLENDER_EEVEE'
    scene.render.resolution_x = 720
    scene.render.resolution_y = 1080
    scene.render.image_settings.file_format = 'PNG'
    scene.render.film_transparent = True
    scene.view_settings.view_transform = 'AgX'
    if scene.world is None:
        scene.world = bpy.data.worlds.new('TrialW')
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get('Background')
    if bg:
        bg.inputs[0].default_value = (0.05, 0.05, 0.06, 1)

    lo = Vector((float(xyzc[:, 0].min()), float(xyzc[:, 1].min()), float(xyzc[:, 2].min())))
    hi = Vector((float(xyzc[:, 0].max()), float(xyzc[:, 1].max()), float(xyzc[:, 2].max())))
    H = hi.z - lo.z
    k = H / 1.68
    for role, pos, energy in [('Key', (-2.5 * k, -4 * k, 3.4 * k), 420 * k * k),
                              ('Fill', (2.6 * k, -3.5 * k, 2.4 * k), 220 * k * k),
                              ('Rim', (.5 * k, 2.7 * k, 3.4 * k), 300 * k * k)]:
        ld = bpy.data.lights.new('T.' + role, 'AREA')
        ld.energy, ld.size = energy, 2.0 * k
        o = bpy.data.objects.new('T.' + role, ld)
        scene.collection.objects.link(o)
        o.location = pos
        look_at(o, (0, 0, H / 2))
    cam_d = bpy.data.cameras.new('TrialCam')
    cam = bpy.data.objects.new('TrialCam', cam_d)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam_d.type = 'ORTHO'

    def shoot(name, center, scale, az):
        rad = math.radians(az)
        cam.location = (center[0] + 4 * math.sin(rad), center[1] - 4 * math.cos(rad), center[2])
        look_at(cam, center)
        cam_d.ortho_scale = scale
        scene.render.filepath = str(OUT / name)
        bpy.ops.render.render(write_still=True)

    cfull = (0, 0, H / 2)
    for nm, az in [('front', 0), ('45deg', 45), ('side', 90), ('back', 180)]:
        shoot(f'full_{nm}.png', cfull, H * 1.08, az)
    hc = (0, 0, top_c - H * 0.10)
    for nm, az in [('front', 0), ('45deg', 45), ('side', 90), ('back', 180)]:
        shoot(f'head_{nm}.png', hc, H * 0.34, az)

    (OUT / 'trial-stats.json').write_text(json.dumps(stats, ensure_ascii=False, indent=2),
                                          encoding='utf-8')
    print('TRIAL_OK', json.dumps(stats))


if __name__ == '__main__':
    main()
