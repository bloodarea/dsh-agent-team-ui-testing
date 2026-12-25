"""R5 asset review v2: re-render ONLY the wire head closeup with a body/bust aware head frame.

head frame rule:
  full body  (height / width > 2.5)  -> head = 16 % of height, centred 8 % below the top
  bust/head  (otherwise)             -> head = 60 % of height, centred 30 % below the top

CLI: blender -b --factory-startup --python-exit-code 1 --python review_closeup_v2.py -- --key K --path P
"""
import sys
sys.dont_write_bytecode = True

import argparse
import json
import math
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-asset-review-v2'
CELL_W, CELL_H = 420, 620
FRONT_AZ = {'tripo-real-head': 90.0, 'tripo-real-body': 90.0, 'tripo-anime-head': 90.0,
            'tripo-anime-body': 90.0, 'hunyuan-real-head': 0.0, 'hunyuan-anime-head': 0.0,
            'hunyuan-anime-painted': 0.0, 'r3-real-painted': 0.0, 'r3-anime-painted': 0.0,
            'r2-head-bust': 0.0, 'proc-real': 0.0, 'proc-anime': 0.0}


def wire_mat():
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
    wf = nt.nodes.new('ShaderNodeWireframe')
    wf.use_pixel_size = False
    wf.inputs['Size'].default_value = 0.0015
    mix = nt.nodes.new('ShaderNodeMixShader')
    nt.links.new(wf.outputs['Fac'], mix.inputs['Fac'])
    nt.links.new(clay.outputs['BSDF'], mix.inputs[1])
    nt.links.new(black := dark.outputs['Emission'], mix.inputs[2])
    nt.links.new(mix.outputs['Shader'], out.inputs['Surface'])
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--key', required=True)
    ap.add_argument('--path', required=True)
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])
    key, path = args.key, Path(args.path)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    if path.suffix.lower() == '.blend':
        bpy.ops.wm.open_mainfile(filepath=str(path))
    else:
        bpy.ops.import_scene.gltf(filepath=str(path))
    objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    if not objs:
        print('CLOSEUP_FAIL no mesh ' + key)
        return

    co = np.vstack([np.c_[np.empty(len(o.data.vertices) * 3)] for o in []]) if False else None
    pts = []
    for o in objs:
        c = np.empty(len(o.data.vertices) * 3)
        o.data.vertices.foreach_get('co', c)
        c = c.reshape(-1, 3)
        M = np.array(o.matrix_world)
        pts.append(c @ M[:3, :3].T + M[:3, 3])
    P = np.vstack(pts)
    lo = np.percentile(P, 0.5, axis=0)
    hi = np.percentile(P, 99.5, axis=0)
    h = float(hi[2] - lo[2])
    w = float(hi[0] - lo[0])
    s = 1.0 / max(h, 1e-6)
    ctr = (lo + hi) * 0.5
    from mathutils import Matrix
    S = Matrix.Scale(s, 4)
    T = Matrix.Translation(-Vector(ctr))
    for o in objs:
        o.matrix_world = S @ T @ o.matrix_world
    bpy.context.view_layer.update()

    ratio = h / max(w, 1e-6)
    full_body = ratio > 2.5
    head_h = 0.16 if full_body else 0.60
    head_z = 0.5 - 0.5 * head_h - 0.06
    ortho = head_h * 1.35 if full_body else head_h * 0.95

    # proxy
    proxies = []
    for o in objs:
        d = o.copy()
        d.data = o.data.copy()
        bpy.context.scene.collection.objects.link(d)
        ntri = len(o.data.polygons)
        if ntri > 60000:
            dec = d.modifiers.new('Dec', 'DECIMATE')
            dec.ratio = 60000.0 / ntri
        d.data.materials.clear()
        d.data.materials.append(wire_mat())
        proxies.append(d)
        o.hide_render = True

    sc = bpy.context.scene
    sc.render.engine = 'BLENDER_EEVEE'
    sc.eevee.taa_render_samples = 8
    sc.render.resolution_x = CELL_W
    sc.render.resolution_y = CELL_H
    sc.render.film_transparent = True
    sc.view_settings.view_transform = 'AgX'
    if sc.world is None:
        sc.world = bpy.data.worlds.new('W')
    sc.world.use_nodes = True
    sc.world.node_tree.nodes['Background'].inputs[0].default_value = (0.05, 0.05, 0.055, 1)
    cd = bpy.data.cameras.new('C')
    cam = bpy.data.objects.new('C', cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = 'ORTHO'
    cd.ortho_scale = ortho
    for role, off, en, sz in (('Key', (-1.6, -2.2, 1.6), 260.0, 2.2),
                              ('Fill', (1.8, -1.8, 0.9), 120.0, 2.6),
                              ('Rim', (0.4, 1.6, 1.8), 160.0, 2.0)):
        ld = bpy.data.lights.new(role, 'AREA')
        ld.energy = en
        ld.size = sz
        o = bpy.data.objects.new(role, ld)
        sc.collection.objects.link(o)
        o.location = off
        o.rotation_euler = (Vector((0, 0, 0)) - Vector(off)).to_track_quat('-Z', 'Y').to_euler()
    a = math.radians(FRONT_AZ.get(key, 0.0))
    tgt = Vector((0, 0, head_z))
    cam.location = (4.0 * math.sin(a), -4.0 * math.cos(a), head_z)
    cam.rotation_euler = (tgt - cam.location).to_track_quat('-Z', 'Y').to_euler()
    sc.render.filepath = str(OUT / 'cells' / f'{key}_wire_closeup.png')
    bpy.ops.render.render(write_still=True)
    print('CLOSEUP_OK ' + json.dumps({'key': key, 'full_body': full_body, 'ratio': round(ratio, 3),
                                      'ortho': round(ortho, 3), 'head_z': round(head_z, 3)}))


if __name__ == '__main__':
    main()


