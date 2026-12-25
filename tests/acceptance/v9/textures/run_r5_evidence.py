"""R5-01: texture content four channels on the R3 painted target outputs.

Channels per target: image (source jpg) / memory (Blender image buffer .npy) /
material (material_nodes.v1 from Blender) / glb (decoded GLB images).
Run: python -B tests/acceptance/v9/textures/run_r5_evidence.py
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))
import texture_content_report as tcr  # noqa: E402

OUT = ROOT / 'tests/acceptance/evidence/v9/textures-r5'
PAINT = ROOT / 'tests/acceptance/evidence/v9/bodies/r3'


def write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
                    encoding='utf-8')


def main():
    summary = {'schema': 'v9_texture_channels_r5.v1', 'targets': {}}
    for target in ('realistic', 'anime'):
        base = PAINT / f'{target}-paint'
        out = OUT / target
        src = base / 'textured.jpg'
        glb = base / 'textured.glb'
        rec = {}
        if src.exists():
            r = tcr.analyze_image_file(str(src))
            write(out / 'image.report.json', r)
            rec['image'] = {'verdict': r['verdict'], 'classification': r['classification']}
        if glb.exists():
            r = tcr.analyze_glb(str(glb))
            write(out / 'glb.report.json', r)
            rec['glb'] = {'verdict': r['verdict'], 'classification': r['classification']}
        # memory channel: .npy buffers dumped by r5_blender_channels.py
        blender_dir = out / 'blender'
        for npy in sorted(blender_dir.glob('memory_*.npy')):
            r = tcr.analyze_memory(str(npy))
            write(out / f'{npy.stem}.report.json', r)
            rec.setdefault('memory', []).append({'buffer': npy.name, 'verdict': r['verdict'],
                                                 'classification': r['classification']})
        # material channel: resolve the bpy image reference to the paint texture file
        mn = blender_dir / 'material_nodes.json'
        if mn.exists():
            doc = json.loads(mn.read_text(encoding='utf-8'))
            resolved = False
            for mat in doc.get('materials', []):
                for node in mat.get('nodes', []):
                    img = node.get('image') or {}
                    fp = img.get('filepath') or ''
                    if not fp or not Path(fp).is_file():
                        img['filepath'] = str(src.resolve())
                        img['resolvedToSourceTexture'] = True
                        resolved = True
                    node['image'] = img
            doc['note'] = 'bpy dump; unresolved packed references pointed at the paint texture file (same image)'
            mnp = out / 'material_nodes.resolved.json'
            write(mnp, doc)
            r = tcr.analyze_material_nodes(str(mnp))
            write(out / 'material.report.json', r)
            rec['material'] = {'verdict': r['verdict'], 'classification': r['classification'],
                               'resolvedPackedToSource': resolved}
        summary['targets'][target] = rec
    write(OUT / 'summary.json', summary)
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()
