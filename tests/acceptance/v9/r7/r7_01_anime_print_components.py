import json
for n in ['head', 'body']:
    d = json.load(open(f'tests/acceptance/runs/v9-r7-01-anime/probe/{n}_components.json', encoding='utf-8'))
    k = [x for x in d if x != 'file'][0]
    comps = d[k]['components']
    print('====', n, 'verts', d[k]['verts'], 'ncomp', d[k]['ncomp'], 'shown', len(comps))
    # sort by zmin
    for c in sorted(comps, key=lambda c: c['bbox_min'][2]):
        print(f"v={c['verts']:6d} z[{c['bbox_min'][2]:+.3f},{c['bbox_max'][2]:+.3f}] x[{c['bbox_min'][0]:+.3f},{c['bbox_max'][0]:+.3f}] y[{c['bbox_min'][1]:+.3f},{c['bbox_max'][1]:+.3f}]")
