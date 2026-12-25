"""Preserve the join-authored load-bearing collar bridge in the continuous skin base."""
import json
import os

import numpy as np

import r7_02_lib as L
import r7_02_split as S


def apply_structural_bridge(A):
    out = A['out']
    partition_path = os.path.join(out, 'r7_02_partition.json')
    label_path = os.path.join(out, 'r7_02_labels.npz')
    with open(partition_path, encoding='utf-8') as stream:
        record = json.load(stream)
    with open(A['seam_proof'], encoding='utf-8') as stream:
        proof = json.load(stream)
    source_sha = L.fsha(A['blend'])
    patch_sha = L.fsha(A['seam_patch'])
    if source_sha != proof['sha256'] or source_sha != record['blend_sha256'] or patch_sha != proof['patchSha256']:
        raise ValueError('structural bridge provenance mismatch')
    with np.load(A['seam_patch'], allow_pickle=False) as patch:
        stats = json.loads(str(patch['stats']))
        n = int(stats['newBridgeFaces'])
        expected_uvs = patch['uv'][-n:].astype(np.float32).reshape(-1,2)
    if n != int(proof['newBridgeFaces']) or n <= 0 or proof['newBridgeInward'] != 0:
        raise ValueError('invalid join bridge')
    with np.load(label_path, allow_pickle=False) as fields:
        labels = {k:fields[k] for k in fields.files}
    lab, area = labels['labels'], labels['face_area']
    L.open_blend(A['blend'])
    ob = L.mesh_object()[0]
    cow, tris, uvs, mi = L.mesh_arrays(ob)
    nf = len(tris)
    if nf != proof['faces'] or len(lab) != nf or not np.array_equal(uvs[-n*3:],expected_uvs):
        raise ValueError('join bridge UV or source face identity mismatch')
    ids = np.arange(nf-n, nf)
    if not np.isin(lab[ids], [S.LABEL['SKIN'],S.LABEL['CLOTHING']]).all():
        raise ValueError('another semantic part overlaps the joined collar bridge')
    changed = ids[lab[ids] != S.LABEL['SKIN']]
    lab[ids] = S.LABEL['SKIN']
    cen, nrm, _ = L.face_frames(cow,tris)
    rgb, _ = L.face_rgb(ob,uvs,tris,mi)
    rules = record['rules']
    z = cen[:,2]
    chin = rules['chin_z']
    head_h = float(cow[:,2].max()) - chin
    width = float(np.abs(cow[cow[:,2]>chin][:,1]).max())
    sr = rules['skin_ref']
    sr_sel = ((nrm[:,0]>=sr['normal_front_min']) & (z>=chin+sr['z_lo_frac']*head_h)
              & (z<=chin+sr['z_hi_frac']*head_h) & (np.abs(cen[:,1])<=sr['absy_frac']*width))
    if sr_sel.sum()<2000:
        sr_sel=(nrm[:,0]>=.4)&(z>=chin)&(z<=chin+.5*head_h)
    skin_ref=np.median(rgb[sr_sel],axis=0).astype(np.float32)
    hr=rules['hand_ref']
    hd_sel=((np.abs(cen[:,1])>=hr['absy_frac']*float(np.abs(cow[:,1]).max()))
            &(z>=hr['z_lo'])&(z<=hr['z_hi'])&(nrm[:,0]>=hr['normal_front_min']))
    hand_ref=np.median(rgb[hd_sel],axis=0).astype(np.float32) if hd_sel.sum()>=2000 else skin_ref
    total_area=float(area.sum())
    for name in ('SKIN','CLOTHING'):
        sel=lab==S.LABEL[name]
        colors=rgb[sel]
        a=area[sel]
        p=cen[sel]
        ds=np.minimum(np.linalg.norm(colors-skin_ref,axis=1),np.linalg.norm(colors-hand_ref,axis=1))
        record['parts'][name].update(faces=int(sel.sum()),area=round(float(a.sum()),8),
            area_frac=round(float(a.sum()/max(total_area,1e-12)),8),
            bbox_world={'min':[round(float(x),5) for x in p.min(axis=0)],'max':[round(float(x),5) for x in p.max(axis=0)]},
            rgb_med=[round(float(x),4) for x in np.median(colors,axis=0)],dist_med=round(float(np.median(ds)),4))
        record['label_face_counts'][name]=int(sel.sum())
    record['structural_bridge']={'source_sha256':source_sha,'join_patch_sha256':patch_sha,
        'join_proof_sha256':L.fsha(A['seam_proof']),'source_face_ids_inclusive':[int(ids[0]),int(ids[-1])],
        'source_uvs_exact_match':True,'faces_in_bridge':n,'relabeled_clothing_faces':int(len(changed)),
        'label':'SKIN','why':'The collar bridge is the authored geometric seam joining the head and body shell; its white cloth atlas is preserved, and its load-bearing surface belongs to the continuous skin base.'}
    np.savez_compressed(label_path,**labels)
    np.savez_compressed(os.path.join(out,'r7_02_partition_masks.npz'),labels=lab)
    S.wjson(partition_path,record)
    L.log('STRUCTURAL_BRIDGE',json.dumps(record['structural_bridge']))
