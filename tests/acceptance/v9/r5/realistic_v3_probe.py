"""R5-02 v3 probe: tripo realistic body + head — stats, textures dump, ORM channel stats."""
import sys
sys.dont_write_bytecode = True

import json
from collections import Counter
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-realistic-materials-v3'
SRC = {'body': ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_realistic_body_meshopt.glb',
       'head': ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_head_meshopt.glb'}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'tex').mkdir(exist_ok=True)
    rep = {}
    for tag, path in SRC.items():
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(path))
        objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
        o = objs[0]
        me = o.data
        c = Counter(p.loop_total for p in me.polygons)
        co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get('co', co)
        co = co.reshape(-1, 3); M = np.array(o.matrix_world)
        w = co @ M[:3, :3].T + M[:3, 3]
        r = {'objects': len(objs), 'verts': len(me.vertices), 'tris': int(sum(c.values())),
             'uv_layers': len(me.uv_layers), 'materials': len(me.materials),
             'size': [round(float(x), 4) for x in (w.max(0) - w.min(0))],
             'zmin': round(float(w[:, 2].min()), 4), 'zmax': round(float(w[:, 2].max()), 4),
             'zrange': [round(float(w[:, 2].min()), 4), round(float(w[:, 2].max()), 4)],
             'images': []}
        for m in me.materials:
            if not m or not m.use_nodes:
                continue
            for n in m.node_tree.nodes:
                if n.type == 'TEX_IMAGE' and n.image:
                    img = n.image
                    nm = img.name
                    cp = OUT / 'tex' / f'{tag}_{nm}.png'
                    img.filepath_raw = str(cp); img.file_format = 'PNG'
                    img.save()
                    r['images'].append({'name': nm, 'size': [int(img.size[0]), int(img.size[1])],
                                        'colorspace': img.colorspace_settings.name,
                                        'dumped': cp.name})
        rep[tag] = r
        print('PROBE', tag, json.dumps({k: r[k] for k in ('tris', 'uv_layers', 'materials', 'size')}))
        print('  images', [i['name'] for i in r['images']])
    (OUT / 'probe.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
