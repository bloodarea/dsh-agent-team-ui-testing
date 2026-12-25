"""Read-only topology probe of one mesh in the official base-mesh bundle."""
import argparse
from collections import Counter, deque
import json
from pathlib import Path
import sys
import time

import bmesh
import bpy


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--object', required=True)
    parser.add_argument('--out', required=True)
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = Path(args.out)
    obj = bpy.data.objects[args.object]
    mesh = obj.data
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    # Components by edge connectivity (the base mesh is expected to be one shell).
    unseen = set(bm.verts)
    components = []
    while unseen:
        start = unseen.pop()
        queue = [start]
        size = 0
        while queue:
            v = queue.pop()
            size += 1
            for e in v.link_edges:
                other = e.other_vert(v)
                if other in unseen:
                    unseen.remove(other)
                    queue.append(other)
        components.append(size)
    components.sort(reverse=True)
    valence = Counter(len(v.link_edges) for v in bm.verts)
    edge_face_counts = Counter(len(e.link_faces) for e in bm.edges)
    # For manifold closed surfaces, every edge is shared by exactly two faces and
    # each vertex link is a single cycle.  Count open boundary edges separately.
    bad_vertex_links = 0
    for v in bm.verts:
        link = {e for e in v.link_edges if len(e.link_faces) == 2}
        if not link:
            bad_vertex_links += 1
            continue
        # A manifold vertex has exactly two incident boundary edges when on an
        # open boundary, otherwise zero.  Interior vertices here should have a
        # single disk neighbourhood.  A robust check is the cycle through faces
        # around the vertex: count connected components of faces touching v.
        touched = set()
        f_unseen = set(v.link_faces)
        while f_unseen:
            f0 = f_unseen.pop()
            touched.add(f0)
            stack = [f0]
            while stack:
                f = stack.pop()
                for e in f.edges:
                    if v not in e.verts:
                        continue
                    for other_face in e.link_faces:
                        if other_face in f_unseen:
                            f_unseen.remove(other_face)
                            stack.append(other_face)
        if len(touched) != 1:
            bad_vertex_links += 1
    orientation_inconsistent = sum(1 for e in bm.edges if len(e.link_faces) == 2 and not e.is_contiguous)
    loose_edges = sum(1 for e in bm.edges if not e.link_faces)
    loose_verts = sum(1 for v in bm.verts if not v.link_faces)
    face_types = Counter(len(f.verts) for f in bm.faces)
    face_areas = [f.calc_area() for f in bm.faces]
    edge_lengths = [e.calc_length() for e in bm.edges]
    report = {
        'object': obj.name, 'mesh': mesh.name, 'source': bpy.data.filepath,
        'blender': bpy.app.version_string,
        'transform': {'location': list(obj.location), 'rotation': list(obj.rotation_euler),
                      'scale': list(obj.scale), 'matrixWorldRows': [list(r) for r in obj.matrix_world]},
        'base': {'vertices': len(bm.verts), 'edges': len(bm.edges), 'faces': len(bm.faces),
                 'faceTypes': dict(sorted(face_types.items())),
                 'quadRatio': face_types.get(4, 0) / max(len(bm.faces), 1)},
        'components': {'count': len(components), 'sizes': components},
        'edgeFaceCounts': dict(sorted(edge_face_counts.items())),
        'valenceCounts': dict(sorted(valence.items())),
        'valenceGt4': sum(n for k, n in valence.items() if k > 4),
        'valenceLt4': sum(n for k, n in valence.items() if k < 4),
        'badVertexLinkComponents': bad_vertex_links,
        'orientationInconsistentEdges': orientation_inconsistent,
        'looseEdges': loose_edges, 'looseVerts': loose_verts,
        'euler': len(bm.verts) - len(bm.edges) + len(bm.faces),
        'area': {'min': min(face_areas), 'max': max(face_areas), 'sum': sum(face_areas),
                 'below1e-12': sum(1 for a in face_areas if a < 1e-12)},
        'edgeLength': {'min': min(edge_lengths), 'max': max(edge_lengths)},
        'modifiers': [{'name': m.name, 'type': m.type,
                       'levels': getattr(m, 'levels', None),
                       'totalLevels': getattr(m, 'total_levels', None),
                       'sculptLevels': getattr(m, 'sculpt_levels', None),
                       'renderLevels': getattr(m, 'render_levels', None),
                       'showViewport': m.show_viewport} for m in obj.modifiers],
        'vertexGroups': [g.name for g in obj.vertex_groups],
        'faceSets': dict(sorted(Counter(getattr(f, 'index', -1) for f in []) .items()))
    }
    # Read sculpt face set from evaluated-independent mesh attribute.
    if '.sculpt_face_set' in mesh.attributes:
        attr = mesh.attributes['.sculpt_face_set']
        report['sculptFaceSets'] = dict(sorted(Counter(d.value for d in attr.data).items()))
    # Base geometry snapshot in world coordinates for orthographic wire drawing.
    coords = [list(obj.matrix_world @ v.co) for v in bm.verts]
    out.mkdir(parents=True, exist_ok=True)
    arrays = {'object': obj.name, 'vertices': coords,
              'edges': [[e.verts[0].index, e.verts[1].index] for e in bm.edges],
              'faces': [{'verts': [v.index for v in f.verts],
                         'factor': getattr(f, 'smooth', 0),
                         'area': f.calc_area(),
                         'faceSet': (mesh.attributes['.sculpt_face_set'].data[f.index].value
                                     if '.sculpt_face_set' in mesh.attributes else 0)}
                        for f in bm.faces]}
    (out / 'template-arrays.json').write_text(json.dumps(arrays), encoding='utf-8')
    (out / 'template-topology.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    bm.free()
    print('TEMPLATE_TOPOLOGY ' + json.dumps(
        {k: report[k] for k in ('object', 'base', 'components', 'edgeFaceCounts',
                                 'valenceCounts', 'valenceGt4', 'badVertexLinkComponents',
                                 'orientationInconsistentEdges', 'modifiers')}, ensure_ascii=False))


if __name__ == '__main__':
    main()
