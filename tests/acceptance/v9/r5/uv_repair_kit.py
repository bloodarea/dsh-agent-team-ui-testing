"""R5 UV repair kit: export original Color texture + UV layout lines for the Tripo assets.

Run:
  blender -b --factory-startup --python uv_repair_kit.py -- --out <dir>

For each Tripo asset (.blend in evidence/v9/tripo-input/) writes:
  <key>_color_<W>.png        original base-color texture (unmodified)
  <key>_uv_layout.png        UV island outline (Blender uv.export_layout, 2048²)
"""
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
import bpy

ROOT = Path(__file__).resolve().parents[4] if len(Path(__file__).resolve().parents) > 4 else Path.cwd()
TRI = ROOT / 'tests/acceptance/evidence/v9/tripo-input'

ASSETS = [
    ('tripo-real-head', TRI / 'tripo_head.blend'),
    ('tripo-real-body', TRI / 'realistic-body' / 'tripo_realistic_body.blend'),
    ('tripo-anime-head', TRI / 'anime-head' / 'tripo_anime_head.blend'),
    ('tripo-anime-body', TRI / 'anime-body' / 'tripo_anime_body.blend'),
]


def safe(name):
    return ''.join(c if c.isalnum() or c in '-_' else '_' for c in name)


def main():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    out = Path(argv[argv.index('--out') + 1]).resolve() if '--out' in argv else (ROOT / 'tests/acceptance/runs/v9-r5-uv-repair-kit')
    out.mkdir(parents=True, exist_ok=True)
    log = {}

    for key, blend in ASSETS:
        if not blend.exists():
            log[key] = {'error': f'missing {blend}'}
            continue
        bpy.ops.wm.open_mainfile(filepath=str(blend))
        rec = {'blend': str(blend.name)}
        # 1) save original images
        imgs = []
        for img in bpy.data.images:
            if not (img.size[0] and img.size[1]):
                continue
            p = out / f'{key}_{safe(img.name)}.png'
            img.filepath_raw = str(p)
            img.file_format = 'PNG'
            try:
                img.save()
                imgs.append({'image': img.name, 'file': p.name, 'size': [int(img.size[0]), int(img.size[1])]})
            except Exception as exc:  # noqa: BLE001
                imgs.append({'image': img.name, 'error': str(exc)[:200]})
        rec['images'] = imgs

        # 2) UV layout export
        meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
        if meshes:
            obj = meshes[0]
            for o in bpy.context.scene.objects:
                o.select_set(False)
            obj.select_set(True)
            bpy.context.view_layer.objects.active = obj
            try:
                bpy.ops.object.mode_set(mode='EDIT')
                bpy.ops.mesh.select_all(action='SELECT')
                layout = out / f'{key}_uv_layout.png'
                bpy.ops.uv.export_layout(filepath=str(layout), export_all=True,
                                         mode='PNG', size=(2048, 2048), opacity=0.35)
                rec['uvLayout'] = layout.name
                bpy.ops.object.mode_set(mode='OBJECT')
            except Exception as exc:  # noqa: BLE001
                rec['uvLayoutError'] = str(exc)[:200]
        log[key] = rec
        print('UV_KIT_OK', key, len(imgs), rec.get('uvLayout'))

    (out / 'uv_repair_kit.json').write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding='utf-8')
    print('UV_KIT_DONE', len(log))


if __name__ == '__main__':
    main()
