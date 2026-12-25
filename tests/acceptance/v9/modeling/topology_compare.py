"""R4-02: local quad rebuild of the shoulder-to-upper-arm region (real character).

Run (background Blender):
  blender -b --factory-startup --python topology_compare.py -- --target realistic --out DIR

The source is the kit organic base (T-pose, the same base the rig workflow uses).
We cut the left shoulder/upper-arm band out of it ("original": dense, quad-dominant
but with thousands of irregular-valence interior vertices), then fit a clean
structured quad tube to that same surface ("rebuilt": 6 ring loops x 20 columns,
all interior vertices valence 4). Both are measured and rendered: wireframe,
subdivision, and a valence heat map.
"""
import argparse
import json
import math
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'targets/three-d'))

import bpy
import bmesh
from mathutils import Vector, Quaternion
from mathutils.bvhtree import BVHTree
import dsh_blender_kit as kit

TARGETS = {
    'realistic': {'height': 1.68,
                  'p': {'heads': 7.3, 'shoulder_width': .25, 'hip_width': .20,
                        'torso_depth': .14, 'arm_length': .34, 'leg_length': .53}},
    'anime': {'height': 1.52,
              'p': {'heads': 6.3, 'shoulder_width': .225, 'hip_width': .19,
                    'torso_depth': .135, 'arm_length': .35, 'leg_length': .51}},
}
NU, NV = 20, 6          # columns around the arm, ring loops along it
T0, T1 = 0.03, 0.90     # fraction of shoulder->elbow length
RADIUS_LIMIT = 0.105    # metres around the arm axis


def bm_metrics(mesh):
    bm = bmesh.new()
    bm.from_mesh(mesh)
    quads = sum(len(f.verts) == 4 for f in bm.faces)
    tris = sum(len(f.verts) == 3 for f in bm.faces)
    ngons = sum(len(f.verts) > 4 for f in bm.faces)
    hist = {}
    poles = 0
    boundary = 0
    for v in bm.verts:
        n = len(v.link_edges)
        hist[n] = hist.get(n, 0) + 1
        if v.is_boundary:
            boundary += 1
        elif n != 4:
            poles += 1
    nonman = sum((not e.is_manifold) and (not e.is_boundary) for e in bm.edges)
    boundary_edges = sum(e.is_boundary for e in bm.edges)
    out = {'verts': len(bm.verts), 'edges': len(bm.edges), 'faces': len(bm.faces),
           'quads': quads, 'triangles': tris, 'ngons': ngons,
           'quadRatio': round(quads / max(1, len(bm.faces)), 4),
           'nonManifoldEdges': nonman, 'boundaryEdges': boundary_edges,
           'boundaryVerts': boundary,
           'nonFourValenceInterior': poles,
           'valence': {str(k): v for k, v in sorted(hist.items())}}
    bm.free()
    return out


def mesh_object(name, verts, faces):
    me = bpy.data.meshes.new(name + 'Mesh')
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def emission_mat(name, color):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Color'].default_value = (*color, 1.0)
    em.inputs['Strength'].default_value = 1.0
    nt.links.new(em.outputs['Emission'], out.inputs['Surface'])
    return m


def light_mat(name, color=(0.72, 0.72, 0.72)):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get('Principled BSDF')
    bsdf.inputs['Base Color'].default_value = (*color, 1.0)
    bsdf.inputs['Roughness'].default_value = 0.65
    return m


