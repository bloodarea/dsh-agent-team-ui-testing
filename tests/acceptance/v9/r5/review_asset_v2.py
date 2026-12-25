"""R5 asset review: per-asset 3 forms x 3 views + stats.

Forms:  textured (asset's own materials) | clay (matte grey 0.55 / rough 0.8) |
        wire (clay + Wireframe shader node, pixel-width lines)
Views:  front / 45 / side, orthographic, normalised to bbox height = 1.0, same lights.
Output: runs/v9-r5-asset-review-v1/cells/<key>_<form>_<view>.png + stats_<key>.json

CLI: blender -b --factory-startup --python-exit-code 1 --python review_asset.py -- --key K --path P
"""
import sys
sys.dont_write_bytecode = True

import argparse
import json
import math
import time
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[4]
CURRENT_KEY = ''
OUT = ROOT / 'tests/acceptance/runs/v9-r5-asset-review-v2'
CELL_W, CELL_H = 420, 620
FRONT_AZ = {'tripo-real-head': 90.0, 'tripo-real-body': 90.0, 'tripo-anime-head': 90.0,
            'tripo-anime-body': 90.0, 'hunyuan-real-head': 0.0, 'hunyuan-anime-head': 0.0,
            'hunyuan-anime-painted': 0.0, 'r3-real-painted': 0.0, 'r3-anime-painted': 0.0,
            'r2-head-bust': 0.0, 'proc-real': 0.0, 'proc-anime': 0.0}


