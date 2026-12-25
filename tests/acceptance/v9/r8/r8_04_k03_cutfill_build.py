"""K-03 cut-fill experiment v1: cut registered rim bands, close main loops, triangulate.
Candidate only; read-only baseline; records local overlap counts before/after.
UV/material are intentionally NOT final here (diagnostic geometry candidate).
"""
import argparse, json, sys, time
from pathlib import Path
import bpy, bmesh, numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from r8_04_ab import (PATHS, ORTHO, RES, X_MIN, CENTER, coordinates, world_coords, pixels,
                      path_distance, local_geometry, measure, coordinates, field)
from r8_04_k03_section_probe import sha
from r8_04_k03_cut_sweep import dist_to_path, near_edges_by_yz, loops_of
EXPECTED_SHA='22166252a47dd2684ea036360c2153a7f310d2932c9254400d4862af0770eb51'


def boundary_loops(bm, near_only=False):
    def near(e):
        return any(abs(v.co.x-.06)<.025 and .35<v.co.z<.44 for v in e.verts)
    bnd=[e for e in bm.edges if e.is_boundary and (near(e) or not near_only)]
    # group by connected edge components (same loop boundaries)
    adj={}
    for e in bnd:
        for v in e.verts: adj.setdefault(v,[]).append(e)
    seen=set(); out=[]
    for e0 in bnd:
        if e0 in seen: continue
        todo=[e0]; seen.add(e0); es=[]
        while todo:
            e=todo.pop(); es.append(e)
            for v in e.verts:
                for f in adj.get(v,[]):
                    if f not in seen: seen.add(f); todo.append(f)
        out.append(es)
    return out


def local_overlap_count(mesh_obj, coords_arr=None):
    # Build world coords from current mesh, use same local region as prior diagnostics.
    me=mesh_obj.data
    co=np.empty(len(me.vertices)*3,np.float32); me.vertices.foreach_get('co',co); co=co.reshape(-1,3)
    w=co.astype(np.float64) @ np.array(mesh_obj.matrix_world)[:3,:3].T + np.array(mesh_obj.matrix_world)[:3,3]
    xy=np.column_stack(((w[:,1]-CENTER[1])*RES/ORTHO+RES/2,(CENTER[2]-w[:,2])*RES/ORTHO+RES/2))
    lv=(w[:,0]>X_MIN-.005)&(xy[:,0]>130)&(xy[:,0]<890)&(xy[:,1]>500)&(xy[:,1]<760)
    loops=np.empty(len(me.loops),np.int32); me.loops.foreach_get('vertex_index',loops)
    tri=loops.reshape(-1,3)
    fid=np.flatnonzero(lv[tri].any(axis=1)); tt=tri[fid]
    used,inv=np.unique(tt.ravel(),return_inverse=True); lt=inv.reshape(-1,3).astype(np.int32)
    tree=BVHTree.FromPolygons(w[used].tolist(),lt.tolist(),all_triangles=True,epsilon=0.)
    pairs=np.asarray(tree.overlap(tree),dtype=np.int64).reshape(-1,2)
    pairs=pairs[pairs[:,0]<pairs[:,1]]
    shared=(tt[pairs[:,0],:,None]==tt[pairs[:,1],None,:]).any(axis=(1,2))
    pairs=pairs[~shared]
    return len(pairs),len(lt),len(used)


