"""Count R7 mesh vertices with no effective skin weight (sum of groups ~0)."""
import bpy, json
o=bpy.data.objects['R7AnimeMerged']; me=o.data
zero=low=0; hist=[0,0,0,0]
for v in me.vertices:
    s=sum(ge.weight for ge in v.groups)
    if s<1e-6: zero+=1
    elif s<0.5: low+=1
print('ZERO_WEIGHT_CHECK',json.dumps({'file':bpy.data.filepath,'vertices':len(me.vertices),'zeroWeight':zero,'incompleteBelowHalf':low}),flush=True)
