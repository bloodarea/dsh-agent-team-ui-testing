"""Ray attribution of large same-camera source/split image residuals."""
import collections
import json
import os
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector


def main():
    merged, parts, out, *prior = sys.argv[sys.argv.index('--')+1:]
    out = Path(out)
    points_path = Path(prior[0]) if prior else out/'fringe_ray_points.json'
    points = json.loads(points_path.read_text(encoding='utf-8'))

    def hit(blend, with_map):
        bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
        scene = bpy.context.scene
        deps = bpy.context.evaluated_depsgraph_get()
        mapping = dict(np.load(out/'r7_02_provenance.npz')) if with_map else None
        records = {}
        for region, rays in points.items():
            hits=[]
            for r,c,y,z in rays:
                ok, location, normal, fid, ob, _ = scene.ray_cast(deps, Vector((.59,y,z)),Vector((-1,0,0)))
                if not ok:
                    hits.append(None)
                    continue
                source_id=int(mapping[ob.name][fid]) if with_map else int(fid)
                record={'object':ob.name,'id':source_id,'polygon_id':int(fid),'x':float(location.x),'normal_x':float(normal.x)}
                if source_id<0:
                    record['vertices_m']=[list(ob.matrix_world @ ob.data.vertices[i].co) for i in ob.data.polygons[fid].vertices]
                hits.append(record)
            records[region]=hits
        return records
    src=hit(merged,False)
    dst=hit(parts,True)
    summary={}
    for region in points:
        pair=list(zip(src[region],dst[region]))
        tags=collections.Counter('miss' if b is None else str(b['id']) if b['id']<0 else b['object']+'_source' for a,b in pair)
        cap=[(a,b) for a,b in pair if a is not None and b is not None and b['id']<0]
        summary[region]={'sampled':len(pair),'split_first_hit':dict(tags),
                         'cap_minus_source_x_mm':[round(float(np.min([b['x']-a['x'] for a,b in cap]))*1000,4),round(float(np.max([b['x']-a['x'] for a,b in cap]))*1000,4)] if cap else None}
    rec={'summary':summary,'source_hits':src,'split_hits':dst,'rays':points,'note':'first geometric hit; culling/shading may differ from EEVEE visibility'}
    name='fringe_ray_attribution_prior.json' if prior else 'fringe_ray_attribution_faces.json'
    with (out/name).open('x',encoding='utf-8') as stream:
        json.dump(rec,stream,indent=1)
    print(json.dumps(summary),flush=True)
    os._exit(0)


if __name__=='__main__':
    main()
