"""R5-01 extension: four-channel texture checks on the Tripo head assets.

Run:
  python -B r5_tripo_texture_channels.py
Needs (produced first):
  <out>/blender/material_nodes.json   (from r5_tripo_material_dump.py)
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))
import texture_content_report as tcr  # noqa: E402

GLB = ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_head_meshopt.glb'
OUT = ROOT / 'tests/acceptance/evidence/v9/r5-materials/tripo-channels'


def write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    summary = {'schema': 'v9_texture_channels_tripo.v1', 'target': str(GLB.relative_to(ROOT))}

    r = tcr.analyze_glb(str(GLB))
    write(OUT / 'glb.report.json', r)
    summary['glb'] = {'verdict': r['verdict'], 'classification': r['classification'],
                      'images': len(r.get('images', []) or [])}

    # material channel: resolve bpy dump to extracted image files
    mn = OUT / 'blender/material_nodes.json'
    if mn.exists():
        doc = json.loads(mn.read_text(encoding='utf-8'))
        resolved = 0
        for mat in doc.get('materials', []):
            for node in mat.get('nodes', []):
                img = node.get('image') or {}
                name = (img.get('name') or '').lower()
                cand = None
                for p in (OUT / 'textures').glob('*'):
                    stem = p.stem.lower()
                    if ('color' in name and 'color' in stem) or ('normal' in name and 'normal' in stem) or ('orm' in name and 'orm' in stem) or (stem and stem in name):
                        cand = p
                        break
                if cand:
                    img['filepath'] = str(cand)
                    node['image'] = img
                    resolved += 1
        (OUT / 'material_nodes.resolved.json').write_text(
            json.dumps(doc, ensure_ascii=False, indent=2), encoding='utf-8')
        try:
            mr = tcr.analyze_material_nodes(str(OUT / 'material_nodes.resolved.json'))
            write(OUT / 'material.report.json', mr)
            summary['material'] = {'verdict': mr['verdict'], 'classification': mr['classification'],
                                   'resolvedNodes': resolved}
        except Exception as exc:  # noqa: BLE001
            summary['material'] = {'verdict': 'unavailable', 'error': str(exc)[:200]}

    # image channel on the biggest extracted texture
    tex = sorted((OUT / 'textures').glob('*'), key=lambda p: p.stat().st_size, reverse=True) if (OUT / 'textures').exists() else []
    if tex:
        ir = tcr.analyze_image_file(str(tex[0]))
        write(OUT / 'image.report.json', ir)
        summary['image'] = {'file': tex[0].name, 'verdict': ir['verdict'], 'classification': ir['classification']}

    (OUT / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()
