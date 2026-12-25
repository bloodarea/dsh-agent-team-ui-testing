"""Read-only R6 mechanism repro on a disposable fixture. No R8 defect evidence."""
import json
import sys
from pathlib import Path

import bpy
from mathutils import Quaternion

out = Path(sys.argv[sys.argv.index('--') + 1])
rec = {'background': bpy.app.background, 'version': bpy.app.version_string, 'operators': {}}
win = bpy.context.window_manager.windows[0]
area = next(a for a in win.screen.areas if a.type == 'VIEW_3D')
region = next(r for r in area.regions if r.type == 'WINDOW')
ctx = dict(window=win, area=area, region=region)
obj = bpy.context.object
rec['view'] = {'area': area.type, 'region': region.type, 'width': region.width, 'height': region.height}
rec['brushAssets'] = [str(p.name) for p in (Path(bpy.utils.resource_path('SYSTEM'))/'datafiles/assets/brushes').glob('*.blend')]
for mode, ops in [('SCULPT', [('sculpt', 'brush_stroke')]),
                  ('TEXTURE_PAINT', [('paint', 'image_paint')])]:
    try:
        with bpy.context.temp_override(**ctx):
            bpy.ops.object.mode_set(mode=mode)
            settings = bpy.context.tool_settings.sculpt if mode == 'SCULPT' else bpy.context.tool_settings.image_paint
            brush = settings.brush
            for group, name in ops:
                op = getattr(getattr(bpy.ops, group), name)
                rec['operators'][f'{group}.{name}'] = {'mode': obj.mode, 'poll': op.poll(),
                                                        'brush': brush.name if brush else None}
            bpy.ops.object.mode_set(mode='OBJECT')
    except Exception as exc:
        rec['operators'][mode] = {'error': repr(exc)}
rec['curvesSculpt'] = {'brush_stroke': hasattr(bpy.ops.sculpt_curves, 'brush_stroke') if hasattr(bpy.ops, 'sculpt_curves') else False,
                       'note': 'Curves sculpt is a different object/data type; no mesh-repair equivalence assumed.'}
out.write_text(json.dumps(rec, indent=2), encoding='utf-8')
print(json.dumps(rec), flush=True)
