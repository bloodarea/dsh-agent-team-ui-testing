"""Which connected skin components own the R8-04 K-03 target vertices?

If the raised lower-rim band is a separate mesh island/cap, it could be removed
without smoothing. This read-only diagnostic tests that hypothesis locally; it
does not delete anything.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from r8_04_ab import PATHS, CENTER, ORTHO, RES, X_MIN  # noqa: E402
from r8_04_k03_section_probe import EXPECTED_SHA, pixels, sha  # noqa: E402
# path_distance lives in r8_04_ab
from r8_04_ab import path_distance  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    src = Path(bpy.data.filepath)
    if sha(src) != EXPECTED_SHA:
        raise RuntimeError('Unexpected source SHA')
    obj = bpy.data.objects['SKIN']; me = obj.data
    co = np.empty(len(me.vertices)*3, np.float32); me.vertices.foreach_get('co', co)
    co = co.reshape(-1,3)
    mw = np.array(obj.matrix_world, dtype=np.float64)
    world = co.astype(np.float64) @ mw[:3,:3].T + mw[:3,3]
    loops = np.empty(len(me.loops), np.int32); me.loops.foreach_get('vertex_index', loops)
    tri = loops.reshape(-1,3)
    xy_all = pixels(world)
    local_v = (world[:,0] > X_MIN-.005) & (xy_all[:,0] > 130) & (xy_all[:,0] < 890) & (xy_all[:,1] > 500) & (xy_all[:,1] < 760)
    face_ids = np.flatnonzero(local_v[tri].any(axis=1))
    t = tri[face_ids]
    used, inv = np.unique(t.ravel(), return_inverse=True)
    local_t = inv.reshape(-1,3).astype(np.int32)
    n = len(used)
    parent = np.arange(n, dtype=np.int32)
    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        return a
    # union triangle edges
    for f in local_t:
        for a,b in ((int(f[0]),int(f[1])),(int(f[1]),int(f[2])),(int(f[2]),int(f[0]))):
            ra,rb=find(a),find(b)
            if ra!=rb: parent[rb]=ra
    roots=np.array([find(i) for i in range(n)],dtype=np.int32)
    uniq,comp=np.unique(roots,return_inverse=True)
    # target mask same as R8-04 (global IDs -> local index)
    candidate=(world[:,0]>X_MIN)&(xy_all[:,0]>150)&(xy_all[:,0]<865)&(xy_all[:,1]>515)&(xy_all[:,1]<735)
    mask=np.zeros(len(world),bool); mask[candidate]=path_distance(xy_all[candidate])<=26.0
    local_mask=mask[used]
    rows=[]
    for ci in range(len(uniq)):
        ix=np.flatnonzero(comp==ci); ti=ix[local_mask[ix]]; p=world[used[ix]]
        rows.append({'component':ci,'vertices':int(len(ix)),'targetVertices':int(len(ti)),
                     'boundsMin':p.min(0).tolist(),'boundsMax':p.max(0).tolist()})
    rows.sort(key=lambda r:(-r['targetVertices'],-r['vertices']))
    # The second-largest target component is a closed, fully target-contained
    # small island. Save its global vertex ids for a later removal experiment.
    target_components = [r for r in rows if r['targetVertices'] > 0]
    (Path(args.out).parent / 'target-small-island-ids.npy').write_bytes(b'') if False else None
    if len(target_components) > 1:
        ci = target_components[1]['component']
        np.save(Path(args.out).parent / 'target-component-global-ids.npy',
                used[comp == ci].astype(np.int32))
        rows[rows.index(target_components[1])]['globalIdsFile'] = str(Path(args.out).parent / 'target-component-global-ids.npy')
    # topology boundary in local graph, per the biggest target components
    edge_count={}
    for f in local_t:
        for a,b in ((int(f[0]),int(f[1])),(int(f[1]),int(f[2])),(int(f[2]),int(f[0]))):
            k=(min(a,b),max(a,b)); edge_count[k]=edge_count.get(k,0)+1
    for r in rows[:10]:
        ci=r['component']; ix=set(np.flatnonzero(comp==ci).tolist())
        ec=[v for (a,b),v in edge_count.items() if a in ix and b in ix]
        r['boundaryEdges']=int(sum(1 for v in ec if v==1)); r['nonmanifoldEdges']=int(sum(1 for v in ec if v>2))
    report={'phase':'local connected-component membership diagnostic for K-03 target; read-only',
            'source':str(src),'sourceSha256':sha(src),'skinTriangles':len(tri),
            'localVertices':n,'localFaces':len(local_t),'maskRadiusPx':26,'maskVerticesGlobal':int(mask.sum()),
            'maskVerticesLocal':int(local_mask.sum()),'componentsInLocal':len(uniq),
            'topComponentsByTargetVertices':rows[:20],
            'targetComponentIndex':target_components[1]['component'] if len(target_components)>1 else None}
    Path(args.out).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print('K03_COMPONENTS',json.dumps({'maskVerticesGlobal':int(mask.sum()),'maskVerticesLocal':int(local_mask.sum()),
          'componentsLocal':len(uniq),'top':rows[:8]},ensure_ascii=False),flush=True)


if __name__=='__main__':
    main()
