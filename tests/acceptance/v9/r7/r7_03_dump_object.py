"""R7-03 mesh vertex dump for one object (world space), read-only."""
import argparse
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE))

import bpy  # noqa: E402


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--blend", required=True)
    ap.add_argument("--match", action="append", required=True)
    opt = ap.parse_args(argv)
    blend = Path(opt.blend)
    if not blend.is_absolute():
        blend = (ROOT / blend).resolve()
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    scene = bpy.context.scene
    for pat in opt.match:
        for o in scene.objects:
            if o.type != "MESH" or pat not in o.name:
                continue
            print("OBJ", o.name, "verts", len(o.data.vertices), "polys", len(o.data.polygons))
            for v in o.data.vertices:
                w = o.matrix_world @ v.co
                print("   v%-3d world=(%.4f, %.4f, %.4f)" % (v.index, w.x, w.y, w.z))
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
