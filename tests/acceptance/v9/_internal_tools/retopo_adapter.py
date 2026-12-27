"""retopo_adapter.v1 — safe work-copy, rollback, local-sample QA for quad-retopology.

The original model is read-only.  All edits happen in a byte-copy work
directory with explicit versions, SHA-256 hashes and rollback.  The adapter
also runs the reference `quad-retopology` pure-Python selftest, provides
offline topology QA (quad ratio, manifold edges, valence/poles), wireframe SVG
export and deformation statistics, and helpers for a background Blender
fixture.  It never launches a GPU render by itself.
"""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import numpy as np

SCHEMA = 'retopo_adapter.v1'
WORKCOPY_SCHEMA = 'retopo_workcopy.v1'
TOOL_VERSION = '1.0'

GROUP_PATTERNS = {
    'RG_': re.compile(r'^RG_[A-Za-z0-9_]+$'),
    'TZ_': re.compile(r'^TZ_[A-Za-z0-9_]+__[A-Za-z0-9_]+$'),
    'LOCK': re.compile(r'^LOCK$'),
    'FEATURE_': re.compile(r'^FEATURE_[A-Za-z0-9_]+$'),
    'LOOP_': re.compile(r'^LOOP_[A-Za-z0-9_]+$'),
    'ARC_': re.compile(r'^ARC_[A-Za-z0-9_]+$'),
}


def digest_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_path(path):
    return digest_bytes(Path(path).read_bytes())


def tool_sha256():
    return sha256_path(Path(__file__))


def _r(value, digits=6):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f'non-finite value: {value!r}')
    return round(value, digits)


def _write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
                   encoding='utf-8')
    os.replace(tmp, path)


def _load_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


# ---------------------------------------------------------------------------
# Work copy, versioning, rollback

def validate_vertex_groups(names):
    """Check the skill's RG_/TZ_/LOCK/FEATURE_/LOOP_/ARC_ naming convention."""
    names = [str(n) for n in names]
    if len(names) != len(set(names)):
        raise ValueError('duplicate vertex group names')
    accepted, unknown = [], []
    for name in names:
        for pattern in GROUP_PATTERNS.values():
            if pattern.match(name):
                accepted.append(name)
                break
        else:
            unknown.append(name)
    counts = {key: sum(1 for n in accepted if n.startswith(key)) for key in GROUP_PATTERNS}
    return {'ok': not unknown, 'accepted': sorted(accepted), 'unknown': sorted(unknown),
            'counts': counts,
            'conventions': sorted(GROUP_PATTERNS)}


def _load_manifest(workdir):
    workdir = Path(workdir)
    manifest_path = workdir / 'manifest.json' if workdir.is_dir() else workdir
    if not manifest_path.is_file():
        raise ValueError(f'manifest not found: {manifest_path}')
    manifest = _load_json(manifest_path)
    if manifest.get('schema') != WORKCOPY_SCHEMA:
        raise ValueError('not a retopo_workcopy.v1 manifest')
    return manifest_path, manifest


def _verify_source_bytes(manifest):
    source = manifest['source']
    path = Path(source['path'])
    if not path.is_file():
        return {'ok': False, 'reason': 'source file missing', 'path': str(path)}
    actual = sha256_path(path)
    return {'ok': actual == source['sha256'], 'path': str(path),
            'expectedSha256': source['sha256'], 'actualSha256': actual,
            'reason': 'unchanged' if actual == source['sha256'] else 'source hash changed'}


