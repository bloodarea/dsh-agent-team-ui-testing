"""Evidence of the actual native frame hiding on the assembled split mesh."""
import json
import os
from pathlib import Path
import sys

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r7_02_lib as L
import r7_02_verify as V
import r7_02_real_frame as F


def main():
    args = V.args()
    out = Path(args['out'])
    source, parts = args['src_blend'], args['split_blend']
    rig_path=out/'r7_02_freeze.json'
    if not rig_path.exists():
        rig_path=out/'r7_02_freeze_prepared.json'
    rec = json.loads(rig_path.read_text(encoding='utf-8'))
    split = json.loads((out/'r7_02_split.json').read_text(encoding='utf-8'))
    src_sha, parts_sha = L.fsha(source), L.fsha(parts)
    if src_sha != rec['blend_sha256'] or parts_sha != split['out_sha256']:
        raise ValueError('stale close-up input')
    ids, annotation = F.selection(src_sha)
    center = (.060, .003, .403)
    resolution, ortho = 1024, .095
    phase = args.get('phase', 'all')
    if phase not in ('original', 'visible', 'hidden', 'reassembled', 'metrics'):
        raise ValueError('use an independent close-up process per render')
    paths = {}

    def aim():
        cam = V.apply_frozen_rig(rec)
        cam.data.ortho_scale = ortho
        cam.location = (center[0]+.5, center[1], center[2])
        L.look_at(cam, center)
        bpy.context.scene.render.resolution_x = resolution
        bpy.context.scene.render.resolution_y = resolution
        bpy.context.view_layer.update()
        return cam

    def render(name):
        path = L.render_to(out/('real_frame_close_'+name+'.png'))
        paths[name] = {'path': path, 'sha256': L.fsha(path)}
        return L.load_png(path)

    binding = {'source_sha256':src_sha,'split_sha256':parts_sha,'rig_sha256':rec['rig_sha256'],
               'annotation_sha256':L.fsha(F.MASK),'resolution':resolution,'ortho_scale':ortho,
               'center':list(center),'script_sha256':L.fsha(__file__)}
    receipt = out/'r7_02_real_closeup_original.json'
    mask_path = out/'r7_02_real_closeup_mask.npz'
    if phase == 'original':
        L.open_blend(source)
        cam = aim()
        matrix = np.array(cam.matrix_world)
        # Source-registered projection mask, using the original annotated polygon IDs.
        ob = L.mesh_object()[0]
        me = ob.data
        vertices = np.empty(len(me.vertices)*3,dtype=np.float32)
        me.vertices.foreach_get('co',vertices)
        indices = np.empty(len(me.loops),dtype=np.int32)
        me.loops.foreach_get('vertex_index',indices)
        t = indices.reshape(-1,3)[ids]
        used, inv = np.unique(t,return_inverse=True)
        M = np.array(ob.matrix_world)
        co = (vertices.reshape(-1,3)[used].astype(np.float64)@M[:3,:3].T+M[:3,3]).astype(np.float32)
        mask = L.project_mask(co,inv.reshape(-1,3).astype(np.int32), matrix, ortho,resolution,dilate=3)
        del vertices,indices,t,used,inv,co
        render('original')
        np.savez_compressed(mask_path,source_frame=mask)
        receipt.write_text(json.dumps(dict(binding, camera_matrix_world=matrix.tolist(),images=paths,
                                          mask_sha256=L.fsha(mask_path)),indent=2)+'\n',encoding='utf-8')
        print('CLOSEUP_ORIGINAL_OK',flush=True)
        os._exit(0)
    prior = json.loads(receipt.read_text(encoding='utf-8'))
    if any(prior[k] != v for k,v in binding.items()) or L.fsha(mask_path)!=prior['mask_sha256']:
        raise ValueError('close-up original binding or mask changed')
    paths.update(prior['images'])
    if L.fsha(paths['original']['path']) != paths['original']['sha256']:
        raise ValueError('original close-up changed')
    matrix = np.array(prior['camera_matrix_world'])
    mask = np.load(mask_path)['source_frame']
    if phase != 'metrics':
        L.open_blend(parts)
        cam = aim()
        if not np.allclose(np.array(cam.matrix_world),matrix,atol=1e-8):
            raise ValueError('camera moved between close-ups')
        ob = bpy.context.scene.objects['GLASSES']
        if ob.hide_render:
            raise ValueError('native frame already hidden')
        if phase in ('hidden','reassembled'):
            ob.hide_render = True
            bpy.context.view_layer.update()
        if phase == 'reassembled':
            ob.hide_render = False
        bpy.context.view_layer.update()
        render(phase)
        (out/('r7_02_real_closeup_'+phase+'.json')).write_text(
            json.dumps(dict(binding,camera_matrix_world=matrix.tolist(),images={phase:paths[phase]},
                            mask_sha256=prior['mask_sha256']),indent=2)+'\n',encoding='utf-8')
        print('CLOSEUP_RENDER_OK',phase,flush=True)
        os._exit(0)
    for name in ('visible','hidden','reassembled'):
        item = json.loads((out/('r7_02_real_closeup_'+name+'.json')).read_text(encoding='utf-8'))
        if any(item[k] != v for k,v in binding.items()) or item['camera_matrix_world']!=prior['camera_matrix_world'] or item['mask_sha256']!=prior['mask_sha256']:
            raise ValueError('close-up receipt mismatch: '+name)
        paths.update(item['images'])
        if L.fsha(paths[name]['path']) != paths[name]['sha256']:
            raise ValueError('close-up image changed: '+name)
    original, visible, hidden, reassembled = [L.load_png(paths[n]['path']) for n in ('original','visible','hidden','reassembled')]
    m = {'schema':'r7_02_real_closeup.v1','source_sha256':src_sha,'split_sha256':parts_sha,
         'annotation_sha256':L.fsha(F.MASK),'face_ids_sha256':annotation['ids_sha256'],
         'camera_matrix_world':matrix.tolist(),'center':list(center), 'resolution':resolution,
         'ortho_scale':ortho,'rig_sha256':rec['rig_sha256'],'images':paths,
         'projected_frame_pixels':int(mask.sum()), 'mask_sha256':L.sha(np.packbits(mask).tolist()),
         'original_vs_assembled':{'frame':L.diff_metrics(original,visible,mask),
                                  'outside_frame':L.diff_metrics(original,visible,~mask)},
         'hide':{'frame':L.diff_metrics(visible,hidden,mask),
                 'outside_frame':L.diff_metrics(visible,hidden,~mask)},
         'reassembled':L.diff_metrics(visible,reassembled),
         'dark_pixels_inside_source_frame_mask':{n:int(((a.max(axis=2)<.08)&mask).sum())
                                                for n,a in [('original',original),('assembled',visible),('hidden',hidden)]}}
    (out/'r7_02_real_closeup.json').write_text(json.dumps(m,indent=2)+'\n',encoding='utf-8')
    print('CLOSEUP_OK',json.dumps(m),flush=True)
    os._exit(0)


if __name__ == '__main__':
    main()
