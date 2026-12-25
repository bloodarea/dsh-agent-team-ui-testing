"""K-03 cut + constrained CDT refill prototype with original interior UVs.

Deletes the registered 26px rim-band vertices from SKIN, then fills each cut
boundary loop with mathutils.geometry.delaunay_2d_cdt in the (world Y,Z)
plane. Old band vertices are reused as interior points; their original UVs
are restored. Interior X is solved by a harmonic membrane with boundary X
fixed. Candidate only; no acceptance claimed.
"""
import argparse, json, sys, math
from pathlib import Path
import bpy, bmesh, numpy as np
from mathutils import Vector
from mathutils.geometry import delaunay_2d_cdt

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from r8_04_ab import (PATHS, ORTHO, RES, X_MIN, CENTER, coordinates, world_coords, pixels,
                      path_distance, coordinates)
from r8_04_k03_section_probe import sha
from r8_04_k03_cutfill_build import boundary_loops, local_overlap_count
EXPECTED_SHA='22166252a47dd2684ea036360c2153a7f310d2932c9254400d4862af0770eb51'


def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--blend',required=True); ap.add_argument('--report',required=True); ap.add_argument('--save-blend',required=True)
    args=ap.parse_args(sys.argv[sys.argv.index('--')+1:]); src=Path(args.blend)
    if sha(src)!=EXPECTED_SHA: raise RuntimeError('bad SHA')
    bpy.ops.wm.open_mainfile(filepath=str(src),load_ui=False,use_scripts=False)
    obj=bpy.data.objects['SKIN']; me=obj.data
    before=coordinates(me); world=world_coords(obj,before); xy=pixels(world)
    cand=(world[:,0]>X_MIN)&(xy[:,0]>150)&(xy[:,0]<865)&(xy[:,1]>515)&(xy[:,1]<735)
    mask=cand&(path_distance(xy)<=26.)
    base_ov,base_lt,base_lv=local_overlap_count(obj)
    # capture one original UV per vertex and original world positions
    uvloops=np.empty(len(me.loops)*2,np.float32); me.uv_layers[0].data.foreach_get('uv',uvloops); uvloops=uvloops.reshape(-1,2)
    lvids=np.empty(len(me.loops),np.int32); me.loops.foreach_get('vertex_index',lvids)
    order=np.argsort(lvids,kind='stable'); sid=lvids[order]; first_idx=np.r_[True,sid[1:]!=sid[:-1]]
    uv_first=np.zeros((len(me.vertices),2),np.float32); uv_first[sid[first_idx]]=uvloops[order[first_idx]]
    bm=bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
    target_ids=np.flatnonzero(mask).astype(np.int32)
    targets=[bm.verts[int(i)] for i in target_ids]
    bmesh.ops.delete(bm,geom=targets,context='VERTS')
    loops=boundary_loops(bm,near_only=True)
    uvlay=bm.loops.layers.uv.active
    # boundary constraints + point set
    bverts=[]; bidx={}
    for es in loops:
        for e in es:
            for v in e.verts:
                if v not in bidx:
                    bidx[v]=len(bverts); bverts.append(v)
    bedges=[]
    for es in loops:
        for e in es:
            a,b=e.verts; ia=bidx[a]; ib=bidx[b]
            if (ia,ib)!=(ib,ia): bedges.append((ia,ib))
    n_b=len(bverts)
    # use every original band vertex as a possible interior sample point in
    # world YZ; CDT returns only triangles inside the boundary constraints.
    points2d=[(v.co.y,v.co.z) for v in bverts]
    points2d += [(float(world[i,1]),float(world[i,2])) for i in target_ids]
    r=delaunay_2d_cdt(points2d,bedges,[],1,1e-9,True)
    vo,eo,fo,ov,oe,of=r
    # Map returned vertices. orig index < n_b is boundary; others interior target.
    new_info=[]; unresolved_multi=0; unresolved_new=0; boundary_wins=0
    for i,ols in enumerate(ov):
        if len(ols)==0:
            unresolved_new+=1
            # CDT inserted a new vertex (e.g. intersection) at vo[i] (Y,Z).
            new_info.append(('cdtnew',(float(vo[i][0]),float(vo[i][1]))))
            continue
        if len(ols)>1: unresolved_multi+=1
        boundary_orig=[oi for oi in ols if oi<n_b]
        if boundary_orig:
            new_info.append(('boundary',bverts[boundary_orig[0]]))
            if len(boundary_orig)>=1 and len(ols)>1: boundary_wins+=1
        else:
            new_info.append(('interior',int(target_ids[ols[0]-n_b])))
    # Use only vertices referenced by returned triangles and solve X harmonic.
    tri_out=[tuple(f) for f in fo]
    used=sorted(set(i for f in tri_out for i in f)); remap={i:k for k,i in enumerate(used)}
    n=len(used); tri=np.array([[remap[i] for i in f] for f in tri_out],dtype=np.int32)
    is_b=np.zeros(n,bool); x=np.zeros(n); boundary_uv=np.full((n,2),np.nan,np.float32); interior_uv=np.full((n,2),np.nan,np.float32)
    boundary_x=np.array([bverts[i].co.x for i in range(n_b)])
    cdt_new_uv={}
    for k,vi in enumerate(used):
        typ,objv=new_info[vi]
        if typ=='boundary':
            is_b[k]=True; x[k]=float(objv.co.x); boundary_uv[k]=[0,0]
            # actual UVs are assigned per-face below from adjacent old faces
        elif typ=='interior':
            x[k]=float(world[objv,0]); interior_uv[k]=uv_first[objv]
        elif typ=='cdtnew':
            yz=objv; x[k]=float(np.mean(boundary_x))
            # nearest old original band vertex supplies a plausible local UV
            dd=(world[target_ids,1]-yz[0])**2+(world[target_ids,2]-yz[1])**2
            ni=int(target_ids[int(np.argmin(dd))]); interior_uv[k]=uv_first[ni]
        else: raise RuntimeError('unknown CDT vertex kind')
    # adjacency from triangles
    ee=[]
    for a,b,c in tri:
        ee += [(a,b),(b,c),(c,a)]
    ea=np.array([q[0] for q in ee],np.int32); eb=np.array([q[1] for q in ee],np.int32)
    deg=np.zeros(n); np.add.at(deg,ea,1); np.add.at(deg,eb,1)
    x_init=x.copy()
    for it in range(2000):
        acc=np.zeros(n); np.add.at(acc,ea,x[eb]); np.add.at(acc,eb,x[ea]); xnew=acc/np.maximum(deg,1)
        diff=float(np.max(np.abs(xnew[~is_b]-x[~is_b]))) if (~is_b).any() else 0.
        x[~is_b]=xnew[~is_b]
        if diff<1e-10: break
    # create interior vertices; remember their original per-vertex UV
    out_to_vert={}
    interior_uv_by_vert={}
    for k,vi in enumerate(used):
        typ,objv=new_info[vi]
        if typ=='boundary':
            out_to_vert[k]=objv
        elif typ=='interior':
            nv=bm.verts.new((float(x[k]),float(world[objv,1]),float(world[objv,2])))
            out_to_vert[k]=nv
            interior_uv_by_vert[nv]=uv_first[objv].copy()
        else:  # cdtnew, objv=(Y,Z)
            nv=bm.verts.new((float(x[k]),float(objv[0]),float(objv[1])))
            out_to_vert[k]=nv
            interior_uv_by_vert[nv]=np.array(interior_uv[k],np.float32)
    # create faces
    new_faces=[]; bad_proj=0
    for f in tri:
        try:
            nf=bm.faces.new([out_to_vert[int(i)] for i in f])
            new_faces.append(nf)
        except ValueError:
            bad_proj+=1
    new_set=set(new_faces)
    # Assign per-loop UV: interior uses its original per-vertex UV; boundary
    # uses an adjacent old face's loop UV across a removed boundary edge.
    uv_stats={'interiorLoops':0,'boundaryFromOldFace':0,'boundaryFallbackFirstOriginal':0,'missing':0}
    for f in new_faces:
        for l in f.loops:
            v=l.vert
            if v in interior_uv_by_vert:
                l[uvlay].uv=interior_uv_by_vert[v]; uv_stats['interiorLoops']+=1
            else:
                chosen=None
                for e in v.link_edges:
                    olds=[nf for nf in e.link_faces if nf is not f and nf not in new_set]
                    if not olds: continue
                    for nf in olds:
                        for ol in nf.loops:
                            if ol.vert is v:
                                chosen=ol[uvlay].uv.copy(); break
                        if chosen is not None: break
                    if chosen is not None: break
                if chosen is None:
                    oi=v.index
                    if 0<=oi<len(uv_first): chosen=uv_first[oi]
                if chosen is not None:
                    l[uvlay].uv=chosen; uv_stats['boundaryFromOldFace']+=1
                else: uv_stats['missing']+=1
    # assign material by propagation from old neighbors across new-face graph
    from collections import deque
    assigned={}; todo=[]
    for f in new_faces:
        mats=[nf.material_index for e in f.edges for nf in e.link_faces if nf not in new_set]
        if mats:
            f.material_index=int(max(set(mats),key=mats.count)); assigned[f]=f.material_index
        else: todo.append(f)
    q=deque(assigned)
    while q:
        f=q.popleft()
        for e in f.edges:
            for nf in e.link_faces:
                if nf in new_set and nf not in assigned:
                    nf.material_index=f.material_index; assigned[nf]=f.material_index; q.append(nf)
    unassigned_material=[f for f in new_faces if f not in assigned]
    # consistent orientation relative to old skin
    bmesh.ops.recalc_face_normals(bm,faces=new_faces)
    neg_norm=0; pos_norm=0
    for f in new_faces:
        f.normal_update()
        if f.normal.x < 0: neg_norm+=1
        else: pos_norm+=1
    areas=np.array([f.calc_area() for f in new_faces])
    rem_bnd=sum(1 for e in bm.edges if e.is_boundary and any(abs(v.co.x-.06)<.025 and .35<v.co.z<.44 for v in e.verts))
    n_interior=sum(1 for typ,_ in new_info if typ=='interior')
    bm.verts.index_update(); bm.edges.index_update(); bm.faces.index_update()
    bm.to_mesh(me); bm.free(); me.update(); bpy.context.view_layer.update()
    after_ov,after_lt,after_lv=local_overlap_count(obj)
    report={'phase':'K03 cut + constrained 2D CDT fill + harmonic X + original interior UV; candidate only',
            'sourceSha':sha(src),'removedVertices':len(target_ids),'baselineNearBoundaryEdges':0,
            'loopsAfterDelete':[len(x) for x in loops],'boundaryVertices':n_b,
            'inputInteriorPoints':len(target_ids),'cdtInputPoints':len(points2d),'cdtReturned':{'verts':len(vo),'edges':len(eo),'faces':len(fo)},
            'cdtMultiOriginVertices':unresolved_multi,'cdtNewIntersectionVertices':unresolved_new,'boundaryPriorityMerges':boundary_wins,
            'returnedVerticesUsed':n,'newInteriorVertices':int((~is_b).sum()),'newFaces':len(new_faces),'badProjectedFaces':bad_proj,
            'harmonicIterations':it+1,'harmonicMaxDelta':diff,'interiorXV0':x_init[~is_b].tolist(),
            'uvStats':uv_stats,'unassignedMaterialFaces':len(unassigned_material),'negNormalX':neg_norm,'posNormalX':pos_norm,
            'newFaceAreaQuantilesM2':np.quantile(areas,[0,.01,.05,.5,.95,1]).tolist(),'newNearZeroAreaFaces':int((areas<1e-12).sum()),
            'remainingNearBoundaryEdgesAfterFill':rem_bnd,'beforeLocalOverlapPairs':base_ov,'afterLocalOverlapPairs':after_ov,
            'deltaOverlap':after_ov-base_ov,'beforeLocalTris':base_lt,'afterLocalTris':after_lt,
            'savedBlend':args.save_blend}
    report['finalVertices']=len(me.vertices); report['finalFaces']=len(me.polygons)
    Path(args.report).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    Path(args.save_blend).parent.mkdir(parents=True,exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=args.save_blend,compress=True)
    report['savedBlendSha256']=sha(args.save_blend)
    Path(args.report).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print('CDT_BUILD',json.dumps({k:v for k,v in report.items() if k in ('cdtReturned','returnedVerticesUsed','newInteriorVertices','newFaces','badProjectedFaces','harmonicIterations','harmonicMaxDelta','uvStats','unassignedMaterialFaces','negNormalX','posNormalX','newNearZeroAreaFaces','remainingNearBoundaryEdgesAfterFill','beforeLocalOverlapPairs','afterLocalOverlapPairs','deltaOverlap','savedBlend','savedBlendSha256')},ensure_ascii=False),flush=True)


if __name__=='__main__':
    main()