def load(path: Path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if path.suffix.lower() == '.blend':
        bpy.ops.wm.open_mainfile(filepath=str(path))
    else:
        bpy.ops.import_scene.gltf(filepath=str(path))


def mesh_objs():
    return [o for o in bpy.context.scene.objects if o.type == 'MESH']


def world_bounds(objs):
    pts = []
    for o in objs:
        co = np.empty(len(o.data.vertices) * 3)
        o.data.vertices.foreach_get('co', co)
        co = co.reshape(-1, 3)
        M = np.array(o.matrix_world)
        pts.append(co @ M[:3, :3].T + M[:3, 3])
    P = np.vstack(pts)
    # robust bounds: ignore stray fragments in the 0.5 % tails
    lo = np.percentile(P, 0.5, axis=0)
    hi = np.percentile(P, 99.5, axis=0)
    return lo, hi


def normalise(objs, target_h=1.0):
    lo, hi = world_bounds(objs)
    h = float(hi[2] - lo[2])
    s = target_h / max(h, 1e-6)
    ctr = (lo + hi) * 0.5
    from mathutils import Matrix
    S = Matrix.Scale(s, 4)
    T = Matrix.Translation(-Vector(ctr))
    for o in objs:
        o.matrix_world = S @ T @ o.matrix_world
    bpy.context.view_layer.update()
    return s, h


def make_clay_mat():
    m = bpy.data.materials.get('REVIEW_clay')
    if m:
        return m
    m = bpy.data.materials.new('REVIEW_clay')
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (0.55, 0.55, 0.55, 1)
    b.inputs['Roughness'].default_value = 0.8
    b.inputs['Metallic'].default_value = 0.0
    return m


def make_wire_mat():
    m = bpy.data.materials.get('REVIEW_wire')
    if m:
        return m
    m = bpy.data.materials.new('REVIEW_wire')
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    clay = nt.nodes.new('ShaderNodeBsdfPrincipled')
    clay.inputs['Base Color'].default_value = (0.62, 0.62, 0.62, 1)
    clay.inputs['Roughness'].default_value = 0.8
    black = nt.nodes.new('ShaderNodeEmission')
    black.inputs['Color'].default_value = (0.02, 0.02, 0.02, 1)
    black.inputs['Strength'].default_value = 1.0
    wf = nt.nodes.new('ShaderNodeWireframe')
    wf.use_pixel_size = True
    wf.inputs['Size'].default_value = 1.1
    mix = nt.nodes.new('ShaderNodeMixShader')
    nt.links.new(wf.outputs['Fac'], mix.inputs['Fac'])
    nt.links.new(clay.outputs['BSDF'], mix.inputs[1])
    nt.links.new(black.outputs['Emission'], mix.inputs[2])
    nt.links.new(mix.outputs['Shader'], out.inputs['Surface'])
    return m


def make_wire_surface_mat():
    m = bpy.data.materials.get('REVIEW_wire_surface')
    if m:
        return m
    m = bpy.data.materials.new('REVIEW_wire_surface')
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    clay = nt.nodes.new('ShaderNodeBsdfPrincipled')
    clay.inputs['Base Color'].default_value = (0.62, 0.62, 0.62, 1)
    clay.inputs['Roughness'].default_value = 0.8
    dark = nt.nodes.new('ShaderNodeEmission')
    dark.inputs['Color'].default_value = (0.10, 0.10, 0.11, 1)
    dark.inputs['Strength'].default_value = 1.0
    wf = nt.nodes.new('ShaderNodeWireframe')
    wf.use_pixel_size = False
    wf.inputs['Size'].default_value = 0.0015
    mix = nt.nodes.new('ShaderNodeMixShader')
    nt.links.new(wf.outputs['Fac'], mix.inputs['Fac'])
    nt.links.new(clay.outputs['BSDF'], mix.inputs[1])
    nt.links.new(dark.outputs['Emission'], mix.inputs[2])
    nt.links.new(mix.outputs['Shader'], out.inputs['Surface'])
    return m


def make_wire_tube_mat():
    m = bpy.data.materials.get('REVIEW_wire_tube')
    if m:
        return m
    m = bpy.data.materials.new('REVIEW_wire_tube')
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (0.06, 0.06, 0.07, 1)
    b.inputs['Roughness'].default_value = 0.55
    b.inputs['Metallic'].default_value = 0.0
    return m


def setup_scene():
    sc = bpy.context.scene
    sc.render.engine = 'BLENDER_EEVEE'
    sc.eevee.taa_render_samples = 8
    sc.render.resolution_x = CELL_W
    sc.render.resolution_y = CELL_H
    sc.render.film_transparent = True
    sc.render.image_settings.file_format = 'PNG'
    sc.render.image_settings.color_mode = 'RGBA'
    sc.view_settings.view_transform = 'AgX'
    if sc.world is None:
        sc.world = bpy.data.worlds.new('W')
    sc.world.use_nodes = True
    sc.world.node_tree.nodes['Background'].inputs[0].default_value = (0.05, 0.05, 0.055, 1)

    cd = bpy.data.cameras.new('RVCam')
    cam = bpy.data.objects.new('RVCam', cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = 'ORTHO'
    cd.ortho_scale = 1.20
    for role, off, energy, size in (('Key', (-1.6, -2.2, 1.6), 260.0, 2.2),
                                    ('Fill', (1.8, -1.8, 0.9), 120.0, 2.6),
                                    ('Rim', (0.4, 1.6, 1.8), 160.0, 2.0)):
        ld = bpy.data.lights.new(role, 'AREA')
        ld.energy = energy
        ld.size = size
        o = bpy.data.objects.new(role, ld)
        sc.collection.objects.link(o)
        o.location = off
        o.rotation_euler = (Vector((0, 0, 0)) - Vector(off)).to_track_quat('-Z', 'Y').to_euler()
    return cam, cd


def shoot(cam, cd, path, az_deg):
    a = math.radians(az_deg + FRONT_AZ.get(CURRENT_KEY, 0.0))
    R = 4.0
    cam.location = (R * math.sin(a), -R * math.cos(a), 0.0)
    cam.rotation_euler = (Vector((0, 0, 0)) - cam.location).to_track_quat('-Z', 'Y').to_euler()
    cd.ortho_scale = 1.20
    bpy.context.scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


def count_islands(max_faces=600_000):
    """"separate loose" on a duplicate; returns (count, note)."""
    objs = mesh_objs()
    total = sum(len(o.data.polygons) for o in objs)
    if total > max_faces:
        return None, f'not computed ({total:,} faces > {max_faces:,} cap)'
    dup = objs[0].copy()
    dup.data = objs[0].data.copy()
    bpy.context.scene.collection.objects.link(dup)
    for o in bpy.context.scene.objects:
        o.select_set(False)
    bpy.context.view_layer.objects.active = dup
    dup.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.mesh.separate(type='LOOSE')
    bpy.ops.object.mode_set(mode='OBJECT')
    parts = [o for o in bpy.context.scene.objects if o.type == 'MESH' and o.name.startswith(dup.name)]
    n = len(parts)
    for o in parts:
        bpy.data.objects.remove(o, do_unlink=True)
    return n, ''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--key', required=True)
    ap.add_argument('--path', required=True)
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])

    global CURRENT_KEY
    key, path = args.key, Path(args.path)
    CURRENT_KEY = key
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'cells').mkdir(exist_ok=True)
    t0 = time.time()
    rec = {'key': key, 'path': str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
           'exists': path.exists()}
    if not path.exists():
        rec['error'] = 'missing file'
        (OUT / f'stats_{key}.json').write_text(json.dumps(rec, indent=2), encoding='utf-8')
        print('REVIEW_FAIL ' + json.dumps(rec))
        return

    load(path)
    objs = mesh_objs()
    if not objs:
        rec['error'] = 'no mesh objects'
        (OUT / f'stats_{key}.json').write_text(json.dumps(rec, indent=2), encoding='utf-8')
        print('REVIEW_FAIL ' + json.dumps(rec))
        return

    verts = sum(len(o.data.vertices) for o in objs)
    tris = 0
    uv_layers = 0
    slots = 0
    has_tex = False
    tex_sizes = []
    for o in objs:
        me = o.data
        me.calc_loop_triangles()
        tris += sum(max(0, len(p.vertices) - 2) for p in me.polygons)
        uv_layers = max(uv_layers, len(me.uv_layers))
        slots += len(me.materials)
        for m in me.materials:
            if m and m.use_nodes:
                for n in m.node_tree.nodes:
                    if n.type == 'TEX_IMAGE' and n.image and n.image.size[0] > 0:
                        has_tex = True
                        tex_sizes.append([int(n.image.size[0]), int(n.image.size[1])])
    lo, hi = world_bounds(objs)
    rec.update({'objects': len(objs), 'verts': int(verts), 'tris': int(tris),
                'uv_layers': int(uv_layers), 'material_slots': int(slots),
                'has_texture': bool(has_tex), 'texture_sizes': tex_sizes[:4],
                'bbox_before_norm': [[round(float(v), 4) for v in lo], [round(float(v), 4) for v in hi]],
                'size_before_norm': [round(float(v), 4) for v in (hi - lo)]})

    n_islands, note = count_islands()
    rec['islands'] = n_islands
    if note:
        rec['islands_note'] = note

    s, h = normalise(objs)
    rec['normalise'] = {'scale': round(float(s), 5), 'orig_height': round(float(h), 4)}

    cam, cd = setup_scene()
    clay = make_clay_mat()
    proxies = []
    for o in mesh_objs():
        d = o.copy()
        d.data = o.data.copy()
        bpy.context.scene.collection.objects.link(d)
        ntri = len(o.data.polygons)
        if ntri > 60000:
            dec = d.modifiers.new('Dec', 'DECIMATE')
            dec.ratio = 60000.0 / ntri
        d.hide_render = True
        proxies.append(d)
    rec['wire_proxy'] = {'objects': len(proxies), 'target_tris': 60000,
                         'decimated': rec['tris'] > 15000,
                         'note': '1:1 wireframe of the shipped mesh renders solid; proxy is a review aid'}
    forms = ['textured', 'clay', 'wire']
    views = [('front', 0.0), ('45', -45.0), ('side', -90.0)]
    made = []
    originals = mesh_objs()
    sc = bpy.context.scene
    head_z = None
    lo2, hi2 = world_bounds(originals)
    # face anchor = the front-most vertex (nose tip) -> works for busts and full bodies
    allv = []
    for o in originals:
        co = np.empty(len(o.data.vertices) * 3)
        o.data.vertices.foreach_get('co', co)
        co = co.reshape(-1, 3)
        M = np.array(o.matrix_world)
        allv.append(co @ M[:3, :3].T + M[:3, 3])
    V = np.vstack(allv)
    front = V[V[:, 1] < np.percentile(V[:, 1], 5)]
    head_h = 0.55
    head_z = float(np.median(front[:, 2])) + 0.02
    for form in forms:
        if form == 'clay':
            for o in originals:
                if o.data.materials:
                    for i in range(len(o.data.materials)):
                        o.data.materials[i] = clay
                else:
                    o.data.materials.append(clay)
        if form == 'wire':
            # the shipped meshes are triangle soups of 0.7-5 M tris: a 1:1 wireframe renders
            # solid, so the wire form uses a decimated proxy (~15 k tris) with surface-thin lines
            sc.render.engine = 'BLENDER_EEVEE'
            wire_mat = make_wire_surface_mat()
            for o in originals:
                o.hide_render = True
            for d in proxies:
                d.hide_render = False
                for i in range(max(1, len(d.data.materials))):
                    if len(d.data.materials) == 0:
                        d.data.materials.append(wire_mat)
                    else:
                        d.data.materials[i] = wire_mat
        else:
            sc.render.engine = 'BLENDER_EEVEE'
            for d in proxies:
                d.hide_render = True
            for o in originals:
                o.hide_render = False
        for vname, az in views:
            p = OUT / 'cells' / f'{key}_{form}_{vname}.png'
            shoot(cam, cd, p, az)
            made.append(p.name)
        if form == 'wire':
            # extra head/face closeup so the edge flow is legible
            cd.ortho_scale = head_h
            a = math.radians(FRONT_AZ.get(key, 0.0))
            cam.location = (4.0 * math.sin(a), -4.0 * math.cos(a), head_z)
            cam.rotation_euler = (Vector((0, 0, head_z)) - cam.location).to_track_quat('-Z', 'Y').to_euler()
            p = OUT / 'cells' / f'{key}_{form}_closeup.png'
            sc.render.filepath = str(p)
            bpy.ops.render.render(write_still=True)
            made.append(p.name)
            cd.ortho_scale = 1.20
    rec['cells'] = made
    rec['wire_method'] = 'BLENDER_WORKBENCH, STUDIO + SINGLE 0.62, show_wireframes, wire 0.12'
    # tri / quad census (decides whether the asset has an edge flow or is a triangle soup)
    n_tri = n_quad = n_ngon = 0
    for o in originals:
        for p in o.data.polygons:
            k = len(p.vertices)
            if k == 3:
                n_tri += 1
            elif k == 4:
                n_quad += 1
            else:
                n_ngon += 1
    tot = max(1, n_tri + n_quad + n_ngon)
    rec['topology'] = {'tri': n_tri, 'quad': n_quad, 'ngon': n_ngon,
                       'quad_ratio': round(n_quad / tot, 4),
                       'verdict': ('三角面汤' if n_quad / tot < 0.2 else
                                   ('四边面为主' if n_quad / tot > 0.7 else '混合'))}
    rec['render_s'] = round(time.time() - t0, 1)
    (OUT / f'stats_{key}.json').write_text(json.dumps(rec, indent=2), encoding='utf-8')
    print('REVIEW_OK ' + json.dumps({'key': key, 'tris': rec['tris'], 'cells': len(made),
                                     'islands': rec['islands'], 'has_tex': rec['has_texture']}))


if __name__ == '__main__':
    main()







