"""Orthographic PNG evidence from actual mesh arrays exported in Blender.

Depth-sorted polygons are a CPU preview, with fixed world-axis cameras and
per-part bounds shared between wireframe, evaluated subdivision and heatmap.
"""
import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


COLORS = {0: '#e8e9ed', 1: '#dfb866', 2: '#e8aa54', 3: '#4da9d4',
          4: '#3cbd88', 5: '#f6c252', 6: '#ee735d'}
BACKGROUND = '#18232c'
FG = '#dce5ea'
SIZE = (1400, 800)


def load(path):
    with np.load(path) as data:
        return {key: data[key] for key in data.files}


def font(size):
    try:
        return ImageFont.truetype('C:/Windows/Fonts/consola.ttf', size)
    except OSError:
        return ImageFont.load_default()


def face_colors(mesh, depth, light):
    v, loops, starts = mesh['vertices'], mesh['loops'], mesh['starts']
    p0, p1, p2 = (v[loops[starts + offset]] for offset in (0, 1, 2))
    normals = np.cross(p1-p0, p2-p0)
    norms = np.linalg.norm(normals, axis=1)
    normals /= np.maximum(norms, 1e-12)[:, None]
    brightness = 0.28 + 0.67 * np.maximum(0, normals @ light)
    # Backfaces remain visible where an open component exposes its inside.
    brightness = np.maximum(brightness, 0.25 + 0.20 * np.maximum(0, -normals @ depth))
    return np.clip(brightness[:, None] * np.array([185, 205, 218]), 0, 255).astype(np.uint8)


def draw_view(image, mesh, bounds_mesh, view, style, region):
    draw = ImageDraw.Draw(image)
    vertices = mesh['vertices']
    corners = bounds_mesh['vertices']
    horizontal, vertical, depth = view
    x = vertices @ horizontal
    y = vertices @ vertical
    z = vertices @ depth
    bx, by = corners @ horizontal, corners @ vertical
    left, top, right, bottom = region
    span_x = max(float(np.ptp(bx)), 1e-10)
    span_y = max(float(np.ptp(by)), 1e-10)
    scale = min((right-left-32) / span_x, (bottom-top-36) / span_y)
    px = (x - (bx.min()+bx.max())/2)*scale + (left+right)/2
    py = -(y - (by.min()+by.max())/2)*scale + (top+bottom)/2
    xy = np.column_stack((px, py))
    loops, starts, counts = (mesh[k] for k in ('loops', 'starts', 'counts'))
    depths = np.add.reduceat(z[loops], starts)/counts
    order = np.argsort(depths, kind='stable')
    shades = face_colors(mesh, depth, (depth+horizontal*0.25+vertical*0.5)/1.146)
    valence = mesh.get('full_valence', np.bincount(mesh['edges'].reshape(-1), minlength=len(vertices)))
    for face_idx in order:
        start = starts[face_idx]
        face = loops[start:start+counts[face_idx]]
        points = [tuple(xy[i]) for i in face]
        color = tuple(int(v) for v in shades[face_idx])
        if style.startswith('wire'):
            draw.polygon(points, fill=color, outline='#283942')
        elif style == 'heat':
            draw.polygon(points, fill='#283e48', outline='#47606a')
            for i in face:
                x0, y0 = xy[i]
                value = min(int(valence[i]), 6)
                radius = 2.2 if value != 4 else 1.6
                draw.ellipse((x0-radius, y0-radius, x0+radius, y0+radius), fill=COLORS[value])
        else:
            draw.polygon(points, fill=color)


def visual(out, part, style, mesh, bounds):
    front = (np.array([0., -1., 0.]), np.array([0., 0., 1.]), np.array([1., 0., 0.]))
    side = (np.array([1., 0., 0.]), np.array([0., 0., 1.]), np.array([0., 1., 0.]))
    img = Image.new('RGB', SIZE, BACKGROUND)
    draw = ImageDraw.Draw(img)
    draw.text((24, 14), f'{part}  |  {style}  |  V={len(mesh["vertices"]):,} F={len(mesh["starts"]):,}',
              fill=FG, font=font(24))
    draw.text((24, 53), 'Front (+X)', fill=FG, font=font(18))
    draw.text((720, 53), 'Side (+Y)', fill=FG, font=font(18))
    draw.line((700, 80, 700, 735), fill='#42525d', width=1)
    draw_view(img, mesh, bounds, front, style, (20, 78, 680, 750))
    draw_view(img, mesh, bounds, side, style, (720, 78, 1380, 750))
    if style == 'heat':
        draw = ImageDraw.Draw(img)
        for i, (val, label) in enumerate(((2, '<=2'), (3, '3'), (4, '4'), (5, '5'), (6, '>=6'))):
            x = 30 + 110*i
            draw.ellipse((x, 760, x+16, 776), fill=COLORS[val])
            draw.text((x+22, 759), label, fill=FG, font=font(18))
    img.save(out)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for path in sorted(args.directory.glob('*_low.npz')):
        part = path.stem.removesuffix('_low')
        low = load(path)
        bent_path = args.directory / f'{part}_bent.npz'
        bounds = low
        if bent_path.is_file():
            bounds = {'vertices': np.concatenate((low['vertices'], load(bent_path)['vertices']))}
        for style in ('wire', 'heat'):
            visual(args.out / f'{part}_{style}.png', part, style, low, bounds)
        for suffix, style in (('subdiv', 'subdivision'), ('seed', 'wire-seed'), ('bent', 'wire-bent')):
            other = args.directory / f'{part}_{suffix}.npz'
            if other.is_file():
                visual(args.out / f'{part}_{suffix}.png', part, style, load(other), bounds)
        print(f'Visuals written for {part}', flush=True)


if __name__ == '__main__':
    main()
