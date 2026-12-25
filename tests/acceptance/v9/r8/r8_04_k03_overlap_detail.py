"""Locate the K-03 new faces involved in remaining QA overlaps or flips."""
import argparse,json,sys
from pathlib import Path
import bpy,numpy as np
from mathutils.bvhtree import BVHTree
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from r8_04_ab import X_MIN,CENTER,ORTHO,RES
from r8_04_k03_section_probe import sha

def fld(coll,prop,w,dt):
    a=np.empty(len(coll)*w,dt); coll.foreach_get(prop,a); return a.reshape(-1,w)

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--blend',required=True); ap.add_argument('--patch-ids',required=True); ap.add_argument('--report',required=True)
    a=ap.parse_args(sys.argv[sys.argv.index('--')+1:]); src=Path(a.blend)
    bpy.ops.wm.open_mainfile(filepath=str(src),load_ui=False,use_scripts=False)
    obj=bpy.data.objects['SKIN']; me=obj.data; patch=np.load(a.patch_ids).astype(np.int64)
    co=fld(me.vertices,'co',3,np.float32).astype(np.float64); mw=np.array(obj.matrix_world); w=co@mw[:3,:3].T+mw[:3,3]
    xy=np.column_stack(((w[:,1]-CENTER[1])*RES/ORTHO+RES/2,(CENTER[2]-w[:,2])*RES/ORTHO+RES/2))
    tri=fld(me.loops,'vertex_index',1,np.int32).ravel().reshape(-1,3)
    lv=(w[:,0]>X_MIN-.005)&(xy[:,0]>130)&(xy[:,0]<890)&(xy[:,1]>500)&(xy[:,1]<760)
    fid=np.flatnonzero(lv[tri].any(axis=1)); tt=tri[fid]
    used,inv=np.unique(tt.ravel(),return_inverse=True); lt=inv.reshape(-1,3).astype(np.int32)
    tree=BVHTree.FromPolygons(w[used].tolist(),lt.tolist(),all_triangles=True,epsilon=0.)
    pairs=np.asarray(tree.overlap(tree),dtype=np.int64).reshape(-1,2); pairs=pairs[pairs[:,0]<pairs[:,1]]
    shared=(tt[pairs[:,0],:,None]==tt[pairs[:,1],None,:]).any(axis=(1,2)); pairs=pairs[~shared]
    gp=fid[pairs]; new=np.isin(gp,patch); iv=np.flatnonzero(new.any(axis=1)); g=gp[iv]
    # counts of involvement per new face
    vals,cnt=np.unique(g[new[iv]],return_counts=True); cntmap=dict(zip(vals.tolist(),cnt.tolist()))
    fcs=np.array([np.mean(w[tri[i]],axis=0) for i in patch])
    rows=[]
    for gi in sorted(cntmap):
        j=int(np.flatnonzero(patch==gi)[0]); p=me.polygons[int(gi)]
        rows.append({'face':int(gi),'pairInvolvements':cntmap[gi],'area':float(p.area),
                     'normalX':float(p.normal.x),'center':fcs[j].tolist()})
    # classify self pairs by face pair indices
    self_pairs=g[new[iv].all(axis=1)].tolist() if new[iv].all(axis=1).any() else []
    # face centers of old counterparts for involved pairs
    pairrows=[{'pairIndex':int(iv[k]),'faces':[int(x) for x in g[k]],'bothNew':bool(new[k].all()),'bothOld':False,
               'centers':[np.mean(w[tri[int(g[k,0])]],axis=0).tolist(),np.mean(w[tri[int(g[k,1])]],axis=0).tolist()],
               'areas':[float(me.polygons[int(g[k,0])].area),float(me.polygons[int(g[k,1])].area)]}
              for k in range(len(iv))]
    flips=[int(i) for i in patch if me.polygons[int(i)].normal.x<0]
    flipinfo=[{'face':f,'center':np.mean(w[tri[f]],axis=0).tolist(),'area':float(me.polygons[f].area),
               'normal':list(me.polygons[f].normal)} for f in flips]
    rep={'phase':'K03 remaining overlap/flip detail','source':str(src),'sourceSha':sha(src),
         'newFacesInvolved':len(cntmap),'involvedNewFaceIds':sorted(cntmap),
         'perNewFace':rows,'selfOverlapFacePairs':[[int(x),int(y)] for x,y in self_pairs],
         'newOldOverlapFacePairs':[[int(g[k,0]),int(g[k,1])] for k in range(len(iv)) if not new[k].all()],
         'pairrows':pairrows,'flippedFaceIds':flips,'flippedInfo':flipinfo}
    Path(a.report).write_text(json.dumps(rep,indent=2,ensure_ascii=False),encoding='utf-8')
    print('K03_OVERLAP_DETAIL',json.dumps({'newFacesInvolved':len(cntmap),'selfPairs':len(self_pairs),
          'flips':len(flips),'perNewFace':[{'face':r['face'],'n':r['pairInvolvements'],'area':r['area'],'nx':r['normalX'],'c':[round(q,5) for q in r['center']]} for r in rows]},ensure_ascii=False),flush=True)

if __name__=='__main__': main()
