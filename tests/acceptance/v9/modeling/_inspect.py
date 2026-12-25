import bpy
from mathutils import Vector
for f in ['tests/acceptance/runs/v9-realistic-I03/candidate.blend','tests/acceptance/runs/v9-anime-I01/candidate.blend']:
 bpy.ops.wm.open_mainfile(filepath=f)
 b=bpy.data.objects['Body']
 print('FILE',f, 'H',b['kit.height'], 'r',float(b['kit.eye_radius']))
 print('anchor', b['kit.anchors']['eye.L'][:])
 for n in ['EyeWhite.L','Iris.L','Pupil.L','Hair.Cap','Glasses.Rim.L']:
  o=bpy.data.objects.get(n); print(n, tuple(round(x,4) for x in o.location), tuple(round(x,4) for x in o.dimensions))
 print('face front y', min((b.matrix_world@v.co).y for v in b.data.vertices if (b.matrix_world@v.co).z>1.5 if f.find('real')>=0) if f.find('real')>=0 else min((b.matrix_world@v.co).y for v in b.data.vertices if (b.matrix_world@v.co).z>1.3))
