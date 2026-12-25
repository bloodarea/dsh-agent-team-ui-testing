"""R5-03 outline pass: toon materials (as v1) + inverted-hull outline via Solidify+flipped normals.

Run:
  blender -b --factory-startup --python-exit-code 1 --python anime_outline.py -- \
      --blend tests/acceptance/runs/v9-anime-I02/candidate.blend \
      --out tests/acceptance/runs/v9-r5-anime-stylized-v2
"""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True

import bpy
from mathutils import Vector


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def base_color_of(mat):
    for n in mat.node_tree.nodes:
        if n.type == 'BSDF_PRINCIPLED':
            return list(n.inputs['Base Color'].default_value[:3])
    return [0.8, 0.8, 0.8]


def to_toon(mat, base, shadow_mult=0.42, mid_mult=0.72):
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    diff = nt.nodes.new('ShaderNodeBsdfDiffuse')
    diff.inputs['Color'].default_value = (1, 1, 1, 1)
    s2r = nt.nodes.new('ShaderNodeShaderToRGB')
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    cr = ramp.color_ramp
    cr.interpolation = 'CONSTANT'
    stops = [(0.0, shadow_mult), (0.32, mid_mult), (0.62, 1.0)]
    cr.elements[0].position = stops[0][0]
    cr.elements[0].color = (*[c * stops[0][1] for c in base], 1)
    cr.elements[1].position = stops[2][0]
    cr.elements[1].color = (*[min(1.0, c * stops[2][1]) for c in base], 1)
    mid = cr.elements.new(stops[1][0])
    mid.color = (*[min(1.0, c * stops[1][1]) for c in base], 1)
    em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Strength'].default_value = 1.0
    nt.links.new(diff.outputs['BSDF'], s2r.inputs['Shader'])
    nt.links.new(s2r.outputs['Color'], ramp.inputs['Fac'])
    nt.links.new(ramp.outputs['Color'], em.inputs['Color'])
    nt.links.new(em.outputs['Emission'], out.inputs['Surface'])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--blend', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--thickness', type=float, default=0.003)
    opt = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = opt.out.resolve()
    out.mkdir(parents=True, exist_ok=False)

    bpy.ops.wm.open_mainfile(filepath=str(opt.blend.resolve()))
    scene = bpy.context.scene
    H = 1.52

    for m in bpy.data.materials:
        if m.use_nodes:
            to_toon(m, base_color_of(m))

    outline = bpy.data.materials.new('Outline.Black')
    outline.use_nodes = True
    nt = outline.node_tree
    nt.nodes.clear()
    o = nt.nodes.new('ShaderNodeOutputMaterial')
    em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Color'].default_value = (0, 0, 0, 1)
    em.inputs['Strength'].default_value = 1.0
    nt.links.new(em.outputs['Emission'], o.inputs['Surface'])
    outline.use_backface_culling = True

    meshes = [o for o in scene.objects if o.type == 'MESH']
    n = 0
    for src in meshes:
        dup = src.copy()
        dup.data = src.data.copy()
        dup.name = 'OUTLINE_' + src.name
        scene.collection.objects.link(dup)
        dup.data.materials.clear()
        dup.data.materials.append(outline)
        mod = dup.modifiers.new('outline', 'SOLIDIFY')
        mod.thickness = opt.thickness
        mod.offset = 1.0
        mod.use_flip_normals = True
        mod.use_rim = False
        n += 1

    cam = next(o for o in scene.objects if o.type == 'CAMERA')
    cam.data.type = 'ORTHO'
    center_z = H * .5
    cam.data.ortho_scale = H * 1.10
    views = [('front', (0, -5, center_z), (0, 0, center_z), H * 1.10),
             ('45deg', (5 * .62, -5 * .78, center_z + H * .12), (0, 0, center_z), H * 1.10),
             ('closeup', (0, -5, H - H / 6.3 * .5), (0, 0, H - H / 6.3 * .5), H / 6.3 * 2.5)]
    renders = {}
    for name, loc, at, scale in views:
        cam.location = loc
        look_at(cam, at)
        cam.data.ortho_scale = scale
        fp = out / f'stylized_outline_{name}.png'
        scene.render.filepath = str(fp)
        bpy.ops.render.render(write_still=True)
        renders[name] = fp.name

    rep = {'schema': 'v9_r5_anime_outline.v1', 'blend': str(opt.blend),
           'method': 'inverted hull: duplicate mesh + Solidify(thickness=%.4f, offset=1, flip normals) + black emission + backface culling' % opt.thickness,
           'outlineObjects': n, 'renders': renders}
    (out / 'outline-report.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2),
                                              encoding='utf-8')
    print('ANIME_OUTLINE_OK', n, json.dumps(renders))


if __name__ == '__main__':
    main()
