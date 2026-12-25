"""Read-only offline R7-05 regression (Python + NumPy + SciPy, repository root).

    python -B tests/acceptance/v9/r7/r7_05_rework.py
    python -B tests/acceptance/v9/r7/r7_05_rework.py --record rework-regression.json

Default: JSON to stdout. --record also creates a NEW receipt under r7-05;
choose a different rework-*.json name for subsequent snapshots. No Blender,
rendering, asset acceptance, or writes by the R7-03 report generators.
"""
import argparse
import ast
from contextlib import redirect_stdout
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import importlib.util
import io
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from types import ModuleType, SimpleNamespace as NS
from unittest.mock import patch

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
EVID = ROOT / 'tests/acceptance/evidence/v9/r7'
SCENES = ('dorm-interior', 'dorm-building', 'classroom', 'canteen',
          'sports-field', 'teaching-building')
REPAIRS = {'P19': ('canteen', 14), 'P22': ('sports-field', 19),
           'P23': ('sports-field', 10), 'P25': ('sports-field', 4)}


def require(ok, reason):
    if not ok:
        raise AssertionError(reason)


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def relative(path):
    return path.relative_to(ROOT).as_posix()


def fingerprints(paths):
    return {relative(p): sha(p) for p in sorted(set(paths))}


def unchanged(before):
    return [p for p, digest in before.items()
            if not (ROOT / p).is_file() or sha(ROOT / p) != digest]


def run_script(script, *markers, args=()):
    cmd = [sys.executable, '-B', relative(script), *args]
    result = subprocess.run(cmd, cwd=ROOT, timeout=90, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            encoding='utf-8', errors='replace',
                            env=dict(os.environ, PYTHONIOENCODING='utf-8',
                                     PYTHONDONTWRITEBYTECODE='1'))
    log = result.stdout.strip()
    require(result.returncode == 0, f'{cmd}: exit {result.returncode}: {log}')
    for marker in markers:
        require(marker in log, f'{cmd}: missing {marker}: {log}')
    return {'argv': cmd[1:], 'exitCode': result.returncode, 'output': log.splitlines()}


def helpers(script, names, **bindings):
    """Use the original function bodies, not the unconditional Blender main() calls."""
    path = HERE / f'{script}.py'
    tree = ast.parse(path.read_bytes(), filename=str(path))
    tree.body = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef))
                 and node.name in names]
    require({n.name for n in tree.body} == set(names), f'{script}: missing helper in {names}')
    exec(compile(tree, str(path), 'exec'), bindings)
    return NS(**{n: bindings[n] for n in names})


def panel_check():
    import r7_03_panels_judge as judge
    import r7_03_report as report
    import r7_05_neg as guard
    C = report.C
    source = judge.build()
    require(source == report.load_panel_instances(), 'stale panels-instances.json')
    decisions = {p['panelId']: p for p in source['panels']}
    require(len(source['panels']) == 4 and decisions.keys() == REPAIRS.keys(), 'decision IDs')
    summary = judge.load(report.EVID / 'summary.json')
    require(not guard.check_tol(summary['tolerances']), 'summary tolerances')
    require([r['scene'] for r in summary['scenes']] == list(SCENES), 'scene coverage')
    probe = helpers('r7_03_panels', ('fix_panel_map', 'panel_aggregate', 'union_aabb',
                                     'assembly_members'))
    scenes, ids, repaired = {}, [], {}
    for stored in summary['scenes']:
        scene = stored['scene']
        row = report.scene_report(scene, decisions)
        # Ignore the workspace-dependent absolute paths, not the measurements.
        replay = json.loads(json.dumps(row))
        replay.pop('evidence')
        require(replay == {k: v for k, v in stored.items() if k != 'evidence'},
                f'{scene}: summary disagrees with raw measurements')
        require(row['verdict'] == 'PASS', f"{scene}: {row['verdictReasons']}")
        fixed = report.load(scene, 'fixed')
        dims = fixed['objectDims']
        floor = fixed['floor']['object']
        require(floor in dims and not guard.check_anchors(floor, [n for n in dims if C.is_structure(n)]),
                f'{scene}: missing anchors')
        objects = NS(objects=[NS(type='MESH', name=name) for name in dims])
        panels = C.panel_aggregates(objects, dims, C.scene_panel_rows(scene))
        require(panels == fixed['panels'], f'{scene}: panel prefix, bbox or R4 mismatch')
        confirmed = row['panels']['fixed']
        require(all(p['referenceStatus'] == 'confirmed' and p['matchedObjectCount'] > 0
                    and p['within10pct'] is True for p in confirmed), f'{scene}: unconfirmed/scale')
        panel_ids = [p['panelId'] for p in confirmed]
        ids.extend(panel_ids)
        fix = report.load_fix(scene)
        require(len(fix['repairs']) == row['repair']['repairCount'], f'{scene}: repairs')
        structure = row['structuralVerdict']
        scenes[scene] = {'verdict': row['verdict'], 'panels': panel_ids,
                         'repairs': len(fix['repairs']), 'closed': len(row['defectClosingTable']),
                         'clearance_m': fixed['passage']['maxContinuousClearance_m'],
                         'maxRelativeError': row['panels']['worstRelativeError'],
                         'newClashes': len(structure['clashesIntroduced']),
                         **{k: [len(structure[t][k]) for t in ('baseline', 'fixed')]
                            for k in ('floating', 'sunk')}}
        for pid in set(panel_ids) & REPAIRS.keys():
            dec = decisions[pid]
            records = [dict(name=n, aabbWorld=d['aabb'],
                            center=[(a+b)/2 for a, b in zip(*d['aabb'])]) for n, d in dims.items()]
            hits, bounds = probe.panel_aggregate(records, dec['instance']['prefixes'])
            members = probe.assembly_members(records, bounds, {r['name'] for r in hits},
                                             probe.fix_panel_map(fix)[pid])
            require(dec['scene'] == scene and (scene, len(members)) == REPAIRS[pid]
                    and members == sorted(d['object'] for d in dec['dimensionTable'])
                    and dec['judgment'] == 'confirmed_after_repair' and dec['repairedBy'],
                    f'{pid}: assembly or repair mismatch')
            for view in ('Scene', 'Marked', 'Isolated'):
                path = report.EVID / scene / 'panels' / f'{pid}_{view.lower()}.png'
                require(relative(path) == dec['evidence']['closeup' + view] and path.stat().st_size,
                        f'{pid}: missing closeup reference {view}')
            repaired[pid] = {'members': len(members), 'defects': dec['repairedBy'],
                             'previous': dec['previousReferenceStatus'],
                             'final': dec['finalReferenceStatus']}
    require(sorted(ids) == [f'P{i:02d}' for i in range(1, 31)], 'missing or duplicate panel')
    counts = {'scenes': len(scenes), 'pass': len(scenes), 'passWithPending': 0, 'fail': 0,
              'panelsDecided': len(decisions), 'panelsConfirmed': len(repaired),
              'panelsStillPending': 0, 'repairsApplied': sum(s['repairs'] for s in scenes.values()),
              'defectsClosed': sum(s['closed'] for s in scenes.values())}
    for k in ('floating', 'sunk'):
        for i, tag in enumerate(('Before', 'After')):
            counts[k + tag] = sum(s[k][i] for s in scenes.values())
    require(counts == summary['counts'] and counts['repairsApplied'] == 34
            and counts['defectsClosed'] == 24 and counts['floatingBefore'] == 359
            and counts['sunkBefore'] == 4, f'scene totals mismatch: {counts}')
    require(summary['panelInstances']['stillPending'] == [] and
            summary['panelInstances']['confirmed'] == summary['panelInstances']['decided'] == 4,
            'panel decision totals')
    return {'counts': counts, 'confirmedPanels': len(ids), 'scenes': scenes, 'repairs': repaired,
            'inputSha256': {relative(p): sha(p) for p in (report.EVID / 'summary.json',
                                                         report.EVID / 'panels-instances.json')}}


