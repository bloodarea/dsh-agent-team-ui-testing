"""R7-05 before/after figure builder (no Blender, no re-render).

Composes the two evidence figures the traceability metric asks for, from images
that already exist in the R7-03 / R7-04 evidence trees:

``r7-05/compare/classroom-iso-before-after.png``
    ``r7-03/classroom/{baseline,fixed}/iso.png`` side by side, with the measured
    floating/sunk counts burned into the label bar.  The counts are read from
    the stored ``measure.json``, never typed in by hand, so the figure cannot
    drift from the evidence.

``r7-05/compare/r7-04-O-01-before-after.png``
    Byte-identical copy of ``r7-04/review-crops/O-01_before_after_2x.png`` (the
    O-01 assembly defect crop the R7-04 review already produced), plus its
    source path and sha256 in the manifest, so the copy is provably not a
    re-render.

Both inputs are read-only; nothing outside ``evidence/v9/r7/r7-05/compare/`` is
written.

    python -B tests/acceptance/v9/r7/r7_05_compare.py

Exit 0 with a final ``R705_COMPARE_OK``; 1 if an input is missing.
"""
import hashlib
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]

R703 = ROOT / "tests/acceptance/evidence/v9/r7/r7-03"
R704 = ROOT / "tests/acceptance/evidence/v9/r7/r7-04"
OUT = ROOT / "tests/acceptance/evidence/v9/r7/r7-05/compare"
LABEL_BAR = 56


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def counts(scene, tag):
    path = R703 / scene / tag / "measure.json"
    contact = json.loads(path.read_text(encoding="utf-8"))["contact"]
    return {"floating": len(contact["floatingObjects"]),
            "sunk": len(contact["sunkObjects"]),
            "objects": len(contact["objects"])}


def label_font(size):
    from PIL import ImageFont
    for candidate in ("C:/Windows/Fonts/segoeui.ttf",
                      "C:/Windows/Fonts/arial.ttf",
                      "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if Path(candidate).is_file():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def build_classroom_montage():
    from PIL import Image, ImageDraw
    base_png = R703 / "classroom" / "baseline" / "iso.png"
    fix_png = R703 / "classroom" / "fixed" / "iso.png"
    for path in (base_png, fix_png):
        if not path.is_file():
            raise SystemExit("R705_COMPARE_MISSING %s" % path)
    before, after = Image.open(base_png).convert("RGB"), Image.open(fix_png).convert("RGB")
    if before.size != after.size:
        raise SystemExit("R705_COMPARE_SIZE %s vs %s" % (before.size, after.size))
    width, height = before.size
    canvas = Image.new("RGB", (width * 2 + 8, height + LABEL_BAR), (24, 24, 28))
    canvas.paste(before, (0, LABEL_BAR))
    canvas.paste(after, (width + 8, LABEL_BAR))
    b, f = counts("classroom", "baseline"), counts("classroom", "fixed")
    draw = ImageDraw.Draw(canvas)
    font = label_font(26)
    draw.text((14, 14),
              "BEFORE  floating=%d  sunk=%d  objects=%d" % (b["floating"], b["sunk"], b["objects"]),
              fill=(255, 170, 120), font=font)
    draw.text((width + 22, 14),
              "AFTER  floating=%d  sunk=%d  objects=%d" % (f["floating"], f["sunk"], f["objects"]),
              fill=(150, 235, 170), font=font)
    draw.rectangle([0, LABEL_BAR - 1, canvas.width, LABEL_BAR - 1], fill=(90, 90, 100))
    draw.rectangle([width, LABEL_BAR, width + 7, canvas.height], fill=(24, 24, 28))
    out = OUT / "classroom-iso-before-after.png"
    canvas.save(out, optimize=True)
    return out


def copy_o01():
    src = R704 / "review-crops" / "O-01_before_after_2x.png"
    if not src.is_file():
        raise SystemExit("R705_COMPARE_MISSING %s" % src)
    dst = OUT / "r7-04-O-01-before-after.png"
    dst.write_bytes(src.read_bytes())
    if sha256(dst) != sha256(src):
        raise SystemExit("R705_COMPARE_COPY_DIFFERS %s" % dst)
    return dst, src


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    montage = build_classroom_montage()
    o01, o01_src = copy_o01()
    manifest = {
        "schema": "v9_r7_05_compare.v1",
        "task": "R7-05",
        "figures": [
            {
                "file": montage.name,
                "kind": "composed",
                "sources": [
                    "tests/acceptance/evidence/v9/r7/r7-03/classroom/baseline/iso.png",
                    "tests/acceptance/evidence/v9/r7/r7-03/classroom/fixed/iso.png",
                ],
                "labelsFrom": "tests/acceptance/evidence/v9/r7/r7-03/classroom/"
                              "{baseline,fixed}/measure.json#contact",
                "counts": {"before": counts("classroom", "baseline"),
                           "after": counts("classroom", "fixed")},
                "sha256": sha256(montage),
                "bytes": montage.stat().st_size,
            },
            {
                "file": o01.name,
                "kind": "byte-identical copy",
                "source": "tests/acceptance/evidence/v9/r7/r7-04/review-crops/"
                          "O-01_before_after_2x.png",
                "sha256": sha256(o01),
                "sourceSha256": sha256(o01_src),
                "bytes": o01.stat().st_size,
            },
        ],
    }
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for fig in manifest["figures"]:
        print("R705_COMPARE %-38s %s bytes=%d sha256=%s"
              % (fig["file"], fig["kind"], fig["bytes"], fig["sha256"][:16]))
    print("R705_COMPARE_OK figures=%d dir=%s"
          % (len(manifest["figures"]), OUT.relative_to(ROOT)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
