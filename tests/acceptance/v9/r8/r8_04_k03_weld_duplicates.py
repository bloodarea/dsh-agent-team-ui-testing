"""Weld the two coincident new boundary vertices left after triangle_fill."""
import argparse, json, sys
from pathlib import Path
import bpy, bmesh
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from r8_04_k03_section_probe import sha

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--blend',required=True); ap.add_argument('--report',required=True); ap.add_argument('--save-blend',required=True)
    a=ap.parse_args(sys.argv[sys.argv.index('--')+1:]); src=Path(a.blend)
    bpy.ops.wm.open_mainfile(filepath=str(src),load_ui=False,use_scripts=False)
    obj=bpy.data.objects['SKIN']; me=obj.data; bm=bmesh.new(); bm.from_mesh(me)
    def edges():
        return [e for e in bm.edges if e.is_boundary and any(-.04<v.co.y<.045 and .378<v.co.z<.412 for v in e.verts)]
    before=len(edges()); nv0=len(bm.verts); nf0=len(bm.faces); ne0=len(bm.edges)
    vs=[v for v in bm.verts if -.04<v.co.y<.045 and .378<v.co.z<.412]
    res=bmesh.ops.remove_doubles(bm,verts=vs,dist=1e-7)
    after=len(edges())
    bm.verts.index_update(); bm.edges.index_update(); bm.faces.index_update()
    bm.to_mesh(me); bm.free(); me.update()
    report={'phase':'K03 weld nearly-coincident repair-boundary vertices after triangle_fill',
            'source':str(src),'sourceSha':sha(src),'boundaryEdgesBefore':before,'boundaryEdgesAfter':after,
            'verticesBefore':nv0,'facesBefore':nf0,'edgesBefore':ne0,'verticesAfter':len(me.vertices),'facesAfter':len(me.polygons),'edgesAfter':len(me.edges)}
    Path(a.report).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    bpy.ops.wm.save_as_mainfile(filepath=a.save_blend,compress=True)
    report['savedBlendSha256']=sha(a.save_blend); Path(a.report).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print('WELD',json.dumps(report,ensure_ascii=False),flush=True)

if __name__=='__main__': main()
