"""Weld ONLY the two exact-duplicate K-03 boundary vertices left after triangle_fill."""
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
    target=(0.0205543,0.01983525,0.39042765)
    vs=[v for v in bm.verts if max(abs(v.co[i]-target[i]) for i in range(3))<1.5e-6]
    def near_bnd():
        return sum(1 for e in bm.edges if e.is_boundary and any(-.04<v.co.y<.045 and .378<v.co.z<.412 for v in e.verts))
    before=near_bnd(); nv0=len(bm.verts); nf0=len(bm.faces); ne0=len(bm.edges)
    info={'coTarget':target,'matchingVertices':len(vs),'beforeBoundaryEdges':before,
          'matchingCoords':[[round(float(c),7) for c in v.co] for v in vs],
          'matchingDegrees':[len(v.link_edges) for v in vs]}
    r=bmesh.ops.remove_doubles(bm,verts=vs,dist=2e-7) if vs else {}
    after=near_bnd(); info.update({'afterBoundaryEdges':after,'verticesBefore':nv0,'facesBefore':nf0,'edgesBefore':ne0,
            'verticesAfter':len(bm.verts),'facesAfter':len(bm.faces),'edgesAfter':len(bm.edges)})
    bm.verts.index_update(); bm.edges.index_update(); bm.faces.index_update(); bm.to_mesh(me); bm.free(); me.update()
    info.update({'source':str(src),'sourceSha':sha(src),'savedBlend':a.save_blend})
    Path(a.report).write_text(json.dumps(info,indent=2,ensure_ascii=False),encoding='utf-8')
    bpy.ops.wm.save_as_mainfile(filepath=a.save_blend,compress=True)
    info['savedBlendSha256']=sha(a.save_blend); Path(a.report).write_text(json.dumps(info,indent=2,ensure_ascii=False),encoding='utf-8')
    print('EXACT_WELD',json.dumps(info,ensure_ascii=False),flush=True)

if __name__=='__main__': main()
