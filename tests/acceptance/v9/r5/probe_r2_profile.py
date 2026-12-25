import bpy, numpy as np
from mathutils import Vector
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=r"F:/SourceCodeLibrary/Projects/dsh-agent-team-ui-testing/tests/acceptance/evidence/v9/heads/r2/realistic-generate/white.glb")
o=[x for x in bpy.context.scene.objects if x.type=="MESH"][0]
mw=o.matrix_world
xyz=np.array([list(mw@v.co) for v in o.data.vertices])
z=xyz[:,2]; edges=np.linspace(z.min(), z.max(), 41)
for i in range(40):
    m=(z>=edges[i])&(z<edges[i+1])
    if m.any():
        xs=xyz[m,0]; print(round(edges[i],3), round(float(xs.max()-xs.min()),3), int(m.sum()))