def negatives():
    import r7_03_report as report
    import r7_05_neg as guard
    # The historical Blender cases are inputs to the current guards, NOT new measurements.
    path = ROOT / 'tests/acceptance/runs/v9-r7-05/neg/neg.json'
    cases = json.loads(path.read_bytes())['cases']
    results = {}
    for name, expected in [('normal_untouched', []),
                           ('no_floor', ['anchor_no_floor', 'anchor_no_structure']),
                           ('tol_tampered', ['tol_not_a_share', 'tol_not_a_share'])]:
        c = cases[name]
        errors = (guard.check_anchors(c['floor']['object'], c['structureNames'])
                  + guard.check_tol(c['tolerances']))
        require(errors == c['guard'] and [e.split(':')[0] for e in errors] == expected,
                f'{name}: guard mismatch {errors}')
        results[name] = errors
    # Remove the decisions in memory; new code must not silently accept the old 4+2 state.
    pending = {n: report.scene_report(n)['verdict'] for n in ('canteen', 'sports-field')}
    require(all(v == 'PASS_WITH_PENDING' for v in pending.values()), f'pending leak {pending}')
    return {'historicalInput': relative(path), 'sha256': sha(path), 'guardReplay': results,
            'withoutPanelDecisions': pending}


def anime_helpers():
    import numpy as np
    merge = helpers('r7_01_anime_merge_fix', ('hair_shells', 'find_biggest_white_square'), np=np)
    verify = helpers('r7_01_anime_fix_verify', ('union_find_components',), np=np)
    selfx = helpers('r7_01_anime_fix_selfx', ('union_find_components',), np=np)
    tri = np.array([[0, 1, 2], [2, 1, 3], [3, 4, 5], [5, 4, 6]])
    _, lab, shells = merge.hair_shells(np.array([[2]*3]*3 + [[1]*3]), tri)
    require(shells == 2 and lab.tolist() == [0, 0, 1, -1], 'hair boundary classification')
    for name, edges, want in [('shared', [[0, 1], [1, 2], [2, 3]], 1),
                              ('split', [[0, 1], [2, 3]], 2)]:
        for mod in (verify, selfx):
            labels, *_, converged = mod.union_find_components(4, edges)
            require(converged and len(set(labels)) == want, f'{name}: component census')
    mask = np.zeros((8, 8), bool)
    mask[1:4, 4:7] = True
    tex = NS(white_mask=lambda stride: (mask, stride))
    square = merge.find_biggest_white_square(tex, (0.5, 0.5), 1)[0]
    mask[:] = False
    require(square == (4, 1, 3) and merge.find_biggest_white_square(tex, (0.5, 0.5), 1)[0] is None,
            'white UV island / no-island control')
    pose = helpers('r7_01_anime_fix_needleproof', ('smoothstep', 'posed_coords'), np=np)
    co = np.array([[0., 0., 0.], [0., 0., 0.5], [0., 0., 1.]])
    moved = pose.posed_coords(co, dict(kind='shrug', z_lo=0., z_hi=1., dz=0.01))
    require(np.allclose(moved[:, 2], [0.01, 0.505, 1.]), 'shrug falloff')
    return {'hairShells': shells, 'sharedVsSplitComponents': [1, 2], 'whiteSquare': square,
            'noWhiteSquareRejected': True, 'shrugZ': moved[:, 2].astype(float).round(4).tolist()}


def join_bridge():
    import numpy as np
    import r7_01_anime_join_restore as restore

    def section(n, z):
        t = np.arange(n) * (2*np.pi/n)
        xy = restore.AXIS + .015 * np.column_stack((np.cos(t), np.sin(t)))
        return np.column_stack((xy, np.full(n, z)))

    co = np.vstack([section(7, .320), section(11, .330)])
    lo, hi = np.arange(7), np.arange(7, 18)
    tri = restore.bridge(np.roll(lo, 2), np.roll(hi, -3), co)
    border = restore.rim(tri)
    expected = {(v, w) for ring in (lo, hi[::-1]) for v, w in zip(ring, np.roll(ring, -1))}
    require(len(tri) == 18 and set(map(tuple, border)) == expected, 'bridge rim correspondence')
    require(restore.inward(co[tri]) == 0 and restore.inward(co[tri[:, ::-1]]) == len(tri),
            'bridge winding discrimination')
    try:
        restore.bridge(lo[::-1], hi, co)
    except AssertionError:
        pass
    else:
        raise AssertionError('accepted reversed input rim')
    return {'lengths': [7, 11], 'faces': len(tri), 'rimEdges': len(border),
            'inward': 0, 'inwardWhenReversed': len(tri), 'reversedRimRejected': True}


