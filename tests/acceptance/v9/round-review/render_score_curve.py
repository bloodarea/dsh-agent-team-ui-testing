"""Render round-review weighted score curve (x-axis R0–R11).

Points are added only when a round has both advisor and user scores.
No line exists until a second measured round is added.
"""
import json
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parents[2] / "evidence" / "v9" / "round-review"
ROUNDS = [f"R{i}" for i in range(12)]


def font(size, bold=False):
    for p in (f"C:/Windows/Fonts/msyh{'bd' if bold else ''}.ttc",
              f"C:/Windows/Fonts/segoeui{'b' if bold else ''}.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            pass
    return ImageFont.load_default()


def dashed(draw, p0, p1, fill, width=2, dash=8, gap=6):
    x0, y0 = p0
    x1, y1 = p1
    dx, dy = x1 - x0, y1 - y0
    length = (dx * dx + dy * dy) ** 0.5
    if not length:
        return
    ux, uy = dx / length, dy / length
    pos = 0
    while pos < length:
        end = min(pos + dash, length)
        draw.line((x0 + ux * pos, y0 + uy * pos, x0 + ux * end, y0 + uy * end), fill=fill, width=width)
        pos += dash + gap


def measured_rounds(target="R1"):
    out = []
    target_i = int(target[1:])
    for i in range(target_i + 1):
        p = HERE / f"R{i}-scoring.json"
        if not p.exists():
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        if d.get("scoring_kind", "target_visual") != "target_visual":
            continue  # engineering-domain rounds are not target-asset scoring
        wa = d.get("weighted_average")
        if not wa or wa.get("round_score") is None:
            continue
        out.append((f"R{i}", float(wa["round_score"]), d))
    return out


def main(round_name="R1"):
    pts = measured_rounds(round_name)
    if not pts:
        raise SystemExit("no measured round")
    w, h = 1600, 900
    image = Image.new("RGB", (w, h), (250, 250, 252))
    d = ImageDraw.Draw(image)
    title = font(28, True)
    h2 = font(22, True)
    body = font(16)
    small = font(13)
    tiny = font(11)
    d.text((50, 26), f"V9 stage review weighted score — {round_name}-R11", font=title, fill=(25, 25, 32))
    d.text((50, 68),
           "x-axis: rounds R0–R11 · points only where advisor+user scores exist · line only after >1 point",
           font=small, fill=(80, 80, 92))
    left, right, top, bottom = 120, w - 90, 130, h - 120

    def xp(i):
        return left + (i + 0.5) * (right - left) / len(ROUNDS)

    def yp(v):
        return bottom - max(0.0, min(100.0, float(v))) / 100.0 * (bottom - top)

    for tick in range(0, 101, 20):
        y = yp(tick)
        d.line((left, y, right, y), fill=(232, 234, 240), width=1)
        d.text((left - 46, y - 9), str(tick), font=small, fill=(110, 110, 122))
    for i, rnd in enumerate(ROUNDS):
        x = xp(i)
        d.line((x, top, x, bottom), fill=(238, 238, 244), width=1)
        d.text((x - 12, bottom + 16), rnd, font=body, fill=(50, 50, 65))

    y90 = yp(90)
    dashed(d, (left, y90), (right, y90), (230, 120, 20), 2)
    d.text((right - 96, y90 - 24), "sprint 90", font=small, fill=(205, 100, 10))
    y100 = yp(100)
    dashed(d, (left, y100), (right, y100), (120, 120, 130), 1, 3, 4)
    d.text((right - 84, y100 + 3), "1:1 100", font=small, fill=(110, 110, 120))

    xs = [xp(ROUNDS.index(r)) for r, _, _ in pts]
    ys = [yp(v) for _, v, _ in pts]
    if len(pts) > 1:
        d.line(list(zip(xs, ys)), fill=(20, 20, 25), width=4)
    for (rnd, val, _), x, y in zip(pts, xs, ys):
        d.ellipse((x - 9, y - 9, x + 9, y + 9), fill=(255, 255, 255), outline=(20, 20, 25), width=4)
        d.text((x + 16, y - 30), f"{rnd}: {val:.4f}", font=h2, fill=(20, 20, 25))

    last_round, last_val, last_data = pts[-1]
    bx, by = w - 470, 92
    d.rounded_rectangle((bx, by, bx + 410, by + 100), radius=8, fill=(255, 255, 255),
                        outline=(205, 208, 216), width=1)
    d.text((bx + 14, by + 10), f"{last_round} review weighted average", font=small, fill=(80, 80, 92))
    d.text((bx + 14, by + 30), f"{last_val:.4f} / 100", font=h2, fill=(25, 25, 32))
    adv = last_data["advisor_rater"]["scores"]
    usr = last_data["user_rater"]["scores"]
    adv_mean = sum(x["weighted"] for x in adv) / len(adv)
    if usr:
        usr_mean = sum(x["score"] for x in usr) / len(usr)
        d.text((bx + 14, by + 64), f"advisor mean {adv_mean:.2f}  ·  user mean {usr_mean:.2f}",
               font=small, fill=(120, 120, 132))
    else:
        d.text((bx + 14, by + 64), f"advisor mean {adv_mean:.2f}  ·  user declined scoring",
               font=small, fill=(120, 120, 132))
        d.text((50, h - 92),
               f"{last_round}: user declined scoring (domain-specific test) -> point is advisor-only mean, not the 50/50 formula.",
               font=tiny, fill=(160, 70, 30))

    lx, ly = 50, h - 62
    d.ellipse((lx, ly - 8, lx + 16, ly + 8), fill=(255, 255, 255), outline=(20, 20, 25), width=4)
    d.text((lx + 26, ly - 9), "final weighted (advisor 50% + user 50%, artifacts equal)",
           font=small, fill=(60, 60, 75))
    d.text((50, h - 32),
           "Per artifact: 50% advisor weighted (5 dims) + 50% user score; round: equal mean of artifacts.",
           font=tiny, fill=(100, 100, 112))
    out = HERE / f"{round_name}-score-curve.png"
    image.save(out)
    print(out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "R1")