def render_masks(obj, tag, out_dir, cam, scene):
    """Three diagnostic passes: wire, subdiv, valence heat."""
    files = {}
    # valence colour attribute on a copy
    heat = obj.copy()
    heat.data = obj.data.copy()
    heat.name = obj.name + '_heat'
    scene.collection.objects.link(heat)
    me = heat.data
    col = me.color_attributes.new(name='valence', type='FLOAT_COLOR', domain='POINT')
    import bmesh as _bm
    b = _bm.new()
    b.from_mesh(me)
    vv = {}
    for v in b.verts:
        n = len(v.link_edges)
        if v.is_boundary:
            c = (0.20, 0.45, 0.95)      # boundary
        elif n == 4:
            c = (0.20, 0.62, 0.25)      # regular quad vertex
        elif n in (3, 5):
            c = (0.95, 0.72, 0.12)
        else:
            c = (0.90, 0.25, 0.15)
        vv[v.index] = c
    b.free()
    for i in range(len(me.vertices)):
        col.data[i].color = (*vv[i], 1.0)
    hm = bpy.data.materials.new('HeatMat')
    hm.use_nodes = True
    nt = hm.node_tree
    nt.nodes.clear()
    o = nt.nodes.new('ShaderNodeOutputMaterial')
    e = nt.nodes.new('ShaderNodeEmission')
    a = nt.nodes.new('ShaderNodeAttribute')
    a.attribute_name = 'valence'
    nt.links.new(a.outputs['Color'], e.inputs['Color'])
    nt.links.new(e.outputs['Emission'], o.inputs['Surface'])
    heat.data.materials.clear()
    heat.data.materials.append(hm)
    obj.hide_render = True
    scene.render.filepath = str(out_dir / f'{tag}_heat.png')
    bpy.ops.render.render(write_still=True)
    files['heat'] = f'{tag}_heat.png'
    heat.hide_render = True

    wire = heat.copy()
    wire.data = heat.data.copy()
    wire.name = obj.name + '_wire'
    scene.collection.objects.link(wire)
    wire.data.materials.clear()
    wire.data.materials.append(emission_mat('WireMat', (0.92, 0.92, 0.95)))
    wmod = wire.modifiers.new('wire', 'WIREFRAME')
    wmod.thickness = 0.0016
    wmod.use_replace = True
    wire.hide_render = False
    scene.render.filepath = str(out_dir / f'{tag}_wire.png')
    bpy.ops.render.render(write_still=True)
    files['wire'] = f'{tag}_wire.png'
    wire.hide_render = True

    sub = heat.copy()
    sub.data = heat.data.copy()
    sub.name = obj.name + '_subd'
    scene.collection.objects.link(sub)
    sub.data.materials.clear()
    sub.data.materials.append(light_mat('SubdMat'))
    s = sub.modifiers.new('subd', 'SUBSURF')
    s.levels = 2
    s.render_levels = 2
    for p in sub.data.polygons:
        p.use_smooth = True
    sub.hide_render = False
    scene.render.filepath = str(out_dir / f'{tag}_subd.png')
    bpy.ops.render.render(write_still=True)
    files['subd'] = f'{tag}_subd.png'
    sub.hide_render = True

    obj.hide_render = False
    for o in (heat, wire, sub):
        bpy.data.objects.remove(o, do_unlink=True)
    return files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--target', choices=sorted(TARGETS), default='realistic')
    ap.add_argument('--out', type=Path, required=True)
    opt = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = opt.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    cfg = TARGETS[opt.target]
    H = cfg['height']

    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    body = kit.character.build_organic_base(height=H, proportions=cfg['p'], name='TopoBody')
    bpy.context.view_layer.update()
    anchors = body['kit.anchors']
    S = Vector(anchors['shoulder.L'])
    E = Vector(anchors['elbow.L'])
    axis = (E - S).normalized()
    L = (E - S).length
    verts = [v.co.copy() for v in body.data.vertices]
    polys = [tuple(p.vertices) for p in body.data.polygons]
    bvh = BVHTree.FromPolygons(verts, polys)

    def in_region(co):
        d = co - S
        t = d.dot(axis)
        if not (T0 * L <= t <= T1 * L):
            return False
        return (d - axis * t).length <= RADIUS_LIMIT

    # ---- original region: faces fully inside the band -----------------------
    keep = [p for p in polys if all(in_region(verts[i]) for i in p)]
    used = sorted({i for p in keep for i in p})
    remap = {old: new for new, old in enumerate(used)}
    orig_faces = [[remap[i] for i in p] for p in keep]
    orig_verts = [tuple(verts[i]) for i in used]
    orig = mesh_object('RegionOriginal', orig_verts, orig_faces)
    m_orig = bm_metrics(orig.data)

    # ---- rebuilt patch: structured quad tube fitted to the same surface ----
    e1 = Vector((0.0, 1.0, 0.0))
    e2 = axis.cross(e1).normalized()
    e1 = e2.cross(axis).normalized()
    grid = []
    misses = 0
    for j in range(NV + 1):
        t = T0 * L + (T1 - T0) * L * j / NV
        centre = S + axis * t
        ring = []
        for i in range(NU):
            th = 2 * math.pi * i / NU
            d = e1 * math.cos(th) + e2 * math.sin(th)
            origin = centre + d * 0.30
            hit = bvh.ray_cast(origin, -d)
            if hit[0] is None:
                misses += 1
                ring.append(tuple(centre + d * 0.03))
            else:
                ring.append(tuple(hit[0]))
        grid.append(ring)
    new_verts = [grid[j][i] for j in range(NV + 1) for i in range(NU)]
    def idx(j, i):
        return j * NU + (i % NU)
    new_faces = []
    for j in range(NV):
        for i in range(NU):
            new_faces.append([idx(j, i), idx(j, i + 1), idx(j + 1, i + 1), idx(j + 1, i)])
    rebuilt = mesh_object('RegionRebuilt', new_verts, new_faces)
    m_new = bm_metrics(rebuilt.data)

    # ---- surface deviation original -> rebuilt ----------------------------
    rb = bmesh.new()
    rb.from_mesh(rebuilt.data)
    rb_faces = [[v.index for v in f.verts] for f in rb.faces]
    rb.free()
    bvh_new = BVHTree.FromPolygons(new_verts, rb_faces)
    dists = []
    for co in orig_verts:
        loc, nor, idx, dd = bvh_new.find_nearest(co)
        if dd is not None:
            dists.append(dd)
    dists.sort()
    p95 = dists[int(len(dists) * 0.95)] if dists else None
    dev = {'samples': len(dists), 'p95mm': round(p95 * 1000, 3) if p95 else None,
           'maxmm': round(dists[-1] * 1000, 3) if dists else None,
           'p95_relToH': round(p95 / H, 5) if p95 else None,
           'max_relToH': round(dists[-1] / H, 5) if dists else None}

    # ---- edge-flow: ring edges should be circumferential --------------------
    flows = []
    for j in range(NV + 1):
        centre = S + axis * (T0 * L + (T1 - T0) * L * j / NV)
        for i in range(NU):
            a = Vector(grid[j][i])
            b = Vector(grid[j][(i + 1) % NU])
            e = (b - a).normalized()
            radial = (a - centre)
            radial = (radial - axis * radial.dot(axis))
            if radial.length < 1e-6:
                continue
            radial.normalize()
            tangent = axis.cross(radial).normalized()
            flows.append(math.degrees(math.acos(max(-1.0, min(1.0, abs(e.dot(tangent)))))))
    flow_mean = sum(flows) / len(flows) if flows else None

    # ---- renders -----------------------------------------------------------
    scene = bpy.context.scene
    scene.render.resolution_x, scene.render.resolution_y = 900, 700
    scene.render.engine = next(e for e in ('BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE')
                               if e in [i.identifier for i in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items])
    scene.render.image_settings.file_format = 'PNG'
    scene.render.film_transparent = False
    kit.lookdev.clean_world_bg(color=(.12, .13, .15), strength=1.0)
    for role, pos, energy in [('Key', (0.9, -1.6, 2.3), 120), ('Fill', (0.2, -1.2, 1.4), 40)]:
        d = bpy.data.lights.new('L' + role, 'AREA')
        d.energy, d.size = energy, 1.2
        o = bpy.data.objects.new('L' + role, d)
        scene.collection.objects.link(o)
        o.location = pos
        o.rotation_euler = (Vector((0.34, 0, 1.32)) - Vector(pos)).to_track_quat('-Z', 'Y').to_euler()
    cam_data = bpy.data.cameras.new('TopoCam')
    cam_data.type = 'ORTHO'
    cam_data.ortho_scale = 0.42
    cam = bpy.data.objects.new('TopoCam', cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    centre = S + axis * (0.55 * L)
    cam.location = (centre.x, centre.y - 3.0, centre.z)
    cam.rotation_euler = (Vector(centre) - Vector(cam.location)).to_track_quat('-Z', 'Y').to_euler()

    body.hide_render = True
    orig.hide_render = False
    rebuilt.hide_render = True
    files_o = render_masks(orig, 'orig', out, cam, scene)
    orig.hide_render = True
    rebuilt.hide_render = False
    files_n = render_masks(rebuilt, 'rebuilt', out, cam, scene)

    report = {'target': opt.target, 'height': H, 'blender': bpy.app.version_string,
              'region': {'axis': 'shoulder.L->elbow.L', 'tRange': [T0, T1],
                         'lengthM': round(L, 4), 'radiusLimitM': RADIUS_LIMIT,
                         'centre': [round(c, 4) for c in centre]},
              'rebuiltPatch': {'grid': [NV, NU], 'raysMissed': misses},
              'original': m_orig, 'rebuilt': m_new,
              'deviation': dev, 'edgeFlowDeg': round(flow_mean, 2) if flow_mean is not None else None,
              'renders': {**files_o, **files_n}}
    (out / 'topology_compare.json').write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                               encoding='utf-8')
    print('TOPOLOGY_COMPARE_OK', json.dumps({
        'orig': {k: m_orig[k] for k in ('verts', 'faces', 'quadRatio', 'nonFourValenceInterior',
                                        'nonManifoldEdges')},
        'new': {k: m_new[k] for k in ('verts', 'faces', 'quadRatio', 'nonFourValenceInterior',
                                      'nonManifoldEdges')},
        'dev': dev, 'misses': misses, 'flow': report['edgeFlowDeg']}))


if __name__ == '__main__':
    main()
