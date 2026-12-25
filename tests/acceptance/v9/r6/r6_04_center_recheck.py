import bpy, numpy as np, json, sys, os
ORIG = (0.03068510675802827, -0.010328743141144514, 0.47427791853745777)
R = 0.0045
TH = 1e-12
paths = {
 'body_c2': r"F:\SourceCodeLibrary\Projects\dsh-agent-team-ui-testing\tests\acceptance\evidence\v9\r6\r6-04\existing_rework\body_c2\repaired.blend",
 'body_c3': r"F:\SourceCodeLibrary\Projects\dsh-agent-team-ui-testing\tests\acceptance\evidence\v9\r6\r6-04\existing_rework\body_c3\repaired.blend",
}
out = {}
for k, p in paths.items():
    bpy.ops.wm.open_mainfile(filepath=p)
    obj = [o for o in bpy.data.objects if o.type == 'MESH'][0]
    mesh = obj.data
    area = np.empty(len(mesh.polygons), dtype=np.float64)
    mesh.polygons.foreach_get('area', area)
    cent = np.empty(len(mesh.polygons) * 3, dtype=np.float64)
    mesh.polygons.foreach_get('center', cent)
    cent = cent.reshape(-1, 3)
    d = np.linalg.norm(cent - np.array(ORIG), axis=1)
    m = d <= R
    out[k] = {'faces': int(len(mesh.polygons)), 'faces_within_R_orig_center': int(np.count_nonzero(m)),
              'zero_area_within_R_orig_center': int(np.count_nonzero((area <= TH) & m)),
              'min_area_within_R': float(area[m].min()) if np.any(m) else None}
print('RECHECK ' + json.dumps(out))
sys.stdout.flush(); os._exit(0)
