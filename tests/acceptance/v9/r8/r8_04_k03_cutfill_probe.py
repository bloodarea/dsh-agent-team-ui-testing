"""K-03 cut-fill feasibility probe: delete the registered rim band and inspect holes.

Does not save by default. Read-only on the verified baseline blend.
Reports boundary loops and what Blender's holes_fill can do with them.
"""
import argparse, json, sys
from pathlib import Path
import bpy, bmesh, numpy as np

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from r8_04_ab import PATHS, ORTHO, RES, X_MIN, CENTER, coordinates, world_coords, pixels, path_distance
from r8_04_k03_section_probe import sha

EXPECTED_SHA='22166252a47dd2684ea036360c2153a7f310d2932c9254400d4862af0770eb51'


def loop_report(bm):
    bnd=[e for e in bm.edges if e.is_boundary]
    adj={}
    for e in bnd:
        for v in e.verts: adj.setdefault(v.index,[]).append(e)
    seen=set(); loops=[]
    for e0 in bnd:
        if e0.index in seen: continue
        todo=[e0]; seen.add(e0.index); es=[]
        while todo:
            e=todo.pop(); es.append(e)
            for v in e.verts:
                for f in adj[v.index]:
                    if f.index not in seen: seen.add(f.index); todo.append(f)
        vs=set(v for e in es for v in e.verts)
        loops.append({'edges':len(es),'verts':len(vs),'boundsMin':[round(min(v.co[i] for v in vs),5) for i in range(3)],
                      'boundsMax':[round(max(v.co[i] for v in vs),5) for i in range(3)]})
    return loops


def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--report',required=True); ap.add_argument('--blend',required=True); args=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    src=Path(args.blend)
    if sha(src)!=EXPECTED_SHA: raise RuntimeError('bad source SHA')
    bpy.ops.wm.open_mainfile(filepath=str(src),load_ui=False,use_scripts=False)
    obj=bpy.data.objects['SKIN']; me=obj.data
    before=coordinates(me); w=world_coords(obj,before); xy=pixels(w)
    cand=(w[:,0]>X_MIN)&(xy[:,0]>150)&(xy[:,0]<865)&(xy[:,1]>515)&(xy[:,1]<735)
    d=path_distance(xy); mask=cand&(d<=26.)
    bm=bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
    target=[bm.verts[int(i)] for i in np.flatnonzero(mask)]
    before_counts={'verts':len(bm.verts),'faces':len(bm.faces)}
    bmesh.ops.delete(bm,geom=target,context='VERTS')
    bm.verts.ensure_lookup_table(); bm.edges.ensure_lookup_table(); bm.faces.ensure_lookup_table()
    for e in bm.edges: e.index=-1
    for f in bm.faces: f.index=-1
    bm.edges.index_update(); bm.faces.index_update(); bm.verts.index_update()
    loops=loop_report(bm)
    report={'phase':'K03 cut-fill feasibility; mesh only in memory, no save',
            'sourceSha':sha(src),'before':before_counts,'removedVertices':len(target),
            'afterDelete':{'verts':len(bm.verts),'edges':len(bm.edges),'faces':len(bm.faces)},
            'boundaryLoopsAfterDelete':loops,
            'notes':['boundary includes pre-existing open boundaries of unrelated clothing/hair fragments in SKIN'],
            'filled':False}
    # Restrict total boundary includes pre-existing boundaries throughout SKIN. We
    # can only attempt the fill on loops in the masked region.
    near=[e for e in bm.edges if e.is_boundary and any(abs(v.co.x-.06)<.025 and .35<v.co.z<.44 for v in e.verts)]
    report['nearBoundaryEdgesAfterDelete']=len(near)
    before_faces=len(bm.faces)
    try:
        res=bmesh.ops.holes_fill(bm,edges=near,sides=0)
        report['filled']=True; report['fillResult']={'newFaces':len(res.get('faces',[])) if res else None,
                                                      'totalFaces':len(bm.faces)}
        report['afterFillFaceSizes']={}
        for f in bm.faces:
            if f.index>=before_faces or True:
                k=len(f.verts); report['afterFillFaceSizes'][str(k)]=report['afterFillFaceSizes'].get(str(k),0)+1
        # remaining boundaries near region
        report['nearBoundaryEdgesAfterFill']=sum(1 for e in bm.edges if e.is_boundary and any(abs(v.co.x-.06)<.025 and .35<v.co.z<.44 for v in e.verts))
        bpy.data.objects.remove(obj,do_unlink=True)  # no save
    except Exception as e:
        report['fillError']=repr(e)
    bm.free()
    Path(args.report).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print('CUTFILL',json.dumps(report,ensure_ascii=False),flush=True)


if __name__=='__main__': main()
