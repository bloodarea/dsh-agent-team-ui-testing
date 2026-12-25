"""Independent read-only topology export and neck pose measurements on a saved join.

No BMesh duplication or GPU. Run with Blender's Python, -t 3, then the separate
NumPy/SciPy geometric topology verifier against the exported arrays.
"""
import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

# Reproduce the frozen R7 pose definitions without importing the legacy
# executable script (which calls main at module import).
def pose_transform(co, kind, params):
    z=co[:,2]
    if kind=='shrug':
        w=np.clip((params['z_hi']-z)/(params['z_hi']-params['z_lo']),0,1)
        out=co.copy()
        out[:,2]+=params['dz']*w*w*(3-2*w)
    else:
        w=np.clip((z-params['z_lo'])/(params['z_hi']-params['z_lo']),0,1)
        w=w*w*(3-2*w)
        pivot=np.array(params['pivot'])
        rel=co-pivot
        c,s=np.cos(np.deg2rad(params['angle'])),np.sin(np.deg2rad(params['angle']))
        if kind=='nod':
            rotated=np.stack([rel[:,0]*c-rel[:,2]*s,rel[:,1],rel[:,0]*s+rel[:,2]*c],axis=1)
        else:
            if kind=='turn_neg':
                s=-s
            rotated=np.stack([rel[:,0]*c-rel[:,1]*s,rel[:,0]*s+rel[:,1]*c,rel[:,2]],axis=1)
        out=co+(rotated-rel)*w[:,None]
    return out,np.abs(out-co).sum(1)>1e-7

AXIS = np.array([.04918, -.00061])
SEAM = .339


def field(data, name, n=1, dtype=np.int32):
    buf = np.empty(len(data) * n, dtype=dtype)
    data.foreach_get(name, buf)
    return buf.reshape(-1, n) if n > 1 else buf


def exact_section(co, tri, z):
    """Plane/triangle intersections joined by mesh edge IDs, including all shells.

    Each tested plane avoids the exact z coordinate of every vertex. Retain the
    closed contours whose polygon encloses the registered neck axis; report the
    smallest such contour, with true segment/ray intersections at 72 angles.
    """
    zz = co[:, 2]
    while np.any(zz == z):
        z += 1e-9
    above = zz[tri] > z
    cross = tri[(above.any(1)) & (~above.all(1))]
    d = {}
    adj = {}
    for i, j in ((0, 1), (1, 2), (2, 0)):
        a, b = cross[:, i], cross[:, j]
        mask = (zz[a] > z) != (zz[b] > z)
        for k in np.flatnonzero(mask):
            u, v = sorted((int(a[k]), int(b[k])))
            key = (u, v)
            if key not in d:
                p, q = co[u], co[v]
                d[key] = p[:2] + (q[:2] - p[:2]) * ((z - p[2]) / (q[2] - p[2]))
            adj.setdefault(int(k), []).append(key)
    graph = {}
    for ends in adj.values():
        assert len(ends) == 2
        a, b = ends
        graph.setdefault(a, []).append(b)
        graph.setdefault(b, []).append(a)
    bad = sum(len(v) != 2 for v in graph.values())
    seen = set()
    contours = []
    for a in graph:
        if a in seen:
            continue
        seq = [a]
        seen.add(a)
        prev, cur = a, graph[a][0]
        while cur not in seen:
            seq.append(cur)
            seen.add(cur)
            nxt = [v for v in graph[cur] if v != prev]
            if len(nxt) != 1:
                break
            prev, cur = cur, nxt[0]
        if cur != a or len(seq) < 3:
            continue
        p = np.array([d[key] for key in seq]) - AXIS
        q = np.roll(p, -1, axis=0)
        # Winding around the registered axis, with angle unwrapping.
        ang = np.arctan2(p[:, 0]*q[:, 1]-p[:, 1]*q[:, 0], (p*q).sum(1))
        if abs(ang.sum()) < np.pi:
            continue
        area = abs((p[:, 0]*q[:, 1]-p[:,1]*q[:,0]).sum()) * .5
        contours.append((area,p,q))
    if not contours:
        return dict(z=z, badNodes=bad, enclosingContours=0, gaps=72)
    area,p,q = min(contours,key=lambda x:x[0])
    e = q-p
    radii=[]
    for a in np.linspace(0, 2*np.pi, 72, endpoint=False):
        r=np.array([np.cos(a),np.sin(a)])
        den=e[:,0]*r[1]-e[:,1]*r[0]
        ok=np.abs(den)>1e-14
        s=-(p[ok,0]*r[1]-p[ok,1]*r[0])/den[ok]
        rr=(p[ok]+e[ok]*s[:,None])@r
        rr=rr[(s>=-1e-9)&(s<=1+1e-9)&(rr>0)]
        radii.append(float(rr.min()) if len(rr) else None)
    good=[r for r in radii if r is not None]
    return dict(z=z,badNodes=bad,enclosingContours=len(contours),gaps=72-len(good),area=float(area),
                radiusMean=float(np.mean(good)) if good else None,radiusMin=min(good) if good else None,radiusMax=max(good) if good else None)


