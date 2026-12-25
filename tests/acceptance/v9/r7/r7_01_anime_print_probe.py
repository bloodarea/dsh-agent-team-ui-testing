import json, sys
for name in ['head', 'body']:
    d = json.load(open(f'tests/acceptance/runs/v9-r7-01-anime/probe/{name}_probe.json', encoding='utf-8'))
    ob = [o for o in d['objects'] if o['type'] == 'MESH'][0]
    print('==', name, ob.get('name'), ob.get('verts'), ob.get('polys'), 'bbox', [round(x, 4) for x in ob['bbox_min']], [round(x, 4) for x in ob['bbox_max']], 'uv', ob.get('uv_layers'), 'mats', ob.get('materials'), 'vg', ob.get('vertex_groups'), 'mods', ob.get('modifiers'))
    print('images', [(i['name'], i['size']) for i in d['images']])
    print(' z0      z1      n     rp10   rp50   rp90   rmax    xmin   xmax   ymin   ymax')
    for p in ob['z_profile']:
        if p['n'] == 0:
            print(f"{p['z0']:.4f} {p['z1']:.4f}      0")
            continue
        print(f"{p['z0']:.4f} {p['z1']:.4f} {p['n']:6d} {p['r_p10']:.3f} {p['r_p50']:.3f} {p['r_p90']:.3f} {p['r_max']:.3f}  {p['x_min']:.3f} {p['x_max']:.3f} {p['y_min']:.3f} {p['y_max']:.3f}")
