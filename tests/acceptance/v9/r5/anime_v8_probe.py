"""R5-03 v8 probe: statistics + texture dump for the new tripo anime body asset.

CLI: blender -b --factory-startup --python-exit-code 1 --python anime_v8_probe.py -- [--path ...]
"""
import sys
sys.dont_write_bytecode = True

import argparse
import json
from collections import Counter
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-anime-npr-v8'
DEFAULT = ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_anime_body_meshopt.glb'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--path', default=str(DEFAULT))
    a = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])
    path = Path(a.path)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(path))
    objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']

    rep = {'path': str(path.relative_to(ROOT)), 'objects': len(objs), 'object_names': [o.name for o in objs][:10]}
    pts = []
    tri = quad = ngon = 0
    for o in objs:
        c = Counter(p.loop_total for p in o.data.polygons)
        tri += c.get(3, 0); quad += c.get(4, 0)
        ngon += sum(v for k, v in c.items() if k > 4)
        co = np.empty(len(o.data.vertices) * 3)
        o.data.vertices.foreach_get('co', co)
        co = co.reshape(-1, 3)
        M = np.array(o.matrix_world)
        pts.append(co @ M[:3, :3].T + M[:3, 3])
    P = np.vstack(pts)
    lo, hi = P.min(0), P.max(0)
    rep.update({'verts': int(len(P)), 'tris': int(tri), 'quads': int(quad), 'ngons': int(ngon),
                'bbox_min': [round(float(x), 4) for x in lo], 'bbox_max': [round(float(x), 4) for x in hi],
                'size': [round(float(x), 4) for x in (hi - lo)]})

    # materials / textures
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'tex').mkdir(exist_ok=True)
    mats = []
    for o in objs:
        for m in o.data.materials:
            if not m:
                continue
            info = {'name': m.name, 'use_nodes': m.use_nodes, 'nodes': [], 'images': []}
            if m.use_nodes:
                for n in m.node_tree.nodes:
                    info['nodes'].append(n.type)
                    if n.type == 'TEX_IMAGE' and n.image:
                        img = n.image
                        info['images'].append({'name': img.name, 'size': [int(img.size[0]), int(img.size[1])],
                                               'colorspace': img.colorspace_settings.name,
                                               'channels': int(img.channels)})
                        # dump the base-colour texture (largest image only)
                        if img.size[0] >= 512 and len(info['images']) == 1:
                            cp = OUT / 'tex' / (img.name.replace('.', '_') + '.png')
                            img.filepath_raw = str(cp)
                            img.file_format = 'PNG'
                            try:
                                img.save()
                                info['dumped'] = str(cp.relative_to(ROOT))
                            except Exception as e:  # noqa
                                info['dump_error'] = str(e)
            mats.append(info)
    rep['materials'] = mats
    rep['uv_layers'] = int(max((len(o.data.uv_layers) for o in objs), default=0))
    rep['has_vertex_color'] = bool(any(o.data.color_attributes for o in objs))

    (OUT / 'probe.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding='utf-8')
    print('PROBE_OK ' + json.dumps({k: rep[k] for k in ('objects', 'verts', 'tris', 'size', 'uv_layers')}))


if __name__ == '__main__':
    main()
