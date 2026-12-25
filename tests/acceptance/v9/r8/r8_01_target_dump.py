"""Read-only dump of the locked realistic SKIN vertex positions for alignment analysis."""
import argparse
from pathlib import Path
import sys

import bpy
import numpy as np


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--object', default='SKIN')
    parser.add_argument('--stem', default='target-skin')
    parser.add_argument('--out', required=True)
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    out = Path(args.out)
    obj = bpy.data.objects[args.object]
    mesh = obj.data
    n = len(mesh.vertices)
    coords = np.empty(n * 3, dtype=np.float32)
    mesh.vertices.foreach_get('co', coords)
    coords = coords.reshape(n, 3).astype(np.float64)
    matrix = np.array(obj.matrix_world, dtype=np.float64)
    coords = coords @ matrix[:3, :3].T + matrix[:3, 3]
    out.mkdir(parents=True, exist_ok=True)
    np.save(out / (args.stem + '-world.npy'), coords.astype(np.float32))
    report = {
        'source': bpy.data.filepath, 'object': obj.name, 'vertices': int(n),
        'boundsMin': coords.min(0).tolist(), 'boundsMax': coords.max(0).tolist(),
        'matrixWorld': matrix.tolist(), 'blender': bpy.app.version_string,
    }
    import json
    (out / (args.stem + '-dump.json')).write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('TARGET_DUMP ' + json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
