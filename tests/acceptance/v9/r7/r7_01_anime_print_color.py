import json
for n in ['body', 'head']:
    d = json.load(open(f'tests/acceptance/runs/v9-r7-01-anime/probe/{n}_color.json', encoding='utf-8'))
    print('==', n, d['class_counts'], 'means', d['mean_color'])
    for r in d['z_rows']:
        print(r['z0'], r['n'], 'skin', r.get('skin', 0), r.get('skin_x'), r.get('skin_y'), 'hair', r.get('hair', 0),
              r.get('hair_x'), r.get('hair_y'), 'cloth', r.get('cloth', 0), r.get('cloth_x'), r.get('cloth_y'))
