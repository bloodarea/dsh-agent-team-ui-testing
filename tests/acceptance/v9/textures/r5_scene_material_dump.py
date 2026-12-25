"""R5-01: dump material_nodes.v1 for the six campus scene candidates (Blender).

Run:
  blender -b --factory-startup --python r5_scene_material_dump.py -- --out DIR
"""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))

import bpy
import texture_content_report as tcr

SCENES = {
    'dorm-interior': 'tests/acceptance/runs/v9-dorm-interior-I01/candidate.blend',
    'dorm-building': 'tests/acceptance/runs/v9-dorm-building-I01/candidate.blend',
    'classroom': 'tests/acceptance/runs/v9-classroom-I02/candidate.blend',
    'canteen': 'tests/acceptance/runs/v9-canteen-I01/candidate.blend',
    'sports-field': 'tests/acceptance/runs/v9-sports-field-I01/candidate.blend',
    'teaching-building': 'tests/acceptance/runs/v9-teaching-building-I01/candidate.blend',
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, required=True)
    opt = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    opt.out.mkdir(parents=True, exist_ok=True)
    summary = {}
    for name, rel in SCENES.items():
        bpy.ops.wm.open_mainfile(filepath=str((ROOT / rel).resolve()))
        doc = tcr.collect_material_nodes_from_bpy()
        (opt.out / f'{name}.material_nodes.json').write_text(
            json.dumps(doc, ensure_ascii=False, indent=2), encoding='utf-8')
        materials = doc.get('materials', [])
        nodes = sum(len(m.get('nodes', [])) for m in materials)
        with_image = sum(1 for m in materials for n in m.get('nodes', [])
                         if (n.get('image') or {}).get('name'))
        summary[name] = {'blend': rel, 'materials': len(materials),
                         'texImageNodes': nodes, 'nodesWithImage': with_image}
        print('SCENE_NODES', name, len(materials), nodes, with_image)
    (opt.out / 'scene-material-nodes-summary.json').write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
