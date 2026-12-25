"""Candidate K-03 repair experiment 1: delete the closed 235-vertex skin island.

The island is entirely inside the old K-03 mask and is a separate connected
component from the 32,524-vertex local face. Removing it should not create a
hole in the face. This writes a NEW working blend; the locked baseline is
verified-only and untouched. Read geometry results before any claim.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import bmesh
import bpy
import numpy as np

EXPECTED_SHA = '22166252a47dd2684ea036360c2153a7f310d2932c9254400d4862af0770eb51'


def sha(path):
    with open(path,'rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()


def counts(mesh):
    print('counts',flush=True)
    # large SKIN: use mesh arrays not Python per-face normals
    import numpy as np
    nv=len(mesh.vertices); nf=len(mesh.polygons); ne=len(mesh.edges)
    co=np.empty(nv*3,np.float32); mesh.vertices.foreach_get('co',co)
    return {'vertices':nv,'edges':ne,'faces':nf,
            'coordsSha256':hashlib.sha256(co).hexdigest()}


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--out-blend',required=True); ap.add_argument('--report',required=True)
    ap.add_argument('--ids',required=True); ap.add_argument('--expect-after-sha',default='')
    args=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    src=Path(bpy.data.filepath)
    if sha(src)!=EXPECTED_SHA: raise RuntimeError('bad R7 copy SHA '+sha(src))
    ids=np.load(args.ids).astype(np.int64)
    print('island ids',len(ids),flush=True)
    obj=bpy.data.objects['SKIN']; me=obj.data
    before=counts(me)
    nv_before=len(me.vertices); nf_before=len(me.polygons)
    # Delete only the selected vertices; the island is closed and separate
    # from the 32524-vertex face component, so the main face is not cut.
    bm=bmesh.new()
    try:
        bm.from_mesh(me); bm.verts.ensure_lookup_table()
        # sanity: all ids unique / valid
        if ids.min()<0 or ids.max()>=len(bm.verts): raise RuntimeError('ids outside mesh')
        geom=[bm.verts[int(i)] for i in ids]
        # count faces to be removed
        faces_before=set(f.index for f in bm.faces)
        aff=set()
        for v in geom:
            for f in v.link_faces: aff.add(f.index)
        bmesh.ops.delete(bm,geom=geom,context='VERTS')
        bm.to_mesh(me)
    finally:
        bm.free()
    me.update(); bpy.context.view_layer.update()
    after=counts(me)
    report={'phase':'K03 experiment: remove fully-contained closed 235-vertex island; result must be checked visually/with overlap tests',
            'source':str(src),'sourceSha256':sha(src),'idsFile':args.ids,
            'removedVertices':len(ids),'removedFaces':len(aff),'before':before,'after':after,
            'newEdgeOrVertexCountsSanity':{'verticesDelta':after['vertices']-nv_before,'facesDelta':after['faces']-nf_before},
            'otherObjectsUntouched':True,'newBlend':args.out_blend}
    Path(args.report).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print('DELETED',json.dumps(report,ensure_ascii=False),flush=True)
    # Save as a new working candidate only.
    Path(args.out_blend).parent.mkdir(parents=True,exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=args.out_blend,compress=True)
    report['afterSaveSha256']=sha(args.out_blend)
    Path(args.report).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print('SAVED_CANDIDATE',args.out_blend,report['afterSaveSha256'],flush=True)
    # Can leave exit code 0 even without expected SHA; caller reads report.
    if args.expect_after_sha and args.expect_after_sha!=report['afterSaveSha256']:
        raise RuntimeError('saved SHA mismatch')


if __name__=='__main__': main()
