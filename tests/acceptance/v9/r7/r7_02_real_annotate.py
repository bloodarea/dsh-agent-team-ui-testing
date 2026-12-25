"""Freeze visually reviewed native-frame face ids from the source-bound ROI cache."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import r7_02_real_frame as F

SOURCE_SHA = 'd531dba87079dcbfeb5f19f8d30bc17814139f19a9ae455faeabea3c7a7631cc'


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def ranges(ids):
    return [[int(x[0]), len(x)] for x in np.split(ids, np.flatnonzero(np.diff(ids) > 1) + 1)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cache', type=Path, required=True)
    ap.add_argument('--blend', type=Path, required=True)
    args = ap.parse_args()
    p = args.cache
    if sha(args.blend) != SOURCE_SHA:
        raise ValueError('unexpected source blend')
    co = np.memmap(p/'d1058.bin', mode='r', dtype='<f4').reshape(-1, 3)
    tri = np.memmap(p/'d1061.bin', mode='r', dtype='<i4').reshape(-1, 3)
    ids = np.load(p/'id.npy').astype('<i4')
    if len(ids) != 38408 or not np.all(np.diff(ids) > 0):
        raise ValueError('unexpected reviewed face ids')
    if tri.shape != (8022220, 3) or co.shape != (4009244, 3):
        raise ValueError('unexpected source dimensions')
    d = np.load(p/'roi.npz')
    g = np.load(p/'graph.npz')
    sel = np.isin(d['ids'], ids)
    a, b = g['f'], g['g']
    touched = sel[a] != sel[b]
    inside = np.where(sel[a[touched]], a[touched], b[touched])
    outside = np.where(sel[a[touched]], b[touched], a[touched])
    e = np.array([sorted(set(d['tri'][i]) & set(d['tri'][j])) for i, j in zip(inside, outside)])
    lookup = {tuple(pair): i for i, pair in enumerate(d['vids'][e])}
    lid, _, report = F.caps(co, tri, ids)
    loops = list(F.cycles(F.census(tri[ids], len(co))))
    contacts = {}
    for loop, rec in zip(loops, report):
        j = [lookup[tuple(sorted((x, y)))] for x, y in zip(loop, np.roll(loop, -1))]
        out, inn = outside[j], inside[j]
        if rec['patch'] == 'skin':
            # Exclude very dark frame texels still at the cut edge. Each fill polygon
            # takes a local original skin texel from the retained source side.
            rgb = d['rgb'][out]
            out = out[(rgb[:, 0] >= 143) & (rgb[:, 1] >= 90)]
        if len(out) == 0:
            raise ValueError('missing retained-side source colour samples')
        contacts[str(len(loop))] = dict(rec, mother_sample_faces=d['ids'][np.unique(out)].tolist(),
                                        frame_sample_faces=d['ids'][np.unique(inn)].tolist())
    data = {'schema': 'r7_02_real_selection.v1', 'source_sha256': SOURCE_SHA,
            'source_faces': len(tri), 'source_vertices': len(co), 'faces': len(ids),
            'ids_sha256': hashlib.sha256(ids).hexdigest(), 'ranges': ranges(ids),
            'annotation_method': 'Visually reviewed UV colour/mesh clusters, adjusted across actual indexed triangle adjacencies. Original face ids in source polygon order.',
            'review_images_sha256': {name: sha(p/name) for name in ('vis.png', 'edges.png')},
            'contacts': contacts}
    F.MASK.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':'))+'\n', encoding='utf-8')
    print('ANNOTATION_OK', len(ids), len(data['ranges']), data['ids_sha256'], sha(F.MASK))


if __name__ == '__main__':
    main()
