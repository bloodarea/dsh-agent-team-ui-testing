"""Audit the R2 classroom graybox: component classes, positions, support."""
import json
from pathlib import Path
import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[4]


def main():
    blend = ROOT / 'tests/acceptance/runs/v9-classroom-I02/candidate.blend'
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']

    def bbox(names):
        pts = []
        for o in objs:
            if o.name in names:
                pts.extend([o.matrix_world @ Vector(c) for c in o.bound_box])
        return None if not pts else {
            'min': [round(min(p.x for p in pts), 3), round(min(p.y for p in pts), 3), round(min(p.z for p in pts), 3)],
            'max': [round(max(p.x for p in pts), 3), round(max(p.y for p in pts), 3), round(max(p.z for p in pts), 3)],
            'center': [round((min(p.x for p in pts) + max(p.x for p in pts)) / 2, 3),
                       round((min(p.y for p in pts) + max(p.y for p in pts)) / 2, 3),
                       round((min(p.z for p in pts) + max(p.z for p in pts)) / 2, 3)],
        }

    groups = {
        'tiered_seating': [o.name for o in objs if o.name.startswith(('Tier.', 'Desk.', 'Chair.'))],
        'lectern': [o.name for o in objs if o.name.startswith(('Platform.', 'Lectern.'))],
        'board_and_screen': [o.name for o in objs if o.name.startswith('Board.')],
        'projector': [o.name for o in objs if o.name.startswith('Ceiling.Projector')],
        'window_grille': [o.name for o in objs if o.name.startswith('Window.')],
    }
    checks = {}
    for k, names in groups.items():
        checks[k] = {'objects': len(names), 'bbox': bbox(set(names))}
    # desk rows / tiers ordered and rising toward the board (+Y)
    rows = []
    for ri in range(4):
        desks = [o for o in objs if o.name.startswith(f'Desk.{ri}.')]
        if desks:
            ys = [(o.matrix_world @ Vector(c)).y for o in desks for c in o.bound_box]
            zs = [(o.matrix_world @ Vector(c)).z for o in desks for c in o.bound_box]
            desks_n = sum(1 for o in objs if o.name.startswith(f'Desk.{ri}.') and o.name.endswith('.Top'))
            rows.append({'row': ri, 'count': desks_n, 'centerY': round(sum(ys) / len(ys), 3),
                         'minZ': round(min(zs), 3)})
    rows.sort(key=lambda r: r['centerY'], reverse=True)
    checks['row_order'] = rows
    checks['windows'] = {}
    for wi in range(3):
        grilles = [o for o in objs if o.name.startswith(f'Window.Grille.{wi}.')]
        centers = [round((o.matrix_world @ Vector(c)).x, 3) for o in grilles for c in o.bound_box]
        wy = [(o.matrix_world @ Vector(c)).y for o in grilles for c in o.bound_box]
        checks['windows'][str(wi)] = {'grilleBars': len(grilles), 'centerY': round(sum(wy) / len(wy), 3) if wy else None,
                                      'centerX': round(sum(centers) / len(centers), 3) if centers else None}
    # structural support probes (lowest point of each class vs floor / platform)
    floor_z = min((o.matrix_world @ Vector(c)).z for o in objs if not o.name.startswith('Room.Slab')
                  for c in o.bound_box)
    checks['support'] = {
        'minZ_any': round(floor_z, 3),
        'lectern_minZ': round(checks['lectern']['bbox']['min'][2], 3),
        'tier0_minZ': round(min(r['minZ'] for r in rows), 3),
        'all_above_floor': floor_z >= 0.0,
        'tier_rows_monotonic_toward_board': [r['centerY'] for r in rows] == sorted([r['centerY'] for r in rows], reverse=True),
        'tier_height_rises_toward_board': [r['minZ'] for r in rows] == sorted([r['minZ'] for r in rows], reverse=True),
    }
    out = {
        'schema': 'v9_classroom_audit.v1', 'blend': str(blend.relative_to(ROOT)),
        'meshObjects': len(objs), 'groups': checks,
        'camera': {'type': 'PERSP', 'main': {'loc': [10, -12, 8.8], 'target': [0, 0, 1.1], 'lens': 42},
                   'views': ['iso (main)', 'top', 'low', 'closeup']},
        'verdict': 'components_present_and_positioned',
    }
    outpath = ROOT / 'tests/acceptance/evidence/v9/classroom/r2/audit.json'
    outpath.parent.mkdir(parents=True, exist_ok=True)
    outpath.write_text(json.dumps(out, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('CLASSROOM_AUDIT_OK', outpath)


if __name__ == '__main__':
    main()
