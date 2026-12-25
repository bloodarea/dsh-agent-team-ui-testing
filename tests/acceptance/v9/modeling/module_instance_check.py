"""Re-open the exported classroom GLB, clone one named component and verify scale/material."""
import json
from pathlib import Path
import sys

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index('--') + 1:]
src, out = Path(args[0]), Path(args[1])
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(src))
obj = next((o for o in bpy.context.scene.objects if o.type == 'MESH' and 'Chair.0.0.Seat' in o.name), None)
if obj is None:
    raise RuntimeError('Chair component missing in exported GLB')
before = {'name': obj.name, 'dimensions': list(obj.dimensions),
          'materials': [m.name for m in obj.data.materials if m]}
clone = obj.copy()
clone.data = obj.data.copy()
clone.name = 'REUSED_CHAIR_INSTANCE'
bpy.context.scene.collection.objects.link(clone)
clone.location.x += 6.0
bpy.context.view_layer.update()
after = {'name': clone.name, 'dimensions': list(clone.dimensions),
         'materials': [m.name for m in clone.data.materials if m],
         'location': list(clone.location),
         'sharedScaleMatches': max(abs(a-b) for a, b in zip(obj.dimensions, clone.dimensions)) < 1e-5,
         'materialMatches': [m.name for m in obj.data.materials if m] == [m.name for m in clone.data.materials if m],
         'movedByM': clone.location.x - obj.location.x}
report = {'source': str(src), 'blender': bpy.app.version_string, 'before': before, 'after': after,
          'ok': after['sharedScaleMatches'] and after['materialMatches'] and abs(after['movedByM'] - 6.0) < 1e-5}
out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print('MODULE_INSTANCE_OK', report['ok'], json.dumps(after))
