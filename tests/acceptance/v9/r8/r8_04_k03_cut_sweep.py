"""K-03: find a clean single-side front-surface cut whose boundary loops all close.

Per advisor: restrict deletion to front-surface target skin (exclude deep
misdeletions), start with one side, require zero new open boundaries. This
sweep is in-memory/read-only and reports which thresholds yield fillable loops.
"""
import argparse, json, sys
from pathlib import Path
import bpy, bmesh, numpy as np

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from r8_04_ab import PATHS, ORTHO, RES, X_MIN, CENTER, coordinates, world_coords, pixels
from r8_04_k03_section_probe import sha
EXPECTED_SHA='22166252a47dd2684ea036360c2153a7f310d2932c9254400d4862af0770eb51'


def dist_to_path(xy,path):
    d2=np.full(len(xy),np.inf,np.float32)
    for p,q in zip(path[:-1],path[1:]):
        v=(q-p).astype(np.float32); delta=xy-p.astype(np.float32); f=np.clip((delta@v)/(v@v),0,1)
        diff=delta-f[:,None]*v; d2=np.minimum(d2,np.einsum('ij,ij->i',diff,diff))
    return np.sqrt(d2)


def near_edges_by_yz(bm, ymin, ymax, zmin, zmax):
    def near(e):
        return any(ymin<v.co.y<ymax and zmin<v.co.z<zmax for v in e.verts)
    return [e for e in bm.edges if e.is_boundary and near(e)]


def loops_of(edges):
    adj={}
    for e in edges:
        for v in e.verts: adj.setdefault(v,[]).append(e)
    seen=set(); out=[]
    for e0 in edges:
        if e0 in seen: continue
        todo=[e0]; seen.add(e0); es=[]
        while todo:
            e=todo.pop(); es.append(e)
            for v in e.verts:
                for f in adj.get(v,[]):
                    if f not in seen: seen.add(f); todo.append(f)
        out.append(es)
    return out


def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--blend',required=True); ap.add_argument('--report',required=True)
    ap.add_argument('--paths',default='0,1'); ap.add_argument('--xs',default='0.025,0.04,0.05,0.055,0.06,0.062,0.064,0.066')
    ap.add_argument('--radius',type=float,default=26.)
    args=ap.parse_args(sys.argv[sys.argv.index('--')+1:]); src=Path(args.blend)
    if sha(src)!=EXPECTED_SHA: raise RuntimeError('bad SHA')
    bpy.ops.wm.open_mainfile(filepath=str(src),load_ui=False,use_scripts=False)
    obj=bpy.data.objects['SKIN']; me=obj.data
    before=np.empty(len(me.vertices)*3,np.float32); me.vertices.foreach_get('co',before); before=before.reshape(-1,3)
    mw=np.array(obj.matrix_world); world=before.astype(np.float64)@mw[:3,:3].T+mw[:3,3]
    xy=pixels(world)
    rows=[]; results=[]
    path_ids=[int(x) for x in args.paths.split(',') if x!='']
    xs=[float(x) for x in args.xs.split(',') if x!='']
    for pi in path_ids:
        path=PATHS[pi]
        d=dist_to_path(xy,path)
        py, pz=path[:,0],path[:,1]
        # world Y range from pixel x, Z range from pixel y
        ylo=CENTER[1]+(py.min()-30-512)*ORTHO/RES; yhi=CENTER[1]+(py.max()+30-512)*ORTHO/RES
        zhi=CENTER[2]-(pz.min()-30-512)*ORTHO/RES; zlo=CENTER[2]-(pz.max()+30-512)*ORTHO/RES
        for xm in xs:
            mask=(d<=args.radius)&(world[:,0]>xm)
            if mask.sum()==0: continue
            bm=bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
            target=[bm.verts[int(i)] for i in np.flatnonzero(mask)]
            bmesh.ops.delete(bm,geom=target,context='VERTS')
            edges=near_edges_by_yz(bm,ylo,yhi,zlo,zhi)
            loops=loops_of(edges)
            bnd0=len(edges); loop_lens=sorted([len(x) for x in loops],reverse=True)
            filled=0; passes=[]
            for _ in range(3):
                ee=near_edges_by_yz(bm,ylo,yhi,zlo,zhi)
                if not ee: break
                r=bmesh.ops.holes_fill(bm,edges=ee,sides=0)
                fs=r.get('faces',[]) if r else []
                passes.append(len(fs)); filled+=len(fs)
                if not fs: break
            de=near_edges_by_yz(bm,ylo,yhi,zlo,zhi)
            row={'path':pi,'radiusPx':args.radius,'xMin':xm,'selected':int(mask.sum()),'removedFacesApprox':None,
                 'loopsBeforeFill':loop_lens,'boundaryEdgesBeforeFill':bnd0,'fillPassesFaces':passes,
                 'boundaryEdgesAfterFill':len(de),'loopsAfterFill':sorted([len(x) for x in loops_of(de)],reverse=True),
                 'xQuantilesMask':np.quantile(world[mask,0],[0,.1,.25,.5,.75,.9,1]).round(5).tolist()}
            results.append(row); print('CUT_SWEEP',json.dumps(row),flush=True)
            bm.free()
    Path(args.report).write_text(json.dumps({'phase':'K03 single-side front-threshold cut/fill sweep (in memory, not acceptance)',
            'sourceSha':sha(src),'variants':results},indent=2,ensure_ascii=False),encoding='utf-8')


if __name__=='__main__': main()
