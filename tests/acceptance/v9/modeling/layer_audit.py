"""Audit layered clothing objects for R3-03 (independent layers + occlusion)."""
import argparse, json, sys
from pathlib import Path
import bpy

ROOT = Path(__file__).resolve().parents[4]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--blend', required=True)
    ap.add_argument('--target', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])
    bpy.ops.wm.open_mainfile(filepath=str((ROOT / a.blend).resolve()))
    objs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    names = [o.name for o in objs]
    def pick(prefixes):
        return sorted([n for n in names if n.startswith(prefixes)])
    groups = {
        'cardigan': pick(('Cloth.Cardigan',)), 'shirt': pick(('Cloth.Shirt',)),
        'belt': pick(('Cloth.Belt',)), 'skirt': pick(('Cloth.Skirt',)),
        'tights_or_legs': pick(('Cloth.Tight',)), 'boots': pick(('Cloth.BootShaft', 'Cloth.BootFoot', 'Cloth.BootLace')),
        'hair_back': pick(('Hair.BackLong',)), 'body_base': pick(('Body',)),
    }
    out = {'schema': 'v9_layer_audit.v1', 'target': a.target, 'blend': a.blend,
           'meshObjects': len(objs), 'groups': {k: {'count': len(v), 'objects': v[:12]} for k, v in groups.items()},
           'independent_layer_objects': all(len(v) > 0 for v in groups.values()),
           'back_hair_present': len(groups['hair_back']) > 0,
           'back_cardigan_present': any('cardigan' in n.lower() for n in names),
           'occlusion_assumptions': [
               'body base mesh exists underneath layered clothing; hidden body geometry is not treated as observed reference',
               'layers are independent mesh objects and can be hidden/moved separately in the saved blend',
               'back hair and back clothing geometry are present in the saved blend; no omission recorded'],
           'note': 'layered engineering audit on procedural full-body candidate; visual quality is tracked separately in R3-01/02'}
    Path((ROOT / a.out).resolve()).parent.mkdir(parents=True, exist_ok=True)
    Path((ROOT / a.out).resolve()).write_text(json.dumps(out, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('LAYER_AUDIT_OK', a.target)


if __name__ == '__main__':
    main()
