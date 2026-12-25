"""Collect reproducible image statistics and matched R5/R8 comparisons.

Run with Python -B after r8_05_run.py. Visual verdicts are supplied separately
in visual-review.json after manual inspection of the actual rendered images.
"""
import hashlib
import json
from pathlib import Path
import shutil

import numpy as np
from PIL import Image, ImageDraw

from r8_05_run import ROOT, OUT, SCENES


EVIDENCE = ROOT / "tests/acceptance/evidence/v9/r8/r8-05"
R5 = ROOT / "tests/acceptance/runs/v9-r5-scene-lighting-v1"
R5_REPORT = ROOT / "tests/acceptance/evidence/v9/r5-scene/scene-lighting.json"
R5_PARAMS = ROOT / "tests/acceptance/evidence/v9/r5-scene/scene-lighting-params.json"
R7_REPORT = ROOT / "tests/acceptance/evidence/v9/r7/r7-03/summary.json"
VIEWS = ("same-camera", "top-axon", "eye-low", "detail")
WEIGHTS = np.array([0.2126, 0.7152, 0.0722], dtype=np.float64)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stats(image):
    rgba = np.asarray(image.convert("RGBA"), dtype=np.float64)
    rgb = rgba[:, :, :3] / 255.0
    opaque = rgba[:, :, 3] >= 250
    foreground = rgb[opaque]
    y = foreground @ WEIGHTS
    linear = np.where(foreground <= 0.04045, foreground / 12.92, ((foreground + 0.055) / 1.055) ** 2.4) @ WEIGHTS
    def distribution(data):
        if not data.size:
            return None
        return {"mean": float(np.mean(data)), "median": float(np.median(data)),
                "p05": float(np.percentile(data, 5)), "p95": float(np.percentile(data, 95)),
                "nearBlackLe004Ratio": float(np.mean(data <= 0.04)),
                "darkLe008Ratio": float(np.mean(data <= 0.08))}
    return {"size": list(image.size), "opaquePixels": int(opaque.sum()), "opaqueRatio": float(opaque.mean()),
            "transparentRatio": float(np.mean(rgba[:, :, 3] == 0)),
            "partialAlphaRatio": float(np.mean((rgba[:, :, 3] > 0) & (rgba[:, :, 3] < 250))),
            "displayLuma": distribution(y), "linearDisplayLuminance": distribution(linear)}


def neutral(image):
    result = Image.new("RGBA", image.size, (112, 119, 125, 255))
    result.alpha_composite(image.convert("RGBA"))
    return result.convert("RGB")


def comparison(new, old, destination):
    if new.size != (1024, 1024) or old.size != (1280, 720):
        raise ValueError(f"unexpected comparison sizes: {new.size} vs {old.size}")
    prior = old.convert("RGBA").resize((1024, 576), Image.Resampling.LANCZOS)
    current = new.convert("RGBA").crop((0, 224, 1024, 800))
    a = np.asarray(prior, dtype=np.float64)
    b = np.asarray(current, dtype=np.float64)
    mask_a, mask_b = a[:, :, 3] >= 250, b[:, :, 3] >= 250
    joint = mask_a & mask_b
    union = mask_a | mask_b
    diff = np.abs(a[:, :, :3] - b[:, :, :3])
    sheet = Image.new("RGB", (2056, 612), (32, 37, 43))
    draw = ImageDraw.Draw(sheet)
    draw.text((12, 9), "R5-04 TARGET ISO | 1280 x 720 -> 1024 x 576", fill=(240, 240, 240))
    draw.text((1040, 9), "R8-05 TARGET SAME CAMERA | central 1024 x 576", fill=(240, 240, 240))
    sheet.paste(neutral(prior), (0, 36))
    sheet.paste(neutral(current), (1032, 36))
    sheet.save(destination)
    return {"method": "Same world-space camera pose/lens and horizontal sensor fit. R5 resized horizontally by 0.8; R8 square center crop (0,224,1024,800). Neutral gray composite for visual inspection only. Statistics use opaque pixels (alpha >= 250).",
            "comparisonFile": destination.name, "r5": stats(prior), "r8CommonFov": stats(current),
            "jointOpaquePixels": int(joint.sum()), "unionOpaquePixels": int(union.sum()),
            "foregroundIoU": float(joint.sum() / union.sum()) if union.any() else None,
            "rgbMAE8bitJointOpaque": float(diff[joint].mean()) if joint.any() else None,
            "lumaMAE8bitJointOpaque": float(np.abs((a[:, :, :3] - b[:, :, :3]) @ WEIGHTS)[joint].mean()) if joint.any() else None,
            "interpretation": "Historical R5 geometry predates R7 support repair, and image sampling/resampling differs. Difference is descriptive, not a defect classification."}


