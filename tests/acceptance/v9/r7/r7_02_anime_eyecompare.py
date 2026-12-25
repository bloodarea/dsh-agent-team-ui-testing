"""R7-02-ANIME-FIX: eye appearance of the SPLIT eye patch vs the untouched merged copy.

The realistic line judged the geometric eye split on one number: the eye-disc MAE against
the pre-rework merged copy, restricted to the painted eye disc.  That is the number that
separated "rebuilt eyeball" (0.12) from "geometric split" (0.00447), so the anime line has
to report the same number on the same kind of region, measured the same way.

Renders, all under the frozen rig with a tight ORTHO camera centred on the measured eye
midpoint:
  * original  -- runs/v9-r7-01-anime/merged.blend, untouched (this is "before the split")
  * reworked  -- the split working copy (parts/r7_02_parts.blend)
Both at the same camera, same samples, same seed, so the difference is the split alone.

Regions:
  * eye_disc  -- frozen disc per eye (larger of the two half extents in eyeopen.json).
                 This broad paint estimate also covers fringe. Report the smaller
                 iris regions separately; do NOT substitute them in the frozen test.
  * seam_ring -- an annulus around each disc (1.15x .. 1.60x radius): this is where a
                 shallow closure fan would show up as pale radial shards

Usage:
  blender -b --factory-startup --python-exit-code 1 --python r7_02_anime_eyecompare.py -- \
      --merged <merged.blend> --parts <parts.blend> --out <evidence dir> --run <run dir> \
      [--anchors <original calibration dir>] [--actions 1] [--reopened <reopen.blend>]
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bpy
import numpy as np

import r7_02_lib as L


def args():
    a = sys.argv[sys.argv.index("--") + 1:]
    d = {}
    i = 0
    while i < len(a):
        if a[i].startswith("--"):
            d[a[i][2:].replace("-", "_")] = a[i + 1]
            i += 2
        else:
            i += 1
    return d


def wjson(p, o):
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f, indent=1, default=float)


def apply_rig(res, ortho, center):
    sc = bpy.context.scene
    for ob in list(bpy.data.objects):
        if ob.type in {"LIGHT", "CAMERA"}:
            bpy.data.objects.remove(ob, do_unlink=True)
    for e in L.RIG["engine_fallback"]:
        try:
            sc.render.engine = e
            break
        except Exception:
            continue
    sc.render.resolution_x = sc.render.resolution_y = int(res)
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = False
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    sc.view_settings.view_transform = L.RIG["view_transform"]
    try:
        sc.eevee.taa_render_samples = int(L.RIG["samples"])
    except Exception:
        pass
    sc.frame_set(1)
    if sc.world is None:
        sc.world = bpy.data.worlds.new("W")
    sc.world.use_nodes = True
    sc.world.node_tree.nodes["Background"].inputs[0].default_value = \
        tuple(L.RIG["world_color"])
    from mathutils import Vector
    k = 0.977177 / L.RIG["height_norm"]          # full body height of this asset
    for role, pos, energy, size in L.RIG["lights"]:
        ld = bpy.data.lights.new("L." + role, "AREA")
        ld.energy, ld.size = float(energy) * k * k, float(size) * k
        o = bpy.data.objects.new("L." + role, ld)
        sc.collection.objects.link(o)
        o.location = Vector(center) + Vector(pos) * k
        L.look_at(o, Vector(center))
    cd = bpy.data.cameras.new("Cam")
    cam = bpy.data.objects.new("Cam", cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = "ORTHO"
    cd.ortho_scale = float(ortho)
    cd.clip_start, cd.clip_end = 0.005, 100.0
    cam.location = (center[0] + 0.5, center[1], center[2])
    cam.rotation_euler = (np.pi / 2.0, 0.0, np.pi / 2.0)
    bpy.context.view_layer.update()
    return cam, {"type": "ORTHO", "ortho_scale": float(ortho), "resolution": int(res),
                 "center_y": round(float(center[1]), 6),
                 "center_z": round(float(center[2]), 6),
                 "mpp_mm": round(float(ortho) / res * 1000, 5)}


def disc_mask(res, ortho, center, eyes, r_scale, ring=False):
    """Union of per-eye discs (or annuli) in image pixels."""
    mpp = ortho / res
    m = np.zeros((res, res), dtype=bool)
    ri = np.repeat(np.arange(res)[:, None], res, axis=1)
    ci = np.repeat(np.arange(res)[None, :], res, axis=0)
    Y = (ci + 0.5 - res / 2.0) * mpp + center[1]
    Z = (res / 2.0 - (ri + 0.5)) * mpp + center[2]
    for (ey, ez, r) in eyes:
        d = np.hypot(Y - ey, Z - ez)
        if ring:
            m |= (d >= r * 1.15) & (d <= r * r_scale)
        else:
            m |= d <= r * r_scale
    return m


def local_regions(res, ortho, center, vis):
    # These diagnostics never change the original disc, ring or verdict.
    row, col = np.ogrid[:res, :res]
    y = (center[1] + (col + .5 - res / 2) * ortho / res) * 1000
    z = (center[2] + (res / 2 - row - .5) * ortho / res) * 1000
    regions = {}
    for side in ('L', 'R'):
        anchor = vis['eye_band']['per_side'][side]
        if not anchor['detected']:
            raise ValueError('missing iris anchor ' + side)
        y0, y1 = anchor['y_range_mm']
        z0, z1 = anchor['z_range_mm']
        regions['EYE_' + side] = (y >= y0) & (y <= y1) & (z >= z0) & (z <= z1)
    # Fixed location of the comb artifact in the original 75 mm / 1024 render.
    regions['fringe_left'] = (y < -27.39) & (z < 419.09) & (z > 386.65)
    regions['fringe_lower_left'] = (y < -24) & (z <= 386.65)
    regions['fringe_lower_right'] = (y > 24) & (z <= 386.65)
    return regions


def compare_regions(before, after, regions):
    return {name: L.diff_metrics(before, after, mask=m) for name, m in regions.items()}


def actions(run, visible, regions):
    """Swap in a real independent mesh; never edit source slots or save test colors."""
    sc = bpy.context.scene
    if sc.objects.get('GLASSES') is not None:
        raise ValueError('unexpected GLASSES on the anime asset')
    records = {}
    for name in ('EYE_L', 'EYE_R'):
        ob = sc.objects[name]
        source = ob.data
        if ob.hide_render:
            raise ValueError(name + ' is already hidden')
        rec = records[name] = {'original_mesh': source.name}

        def capture(tag):
            path = L.render_to(os.path.join(run, name + '_close_' + tag + '.png'))
            rec[tag] = {'path': path, 'sha256': L.fsha(path),
                        'vs_visible': compare_regions(visible, L.load_png(path), regions)}

        replacement = source.copy()
        material = bpy.data.materials.new(name + '_replacement')
        material.use_nodes = True
        bs = next(n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        bs.inputs['Base Color'].default_value = (.04, .30, .55, 1.)
        for i in range(len(replacement.materials)):
            replacement.materials[i] = material
        rec['replacement_mesh'] = replacement.name
        try:
            ob.hide_render = True
            capture('hidden')
            ob.hide_render = False
            ob.data = replacement
            capture('replaced')
        finally:
            ob.hide_render = False
            ob.data = source
            bpy.data.meshes.remove(replacement)
            bpy.data.materials.remove(material)
        capture('reassembled')
    return records


def main():
    A = args()
    out, run = A["out"], A["run"]
    res = int(A.get("res", 1024))
    ortho = float(A.get("ortho", 0.075))
    calibration = A.get('anchors', out)
    op_path = os.path.join(calibration, 'r7_02_anime_eyeopen.json')
    vis_path = os.path.join(calibration, 'r7_02_anime_eyevis.json')
    with open(op_path, encoding="utf-8") as f:
        op = json.load(f)
    with open(vis_path, encoding="utf-8") as f:
        vis = json.load(f)
    with open(os.path.join(out, 'r7_02_split.json'), encoding='utf-8') as f:
        split = json.load(f)
    orig_sha, new_sha = L.fsha(A['merged']), L.fsha(A['parts'])
    if (orig_sha, new_sha) != (split['source_sha256'], split['out_sha256']):
        raise ValueError('comparison inputs do not match this split')

    # eye centres + radii: the ray-cast anchors are the most reliable centre (they are on
    # visible geometry), and the painted-opening extent gives the radius
    eyes = []
    for side in ("L", "R"):
        a = vis["eye_band"]["per_side"][side]
        o = op["eyes"][side]
        ey = float(a["center_y_mm"]) / 1000.0
        ez = float(a["center_z_mm"]) / 1000.0
        r = max(float(o["half_w_mm"]), float(o["half_h_mm"])) / 1000.0
        eyes.append((ey, ez, r))
    cy = float(np.mean([e[0] for e in eyes]))
    cz = float(np.mean([e[1] for e in eyes]))
    center = [0.09, cy, cz]      # x does not matter for an ortho front view

    # ---- render the untouched merged copy ---------------------------------
    L.open_blend(A["merged"])
    cam, caminfo = apply_rig(res, ortho, center)
    p_orig = L.render_to(os.path.join(run, "cmp_original.png"))
    a_orig = L.load_png(p_orig)

    # ---- render the split working copy -----------------------------------
    L.open_blend(A["parts"])
    cam, _ = apply_rig(res, ortho, center)
    p_new = L.render_to(os.path.join(run, "cmp_reworked.png"))
    a_new = L.load_png(p_new)

    disc = disc_mask(res, ortho, center, eyes, 1.0)
    ring = disc_mask(res, ortho, center, eyes, 1.60, ring=True)
    full = np.ones((res, res), dtype=bool)
    regions = local_regions(res, ortho, center, vis)

    meas = {
        "eye_disc_px": int(disc.sum()),
        "seam_ring_px": int(ring.sum()),
        "eye_disc": L.diff_metrics(a_orig, a_new, mask=disc),
        "seam_ring": L.diff_metrics(a_orig, a_new, mask=ring),
        "full_frame": L.diff_metrics(a_orig, a_new, mask=full),
        "outside_disc_and_ring": L.diff_metrics(a_orig, a_new,
                                               mask=~(disc | ring)),
    }
    rec = {
        "schema": "r7_02_eye_compare.v2",
        "tag": "anime",
        "question": ("geometric SPLIT of the painted eye region: does the eye still look "
                     "like the pre-split merged copy?"),
        "camera": caminfo,
        "original_blend": A["merged"], "original_sha256": orig_sha,
        "reworked_blend": A["parts"], "reworked_sha256": new_sha,
        "renders": {"original": p_orig, "reworked": p_new},
        "eye_centres_mm": [[round(e[0] * 1000, 2), round(e[1] * 1000, 2),
                            round(e[2] * 1000, 2)] for e in eyes],
        'calibration': {'source_sha256': vis['blend_sha256'],
                        'reused': vis['blend_sha256'] != orig_sha,
                        'frozen_files': {p: L.fsha(p) for p in (op_path, vis_path)},
                        'split_iris_centres_m': {s: v['iris_center'] for s, v in
                                                split['eye_measure']['sides'].items()}},
        'shipped': 'original textured eye patches; socket construction: ' +
                   split['carve']['cap_loop_detail'][0]['mode'],
        'diagnostic_regions': compare_regions(a_orig, a_new, regions),
        "measurements": meas,
    }
    # ---- verdict: same bar the realistic line used ------------------------
    BAR = 0.02
    mae = meas["eye_disc"]["mae"]
    rec["bar_disc_mae"] = BAR
    if mae is None:
        rec["verdict"] = "INCONCLUSIVE"
        rec["reason"] = "empty disc mask"
    elif mae <= BAR:
        rec["verdict"] = "equivalent at normal viewing distance"
        rec["reason"] = ("eye-disc MAE %.5f (bar %.2f), %.1f%% of disc pixels changed "
                         "by more than one code value"
                         % (mae, BAR, 100 * meas["eye_disc"]["frac_gt_1q"]))
    else:
        rec["verdict"] = "visibly different"
        rec["reason"] = ("eye-disc MAE %.5f exceeds the %.2f bar" % (mae, BAR))
    wjson(os.path.join(out, "r7_02_eye_compare.json"), rec)
    if A.get('actions') == '1':
        diagnostics = {'schema': 'r7_02_anime_close_actions.v1', 'parts_sha256': new_sha,
                       'camera': caminfo, 'visible': p_new, 'visible_sha256': L.fsha(p_new),
                       'note': 'functional closeups only; shared C/D/E remain authoritative',
                       'parts': actions(run, a_new, regions)}
        if A.get('reopened'):
            L.open_blend(A['reopened'])
            apply_rig(res, ortho, center)
            reopened = L.render_to(os.path.join(run, 'cmp_reopened.png'))
            diagnostics['reopened'] = {'path': reopened, 'blend_sha256': L.fsha(A['reopened']),
                                       'vs_visible': compare_regions(a_new, L.load_png(reopened), regions)}
        wjson(os.path.join(out, 'r7_02_anime_close_actions.json'), diagnostics)
    L.log("EYECOMPARE_OK", json.dumps({
        "disc_mae": mae, "disc_px": meas["eye_disc_px"],
        "ring_mae": meas["seam_ring"]["mae"],
        "full_mae": meas["full_frame"]["mae"],
        "outside_mae": meas["outside_disc_and_ring"]["mae"],
        "verdict": rec["verdict"]}, default=float))
    sys.stdout.flush()
    os._exit(0)


# Guarded so the render helpers (apply_rig / disc_mask / wjson) can be imported by the
# normals-attribution probe without re-running the whole comparison.
if __name__ == "__main__":
    main()