def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--blend',required=True); ap.add_argument('--report',required=True); ap.add_argument('--save-blend',required=True)
    ap.add_argument('--path-index',type=int,default=-1); ap.add_argument('--x-min',type=float,default=0.0); ap.add_argument('--radius',type=float,default=26.)
    args=ap.parse_args(sys.argv[sys.argv.index('--')+1:]); src=Path(args.blend)
    if sha(src)!=EXPECTED_SHA: raise RuntimeError('bad SHA')
    bpy.ops.wm.open_mainfile(filepath=str(src),load_ui=False,use_scripts=False)
    obj=bpy.data.objects['SKIN']; me=obj.data
    before=coordinates(me); w=world_coords(obj,before); xy=pixels(w)
    if args.path_index>=0:
        mask=(dist_to_path(xy,PATHS[args.path_index])<=args.radius)&(w[:,0]>args.x_min)
    else:
        cand=(w[:,0]>X_MIN)&(xy[:,0]>150)&(xy[:,0]<865)&(xy[:,1]>515)&(xy[:,1]<735)
        mask=cand&(path_distance(xy)<=26.)
    # y/z window for boundary loops (matches single-side sweep, no X cutoff)
    if args.path_index>=0:
        pp=PATHS[args.path_index]
        ylo=CENTER[1]+(pp[:,0].min()-30-512)*ORTHO/RES; yhi=CENTER[1]+(pp[:,0].max()+30-512)*ORTHO/RES
        zhi=CENTER[2]-(pp[:,1].min()-30-512)*ORTHO/RES; zlo=CENTER[2]-(pp[:,1].max()+30-512)*ORTHO/RES
    else:
        ylo=-.1; yhi=.1; zlo=.3; zhi=.45
    base_ov,base_lt,base_lv=local_overlap_count(obj)
    bm=bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
    base_near_bnd=len(near_edges_by_yz(bm,ylo,yhi,zlo,zhi))
    # Capture one original UV per vertex before any topology change. After
    # deletion surviving bmesh indices stay original until index_update.
    uvloops=np.empty(len(me.loops)*2,np.float32); me.uv_layers[0].data.foreach_get('uv',uvloops)
    uvloops=uvloops.reshape(-1,2)
    lvids=np.empty(len(me.loops),np.int32); me.loops.foreach_get('vertex_index',lvids)
    order=np.argsort(lvids,kind='stable'); sid=lvids[order]
    first_idx=np.r_[True,sid[1:]!=sid[:-1]]; uv_first=np.zeros((len(me.vertices),2),np.float32)
    uv_first[sid[first_idx]]=uvloops[order[first_idx]]
    target=[bm.verts[int(i)] for i in np.flatnonzero(mask)]
    bmesh.ops.delete(bm,geom=target,context='VERTS')
    loops=loops_of(near_edges_by_yz(bm,ylo,yhi,zlo,zhi))
    # Close every cut boundary loop present in the region. Baseline had zero
    # boundary edges here, so these loops are all new. Retry in case holes_fill
    # only fills a subset per call.
    newn=[]; filled_sizes=[]
    for pass_i in range(4):
        bnd=near_edges_by_yz(bm,ylo,yhi,zlo,zhi)
        if not bnd: break
        fill=bmesh.ops.holes_fill(bm,edges=bnd,sides=0)
        fs=[f for f in fill.get('faces',[]) if f.is_valid]
        filled_sizes.append(len(fs))
        if not fs: break
        newn.extend(fs)
        for f in fs:
            mats=[]
            for e in f.edges:
                for nf in e.link_faces:
                    if nf is not f: mats.append(nf.material_index)
            if mats: f.material_index=int(max(set(mats),key=mats.count))
    # UVs for new faces are taken from the first original UV of each boundary
    # vertex (interpolated across fill triangles). This is a candidate, with
    # seam/stretch checks still required after visual inspection.
    uvlay=bm.loops.layers.uv.active
    uv_assign_bad=0; uv_from_adjacent=0; uv_fallback=0
    for f in newn:
        for loop in f.loops:
            chosen=None
            # use the UV of the old face across this boundary edge, so the
            # fill starts in the same atlas island as the adjacent skin.
            for e in (loop.edge, loop.link_loop_prev.edge):
                for nf in e.link_faces:
                    if nf is f: continue
                    for ol in nf.loops:
                        if ol.vert is loop.vert:
                            chosen=ol[uvlay].uv.copy(); break
                    if chosen is not None: break
                if chosen is not None: break
            if chosen is not None:
                loop[uvlay].uv=chosen; uv_from_adjacent+=1
            else:
                oi=loop.vert.index
                if 0<=oi<len(uv_first): loop[uvlay].uv=uv_first[oi]; uv_fallback+=1
                else: uv_assign_bad+=1
    # triangulate new n-gons plus any other n-gon created
    ngons=list(newn)
    res=bmesh.ops.triangulate(bm,faces=ngons,quad_method='BEAUTY',ngon_method='BEAUTY')
    for f in res.get('faces',[]):
        pass
    # facial n-gons should now be triangles; compute quality on new faces via
    # centroid bounding box and areas
    near_faces=[]
    for f in bm.faces:
        c=f.calc_center_median()
        if c.x>.045 and -.035<c.y<.04 and .376<c.z<.405:
            near_faces.append(f)
    areas=np.array([f.calc_area() for f in near_faces])
    remaining_bnd=len(near_edges_by_yz(bm,ylo,yhi,zlo,zhi))
    final_face_sizes={}
    for f in bm.faces:
        k=str(len(f.verts)); final_face_sizes[k]=final_face_sizes.get(k,0)+1
    # walls/folds not checked yet; coarse angle/vs adjacent for report only
    bm.verts.index_update(); bm.edges.index_update(); bm.faces.index_update()
    bm.to_mesh(me); bm.free(); me.update(); bpy.context.view_layer.update()
    after_ov,after_lt,after_lv=local_overlap_count(obj)
    report={'phase':'K03 cut-fill candidate v2 with boundary-vertex UV/material assignment; still unaccepted',
            'sourceSha':sha(src),'removedVertices':int(mask.sum()),'baselineNearBoundaryEdges':base_near_bnd,
            'pathIndex':args.path_index,'xMin':args.x_min,'radiusPx':args.radius,
            'loopsAfterDelete':[len(x) for x in loops],
            'filledLoopPasses':filled_sizes,'fillReturnedFaces':len(newn),
            'uvAssignmentOutsideOriginal':uv_assign_bad,
            'uvFromBoundaryAdjacentFace':uv_from_adjacent,'uvFallbackFirstOriginal':uv_fallback,
            'remainingNearBoundaryEdgesAfterFill':remaining_bnd,'finalFaceSizes':final_face_sizes,
            'triangulateReturnedFaces':len(res.get('faces',[])),
            'beforeLocalOverlapPairs':base_ov,'afterLocalOverlapPairs':after_ov,'deltaOverlap':after_ov-base_ov,
            'beforeLocalTris':base_lt,'afterLocalTris':after_lt,
            'nearFacesAreaQuantiles':np.quantile(areas,[0,.01,.05,.5,.95,1]).tolist() if len(areas) else None,
            'savedBlend':args.save_blend}
    # final stats from mesh
    report['finalVertices']=len(me.vertices); report['finalFaces']=len(me.polygons)
    # New UVs are boundary-vertex interpolated, not original per-corner UVs.
    Path(args.report).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    Path(args.save_blend).parent.mkdir(parents=True,exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=args.save_blend,compress=True)
    report['savedBlendSha256']=sha(args.save_blend)
    Path(args.report).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print('CUTFILL_BUILD',json.dumps(report,ensure_ascii=False),flush=True)


if __name__=='__main__': main()
