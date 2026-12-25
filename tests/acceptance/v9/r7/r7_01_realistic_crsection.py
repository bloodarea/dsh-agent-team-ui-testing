"""R7-01 realistic: ASCII cross-section maps (read-only geometry inspection).

Usage: blender -b --factory-startup --python-exit-code 1 --python r7_01_realistic_crsection.py \
          -- <blend> <kind> <out.txt>
"""
import sys
import numpy as np
import bpy


def draw(co, z0, xlo, xhi, ylo, yhi, nx, ny):
    m = (co[:, 2] >= z0) & (co[:, 2] < z0 + 0.004)
    p = co[m]
    if len(p) == 0:
        return f"z={z0:+.3f} empty"
    ix = np.clip(((p[:, 0] - xlo) / (xhi - xlo) * nx).astype(int), 0, nx - 1)
    iy = np.clip(((p[:, 1] - ylo) / (yhi - ylo) * ny).astype(int), 0, ny - 1)
    g = np.zeros((ny, nx), dtype=int)
    np.add.at(g, (iy, ix), 1)
    chars = " .:-=+*#%@"
    lines = [f"z={z0:+.3f} n={len(p)}  x[{xlo},{xhi}] y[{ylo},{yhi}]"]
    for r in range(ny - 1, -1, -1):
        row = "".join(chars[min(9, g[r, c] // 3)] if g[r, c] else " " for c in range(nx))
        lines.append(f"{ylo + (r + 0.5) * (yhi - ylo) / ny:+.3f} |{row}|")
    return "\n".join(lines)


def main():
    a = sys.argv[sys.argv.index("--") + 1:]
    blend, kind, outp = a[0], a[1], a[2]
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    me = [o for o in bpy.data.objects if o.type == "MESH"][0].data
    co = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    out = []
    if kind == "body":
        for z in np.arange(0.20, 0.44, 0.02):
            out.append(draw(co, z, -0.10, 0.10, -0.14, 0.14, 50, 28))
    else:
        for z in np.arange(-0.49, -0.21, 0.02):
            out.append(draw(co, z, -0.16, 0.16, -0.18, 0.18, 40, 24))
        for z in np.arange(-0.49, -0.25, 0.03):
            out.append(draw(co, z, -0.42, 0.42, -0.45, 0.45, 48, 26))
    open(outp, "w", encoding="utf-8").write("\n\n".join(out))
    print("CROSS_OK", outp)


main()