def frame_helpers(annotation_present):
    import numpy as np
    import r7_02_real_frame as frame

    ring = np.arange(4, dtype=np.int32)
    co = np.array([[0., 0., 0.], [.01, 0., 0.], [.01, .01, 0.],
                   [0., .01, 0.], [.005, .005, .01]])
    body = np.array([(i, (i+1) % 4, 4) for i in ring])
    rim = frame.census(body, len(co))
    cycles = list(frame.cycles(rim))
    require(len(cycles) == 1 and set(cycles[0]) == set(ring), 'frame rim loop')
    conflict = np.zeros((4, 4), bool)
    conflict[0, 2] = conflict[2, 0] = True
    cap = frame.fill(ring, co, conflict)
    require(len(cap) == 2 and set(map(tuple, np.sort(cap, axis=1))) == {(0, 1, 3), (1, 2, 3)},
            'forbidden diagonal was reused')
    require(len(frame.census(np.vstack([body, cap[:, ::-1]]), len(co))) == 0,
            'cap did not close ring')

    def rejected(fn, reason):
        try:
            fn()
        except ValueError as exc:
            require(reason in str(exc), str(exc))
            return str(exc)
        raise AssertionError('not rejected: ' + reason)

    conflict[1, 3] = conflict[3, 1] = True
    failures = [rejected(lambda: frame.fill(ring, co, conflict), 'colliding diagonal'),
                rejected(lambda: list(frame.cycles(rim[:-1])), 'pinch or loose end'),
                rejected(lambda: frame.census(np.vstack([body, body[:2]]), len(co)), 'nonmanifold')]
    ids = np.array([2, 3, 7], dtype='<i4')
    annotation = dict(source_sha256='source', ranges=[[2, 2], [7, 1]], faces=3, source_faces=10,
                      ids_sha256=hashlib.sha256(ids).hexdigest())
    with patch.object(frame, 'MASK', NS(read_text=lambda **_: json.dumps(annotation))):
        actual, _ = frame.selection('source')
        require(np.array_equal(actual, ids), 'annotation expansion')
        failures.append(rejected(lambda: frame.selection('wrong'), 'different source mesh'))
        for key, value in [('ids_sha256', 'stale'), ('faces', 4), ('ranges', [[2, 2], [3, 1]])]:
            with patch.dict(annotation, {key: value}):
                failures.append(rejected(lambda: frame.selection('source'), 'invalid frame face mapping'))
    details = {'source': 'synthetic NumPy ring and annotation', 'capFaces': len(cap),
               'openEdgesAfter': 0, 'rejections': failures,
               'assetAnnotation': 'not available at run time'}
    details['doubleClosure'] = frame_double_closure(frame)
    require(frame.MASK.is_file() == annotation_present, 'annotation appeared or disappeared during snapshot')
    if annotation_present:
        data = json.loads(frame.MASK.read_text(encoding='utf-8'))
        mapped, _ = frame.selection(data['source_sha256'])
        details['assetAnnotation'] = {'sourceSha256Declared': data['source_sha256'],
                                      'annotationSha256': sha(frame.MASK), 'mappedFaces': len(mapped),
                                      'status': 'internal annotation integrity only; mesh not read'}
    return details


