#!/usr/bin/env python3
"""R6-04 existing-defect rework. All Blender processes are headless (-b).
Run python -B this_file.py [body|head] [c2|c3].
"""
from __future__ import annotations
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / 'tests/acceptance/evidence/v9/r6/r6-04/existing_rework'
INPUT = ROOT / 'tests/acceptance/evidence/v9/tripo-input'
BLENDER = Path(r'D:\Blender 5.3\blender.exe')
CENTER = (0.0308, -0.0100, 0.4740)
RADIUS = 0.0045
OUTER = 0.009
EPS_AREA = 1e-12


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1048576), b''):
            h.update(block)
    return h.hexdigest()


def dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def worker(asset, channel):
    import bpy
    import bmesh
    import numpy as np
    from mathutils import Vector
    source = INPUT / ('tripo_realistic_body_meshopt.glb' if asset == 'body' else 'tripo_head_meshopt.glb')
    folder = OUT / (asset + '_' + channel)
    folder.mkdir(parents=True, exist_ok=True)
    original_hash = sha(source)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(source))
    obj = max((o for o in bpy.context.scene.objects if o.type == 'MESH'), key=lambda o: len(o.data.vertices))
    mesh = obj.data
    center = np.array(CENTER, dtype=np.float64)
    injection = None
    if asset == 'head':
        # Explicit synthetic reuse only. Add a disconnected collinear triangle near
        # an existing face, not a modification claimed to pre-exist in the source.
        base = mesh.vertices[2455845].co.copy()
        center = np.array(base, dtype=np.float64)
        bm = bmesh.new()
        bm.from_mesh(mesh)
        a = bm.verts.new(base + Vector((0, 0, 0.0002)))
        b = bm.verts.new(base + Vector((0.0001, 0, 0.0002)))
        c = bm.verts.new(base + Vector((0.0002, 0, 0.0002)))
        bm.faces.new((a, b, c))
        bm.to_mesh(mesh)
        bm.free()
        mesh.update()
        injection = {'preexisting': False, 'kind': 'one disconnected collinear triangle', 'three_vertices_offsets_m': [[0,0,0.0002],[0.0001,0,0.0002],[0.0002,0,0.0002]], 'purpose': 'same cleanup pipeline reuse; not genuine source flaw'}

    def snapshot():
        xyz = np.empty((len(mesh.vertices), 3), dtype=np.float64)
        mesh.vertices.foreach_get('co', xyz.ravel())
        area = np.empty(len(mesh.polygons), dtype=np.float64)
        mesh.polygons.foreach_get('area', area)
        cent = np.empty((len(mesh.polygons), 3), dtype=np.float64)
        mesh.polygons.foreach_get('center', cent.ravel())
        edges = np.empty((len(mesh.edges), 2), dtype=np.int32)
        mesh.edges.foreach_get('vertices', edges.ravel())
        loopedge = np.empty(len(mesh.loops), dtype=np.int32)
        mesh.loops.foreach_get('edge_index', loopedge)
        incidence = np.bincount(loopedge, minlength=len(edges))
        face_distance = np.linalg.norm(cent - center, axis=1)
        edge_mid = (xyz[edges[:,0]] + xyz[edges[:,1]]) * .5
        edge_distance = np.linalg.norm(edge_mid - center, axis=1)
        vertex_distance = np.linalg.norm(xyz - center, axis=1)
        # Quantized spatial identities survive index renumbering after dissolve.
        # 1e-9m quantization is below imported GLB precision and is documented.
        def key(point):
            return tuple(int(round(float(x) * 1e9)) for x in point)
        protected_faces = {}
        for i in np.flatnonzero((face_distance > RADIUS) & (face_distance <= OUTER)):
            p = mesh.polygons[int(i)]
            spatial = tuple(sorted(key(xyz[v]) for v in p.vertices))
            protected_faces[spatial] = float(area[i])
        protected_edges = {}
        for i in np.flatnonzero((edge_distance > RADIUS) & (edge_distance <= OUTER)):
            spatial = tuple(sorted((key(xyz[edges[i,0]]), key(xyz[edges[i,1]]))))
            protected_edges[spatial] = int(incidence[i])
        protected_vertices = set(key(xyz[i]) for i in np.flatnonzero((vertex_distance > RADIUS) & (vertex_distance <= OUTER)))
        local_vertices = np.flatnonzero(vertex_distance <= OUTER * 1.5)
        local_edges = np.flatnonzero(edge_distance <= OUTER * 1.5)
        wire = [[xyz[a].tolist(), xyz[b].tolist()] for a,b in edges[local_edges]]
        return {'xyz': xyz, 'area': area, 'centers': cent, 'fd': face_distance, 'pf': protected_faces, 'pe': protected_edges, 'pv': protected_vertices, 'wire': wire,
                'counts': {'vertices': len(mesh.vertices), 'edges': len(mesh.edges), 'faces': len(mesh.polygons), 'local_zero_faces': int(np.count_nonzero((area <= EPS_AREA) & (face_distance <= RADIUS))), 'annulus_zero_faces': int(np.count_nonzero((area <= EPS_AREA) & (face_distance > RADIUS) & (face_distance <= OUTER))), 'global_zero_faces': int(np.count_nonzero(area <= EPS_AREA))}}

    scene = bpy.context.scene
    scene.render.engine = 'BLENDER_WORKBENCH'
    scene.render.resolution_x = 640
    scene.render.resolution_y = 640
    scene.render.resolution_percentage = 100
    scene.display.shading.light = 'STUDIO'
    scene.display.shading.color_type = 'SINGLE'
    scene.display.shading.show_cavity = True
    camera_data = bpy.data.cameras.new('R604_rework_camera')
    camera_data.type = 'ORTHO'
    camera_data.ortho_scale = .018
    camera = bpy.data.objects.new('R604_rework_camera', camera_data)
    scene.collection.objects.link(camera)
    scene.camera = camera
    world_center = obj.matrix_world @ Vector(center.tolist())
    viewdirs = [('front', Vector((0,-1,0))), ('side', Vector((1,0,0))), ('three_quarter', Vector((.7,-.7,.2)).normalized())]
    def render(stage):
        for label, direction in viewdirs:
            camera.location = world_center + direction * .035
            camera.rotation_euler = (world_center - camera.location).to_track_quat('-Z','Y').to_euler()
            scene.render.filepath = str(folder / (stage + '_' + label + '.png'))
            bpy.ops.render.render(write_still=True)

    before = snapshot()
    dump(folder / 'before_wire.json', {'center': center.tolist(), 'half_extent_m': .009, 'edges': before['wire']})
    render('before')
    target_ids = np.flatnonzero((before['area'] <= EPS_AREA) & (before['fd'] <= RADIUS))
    if len(target_ids) == 0:
        raise RuntimeError('No fixed-ROI original degenerate faces: refuse false pass')
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='DESELECT')
    bpy.ops.mesh.select_mode(type='FACE')
    bm = bmesh.from_edit_mesh(mesh)
    bm.faces.ensure_lookup_table()
    for i in target_ids:
        bm.faces[int(i)].select_set(True)
    bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
    started = time.perf_counter()
    if channel == 'c2':
        result = sorted(bpy.ops.mesh.dissolve_degenerate(threshold=1e-5))
        operation = 'bpy.ops.mesh.dissolve_degenerate(threshold=1e-5)'
    else:
        # Direct datablock operation, not bpy.ops: delete exactly scanned collapsed faces.
        # This is a distinct C3 control; any holes are independently measured below.
        selected = [f for f in bm.faces if f.select]
        for face in selected:
            bm.faces.remove(face)
        bmesh.update_edit_mesh(mesh, loop_triangles=True, destructive=True)
        result = ['DIRECT_BMESH_REMOVE', len(selected)]
        operation = 'bmesh faces.remove on scanned zero-area faces (no bpy operator)'
    latency_ms = (time.perf_counter() - started) * 1000
    bpy.ops.object.mode_set(mode='OBJECT')
    mesh.update()
    after = snapshot()
    dump(folder / 'after_wire.json', {'center': center.tolist(), 'half_extent_m': .009, 'edges': after['wire']})
    render('after')
    bf, af, be, ae = before['pf'], after['pf'], before['pe'], after['pe']
    missing_vertices = before['pv'] - after['pv']
    new_zero_faces = sum(1 for k, area in af.items() if area <= EPS_AREA and (k not in bf or bf[k] > EPS_AREA))
    new_boundary = sum(1 for k,n in ae.items() if n == 1 and be.get(k) != 1)
    new_nonmanifold = sum(1 for k,n in ae.items() if n > 2 and be.get(k,0) <= 2)
    protection = {'spatial_quantization_m': 1e-9, 'annulus_m': [RADIUS,OUTER], 'protected_vertex_count_before': len(before['pv']), 'unmatched_protected_vertices': len(missing_vertices), 'missing_protected_face_spatial_keys': len(set(bf)-set(af)), 'new_zero_area_faces': new_zero_faces, 'new_boundary_edges': new_boundary, 'new_nonmanifold_edges': new_nonmanifold,
                  'exact_spatial_match_no_displacement': len(missing_vertices) == 0, 'passed': not missing_vertices and not (set(bf)-set(af)) and new_zero_faces == 0 and new_boundary == 0 and new_nonmanifold == 0}
    # Persist smaller mesh-only editable checkpoint, after textured source/geometry renders.
    for image in list(bpy.data.images):
        bpy.data.images.remove(image, do_unlink=True)
    bpy.context.preferences.filepaths.save_version = 0
    blend = folder / 'repaired.blend'
    bpy.ops.wm.save_as_mainfile(filepath=str(blend), compress=True)
    receipt = {'asset': asset, 'channel': channel, 'status': 'LOCAL_GATE_PASS' if after['counts']['local_zero_faces'] == 0 and protection['passed'] else 'PARTIAL', 'source': str(source.relative_to(ROOT)), 'source_sha256': original_hash, 'source_sha256_after': sha(source), 'source_unchanged': original_hash == sha(source), 'clean_source_import': True, 'input_is_previous_smooth_copy': False, 'controlled_reuse': injection, 'fixed_center_m': center.tolist(), 'check_radius_m': RADIUS, 'area_algorithm': 'Blender MeshPolygon.area, float64 RNA readback', 'area_threshold_m2': EPS_AREA, 'before': before['counts'], 'after': after['counts'], 'selected_faces': len(target_ids), 'operation': operation, 'operator_result': result, 'operator_latency_ms': latency_ms, 'protection': protection, 'blend': str(blend.relative_to(ROOT)), 'blend_sha256': sha(blend), 'view_directions': [list(d) for _,d in viewdirs], 'camera_ortho_scale_m': .018}
    dump(folder / 'result.json', receipt)
    print('R604_REWORK=' + json.dumps(receipt), flush=True)


