"""O-01 diagnosis: what did the old body cut rules delete, and where?

Reproduces the r7_01_anime_merge.py body classification (colour classes from the packed
Color texture, hair shells from all-hair triangles) and prints, for each of the three old
delete rules, the face count and its spatial distribution (neck cylinder vs chest / front
vs back), so the chest destruction can be attributed.
"""
import sys

import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
body_blend = argv[0]
BODY_CUT_Z = 0.3355
BODY_NECK_CUT_Z = 0.3285
NECK_AXIS = (0.049, -0.0006)
NECK_R = 0.045


def rgb_to_hsv(r, g, b):
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    df = mx - mn
    s = np.where(mx > 1e-6, df / np.maximum(mx, 1e-6), 0.0)
    rc = np.where(df > 1e-9, (mx - r) / np.maximum(df, 1e-9), 0)
    gc = np.where(df > 1e-9, (mx - g) / np.maximum(df, 1e-9), 0)
    bc = np.where(df > 1e-9, (mx - b) / np.maximum(df, 1e-9), 0)
    h = np.where(mx == r, bc - gc, np.where(mx == g, 2.0 + rc - bc, 4.0 + gc - rc))
    return (h / 6.0) % 1.0, s, mx


bpy.ops.wm.open_mainfile(filepath=body_blend, load_ui=False, use_scripts=False)
obj = [o for o in bpy.data.objects if o.type == "MESH"][0]
me = obj.data
img = None
for slot in obj.material_slots:
    for n in slot.material.node_tree.nodes:
        if n.type == "TEX_IMAGE" and n.image and n.image.name.startswith("Color_"):
            img = n.image
w, h = int(img.size[0]), int(img.size[1])
px = np.empty(w * h * 4, np.float32)
img.pixels.foreach_get(px)
px = px.reshape(-1, 4)
nv = len(me.vertices)
co = np.empty(nv * 3, np.float32)
me.vertices.foreach_get("co", co)
co = co.reshape(-1, 3)
lv = np.empty(len(me.loops), np.int32)
me.loops.foreach_get("vertex_index", lv)
tri = lv.reshape(-1, 3)
uv = np.empty(len(me.loops) * 2, np.float32)
me.uv_layers.active.data.foreach_get("uv", uv)
uv = uv.reshape(-1, 2)
ix = np.clip((uv[:, 0] * w).astype(np.int64) % w, 0, w - 1)
iy = np.clip((uv[:, 1] * h).astype(np.int64) % h, 0, h - 1)
col = px[iy * w + ix, :3]
acc = np.zeros((nv, 3))
cnt = np.zeros(nv)
np.add.at(acc, lv, col)
np.add.at(cnt, lv, 1.0)
vc = acc / np.maximum(cnt, 1)[:, None]
hh, ss, vv = rgb_to_hsv(vc[:, 0], vc[:, 1], vc[:, 2])
hair = (ss > 0.35) & (hh > 0.01) & (hh < 0.10) & (vv > 0.25)
skin = (~hair) & (ss > 0.06) & (ss <= 0.35) & (hh > 0.01) & (hh < 0.12) & (vv > 0.55)
cloth = (ss <= 0.10) & (vv > 0.55)
cls = np.zeros(nv, np.uint8)
cls[skin] = 1
cls[hair] = 2
cls[cloth] = 3
fcls = cls[tri]
fzmin = co[tri][:, :, 2].min(axis=1)
skin_maj = (fcls == 1).sum(1) >= 2
c = co[tri].mean(axis=1)
r = np.hypot(c[:, 0] - NECK_AXIS[0], c[:, 1] - NECK_AXIS[1])
front = c[:, 0] > 0.02
ruleA = fzmin > BODY_CUT_Z
ruleB = skin_maj & (fzmin > BODY_NECK_CUT_Z) & ~ruleA
print("faces", len(tri))


def rep(tag, m):
    if m.sum() == 0:
        print(tag, "0")
        return
    cc = c[m]
    print("%s n=%d  z=[%.3f,%.3f]  x=[%.3f,%.3f]  r_neck: med=%.3f max=%.3f  "
          "chest_front(x>0.06)=%d  neckCyl(r<%.3f)=%d  materials=%s"
          % (tag, int(m.sum()), cc[:, 2].min(), cc[:, 2].max(), cc[:, 0].min(), cc[:, 0].max(),
             float(np.median(r[m])), float(r[m].max()), int((m & front & (c[:, 0] > 0.06)).sum()),
             NECK_R, int((m & (r < NECK_R)).sum()),
             "single material"))


rep("ruleA  z_min > 0.3355 (head cut)", ruleA)
rep("ruleB  skin_majority & z_min > 0.3285", ruleB)
print("ruleB class breakdown of deleted faces:",
      {"skin": int((ruleB & skin_maj).sum()),
       "cloth_maj": int((ruleB & ((fcls == 3).sum(1) >= 2)).sum()),
       "unknown_maj": int((ruleB & ((fcls == 0).sum(1) >= 2)).sum())})
# what fraction of the chest surface (z 0.28..0.33, x>0.06) is deleted by ruleB
chest = (c[:, 2] > 0.28) & (c[:, 2] < 0.335) & (c[:, 0] > 0.06)
print("chest faces z 0.28-0.335 x>0.06:", int(chest.sum()),
      "deleted by ruleB:", int((chest & ruleB).sum()),
      "of which skin_maj:", int((chest & ruleB & skin_maj).sum()))
# old hair-shell deletion
is_hair = (fcls == 2).all(1)
idx = np.nonzero(is_hair)[0]
print("all-hair faces:", len(idx))
if len(idx):
    parent = np.arange(len(idx), dtype=np.int64)

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    first = {}
    sub = tri[idx]
    for k in range(len(idx)):
        a, b, d = sub[k]
        for u, v in ((a, b), (b, d), (d, a)):
            key = (u, v) if u < v else (v, u)
            j = first.get(key)
            if j is None:
                first[key] = k
            else:
                ru, rv = find(j), find(k)
                if ru != rv:
                    parent[max(ru, rv)] = min(ru, rv)
    roots = np.array([find(i) for i in range(len(idx))], dtype=np.int64)
    uniq, inv = np.unique(roots, return_inverse=True)
    sizes = np.bincount(inv)
    zmax = np.array([co[tri[idx[inv == k]]][:, :, 2].max() for k in range(len(uniq))])
    keep = (sizes >= 500) & (zmax >= 0.30)
    print("hair shells:", len(uniq), "kept:", int(keep.sum()), "kept faces:", int(sizes[keep].sum()))
    kept_mask = np.zeros(len(tri), bool)
    kept_mask[idx[keep[inv]]] = True
    rm = kept_mask
    cc = c[rm]
    print("hair-shell deleted faces z=[%.3f,%.3f] chest-region(x>0.06,r>0.045)=%d neck-cyl=%d"
          % (cc[:, 2].min(), cc[:, 2].max(), int((rm & (c[:, 0] > 0.06) & (r > 0.045)).sum()),
             int((rm & (r < 0.045)).sum())))
    print("hair faces above z 0.3355:", int((rm & (fzmin > 0.3355)).sum()),
          "| below:", int((rm & (fzmin <= 0.3355)).sum()))
sys.stdout.flush()
