"""R7-01 anime: dump vertex coordinates/normals to .npy for offline numpy analysis.

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_01_anime_dump.py -- <blend> <out_prefix>
"""
import sys
from pathlib import Path

import bpy
import numpy as np


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    blend = argv[0]
    prefix = Path(argv[1])
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    ob = [o for o in bpy.data.objects if o.type == "MESH"][0]
    me = ob.data
    nv = len(me.vertices)
    co = np.empty(nv * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    np.save(str(prefix) + ".co.npy", co.reshape(-1, 3))
    nr = np.empty(nv * 3, dtype=np.float32)
    me.vertex_normals.foreach_get("vector", nr)
    np.save(str(prefix) + ".no.npy", nr.reshape(-1, 3))
    nf = len(me.polygons)
    ls = np.empty(nf, dtype=np.int32)
    lt = np.empty(nf, dtype=np.int32)
    me.polygons.foreach_get("loop_start", ls)
    me.polygons.foreach_get("loop_total", lt)
    lv = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get("vertex_index", lv)
    np.save(str(prefix) + ".loopv.npy", lv)
    np.save(str(prefix) + ".loopstart.npy", ls)
    np.save(str(prefix) + ".looptotal.npy", lt)
    print("DUMP_OK", nv, nf, int(lt.max()), "->", prefix)
    sys.stdout.flush()


main()
