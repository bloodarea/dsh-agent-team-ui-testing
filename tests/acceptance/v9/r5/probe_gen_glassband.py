import bpy
import numpy as np
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=r"F:/SourceCodeLibrary/Projects/dsh-agent-team-ui-testing/tests/acceptance/runs/v9-r5-r2head-gen-v1/generated_head.glb")
o=[x for x in bpy.context.scene.objects if x.type=="MESH"][0]
me=o.data
xyz=np.array([list(o.matrix_world @ v.co) for v in me.vertices])
nrm=np.array([list(o.matrix_world.to_3x3() @ v.normal) for v in me.vertices])
zt=float(xyz[:,2].max()); zb=float(xyz[:,2].min()); H=zt-zb
# eye band guess: 0.60-0.72 of height from bottom, central x, front facing
for lo,hi in [(0.55,0.62),(0.62,0.68),(0.68,0.74)]:
    m=(xyz[:,2]>zb+lo*H)&(xyz[:,2]<zb+hi*H)&(np.abs(xyz[:,0])<0.18)&(nrm[:,1]<-0.3)
    if m.any():
        ys=np.sort(xyz[m,1])
        print("band",lo,hi,"n",len(ys),"y percentiles",[round(float(np.percentile(ys,p)),3) for p in (2,10,25,50,75,90,98)])
