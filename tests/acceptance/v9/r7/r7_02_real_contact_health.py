"""Check geometric overlap of local retained source faces before/after vertex correction."""
import json,os,sys
from pathlib import Path
import numpy as np
from mathutils.bvhtree import BVHTree

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import r7_02_real_frame as F


def main():
    cache,out=map(Path,sys.argv[sys.argv.index('--')+1:])
    plan=json.loads((HERE/'r7_02_real_motherfit.json').read_text())
    co=np.memmap(cache/'d1058.bin',mode='r',dtype='<f4').reshape(-1,3)
    tri=np.memmap(cache/'d1061.bin',mode='r',dtype='<i4').reshape(-1,3)
    ids,ann=F.selection(plan['source_sha256'])
    roi=np.load(cache/'roi.npz'); vid=np.asarray(plan['source_vertex_ids']); vals=np.asarray(plan['values_mm'])
    faces=roi['ids'][~np.isin(roi['ids'],ids)]
    source_tri=tri[faces]
    affected=np.isin(source_tri,vid).any(1)
    # AABB with a conservative 3-mm margin encloses each moved cluster's whole
    # swept triangle volume. Retain other mother polygons in that volume too.
    xyz=co[source_tri]
    use=np.zeros(len(faces),bool)
    for n in np.unique(vals[:,-1]):
        p=co[vid[vals[:,-1]==n]]; lo=p.min(0)-.003; hi=p.max(0)+.003
        use|=((xyz.max(1)>=lo)&(xyz.min(1)<=hi)).all(1)
    t=source_tri[use]; fs=faces[use]; changed=affected[use]
    used,inv=np.unique(t.ravel(),return_inverse=True); t=inv.reshape(-1,3).astype(np.int32)
    before=co[used].copy(); after=before.copy(); idx=np.searchsorted(used,vid)
    if np.any(idx>=len(used)) or not np.array_equal(used[idx],vid):raise ValueError('missing affected vertices')
    after[idx,0]+=vals[:,0]/1000

    def overlap(points):
        tree=BVHTree.FromPolygons(points.tolist(),t.tolist(),all_triangles=True,epsilon=0.)
        pairs=np.array(tree.overlap(tree),dtype=np.int32).reshape(-1,2)
        pairs=pairs[(pairs[:,0]<pairs[:,1])&(changed[pairs[:,0]]|changed[pairs[:,1]])]
        shared=(t[pairs[:,0],:,None]==t[pairs[:,1],None,:]).any(axis=(1,2))
        pairs=pairs[~shared]
        return set(map(tuple,fs[pairs].tolist()))
    orig,corrected=overlap(before),overlap(after)
    added=sorted(corrected-orig); removed=sorted(orig-corrected)
    report={'source_sha256':plan['source_sha256'],'source_faces_tested':len(fs),'source_faces_changed':int(changed.sum()),
            'method':'local mother triangles, swept AABB+3mm, exact BVHTree triangle overlap with no shared source vertices and at least one changed face',
            'original_pairs':len(orig),'corrected_pairs':len(corrected),'new_pairs':added,'removed_pairs':removed}
    (out/'r7_02_real_mother_overlap.json').write_text(json.dumps(report,indent=1)+'\n',encoding='utf-8')
    print('LOCAL_OVERLAP',len(fs),int(changed.sum()),len(orig),len(corrected),len(added),len(removed),flush=True)
    os._exit(0)

if __name__=='__main__':main()