def contact_sheet(views, destination):
    sheet = Image.new("RGB", (1032, 1088), (32, 37, 43))
    draw = ImageDraw.Draw(sheet)
    for index, key in enumerate(VIEWS):
        x, y = (index % 2) * 520, (index // 2) * 548
        draw.text((x + 8, y + 7), key.upper(), fill=(240, 240, 240))
        if key in views:
            image = neutral(views[key]).resize((512, 512), Image.Resampling.LANCZOS)
            sheet.paste(image, (x, y + 28))
        else:
            draw.text((x + 8, y + 64), "NOT RENDERED", fill=(240, 130, 130))
    sheet.save(destination)


def collect_repair(source, dest, old_iso):
    dest.mkdir(parents=True, exist_ok=True)
    repair = read(source / "repair.json")
    render = read(source / "render.json")
    audit = read(source / "audit.json")
    for name in ("repair.json", "render.json", "audit.json", "measure-before.json", "measure-after.json", "visual-review.json"):
        path = source / name
        if path.is_file():
            shutil.copy2(path, dest / name)
    blend = Path(repair["repairedBlend"])
    if sha(blend) != repair["repairedSha256"] or sha(Path(repair["source"])) != repair["sourceSha256"]:
        raise ValueError("sports-field blend hash mismatch")
    result = {"sourceBlend": repair["source"], "sourceSha256": repair["sourceSha256"],
              "repairedBlend": str(blend), "repairedSha256": repair["repairedSha256"],
              "repairGates": repair["gates"], "auditCounts": audit["counts"], "renderSettings": render["settings"],
              "viewStats": {}, "missingViews": list(VIEWS), "pairedComparisons": {}}
    images = {}
    for key in VIEWS:
        image_path = source / (key + ".png")
        item = render["views"].get(key, {})
        if item.get("status") != "rendered" or item["sha256"] != sha(image_path):
            raise ValueError(f"missing or hash-mismatched repaired sports-field render: {key}")
        shutil.copy2(image_path, dest / image_path.name)
        image = Image.open(image_path).convert("RGBA")
        images[key] = image
        result["viewStats"][key] = {"file": f"sports-field/repaired/{image_path.name}", "sha256": item["sha256"], **stats(image)}
        result["missingViews"].remove(key)
        with Image.open(source.parent / image_path.name) as before:
            a = np.asarray(before.convert("RGBA"), dtype=np.int16)
        b = np.asarray(image, dtype=np.int16)
        mask = (a[:, :, 3] >= 250) & (b[:, :, 3] >= 250)
        diff = np.abs(a[:, :, :3] - b[:, :, :3])
        result["pairedComparisons"][key] = {"jointOpaqueRgbMAE8bit": float(diff[mask].mean()),
                                            "jointOpaqueChangedPixelRatio": float((diff[mask].max(axis=1) > 0).mean()),
                                            "sameCameraExact": render["views"][key]["camera"] == read(source.parent / "render.json")["views"][key]["camera"]}
    with Image.open(old_iso) as old:
        result["sameCameraComparison"] = comparison(images["same-camera"], old, dest / "r5-vs-r8.png")
    contact_sheet(images, dest / "four-views.png")
    # Fixed ROI selected on the diagnostic original image before comparing the repaired result.
    roi = (446, 305, 502, 363)
    with Image.open(source.parent / "detail.png") as before:
        before_crop = before.convert("RGBA").crop(roi)
    after_crop = images["detail"].crop(roi)
    def gray_fraction(crop):
        rgb = np.asarray(crop, dtype=np.int16)[:, :, :3]
        return float(np.mean((rgb.max(axis=2) - rgb.min(axis=2)) <= 20))
    result["rimDiagnosticRoi"] = {"pixelBounds": list(roi), "neutralPixelRatioBefore": gray_fraction(before_crop),
                                  "neutralPixelRatioAfter": gray_fraction(after_crop),
                                  "method": "RGB max-min <=20 within a fixed pixel ROI entirely on the orange rim disk, selected from original diagnostic detail image."}
    sheet = Image.new("RGB", (688, 366), (32, 37, 43))
    draw = ImageDraw.Draw(sheet)
    draw.text((8, 10), "R7 fixed input | before", fill="white")
    draw.text((352, 10), "R8 working copy | +1 mm Y", fill="white")
    sheet.paste(neutral(before_crop).resize((336, 336), Image.Resampling.NEAREST), (0, 30))
    sheet.paste(neutral(after_crop).resize((336, 336), Image.Resampling.NEAREST), (352, 30))
    sheet.save(dest / "rim-before-after.png")
    review = source / "visual-review.json"
    result["visualReview"] = read(review) if review.is_file() else {"status": "未验证"}
    dump(dest / "statistics.json", result)
    return result


def main():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    old_report = read(R5_REPORT)["scenes"]
    fixed_expected = {item["scene"]: item["source"]["fixedSha256"] for item in read(R7_REPORT)["scenes"]}
    manifest = {"schema": "v9.r8.r8-05.scene-material-multiview.v1", "task": "R8-05",
                "outputRoot": str(OUT), "sourceR5Lighting": str(R5_PARAMS), "sourceR5LightingSha256": sha(R5_PARAMS),
                "referenceR5Report": str(R5_REPORT), "referenceR7Report": str(R7_REPORT),
                "statisticsMethod": "RGBA foreground mask alpha>=250; Rec.709 coefficients applied to sRGB-encoded RGB (display luma) and separately to inverse sRGB transfer (linear display luminance), thresholds <=.04 and <=.08; background excluded.",
                "expectedViews": list(VIEWS), "scenes": {}}
    for name in SCENES:
        source, dest = OUT / name, EVIDENCE / name
        dest.mkdir(parents=True, exist_ok=True)
        audit_file = source / "audit.json"
        render_file = source / "render.json"
        rec = {"viewStats": {}, "missingViews": list(VIEWS)}
        if audit_file.is_file():
            audit = read(audit_file)
            shutil.copy2(audit_file, dest / "audit.json")
            rec["auditCounts"] = audit["counts"]
            rec["sourceBlend"] = audit["blend"]
            rec["sourceSha256"] = audit["sha256"]
            rec["r7ExpectedSha256"] = fixed_expected[name]
            rec["r7InputShaMatches"] = audit["sha256"] == fixed_expected[name] == sha(Path(audit["blend"]))
        if render_file.is_file():
            render = read(render_file)
            shutil.copy2(render_file, dest / "render.json")
            rec["renderSettings"] = render["settings"]
            rec["lightParamsFile"] = f"{name}/render.json"
            rec["localGroup"] = render["localGroup"]
            rec["cameras"] = {key: data["camera"] for key, data in render["views"].items()}
        else:
            render = {"views": {}}
        loaded = {}
        for key in VIEWS:
            image_path = source / (key + ".png")
            item = render["views"].get(key, {})
            if item.get("status") != "rendered" or not image_path.is_file():
                continue
            if item["sha256"] != sha(image_path):
                raise ValueError(f"render hash mismatch: {image_path}")
            shutil.copy2(image_path, dest / image_path.name)
            with Image.open(image_path) as image:
                loaded[key] = image.convert("RGBA")
                rec["viewStats"][key] = {"file": f"{name}/{image_path.name}", "sha256": item["sha256"], **stats(image)}
            rec["missingViews"].remove(key)
        old_iso = R5 / name / "target_iso.png"
        if old_iso.is_file():
            shutil.copy2(old_iso, dest / "r5-target-iso.png")
            rec["r5TargetIso"] = {"originalFile": str(old_iso), "sha256": sha(old_iso),
                                  "r5ReportedSha256": old_report[name]["images"]["target_iso"]["sha256"]}
            rec["r5TargetIso"]["shaMatchesR5"] = rec["r5TargetIso"]["sha256"] == rec["r5TargetIso"]["r5ReportedSha256"]
            if "same-camera" in loaded:
                with Image.open(old_iso) as old:
                    rec["sameCameraComparison"] = comparison(loaded["same-camera"], old, dest / "r5-vs-r8.png")
        contact_sheet(loaded, dest / "four-views.png")
        review_path = OUT / name / "visual-review.json"
        if review_path.is_file():
            shutil.copy2(review_path, dest / "visual-review.json")
            rec["visualReview"] = read(review_path)
        else:
            rec["visualReview"] = {"status": "未验证", "reason": "等待人工逐场查看原始四类图及同机位对照。"}
        if name == "sports-field" and (source / "repaired/repair.json").is_file():
            rec["repair"] = collect_repair(source / "repaired", dest / "repaired", old_iso)
            rec["finalVisualReview"] = rec["repair"]["visualReview"]
        else:
            rec["finalVisualReview"] = rec["visualReview"]
        dump(dest / "statistics.json", rec)
        manifest["scenes"][name] = rec
    logs = EVIDENCE / "logs"
    logs.mkdir(exist_ok=True)
    for path in (OUT / "logs").glob("*"):
        if path.is_file():
            shutil.copy2(path, logs / path.name)
    manifest["renderedViews"] = sum(len(s["viewStats"]) for s in manifest["scenes"].values())
    manifest["expectedViewCount"] = len(SCENES) * len(VIEWS)
    manifest["finalRenderedViews"] = sum(len(s.get("repair", s)["viewStats"]) for s in manifest["scenes"].values())
    manifest["additionalRepairViews"] = sum(len(s.get("repair", {}).get("viewStats", {})) for s in manifest["scenes"].values())
    manifest["visualVerdicts"] = {name: rec["finalVisualReview"]["status"] for name, rec in manifest["scenes"].items()}
    shutil.copy2(R5_PARAMS, EVIDENCE / "r5-lighting-params.json")
    dump(EVIDENCE / "manifest.json", manifest)
    checksums = [f"{sha(p)}  {p.relative_to(EVIDENCE).as_posix()}" for p in sorted(EVIDENCE.rglob("*"))
                 if p.is_file() and p.name != "SHA256SUMS.txt"]
    (EVIDENCE / "SHA256SUMS.txt").write_text("\n".join(checksums) + "\n", encoding="utf-8")
    print("R8-05 evidence", EVIDENCE, "images", manifest["renderedViews"], "/", manifest["expectedViewCount"])


if __name__ == "__main__":
    main()
