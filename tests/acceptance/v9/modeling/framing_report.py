"""Check that the registered main camera keeps all evaluated mesh bounds in frame."""
import json
from math import radians
from pathlib import Path
import sys

import bpy
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view

args = sys.argv[sys.argv.index('--') + 1:]
src, kind, out = Path(args[0]), args[1], Path(args[2])
bpy.ops.wm.open_mainfile(filepath=str(src))
scene = bpy.context.scene
cam = next(o for o in scene.objects if o.type == 'CAMERA')
scene.camera = cam
scene.render.resolution_percentage = 100
if kind == 'scene':
    w, h = 1280, 720
    cam.data.type = 'PERSP'
    cam.data.lens = 42
    loc, target = Vector((10, -12, 8.8)), Vector((0, 0, 1.1))
else:
    w, h = 720, 1080
    cam.data.type = 'ORTHO'
    cam.data.ortho_scale = 1.68 * 1.10
    loc, target = Vector((0, -5, 1.68 * .5)), Vector((0, 0, 1.68 * .5))
scene.render.resolution_x, scene.render.resolution_y = w, h
cam.location = loc
cam.rotation_euler = (target - loc).to_track_quat('-Z', 'Y').to_euler()
bpy.context.view_layer.update()
deps = bpy.context.evaluated_depsgraph_get()
rows = []
for obj in scene.objects:
    if obj.type != 'MESH':
        continue
    ev = obj.evaluated_get(deps)
    pts = []
    for corner in ev.bound_box:
        v = world_to_camera_view(scene, cam, ev.matrix_world @ Vector(corner))
        pts.append((float(v.x), float(v.y), float(v.z)))
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    zs = [p[2] for p in pts]
    if any(z <= 0 for z in zs):
        # Objects behind the camera are explicitly out of frame.
        in_frame = False
    else:
        in_frame = min(xs) >= 0 and max(xs) <= 1 and min(ys) >= 0 and max(ys) <= 1
    rows.append({'name': obj.name, 'minX': min(xs), 'maxX': max(xs),
                 'minY': min(ys), 'maxY': max(ys), 'depthMin': min(zs),
                 'maxAbsNDC': max(max(abs(2*x-1), abs(2*y-1)) for x, y, _ in pts),
                 'inFrame': in_frame})
report = {
    'source': str(src), 'kind': kind, 'resolve': [w, h],
    'camera': {'location': list(loc), 'target': list(target), 'type': cam.data.type,
               'lens': cam.data.lens, 'orthoScale': cam.data.ortho_scale},
    'objects': len(rows),
    'candidateMaxAbsNDC': max(r['maxAbsNDC'] for r in rows) if rows else None,
    'objectsInFrame': sum(r['inFrame'] for r in rows),
    'objectsOutOfFrame': [r for r in rows if not r['inFrame']][:12],
    'ok': all(r['inFrame'] for r in rows) and bool(rows),
    'meshRows': rows,
}
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print('FRAMING_REPORT_OK', kind, report['ok'], report['objects'], report['objectsInFrame'],
      report['candidateMaxAbsNDC'])