def prepare_workcopy(source, workdir, label='original'):
    """Copy source bytes into a brand-new work directory without touching source."""
    source = Path(source).resolve(strict=True)
    if not source.is_file():
        raise ValueError(f'source is not a file: {source}')
    workdir = Path(workdir)
    if workdir.exists():
        raise ValueError(f'workdir already exists (refuse overwrite): {workdir}')
    workdir.mkdir(parents=True)
    data = source.read_bytes()
    source_hash = digest_bytes(data)
    work_name = source.name
    work_path = workdir / 'work' / work_name
    work_path.parent.mkdir()
    work_path.write_bytes(data)
    snap_dir = workdir / 'versions'
    snap_dir.mkdir()
    snap_name = f'v0001_{re.sub(r"[^A-Za-z0-9_.-]", "_", label)}.bin'
    (snap_dir / snap_name).write_bytes(data)
    stat = source.stat()
    manifest = {
        'schema': WORKCOPY_SCHEMA,
        'adapter': {'name': 'retopo_adapter', 'version': TOOL_VERSION,
                    'toolSha256': tool_sha256()},
        'source': {'path': str(source), 'sha256': source_hash,
                   'byteLength': len(data), 'mtimeNs': stat.st_mtime_ns},
        'workcopy': {'path': str(work_path.resolve()), 'name': work_name,
                     'sha256': source_hash, 'byteLength': len(data)},
        'currentVersion': 1,
        'versions': [{'version': 1, 'label': label, 'sha256': source_hash,
                      'byteLength': len(data), 'snapshot': f'versions/{snap_name}'}],
        'history': [{'action': 'prepare', 'version': 1, 'sha256': source_hash,
                     'sourceUnmodified': True}],
    }
    _write_json(workdir / 'manifest.json', manifest)
    return {'schema': SCHEMA, 'workdir': str(workdir.resolve()),
            'manifest': str((workdir / 'manifest.json').resolve()),
            'source': manifest['source'], 'workcopy': manifest['workcopy'],
            'currentVersion': 1,
            'sourceUnmodified': _verify_source_bytes(manifest)['ok']}


def verify_original(workdir):
    manifest_path, manifest = _load_manifest(workdir)
    check = _verify_source_bytes(manifest)
    return {'schema': SCHEMA, 'ok': check['ok'], 'manifest': str(manifest_path.resolve()),
            'source': check,
            'workcopy': {'path': manifest['workcopy']['path'],
                         'sha256': sha256_path(manifest['workcopy']['path']),
                         'matchesCurrentVersion': sha256_path(manifest['workcopy']['path'])
                         == next(v['sha256'] for v in manifest['versions']
                                 if v['version'] == manifest['currentVersion'])},
            'currentVersion': manifest['currentVersion'],
            'versions': len(manifest['versions'])}


def snapshot_workcopy(workdir, label):
    """Record the current work-copy bytes as a new version.  Source must be untouched."""
    manifest_path, manifest = _load_manifest(workdir)
    source_check = _verify_source_bytes(manifest)
    if not source_check['ok']:
        raise ValueError('source model hash changed; refusing to snapshot')
    work_path = Path(manifest['workcopy']['path'])
    data = work_path.read_bytes()
    sha = digest_bytes(data)
    previous = manifest['currentVersion']
    version = max(v['version'] for v in manifest['versions']) + 1
    safe_label = re.sub(r'[^A-Za-z0-9_.-]', '_', str(label)) or 'snapshot'
    snap_name = f'v{version:04d}_{safe_label}.bin'
    snap_path = manifest_path.parent / 'versions' / snap_name
    if snap_path.exists():
        raise ValueError(f'snapshot already exists: {snap_path}')
    snap_path.write_bytes(data)
    record = {'version': version, 'label': str(label), 'sha256': sha,
              'byteLength': len(data), 'snapshot': f'versions/{snap_name}'}
    manifest['versions'].append(record)
    manifest['currentVersion'] = version
    manifest['workcopy']['sha256'] = sha
    manifest['workcopy']['byteLength'] = len(data)
    manifest['history'].append({'action': 'snapshot', 'version': version,
                                'label': str(label), 'sha256': sha,
                                'previousVersion': previous, 'sourceUnmodified': True})
    _write_json(manifest_path, manifest)
    return {'schema': SCHEMA, 'ok': True, 'workdir': str(manifest_path.parent.resolve()),
            'version': version, 'label': str(label), 'sha256': sha,
            'previousVersion': previous, 'sourceUnmodified': source_check['ok']}


