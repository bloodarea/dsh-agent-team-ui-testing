"""Geometric topology independent of Blender's edge table.

Use SciPy Euclidean pairs at 1 micrometre and transitive welding, plus exact
sorted triangle keys. No coordinate-grid rounding or BMesh memory explosion.
"""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components


def duplicate_count(t):
    a=np.sort(t,axis=1)
    order=np.lexsort((a[:,2],a[:,1],a[:,0]))
    a=a[order]
    same=(a[1:]==a[:-1]).all(1)
    return int(same.sum()),order[1:][same]


def edges_incidence(t,nv):
    # Encode unordered edges as a single uint64, for exact sorting without a
    # 23-million-row Nx2 lexicographic temporary.
    keys=np.empty(3*len(t),np.uint64)
    for i in range(3):
        a=t[:,i]; b=t[:,(i+1)%3]
        keys[i*len(t):(i+1)*len(t)]=np.minimum(a,b).astype(np.uint64)*nv+np.maximum(a,b)
    keys.sort()
    starts=np.r_[0,np.flatnonzero(keys[1:]!=keys[:-1])+1,len(keys)]
    counts=np.diff(starts)
    return {'open':int((counts==1).sum()),'nonManifold':int((counts>2).sum()),'edges':len(counts),
            'incidence':{str(int(k)):int(v) for k,v in zip(*np.unique(counts,return_counts=True))}}


def weld_map(co,tol):
    tree=cKDTree(co)
    pairs=tree.query_pairs(tol,output_type='ndarray')
    del tree
    parent=np.arange(len(co),dtype=np.int32)
    def root(a):
        while parent[a]!=a:
            a=int(parent[a])
        return a
    for a,b in pairs:
        a,b=root(a),root(b)
        if a!=b:
            parent[max(a,b)]=min(a,b)
    while True:
        n=parent[parent]
        if np.array_equal(n,parent):
            break
        parent=n
    return parent,pairs


def main(folder):
    co=np.load(folder/'co.npy',mmap_mode='r'); tri=np.load(folder/'tri.npy',mmap_mode='r'); edges=np.load(folder/'edges.npy',mmap_mode='r')
    hair=np.load(folder/'hair.npy',mmap_mode='r'); mat=np.load(folder/'mat.npy',mmap_mode='r')
    report=json.loads((folder/'pose.partial.json').read_text(encoding='utf8'))
    out={'sha256':report['sha256'],'toleranceM':1e-6,'finiteCoordinates':bool(np.isfinite(co).all())}
    n= len(co)
    d,di=duplicate_count(tri)
    zero=[]; near=[]; minimum=float('inf')
    for start in range(0,len(tri),100000):
        t=tri[start:start+100000]; p=co[t].astype(np.float64)
        a=np.linalg.norm(np.cross(p[:,1]-p[:,0],p[:,2]-p[:,0]),axis=1)*.5
        zero.extend((start+np.flatnonzero(a==0)).tolist())
        near.extend((start+np.flatnonzero(a<1e-14)).tolist())
        minimum=min(minimum,float(a.min()))
    out.update(indexDuplicateFaces=d,indexDuplicateIds=di.tolist(),zeroAreaFaces=len(zero),nearZeroAreaFaces=len(near),minimumAreaM2=minimum,nearZeroIds=near)
    parent,pairs=weld_map(co,1e-6)
    t=parent[tri]
    collapse=(t[:,0]==t[:,1])|(t[:,0]==t[:,2])|(t[:,1]==t[:,2])
    td=t[~collapse]
    dup,dupids=duplicate_count(td)
    out['weld']={'pairs':len(pairs),'mergedVertices':int((parent!=np.arange(n)).sum()),'collapsedFaces':int(collapse.sum()),
                 'collapsedIds':np.flatnonzero(collapse).tolist(),'duplicateTriangles':dup,'duplicateIds':np.flatnonzero(~collapse)[dupids].tolist(),
                 **edges_incidence(td,n)}
    if len(pairs):
        np.save(folder/'weld_pairs.npy',pairs,allow_pickle=False)
    del t,td,parent,pairs
    # Component labels on the actual final indexed mesh, including all caps.
    graph=coo_matrix((np.ones(len(edges),np.bool_),(edges[:,0],edges[:,1])),shape=(n,n)).tocsr()
    count,labels=connected_components(graph,directed=False,return_labels=True)
    del graph
    f=labels[tri[:,0]]
    assert np.all(f==labels[tri[:,1]]) and np.all(f==labels[tri[:,2]])
    total=np.bincount(f,minlength=count)
    tags=np.bincount(f,weights=hair!=0,minlength=count)
    body=np.bincount(f,weights=mat==0,minlength=count)
    out['components']=[dict(id=int(k),faces=int(total[k]),hairTagged=int(tags[k]),bodyFaces=int(body[k])) for k in np.argsort(-total)]
    np.save(folder/'component_labels.npy',labels,allow_pickle=False)
    out['tagSharedVertices']=int(len(np.intersect1d(np.unique(tri[hair!=0]), np.unique(tri[hair==0]))))
    print(json.dumps({k:v for k,v in out.items() if k!='components'},indent=2),flush=True)
    print('component count',count,'largest',out['components'][:12],flush=True)
    with (folder/'geometry.json').open('x',encoding='utf8') as fp:
        json.dump(out,fp,indent=2)


if __name__=='__main__':
    main(Path(sys.argv[1]))
