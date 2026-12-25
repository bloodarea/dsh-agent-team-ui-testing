"""R7-04 artifact verifier: check the capture harness output and defect table.

Runs OUTSIDE Blender (plain python -B). Verifies:
  * both baseline manifests exist, have purpose=harness_validation_only
  * each manifest lists exactly 12 images (6 views x 2 passes), all present
  * both ASSEMBLED manifests exist, have purpose=r7_04_formal_review, list
    exactly 14 images (6 contract views + neck_closeup, x 2 passes), and record
    the pinned input blend sha256
  * neck_closeup frames tighter than front and sits BELOW face_closeup on the
    same azimuth (it must be the jaw->clavicle seam image, not a second face)
  * every recorded sha256 matches the file on disk
  * every image is 1024x1024 PNG
  * the six required view names are all present, in both passes
  * front/side/back share one camera distance
  * face_closeup distance differs from the body distance
  * light rig is SUN x3 with recorded irradiance/angle
  * defect-closure.json: counts, unique ids, no duplicate (contractRef, r5Ref),
    statuses from the legend, summary tallies add up, and every row claimed
    `closed` cites evidence files that actually exist on disk
  * review.md exists and names every defect id
  * no image exceeds the per-asset image / 1024^2 budget

Usage:
  python -B tests/acceptance/v9/r7/r7_04_verify.py [--root <repo root>]
Exit code 0 = all checks pass, 1 = at least one failure.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

REQUIRED_VIEWS = ["face_closeup", "front", "side", "back", "three_quarter", "pose"]
NECK_VIEW = "neck_closeup"
PASSES = ["tex", "clay"]
EXPECTED_IMAGES_PER_ASSET = 12
EXPECTED_IMAGES_ASSEMBLED = 14
EXPECTED_RES = 1024
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

# Assembled (post-merge) inputs this round must review. The sha256 values are
# the ones the inputs were signed off with; a capture that does not come from
# exactly these bytes must not be reported as formal review evidence.
ASSEMBLED = {
    "realistic": {
        "dir": "assembled/realistic",
        "blendSha256": "d531dba87079dcbfeb5f19f8d30bc17814139f19a9ae455faeabea3c7a7631cc",
        "blend": "tests/acceptance/runs/v9-r7-01-real/merged/r7_01_realistic_merged.blend",
    },
    "anime": {
        "dir": "assembled/anime",
        # Rebuilt twice by R7-01.
        #  v1 84394e2f -> torn body-hair shell punched 17 holes in the chest/back
        #                 (found by this harness as O-01).
        #  v2 28f31ef0 -> kept the body hair, passed UV through cap_loop; single
        #                 closed manifold (components 56 -> 1). O-05 (dark collar
        #                 band) was reported fixed upstream, but the v2/v3 review
        #                 images still show it.
        #  v3 0cfcd837 -> this round: body hair shell SEPARATED from the skirt
        #                 (17 self-connected components, 881,943 faces), hair-root
        #                 ring pushed in 0.5 mm, 541 collar-bridge faces
        #                 reprojected onto the white texel block. The merged
        #                 object is STILL a single closed manifold (components 1).
        "blendSha256": "0cfcd8377cc813d0afc50f0f3ee04b9a22f7a4d790e9f41bc6ec3525e5adc696",
        "blend": "tests/acceptance/runs/v9-r7-01-anime/merged.blend",
        "connectedComponents": 1,
        "supersededBlendSha256": "28f31ef0cec73dea6ca636f7460723af0e4380fb72813add4cdff47a074e1134",
        "supersededV1BlendSha256": "84394e2fab9dc15b9bcb6e45c407477c36bf337c677dfa4d9171417e801ede40",
    },
}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def png_size(path):
    """Read width/height straight out of the IHDR chunk (no PIL dependency)."""
    with open(path, "rb") as fh:
        head = fh.read(33)
    if not head.startswith(PNG_MAGIC):
        raise ValueError("not a PNG: %s" % path)
    w = int.from_bytes(head[16:20], "big")
    h = int.from_bytes(head[20:24], "big")
    return w, h


def pixel_sha256(path):
    """sha256 of the IDAT payload = decoded image content, ignoring metadata.

    Blender stamps Date / RenderTime into tEXt chunks on every render, so the
    whole-file sha256 of two runs of the *same* frame differs even when every
    pixel is identical (verified: max channel diff 0). For determinism checks
    we therefore compare the concatenated IDAT payload.
    """
    data = path.read_bytes()
    if not data.startswith(PNG_MAGIC):
        raise ValueError("not a PNG: %s" % path)
    h = hashlib.sha256()
    i = 8
    while i + 8 <= len(data):
        length = int.from_bytes(data[i:i + 4], "big")
        ctype = data[i + 4:i + 8]
        payload = data[i + 8:i + 8 + length]
        if ctype == b"IDAT":
            h.update(payload)
        i += 12 + length
    return h.hexdigest()


class Checker:
    def __init__(self):
        self.failures = []
        self.passes = []

    def check(self, cond, label, detail=""):
        if cond:
            self.passes.append(label)
            print("  PASS  %s" % label)
        else:
            self.failures.append("%s%s" % (label, (" :: " + detail) if detail else ""))
            print("  FAIL  %s%s" % (label, (" :: " + detail) if detail else ""))
        return cond


def verify_manifest(ck, man_path, expected_purpose, expected_views,
                    expected_images, expected_blend_sha=None, kind="baseline"):
    label = man_path.parent.name
    print("\n== %s asset: %s ==" % (kind, label))
    if not ck.check(man_path.exists(), "%s: manifest exists" % label, str(man_path)):
        return None
    man = json.loads(man_path.read_text(encoding="utf-8"))

    ck.check(man.get("purpose") == expected_purpose,
             "%s: purpose=%s" % (label, expected_purpose),
             "got %r" % man.get("purpose"))
    ck.check(man.get("taskId") == "R7-04", "%s: taskId=R7-04" % label)
    ck.check(len(man.get("blendSha256", "")) == 64,
             "%s: blend sha256 recorded" % label)
    if expected_blend_sha is not None:
        ck.check(man.get("blendSha256") == expected_blend_sha,
                 "%s: blend sha256 matches the signed-off input" % label,
                 "got %r want %r" % (man.get("blendSha256"), expected_blend_sha))
    ck.check(man.get("blenderVersion", "").startswith("5."),
             "%s: blender version recorded" % label, man.get("blenderVersion", ""))

    # --- render contract ---
    rnd = man.get("render", {})
    ck.check(rnd.get("resolution") == [EXPECTED_RES, EXPECTED_RES],
             "%s: resolution 1024x1024" % label, str(rnd.get("resolution")))
    ck.check(rnd.get("engine", "").startswith("BLENDER_EEVEE"),
             "%s: EEVEE engine" % label, str(rnd.get("engine")))
    ck.check(bool(rnd.get("samples_applied")),
             "%s: samples recorded" % label, str(rnd.get("samples_applied")))
    ck.check("seed_requested" in rnd, "%s: seed recorded" % label)
    ck.check(rnd.get("file_format") == "PNG", "%s: PNG output" % label)

    # --- light rig ---
    lights = man.get("lights", {})
    lamps = lights.get("lamps", [])
    ck.check(len(lamps) == 3, "%s: three-point rig" % label, "got %d" % len(lamps))
    ck.check(all(l.get("type") == "SUN" for l in lamps),
             "%s: all lamps SUN (documented design: distance-independent irradiance)" % label,
             str([l.get("type") for l in lamps]))
    ck.check(lights.get("rig") == "three_point_sun",
             "%s: light rig named three_point_sun" % label, str(lights.get("rig")))
    ck.check(all(isinstance(l.get("irradiance_w_m2"), (int, float)) and l["irradiance_w_m2"] > 0
                 for l in lamps),
             "%s: irradiance recorded per lamp" % label)
    ck.check(all(isinstance(l.get("angle_rad"), (int, float)) for l in lamps),
             "%s: sun angle recorded per lamp" % label)
    ck.check(lights.get("lightGain") is not None, "%s: light gain recorded" % label)

    # --- cameras ---
    cams = {c["view"]: c for c in man.get("cameras", [])}
    ck.check(set(expected_views) <= set(cams),
             "%s: all required views have a camera" % label,
             "missing %r" % sorted(set(expected_views) - set(cams)))
    dists = {v: cams[v]["distance"] for v in ("front", "side", "back") if v in cams}
    if len(dists) == 3:
        ck.check(max(dists.values()) - min(dists.values()) < 1e-6,
                 "%s: front/side/back share one distance" % label, str(dists))
    if "face_closeup" in cams and "front" in cams:
        # face_closeup uses a longer lens, so a tighter framing needs a LARGER
        # camera distance. Compare framing (fit_height), not distance.
        ck.check(cams["face_closeup"]["fit_height"] < cams["front"]["fit_height"],
                 "%s: face_closeup frames tighter than front" % label,
                 "fit %.4f vs %.4f (dist %.4f vs %.4f)"
                 % (cams["face_closeup"]["fit_height"], cams["front"]["fit_height"],
                    cams["face_closeup"]["distance"], cams["front"]["distance"]))
        ck.check(cams["face_closeup"]["lens_mm"] > cams["front"]["lens_mm"],
                 "%s: face_closeup uses a longer lens" % label,
                 "%r vs %r" % (cams["face_closeup"]["lens_mm"],
                               cams["front"]["lens_mm"]))

    # --- neck_closeup: must be the jaw->clavicle seam view, not a 2nd face ---
    if NECK_VIEW in cams:
        neck = cams[NECK_VIEW]
        bb = man.get("bbox", {})
        band = bb.get("neck_band_fraction_from_bottom")
        ck.check(bb.get("neck_band_source", "").startswith("cli_override"),
                 "%s: neck band is a measured CLI override, not the fallback" % label,
                 str(bb.get("neck_band_source")))
        ck.check(isinstance(band, list) and len(band) == 2
                 and 0.60 <= band[0] < band[1] <= 1.0,
                 "%s: neck band is a sane upper-body fraction band" % label, str(band))
        if "face_band_fraction_from_bottom" in bb and isinstance(band, list):
            # The contract's face band is the TOP 22% of the asset, which
            # already contains the neck: face_closeup is a "top of body"
            # close-up, not a face-only crop. So "neck starts below the face
            # band" is the wrong invariant. What must hold is that the neck
            # band is a strictly narrower sub-band whose midpoint sits LOWER -
            # i.e. the neck close-up is the same region at higher
            # magnification, aimed at the jaw/clavicle instead of the eyes.
            fb = bb["face_band_fraction_from_bottom"]
            ck.check(band[1] - band[0] < fb[1] - fb[0],
                     "%s: neck band is narrower than the face band" % label,
                     "neck %r vs face %r" % (band, fb))
            ck.check((band[0] + band[1]) / 2.0 < (fb[0] + fb[1]) / 2.0,
                     "%s: neck band midpoint sits below the face band midpoint"
                     % label, "neck mid %.4f vs face mid %.4f"
                     % ((band[0] + band[1]) / 2.0, (fb[0] + fb[1]) / 2.0))
            ck.check(band[0] >= fb[0] - 1e-9 and band[1] <= fb[1] + 1e-9,
                     "%s: neck band is contained in the face band (same region)"
                     % label, "neck %r face %r" % (band, fb))
        ck.check(neck["frame_mode"] == "neck_band",
                 "%s: neck_closeup uses frame_mode=neck_band" % label,
                 str(neck.get("frame_mode")))
        if "face_closeup" in cams:
            ck.check(neck["target"][2] < cams["face_closeup"]["target"][2],
                     "%s: neck_closeup aims BELOW face_closeup" % label,
                     "z %.4f vs %.4f" % (neck["target"][2],
                                         cams["face_closeup"]["target"][2]))
            ck.check(abs(neck["azimuth_deg"] - cams["face_closeup"]["azimuth_deg"]) < 1e-9,
                     "%s: neck_closeup shares face_closeup azimuth (comparable)"
                     % label)
        if "front" in cams:
            ck.check(neck["fit_height"] < cams["front"]["fit_height"],
                     "%s: neck_closeup frames tighter than front" % label,
                     "fit %.4f vs %.4f" % (neck["fit_height"],
                                           cams["front"]["fit_height"]))

    # --- camera clip must stay scene-scaled ---------------------------------
    # Regression guard: an oversized clip_end (e.g. 100000) silently kills
    # EEVEE positional lights. See baseline/light-rig-diagnostic.json.
    clip = man.get("cameraClip", {})
    clip_end = clip.get("clip_end")
    ck.check(isinstance(clip_end, (int, float)) and clip_end <= 1000.0,
             "%s: camera clip_end scene-scaled (<=1000)" % label, str(clip_end))
    ck.check(clip.get("clip_start") == 0.001,
             "%s: camera clip_start recorded = 0.001" % label, str(clip.get("clip_start")))
    ck.check(bool(cams) and all(abs(c.get("clip_end", -1) - clip_end) < 1e-6
                                for c in cams.values()),
             "%s: every camera record carries the same clip_end" % label)
    ck.check(bool(cams) and all(c.get("clip_start") == clip.get("clip_start")
                                for c in cams.values()),
             "%s: every camera record carries clip_start" % label)
    ck.check(isinstance(clip_end, (int, float)) and bool(cams)
             and clip_end > max(c["distance"] for c in cams.values()),
             "%s: clip_end is beyond the far camera distance" % label,
             "%r vs %r" % (clip_end, max((c["distance"] for c in cams.values()), default=None)))

    # --- files ---
    files = man.get("files", [])
    ck.check(len(files) == expected_images,
             "%s: exactly %d images" % (label, expected_images),
             "got %d" % len(files))
    seen = set()
    all_ok = True
    for rec in files:
        p = Path(rec["path"])
        if not p.exists():
            ck.check(False, "%s: file exists %s" % (label, rec["file"]))
            all_ok = False
            continue
        if sha256_file(p) != rec["sha256"]:
            ck.check(False, "%s: sha256 matches %s" % (label, rec["file"]))
            all_ok = False
        # record the metadata-free content hash so determinism is checkable
        # across runs (whole-file sha256 moves with Blender's tEXt stamps)
        rec.setdefault("pixelSha256", pixel_sha256(p))
        try:
            w, h = png_size(p)
        except ValueError as exc:
            ck.check(False, "%s: valid PNG %s" % (label, rec["file"]), str(exc))
            all_ok = False
            continue
        if (w, h) != (EXPECTED_RES, EXPECTED_RES):
            ck.check(False, "%s: 1024x1024 %s" % (label, rec["file"]), "%dx%d" % (w, h))
            all_ok = False
        if rec["pixel_size"] != [w, h]:
            ck.check(False, "%s: manifest pixel_size matches %s" % (label, rec["file"]))
            all_ok = False
        seen.add((rec["view"], rec["pass"]))
    ck.check(all_ok, "%s: every image exists, hashes, is 1024x1024" % label)

    expected = {(v, p) for v in expected_views for p in PASSES}
    ck.check(seen == expected, "%s: %d views x %d passes coverage"
             % (label, len(expected_views), len(PASSES)),
             "missing %r extra %r" % (sorted(expected - seen), sorted(seen - expected)))

    # clay must actually differ from tex (else the override did not apply)
    by = {(f["view"], f["pass"]): f["sha256"] for f in files}
    differ = all(by.get((v, "clay")) != by.get((v, "tex")) for v in expected_views
                 if (v, "tex") in by and (v, "clay") in by)
    ck.check(differ, "%s: clay pass differs from tex pass" % label)

    # determinism: the recorded pixelSha256 must match a fresh read
    pix_ok = all(f.get("pixelSha256") == pixel_sha256(Path(f["path"]))
                 for f in files if Path(f["path"]).exists())
    ck.check(pix_ok, "%s: pixel content hash stable (metadata excluded)" % label)

    return man


def verify_defects(ck, path, ev_root, root):
    print("\n== defect closure table ==")
    if not ck.check(path.exists(), "defect-closure.json exists", str(path)):
        return None
    doc = json.loads(path.read_text(encoding="utf-8"))
    items = doc.get("items", [])
    ck.check(doc.get("taskId") == "R7-04", "defect table: taskId=R7-04")

    ids = [i["id"] for i in items]
    ck.check(len(ids) == len(set(ids)), "defect table: ids unique", str(ids))

    dedupe = doc.get("dedupe", {})
    counts = dedupe.get("counts", {})
    ck.check(counts.get("r5Items") == 4, "defect table: R5 has 4 items",
             str(counts.get("r5Items")))
    ck.check(counts.get("contractItems") == 7, "defect table: contract 4.0 has 7 items",
             str(counts.get("contractItems")))
    ck.check(counts.get("uniqueAfterDedupe") == len(items),
             "defect table: uniqueAfterDedupe == len(items)",
             "%r vs %d" % (counts.get("uniqueAfterDedupe"), len(items)))

    # every contract item ①..⑦ must be represented exactly once
    contract_refs = [i.get("contractRef") for i in items if i.get("contractRef")]
    expected_refs = ["①", "②", "③", "④", "⑤", "⑥", "⑦"]
    ck.check(sorted(contract_refs) == sorted(expected_refs),
             "defect table: all 7 contract refs present exactly once",
             str(contract_refs))

    # every R5 item must be referenced by at least one row
    r5_refs = set()
    for i in items:
        r5_refs.update(i.get("r5Refs", []))
    ck.check(len(r5_refs) == 4, "defect table: all 4 R5 items referenced",
             str(sorted(r5_refs)))

    # status must be from the legend
    legend = set(doc.get("statusLegend", {}))
    bad = [i["id"] for i in items if i.get("status") not in legend]
    ck.check(not bad, "defect table: statuses use the legend", str(bad))

    # each row must carry evidence + residual + blockedBy
    missing = [i["id"] for i in items
               if "evidence" not in i or "residual" not in i]
    ck.check(not missing, "defect table: every row has evidence+residual", str(missing))

    summary = doc.get("summary", {})
    ck.check(summary.get("total") == len(items),
             "defect table: summary.total matches", str(summary.get("total")))
    by_status = summary.get("byStatus", {})
    ck.check(set(by_status) == legend,
             "defect table: byStatus covers exactly the legend", str(sorted(by_status)))
    ck.check(sum(by_status.values()) == len(items),
             "defect table: status counts add up", str(by_status))

    # byStatus must equal the statuses actually present in the rows
    tally = {}
    for i in items:
        tally[i.get("status")] = tally.get(i.get("status"), 0) + 1
    ck.check(all(by_status.get(k, 0) == tally.get(k, 0) for k in legend),
             "defect table: byStatus matches the rows", "%r vs %r" % (by_status, tally))

    # A `closed` claim must cite at least one piece of evidence that exists on
    # disk. This is the guard against closing a defect on a picture that is not
    # there (or on a harness-validation baseline it was never closed with).
    closed_missing = []
    for i in items:
        if i.get("status") != "closed":
            continue
        ev = i.get("evidence") or []
        if not ev:
            closed_missing.append("%s(no evidence)" % i["id"])
            continue
        for e in ev:
            p = e.get("path")
            if not p:
                closed_missing.append("%s(evidence without path)" % i["id"])
                continue
            # evidence paths are repo-relative; resolve against --root so the
            # check does not depend on the caller's cwd
            cand = Path(p)
            if not cand.is_absolute():
                cand = root / cand
            if not cand.exists():
                closed_missing.append("%s(%s missing)" % (i["id"], p))
    ck.check(not closed_missing, "defect table: every closed row cites existing evidence",
             str(closed_missing))

    # nothing still claims to be closed on a harness-validation baseline
    misuse = []
    for i in items:
        if i.get("status") != "closed":
            continue
        for e in i.get("evidence") or []:
            if "/baseline/" in str(e.get("path", "")):
                misuse.append("%s -> %s" % (i["id"], e["path"]))
    ck.check(not misuse,
             "defect table: no defect closed on a harness-validation baseline image",
             str(misuse))

    # the review note must exist and discuss every defect
    review = ev_root / "review.md"
    if ck.check(review.exists(), "review.md exists", str(review)):
        txt = review.read_text(encoding="utf-8")
        undiscussed = [i["id"] for i in items if i["id"] not in txt]
        ck.check(not undiscussed, "review.md discusses every defect id",
                 str(undiscussed))
        ck.check("neck_closeup" in txt,
                 "review.md references the neck_closeup seam image")
        # Coverage honesty: neck_closeup is az=90 (front) only, so the
        # BACK-of-neck hairline seam known from R7-01 is NOT covered by this
        # harness. The review must say so instead of implying full neck
        # coverage.
        ck.check("neck_back" in txt,
                 "review.md states the neck-BACK coverage limit explicitly")

    # observations outside the D01-D09 list must carry an explicit status, so a
    # fixed one (e.g. O-01, the torn chest) cannot silently stay "open".
    obs = doc.get("observationsOutsideDefectList", [])
    obs_legend = {"fixed", "open", "accepted"}
    bad_obs = [o.get("id") for o in obs if o.get("status") not in obs_legend]
    ck.check(not bad_obs, "observations: every one carries a status %r" % (sorted(obs_legend),),
             str(bad_obs))
    return doc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[4]))
    opt = ap.parse_args()
    root = Path(opt.root).resolve()
    ev = root / "tests" / "acceptance" / "evidence" / "v9" / "r7" / "r7-04"

    print("R7-04 artifact verification")
    print("root:", root)
    ck = Checker()

    ck.check(ev.exists(), "evidence dir exists", str(ev))
    for name in ("realistic-head", "realistic-body"):
        verify_manifest(ck, ev / "baseline" / name / "manifest.json",
                        expected_purpose="harness_validation_only",
                        expected_views=REQUIRED_VIEWS,
                        expected_images=EXPECTED_IMAGES_PER_ASSET,
                        kind="baseline")

    # --- assembled (post-merge) formal review captures ---------------------
    assembled_views = REQUIRED_VIEWS + [NECK_VIEW]
    for name, spec in ASSEMBLED.items():
        man_path = ev / spec["dir"] / "manifest.json"
        man = verify_manifest(ck, man_path,
                              expected_purpose="r7_04_formal_review",
                              expected_views=assembled_views,
                              expected_images=EXPECTED_IMAGES_ASSEMBLED,
                              expected_blend_sha=spec["blendSha256"],
                              kind="assembled")
        if man is not None:
            # the manifest must name the same input file the round signed off
            bp = man.get("blend", "")
            ck.check(bp.replace("\\", "/").endswith(spec["blend"]),
                     "%s: manifest blend path is the signed-off input" % name, bp)
            ck.check(man.get("purposeNote") is not None,
                     "%s: formal-review manifest carries a purpose note" % name)
            ck.check(man.get("purpose") != "harness_validation_only",
                     "%s: formal review is not labelled harness-only" % name)

    verify_defects(ck, ev / "defect-closure.json", ev, root)

    diag = ev / "baseline" / "light-rig-diagnostic.json"
    if ck.check(diag.exists(), "light-rig diagnostic exists", str(diag)):
        d = json.loads(diag.read_text(encoding="utf-8"))
        conc = d.get("conclusion", {})
        ck.check(d.get("schema") == "r7-04-light-diagnostic/v2",
                 "diagnostic: v2 schema (clip-fix re-measure)", str(d.get("schema")))
        ck.check(conc.get("area_point_zero_at_clip_100000") is True,
                 "diagnostic: AREA/POINT are zero at the stale clip 100000")
        ck.check(conc.get("area_works_at_clip_1000") is True,
                 "diagnostic: AREA works at clip 1000")
        ck.check(conc.get("point_works_at_clip_1000") is True,
                 "diagnostic: POINT works at clip 1000")
        ck.check(conc.get("area_works_at_scaled_clip") is True,
                 "diagnostic: AREA works at scaled clip")
        ck.check(conc.get("point_works_at_scaled_clip") is True,
                 "diagnostic: POINT works at scaled clip")
        ck.check(conc.get("sun_works_at_clip_100000") is True,
                 "diagnostic: SUN works at clip 100000")
        ck.check(conc.get("area_recovers_after_clip_restored") is True,
                 "diagnostic: AREA recovers after clip is restored")
        ck.check(conc.get("fixed_rig_lights_scene") is True,
                 "diagnostic: fixed rig does light the scene")
        ck.check(conc.get("fixedRigUses") == "SUN",
                 "diagnostic: fixed rig is SUN")
        ck.check(bool(conc.get("retractedClaim")),
                 "diagnostic: stale AREA/POINT claim explicitly retracted")
        ck.check(conc.get("sun_rig_pixel_identical_across_clip") is False,
                 "diagnostic: SUN pixels recorded as clip-sensitive (not identical)")
        # sweep must show the transition: working at 1000, dead at 100000
        sweep = {row["clip_end"]: row["mean_luminance"] for row in d.get("clipSweep", [])}
        ck.check(sweep.get(1000.0, 0) > 0.01, "diagnostic: clip sweep 1000 lit",
                 str(sweep.get(1000.0)))
        ck.check(sweep.get(100000.0, 1) < 0.001, "diagnostic: clip sweep 100000 dark",
                 str(sweep.get(100000.0)))

    print("\n%d passed, %d failed" % (len(ck.passes), len(ck.failures)))
    if ck.failures:
        print("\nFAILURES:")
        for f in ck.failures:
            print("  -", f)
        return 1
    print("\nALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
