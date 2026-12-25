"""R5-01 Blender side: dump material_nodes.v1 and in-memory image buffers for a painted GLB.

Run:
  blender -b --factory-startup --python r5_blender_channels.py -- --glb FILE --out DIR
"""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))

import bpy
import numpy as np
import texture_content_report as tcr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--glb', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    opt = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = opt.out
    out.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(opt.glb.resolve()))

    doc = tcr.collect_material_nodes_from_bpy()
    (out / 'material_nodes.json').write_text(
        json.dumps(doc, ensure_ascii=False, indent=2), encoding='utf-8')

    info = []
    for img in bpy.data.images:
        w, h = int(img.size[0]), int(img.size[1])
        if w == 0 or h == 0:
            continue
        channels = img.channels if img.channels else 4
        arr = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, channels)
        name = ''.join(c if c.isalnum() or c in '-_' else '_' for c in img.name)
        path = out / f'memory_{name}.npy'
        np.save(path, arr)
        info.append({'image': img.name, 'width': w, 'height': h,
                     'channels': channels, 'file': path.name})
    (out / 'memory_images.json').write_text(
        json.dumps({'images': info}, ensure_ascii=False, indent=2), encoding='utf-8')
    print('R5_CHANNELS_OK', len(doc.get('materials', [])), 'materials,', len(info), 'images')


if __name__ == '__main__':
    main()
