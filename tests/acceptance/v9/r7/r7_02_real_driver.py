"""R7-02 REAL FIX, source-bound native glasses split with two local closures.

Use the existing verified source partition only after checking the source digest,
mesh dimensions and frozen rules. The annotated faces replace their former
SKIN/HAIR labels. Eye extraction and all downstream criteria stay shared.
"""
import ast
import hashlib
import json
import os
from pathlib import Path
import sys
import traceback

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import r7_02_real_frame as F


def digest(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def dump(path, data):
    Path(path).write_text(json.dumps(data, indent=1, default=float)+'\n', encoding='utf-8')


def args():
    a = sys.argv[sys.argv.index('--')+1:]
    d = {'stage': a[0], 'repeats': 4, 'tag': 'realistic'}
    for key, val in zip(a[1::2], a[2::2]):
        d[key[2:].replace('-', '_')] = val
    d['repeats'] = int(d['repeats'])
    d.setdefault('gpu_backend', 'opengl')
    d['private_limit_gib'] = float(d.get('private_limit_gib', 8.5))
    d['commit_floor_gib'] = float(d.get('commit_floor_gib', 3.0))
    if d['gpu_backend'] != 'opengl' or d['private_limit_gib'] != 8.5 or d['commit_floor_gib'] != 3.0:
        raise ValueError('real freeze uses OpenGL and the guarded 8.5/3.0 GiB resource limits')
    return d


def shared_default_rules():
    """Read the literal frozen rules without starting Blender."""
    module = ast.parse((HERE/'r7_02_split.py').read_text(encoding='utf-8'))
    for node in module.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'DEFAULT_RULES'
                                               for t in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError('missing shared partition rules')


def canonical_sha(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def partition(A, base_rules, rules_sha, frame, annotation, iv):
    """Reissue the exact original partition plus the native frame annotation."""
    old, out, cache = map(Path, (A['base_partition'], A['out'], A['cache']))
    src = read(old/'r7_02_partition.json')
    if src['blend_sha256'] != iv['blend_sha256']:
        raise ValueError('base partition source differs from the current source blend')
    if src['mesh'] != {'verts': annotation['source_vertices'], 'tris': annotation['source_faces']}:
        raise ValueError('base partition source dimensions differ')
    if src['rules'] != base_rules or src['rules_sha256'] != rules_sha(base_rules):
        raise ValueError('base partition rule mismatch; cannot reuse old labels')
    # The read-only ROI cache is generated directly from the source blend. A hash
    # of the reviewed face array and its source binding are already frozen in F.MASK.
    raw = np.load(old/'r7_02_labels.npz')
    lab = raw['labels']
    area = raw['face_area']
    if lab.shape != (annotation['source_faces'],) or area.shape != lab.shape:
        raise ValueError('invalid base label/area arrays')
    if not np.all(np.isin(lab[frame], [0, 1])):
        raise ValueError('native frame crosses an unexpected part region')
    before = {str(int(k)): int(v) for k,v in zip(*np.unique(lab[frame], return_counts=True))}
    lab[frame] = F.FRAME
    data = dict(src)
    data['blend'] = A['blend']
    data['rules'] = dict(base_rules, glasses={'mode': 'native source face split', 'selection_sha256': iv['selection_sha256']})
    data['rules_sha256'] = rules_sha(data['rules'])
    data['native_frame'] = {'source_face_count': len(frame), 'former_labels': before,
                            'annotation': iv['selection_path'],
                            'selection_sha256': iv['selection_sha256'],
                            'ids_sha256': annotation['ids_sha256'],
                            'contacts': F.contact_lengths(annotation),
                            'band': annotation.get('band')}
    data['base_partition_reused'] = iv['base_partition']
    names = {0: 'SKIN', 1: 'HAIR', 2: 'CLOTHING', 3: 'SHOES', 4: 'ORNAMENT', 5: 'GLASSES'}
    co = np.memmap(cache/'d1058.bin', mode='r', dtype='<f4').reshape(-1,3)
    tri = np.memmap(cache/'d1061.bin', mode='r', dtype='<i4').reshape(-1,3)
    for k in (0, 1, F.FRAME):
        # Recompute affected geometric statistics in bounded blocks; former colour
        # medians are recorded as historical pre-annotation values only.
        lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
        sel = lab == k
        for i in range(0, len(tri), 200000):
            j = slice(i, i+200000)
            cen = co[tri[j][sel[j]]].mean(axis=1)
            if len(cen):
                lo = np.minimum(lo, cen.min(axis=0))
                hi = np.maximum(hi, cen.max(axis=0))
        rec = dict(data['parts'].get(names[k], {}))
        color = {n: rec.pop(n) for n in ('rgb_med', 'dist_med') if n in rec}
        rec.update(label=k, faces=int(sel.sum()), area=round(float(area[sel].sum()),8),
                   area_frac=round(float(area[sel].sum()/area.sum()),8),
                   bbox_world={'min': lo.round(5).tolist(), 'max': hi.round(5).tolist()})
        if color:
            rec['pre_annotation_colour_statistics'] = color
        data['parts'][names[k]] = rec
    data['label_face_counts'] = {name: int((lab==k).sum()) for k,name in names.items()}
    np.savez_compressed(out/'r7_02_labels.npz', labels=lab, face_area=area,
                        eye_l=raw['eye_l'], eye_r=raw['eye_r'])
    np.savez_compressed(out/'r7_02_partition_masks.npz', labels=lab)
    dump(out/'r7_02_partition.json', data)
    print('PARTITION_NATIVE_FRAME_OK', data['label_face_counts'], flush=True)


def main():
    A = args()
    out = Path(A['out'])
    out.mkdir(parents=True, exist_ok=True)
    stage = A['stage']
    split_stage = stage in ('split','preview_split')
    sel = A.get('selection')
    frame, annotation = F.selection(digest(A['blend']), sel)
    fit_path = HERE/'r7_02_real_skinfit.json'
    mother_path=HERE/'r7_02_real_motherfit.json'
    fit = mother_plan = None
    flush = A.get('flush_mode') == '1'
    if sel is None and not flush:
        # Reviewed-38,408 path: unchanged generation, source-mother correction.
        fit=read(fit_path)
        if fit['source_sha256']!=annotation['source_sha256'] or fit['selection_sha256']!=F.mask_sha():
            raise ValueError('local skin fit is for a different source annotation')
        mother_plan=read(mother_path)
        if mother_plan['source_sha256']!=annotation['source_sha256'] or mother_plan['selection_sha256']!=F.mask_sha():
            raise ValueError('mother correction is for a different source annotation')
    elif sel is None:
        # Locked fallback: reviewed rim, generated lids only, no source vertex
        # moved and no fitted mother surface.
        if not annotation.get('contacts'):
            raise ValueError('flush-only mode needs the reviewed contact records')
    else:
        # Reseam-band path: the new rim is flush, so both lids are generated
        # from the ring alone (0.06 mm inset); no source vertex is moved.
        if not annotation.get('band') or not annotation.get('contacts_by_ring'):
            raise ValueError('band selection annotation is incomplete')
        if annotation['base_selection']['sha256'] != F.mask_sha():
            raise ValueError('band selection was not built from the reviewed annotation')
    base_rules = shared_default_rules()
    iv = {'stage': stage, 'blend': A['blend'], 'out': A['out'], 'run': A['run'],
          'tag': A['tag'], 'repeats': A['repeats'], 'blend_sha256': annotation['source_sha256'],
          'selection_path': str(F.mask_path(sel)), 'selection_sha256': F.mask_sha(sel),
          'source_face_ids_sha256': annotation['ids_sha256'],
          'face_count': int(len(frame)), 'band': annotation.get('band'), 'flush_mode': flush,
          'skin_fit_sha256':digest(fit_path) if fit is not None else None,
          'mother_fit_sha256':digest(mother_path) if mother_plan is not None else None,
          'base_partition': {n: digest(Path(A['base_partition'])/n) for n in ('r7_02_partition.json', 'r7_02_labels.npz')},
          'script_sha256': {n: digest(HERE/n) for n in ('r7_02_real_driver.py', 'r7_02_real_frame.py',
                              'r7_02_lib.py', 'r7_02_carve.py', 'r7_02_split.py', 'r7_02_anime_freeze.py',
                              'r7_02_real_caps.py','r7_02_anime_caps.py')},
          'resource_bounds': {'gpu_backend': A['gpu_backend'], 'private_limit_gib': A['private_limit_gib'],
                              'commit_floor_gib': A['commit_floor_gib'], 'threads': 2},
          'argv': sys.argv[sys.argv.index('--')+1:]}
    match_keys = ('blend_sha256', 'selection_sha256','skin_fit_sha256','mother_fit_sha256', 'base_partition', 'script_sha256',
                  'resource_bounds', 'repeats')
    dump(out/('invocation_'+stage+'.json'), iv)
    try:
        if stage == 'partition':
            partition(A, base_rules, canonical_sha, frame, annotation, iv)
            iv['output_sha256'] = {n: digest(out/n) for n in ('r7_02_partition.json', 'r7_02_labels.npz')}
            dump(out/'invocation_partition.json', iv)
            print('STAGE_OK partition', flush=True)
            return
        else:
            import r7_02_lib as L
            import r7_02_carve as C
            import r7_02_split as S
            import r7_02_anime_freeze as freeze
            import r7_02_real_caps as caps
            if S.DEFAULT_RULES != base_rules or L.sha(base_rules) != canonical_sha(base_rules):
                raise ValueError('shared partition rule implementation changed')
            frozen_part = read(out/'invocation_partition.json')
            for key in match_keys:
                if iv[key] != frozen_part[key]:
                    raise ValueError('changed since partition: '+key)
            for name, sha in frozen_part['output_sha256'].items():
                if digest(out/name) != sha:
                    raise ValueError('partition artifact changed: '+name)
            part = read(out/'r7_02_partition.json')
            if part['native_frame']['selection_sha256'] != iv['selection_sha256']:
                raise ValueError('partition annotation mismatch')
            if stage not in ('freeze_prepare', 'freeze_orig', 'freeze_cut', 'split','preview_split') or A['repeats'] < 4:
                raise ValueError('expected freeze_prepare, freeze_orig, freeze_cut (four repeats), or split')
            if stage != 'freeze_prepare':
                frozen = read(out/'invocation_freeze_prepare.json')
                for key in match_keys:
                    if frozen[key] != iv[key]:
                        raise ValueError('changed since freeze preparation: '+key)
                prepared = read(out/'r7_02_freeze_prepared.json')
                if prepared['resource_bounds'] != iv['resource_bounds']:
                    raise ValueError('prepared rig resource mismatch')
                with np.load(out/'r7_02_exclusion_masks.npz') as masks:
                    for view, rec in prepared['exclusion_masks'].items():
                        if L.sha(np.packbits(masks[view]).tolist()) != rec['sha256']:
                            raise ValueError('changed frozen exclusion mask: '+view)
                for tag in (('orig', 'cut') if stage == 'split' else ('orig',) if stage == 'freeze_cut' else ()):
                    receipt = read(out/('r7_02_real_freeze_'+tag+'_receipt.json'))
                    if (receipt['prepared_sha256'] != digest(out/'r7_02_freeze_prepared.json') or
                        receipt['results_sha256'] != digest(out/('r7_02_freeze_'+tag+'.json'))):
                        raise ValueError('stale or incomplete baseline results: '+tag)
                    for path, sha in receipt['image_sha256'].items():
                        if digest(path) != sha:
                            raise ValueError('baseline image changed: '+path)
                if stage == 'split':
                    final = read(out/'r7_02_freeze.json')
                    if final['rig_sha256'] != prepared['rig_sha256'] or final['repeat_count'] != A['repeats']:
                        raise ValueError('complete frozen rig does not match preparation')
            S.DEFAULT_RULES['glasses'] = part['rules']['glasses']
            S.LABEL['GLASSES'] = F.FRAME
            S.PART_ORDER.append('GLASSES')
            original_measure = C.measure_and_cut
            original_install = C.install_cut
            original_new_mesh = L.new_mesh_object
            compact_record={}

            def compact_skin(name, co, tris, uvs=None, **kwargs):
                if name != 'SKIN_TMP':
                    return original_new_mesh(name,co,tris,uvs,**kwargs)
                used=np.unique(tris.ravel()).astype(np.int32)
                remap=np.full(len(co),-1,dtype=np.int32)
                remap[used]=np.arange(len(used),dtype=np.int32)
                points=co[used]
                compact=remap[tris]
                for i in range(0,len(tris),200000):
                    sl=slice(i,i+200000)
                    if not np.array_equal(points[compact[sl]],co[tris[sl]]):
                        raise ValueError('SKIN compaction changed face vertex coordinates')
                np.savez_compressed(out/'r7_02_real_skin_vertex_map.npz',retained_vertex_indices=used)
                compact_record.update(before_vertices=len(co),after_vertices=len(points),
                                      removed_unreferenced_vertices=len(co)-len(points),
                                      vertex_map_sha256=digest(out/'r7_02_real_skin_vertex_map.npz'),
                                      checks='all face-corner coordinates exactly equal; face order, UV, slots unchanged')
                return original_new_mesh(name,points,compact,uvs,**kwargs)

            def measure(blend, rules, labels):
                cut = original_measure(blend, rules, labels)
                source = cut['src_tris']
                eye_ids = np.concatenate([p['face_ids'] for p in cut['patches'].values()])
                if np.intersect1d(frame, eye_ids).size:
                    raise ValueError('native frame faces were extracted into eyes')
                if not np.array_equal(np.flatnonzero(cut['src_lab'] == F.FRAME), frame):
                    raise ValueError('native frame labels differ from annotation')
                mother=None
                if mother_plan is not None:
                    # Append a mother-only copy of the few affected vertices. The
                    # original frame positions/IDs and all original polygon indices
                    # retain their source provenance even when a retained corner moves.
                    source_vid=np.asarray(mother_plan['source_vertex_ids'],dtype=np.int32)
                    values=np.asarray(mother_plan['values_mm'])
                    src_co=cut['src_co']
                    if not np.allclose(src_co[source_vid,0]*1000,values[:,1],rtol=0,atol=.001) or np.intersect1d(source_vid,np.unique(source[eye_ids])).size:
                        raise ValueError('mother displacement source or eye rim mismatch')
                    moved=src_co[source_vid].copy()
                    moved[:,0]+=values[:,0]/1000
                    mother=np.arange(len(cut['co']),dtype=np.int32)
                    mother[source_vid]=np.arange(len(moved),dtype=np.int32)+len(cut['co'])
                    cut['co']=np.concatenate([cut['co'],moved])
                    marked=np.zeros(len(src_co),dtype=bool)
                    marked[source_vid]=True
                    affected=np.flatnonzero(marked[source].any(axis=1)&(cut['src_lab']!=F.FRAME))
                    old_xyz=src_co[source[affected]].astype(np.float64)
                    new_xyz=cut['co'][mother[source[affected]]].astype(np.float64)
                    old_cross=np.cross(old_xyz[:,1]-old_xyz[:,0],old_xyz[:,2]-old_xyz[:,0])
                    new_cross=np.cross(new_xyz[:,1]-new_xyz[:,0],new_xyz[:,2]-new_xyz[:,0])
                    areas=np.linalg.norm(new_cross,axis=1)
                    if np.any(areas<1e-18):
                        raise ValueError('mother correction created zero-area source triangles')
                    normal_dot=np.einsum('ij,ij->i',old_cross,new_cross)/np.maximum(1e-30,np.linalg.norm(old_cross,axis=1)*areas)
                    nonframe=cut['lab']!=F.FRAME
                    cut['tris'][nonframe]=mother[cut['tris'][nonframe]]
                    cut['carve']['mother_surface_correction']={'source_vertices':len(source_vid),'source_faces':len(affected),
                        'max_displacement_mm':float(-values[:,0].min()),'median_displacement_mm':float(-np.median(values[:,0])),
                        'normals_rotated_over_90deg':int((normal_dot<0).sum()),'min_area2_m2':float(areas.min()),
                        'plan_sha256':iv['mother_fit_sha256'],'frame_vertices_moved':0,'source_uv_changed':0}
                    np.savez_compressed(out/'r7_02_real_mother_displacements.npz',source_vertex_ids=source_vid,
                                        values_mm=values,source_face_ids=affected)
                else:
                    cut['carve']['mother_surface_correction'] = {
                        'mode': 'reseam band: no source vertex moved',
                        'source_vertices': 0, 'source_faces': 0,
                        'mother_lid': 'flat fill of the new flush rim, inset 0.06 mm',
                        'plan_sha256': None}
                co, tri, uv, mi, lab, info = F.double_closure(
                    cut['src_co'], source, cut['src_uvs'], cut['src_mi'], frame,
                    annotation, eye_ids, cut['co'],fit,mother,
                    smooth_uv=(sel is not None),
                    inset_mm=(.2 if sel is not None else .06))
                cut['co'] = np.concatenate([cut['co'], co])
                cut['tris'] = np.concatenate([cut['tris'], tri])
                cut['uvs'] = np.concatenate([cut['uvs'], uv])
                cut['mi'] = np.concatenate([cut['mi'], mi])
                cut['lab'] = np.concatenate([cut['lab'], lab])
                cut['carve']['frame_cap_faces'] = len(tri)
                cut['carve']['frame_cap_frame_faces'] = int((lab == F.FRAME).sum())
                cut['carve']['frame_cap_mother_faces'] = int((lab != F.FRAME).sum())
                cut['carve']['frame_contacts'] = info
                cut['carve']['frame_original_faces'] = len(frame)
                cut['carve']['frame_annotation_sha256'] = iv['selection_sha256']
                L.log('NATIVE_FRAME', json.dumps(info))
                return cut

            def no_rebuilt_frame(eye_spec, rules):
                return None, None, {'mode': 'native frame', 'rebuilt': False,
                                    'original_faces': len(frame), 'annotation_sha256': iv['selection_sha256']}

            def install(ob, cut, rules, make_objects=True):
                # The temporary carved baseline has a separate, closed actual frame.
                # S.stage_split builds it from the same indexed source+lid arrays.
                # Discard the loaded full source mesh before constructing another.
                # During split, only a material carrier and two eye objects are
                # needed here; stage_split subsequently installs the real parts.
                import bpy
                mats = list(ob.data.materials)
                old_mesh = ob.data
                carrier = bpy.data.meshes.new('R7_02_MATERIAL_CARRIER')
                for mat in mats:
                    carrier.materials.append(mat)
                ob.data = carrier
                bpy.data.meshes.remove(old_mesh)
                current = dict(cut)
                if split_stage:
                    for key, width, dtype in (('co',3,np.float32), ('tris',3,np.int32)):
                        current[key] = np.empty((0,width), dtype=dtype)
                    current['uvs'] = None
                    current['mi'] = np.empty(0,dtype=np.int32)
                else:
                    keep = cut['lab'] != F.FRAME
                    for k in ('tris', 'mi', 'lab'):
                        current[k] = cut[k][keep]
                    current['uvs'] = cut['uvs'].reshape(-1,3,2)[keep].reshape(-1,2)
                objs = original_install(ob, current, rules, make_objects)
                if make_objects and stage == 'freeze_prepare':
                    frame_sel = ~keep
                    t = cut['tris'][frame_sel]
                    coord = cut['co']
                    used, inverse = np.unique(t.ravel(), return_inverse=True)
                    origin = coord[t].mean(axis=1).mean(axis=0).astype(np.float64)
                    mats = list(ob.data.materials)
                    mi = cut['mi'][frame_sel]
                    slots = np.unique(mi)
                    frame_obj = L.new_mesh_object('GLASSES', (coord[used].astype(np.float64)-origin).astype(np.float32),
                                                  inverse.reshape(-1,3).astype(np.int32),
                                                  cut['uvs'].reshape(-1,3,2)[frame_sel].reshape(-1,2),
                                                  materials=[mats[i] for i in slots])
                    frame_obj.data.polygons.foreach_set('material_index', np.searchsorted(slots,mi).astype(np.int32))
                    frame_obj.location = tuple(origin)
                    frame_obj.data.update()
                    objs['GLASSES'] = frame_obj
                return objs

            C.measure_and_cut = measure
            C.build_glasses = no_rebuilt_frame
            C.install_cut = install
            L.new_mesh_object=compact_skin
            def close_eyes(tris,remove,cow,nv,cen,nrm,rules):
                hubs,fans,meta=L.boundary_cap(tris,remove,cow,nv)
                if fans is None or not len(fans):
                    raise ValueError('missing eye socket rims')
                hubs,fans,meta=caps.recess(cow,hubs,fans[:,[1,0,2]],meta,eye=True)
                return hubs,fans,meta,[dict(meta,mode='real_facial_recessed_collar')]
            C.close_eye_holes=close_eyes
            A['skin_cap_hook']=caps.recess
            if stage == 'freeze_prepare':
                freeze.prepare(A)
                path = out/'r7_02_freeze_prepared.json'
                rig = read(path)
                rig['two_baselines']['carved'] = 'native glasses and eye regions separated, prior to separating other parts'
                rig['resource_bounds'] = iv['resource_bounds']
                rig['rig_sha256'] = L.sha({k: v for k, v in rig.items() if k not in ('blend_sha256', 'rig_sha256')})
                dump(path, rig)
            elif stage in ('freeze_orig', 'freeze_cut'):
                tag = stage[7:]
                freeze.render(A, tag)
                results_path = out/('r7_02_freeze_'+tag+'.json')
                results = read(results_path)
                if set(results) != {'front', 'side', 'threequarter', 'back'}:
                    raise ValueError('incomplete baseline views')
                images = {}
                for view, rec in results.items():
                    if len(rec['render_paths']) != A['repeats']:
                        raise ValueError('incomplete baseline repeats: '+view)
                    images.update({path: digest(path) for path in rec['render_paths']})
                dump(out/('r7_02_real_freeze_'+tag+'_receipt.json'),
                     {'prepared_sha256': digest(out/'r7_02_freeze_prepared.json'),
                      'results_sha256': digest(results_path), 'image_sha256': images,
                      'resource_bounds': iv['resource_bounds']})
            else:
                S.STAGES['split'](A)
            if split_stage:
                path = out/'r7_02_split.json'
                spl = read(path)
                spl['parts']['SKIN']['verts']=compact_record['after_vertices']
                spl['parts']['SKIN']['vertex_compaction']=compact_record
                g = spl['parts']['GLASSES']
                ids = np.load(out/'r7_02_provenance.npz')['GLASSES']
                if not np.array_equal(ids[ids>=0], frame) or not np.all(ids[ids<0] == -4):
                    raise ValueError('unexpected GLASSES provenance')
                g['source'] = 'split (original textured native frame and local closure)'
                g['glasses'] = {'native_source_faces': len(frame), 'closure_faces': int((ids==-4).sum()),
                                'contacts': spl['carve']['frame_contacts']}
                g['provenance'] = {'original_face_ids_sha256': annotation['ids_sha256'],
                                   'annotation_sha256': iv['selection_sha256'],
                                   'sentinel_-4': 'native frame or mother contact closure; see carve.frame_contacts ranges'}
                dump(path, spl)
        L.log('STAGE_OK', stage)
    except Exception:
        dump(out/('error_'+stage+'.json'), {'stage':stage,'error':traceback.format_exc(),'invocation':iv})
        traceback.print_exc()
        sys.stdout.flush()
        os._exit(1)
    sys.stdout.flush()
    os._exit(0)


if __name__ == '__main__':
    main()
