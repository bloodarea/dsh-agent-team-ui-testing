"""Export just the neck / sternum of each working copy, retaining source IDs.

blender -b --factory-startup --python-exit-code 1 -P <script> -- <blend> <new.npz>
"""
import sys
from pathlib import Path

import bpy
import numpy as np

src, dst = sys.argv[sys.argv.index('--') + 1:]
if Path(dst).exists():
    raise FileExistsError(dst)
bpy.ops.wm.open_mainfile(filepath=str(Path(src).resolve()), load_ui=False, use_scripts=False)
obj, = [o for o in bpy.context.scene.objects if o.type == 'MESH']
m = obj.data
print(src, obj.matrix_world, len(m.vertices), len(m.polygons), flush=True)
print('attributes', [(a.name, a.domain, a.data_type) for a in m.attributes], flush=True)
print('materials', [(a.name, a.use_backface_culling, a.use_backface_culling_shadow) for a in m.materials], flush=True)
assert len(m.polygons) * 3 == len(m.loops)


def field(data, name, n=1, dtype=np.int32):
    buf = np.empty(len(data) * n, dtype=dtype)
    data.foreach_get(name, buf)
    return buf.reshape(-1, n) if n > 1 else buf


co = field(m.vertices, 'co', 3, np.float32)
tri = field(m.loops, 'vertex_index').reshape(-1, 3)
x, y, z = co.T
region = (x > 0.008) & (abs(y) < .043) & (z > .275) & (z < .355)
f = np.flatnonzero(region[tri].any(axis=1))
vid, local = np.unique(tri[f], return_inverse=True)
print('local', len(vid), len(f), 'custom normals', m.has_custom_normals, flush=True)
attr = m.attributes.get('hairtag')
hair = field(attr.data, 'value')[f] if attr else np.zeros(len(f), dtype=np.int32)
mat = field(m.polygons, 'material_index')[f]
uv = field(m.uv_layers.active.data, 'uv', 2, np.float32).reshape(-1, 3, 2)[f]
with Path(dst).open('xb') as fp:
    np.savez(fp, co=co[vid], tri=local.reshape(-1, 3), vid=vid, fid=f, hair=hair,
             mat=mat, uv=uv, src=src, culling=[a.use_backface_culling for a in m.materials])