def rollback_workcopy(workdir, version):
    """Restore a recorded version into the work copy; original stays untouched."""
    manifest_path, manifest = _load_manifest(workdir)
    source_check = _verify_source_bytes(manifest)
    if not source_check['ok']:
        raise ValueError('source model hash changed; refusing rollback')
    target = next((v for v in manifest['versions'] if v['version'] == int(version)), None)
    if target is None:
        raise ValueError(f'unknown version: {version}')
    snap_path = manifest_path.parent / target['snapshot']
    if not snap_path.is_file():
        raise ValueError(f'missing snapshot file: {snap_path}')
    snap_data = snap_path.read_bytes()
    if digest_bytes(snap_data) != target['sha256']:
        raise ValueError('snapshot hash mismatch; refusing rollback')
    work_path = Path(manifest['workcopy']['path'])
    previous_bytes = work_path.read_bytes()
    previous_sha = digest_bytes(previous_bytes)
    previous_version = manifest['currentVersion']
    tmp = work_path.with_suffix(work_path.suffix + '.rollback.tmp')
    tmp.write_bytes(snap_data)
    os.replace(tmp, work_path)
    restored_sha = sha256_path(work_path)
    if restored_sha != target['sha256']:
        raise RuntimeError('rollback verification failed')
    manifest['currentVersion'] = target['version']
    manifest['workcopy']['sha256'] = restored_sha
    manifest['workcopy']['byteLength'] = len(snap_data)
    manifest['history'].append({'action': 'rollback', 'toVersion': target['version'],
                                'previousVersion': previous_version,
                                'previousSha256': previous_sha, 'sha256': restored_sha,
                                'sourceUnmodified': True})
    _write_json(manifest_path, manifest)
    return {'schema': SCHEMA, 'ok': True, 'workdir': str(manifest_path.parent.resolve()),
            'version': target['version'], 'previousVersion': previous_version,
            'previousSha256': previous_sha, 'restoredSha256': restored_sha,
            'sourceUnmodified': source_check['ok'],
            'workcopyMatchesSource': restored_sha == manifest['source']['sha256']}


# ---------------------------------------------------------------------------
# Offline mesh QA, wireframe and deformation statistics

def _as_mesh(vertices, faces):
    verts = np.asarray(vertices, dtype=np.float64)
    if verts.ndim != 2 or verts.shape[1] != 3 or not np.all(np.isfinite(verts)):
        raise ValueError('vertices must be finite Nx3')
    if not isinstance(faces, (list, tuple)) or not faces:
        raise ValueError('faces must be a non-empty list')
    norm_faces = []
    for face in faces:
        face = [int(i) for i in face]
        if len(face) < 3:
            raise ValueError('faces need at least 3 vertices')
        if len(set(face)) != len(face):
            raise ValueError('face repeats a vertex')
        if min(face) < 0 or max(face) >= len(verts):
            raise ValueError('face vertex index out of range')
        norm_faces.append(face)
    return verts, norm_faces


def _edges_from_faces(faces):
    counts = {}
    for face in faces:
        for a, b in zip(face, face[1:] + face[:1]):
            key = (a, b) if a < b else (b, a)
            counts[key] = counts.get(key, 0) + 1
    return counts


def _face_area(vertices, face):
    pts = vertices[face]
    total = 0.0
    for i in range(1, len(face) - 1):
        total += np.linalg.norm(np.cross(pts[i] - pts[0], pts[i + 1] - pts[0])) * 0.5
    return float(total)


def _boundary_components(edges_counts):
    boundary = [e for e, count in edges_counts.items() if count == 1]
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in boundary:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    return len({find(a) for a, _ in boundary}) if boundary else 0


