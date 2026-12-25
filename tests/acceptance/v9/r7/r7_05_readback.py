"""R7-05 non-destructive read-back verifier for the R7-03 support-chain model.

Re-derives every published before/after count from the *raw* stored
measurements (``measure.json``) instead of re-running Blender and instead of
re-running ``r7_03_report.py`` (which rewrites the R7-03 evidence).  It writes
nothing, so it is safe to run at any time, including while R7-03 evidence is
being reviewed.

What is verified, per scene and per tag (``baseline`` / ``fixed``):

  1. ``contact.classCounts`` equals a recount of ``contact.objects[].contactClass``
  2. ``contact.floatingObjects`` equals the objects whose class is ``floating``
  3. ``contact.sunkObjects`` equals the objects whose class is ``sunk``/``buried``
  4. the ``tolerances`` block stored in the measurement equals the current
     ``r7_03_common.TOL`` (pre-registered thresholds were not re-tuned)

and, against ``summary.json``:

  5. ``delta.floatingBaseline`` / ``delta.sunkBaseline`` / ``delta.floatingFixed``
     / ``delta.sunkFixed`` match the raw measurement of the same scene

Usage (no Blender, no writes):

    python -B tests/acceptance/v9/r7/r7_05_readback.py

Rehearsal comparison -- check that a freshly measured copy reproduces the stored
evidence for one scene (this is how a re-run is verified without touching the
R7-03 tree):

    python -B tests/acceptance/v9/r7/r7_05_readback.py \
        --scene canteen --compare-dir tests/acceptance/runs/v9-r7-05/rehearsal

Exit code 0 and a final ``R705_READBACK_OK`` line mean every check passed;
any mismatch prints ``R705_READBACK_MISMATCH ...`` and exits 1.
"""
import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE))

import r7_03_common as C  # noqa: E402  (pure-python half: no bpy at import time)

EVID = ROOT / "tests/acceptance/evidence/v9/r7/r7-03"
SCENES = ["dorm-interior", "dorm-building", "classroom", "canteen",
          "sports-field", "teaching-building"]
SUM_DIR_KEYS = {"baseline": "Baseline", "fixed": "Fixed"}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def recount(contact):
    counts = {}
    for row in contact["objects"]:
        cls = row["contactClass"]
        counts[cls] = counts.get(cls, 0) + 1
    return counts


def json_norm(value):
    """TOL holds a tuple (``walk_band_m``); JSON stores it as a list."""
    return json.loads(json.dumps(value))


def compare_rehearsal(scene, directory):
    """Compare a re-measured ``<dir>/<tag>/measure.json`` against the stored one."""
    failures = []
    for tag in ("baseline", "fixed"):
        fresh_path = Path(directory) / tag / "measure.json"
        if not fresh_path.is_file():
            failures.append(("%s/%s rehearsal measure.json" % (scene, tag), "missing",
                             str(fresh_path)))
            continue
        fresh = read_json(fresh_path)["contact"]
        stored = read_json(EVID / scene / tag / "measure.json")["contact"]
        for field in ("classCounts", "floatingObjects", "sunkObjects"):
            got, want = fresh[field], stored[field]
            ok = got == want
            print("R705_READBACK_COMPARE scene=%s tag=%s field=%s %s"
                  % (scene, tag, field, "MATCH" if ok else "DIFFERS"))
            if not ok:
                failures.append(("%s/%s %s" % (scene, tag, field), got, want))
    return failures


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", default="")
    ap.add_argument("--compare-dir", default="")
    args, _ = ap.parse_known_args()
    evidence = EVID / "summary.json"
    if not evidence.is_file():
        print("R705_READBACK_MISMATCH missing", evidence)
        return 1
    summary = read_json(evidence)
    by_scene = {row["scene"]: row for row in summary["scenes"]}
    checks = 0
    failures = []

    if args.compare_dir:
        if args.scene not in SCENES:
            print("R705_READBACK_MISMATCH --compare-dir needs --scene in %s" % SCENES)
            return 1
        replay_failures = compare_rehearsal(args.scene, args.compare_dir)
        for what, got, want in replay_failures:
            print("R705_READBACK_MISMATCH %s got=%r want=%r" % (what, got, want))
        print("R705_READBACK_REPLAY scene=%s dir=%s %s"
              % (args.scene, args.compare_dir,
                 "MATCH" if not replay_failures else "DIFFERS"))
        return 1 if replay_failures else 0

    def check(ok, what, got=None, want=None):
        nonlocal checks
        checks += 1
        if not ok:
            failures.append((what, got, want))

    for scene in SCENES:
        for tag in ("baseline", "fixed"):
            path = EVID / scene / tag / "measure.json"
            if not path.is_file():
                check(False, "%s/%s measure.json present" % (scene, tag), "missing", path)
                continue
            m = read_json(path)
            contact = m["contact"]
            r = recount(contact)
            # 1. classCounts is a faithful recount
            check(r == contact["classCounts"],
                  "%s/%s classCounts recount" % (scene, tag),
                  r, contact["classCounts"])
            # 2. floatingObjects == classes floating
            want_float = sorted(row["object"] for row in contact["objects"]
                                if row["contactClass"] == "floating")
            check(sorted(contact["floatingObjects"]) == want_float,
                  "%s/%s floatingObjects vs class" % (scene, tag),
                  len(contact["floatingObjects"]), len(want_float))
            # 3. sunkObjects == sunk + buried
            want_sunk = sorted(row["object"] for row in contact["objects"]
                               if row["contactClass"] in ("sunk", "buried"))
            check(sorted(contact["sunkObjects"]) == want_sunk,
                  "%s/%s sunkObjects vs class" % (scene, tag),
                  len(contact["sunkObjects"]), len(want_sunk))
            # 4. stored tolerances are the pre-registered ones
            check(json_norm(m["tolerances"]) == json_norm(C.TOL),
                  "%s/%s tolerances == r7_03_common.TOL" % (scene, tag),
                  m["tolerances"], C.TOL)
            # 5. summary delta matches the raw measurement
            row = by_scene[scene]
            for key, want in (("floating", len(want_float)), ("sunk", len(want_sunk))):
                got = len(row["delta"]["%s%s" % (key, SUM_DIR_KEYS[tag])])
                check(got == want, "%s/%s delta.%s%s" % (scene, tag, key, SUM_DIR_KEYS[tag]),
                      got, want)

    for what, got, want in failures:
        print("R705_READBACK_MISMATCH %s got=%r want=%r" % (what, got, want))

    # Per-scene before/after line, so the log itself carries the numbers.
    for scene in SCENES:
        base = read_json(EVID / scene / "baseline" / "measure.json")["contact"]
        fixed = read_json(EVID / scene / "fixed" / "measure.json")["contact"]
        print("R705_READBACK scene=%-17s objects=%d->%d floating=%d->%d sunk=%d->%d verdict=%s"
              % (scene, len(base["objects"]), len(fixed["objects"]),
                 len(base["floatingObjects"]), len(fixed["floatingObjects"]),
                 len(base["sunkObjects"]), len(fixed["sunkObjects"]),
                 by_scene[scene]["verdict"]))

    if failures:
        print("R705_READBACK_FAIL checks=%d failed=%d" % (checks, len(failures)))
        return 1
    print("R705_READBACK_OK scenes=%d checks=%d failed=0" % (len(SCENES), checks))
    return 0


if __name__ == "__main__":
    sys.exit(main())
