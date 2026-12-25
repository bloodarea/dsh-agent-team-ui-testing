from PIL import Image
import numpy as np

p = r'docs/internal/blender-agent/v9-input/crops/character_front.png'
im = Image.open(p).convert('RGB')
a = np.asarray(im).astype(np.int32)
h, w, _ = a.shape
print('size', w, h)
# background: sample corners
print('corners', a[0, 0], a[0, -1], a[-1, 0], a[-1, -1])
bg = a[0, 0]
diff = np.abs(a - bg).sum(axis=2)
fg = diff > 30
rows = fg.any(axis=1)
ys = np.where(rows)[0]
print('fg rows', ys.min(), ys.max(), 'height', ys.max() - ys.min() + 1)
cols = fg.any(axis=0)
xs = np.where(cols)[0]
print('fg cols', xs.min(), xs.max())

# silhouette width per row near head (top 350 rows)
print('row: xmin xmax width  (every 10 rows top 0..340)')
for y in range(ys.min(), ys.min() + 340, 10):
    m = fg[y]
    if m.any():
        xx = np.where(m)[0]
        print(y, xx.min(), xx.max(), xx.max() - xx.min() + 1)

# skin-ish mask: warm light color, r>g>b, r-b > 25, brightness high
r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
skin = (r > 170) & (r - b > 25) & (r >= g) & (g >= b - 5) & (r - g < 80)
ys2 = np.where(skin.any(axis=1))[0]
print('skin rows range', ys2.min(), ys2.max())
print('skin width by row (every 5 rows from 0 to 400)')
for y in range(0, 400, 5):
    m = skin[y]
    n = int(m.sum())
    if n > 0:
        xx = np.where(m)[0]
        print(y, n, xx.min(), xx.max(), xx.max() - xx.min() + 1)