def mesh_qa(vertices, faces, gates=None):
    verts, norm_faces = _as_mesh(vertices, faces)
    edges_counts = _edges_from_faces(norm_faces)
    edge_lengths = np.array([
        np.linalg.norm(verts[a] - verts[b]) for a, b in edges_counts], dtype=np.float64)
    areas = np.array([_face_area(verts, f) for f in norm_faces], dtype=np.float64)
    lengths = [len(f) for f in norm_faces]
    quad_count = sum(1 for n in lengths if n == 4)
    tri_count = sum(1 for n in lengths if n == 3)
    ngon_count = sum(1 for n in lengths if n > 4)
    boundary_edges = sum(1 for c in edges_counts.values() if c == 1)
    non_manifold_edges = sum(1 for c in edges_counts.values() if c > 2)
    manifold_edges = sum(1 for c in edges_counts.values() if c == 2)
    used_vertices = sorted({i for f in norm_faces for i in f})
    valence = {i: 0 for i in used_vertices}
    for a, b in edges_counts:
        valence[a] += 1
        valence[b] += 1
    valence_array = np.array([valence[i] for i in used_vertices], dtype=np.int64)
    irregular = [i for i in used_vertices if valence[i] != 4]
    poles = [i for i in used_vertices if valence[i] > 4]
    valence_hist = {str(int(v)): int((valence_array == v).sum())
                    for v in sorted(set(int(x) for x in valence_array))}
    # connected components over vertices
    parent = {i: i for i in used_vertices}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in edges_counts:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    components = len({find(i) for i in used_vertices})
    diagonal = float(np.linalg.norm(verts.max(axis=0) - verts.min(axis=0)))
    degenerate_limit = max(1e-14, diagonal * diagonal * 1e-12)
    degenerate_faces = int((areas <= degenerate_limit).sum())
    metrics = {
        'vertexCount': len(verts), 'usedVertices': len(used_vertices),
        'faceCount': len(norm_faces), 'quadCount': quad_count,
        'triangleCount': tri_count, 'ngonCount': ngon_count,
        'quadRatio': _r(quad_count / len(norm_faces)),
        'edgeCount': len(edges_counts), 'manifoldEdges': manifold_edges,
        'boundaryEdges': boundary_edges, 'boundaryLoops': _boundary_components(edges_counts),
        'nonManifoldEdges': non_manifold_edges,
        'connectedComponents': components,
        'eulerCharacteristic': len(used_vertices) - len(edges_counts) + len(norm_faces),
        'irregularVertices': len(irregular), 'poleVertices': len(poles),
        'valenceHistogram': valence_hist,
        'edgeLength': {'min': _r(edge_lengths.min()), 'max': _r(edge_lengths.max()),
                       'mean': _r(edge_lengths.mean())} if len(edge_lengths) else None,
        'faceArea': {'min': _r(areas.min()), 'max': _r(areas.max()),
                     'mean': _r(areas.mean())} if len(areas) else None,
        'degenerateLimit': _r(degenerate_limit, 12),
        'degenerateFaces': degenerate_faces,
        'boundsMin': [_r(x) for x in verts.min(axis=0)],
        'boundsMax': [_r(x) for x in verts.max(axis=0)],
    }
    gate_cfg = {'minQuadRatio': 0.90, 'maxNonManifoldEdges': 0,
                'maxDegenerateFaces': 0, 'maxPoleVertices': None}
    if gates:
        for k, v in gates.items():
            if k not in gate_cfg:
                raise ValueError(f'unknown QA gate: {k}')
            gate_cfg[k] = v
    checks = [
        {'id': 'quad_ratio', 'ok': metrics['quadRatio'] >= float(gate_cfg['minQuadRatio']),
         'value': metrics['quadRatio'], 'limit': gate_cfg['minQuadRatio']},
        {'id': 'non_manifold_edges', 'ok': non_manifold_edges <= int(gate_cfg['maxNonManifoldEdges']),
         'value': non_manifold_edges, 'limit': gate_cfg['maxNonManifoldEdges']},
        {'id': 'degenerate_faces', 'ok': degenerate_faces <= int(gate_cfg['maxDegenerateFaces']),
         'value': degenerate_faces, 'limit': gate_cfg['maxDegenerateFaces']},
    ]
    if gate_cfg['maxPoleVertices'] is not None:
        checks.append({'id': 'pole_vertices',
                       'ok': len(poles) <= int(gate_cfg['maxPoleVertices']),
                       'value': len(poles), 'limit': gate_cfg['maxPoleVertices']})
    return {'metrics': metrics, 'gates': gate_cfg, 'checks': checks,
            'ok': all(c['ok'] for c in checks)}