def frame_double_closure(frame):
    import numpy as np

    # Five disjoint closed bipyramids with the five annotated contact lengths.
    # Each has one frame half and one mother half. Real asset face IDs are not used.
    co, tri, slots, frame_ids, mother_ids, contacts = [], [], [], [], [], {}
    for n, y in zip((73, 87, 130, 323, 411), (-.06, .06, -.02, 0., .02)):
        ring = np.arange(n) * (2*np.pi/n)
        first = len(co)
        co.extend(np.column_stack((.006*np.cos(ring), y + .006*np.sin(ring), np.zeros(n))))
        co.extend([(0., y, .008), (0., y, -.008)])
        f = len(tri)
        for i in range(n):
            a, b = first + i, first + (i+1) % n
            tri.append((a, b, first+n))
            frame_ids.append(len(tri)-1)
            slots.append(3)
            tri.append((b, a, first+n+1))
            mother_ids.append(len(tri)-1)
            slots.append(1)
        patch_name = 'skin' if abs(y) < .026 else ('hair_left' if y < 0 else 'hair_right')
        contacts[str(n)] = {'patch': patch_name, 'frame_sample_faces': [f], 'mother_sample_faces': [f+1]}
    co, tri = np.asarray(co, np.float32), np.asarray(tri, np.int32)
    frame_ids, mother_ids = np.array(frame_ids), np.array(mother_ids)
    uv = np.tile(np.array([[.15, .25], [.35, .45]], np.float32), (len(tri)//2, 1))
    uv = np.repeat(uv, 3, axis=0)
    mi = np.array(slots, np.int32)
    after_eye = np.vstack([co, [[.2, .2, .2]]]).astype(np.float32)
    annotation = dict(source_faces=len(tri), source_vertices=len(co), contacts=contacts)
    extra, caps, cap_uv, cap_mi, lab, rows = frame.double_closure(
        co, tri, uv, mi, frame_ids, annotation, np.array([], np.int32), after_eye)
    combined = np.vstack([after_eye, extra])
    frame_cap, mother_cap = caps[lab == frame.FRAME], caps[lab != frame.FRAME]
    require(len(extra) == sum(int(n) for n in contacts) and len(rows) == 5,
            'one inset ring per source contact')
    require(np.all(mother_cap.max(axis=1) >= len(after_eye)) and np.all(frame_cap < len(co)),
            'mother cap reused frame triangles or source only indices')
    for faces in (np.vstack([tri[frame_ids], frame_cap]), np.vstack([tri[mother_ids], mother_cap])):
        require(len(frame.census(faces, len(combined))) == 0 and
                len(np.unique(np.sort(faces, axis=1), axis=0)) == len(faces), 'two-sided closure')
        edges = frame.edges(faces)
        require(len(np.unique(edges, axis=0)) == len(edges), 'inconsistent oriented edge')
    require(np.allclose(cap_uv.reshape(-1, 3, 2)[lab == frame.FRAME], [.15, .25]) and
            np.allclose(cap_uv.reshape(-1, 3, 2)[lab != frame.FRAME], [.35, .45]) and
            np.all(cap_mi[lab == frame.FRAME] == 3) and np.all(cap_mi[lab != frame.FRAME] == 1),
            'closure UV/material borrowed from wrong source side')
    require(all(r['mother_inset_mm'] == .06 and r['mother_min_area_mm2'] > 0 for r in rows),
            'invalid inset or closure area')
    try:
        frame.double_closure(co, tri, uv, mi, frame_ids, dict(annotation, source_faces=1),
                             np.array([], np.int32), after_eye)
    except ValueError as exc:
        require('unexpected source dimensions' in str(exc), str(exc))
    else:
        raise AssertionError('accepted wrong source dimensions')
    return {'syntheticContacts': sorted(map(int, contacts)), 'frameCapFaces': len(frame_cap),
            'motherCapFaces': len(mother_cap), 'insetVertices': len(extra), 'openEdgesEach': [0, 0],
            'distinctUVAndMaterials': True, 'wrongSourceDimensionsRejected': True}


def eye_patches():
    import numpy as np
    import r7_02_carve as carve
    import r7_02_split as split
    import r7_02_anime_caps as caps
    driver = helpers('r7_02_anime_driver', ('build_glasses_gated', 'close_eye_holes'),
                     _ORIG_BUILD_GLASSES=carve.build_glasses, L=carve.L, caps=caps, json=json)
    # Two closed 64-spoke bipyramids; front faces stand in for painted patches.
    spec = dict(head_height_m=.15, surface_grid_cell_m=.0004, surface_grid_span_m=.028,
                sides={}, _surface={})
    coords, faces = [], []
    for side, y in [('L', -.022), ('R', .022)]:
        spec['sides'][side] = dict(iris_center=[0., y, 0.], surface_x_at_axis=0.,
                                   surface_normal=[1., 0., 0.], patch_half_w_m=.01, patch_half_h_m=.01)
        spec['_surface'][side] = {'surf': lambda dy, dz, radius: 0.}
        k = len(coords)
        coords.extend([(0., y, 0.), (-.025, y, 0.)])
        for i, t in enumerate(np.arange(64)*np.pi/32):
            coords.append((0., y+.006*np.cos(t), .006*np.sin(t)))
            a, b = k+2+i, k+2+(i+1)%64
            faces.extend([(k, a, b), (k+1, b, a)])
    co, tri = np.array(coords), np.array(faces, dtype=np.int32)
    uv = np.arange(tri.size*2, dtype=float).reshape(-1, 2)/(tri.size*2)
    slots = np.arange(len(tri)) % 3
    lab = np.zeros(len(tri), np.int8)
    part = {'landmarks': dict(head_height=.15, chin_z=.345, z_min=-.5, z_max=.495)}
    out = {}
    for tag in ('realistic', 'anime'):
        opts = {} if tag == 'realistic' else {'rules': HERE / 'r7_02_rules_anime.json'}
        rules = split.rules_for(part, opts)
        closer = driver.close_eye_holes if tag == 'anime' else carve.close_eye_holes
        with patch.object(carve, 'close_eye_holes', closer):
            new_co, skin, _, _, _, patches, stats = carve.cut_eye_patches(co, tri, uv, slots, lab, spec, rules)
        if tag == 'anime':
            require(stats['cap_loop_detail'][0]['collar_loops'] == 2 and stats['cap_faces'] == 384,
                    'anime: missing recessed collars')
            require(all(np.array_equal(a, b) for a, b in zip(caps.compact_adjacency(tri, len(co)),
                                                             carve.L.face_adjacency(tri, len(co)))),
                    'anime: compact adjacency changed CSR')
        else:
            require(stats['cap_faces'] == 128 and np.allclose(new_co[-2:, 0], -.008), 'deep fans')
        require(stats['eye_faces_split_out'] == 128
                and stats['skin_open_edges_after'] == stats['skin_nonmanifold_after'] == 0
                and len(np.unique(np.sort(skin, axis=1), axis=0)) == len(skin), f'{tag}: closure')
        for side, first in [('L', 0), ('R', 128)]:
            p = patches[side]
            ids = np.arange(first, first+128, 2)
            require(np.array_equal(p['face_ids'], ids) and np.array_equal(p['tris'], tri[ids])
                    and np.array_equal(p['mi'], slots[ids])
                    and np.array_equal(p['uvs'], uv.reshape(-1, 3, 2)[ids].reshape(-1, 2)),
                    f'{tag}/{side}: changed source patch')
        frame, tris, rec = driver.build_glasses_gated(spec, rules)
        if tag == 'anime':
            require(frame is None and tris is None and rec['removed_from_inventory'] and rec['why'],
                    'anime: no-frame rule not applied')
        else:
            census = carve.edge_census(tris, np.ones(len(tris), bool), len(frame))
            require(rec['built'] and census['open_edges'] == census['nonmanifold_edges'] == 0
                    and all(rec[s]['frame_is_in_front_of_face'] for s in ('L', 'R')), 'frame build')
        out[tag] = {'splitFaces': stats['eye_faces_split_out'], 'capFaces': stats['cap_faces'],
                    'open': stats['skin_open_edges_after'], 'nonmanifold': stats['skin_nonmanifold_after'],
                    'frameBuilt': rec['built']}
    try:
        carve.cut_eye_patches(co, tri, uv, slots, lab+1, spec, rules)
    except RuntimeError as e:
        require('eye patch selection too small' in str(e), str(e))
        out['emptySkinRejected'] = str(e)
    else:
        raise AssertionError('empty skin not rejected')
    return out


def neck_control():
    import numpy as np
    import r7_02_verify as verify
    # Connected strip, broken strip, and connected strip bypassing the neck core.
    co = np.array([[x, 0., z] for z in (.04, .02, -.02, -.06, -.10, -.12) for x in (0., .01)])
    tri = np.array([[i, i+1, i+2] for i in range(len(co)-2)], dtype=np.int64)
    result = {}
    for name, faces, offset in [('intact', tri, 0.), ('cut', np.delete(tri, 4, axis=0), 0.),
                                ('bypass', tri, .1)]:
        r = verify.skin_f_metrics(faces, co, len(co), 0., axis_xy=np.array([offset, 0.]))
        require(r['pass'] == (name == 'intact') and r['a_b_same_component'] == (name != 'cut'),
                f'{name}: wrong neck-path verdict')
        result[name] = {'pass': r['pass'], 'components': r['components'], 'path': r['path'] is not None}
    return result


def past_failures():
    """Frozen, known-bad historical inputs, never the new candidates."""
    import r7_02_report as report
    rejected = {}
    tree = ast.parse((HERE / 'r7_02_report.py').read_bytes())
    main = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'main')
    verdict = next(node for node in main.body if isinstance(node, ast.FunctionDef) and node.name == 'verdict')
    code = compile(ast.Module(body=[verdict], type_ignores=[]), 'r7_02_report.py:main.verdict', 'exec')
    for tag in ('realistic', 'anime'):
        files = [EVID / 'r7-02' / tag / f'r7_02_{s}.json' for s in ('verify', 'split', 'validity', 'freeze')]
        verify, split, valid, freeze = map(report.load, files)
        failures = report.part_failures(verify['checks'], tag, split, valid)
        expected = {'C:CLOTHING replace outside_pass failed'}
        if tag == 'anime':
            expected.update(['C:HAIR replace outside_pass failed', 'A:SKIN invalid or missing geometry'])
        else:
            expected.update(f'A:{n} inventory mismatch' for n in ('EYE_L', 'EYE_R', 'GLASSES', 'SKIN'))
        require(expected.issubset(failures), f'{tag}: missing known failure(s): {expected-set(failures)}')
        require('sha256' not in valid, 'expected historical validity without hash')
        bindings = dict(part_failures=report.part_failures, C=verify['checks'], a=NS(tag=tag),
                        spl=split, val=valid, vfy=verify, frz=freeze,
                        skin=verify['checks']['F_skin'])
        exec(code, bindings)
        report_failures = bindings['verdict']()
        require(set(failures).issubset(report_failures) and
                'A:stale or missing verification/validity/provenance' in report_failures,
                f'{tag}: full verdict did not reject old evidence')
        rejected[tag] = {'partFailures': failures, 'validitySha256': 'missing',
                         'fullVerdictFailures': report_failures,
                         'skinZeroAreaFaces': valid['objects']['SKIN']['zero_area_faces'],
                         'sha256': {relative(p): sha(p) for p in files}}
    return rejected


def injected_failures():
    import r7_02_report as report
    parts = ('HAIR', 'CLOTHING', 'SHOES', 'ORNAMENT', 'EYE_L', 'EYE_R', 'GLASSES')
    checks = {'A_inventory': {}, 'C_hide_replace_reassemble': {}, 'G_negative_control': {}}
    split = {'root': 'root', 'parts': {}}
    valid = {'objects': {}}
    for name in (*parts, 'SKIN'):
        part = dict(faces=4, materials=['base'], origin_world=[0, 0, 0], parent=split['root'])
        split['parts'][name] = part
        checks['A_inventory'][name] = deepcopy(part)
        valid['objects'][name] = dict(faces=4, index_in_range=True, material_index_ok=True,
                                      loop_total_ok=True, duplicate_faces=0, degenerate_faces=0,
                                      nonfinite_co=0, zero_area_faces=0)
        if name != 'SKIN':
            checks['G_negative_control'][name] = {'exceeds_threshold': True}
            checks['C_hide_replace_reassemble'][name] = {
                'hide': dict(outside_pass=True, inside_changed=True),
                'replace': dict(outside_pass=True, inside_changed=True, materials_restored=True),
                'reassemble': {'pass': True}}
    def failures():
        return report.part_failures(checks, 'realistic', split, valid)

    require(not failures(), f'clean synthetic control rejected: {failures()}')
    entry = checks['C_hide_replace_reassemble']['EYE_L']
    tests = [(entry['reassemble'], 'pass', False, 'C:EYE_L reassembly exceeds frozen threshold'),
             (entry['replace'], 'outside_pass', False, 'C:EYE_L replace outside_pass failed'),
             (entry['replace'], 'materials_restored', False, 'C:EYE_L material restoration failed'),
             (entry['hide'], 'inside_changed', False, 'C:EYE_L hide inside_changed failed'),
             (checks['A_inventory']['EYE_L'], 'faces', 3, 'A:EYE_L inventory mismatch'),
             (valid['objects']['SKIN'], 'duplicate_faces', 1, 'A:SKIN invalid or missing geometry')]
    for target, key, value, expected in tests:
        with patch.dict(target, {key: value}):
            actual = failures()
            require(actual == [expected], f'{key}: expected {expected}, got {actual}')
    require(not failures(), 'control did not recover')
    return {'cleanBeforeAndAfter': True, 'singleFaultRejections': [t[-1] for t in tests]}


def verify_buffers():
    import numpy as np
    import r7_02_verify as verify

    class Buffer(list):
        def foreach_get(self, field, out):
            out[:] = np.asarray(self).ravel()

    uv = Buffer([[0., 0.], [1., 0.], [0., 1.]])
    mesh = NS(vertices=Buffer([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]]),
              loops=Buffer([0, 1, 2]), polygons=Buffer([0]), uv_layers=[NS(data=uv)])
    original = verify.mesh_digest(mesh)
    for buf, changed in [(mesh.vertices, [0., 1., .1]), (mesh.loops, 1),
                         (mesh.polygons, 1), (uv, [.1, 1.])]:
        saved, buf[-1] = buf[-1], changed
        require(verify.mesh_digest(mesh) != original, f'undetected buffer change {changed}')
        buf[-1] = saved
        require(verify.mesh_digest(mesh) == original, 'failed to restore buffer')

    def check(eye, stale=False):
        ids = {'EYE_L': np.array([eye], np.int32), 'SKIN': np.array([0, 2, -1, -2], np.int32)}
        data = io.BytesIO()
        np.savez(data, **ids)
        data.seek(0)
        digest = hashlib.sha256(data.getbuffer()).hexdigest()
        parts = {n: dict(faces=len(a), source_faces_sha256=hashlib.sha256(a).hexdigest())
                 for n, a in ids.items()}
        split = dict(parts=parts, provenance_sha256='stale' if stale else digest)
        # Only the file hash adapter is replaced; np.load reads a real in-memory NPZ.
        with patch.object(verify.L, 'fsha', return_value=digest):
            return verify.check_provenance(data, split, {'mesh': {'tris': 3}})

    result = check(1)
    require(result['source_faces_mapped_once'] == 3, 'clean provenance')
    rejected = []
    for eye, stale, reason in [(0, False, 'missing or duplicated'), (-3, False, 'unexplained'),
                               (3, False, 'invalid source-face'), (1, True, 'stale')]:
        try:
            check(eye, stale)
        except ValueError as error:
            require(reason in str(error), str(error))
            rejected.append(str(error))
        else:
            raise AssertionError('accepted ' + reason)
    return {'bufferChangesDetected': ['co', 'vertex_index', 'material_index', 'uv'],
            'sourceFacesMappedOnce': result['source_faces_mapped_once'], 'rejected': rejected}


