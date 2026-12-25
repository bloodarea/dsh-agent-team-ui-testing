"""Apply join_restore edits to v3 without building a second full-sized BMesh.

blender -t 3 -b --factory-startup --python-exit-code 1 -P <script> -- <v3.blend> <patch.npz> <new-dir>
"""
import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np

V3 = '0cfcd8377cc813d0afc50f0f3ee04b9a22f7a4d790e9f41bc6ec3525e5adc696'


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as fp:
        for block in iter(lambda: fp.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def field(data, name, n=1, dtype=np.int32):
    buf = np.empty(len(data) * n, dtype=dtype)
    data.foreach_get(name, buf)
    return buf.reshape(-1, n) if n > 1 else buf


def check_area(mesh):
    co = field(mesh.vertices, 'co', 3, np.float32)
    t = field(mesh.loops, 'vertex_index').reshape(-1, 3)
    bad = []
    for start in range(0, len(t), 100000):
        p = co[t[start:start + 100000]]
        n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
        bad.extend((np.flatnonzero(np.linalg.norm(n, axis=1) < 2e-14) + start).tolist())
    print('Near-zero area faces', len(bad), bad[:10], t[bad[:10]], co[t[bad[:10]]], flush=True)
    return bad


def repair_sliver(mesh, bad):
    # The one pre-existing collinear triangle on the back of the skirt is
    # outside both patches. Move its middle point in the local tangent plane.
    face, = bad
    assert face == 2186654
    ids = list(mesh.polygons[face].vertices)
    p = np.array([mesh.vertices[i].co[:] for i in ids])
    assert np.allclose(p[:, 0], -.125) and np.allclose(p[:, 2], -.18408203)
    i, j, k = np.argsort(p[:, 1])
    tangent = p[k] - p[i]
    t = field(mesh.loops, 'vertex_index').reshape(-1, 3)
    neighbours = np.flatnonzero((t == ids[j]).any(1))
    normals = np.array([mesh.polygons[f].normal[:] for f in neighbours if f != face])
    side = np.cross(normals.mean(0), tangent)
    assert np.linalg.norm(side) > 1e-10
    mesh.vertices[ids[j]].co = p[j] + side / np.linalg.norm(side) * 4e-6
    mesh.update()
    return {'face': face, 'vertex': ids[j], 'before': p[j].tolist(),
            'after': list(mesh.vertices[ids[j]].co)}


def build(m, p):
    nv, nf = len(m.vertices), len(m.polygons)
    assert nf == 7768038 and len(m.loops) == 3 * nf
    keep_v, keep_f = np.ones(nv, bool), np.ones(nf, bool)
    keep_v[p['drop']] = False
    keep_f[p['erase']] = False
    nva = int(keep_v.sum())
    new_nv = nva + len(p['append'])
    new_nf = int(keep_f.sum()) + len(p['faces'])
    mesh = bpy.data.meshes.new('R7AnimeJoined')
    for mat in m.materials:
        mesh.materials.append(mat)
    mesh.vertices.add(new_nv)
    mesh.loops.add(new_nf * 3)
    mesh.polygons.add(new_nf)
    co = field(m.vertices, 'co', 3, np.float32)
    co[p['move']] = p['moved']
    mesh.vertices.foreach_set('co', np.vstack((co[keep_v], p['append'])).ravel())
    del co
    ids = np.full(nv, -1, np.int32)
    ids[keep_v] = np.arange(nva, dtype=np.int32)
    added = p['faces']
    new_tri = np.where(added >= 0, ids[added], nva - 1 - added).astype(np.int32)
    tri = field(m.loops, 'vertex_index').reshape(-1, 3)
    tris = np.vstack([ids[tri[keep_f]], new_tri])
    assert tris.min() == 0 and tris.max() == new_nv - 1
    mesh.loops.foreach_set('vertex_index', tris.ravel())
    mesh.polygons.foreach_set('loop_start', np.arange(0, 3 * new_nf, 3, dtype=np.int32))
    # Clear compressed custom normals only on changed fans; elsewhere preserve
    # original corner order and authored values, including all facial surfaces.
    reset = np.zeros(nv, bool)
    reset[tri[~keep_f]] = True
    reset = reset[tri].any(1)[keep_f]
    del tri, tris
    mesh.update(calc_edges=True)
    print('Rebuilt', new_nv, new_nf, len(mesh.edges), flush=True)
    for key, dtype, default in [('material_index', np.int32, 0), ('use_smooth', bool, True)]:
        values = field(m.polygons, key, 1, dtype)
        mesh.polygons.foreach_set(key, np.r_[values[keep_f], np.full(len(added), default, dtype)])
    tag = mesh.attributes.new('hairtag', 'INT', 'FACE')
    hair = field(m.attributes['hairtag'].data, 'value')
    tag.data.foreach_set('value', np.r_[hair[keep_f], np.zeros(len(added), np.int32)])
    layer = mesh.uv_layers.new(name=m.uv_layers.active.name, do_init=False)
    uv = field(m.uv_layers.active.data, 'uv', 2, np.float32).reshape(-1, 6)
    layer.data.foreach_set('uv', np.vstack([uv[keep_f], p['uv'].astype(np.float32).reshape(-1, 6)]).ravel())
    del uv
    normals = field(m.attributes['custom_normal'].data, 'value', 2, np.int16).reshape(-1, 6)[keep_f]
    normals[reset] = 0
    layer = mesh.attributes.new('custom_normal', 'INT16_2D', 'CORNER')
    layer.data.foreach_set('value', np.vstack([normals, np.zeros((len(added), 6), np.int16)]).ravel())
    mesh.update()
    return mesh


def main(src, patch, out):
    assert digest(src) == V3
    p = dict(np.load(patch))
    out.mkdir(parents=True, exist_ok=False)
    bpy.ops.wm.open_mainfile(filepath=str(src.resolve()), load_ui=False, use_scripts=False)
    obj, = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    old = obj.data
    mesh = build(old, p)
    obj.data = mesh
    bpy.data.meshes.remove(old)
    mesh.name = 'R7AnimeMergedMesh'
    bad = check_area(mesh)
    sliver = repair_sliver(mesh, bad) if bad else None
    bad = check_area(mesh)
    assert not bad
    # Every loop references one edge. The patch generator also checks ordered
    # edges by vertex pair on the replacement and its retained one-ring.
    incidence = np.bincount(field(mesh.loops, 'edge_index'), minlength=len(mesh.edges))
    assert np.all(incidence == 2), np.unique(incidence, return_counts=True)
    result = out / 'merged.blend'
    bpy.ops.wm.save_as_mainfile(filepath=str(result), compress=True)
    report = json.loads(str(p['stats']))
    report.update(baseSha256=V3, patchSha256=digest(patch), sha256=digest(result), sliver=sliver,
                  vertices=len(mesh.vertices), faces=len(mesh.polygons), edges=len(mesh.edges), nearZeroArea=bad,
                  indexOpen=int((incidence == 1).sum()), indexNonManifold=int((incidence > 2).sum()))
    with (out / 'restore.json').open('x', encoding='utf8') as fp:
        json.dump(report, fp, indent=2)
    print(report, flush=True)


if __name__ == '__main__':
    main(*map(Path, sys.argv[sys.argv.index('--') + 1:]))