def wireframe_svg(vertices, faces, out_path, title=''):
    """Write an isometric wireframe SVG from mesh arrays.  No GPU or Blender."""
    verts, norm_faces = _as_mesh(vertices, faces)
    edges_counts = _edges_from_faces(norm_faces)
    width, height = 900, 640
    pad = 60
    # fixed oblique projection so before/after samples are comparable
    x = verts[:, 0] - 0.45 * verts[:, 1]
    y = verts[:, 2] + 0.28 * verts[:, 1]
    span_x = max(float(x.max() - x.min()), 1e-9)
    span_y = max(float(y.max() - y.min()), 1e-9)
    scale = min((width - 2 * pad) / span_x, (height - 2 * pad - 40) / span_y)
    px = pad + (x - x.min()) * scale
    py = height - pad - (y - y.min()) * scale
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#f7f8fa"/>',
        f'<text x="20" y="26" font-family="monospace" font-size="15" fill="#172a3a">'
        f'{_xml_escape(title or "wireframe")} | V={len(verts)} F={len(norm_faces)} '
        f'E={len(edges_counts)} boundary={sum(1 for c in edges_counts.values() if c == 1)}</text>',
        '<g stroke-linecap="round">',
    ]
    for (a, b), count in sorted(edges_counts.items()):
        color = '#c0392b' if count == 1 else ('#e67e22' if count > 2 else '#233849')
        stroke = 2.4 if count != 2 else 1.25
        lines.append(
            f'<line x1="{px[a]:.2f}" y1="{py[a]:.2f}" x2="{px[b]:.2f}" y2="{py[b]:.2f}" '
            f'stroke="{color}" stroke-width="{stroke}"/>')
    lines.append('</g>')
    # vertices with valence != 4 marked as small circles (poles)
    valence = {i: 0 for i in range(len(verts))}
    for a, b in edges_counts:
        valence[a] += 1
        valence[b] += 1
    for i, v in enumerate(valence):
        if v != 4 and v > 0:
            lines.append(f'<circle cx="{px[i]:.2f}" cy="{py[i]:.2f}" r="2.5" '
                         f'fill="#8e44ad" opacity="0.85"/>')
    lines.append('</svg>')
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    svg = '\n'.join(lines) + '\n'
    out_path.write_text(svg, encoding='utf-8')
    return {'path': str(out_path.resolve()), 'sha256': digest_bytes(svg.encode('utf-8')),
            'edgeCount': len(edges_counts), 'boundaryEdges': sum(
                1 for c in edges_counts.values() if c == 1),
            'poleMarked': sum(1 for v in valence.values() if v != 4 and v > 0),
            'projection': 'x-0.45y, z+0.28y (fixed oblique)'}


def _xml_escape(text):
    return (str(text).replace('&', '&amp;').replace('<', '&lt;')
            .replace('>', '&gt;').replace('"', '&quot;'))


def deformation_stats(rest_vertices, deformed_vertices, faces, gates=None):
    rest, norm_faces = _as_mesh(rest_vertices, faces)
    deformed = np.asarray(deformed_vertices, dtype=np.float64)
    if deformed.shape != rest.shape or not np.all(np.isfinite(deformed)):
        raise ValueError('deformed vertices must match rest shape and be finite')
    edges = list(_edges_from_faces(norm_faces))
    rest_len = np.array([np.linalg.norm(rest[a] - rest[b]) for a, b in edges])
    def_len = np.array([np.linalg.norm(deformed[a] - deformed[b]) for a, b in edges])
    valid = rest_len > 1e-12
    stretch = def_len[valid] / rest_len[valid]
    rest_area = np.array([_face_area(rest, f) for f in norm_faces])
    def_area = np.array([_face_area(deformed, f) for f in norm_faces])
    area_valid = rest_area > 1e-14
    area_ratio = def_area[area_valid] / rest_area[area_valid]
    displacement = np.linalg.norm(deformed - rest, axis=1)
    cfg = {'minAreaRatio': 0.20, 'maxEdgeStretch': 2.5, 'minDisplacement': 1e-6}
    if gates:
        for k, v in gates.items():
            if k not in cfg:
                raise ValueError(f'unknown deformation gate: {k}')
            cfg[k] = v
    metrics = {
        'vertexCount': len(rest), 'faceCount': len(norm_faces),
        'edgeStretchMin': _r(stretch.min()) if len(stretch) else None,
        'edgeStretchMax': _r(stretch.max()) if len(stretch) else None,
        'edgeStretchMean': _r(stretch.mean()) if len(stretch) else None,
        'areaRatioMin': _r(area_ratio.min()) if len(area_ratio) else None,
        'areaRatioMax': _r(area_ratio.max()) if len(area_ratio) else None,
        'areaRatioMean': _r(area_ratio.mean()) if len(area_ratio) else None,
        'maxDisplacement': _r(displacement.max()),
        'meanDisplacement': _r(displacement.mean()),
        'changedVertices': int((displacement > 1e-9).sum()),
    }
    checks = [
        {'id': 'area_collapse', 'ok': metrics['areaRatioMin'] is not None
         and metrics['areaRatioMin'] >= float(cfg['minAreaRatio']),
         'value': metrics['areaRatioMin'], 'limit': cfg['minAreaRatio']},
        {'id': 'edge_stretch', 'ok': metrics['edgeStretchMax'] is not None
         and metrics['edgeStretchMax'] <= float(cfg['maxEdgeStretch']),
         'value': metrics['edgeStretchMax'], 'limit': cfg['maxEdgeStretch']},
        {'id': 'sampled_motion', 'ok': metrics['maxDisplacement'] >= float(cfg['minDisplacement']),
         'value': metrics['maxDisplacement'], 'limit': cfg['minDisplacement']},
    ]
    return {'metrics': metrics, 'gates': cfg, 'checks': checks,
            'ok': all(c['ok'] for c in checks)}