def rear_manifest_control(reg, label, reference, images, back):
    # The supplement is synthetic metadata around copies of old neck images.
    # This exercises the evidence verifier on real PNG bytes without rendering.
    with tempfile.TemporaryDirectory(prefix='r7_05_rear_') as directory:
        root = Path(directory).resolve()
        blend = root / 'fixture.bin'
        blend.write_bytes(b'R7-05 synthetic source binding fixture')
        blend_sha = sha(blend)
        folder = root / label
        folder.mkdir()
        path = folder / 'manifest.json'
        manifest = deepcopy(reference)
        manifest.update(purpose='r7_04_supplemental_review', blend=str(blend), blendSha256=blend_sha,
                        blendBytes=blend.stat().st_size, cameras=back, viewsRequested=[reg.NECK_BACK_VIEW],
                        cameraReference={'sha256': reg.REFERENCE_SHA[label],
                                         'mode': 'mirrored_world_neck_framing'}, files=[], fileCount=2)
        for tag in reg.verify.PASSES:
            old = next(row for row in reference['files'] if
                       row['view'] == reg.verify.NECK_VIEW and row['pass'] == tag)
            dest = folder / f'{label}_{reg.NECK_BACK_VIEW}_{tag}.png'
            dest.write_bytes(images[reg.verify.NECK_VIEW, tag].read_bytes())
            row = dict(old, file=dest.name, path=str(dest), view=reg.NECK_BACK_VIEW,
                       camera={k: back[0][k] for k in old['camera']})
            manifest['files'].append(row)

        def check(value):
            path.write_text(json.dumps(value), encoding='utf-8')
            return reg.check_neck_back(root, label, blend, blend_sha, reference)

        rec = check(manifest)
        require(rec['visualVerdict'] == 'REVIEW_REQUIRED' and len(rec['images']) == 2,
                'supplemental accepted metadata has wrong verdict/coverage')
        rejected = []
        for fault in ('source', 'purpose', 'mode', 'camera', 'coverage', 'pixelSha256'):
            bad = deepcopy(manifest)
            if fault == 'source':
                bad['blendSha256'] = '0' * 64
            elif fault == 'purpose':
                bad['purpose'] = 'incorrect'
            elif fault == 'mode':
                bad['cameraReference']['mode'] = 'incorrect'
            elif fault == 'camera':
                bad['cameras'][0]['target'][0] += .01
            elif fault == 'coverage':
                bad['files'].pop()
            elif fault == 'pixelSha256':
                bad['files'][0]['pixelSha256'] = '0' * 64
            try:
                check(bad)
            except ValueError as exc:
                rejected.append({'fault': fault, 'reason': str(exc)})
            else:
                raise AssertionError(f'supplemental evidence gate accepted {fault}')
    return {'fixture': 'synthetic manifest and source, two copied historical PNGs',
            'visualVerdict': rec['visualVerdict'], 'rejections': rejected}


