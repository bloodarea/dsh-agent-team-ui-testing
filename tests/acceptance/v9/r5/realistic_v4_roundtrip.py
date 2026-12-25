"""R5-02 v3: GLB export + round-trip material read-back."""
import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/runs/v9-r5-realistic-materials-v4'
rep = {}
for tag in ('body', 'head'):
    bpy.ops.wm.open_mainfile(filepath=str(OUT / f'realistic_v4_{tag}.blend'))
    glb = OUT / f'realistic_v4_{tag}.glb'
    bpy.ops.export_scene.gltf(filepath=str(glb), export_format='GLB')
    before = {'materials': [m.name for m in bpy.data.materials]}
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    o = [x for x in bpy.context.scene.objects if x.type == 'MESH'][0]
    names = [m.name for m in o.data.materials]
    rep[tag] = {'glb_bytes': glb.stat().st_size, 'exported_materials': before['materials'],
                'reimported_material_slots': len(names), 'reimported_material_names': names,
                'faces': len(o.data.polygons)}
    print('ROUNDTRIP', tag, len(names), names[:12])
(OUT / 'glb_roundtrip.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding='utf-8')
print('ROUNDTRIP_OK')

