"""Measure actual candidate 3D triangle intersections in local mother patch."""
import json,os,sys
from pathlib import Path
import numpy as np
from mathutils.bvhtree import BVHTree

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import r7_02_real_frame as F


def main():
    cache=Path(sys.argv[sys.argv.index('--')+1]); d=np.load(cache/'r7_02_real_harmonic_candidates.npz')
    co=np.memmap(cache/'d1058.bin',mode='r',dtype='<f4').reshape(-1,3)
    tr=np.memmap(cache/'d1061.bin',mode='r',dtype='<i4').reshape(-1,3)
    ann=json.loads(F.MASK.read_text()); frame,_=F.selection(ann['source_sha256'])
    roi=np.load(cache/'roi.npz'); vids=d['source_vertex_ids']; cap=d['skin_cap_faces']
    fs=roi['ids'][~np.isin(roi['ids'],frame)]; t=tr[fs]; moved=np.isin(t,vids).any(1)
    xyz=co[t]; p=co[vids]; lo=p.min(0)-.005;hi=p.max(0)+.005
    keep=((xyz.max(1)>=lo)&(xyz.min(1)<=hi)).all(1)
    t=np.concatenate([t[keep],cap]); changed=np.concatenate([moved[keep],np.ones(len(cap),bool)])
    ids=np.concatenate([fs[keep],-1-np.arange(len(cap))]); original_count=len(fs[keep])
    used,inv=np.unique(t.ravel(),return_inverse=True); t=inv.reshape(-1,3).astype(np.int32)
    base=co[used].copy(); ix=np.searchsorted(used,vids)
    if not np.array_equal(used[ix],vids):raise ValueError('candidate vertices missing')

    def overlap(points, nt):
        f=t[:nt]; v=changed[:nt]
        tree=BVHTree.FromPolygons(points.tolist(),f.tolist(),all_triangles=True,epsilon=0.)
        pairs=np.array(tree.overlap(tree),dtype=np.int32).reshape(-1,2)
        pairs=pairs[(pairs[:,0]<pairs[:,1])&(v[pairs[:,0]]|v[pairs[:,1]])]
        shared=(f[pairs[:,0],:,None]==f[pairs[:,1],None,:]).any(axis=(1,2))
        pairs=pairs[~shared]
        return set(map(tuple,ids[pairs].tolist()))
    before=overlap(base,original_count)
    results={}
    for key in d.files:
        if not key.startswith('x'):continue
        pts=base.copy(); pts[ix]=d[key]/1000
        after=overlap(pts,len(t)); added=after-before
        q=pts[t].astype('f8'); a=np.cross(q[:,1]-q[:,0],q[:,2]-q[:,0]); area=np.linalg.norm(a,axis=1)
        # Projected ring crossing, while actual 3D intersection is the decisive measure.
        caps_n=a[-len(cap):,0]/np.maximum(1e-18,area[-len(cap):]); delta=np.linalg.norm(d[key]-d['original_mm'],axis=1)
        results[key]={'new_pairs':len(added),'source_source':sum(a>=0 and b>=0 for a,b in added),
                      'cap_involved':sum(a<0 or b<0 for a,b in added),'all_overlap_pairs':len(after),
                      'zero_area':int((area<1e-18).sum()),'cap_normals_x_quantiles':np.percentile(caps_n,[0,5,25,50,75,95,100]).tolist(),
                      'displacement_median_mm':float(np.median(delta)),'displacement_max_mm':float(np.max(delta)),
                      'pair_ids':sorted(added)}
        print(key,{k:v for k,v in results[key].items() if k!='pair_ids'},flush=True)
    (cache/'r7_02_real_harmonic_health.json').write_text(json.dumps({'source_sha256':ann['source_sha256'],'before':len(before),'face_count':len(t),'candidate_results':results},indent=1)+'\n',encoding='utf-8')
    print('HARMONIC_CHECK_OK',flush=True)
    os._exit(0)

if __name__=='__main__':main()