def local_overlap(co, tri, selected, bridge_start):
    ids=np.flatnonzero(selected)
    t=tri[ids]
    used, remap=np.unique(t,return_inverse=True)
    p=co[used]
    tr=remap.reshape(-1,3)
    tree=BVHTree.FromPolygons(p.tolist(),tr.tolist(),all_triangles=True)
    real=set()
    for a,b in tree.overlap(tree):
        if a<b and not np.isin(tr[a],tr[b]).any():
            real.add((int(ids[a]),int(ids[b])))
    on_bridge=[(a,b) for a,b in real if a>=bridge_start or b>=bridge_start]
    return dict(checkedFaces=len(ids), nonAdjacentPairs=len(real), bridgePairs=len(on_bridge), bridgeSample=on_bridge[:20])


def verify(src, out):
    out.mkdir(exist_ok=False)
    with src.open('rb') as fp:
        sha=hashlib.file_digest(fp,'sha256').hexdigest()
    bpy.ops.wm.open_mainfile(filepath=str(src.resolve()),load_ui=False,use_scripts=False)
    obj,=[o for o in bpy.context.scene.objects if o.type=='MESH']
    m=obj.data
    assert len(m.loops)==len(m.polygons)*3
    co=field(m.vertices,'co',3,np.float32)
    tri=field(m.loops,'vertex_index').reshape(-1,3)
    edges=field(m.edges,'vertices',2)
    edge_ids=field(m.loops,'edge_index').reshape(-1,3)
    incidence=np.bincount(edge_ids.ravel(),minlength=len(edges))
    mat=field(m.polygons,'material_index',dtype=np.int32)
    hair=field(m.attributes['hairtag'].data,'value')
    report=dict(sha256=sha,verts=len(co),faces=len(tri),edges=len(edges),
                indexOpen=int((incidence==1).sum()),indexNonManifold=int((incidence>2).sum()),wireEdges=int((incidence==0).sum()),
                bbox=[co.min(0).tolist(),co.max(0).tolist()],
                matrixWorld=[list(row) for row in obj.matrix_world])
    nforward=np.zeros(len(edges),np.int32)
    for i in range(3):
        j=(i+1)%3
        e=edge_ids[:,i]
        a,b=tri[:,i],tri[:,j]
        assert np.all((edges[e,0]==a)&(edges[e,1]==b)|(edges[e,0]==b)&(edges[e,1]==a))
        np.add.at(nforward,e,a<b)
    # Two incidences with opposite directed winding on each edge.
    report['incorrectWindingEdges']=int((nforward!=1).sum())
    for key,arr in [('co',co),('tri',tri),('edges',edges),('mat',mat),('hair',hair)]:
        np.save(out/(key+'.npy'),arr,allow_pickle=False)
    del edge_ids,incidence,nforward,mat,hair
    print('EXTRACTED',report,flush=True)
    bridge_start=len(tri)-545
    bridge=tri[bridge_start:]
    assert np.all(np.abs(co[bridge,2]-SEAM)<.006)
    bridge_vertices=np.unique(bridge)
    protect=np.isin(tri,bridge_vertices).any(1)
    for _ in range(2):
        protect=np.isin(tri,np.unique(tri[protect])).any(1)
    r=np.linalg.norm(co[:,:2]-AXIS,axis=1)
    neck=(r<.055)&(abs(co[:,2]-SEAM)<.035)
    local=neck[tri].any(1)|protect
    print('LOCAL',int(local.sum()),'protect',int(protect.sum()),flush=True)
    t=tri[local]
    e=np.unique(np.sort(np.vstack([t[:,[0,1]],t[:,[1,2]],t[:,[2,0]]]),axis=1),axis=0)
    orig=np.linalg.norm(co[e[:,0]]-co[e[:,1]],axis=1)
    pivot=[float(AXIS[0]),float(AXIS[1]),.368]
    poses={'rest':None,'turn_left_30':dict(kind='turn_pos',angle=30.,pivot=pivot,z_lo=.30,z_hi=.35137),
           'turn_right_30':dict(kind='turn_neg',angle=30.,pivot=pivot,z_lo=.30,z_hi=.35137),
           'nod_down_20':dict(kind='nod',angle=20.,pivot=pivot,z_lo=.30,z_hi=.35137),
           'shrug_up_2pct':dict(kind='shrug',dz=.02*float(np.ptp(co[:,2])),z_lo=.248,z_hi=.368)}
    report['poses']={}
    report['axis']=AXIS.tolist()
    report['seamZ']=SEAM
    report['bridgeFaces']=len(bridge)
    report['protectedFaces']=int(protect.sum())
    for name,params in poses.items():
        new,moved=(co,np.zeros(len(co),bool)) if params is None else pose_transform(co,params['kind'],params)
        ratios=np.linalg.norm(new[e[:,0]]-new[e[:,1]],axis=1)/np.maximum(orig,1e-15)
        result=dict(parameters=params, stretchP01P99Max=np.percentile(ratios,[1,99,100]).tolist(),flippedFaces=0, protectedFlips=0,nearZeroAreaFaces=0, flippedIds=[])
        for start in range(0,len(tri),100000):
            t=tri[start:start+100000]
            a=co[t]; b=new[t]
            n=np.cross(a[:,1]-a[:,0],a[:,2]-a[:,0]); nn=np.cross(b[:,1]-b[:,0],b[:,2]-b[:,0])
            flip=(n*nn).sum(1)<0
            result['flippedFaces']+=int(flip.sum())
            result['protectedFlips']+=int((flip&protect[start:start+len(t)]).sum())
            result['nearZeroAreaFaces']+=int((np.linalg.norm(nn,axis=1)<2e-14).sum())
            result['flippedIds'].extend((np.flatnonzero(flip)+start).tolist())
        # Each full plane is cut through every face, then the innermost axis-
        # enclosing contour selected. Shift the plane stack with the pose pivot.
        offset=float(np.median(new[bridge_vertices,2]-co[bridge_vertices,2]))
        result['sections']=[exact_section(new,tri,SEAM+offset+d) for d in [-.009,-.005,-.001,.001,.005,.009]]
        result['overlap']=local_overlap(new,tri,local,bridge_start)
        report['poses'][name]=result
        (out/'pose.partial.json').write_text(json.dumps(report,indent=2),encoding='utf8')
        print(name,{k:v for k,v in result.items() if k not in ('sections','flippedIds')},flush=True)
    (out/'pose.json').write_text(json.dumps(report,indent=2),encoding='utf8')


if __name__=='__main__':
    verify(*map(Path,sys.argv[sys.argv.index('--')+1:]))
