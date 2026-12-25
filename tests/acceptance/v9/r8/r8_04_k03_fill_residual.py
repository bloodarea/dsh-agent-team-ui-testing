"""Try bmesh triangle_fill on the residual boundary loop of cut-fill v3."""
import argparse, json, sys
from pathlib import Path
import bpy, bmesh, numpy as np
from mathutils import Vector
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from r8_04_k03_section_probe import sha

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--blend',required=True); ap.add_argument('--report',required=True); ap.add_argument('--save-blend',required=True)
    a=ap.parse_args(sys.argv[sys.argv.index('--')+1:]); src=Path(a.blend)
    bpy.ops.wm.open_mainfile(filepath=str(src),load_ui=False,use_scripts=False)
    obj=bpy.data.objects['SKIN']; me=obj.data
    bm=bmesh.new(); bm.from_mesh(me)
    def near_edges():
        return [e for e in bm.edges if e.is_boundary and any(-.04<v.co.y<.045 and .378<v.co.z<.412 for v in e.verts)]
    before=len(near_edges()); bnd=near_edges()
    # also against all edges? these are new cut holes only; baseline had 0 in region.
    res=bmesh.ops.triangle_fill(bm,edges=bnd,use_beauty=True,use_dissolve=False,normal=Vector((1,0,0)))
    new=[f for f in res.get('faces',[]) if f.is_valid]
    # color rosy? leave material index 0; for geometry clay it doesn't matter
    rem=len(near_edges())
    new_face_sizes={}
    for f in new:
        k=str(len(f.verts)); new_face_sizes[k]=new_face_sizes.get(k,0)+1
    print('TRI_FILL',json.dumps({'beforeBoundaryEdges':before,'triFillNewFaces':len(new),'afterBoundaryEdges':rem}),flush=True)
    bm.to_mesh(me); bm.free(); me.update()
    report={'phase':'K03 cutfill-v3 residual boundary triangle_fill experiment; geometry only',
            'source':str(src),'sourceSha':sha(src),'beforeBoundaryEdges':before,'triFillNewFaces':len(new),
            'afterBoundaryEdges':rem,'newFaceSizes':new_face_sizes,
            'savedBlend':a.save_blend}
    Path(a.report).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    bpy.ops.wm.save_as_mainfile(filepath=a.save_blend,compress=True)
    report['savedBlendSha256']=sha(a.save_blend)
    Path(a.report).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print('TRI_FILL_SAVED',a.save_blend,report['savedBlendSha256'],flush=True)

if __name__=='__main__': main()
