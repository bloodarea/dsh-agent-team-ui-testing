"""R5-03: anime stylized (toon ramp) material pass.

Run:
  blender -b --factory-startup --python-exit-code 1 --python anime_stylized.py -- \
      --blend tests/acceptance/runs/v9-anime-I02/candidate.blend \
      --out tests/acceptance/runs/v9-r5-anime-stylized-v1

Converts every material to a 3-band Shader-to-RGB toon ramp (no Principled BSDF
left; skin no longer uses the human skin parameters). Renders front / 45 deg /
closeup. Reference line-art / colour-block comparison is NOT done here.
"""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]

import bpy
from mathutils import Vector


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def base_color_of(mat):
    if mat.use_nodes:
        for n in mat.node_tree.nodes:
            if n.type == 'BSDF_PRINCIPLED':
                return list(n.inputs['Base Color'].default_value[:3]), float(
                    n.inputs['Roughness'].default_value), float(n.inputs['Metallic'].default_value)
    return [0.8, 0.8, 0.8], 0.5, 0.0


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
    return {'baseColorLinear': [round(c, 4) for c in base],
            'toonStops': [list(s) for s in stops], 'interpolation': 'CONSTANT',
            'shader': 'Diffuse->ShaderToRGB->ColorRamp(constant)->Emission'}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--blend', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    opt = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = opt.out.resolve()
    out.mkdir(parents=True, exist_ok=False)

    bpy.ops.wm.open_mainfile(filepath=str(opt.blend.resolve()))
    scene = bpy.context.scene
    H = 1.52

    before = []
    for m in bpy.data.materials:
        if m.use_nodes:
            base, rough, metal = base_color_of(m)
            before.append({'name': m.name, 'baseColor': [round(c, 3) for c in base],
                           'roughness': round(rough, 3), 'metallic': round(metal, 3)})

    params = {}
    for m in bpy.data.materials:
        base, rough, metal = base_color_of(m)
        params[m.name] = to_toon(m, base)
        params[m.name]['sourceRoughness'] = round(rough, 3)
        params[m.name]['sourceMetallic'] = round(metal, 3)

    # after-conversion check: no Principled BSDF remains
    principled_left = []
    for m in bpy.data.materials:
        if m.use_nodes and any(n.type == 'BSDF_PRINCIPLED' for n in m.node_tree.nodes):
            principled_left.append(m.name)

    scene.render.engine = next(e for e in ('BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE') if e in
                               [i.identifier for i in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items])
    scene.render.resolution_x, scene.render.resolution_y = 720, 1080
    scene.render.image_settings.file_format = 'PNG'
    scene.render.film_transparent = True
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
        fp = out / f'stylized_{name}.png'
        scene.render.filepath = str(fp)
        bpy.ops.render.render(write_still=True)
        renders[name] = fp.name

    # category parameter table: eye / hair / cloth / accessory / skin
    def cat(name):
        for key in ('Eyes', 'Hair', 'Cloth', 'Metal', 'Skin', 'Face'):
            if name.startswith(key):
                return key
        return 'other'

    cats = {}
    for name, p in params.items():
        cats.setdefault(cat(name), []).append({
            'name': name, 'baseColorLinear': p['baseColorLinear'],
            'toonStops': p['toonStops']})
    (out / 'stylized-materials.json').write_text(
        json.dumps({'schema': 'v9_r5_anime_stylized_materials.v1', 'source': str(opt.blend),
                    'before': before, 'after': params, 'principledLeft': principled_left,
                    'categories': cats, 'renders': renders}, ensure_ascii=False, indent=2),
        encoding='utf-8')
    print('R5_ANIME_STYLIZED_OK', len(params), 'materials, principled left',
          len(principled_left), 'renders', list(renders))


if __name__ == '__main__':
    main()
