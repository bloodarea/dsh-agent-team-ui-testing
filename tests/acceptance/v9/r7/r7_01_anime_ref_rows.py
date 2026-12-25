from PIL import Image
import numpy as np

p = 'docs/internal/blender-agent/v9-input/crops/character_front.png'
a = np.asarray(Image.open(p).convert('RGB')).astype(np.int32)
bg = np.array([215, 219, 222])
fg = np.abs(a - bg).sum(axis=2) > 30
r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
skin = fg & (r > 200) & (r - g < 45) & (g - b < 30) & (g > 175) & ((r - b) > 15)
print('row  fg_xmin fg_xmax fg_w | skin_n skin_xmin skin_xmax skin_w  (central band 200..460)')
for y in range(0, 300, 4):
    m = fg[y]
    s = skin[y].copy()
    s[:200] = False
    s[461:] = False
    if m.any():
        xx = np.where(m)[0]
    else:
        xx = [0, 0]
    n = int(s.sum())
    if n:
        sx = np.where(s)[0]
        print(f'{y:4d} {xx[0]:5d} {xx[-1]:5d} {xx[-1]-xx[0]+1:5d} | {n:5d} {sx.min():5d} {sx.max():5d} {sx.max()-sx.min()+1:5d}')
    else:
        print(f'{y:4d} {xx[0]:5d} {xx[-1]:5d} {xx[-1]-xx[0]+1:5d} |     0')
