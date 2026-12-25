"""First-hit source-face attribution for the fixed real face close-up camera."""
import collections
import json
import os
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Vector

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import r7_02_lib as L


def main():
    source, parts, out = sys.argv[sys.argv.index('--')+1:]
    out = Path(out)
    rec = json.loads((out/'r7_02_real_closeup.json').read_text(encoding='utf-8'))
    if L.fsha(source) != rec['source_sha256'] or L.fsha(parts) != rec['split_sha256']:
        raise ValueError('changed ray inputs')
    im = {k:L.load_png(v['path']) for k,v in rec['images'].items()}
    diff = np.abs(im['visible']-im['original']).mean(2)
    mask = np.load(out/'r7_02_real_closeup_mask.npz')['source_frame']
    regions = {'fringe':(195,175,885,377),'side_left':(25,170,195,890),
               'side_right':(815,175,1000,890),'eye_left':(190,486,398,540),
               'eye_right':(616,475,831,544),'hidden_bridge':(385,410,615,562),
               'lower_hair_left':(40,850,260,1024),'lower_hair_right':(765,850,985,1024),
               'hidden_arc_left':(190,610,399,682),'hidden_arc_right':(620,610,835,682),
               'hidden_black_right':(825,390,891,450)}
    samples = {}
    rng = np.random.default_rng(17)
    for k,(x0,y0,x1,y1) in regions.items():
        candidates = np.argwhere((mask if k.startswith('hidden') else diff>.08)[y0:y1,x0:x1])
        if not len(candidates):
            continue
        idx = rng.choice(len(candidates),size=min(300,len(candidates)),replace=False)
        samples[k]=candidates[idx]+[y0,x0]
    mat = np.array(rec['camera_matrix_world'])
    res, ortho = rec['resolution'], rec['ortho_scale']
    record = {}
    for tag,path in [('source',source),('split',parts)]:
        L.open_blend(path)
        scene=bpy.context.scene
        deps=bpy.context.evaluated_depsgraph_get()
        mapping=dict(np.load(out/'r7_02_provenance.npz')) if tag=='split' else None
        for state in ([tag,'hidden'] if tag=='split' else [tag]):
            if state=='hidden':
                scene.objects['GLASSES'].hide_set(True)
                bpy.context.view_layer.update()
                deps=bpy.context.evaluated_depsgraph_get()
            for region, points in samples.items():
                if state=='hidden' and not region.startswith('hidden'):
                    continue
                values=[]
                for r,c in points:
                    q=mat[:3,3]+mat[:3,0]*((c+.5-res/2)*ortho/res)+mat[:3,1]*((res/2-r-.5)*ortho/res)
                    ok,p,n,fid,ob,_=scene.ray_cast(deps,Vector(q),Vector(-mat[:3,2]))
                    if not ok:
                        values.append(None)
                        continue
                    source_id=int(fid) if mapping is None else int(mapping[ob.name][fid])
                    hit={'object':ob.name,'source_id':source_id,'fid':int(fid),'x':float(p.x),'normal':list(n)}
                    if source_id < 0:
                        hit['triangle']=[list(ob.matrix_world@ob.data.vertices[i].co) for i in ob.data.polygons[fid].vertices]
                    values.append(hit)
                record.setdefault(region,{})[state]=values
    summary={}
    for name, states in record.items():
        summary[name]={}
        for state,hits in states.items():
            counts=collections.Counter('miss' if h is None else h['object']+'_'+('source' if h['source_id']>=0 else str(h['source_id'])) for h in hits)
            summary[name][state]=dict(counts)
    report={'input':{k:rec[k] for k in ('source_sha256','split_sha256','rig_sha256','camera_matrix_world')},
            'samples':{k:v.tolist() for k,v in samples.items()},'summary':summary,'hits':record}
    (out/'r7_02_real_ray_attribution.json').write_text(json.dumps(report,indent=1)+'\n',encoding='utf-8')
    print(json.dumps(summary),flush=True)
    os._exit(0)


if __name__=='__main__':main()
