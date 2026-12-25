"""Prepare source-bound local skin-height constraints and retained hair texels."""
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from scipy.spatial import cKDTree
import r7_02_real_frame as F


def main():
    cache=Path(sys.argv[1]); source=Path(sys.argv[2]); sha=hashlib.file_digest(source.open('rb'),'sha256').hexdigest()
    frame,ann=F.selection(sha)
    co=np.memmap(cache/'d1058.bin',mode='r',dtype='<f4').reshape(-1,3)
    tri=np.memmap(cache/'d1061.bin',mode='r',dtype='<i4').reshape(-1,3)
    roi=np.load(cache/'roi.npz'); q=roi['co'][roi['tri']]; fc=q.mean(1)
    n=np.cross(q[:,1]-q[:,0],q[:,2]-q[:,0]); n/=np.maximum(np.linalg.norm(n,axis=1,keepdims=True),1e-12)
    chosen=np.isin(roi['ids'],frame); rgb=roi['rgb']; skin=(~chosen)&(rgb[:,0]>150)&(rgb[:,1]>100)&(n[:,0]>.35)&(fc[:,0]>45)
    pool=fc[skin]; tree=cKDTree(pool[:,1:]); frame_pool=fc[chosen]; frame_tree=cKDTree(frame_pool[:,1:])

    def fit(p):
        ds,idx=tree.query(p[1:],k=1000,distance_upper_bound=4); good=np.isfinite(ds); ds=ds[good]; s=pool[idx[good]]
        dy,dz=(s[:,1:]-p[1:]).T
        a=np.column_stack((np.ones(len(dy)),dy,dz,dy*dy,dy*dz,dz*dz)); spatial=np.exp(-ds**2/(2*1.6**2)); w=spatial
        for _ in range(3):
            coeff=np.linalg.lstsq(a*w[:,None],s[:,0]*w,rcond=None)[0]; err=s[:,0]-a@coeff
            w=spatial*np.minimum(1,.3/np.maximum(abs(err),1e-6))
        fs=frame_tree.query_ball_point(p[1:],.35); front=float(np.max(frame_pool[fs,0])) if fs else None
        return float(coeff[0]),front,float(np.median(abs(err)))

    caps,_,info=F.caps(co,tri,frame); loops=list(F.cycles(F.census(tri[frame],len(co))))
    result={}; off=0
    for ring,rec in zip(loops,info):
        k=len(ring); t=caps[off:off+rec['triangles']]; off+=len(t); contact=ann['contacts'][str(k)]
        if rec['patch']!='skin':
            candidates=np.asarray(contact['mother_sample_faces']); i=np.searchsorted(roi['ids'],candidates)
            good=(rgb[i,0]>=85)&(rgb[i,1]>=50)
            result[str(k)]={'mother_sample_faces':candidates[good].tolist() if good.any() else candidates.tolist()}
            continue
        q=co[ring].astype(np.float64)*1000
        fits=np.array([fit(p)[:1] for p in q]).ravel(); residual=q[:,0]-fits
        center=co[t].astype(np.float64).mean(1)*1000
        cf=[fit(p) for p in center]
        result[str(k)]={'ring_ids':ring.tolist(),'rim_x_fit_mm':fits.tolist(),
                        'cap_face_ids':t.tolist(),'centroid_x_fit_mm':[p[0] for p in cf],
                        'centroid_frame_front_x_mm':[p[1] for p in cf],
                        'rim_minus_fit_mm_quantiles':np.percentile(residual,[0,5,25,50,75,95,100]).tolist(),
                        'centroid_fit_error_mm_median':float(np.median([p[2] for p in cf]))}
    report={'source_sha256':sha,'selection_sha256':hashlib.file_digest(F.MASK.open('rb'),'sha256').hexdigest(),
            'method':'Robust weighted quadratic x(y,z) fits to retained front-facing skin samples above RGB (150,100), 4 mm radius, 1000 neighbors, 1.6mm Gaussian, 0.3mm residual clip; hold original rim.', 'loops':result}
    path=Path(__file__).with_name('r7_02_real_skinfit.json'); path.write_text(json.dumps(report,separators=(',',':'))+'\n',encoding='utf-8')
    print('FIT_OK',hashlib.file_digest(path.open('rb'),'sha256').hexdigest(),flush=True)

if __name__=='__main__':main()
