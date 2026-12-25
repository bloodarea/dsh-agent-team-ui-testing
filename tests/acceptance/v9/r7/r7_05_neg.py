"""R7-05 deliberate-failure cases + preflight guard for the R7-03 support model.

The R7-03 measurement understands two things that the raw script does *not*
check for itself, and both fail **silently** when violated:

``floor missing``
    ``floor_surface`` falls back to ``(0.0, None)`` when no floor-like object is
    found, and ``gap_below`` then reports the synthetic ``"floor_surface"`` at
    z=0 for every object.  Every part therefore looks grounded and the run
    reports ``floating = 0`` -- a clean bill of health for a scene with no
    ground at all.

``tolerances tampered``
    ``TOL`` is a plain module dict.  Raising ``support_patch_min`` above 1.0
    makes every support test fail and turns a clean scene into a wall of
    ``floating`` verdicts.

This file is the negative-case harness for those two inputs, and doubles as the
preflight guard the workflow document tells you to call: ``check_tol`` and
``check_anchors`` are pure-python and importable without Blender.

Run the negative cases on real geometry (one Blender invocation):

    "D:/Blender 5.3/blender.exe" -b --factory-startup --python-exit-code 1 \
        --python tests/acceptance/v9/r7/r7_05_neg.py -- \
        --scene canteen \
        --blend tests/acceptance/runs/v9-r7-03/canteen/fixed.blend \
        --out tests/acceptance/runs/v9-r7-05/neg

Run the tolerance guard alone (no Blender needed):

    python -B tests/acceptance/v9/r7/r7_05_neg.py --tol-only

Exit codes
----------
0   every bad input was rejected with an explicit reason (negative cases pass)
4   at least one bad input slipped through -- the pitfall was reproduced
2   bad command line / missing blend
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE))

import r7_03_common as C  # noqa: E402  (bpy is imported lazily inside functions)

# Snapshot of the pre-registered thresholds, taken before anything can mutate
# them.  Anything that no longer matches this is a tampered tolerance block.
PRE_REGISTERED = json.loads(json.dumps(C.TOL))

SHARE_KEYS = ("support_patch_min", "attach_overlap_min", "scale_rel_error",
              "sunk_below_floor_m")
POSITIVE_KEYS = ("contact_m", "contact_range_m", "assembly_range_m",
                 "sink_report_m", "instance_consistency_m", "grid_step_m",
                 "clearance_target_m", "float_report_min_m",
                 "attach_host_volume_ratio")


def check_tol(tol, baseline=None):
    """Explicit rejections for an unusable tolerance block.

    Returns a list of ``"<code>: <human reason>"`` strings; empty means usable.
    """
    errors = []
    baseline = PRE_REGISTERED if baseline is None else baseline
    missing = [k for k in baseline if k not in tol]
    if missing:
        errors.append("tol_missing: %s" % ", ".join(missing))
    extra = [k for k in tol if k not in baseline]
    if extra:
        errors.append("tol_unknown: %s" % ", ".join(extra))
    for key in SHARE_KEYS:
        v = tol.get(key)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not (0.0 < v <= 1.0):
            errors.append("tol_not_a_share: %s=%r must be in (0, 1]" % (key, v))
    for key in POSITIVE_KEYS:
        v = tol.get(key)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0.0:
            errors.append("tol_not_positive: %s=%r must be > 0" % (key, v))
    band = tol.get("walk_band_m")
    if (not isinstance(band, (list, tuple)) or len(band) != 2
            or not (0.0 <= band[0] < band[1])):
        errors.append("tol_bad_band: walk_band_m=%r must be [lo, hi] with 0 <= lo < hi"
                      % (band,))
    if not errors:
        if tol["contact_m"] > tol["assembly_range_m"]:
            errors.append("tol_order: contact_m=%r must be <= assembly_range_m=%r"
                          % (tol["contact_m"], tol["assembly_range_m"]))
        if json.loads(json.dumps(tol)) != json.loads(json.dumps(baseline)):
            errors.append("tol_tampered: block no longer equals the pre-registered TOL")
    return errors


def check_anchors(floor_name, structure_names):
    """Explicit rejections for a scene with no ground and/or no structure shell."""
    errors = []
    if floor_name is None:
        errors.append("anchor_no_floor: floor_surface() found no floor-like object "
                      "(it fell back to z=0.0)")
    if not structure_names:
        errors.append("anchor_no_structure: no object matches is_structure() "
                      "(Scene.*/Room.* + slab|floor|wall|ceiling|roof|ground|soil|pavement)")
    return errors


# --------------------------------------------------------------------------- #
# Blender-side measurement
# --------------------------------------------------------------------------- #
def measure(scene):
    """Minimal replica of what r7_03_probe.py measures (no render, no files)."""
    objs = C.scene_objects(scene)
    snaps = {o.name: C.mesh_snapshot(o) for o in objs}
    floor_z, floor_name = C.floor_surface(scene, objs)
    started = time.time()
    contact = C.contact_graph(scene, snaps, objs, floor_z)
    return {
        "objectCount": len(objs),
        "floor": {"surfaceZ_m": round(floor_z, 4), "object": floor_name},
        "structureNames": [n for n in snaps if C.is_structure(n)],
        "classCounts": contact["classCounts"],
        "floatingCount": len(contact["floatingObjects"]),
        "floatingSample": sorted(contact["floatingObjects"])[:8],
        "sunkCount": len(contact["sunkObjects"]),
        "notAssessable": sorted(contact["notAssessableObjects"])[:8],
        "tolerances": json.loads(json.dumps(C.TOL)),
        "contactSeconds": round(time.time() - started, 2),
    }


def case_floor_missing(blend, scene_name):
    """Delete every structure mesh in memory (the .blend is never saved)."""
    import bpy
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    scene = bpy.context.scene
    doomed = [o for o in C.scene_objects(scene) if C.is_structure(o.name)]
    doomed_names = sorted(o.name for o in doomed)  # name is invalid after removal
    for obj in doomed:
        bpy.data.objects.remove(obj, do_unlink=True)
    bpy.context.view_layer.update()
    raw = measure(scene)
    raw["removedStructureObjects"] = doomed_names
    raw["guard"] = check_anchors(raw["floor"]["object"], raw["structureNames"])
    return raw


def case_tol_tampered(blend, scene_name):
    """Impossible share thresholds: every support test must now fail."""
    import bpy
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    scene = bpy.context.scene
    C.TOL.clear()
    C.TOL.update(PRE_REGISTERED)
    C.TOL["support_patch_min"] = 1.5
    C.TOL["attach_overlap_min"] = 1.5
    try:
        raw = measure(scene)
    finally:
        C.TOL.clear()
        C.TOL.update(PRE_REGISTERED)
    raw["guard"] = check_tol(raw["tolerances"])
    return raw


def run_tol_only():
    errors = check_tol(PRE_REGISTERED)
    print("R705_NEG_TOL pre_registered_errors=%d" % len(errors))
    for e in errors:
        print("  " + e)
    bad = dict(PRE_REGISTERED)
    bad["support_patch_min"] = 1.5
    bad_errors = check_tol(bad)
    print("R705_NEG_TOL tampered_errors=%d" % len(bad_errors))
    for e in bad_errors:
        print("  " + e)
    ok = not errors and any(e.startswith("tol_not_a_share") for e in bad_errors)
    print("R705_NEG_TOL_OK" if ok else "R705_NEG_TOL_FAIL")
    return 0 if ok else 4


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    ap = argparse.ArgumentParser()
    ap.add_argument("--blend", default="")
    ap.add_argument("--scene", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--tol-only", action="store_true")
    opt = ap.parse_args(argv)
    if opt.tol_only:
        return run_tol_only()
    if not opt.blend or not opt.out:
        print("R705_NEG_USAGE need --blend and --out")
        return 2
    blend = Path(opt.blend)
    if not blend.is_absolute():
        blend = (ROOT / blend).resolve()
    if not blend.is_file():
        print("R705_NEG_USAGE missing blend", blend)
        return 2
    out = opt.out if Path(opt.out).is_absolute() else str(ROOT / opt.out)
    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)

    payload = {
        "schema": "v9_r7_05_neg.v1",
        "task": "R7-05",
        "purpose": "deliberate-failure cases for the R7-03 support-chain model",
        "scene": opt.scene,
        "blend": str(blend),
        "blenderVersion": None,
        "preRegisteredTolerance": PRE_REGISTERED,
        "cases": {},
    }
    import bpy
    payload["blenderVersion"] = bpy.app.version_string

    # 0. sanity: the same blend measured untouched must be clean (normal case)
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    clean = measure(bpy.context.scene)
    payload["cases"]["normal_untouched"] = dict(clean, guard=check_anchors(
        clean["floor"]["object"], clean["structureNames"]))
    print("R705_NEG_CASE normal_untouched floating=%d sunk=%d floor=%s guards=%d"
          % (clean["floatingCount"], clean["sunkCount"],
             clean["floor"]["object"], len(payload["cases"]["normal_untouched"]["guard"])))

    # 1. deliberate failure: no ground / no structure shell
    no_floor = case_floor_missing(blend, opt.scene)
    payload["cases"]["no_floor"] = no_floor
    print("R705_NEG_CASE no_floor removedStructure=%d floor=%s structure=%d "
          "RAW_floating=%d guards=%d"
          % (len(no_floor["removedStructureObjects"]), no_floor["floor"]["object"],
             len(no_floor["structureNames"]), no_floor["floatingCount"],
             len(no_floor["guard"])))
    for reason in no_floor["guard"]:
        print("R705_NEG_REJECT no_floor " + reason)

    # 2. deliberate failure: impossible tolerance block
    tampered = case_tol_tampered(blend, opt.scene)
    payload["cases"]["tol_tampered"] = tampered
    print("R705_NEG_CASE tol_tampered support_patch_min=%r attach_overlap_min=%r "
          "RAW_floating=%d guards=%d"
          % (tampered["tolerances"]["support_patch_min"],
             tampered["tolerances"]["attach_overlap_min"],
             tampered["floatingCount"], len(tampered["guard"])))
    for reason in tampered["guard"]:
        print("R705_NEG_REJECT tol_tampered " + reason)

    rejected = {name: bool(case["guard"]) for name, case in payload["cases"].items()
                if name != "normal_untouched"}
    payload["rejected"] = rejected
    payload["exitCode"] = 0 if all(rejected.values()) else 4
    C.dump(out_dir / "neg.json", payload)
    print("R705_NEG_OUT %s" % (out_dir / "neg.json"))
    print("R705_NEG_OK rejected=%s" % json.dumps(rejected, sort_keys=True)
          if all(rejected.values()) else
          "R705_NEG_LEAK rejected=%s" % json.dumps(rejected, sort_keys=True))
    sys.stdout.flush()
    os._exit(payload["exitCode"])


if __name__ == "__main__":
    sys.exit(main())
