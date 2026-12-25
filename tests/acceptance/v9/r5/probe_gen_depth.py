import bpy, bmesh, math
import numpy as np
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=r"F:/SourceCodeLibrary/Projects/dsh-agent-team-ui-testing/tests/acceptance/runs/v9-r5-r2head-gen-v1/generated_head.glb")
o=[x for x in bpy.context.scene.objects if x.type=="MESH"][0]
me=o.data
xyz=np.array([list(o.matrix_world @ v.co) for v in me.vertices])
zt=float(xyz[:,2].max()); zb=float(xyz[:,2].min()); H=zt-zb
print("H",round(H,3),"zt",round(zt,3),"zb",round(zb,3))
# per z-band min y (front-most) in central x band
for i in range(12):
    z0=zb+H*i/12.0; z1=z0+H/12.0
    m=(xyz[:,2]>=z0)&(xyz[:,2]<z1)&(np.abs(xyz[:,0])<0.25)
    if m.any():
        print("band",round(z0,3),round(z1,3),"minY",round(float(xyz[m,1].min()),3),"maxY",round(float(xyz[m,1].max()),3))