def camera_static():
    import numpy as np
    import r7_04_regression as reg

    # Exercise the real planning/matching functions using NumPy vector arithmetic.
    class Vector(np.ndarray):
        def __new__(cls, data):
            return np.asarray(data, dtype=float).view(cls)

        @property
        def x(self):
            return self[0]

        @property
        def y(self):
            return self[1]

    path = HERE / 'r7_04_capture.py'
    tree = ast.parse(path.read_bytes(), filename=str(path))
    constants = {'VIEW_ORDER', 'NECK_VIEW', 'NECK_BACK_VIEW', 'VIEW_ORDER_ALL', 'VIEW_SPEC', 'FACE_BAND_FRAC',
                 'DEFAULT_FACE_BAND', 'DEFAULT_NECK_BAND', 'FRAME_MARGIN', 'SENSOR_WIDTH_MM', 'CLIP_START'}
    names = {'sha256_file', 'scene_radius', 'clip_end_for', 'camera_distance', 'plan_views',
             'match_framing', 'back_neck_plan'}
    tree.body = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name in names)
                 or (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in constants
                                                      for t in n.targets))]
    bindings = dict(np=np, math=math, Vector=Vector, json=json, hashlib=hashlib)
    exec(compile(tree, str(path), 'exec'), bindings)
    plan_views, match = bindings['plan_views'], bindings['match_framing']
    require(bindings['VIEW_ORDER_ALL'] == reg.VIEWS, 'different view inventories')
    require(bindings['clip_end_for'](.5) == 100. and bindings['clip_end_for'](10.) == 200., 'clip scale')
    results = {}
    for label in ('realistic', 'anime'):
        manifest_path, reference = reg.reference(label)
        images = reg.check_files(manifest_path, reference, reference)
        require(len(images) == 14, 'historical capture image coverage')
        checker = reg.verify.Checker()
        reg.verify.verify_manifest(checker, manifest_path, 'r7_04_formal_review', reg.VIEWS,
                                   reg.verify.EXPECTED_IMAGES_ASSEMBLED,
                                   reg.verify.ASSEMBLED[label]['blendSha256'], 'historical reference')
        require(not checker.failures, f'{label}: stored manifest failures: {checker.failures}')
        lo, hi = (np.array(reference['bbox'][k]) for k in ('bbox_min', 'bbox_max'))
        def plans():
            return plan_views(lo - .02, hi + .03, reg.VIEWS,
                              face_band=reference['bbox']['face_band_fraction_from_bottom'],
                              neck_band=reference['bbox']['neck_band_fraction_from_bottom'])
        cameras, bbox = plans()
        actual_bbox = deepcopy(bbox)
        require(cameras != reference['cameras'], 'different bbox did not change unpinned framing')
        cameras[0]['clip_end'] = 100000.
        rec = match(manifest_path, label, cameras, bbox, reference['render'])
        require(cameras == reference['cameras'] and bbox == actual_bbox and
                rec['sha256'] == reg.REFERENCE_SHA[label], 'fixed framing or measured bbox changed')
        back, back_bbox = plan_views(lo - .02, hi + .03, [bindings['NECK_BACK_VIEW']],
                                     face_band=reference['bbox']['face_band_fraction_from_bottom'],
                                     neck_band=reference['bbox']['neck_band_fraction_from_bottom'])
        back_rec = match(manifest_path, label, back, back_bbox, reference['render'])
        front = reference['cameras'][-1]
        require(back_rec['mode'] == 'mirrored_world_neck_framing' and back_bbox == actual_bbox and
                back[0]['azimuth_deg'] == 270. and
                np.allclose(np.array(back[0]['location']) + np.array(front['location']),
                            2 * np.array(front['target']), atol=1e-6), 'rear neck mirror')
        for key in ('target', 'fit_height', 'distance', 'lens_mm', 'clip_end'):
            require(back[0][key] == front[key], f'rear neck framing changed {key}')
        rejected = []
        for fault in ('label', 'order', 'lens', 'referenceClip', 'band', 'render'):
            cams, box = plans()
            rnd = deepcopy(reference['render'])
            bad_label = label
            ref_path = manifest_path
            if fault == 'label':
                bad_label += '_other'
            elif fault == 'order':
                cams.reverse()
            elif fault == 'lens':
                cams[0]['lens_mm'] += 1
            elif fault == 'referenceClip':
                bad_reference = deepcopy(reference)
                bad_reference['cameraClip']['clip_end'] = 100000.
                ref_path = NS(read_text=lambda **_: json.dumps(bad_reference))
            elif fault == 'band':
                box['neck_band_fraction_from_bottom'] = [0.3, 0.4]
            elif fault == 'render':
                rnd['seed_requested'] += 1
            try:
                match(ref_path, bad_label, cams, box, rnd)
            except ValueError as exc:
                rejected.append({'fault': fault, 'reason': str(exc)})
            else:
                raise AssertionError(f'accepted non-comparable {fault}')
        for key in ('cameras', 'render', 'lights'):
            changed = deepcopy(reference)
            if key == 'cameras':
                changed[key][0]['target'][0] += .01
            elif key == 'render':
                changed[key]['seed_requested'] += 1
            else:
                changed[key]['lightGain'] += .1
            try:
                reg.same_setup(changed, reference)
            except ValueError as exc:
                rejected.append({'fault': 'same_setup/' + key, 'reason': str(exc)})
            else:
                raise AssertionError(f'comparison accepted changed {key}')
        results[label] = {'referenceSha256': rec['sha256'], 'referenceBlendSha256': rec['blendSha256'],
                          'historicalImagesHashChecked': len(images), 'matchedViews': len(cameras),
                          'historicalManifestChecks': len(checker.passes),
                          'rearNeckMirroredPlan': True, 'clipRestoredFromReference': True,
                          'actualBboxPreserved': True, 'rejections': rejected,
                          'supplementalGateControl': rear_manifest_control(reg, label, reference, images, back)}
    v2path, v2 = reg.reference('v2')
    _, v3 = reg.reference('anime')
    images = reg.check_files(v2path, v2, v3, archived=True)
    require(len(images) == 2, 'historical neck control coverage')
    results['v2'] = {'referenceSha256': sha(v2path), 'historicalImagesHashChecked': len(images)}
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--record', type=str)
    opt = parser.parse_args()
    if opt.record and not re.fullmatch(r'rework-[a-zA-Z0-9_-]+\.json', opt.record):
        parser.error('expected a rework-*.json basename')
    receipt = {'schema': 'r7-05-rework-regression/v1', 'taskId': 'R7-05-REG',
               'runAt': datetime.now(timezone.utc).isoformat(), 'python': sys.version,
               'command': ['python', '-B', relative(Path(__file__).resolve()), *sys.argv[1:]],
               'temp': {'TEMP': os.environ.get('TEMP'), 'TMP': os.environ.get('TMP')},
               'scope': 'offline script tests / stored R7-03 and R7-04 evidence / synthetic NumPy geometry',
               'notTested': ['Blender, rendering and live scene', 'R7-04 visual verification incl. O-05/O-06',
                              'R7-01/02 asset builds, final geometry/visibility and acceptance'], 'cases': []}
    def case(name, fn, sources=(), inputs=()):
        row = {'id': name, 'sourceFiles': [relative(HERE / p) for p in (*sources, 'r7_05_rework.py')]}
        try:
            before = fingerprints(inputs)
            row['inputSha256'] = before
            with redirect_stdout(io.StringIO()):
                details = fn()
            require(not unchanged(before), f'{name}: input evidence changed during test')
        except Exception as e:
            row.update(status='FAIL', error=f'{type(e).__name__}: {e}')
        else:
            row.update(status='PASS', details=details)
        receipt['cases'].append(row)

    def compile_scripts():
        files = {HERE / f'r7_{s}.py' for s in (
            '01_anime_merge_fix', '01_anime_cleanup', '01_anime_fix_verify', '01_anime_fix_selfx',
            '01_anime_fix_needleproof', '01_anime_o05_reproject', '01_anime_report',
            '02_lib', '02_lib_selftest', '02_carve', '02_split', '02_anime_driver', '02_verify',
            '02_f_negative', '02_report', '02_valid', '02_anime_caps', '02_anime_eyecompare',
            '03_common', '03_fix', '03_panels', '03_panels_judge',
            '03_report', '04_capture', '04_verify', '04_regression', '05_readback', '05_neg', '05_rework')}
        for pattern in ('r7_01_anime_join_*.py', 'r7_02_real_*.py'):
            files.update(HERE.glob(pattern))
        files.update([HERE.parent / 'r6/test_native_channel.py', ROOT / 'tests/acceptance/v9/_internal_tools/native_channel.py'])
        files.add(HERE / 'r7_02_rules_anime.json')
        files.update(HERE.glob('r7_02_real_selection.json'))
        hashes = {}
        for p in sorted(files):
            data = p.read_bytes()
            if p.suffix == '.py':
                compile(data, str(p), 'exec')
            hashes[relative(p)] = hashlib.sha256(data).hexdigest()
        return {'sha256': hashes}

    def lib_test():
        require(importlib.util.find_spec('bpy') is None, 'use plain Python without bpy')
        return run_script(HERE / 'r7_02_lib_selftest.py', 'bpy=False', '[selftest] RESULT PASS  checks=8 failed=0')

    scene_root = EVID / 'r7-03'
    measure_inputs = [scene_root / 'summary.json'] + [scene_root / s / t / 'measure.json'
                      for s in SCENES for t in ('baseline', 'fixed')]
    panel_inputs = measure_inputs + [scene_root / 'panels-instances.json',
                    EVID.parent / 'panels/panel-inventory.json',
                    ROOT / 'tests/acceptance/runs/v9-r4-modules-all-v1/module_batch_all.json',
                    HERE.parent / 'modeling/panel_module_map.json']
    panel_inputs += [scene_root / s / 'fix.json' for s in SCENES]
    panel_inputs += [scene_root / s / 'panels/panels.json' for s in ('canteen', 'sports-field')]
    panel_inputs += [scene_root / scene / 'panels' / f'{pid}_{view}.png'
                     for pid, (scene, _) in REPAIRS.items() for view in ('scene', 'marked', 'isolated')]
    old_inputs = [EVID / 'r7-02' / tag / f'r7_02_{s}.json' for tag in ('realistic', 'anime')
                  for s in ('verify', 'split', 'validity', 'freeze')]
    camera_root = EVID / 'r7-04' / 'assembled'
    manifests = [camera_root / tag / 'manifest.json' for tag in ('realistic', 'anime')]
    manifests.append(camera_root / 'anime/_superseded_before_O05fix/manifest.v2_28f31ef0.json')

    def camera_inputs():
        paths = list(manifests)
        for path in manifests:
            if path.is_file():
                rows = json.loads(path.read_bytes())['files']
                paths.extend(path.parent / r['file'] for r in rows if
                             path == manifests[0] or path == manifests[1] or r['view'] == 'neck_closeup')
        return paths

    rule = 'r7_02_rules_anime.json'
    eye_sources = ('r7_02_carve.py', 'r7_02_split.py', 'r7_02_lib.py', 'r7_02_anime_driver.py',
                   'r7_02_anime_caps.py', rule)
    report_sources = ('r7_03_report.py', 'r7_03_common.py', 'r7_05_neg.py')
    verify_sources = ('r7_02_verify.py', 'r7_02_lib.py')
    annotation_sources = tuple(p.name for p in HERE.glob('r7_02_real_selection.json'))
    frame_sources = ('r7_02_real_frame.py',) + annotation_sources
    case('script-compile-only', compile_scripts)
    case('R7-02-lib-synthetic', lib_test, ('r7_02_lib_selftest.py', 'r7_02_lib.py'))
    case('R7-03-readback', lambda: run_script(HERE / 'r7_05_readback.py',
                                           'R705_READBACK_OK scenes=6 checks=72 failed=0'),
         ('r7_05_readback.py', 'r7_03_common.py'), measure_inputs)
    case('R7-03-panel-replay', panel_check, report_sources + ('r7_03_panels.py', 'r7_03_panels_judge.py'),
         panel_inputs)
    case('R7-05-tolerance-negative', lambda: run_script(HERE / 'r7_05_neg.py', 'R705_NEG_TOL_OK',
                                                        args=['--tol-only']),
         ('r7_05_neg.py', 'r7_03_common.py'))
    case('R7-05-guard-replay', negatives, report_sources, panel_inputs +
         [ROOT / 'tests/acceptance/runs/v9-r7-05/neg/neg.json'])
    case('R6-native-channel', lambda: run_script(HERE.parent / 'r6/test_native_channel.py',
                                                'Ran 6 tests', '\nOK'),
         ('../r6/test_native_channel.py', '../../../../tests/acceptance/v9/_internal_tools/native_channel.py'))
    case('R7-01-anime-synthetic', anime_helpers,
         ('r7_01_anime_merge_fix.py', 'r7_01_anime_fix_verify.py', 'r7_01_anime_fix_selfx.py',
          'r7_01_anime_fix_needleproof.py'))
    case('R7-01-join-synthetic', join_bridge, ('r7_01_anime_join_restore.py',))
    case('R7-02-real-frame-synthetic', lambda: frame_helpers(bool(annotation_sources)), frame_sources)
    case('R7-02-legacy-rejections', past_failures, ('r7_02_report.py',), old_inputs)
    case('R7-02-single-faults', injected_failures, ('r7_02_report.py',))
    with patch.dict(sys.modules, {'bpy': ModuleType('bpy')}):
        case('R7-02-eye-synthetic', eye_patches, eye_sources)
        case('R7-02-neck-synthetic', neck_control, verify_sources)
        case('R7-02-buffer-provenance', verify_buffers, verify_sources)
    case('R7-04-camera-static', camera_static, ('r7_04_capture.py', 'r7_04_verify.py', 'r7_04_regression.py'),
         camera_inputs())
    for module in ('numpy', 'scipy'):
        if module in sys.modules:
            receipt[module] = sys.modules[module].__version__
    compiled = receipt['cases'][0]
    if compiled['status'] == 'PASS':
        hashes = compiled['details']['sha256']
        changes = unchanged(hashes)
        if changes:
            compiled.update(status='FAIL', error=f'scripts changed during replay: {changes}')
        else:
            for row in receipt['cases'][1:]:
                sources = [relative((ROOT / p).resolve()) for p in row['sourceFiles']]
                if missing := set(sources) - hashes.keys():
                    row.update(status='FAIL', error=f'sources missing from compile snapshot: {sorted(missing)}')
                else:
                    row['sourceFiles'] = sources
                    row['sourceSha256'] = {p: hashes[p] for p in sources}
                if changes := unchanged(row.get('inputSha256', {})):
                    row.update(status='FAIL', error=f'inputs changed during replay: {changes}')
    failed = sum(c['status'] != 'PASS' for c in receipt['cases'])
    receipt['result'] = {'cases': len(receipt['cases']), 'pass': len(receipt['cases']) - failed,
                         'fail': failed, 'exitCode': int(bool(failed))}
    text = json.dumps(receipt, ensure_ascii=False, indent=2, allow_nan=False)
    if opt.record:
        with (EVID / 'r7-05' / opt.record).open('x', encoding='utf-8') as f:
            f.write(text + '\n')
    print(text)
    return int(bool(failed))


if __name__ == '__main__':
    sys.exit(main())
