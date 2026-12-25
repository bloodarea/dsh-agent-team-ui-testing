"""Draw orthographic wireframes from the dumped Blender base mesh (internal probe)."""
import argparse
import colorsys
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw


def normal(pts):
    a = pts[1] - pts[0]
    b = pts[2] - pts[0]
    return np.cross(a, b)


def render(vertices, edges, faces, *, view, bounds, width, height, name, out, pad=30):
    lo, hi = np.array(bounds[0], float), np.array(bounds[1], float)
    if view == 'front':
        uv = vertices[:, [0, 2]]
        depth = vertices[:, 1]
        view_normal_axis, sign = 1, -1
    elif view == 'back':
        uv = np.column_stack((-vertices[:, 0], vertices[:, 2]))
        depth = -vertices[:, 1]
        view_normal_axis, sign = 1, 1
    elif view == 'right':
        uv = np.column_stack((vertices[:, 1], vertices[:, 2]))
        depth = -vertices[:, 0]
        view_normal_axis, sign = 0, 1
    elif view == 'left':
        uv = np.column_stack((-vertices[:, 1], vertices[:, 2]))
        depth = vertices[:, 0]
        view_normal_axis, sign = 0, -1
    else:
        raise ValueError(view)
    # u/z bounds are supplied; depth does not affect the orthographic scales.
    def pix(p):
        return ((p[0] - lo[0]) / (hi[0] - lo[0]) * (width - 2 * pad) + pad,
                (hi[1] - p[1]) / (hi[1] - lo[1]) * (height - 2 * pad) + pad)
    image = Image.new('RGB', (width, height), (250, 250, 248))
    draw = ImageDraw.Draw(image)
    visible = []
    for f in faces:
        pts = vertices[f['verts']]
        n = normal(pts)
        if n[view_normal_axis] * sign <= 0:
            continue
        center_depth = depth[f['verts']].mean()
        visible.append((center_depth, f, pts, n))
    visible.sort(key=lambda item: item[0], reverse=True)
    # Soft face-set tint; deterministic hue from Blender sculpt face set id.
    for _, f, pts, n in visible:
        fs = int(f.get('faceSet', 0))
        hue = ((fs * 0.61803398875) % 1.0)
        rgb = colorsys.hsv_to_rgb(hue, 0.18, 0.93)
        col = tuple(int(v * 255) for v in rgb)
        xy = [pix(uv[i]) for i in f['verts']]
        draw.polygon(xy, fill=col)
    # All visible edges on top. Front-facing only avoids drawing the far side.
    drawn = set()
    for _, f, pts, n in visible:
        for i, a in enumerate(f['verts']):
            b = f['verts'][(i + 1) % len(f['verts'])]
            key = (min(a, b), max(a, b))
            if key in drawn:
                continue
            drawn.add(key)
            draw.line([pix(uv[a]), pix(uv[b])], fill=(39, 45, 51), width=1)
    # Extremities of the orthographic silhouette for orientation/debugging.
    draw.rectangle((0, 0, width - 1, height - 1), outline=(70, 70, 70), width=2)
    draw.text((8, 6), f'{name} base cage  {view}  bounds={bounds}  drawnEdges={len(drawn)}',
              fill=(0, 0, 0))
    out.parent.mkdir(parents=True, exist_ok=True)
    image.save(out, optimize=True)
    return {'file': str(out), 'view': view, 'bounds': bounds, 'drawnVisibleFaces': len(visible),
            'drawnVisibleEdges': len(drawn), 'size': [width, height]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--arrays', required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--name', default='human-base-female')
    args = parser.parse_args()
    arrays = json.loads(Path(args.arrays).read_text(encoding='utf-8'))
    vertices = np.array(arrays['vertices'], dtype=float)
    # The asset bundle lays collections out in a row; reset the visible x-offset
    # only for these inspection drawings.  The dumped world coordinates stay
    # untouched and all topology statistics are computed before this shift.
    vertices[:, 0] -= (vertices[:, 0].min() + vertices[:, 0].max()) / 2
    faces = arrays['faces']
    out = Path(args.out)
    results = []
    full = ((-0.47, -0.02), (0.47, 1.72))
    results.append(render(vertices, arrays['edges'], faces, view='front',
                          bounds=full, width=1100, height=1800,
                          name=args.name, out=out / 'full-front.png'))
    results.append(render(vertices, arrays['edges'], faces, view='back',
                          bounds=full, width=1100, height=1800,
                          name=args.name, out=out / 'full-back.png'))
    results.append(render(vertices, arrays['edges'], faces, view='right',
                          bounds=((-0.24, -0.02), (0.24, 1.72)), width=700, height=1800,
                          name=args.name, out=out / 'full-right.png'))
    # Large closeups of one shoulder/upper arm and the torso-pelvis junction.  The
    # bounds are deliberately broad: they are wire inspection views, not a claim
    # that a named joint loop or landmark exists.
    results.append(render(vertices, arrays['edges'], faces, view='front',
                          bounds=((0.05, 1.10), (0.46, 1.56)), width=1400, height=1400,
                          name=args.name, out=out / 'closeup-right-arm-front.png'))
    results.append(render(vertices, arrays['edges'], faces, view='front',
                          bounds=((0.08, 0.72), (0.46, 1.32)), width=1200, height=1600,
                          name=args.name, out=out / 'closeup-forearm-front.png'))
    results.append(render(vertices, arrays['edges'], faces, view='front',
                          bounds=((-0.25, 0.42), (0.25, 0.98)), width=1300, height=1300,
                          name=args.name, out=out / 'closeup-hip-knee-front.png'))
    results.append(render(vertices, arrays['edges'], faces, view='right',
                          bounds=((-0.24, 0.67), (0.24, 1.30)), width=1500, height=1400,
                          name=args.name, out=out / 'closeup-torso-right.png'))
    (out / 'wire-index.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
    print('TEMPLATE_WIRE', len(results))


if __name__ == '__main__':
    main()
