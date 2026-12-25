"""Identify the new K-03 patch faces in v9 using baseline boundary-ring coordinates."""
import argparse,json,sys
from pathlib import Path
import bpy,numpy as np
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from r8_04_ab import PATHS,ORTHO,RES,X_MIN,CENTER,pixels,path_distance
from r8_04_k03_section_probe import sha

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--baseline',required=True); ap.add_argument('--candidate',required=True); ap.add_argument('--out',required=True)
    a=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    bpy.ops.wm.open_mainfile(filepath=a.baseline); obj=bpy.data.objects['SKIN']; me=obj.data
    co=np.empty(len(me.vertices)*3,np.float32); me.vertices.foreach_get('co',co); co=co.reshape(-1,3).astype(np.float64)
    mw=np.array(obj.matrix_world); w=co@mw[:3,:3].T+mw[:3,3]
    xy=np.column_stack(((w[:,1]-CENTER[1])*RES/ORTHO+RES/2,(CENTER[2]-w[:,2])*RES/ORTHO+RES/2))
    cand=(w[:,0]>X_MIN)&(xy[:,0]>150)&(xy[:,0]<865)&(xy[:,1]>515)&(xy[:,1]<735)
    mask=cand&(path_distance(xy)<=26.)
    edges=np.empty(len(me.edges)*2,np.int32); me.edges.foreach_get('vertices',edges); edges=edges.reshape(-1,2)
    cross=(mask[edges[:,0]]!=mask[edges[:,1]])
    cross_vertices=np.unique(edges[cross])
    ring=cross_vertices[~mask[cross_vertices]]
    ring_mask=np.zeros(len(w),bool); ring_mask[ring]=True
    # quantize coordinates to 1e-7 metre, make set of 3-int tuples
    q=np.rint(w[ring]*1e7).astype(np.int64)
    qset=set(map(tuple,q.tolist()))
    qall=np.rint(w*1e7).astype(np.int64)
    bloops=np.empty(len(me.loops),np.int32); me.loops.foreach_get('vertex_index',bloops); btri=bloops.reshape(-1,3)
    ballring=np.flatnonzero(ring_mask[btri].all(axis=1))
    baseline_ring_face_keys={tuple(sorted(map(tuple,qall[btri[i]].tolist()))) for i in ballring}
    print('RING',len(ring),flush=True)
    bpy.ops.wm.open_mainfile(filepath=a.candidate)
    me2=bpy.data.objects['SKIN'].data
    loops=np.empty(len(me2.loops),np.int32); me2.loops.foreach_get('vertex_index',loops)
    if len(loops)!=len(me2.polygons)*3: raise RuntimeError('not all tris')
    tri=loops.reshape(-1,3)
    # local vertex indices/coordinates in candidate
    cco=np.empty(len(me2.vertices)*3,np.float32); me2.vertices.foreach_get('co',cco); cco=cco.reshape(-1,3)
    qc=np.rint(cco.astype(np.float64)*1e7).astype(np.int64)
    member=np.array([tuple(x) in qset for x in qc.tolist()],bool)
    allring=member[tri].all(axis=1)
    ids=np.flatnonzero(allring)
    ckeys={int(i):tuple(sorted(map(tuple,qc[tri[i]].tolist()))) for i in ids}
    ids=np.array([i for i in ids if ckeys[int(i)] not in baseline_ring_face_keys],dtype=np.int32)
    report={'baseline':a.baseline,'baselineSha':sha(a.baseline),'candidate':a.candidate,'candidateSha':sha(a.candidate),
            'ringNonMaskVertices':len(ring),'ringCoordSet':len(qset),'baselineFacesAllThreeVerticesInRing':int(len(ballring)),
            'facesAllThreeVerticesInRing':int(allring.sum()),'newFacesByCoordinateSetDifference':int(len(ids)),
            'expectedNewFacesFromSteps':381,'triangles':len(tri),'candidateVerts':len(cco),
            'candidateBoundaryEdgesNear':None}
    np.save(a.out,ids.astype(np.int32))
    Path(a.out).with_suffix('.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print('PATCH_IDENTIFY',json.dumps(report,ensure_ascii=False),flush=True)

if __name__=='__main__': main()