# ---------------------------------------------------------------------------
# Reference skill checks

def _reference_hashes(skill_dir):
    skill_dir = Path(skill_dir)
    files = ['SKILL.md', 'README.md', 'scripts/selftest.py', 'scripts/retopo_core.py',
             'scripts/retopo_fair.py', 'scripts/quad_patch.py', 'scripts/retopo_metrics.py',
             'scripts/retopo_loops.py', 'scripts/retopo_views.py', 'scripts/retopo_optimize.py',
             'scripts/blender_io.py', 'scripts/blender_smoketest.py']
    out = {}
    for name in files:
        p = skill_dir / name
        out[name] = {'exists': p.is_file(),
                     'sha256': sha256_path(p) if p.is_file() else None}
    return out


def run_quad_selftest(skill_dir, timeout=240):
    skill_dir = Path(skill_dir).resolve()
    script = skill_dir / 'scripts' / 'selftest.py'
    if not script.is_file():
        raise ValueError(f'quad-retopology selftest not found: {script}')
    env = dict(os.environ)
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    cmd = [sys.executable, '-B', str(script)]
    proc = subprocess.run(cmd, cwd=skill_dir, env=env, capture_output=True,
                          text=True, timeout=timeout)
    lines = proc.stdout.splitlines()
    return {
        'schema': 'quad_selftest.v1', 'ok': proc.returncode == 0,
        'command': cmd, 'cwd': str(skill_dir), 'exitCode': proc.returncode,
        'python': sys.version.split()[0], 'numpy': np.__version__,
        'stdoutTail': lines[-12:], 'stdoutSha256': digest_bytes(proc.stdout.encode('utf-8')),
        'stderrTail': proc.stderr.splitlines()[-6:],
        'reference': _reference_hashes(skill_dir),
        'toolSha256': tool_sha256(),
    }


def run_blender_smoke(blender, skill_dir, out_dir, timeout=300, render=False):
    """Run the reference Blender smoke test in background (no render by default)."""
    skill_dir = Path(skill_dir).resolve()
    script = skill_dir / 'scripts' / 'blender_smoketest.py'
    if not script.is_file():
        raise ValueError(f'blender smoketest not found: {script}')
    out_dir = Path(out_dir).resolve()
    if out_dir.exists():
        raise ValueError(f'out_dir already exists: {out_dir}')
    cmd = [str(blender), '-b', '--factory-startup', '--python-exit-code', '1',
           '--python', str(script), '--', '--out', str(out_dir)]
    if not render:
        cmd.append('--no-render')
    proc = subprocess.run(cmd, cwd=str(skill_dir), capture_output=True, text=True,
                          timeout=timeout)
    joined = proc.stdout + '\n' + proc.stderr
    version = None
    for line in joined.splitlines():
        match = re.search(r'Blender\s+(\d+\.\d+\.\d+)', line)
        if match:
            version = match.group(1)
            break
    passed = proc.returncode == 0 and 'SMOKETEST PASSED' in proc.stdout
    return {
        'schema': 'quad_blender_smoke.v1', 'ok': passed, 'command': cmd,
        'exitCode': proc.returncode, 'blenderVersion': version, 'render': render,
        'stdoutTail': proc.stdout.splitlines()[-25:], 'stderrTail': proc.stderr.splitlines()[-8:],
        'stdoutSha256': digest_bytes(proc.stdout.encode('utf-8')),
        'toolSha256': tool_sha256(),
    }


