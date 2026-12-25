"""Audit the six R3 scene candidates against panel inventory labels."""
import json, sys
from pathlib import Path
import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[4]


def main():
    inv = json.loads((ROOT / 'tests/acceptance/evidence/v9/panels/panel-inventory.json').read_text(encoding='utf-8'))
    scenes = {
        'classroom': 'tests/acceptance/runs/v9-classroom-I02/candidate.blend',
        'dorm-interior': 'tests/acceptance/runs/v9-dorm-interior-I01/candidate.blend',
        'dorm-building': 'tests/acceptance/runs/v9-dorm-building-I01/candidate.blend',
        'canteen': 'tests/acceptance/runs/v9-canteen-I01/candidate.blend',
        'sports-field': 'tests/acceptance/runs/v9-sports-field-I01/candidate.blend',
        'teaching-building': 'tests/acceptance/runs/v9-teaching-building-I01/candidate.blend',
    }
    result = {'schema': 'v9_r3_scene_audit.v1', 'date': '2026-12-15', 'scenes': {}}
    for scene, blend in scenes.items():
        bpy.ops.wm.open_mainfile(filepath=str((ROOT / blend).resolve()))
        objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
        names = [o.name for o in objs]
        pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
        minz = min(p.z for p in pts); maxz = max(p.z for p in pts)
        floor = 0.15
        below = 0
        for o in objs:
            zmin = min((o.matrix_world @ Vector(c)).z for c in o.bound_box)
            if zmin < -0.16:
                below += 1
        entries = [e for e in inv['entries'] if e['scene'] == scene]
        items = []
        for e in entries:
            label = e.get('manifestLabel', '')
            hits = [n for n in names if label and label in n]
            items.append({'id': e['id'], 'label': label, 'count': len(hits),
                          'status': '已建' if hits else '缺失'})
        result['scenes'][scene] = {
            'blend': blend, 'meshObjects': len(objs), 'materials': len(set(m.name for o in objs for m in o.data.materials)),
            'minZ': round(minz, 3), 'maxZ': round(maxz, 3), 'objectsBelowFloor': below,
            'panelItems': items,
            'panelCoverage': f'{sum(1 for i in items if i["count"] > 0)}/{len(items)}',
            'supportCheck': 'floor/slab bounds checked; detailed per-object support not separately solved',
        }
    out = ROOT / 'tests/acceptance/evidence/v9/bodies/r3/scene-audit.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('SCENE_AUDIT_OK', out)


if __name__ == '__main__':
    main()
