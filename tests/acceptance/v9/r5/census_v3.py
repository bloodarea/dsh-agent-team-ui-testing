"""R5 asset review v3: topology census only (with assertion), no rendering.

CLI: blender -b --factory-startup --python-exit-code 1 --python census_v3.py
Runs over the 12 review assets and writes census JSON to the v3 run dir.
"""
import sys
sys.dont_write_bytecode = True

import json
from collections import Counter
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-asset-review-v3'

ASSETS = [
    ('tripo-real-head', 'tests/acceptance/evidence/v9/tripo-input/tripo_head_meshopt.glb'),
    ('tripo-real-body', 'tests/acceptance/evidence/v9/tripo-input/tripo_realistic_body_meshopt.glb'),
    ('tripo-anime-head', 'tests/acceptance/evidence/v9/tripo-input/tripo_anime_head_meshopt.glb'),
    ('tripo-anime-body', 'tests/acceptance/evidence/v9/tripo-input/tripo_anime_body_meshopt.glb'),
    ('hunyuan-real-head', 'tests/acceptance/runs/v9-r5-head-gen-v2/realistic/head.glb'),
    ('hunyuan-anime-head', 'tests/acceptance/runs/v9-r5-head-gen-v2/anime/head.glb'),
    ('hunyuan-anime-painted', 'tests/acceptance/runs/v9-r5-anime-npr-v5/textured/textured.glb'),
    ('r3-real-painted', 'tests/acceptance/evidence/v9/bodies/r3/realistic-paint/textured.glb'),
    ('r3-anime-painted', 'tests/acceptance/evidence/v9/bodies/r3/anime-paint/textured.glb'),
    ('r2-head-bust', 'tests/acceptance/evidence/v9/heads/r2/realistic-generate/white.glb'),
    ('proc-real', 'tests/acceptance/runs/v9-realistic-I04/candidate.blend'),
    ('proc-anime', 'tests/acceptance/runs/v9-anime-I02/candidate.blend'),
]


def main():
    out = {}
    for key, rel in ASSETS:
        path = ROOT / rel
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if path.suffix.lower() == '.blend':
            bpy.ops.wm.open_mainfile(filepath=str(path))
        else:
            bpy.ops.import_scene.gltf(filepath=str(path))
        objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
        tri = quad = ngon = 0
        for o in objs:
            counts = Counter(p.loop_total for p in o.data.polygons)
            t, q = counts.get(3, 0), counts.get(4, 0)
            n = sum(v for k, v in counts.items() if k > 4)
            assert t + q + n == len(o.data.polygons), (key, t, q, n, len(o.data.polygons))
            tri += t
            quad += q
            ngon += n
        tot = max(1, tri + quad + ngon)
        verdict = ('三角面汤' if quad / tot < 0.2 else ('四边面为主' if quad / tot > 0.7 else '混合'))
        out[key] = {'tri': tri, 'quad': quad, 'ngon': ngon, 'total': tri + quad + ngon,
                    'quad_ratio': round(quad / tot, 4), 'verdict': verdict,
                    'objects': len(objs)}
        print('CENSUS ' + json.dumps({key: out[key]}, ensure_ascii=False))
    (OUT / 'census.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
    print('CENSUS_OK ' + str(len(out)))


if __name__ == '__main__':
    main()
