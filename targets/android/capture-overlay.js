import { annotateImageAsync } from '../../vision-t3.js';
import { AndroidError } from './adb.js';

// A host can run without Chromium, a canvas or installed Android fonts. Text is
// represented by numbered anchors plus an exact Unicode legend in the metadata.
export async function overlay(image, shapes, signal) {
  const { width, height } = image;
  const rgba = Buffer.from(image.rgba);
  let budget = 32 * 1024 * 1024;
  const labels = [];
  const legend = [];
  const charge = work => {
    budget -= work;
    if (budget < 0) throw new AndroidError('OUTPUT_LIMIT', '标注绘制超出计算上限');
  };
  for (const shape of shapes) {
    signal?.throwIfAborted();
    const coordinates = shape.type === 'circle' ? [shape.cx, shape.cy, shape.rx, shape.ry]
      : shape.type === 'rect' ? [shape.x, shape.y, shape.width, shape.height]
      : shape.type === 'text' ? [shape.x, shape.y]
      : shape.type === 'brush' ? shape.points?.flat() : [shape.x1, shape.y1, shape.x2, shape.y2];
    if (!coordinates?.length || !coordinates.every(n => Number.isFinite(n) && Math.abs(n) <= 32768)) {
      throw new AndroidError('INVALID_ARGUMENT', '合成标注需要有效的设备像素坐标');
    }
    const color = [...Buffer.from(/^#[0-9a-f]{6}$/i.test(shape.color) ? shape.color.slice(1) : 'ff0000', 'hex'), 255];
    const radius = Math.max(1, Math.min(20, shape.strokeWidth ?? 1)) / 2;
    const box = (left, top, right, bottom, inside) => {
      const l = Math.max(0, Math.floor(left)), t = Math.max(0, Math.floor(top));
      const r = Math.min(width, Math.ceil(right)), b = Math.min(height, Math.ceil(bottom));
      charge(Math.max(0, r - l) * Math.max(0, b - t) + Math.max(0, b - t));
      for (let y = t; y < b; y++) for (let x = l; x < r; x++) {
        if (inside(x + 0.5, y + 0.5)) rgba.set(color, (y * width + x) * 4);
      }
    };
    const line = (x1, y1, x2, y2) => {
      const dx = x2 - x1, dy = y2 - y1;
      const steps = Math.ceil(Math.max(Math.abs(dx), Math.abs(dy))) || 1;
      charge(steps);
      for (let i = 0; i <= steps; i++) {
        const x = x1 + i * dx / steps, y = y1 + i * dy / steps;
        box(x - radius, y - radius, x + radius, y + radius,
          (px, py) => (px - x) ** 2 + (py - y) ** 2 <= Math.max(0.5, radius ** 2));
      }
    };
    if (shape.type === 'text') {
      if (shape.x >= width || shape.y >= height) continue;
      const point = { x: Math.max(0, Math.round(shape.x)), y: Math.max(0, Math.round(shape.y)) };
      const number = labels.length + 1;
      legend.push({ number, id: shape.id, text: shape.text, point });
      labels.push({ kind: 'number', number, point, color, thickness: 1 });
    } else if (shape.type === 'rect' || shape.type === 'circle') {
      const ellipse = shape.type === 'circle';
      const rx = ellipse ? shape.rx : shape.width / 2, ry = ellipse ? shape.ry : shape.height / 2;
      const cx = ellipse ? shape.cx : shape.x + rx, cy = ellipse ? shape.cy : shape.y + ry;
      box(cx - rx - radius, cy - ry - radius, cx + rx + radius, cy + ry + radius, (x, y) => {
        const inside = pad => rx + pad > 0 && ry + pad > 0 && (ellipse
          ? ((x - cx) / (rx + pad)) ** 2 + ((y - cy) / (ry + pad)) ** 2 <= 1
          : Math.abs(x - cx) <= rx + pad && Math.abs(y - cy) <= ry + pad);
        return (shape.fill && inside(0)) || (shape.stroke && inside(radius) && !inside(-radius));
      });
    } else if (shape.type === 'brush') {
      for (let i = 1; i < shape.points.length; i++) line(...shape.points[i - 1], ...shape.points[i]);
    } else {
      const { x1, y1, x2, y2 } = shape;
      line(x1, y1, x2, y2);
      if (shape.type === 'arrow') {
        const angle = Math.atan2(y2 - y1, x2 - x1), size = Math.min(radius * 6, Math.hypot(y2 - y1, x2 - x1));
        for (const a of [angle + 0.35, angle - 0.35]) line(x2, y2, x2 - size * Math.cos(a), y2 - size * Math.sin(a));
      }
    }
  }
  let result = { width, height, rgba };
  for (let i = 0; i < labels.length; i += 64) result = await annotateImageAsync(result, labels.slice(i, i + 64), { signal });
  return { ...result, legend };
}
