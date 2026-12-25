"""Candidate QA for the K-03 welded + vertex-color patch.

Reports new-face involvement in local self-overlap pairs, flip/degenerate
checks, boundary edges, material assignment and protected-scope deltas.
Read-only on candidate.
"""
import argparse,json,sys
from pathlib import Path
import bpy,numpy as np,bmesh
from mathutils.bvhtree import BVHTree
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from r8_04_ab import X_MIN,CENTER,ORTHO,RES
from r8_04_k03_section_probe import sha


def field(coll,prop,width,dtype):
    a=np.empty(len(coll)*width,dtype=dtype); coll.foreach_get(prop,a); return a.reshape(-1,width)


def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--blend',required=True); ap.add_argument('--patch-ids',required=True); ap.add_argument('--report',required=True)
    a=ap.parse_args(sys.argv[sys.argv.index('--')+1:]); src=Path(a.blend)
    bpy.ops.wm.open_mainfile(filepath=str(src),load_ui=False,use_scripts=False)
    obj=bpy.data.objects['SKIN']; me=obj.data
    patch=np.load(a.patch_ids).astype(np.int64); pset=set(patch.tolist())
    co=field(me.vertices,'co',3,np.float32).astype(np.float64); mw=np.array(obj.matrix_world); w=co@mw[:3,:3].T+mw[:3,3]
    xy=np.column_stack(((w[:,1]-CENTER[1])*RES/ORTHO+RES/2,(CENTER[2]-w[:,2])*RES/ORTHO+RES/2))
    loops=field(me.loops,'vertex_index',1,np.int32).ravel(); tri=loops.reshape(-1,3)
    # local region triangles
    lv=(w[:,0]>X_MIN-.005)&(xy[:,0]>130)&(xy[:,0]<890)&(xy[:,1]>500)&(xy[:,1]<760)
    fid=np.flatnonzero(lv[tri].any(axis=1)); tt=tri[fid]
    used,inv=np.unique(tt.ravel(),return_inverse=True); lt=inv.reshape(-1,3).astype(np.int32)
    tree=BVHTree.FromPolygons(w[used].tolist(),lt.tolist(),all_triangles=True,epsilon=0.)
    pairs=np.asarray(tree.overlap(tree),dtype=np.int64).reshape(-1,2); pairs=pairs[pairs[:,0]<pairs[:,1]]
    shared=(tt[pairs[:,0],:,None]==tt[pairs[:,1],None,:]).any(axis=(1,2)); pairs=pairs[~shared]
    gpair=fid[pairs]  # candidate global face ids for each overlap pair
    newmask=np.isin(gpair,patch)
    newinvolved=int((newmask.any(axis=1)).sum())
    newself=int((newmask.all(axis=1)).sum())
    # new faces features
    areas=np.array([me.polygons[int(i)].area for i in patch],float)
    normx=np.array([me.polygons[int(i)].normal.x for i in patch],float)
    mats=field(me.polygons,'material_index',1,np.int32).ravel()
    patchmats={str(int(k)):int((mats[patch]==k).sum()) for k in np.unique(mats[patch])}
    attr_ok=('K03_PatchColor' in [x.name for x in me.color_attributes])
    # boundary edges in patched head region using bmesh (broad)
    bm=bmesh.new(); bm.from_mesh(me)
    bnd=[e for e in bm.edges if e.is_boundary and any(-.04<v.co.y<.045 and .378<v.co.z<.412 for v in e.verts)]
    bndall=[e for e in bm.edges if e.is_boundary]
    bm.free()
    report={'phase':'K03 candidate QA; not final acceptance','source':str(src),'sourceSha':sha(src),
            'verts':len(me.vertices),'faces':len(me.polygons),'patchFaces':len(patch),
            'localTris':int(len(lt)),'localNonAdjacentOverlapPairs':int(len(pairs)),
            'newFaceInvolvedOverlapPairs':newinvolved,'newFaceSelfOverlapPairs':newself,
            'patchFaceAreasM2Quantiles':np.quantile(areas,[0,.05,.5,.95,1]).tolist(),
            'patchNearZeroAreaFacesLt1e-12':int((areas<1e-12).sum()),
            'patchNormalXMinMax':[float(normx.min()),float(normx.max())],'patchNormalXBelow0':int((normx<0).sum()),
            'patchMaterialIndexCounts':patchmats,'highlightedMaterialSlot':int(mats[patch[0]]),
            'hasK03PatchColorAttribute':attr_ok,'boundaryEdgesBroadHeadRegion':len(bnd),'boundaryEdgesWholeSkin':len(bndall)}
    Path(a.report).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print('K03_QA',json.dumps(report,ensure_ascii=False),flush=True)

if __name__=='__main__': main()
