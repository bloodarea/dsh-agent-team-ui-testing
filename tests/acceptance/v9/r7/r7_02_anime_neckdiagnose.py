"""Diagnose the immutable v5 structural seam with the existing F graph criterion."""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bpy
import numpy as np
import r7_02_lib as L
import r7_02_split as S
import r7_02_verify as V
import r7_02_anime_caps as caps


def main():
    source, out, bridge_count = sys.argv[sys.argv.index('--')+1:]
    out = Path(out)
    partition = json.loads((out/'r7_02_partition.json').read_text(encoding='utf-8'))
    verify = json.loads((out/'r7_02_verify.json').read_text(encoding='utf-8'))
    expected = partition['blend_sha256']
    assert L.fsha(source) == expected
    labels = np.load(out/'r7_02_labels.npz')['labels']
    L.open_blend(source)
    co, tris, uvs, mi = L.mesh_arrays(L.mesh_object()[0])
    n = len(tris)
    assert len(labels) == n
    bridge = np.arange(n-int(bridge_count), n, dtype=np.int32)
    ptr, ids = caps.compact_adjacency(tris, len(co))
    neighbors = np.unique(np.concatenate([ids[ptr[i]:ptr[i+1]] for i in bridge]))
    neighbors = np.setdiff1d(neighbors, bridge)
    del ptr, ids
    keys = {v:k for k,v in S.LABEL.items()}
    def census(fids):
        colors = labels[fids]
        xyz = co[tris[fids]]
        return {'faces':len(fids), 'label_counts':{keys[int(k)]:int((colors==k).sum()) for k in np.unique(colors)},
                'bbox_m':[xyz.min(axis=(0,1)).tolist(),xyz.max(axis=(0,1)).tolist()],
                'materials':{int(k):int((mi[fids]==k).sum()) for k in np.unique(mi[fids])}}
    rec = {'source_sha256':expected, 'bridge_face_ids_inclusive':[int(bridge[0]),int(bridge[-1])],
           'bridge':census(bridge), 'adjacent_retained_source':census(neighbors)}
    print(json.dumps(rec),flush=True)
    del uvs, mi
    chin = partition['landmarks']['chin_z']
    axis = np.array(verify['checks']['F_skin']['criterion_metrics']['neck_axis_xy'])
    sel = labels == S.LABEL['SKIN']
    def test(name, selected):
        t = tris[selected].astype(np.int64)
        rec[name] = V.skin_f_metrics(t, co.astype(np.float64), len(co), chin, axis_xy=axis)
        print(name, json.dumps({k:rec[name][k] for k in ('components','a_b_same_component','connecting_component_sizes','path','pass')}),flush=True)
    test('source_all_faces',np.ones(n,dtype=bool))
    test('source_skin_labels',sel)
    sel[bridge]=True
    test('source_skin_plus_structural_bridge',sel)
    if not rec['source_skin_plus_structural_bridge']['pass']:
        sel[neighbors]=True
        test('source_skin_plus_bridge_and_one_ring',sel)
    with (out/'r7_02_anime_neckdiagnose.json').open('x',encoding='utf-8') as f:
        json.dump(rec,f,indent=2)
    sys.stdout.flush()
    os._exit(0)


if __name__=='__main__':
    main()
