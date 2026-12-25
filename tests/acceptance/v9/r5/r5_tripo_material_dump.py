"""Dump Tripo head material nodes and extract embedded images (Blender side)."""
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'tests/acceptance/v9/_internal_tools'))

import bpy
import texture_content_report as tcr

OUT = ROOT / 'tests/acceptance/evidence/v9/r5-materials/tripo-channels'
BLEND = ROOT / 'tests/acceptance/evidence/v9/tripo-input/tripo_head.blend'

bpy.ops.wm.open_mainfile(filepath=str(BLEND))
tex_dir = OUT / 'textures'
tex_dir.mkdir(parents=True, exist_ok=True)

saved = []
for img in bpy.data.images:
    if not (img.size[0] and img.size[1]):
        continue
    safe = ''.join(c if c.isalnum() or c in '-_' else '_' for c in img.name)
    p = tex_dir / f'{safe}.png'
    img.filepath_raw = str(p)
    img.file_format = 'PNG'
    try:
        img.save()
        saved.append({'image': img.name, 'file': p.name, 'size': [int(img.size[0]), int(img.size[1])]})
    except Exception as exc:  # noqa: BLE001
        saved.append({'image': img.name, 'error': str(exc)[:120]})

doc = tcr.collect_material_nodes_from_bpy()
(OUT / 'blender').mkdir(parents=True, exist_ok=True)
(OUT / 'blender/material_nodes.json').write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding='utf-8')
(OUT / 'blender/saved_images.json').write_text(json.dumps({'images': saved}, ensure_ascii=False, indent=2), encoding='utf-8')
print('TRIPO_DUMP_OK', len(saved), len(doc.get('materials', [])))
