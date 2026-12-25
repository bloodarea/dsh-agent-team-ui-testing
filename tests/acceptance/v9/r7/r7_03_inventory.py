"""R7-03 inventory: object names, materials, mesh stats per scene (read-only)."""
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
    opt = ap.parse_args(argv)
    blend = Path(opt.blend)
    if not blend.is_absolute():
        blend = (ROOT / blend).resolve()
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    scene = bpy.context.scene
    print("SCENE", scene.name, "objects", len(scene.objects))
    print("-- collections --", [c.name for c in bpy.data.collections])
    print("-- materials --")
    for m in bpy.data.materials:
        print("   %-34s users=%d" % (m.name, m.users))
    print("-- objects --")
    for o in scene.objects:
        mats = [s.material.name if s.material else None for s in o.material_slots]
        print("   %-40s type=%-8s verts=%-5s mats=%s"
              % (o.name[:40], o.type,
                 len(o.data.vertices) if o.type == "MESH" else "-", mats))
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