def write_report(data, out_path):
    _write_json(out_path, data)
    return out_path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    p = sub.add_parser('selftest')
    p.add_argument('--skill', type=Path, default=Path('references/quad-retopology'))
    p.add_argument('--out', type=Path)

    p = sub.add_parser('blender-smoke')
    p.add_argument('--blender', required=True)
    p.add_argument('--skill', type=Path, default=Path('references/quad-retopology'))
    p.add_argument('--out-dir', type=Path, required=True)
    p.add_argument('--render', action='store_true')
    p.add_argument('--out', type=Path)

    p = sub.add_parser('prepare')
    p.add_argument('--source', type=Path, required=True)
    p.add_argument('--workdir', type=Path, required=True)

    p = sub.add_parser('snapshot')
    p.add_argument('--workdir', type=Path, required=True)
    p.add_argument('--label', required=True)

    p = sub.add_parser('rollback')
    p.add_argument('--workdir', type=Path, required=True)
    p.add_argument('--version', type=int, required=True)

    p = sub.add_parser('verify')
    p.add_argument('--workdir', type=Path, required=True)

    p = sub.add_parser('qa')
    p.add_argument('--mesh', type=Path, required=True)
    p.add_argument('--out', type=Path)
    p.add_argument('--svg', type=Path)
    p.add_argument('--gates', type=Path)

    p = sub.add_parser('deform')
    p.add_argument('--mesh', type=Path, required=True,
                   help='JSON {rest:[[x,y,z]], deformed:[[x,y,z]], faces:[[i]]}')
    p.add_argument('--out', type=Path)
    p.add_argument('--gates', type=Path)

    args = parser.parse_args(argv)
    try:
        if args.command == 'selftest':
            result = run_quad_selftest(args.skill)
            if args.out:
                write_report(result, args.out)
            print(json.dumps({k: result[k] for k in ('ok', 'exitCode', 'python', 'numpy')}))
            return 0 if result['ok'] else 1
        if args.command == 'blender-smoke':
            result = run_blender_smoke(args.blender, args.skill, args.out_dir, render=args.render)
            if args.out:
                write_report(result, args.out)
            print(json.dumps({k: result[k] for k in ('ok', 'exitCode', 'blenderVersion')}))
            return 0 if result['ok'] else 1
        if args.command == 'prepare':
            result = prepare_workcopy(args.source, args.workdir)
            print(json.dumps(result, ensure_ascii=False))
            return 0
        if args.command == 'snapshot':
            result = snapshot_workcopy(args.workdir, args.label)
            print(json.dumps(result, ensure_ascii=False))
            return 0
        if args.command == 'rollback':
            result = rollback_workcopy(args.workdir, args.version)
            print(json.dumps(result, ensure_ascii=False))
            return 0
        if args.command == 'verify':
            result = verify_original(args.workdir)
            print(json.dumps(result, ensure_ascii=False))
            return 0 if result['ok'] else 1
        if args.command == 'qa':
            mesh = _load_json(args.mesh)
            gates = _load_json(args.gates) if args.gates else None
            if mesh.get('vertexGroups') is not None:
                groups = validate_vertex_groups(mesh['vertexGroups'])
            else:
                groups = None
            result = mesh_qa(mesh['vertices'], mesh['faces'], gates)
            if groups is not None:
                result['vertexGroups'] = groups
            if args.svg:
                result['wireframe'] = wireframe_svg(mesh['vertices'], mesh['faces'], args.svg,
                                                    title=mesh.get('name', 'wireframe'))
            if args.out:
                write_report(result, args.out)
            print(json.dumps({'ok': result['ok'], 'quadRatio': result['metrics']['quadRatio'],
                              'nonManifoldEdges': result['metrics']['nonManifoldEdges'],
                              'poleVertices': result['metrics']['poleVertices']}))
            return 0 if result['ok'] else 1
        if args.command == 'deform':
            mesh = _load_json(args.mesh)
            gates = _load_json(args.gates) if args.gates else None
            result = deformation_stats(mesh['rest'], mesh['deformed'], mesh['faces'], gates)
            if args.out:
                write_report(result, args.out)
            print(json.dumps({'ok': result['ok'], **result['metrics']}))
            return 0 if result['ok'] else 1
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        print(f'blocked: {exc}', file=sys.stderr)
        return 1
    return 1


if __name__ == '__main__':
    sys.exit(main())