def main():
    args = sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else sys.argv[1:]
    if args and args[0] == '--worker':
        worker(args[1], args[2])
        return 0
    asset, channel = args[:2]
    folder = OUT / (asset + '_' + channel)
    command = [str(BLENDER), '-b', '--factory-startup', '--python-exit-code', '1', '--python', str(Path(__file__).resolve()), '--', '--worker', asset, channel]
    proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=900)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'worker.log').write_text(proc.stdout + '\nSTDERR\n' + proc.stderr, encoding='utf-8')
    if proc.returncode:
        print(proc.stdout[-2000:], proc.stderr[-3000:])
        return 1
    result = json.loads((folder / 'result.json').read_text(encoding='utf-8'))
    center = result['fixed_center_m']
    code = "import bpy,json,math; m=max((o.data for o in bpy.data.objects if o.type=='MESH'),key=lambda x:len(x.vertices)); c=" + repr(center) + "; print('R604_READ='+json.dumps({'vertices':len(m.vertices),'faces':len(m.polygons),'local_zero_faces':sum(1 for p in m.polygons if p.area<=1e-12 and math.dist(p.center,c)<=.0045)}))"
    before_hash = sha(ROOT / result['blend'])
    reopened = subprocess.run([str(BLENDER), '-b', str(ROOT / result['blend']), '--python-expr', code], cwd=ROOT, capture_output=True, text=True, timeout=900)
    line = next((x[len('R604_READ='):] for x in reopened.stdout.splitlines() if x.startswith('R604_READ=')), None)
    receipt = {'returncode': reopened.returncode, 'metrics': json.loads(line) if line else None, 'file_sha256_before': before_hash, 'file_sha256_after': sha(ROOT / result['blend'])}
    receipt['passed'] = reopened.returncode == 0 and receipt['metrics'] is not None and receipt['metrics']['local_zero_faces'] == 0 and receipt['file_sha256_before'] == receipt['file_sha256_after']
    result['save_reopen'] = receipt
    result['status'] = 'PASS' if result['status'] == 'LOCAL_GATE_PASS' and receipt['passed'] else 'PARTIAL'
    dump(folder / 'result.json', result)
    print(json.dumps(result, indent=2))
    return 0 if result['status'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
