"""Compare v3 and restored v5 pose flips, winding and exact duplicate provenance.

Blender invocation: -b -P this_script -- baseline.blend v5/verify out_dir
Reuses the identical frozen transform. Never writes to a blend.
"""
import importlib.util
import json
import sys
from pathlib import Path

import bpy
import numpy as np

spec=importlib.util.spec_from_file_location('join_verify',Path(__file__).with_name('r7_01_anime_join_verify.py'))
ver=importlib.util.module_from_spec(spec)
spec.loader.exec_module(ver)


def main(src,v5,out):
    out.mkdir(exist_ok=False)
    baseline_report=json.loads((v5/'pose.json').read_text())
    bpy.ops.wm.open_mainfile(filepath=str(src.resolve()),load_ui=False,use_scripts=False)
    obj,=[o for o in bpy.context.scene.objects if o.type=='MESH']
    m=obj.data
    co=ver.field(m.vertices,'co',3,np.float32)
    tri=ver.field(m.loops,'vertex_index').reshape(-1,3)
    eid=ver.field(m.loops,'edge_index').reshape(-1,3)
    nforward=np.zeros(len(m.edges),np.int32)
    for i in range(3):
        np.add.at(nforward,eid[:,i],tri[:,i]<tri[:,(i+1)%3])
    print('baseline winding',int((nforward!=1).sum()),flush=True)
    report={'windingEdges':int((nforward!=1).sum()),'poses':{}}
    del eid,nforward
    v5co=np.load(v5/'co.npy',mmap_mode='r'); v5tri=np.load(v5/'tri.npy',mmap_mode='r')
    patch=dict(np.load(v5.parent.parent/'patch.npz'))
    keep=np.ones(len(tri),bool); keep[patch['erase']]=False
    retain=np.flatnonzero(keep)
    for name,params in baseline_report['poses'].items():
        if params['parameters'] is None:
            new,moved=co,np.zeros(len(co),bool)
            vn,vm=v5co,np.zeros(len(v5co),bool)
        else:
            p=params['parameters']; new,moved=ver.pose_transform(co,p['kind'],p)
            vn,vm=ver.pose_transform(v5co,p['kind'],p)
        bflip=[]; bfull=[]
        for start in range(0,len(tri),100000):
            t=tri[start:start+100000]
            a,b=co[t],new[t]
            n=np.cross(a[:,1]-a[:,0],a[:,2]-a[:,0]); nn=np.cross(b[:,1]-b[:,0],b[:,2]-b[:,0]); flip=(n*nn).sum(1)<0
            bflip.extend((np.flatnonzero(flip)+start).tolist())
            bfull.extend((np.flatnonzero(flip&moved[t].all(1))+start).tolist())
        vf=np.asarray(params['flippedIds'],dtype=np.int64)
        retained=vf[vf<len(retain)]; added=vf[vf>=len(retain)]
        oldids=retain[retained]
        legacy=vf[vm[v5tri[vf]].all(1)]
        # Compare coordinates of each retained face; source-index map survives the patch.
        shifted=np.any(v5co[v5tri[retained]]!=co[tri[oldids]],axis=(1,2))
        rows=dict(baselineFlips=len(bflip),baselineLegacyAllMoved=len(bfull),v5Flips=len(vf),v5LegacyAllMoved=len(legacy),
                  retainedAlreadyFlipped=int(np.isin(oldids,bflip).sum()),retainedChangedCoordinates=int(shifted.sum()),addedFlips=len(added),
                  newRetainedFlips=retained[~np.isin(oldids,bflip)].tolist(),newFaceIds=added.tolist(),v5LegacyIds=legacy.tolist(),baselineLegacyIds=bfull)
        report['poses'][name]=rows
        (out/'baseline.partial.json').write_text(json.dumps(report,indent=2),encoding='utf8')
        print(name,rows,flush=True)
    (out/'baseline.json').write_text(json.dumps(report,indent=2),encoding='utf8')


if __name__=='__main__':
    main(*map(Path,sys.argv[sys.argv.index('--')+1:]))
