"""Compose labelled contact sheets for the round review (Pillow, no Blender).

Usage:
  python -B tests/acceptance/v9/round-review/make_sheet.py OUT.png COLS CELL_W \
      LABEL=PATH [LABEL=PATH ...]
"""
import sys
from PIL import Image, ImageDraw, ImageFont


def load_font(size=22):
    for name in ('segoeui.ttf', 'arial.ttf', 'DejaVuSans.ttf'):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def main():
    out, cols, cell_w = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    items = []
    for arg in sys.argv[4:]:
        label, path = arg.split('=', 1)
        items.append((label, path))
    imgs = [Image.open(p).convert('RGBA') for _, p in items]
    scale = cell_w / imgs[0].width
    cell_h = int(imgs[0].height * scale)
    rows = (len(items) + cols - 1) // cols
    pad, cap = 12, 34
    W = cols * cell_w + (cols + 1) * pad
    H = rows * (cell_h + cap) + (rows + 1) * pad
    sheet = Image.new('RGB', (W, H), (245, 246, 248))
    draw = ImageDraw.Draw(sheet)
    font = load_font(20)
    for i, ((label, path), im) in enumerate(zip(items, imgs)):
        r, c = divmod(i, cols)
        x = pad + c * (cell_w + pad)
        y = pad + r * (cell_h + cap + pad)
        bg = Image.new('RGB', im.size, (32, 34, 38))
        bg.paste(im, mask=im.split()[3] if im.mode == 'RGBA' else None)
        sheet.paste(bg.resize((cell_w, cell_h), Image.LANCZOS), (x, y))
        draw.text((x + 4, y + cell_h + 6), label, fill=(30, 33, 38), font=font)
    sheet.save(out)
    print('SHEET_OK', out, sheet.size)


if __name__ == '__main__':
    main()
