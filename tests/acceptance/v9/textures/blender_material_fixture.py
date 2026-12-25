"""Background Blender fixture: dump a real material node graph.

Run: blender -b --factory-startup --python-exit-code 1 \
       --python blender_material_fixture.py -- --mode good|black --out <new dir>

No render, no GPU workload.  The generated image is saved next to the JSON
so the offline `material` channel decodes the exact bytes the node references.
"""
import sys
sys.dont_write_bytecode = True

import argparse
import json
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests' / 'acceptance' / 'v9' / '_internal_tools'))
from texture_content_report import collect_material_nodes_from_bpy  # noqa: E402


def make_pixels(width, height, mode):
    pixels = [0.0] * (width * height * 4)
    for y in range(height):
        for x in range(width):
            i = (y * width + x) * 4
            if mode == 'good':
                pixels[i] = (x / max(1, width - 1)) * 0.85
                pixels[i + 1] = (y / max(1, height - 1)) * 0.70
                pixels[i + 2] = 0.15 + 0.55 * ((x + y) % 8) / 7.0
                pixels[i + 3] = 1.0
            else:
                value = (1.0 / 255.0) if (x + y) % 23 == 0 else 0.0
                pixels[i] = pixels[i + 1] = pixels[i + 2] = value
                pixels[i + 3] = 1.0
    return pixels


def main():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument('--mode', choices=('good', 'black'), required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)
    if not bpy.app.background or bpy.data.filepath:
        raise RuntimeError('use only --background --factory-startup without a project')
    out = args.out.resolve()
    if out.exists():
        raise RuntimeError(f'output directory already exists: {out}')
    out.mkdir(parents=True)
    width = height = 64
    image = bpy.data.images.new('V9_' + args.mode, width=width, height=height, alpha=True)
    image.pixels[:] = make_pixels(width, height, args.mode)
    png = out / f'material_sample_{args.mode}.png'
    image.filepath_raw = str(png)
    image.file_format = 'PNG'
    image.save()
    material = bpy.data.materials.new('V9_Material_' + args.mode)
    material.use_nodes = True
    tree = material.node_tree
    texture = tree.nodes.new('ShaderNodeTexImage')
    texture.name = 'V9_Texture'
    texture.image = image
    bsdf = next((n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if bsdf is not None:
        tree.links.new(texture.outputs['Color'], bsdf.inputs['Base Color'])
    document = collect_material_nodes_from_bpy()
    document['materials'] = [m for m in document['materials'] if m['name'] == material.name]
    (out / 'material_nodes.json').write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    info = {
        'schema': 'bpy_material_fixture.v1', 'blender': bpy.app.version_string,
        'mode': args.mode, 'material': material.name, 'image': image.name,
        'png': str(png), 'pngBytes': png.stat().st_size,
        'materialsDumped': len(document['materials']),
        'imageTextureNodes': sum(1 for m in document['materials'] for n in m['nodes']
                                 if n.get('type') == 'TEX_IMAGE'),
    }
    (out / 'info.json').write_text(json.dumps(info, ensure_ascii=False, indent=2) + '\n',
                                   encoding='utf-8')
    print('V9_MATERIAL_FIXTURE_OK ' + json.dumps(info, ensure_ascii=False))


if __name__ == '__main__':
    main()
