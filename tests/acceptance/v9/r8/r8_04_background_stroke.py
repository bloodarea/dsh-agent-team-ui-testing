"""Actual Blender 5.3 background operator probe on a disposable bump fixture."""
import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Quaternion

out = Path(sys.argv[sys.argv.index('--') + 1])
win = bpy.context.window_manager.windows[0]
area = next(a for a in win.screen.areas if a.type == 'VIEW_3D')
region = next(r for r in area.regions if r.type == 'WINDOW')
rv = area.spaces.active.region_3d
rv.view_rotation = Quaternion((1, 0, 0, 0))
rv.view_location = (0, 0, 0)
rv.view_distance = 5
rv.view_perspective = 'ORTHO'
verts = [(i/10, j/10, 0.25*math.exp(-(i*i+j*j)/30)) for j in range(-20, 21) for i in range(-20, 21)]
faces = [(i, i+1, i+42, i+41) for i in range(41*40) if i % 41 < 40]
mesh = bpy.data.meshes.new('ProbeBump')
mesh.from_pydata(verts, [], faces)
obj = bpy.data.objects.new('ProbeBump', mesh)
bpy.context.scene.collection.objects.link(obj)
for o in bpy.context.selected_objects:
    o.select_set(False)
obj.select_set(True)
bpy.context.view_layer.objects.active = obj
bpy.context.view_layer.update()
before = np.empty((len(mesh.vertices), 3), np.float32)
mesh.vertices.foreach_get('co', before.ravel())
rec = {'background': bpy.app.background, 'version': bpy.app.version_string, 'coordsBeforeSha': hashlib.sha256(before).hexdigest()}
ctx = dict(window=win, screen=win.screen, area=area, region=region, object=obj, active_object=obj)
with bpy.context.temp_override(**ctx):
    bpy.ops.object.mode_set(mode='SCULPT')
    sculpt = bpy.context.tool_settings.sculpt
    brush = sculpt.brush
    brush.sculpt_brush_type = 'SMOOTH'
    brush.size = 90
    brush.strength = 1.0
    sculpt.use_symmetry_x = sculpt.use_symmetry_y = sculpt.use_symmetry_z = False
    stroke = []
    for k in range(200):
        x = region.width/2 + 20*math.sin(k/10)
        y = region.height/2 + 20*math.cos(k/10)
        stroke.append({'name':'r8.probe', 'mouse':(x,y), 'mouse_event':(x,y), 'location':(0.,0.,0.),
                       'size':90., 'pressure':1., 'time':float(k), 'x_tilt':0., 'y_tilt':0., 'is_start':k==0})
    rec.update(poll=bpy.ops.sculpt.brush_stroke.poll(), brushType=brush.sculpt_brush_type,
               brushName=brush.name, stage='before_operator')
    out.write_text(json.dumps(rec, indent=2), encoding='utf-8')
    if rec['poll']:
        try:
            rec['result'] = sorted(bpy.ops.sculpt.brush_stroke(stroke=stroke, override_location=True))
        except Exception as exc:
            rec['error'] = repr(exc)
    bpy.ops.object.mode_set(mode='OBJECT')
after = before.copy()
mesh.vertices.foreach_get('co', after.ravel())
delta = np.linalg.norm(after-before, axis=1)
rec.update(stage='after_operator', changedVertices=int((delta>1e-9).sum()),
           maxDisplacement=float(delta.max()), coordsAfterSha=hashlib.sha256(after).hexdigest())
out.write_text(json.dumps(rec, indent=2), encoding='utf-8')
print(json.dumps(rec), flush=True)
