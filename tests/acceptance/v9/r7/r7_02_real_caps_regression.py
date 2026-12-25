"""Regression proof for the generalised frame seaming.

The reviewed 38,408 annotation must still produce exactly the recorded rings,
cap triangle counts and cap face ids (the skin-fit file stored both arrays).
The band annotation must produce simple rings whose counts/tags match its own
contact records, and asking for cycles without coordinates must still reject a
pinch exactly as the old code did.
"""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import r7_02_real_frame as F

CACHE = Path(r'E:\DSH-R7-162770c5\real')
SOURCE_SHA = 'd531dba87079dcbfeb5f19f8d30bc17814139f19a9ae455faeabea3c7a7631cc'
OUT = CACHE / 'v4/ev'


def main():
    co = np.memmap(CACHE / 'd1058.bin', mode='r', dtype='<f4').reshape(-1, 3)
    tri = np.memmap(CACHE / 'd1061.bin', mode='r', dtype='<i4').reshape(-1, 3)
    ids, ann = F.selection(SOURCE_SHA)
    fit = json.loads((HERE / 'r7_02_real_skinfit.json').read_text(encoding='utf-8'))
    loops = list(F.cycles(F.census(tri[ids], len(co)), co))
    plain = list(F.cycles(F.census(tri[ids], len(co))))
    lid, tags, rep = F.caps(co, tri, ids)
    expect = [(len(lp), ann['contacts'][str(len(lp))]['triangles'], ann['contacts'][str(len(lp))]['patch'])
              for lp in loops]
    got = [(r['edges'], r['triangles'], r['patch']) for r in rep]
    fit_ok = {}
    plain_same = [bool(np.array_equal(a, b)) for a, b in zip(loops, plain)]
    off = 0
    for lp, r in zip(loops, rep):
        s = fit['loops'][str(len(lp))]
        if 'ring_ids' not in s:
            fit_ok[str(len(lp))] = {'ring_ids_equal': None, 'cap_face_ids_equal': None,
                                    'hair_ring': True}
            off += r['triangles']
            continue
        fit_ok[str(len(lp))] = {'ring_ids_equal': bool(np.array_equal(np.asarray(s['ring_ids']), lp)),
                                'cap_face_ids_equal': bool(np.array_equal(
                                    np.asarray(s['cap_face_ids']), lid[off:off + r['triangles']]))}
        off += r['triangles']
    legacy = {
        'rings_edges': [len(l) for l in loops],
        'plain_cycles_same': plain_same,
        'caps_triangles': [r['triangles'] for r in rep],
        'expected_records': [[e, t, p] for e, t, p in expect],
        'got_records': got,
        'records_exact': got == expect,
                'skinfit_ring_and_cap_ids': fit_ok,
        'annotation_selection_sha256': ann['ids_sha256'],
        'caps_selection_sha256': hashlib.sha256(ids).hexdigest(),
        'exact': bool(got == expect
                      and all(v['ring_ids_equal'] and v['cap_face_ids_equal']
                              for v in fit_ok.values() if not v.get('hair_ring'))
                      and all(plain_same)),
    }
    band_ids, band_ann = F.selection(SOURCE_SHA, F.BAND)
    boundary = F.census(tri[band_ids], len(co))
    try:
        list(F.cycles(boundary))
        pinch_rejected_without_co = False
    except ValueError:
        pinch_rejected_without_co = True
    band_loops = list(F.cycles(boundary, co))
    band_lid, band_tags, band_rep = F.caps(co, tri, band_ids)
    band_ok = []
    for lp, r in zip(band_loops, band_rep):
        c = band_ann['contacts_by_ring'][F.ring_sha(lp)]
        band_ok.append({'edges': len(lp), 'ring_sha': F.ring_sha(lp),
                        'caps_triangles': r['triangles'],
                        'contact_triangles': c['triangles'],
                        'caps_patch': r['patch'], 'contact_patch': c['patch'],
                        'match': r['triangles'] == c['triangles'] and r['patch'] == c['patch']})
    pinch = F.pinch_report(boundary, co)
    out = {
        'schema': 'r7_02_real_caps_regression.v1',
        'source_sha256': SOURCE_SHA,
        'legacy_annotation_sha256': F.mask_sha(),
        'band_annotation_sha256': F.mask_sha(F.BAND),
        'legacy': legacy,
        'band': {'faces': int(len(band_ids)), 'rings': sorted(len(l) for l in band_loops),
                 'pinch_rejected_without_co': pinch_rejected_without_co,
                 'pinch': pinch, 'rings_match_contacts': band_ok,
                 'all_match': all(x['match'] for x in band_ok),
                 'lid_triangles': int(len(band_lid))},
    }
    out['exact'] = bool(legacy['exact'] and out['band']['all_match']
                        and pinch_rejected_without_co)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'r7_02_real_caps_regression.json').write_text(json.dumps(out, indent=1) + '\n',
                                                         encoding='utf-8')
    print('CAPS_REGRESSION', json.dumps({'legacy': legacy['got_records'],
                                         'legacy_exact': legacy['exact'],
                                         'band_rings': sorted(len(l) for l in band_loops),
                                         'band_match': out['band']['all_match'],
                                         'exact': out['exact']}), flush=True)


if __name__ == '__main__':
    main()
