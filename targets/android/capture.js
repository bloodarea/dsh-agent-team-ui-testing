import { createHash } from 'node:crypto';
import { join } from 'node:path';
import { lstat, mkdir, readFile, readdir, realpath, writeFile } from 'node:fs/promises';
import { cropImageAsync, encodePngRgbaAsync } from '../../vision-t3.js';
import { AndroidError } from './adb.js';
import { overlay } from './capture-overlay.js';

const invalid = message => { throw new AndroidError('INVALID_ARGUMENT', message); };
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const maxBytes = 8 * 1024 * 1024;
const maxRecords = 128;

export function tools({ read, page, host, string, integer, number, enumeration, boolean, target, region, geometryVersion, array, annotationShape, pixel }) {
  const path = string(96, '专属证据目录内的新文件名，英文数字、下划线或短横线，扩展名 .png、.jpg 或 .jpeg。');
  const revision = { ...target, geometryVersion, expectedRevision: integer(0, Number.MAX_SAFE_INTEGER) };
  const required = ['geometryVersion', 'expectedRevision'];
  return {
    android_screenshot: ['获取设备原帧 frameId。可按设备像素 region 或 annotationId 裁剪、合成共享标注、位图缩放和另存。quality 仅用于 JPEG。',
      read('screenshot', { ...target, region, annotationId: string(96), includeAnnotations: boolean,
        scale: number(0.1, 4), format: enumeration('png', 'jpeg'), quality: integer(1, 100), path })],
    android_evidence: ['列出本 Agent 持久化的截图，按 path 校验并重读原有证据，或另存到 exportPath。历史证据不能作为当前设备帧。', {
      list: read('evidence.list', target), read: read('evidence.read', { ...target, path }, ['path']),
      export: host('evidence.export', { ...target, path, exportPath: path }, ['path', 'exportPath']),
    }],
    android_annotation: ['共享设备像素标注。write 整体写回，draw 追加 shapes，erase 按 id 或 x、y 擦除最上层，clear 清空。先 read 获取几何版本及修订号。', {
      read: read('annotation.read', target),
      write: page('annotation.write', { ...revision, shapes: array(annotationShape, 0, 128) }, [...required, 'shapes']),
      draw: page('annotation.write', { ...revision, shapes: array(annotationShape, 1, 128) }, [...required, 'shapes']),
      erase: page('annotation.write', { ...revision, id: string(96), x: pixel, y: pixel }, required),
      clear: page('annotation.write', revision, required),
    }, 'action', true],
  };
}

function points(shape) {
  if (shape.type === 'brush') {
    if (!shape.points?.length) invalid('标注缺少笔迹坐标');
    return shape.points;
  }
  if (shape.type === 'circle') return [[shape.cx - shape.rx, shape.cy - shape.ry], [shape.cx + shape.rx, shape.cy + shape.ry]];
  if (shape.type === 'rect') return [[shape.x, shape.y], [shape.x + shape.width, shape.y + shape.height]];
  if (shape.type === 'text') return [[shape.x, shape.y], [shape.x + (shape.text?.length ?? 0) * 20, shape.y + 25]];
  return [[shape.x1, shape.y1], [shape.x2, shape.y2]];
}

function bounds(shape, pad = 0) {
  const vertices = points(shape);
  const xs = vertices.map(p => p[0]), ys = vertices.map(p => p[1]);
  return [Math.floor(Math.min(...xs) - pad), Math.floor(Math.min(...ys) - pad),
    Math.ceil(Math.max(...xs) + pad), Math.ceil(Math.max(...ys) + pad)];
}

function hit(shape, x, y) {
  const radius = Math.max(2, (shape.strokeWidth ?? 1) / 2);
  const [l, t, r, b] = bounds(shape, radius);
  if (x < l || x > r || y < t || y > b) return false;
  if (shape.type === 'circle') return Math.hypot((x - shape.cx) / (shape.rx + radius), (y - shape.cy) / (shape.ry + radius)) <= 1;
  if (shape.type === 'rect' || shape.type === 'text') return true;
  const vertices = points(shape);
  return vertices.slice(1).some(([ex, ey], i) => {
    const [sx, sy] = vertices[i];
    const dx = ex - sx, dy = ey - sy;
    const k = Math.max(0, Math.min(1, ((x - sx) * dx + (y - sy) * dy) / (dx * dx + dy * dy || 1)));
    return Math.hypot(x - sx - k * dx, y - sy - k * dy) <= radius;
  });
}

export function editShapes(shapes, args) {
  switch (args.action ?? 'write') {
    case 'write': return args.shapes;
    case 'clear': return [];
    case 'draw':
      if (!Array.isArray(args.shapes) || !args.shapes.length) invalid('需提供待追加的标注');
      return shapes.concat(args.shapes);
    case 'erase': {
      if (args.id !== undefined ? args.x !== undefined || args.y !== undefined : ![args.x, args.y].every(Number.isSafeInteger)) {
        invalid('擦除时需指定 id 或完整坐标');
      }
      const index = shapes.findLastIndex(shape => args.id !== undefined ? shape.id === args.id : hit(shape, args.x, args.y));
      if (index < 0) invalid('未命中标注');
      return shapes.toSpliced(index, 1);
    }
    default: invalid('标注编辑操作无效');
  }
}

function checkedName(name, format) {
  if (typeof name !== 'string' || !/^[a-zA-Z0-9_-]{1,90}\.(png|jpe?g)$/.test(name) || /^(con|prn|aux|nul|com\d|lpt\d)\./i.test(name)
    || (format && (format === 'png') !== name.endsWith('.png'))) invalid('证据文件名或扩展名无效');
  return name;
}

async function directory(root, context) {
  const { workspaceKey, sessionId, actorSessionId } = context;
  if (!root) throw new AndroidError('CAPABILITY_UNAVAILABLE', '未配置截图证据目录');
  await mkdir(root, { recursive: true });
  let path = await realpath(root);
  for (const part of ['android-captures', digest(JSON.stringify([workspaceKey, sessionId, actorSessionId ?? sessionId]))]) {
    path = join(path, part);
    await mkdir(path, { mode: 0o700 }).catch(error => { if (error.code !== 'EEXIST') throw error; });
    if (!(await lstat(path)).isDirectory()) throw new AndroidError('UNSAFE_PATH', '证据目录必须为真实目录');
  }
  return path;
}

async function regular(path, limit) {
  const stat = await lstat(path);
  if (!stat.isFile() || stat.nlink !== 1 || stat.size > limit) throw new AndroidError('UNSAFE_PATH', '证据文件无效');
  return readFile(path);
}

async function save(root, context, name, metadata, bytes) {
  checkedName(name, metadata.format);
  const dir = await directory(root, context);
  if ((await readdir(dir)).length >= maxRecords * 2) throw new AndroidError('OUTPUT_LIMIT', '已达截图证据目录上限，请手动归档');
  context.signal?.throwIfAborted();
  context.assertCurrent?.();
  const path = join(dir, name);
  const options = { flag: 'wx', mode: 0o600 };
  try {
    const record = JSON.stringify({ ...metadata, path: name });
    if (Buffer.byteLength(record) > 65536) throw new AndroidError('OUTPUT_LIMIT', '截图元数据超过 64 KiB');
    await writeFile(path, bytes, options);
    await writeFile(`${path}.json`, record, options);
  } catch (error) {
    if (error.code === 'EEXIST') invalid('证据已存在，请使用新文件名');
    throw error;
  }
  return { path: name, savedPath: path };
}

export async function evidenceAction(root, context, action, args) {
  const dir = await directory(root, context);
  if (action === 'evidence.list') {
    const names = (await readdir(dir)).filter(file => file.endsWith('.json')).map(file => file.slice(0, -5));
    return { paths: names.slice(0, maxRecords), truncated: names.length > maxRecords };
  }
  const name = checkedName(args.path);
  const path = join(dir, name);
  let metadata, bytes;
  try {
    metadata = JSON.parse(await regular(`${path}.json`, 65536));
    bytes = await regular(path, maxBytes);
    if (metadata.path !== name || metadata.bytes !== bytes.length || metadata.sha256 !== digest(bytes)) throw new Error('digest');
  } catch {
    throw new AndroidError('EVIDENCE_INCOMPLETE', '截图不可用或校验失败');
  }
  context.signal?.throwIfAborted();
  context.assertCurrent?.();
  const result = { historical: true, capture: metadata, format: metadata.format, frameId: metadata.frameId };
  if (action === 'evidence.export') return { ...result, ...await save(root, context, args.exportPath, metadata, bytes) };
  if (action !== 'evidence.read') invalid('证据操作无效');
  return { ...result, png: bytes };
}

function selectRegion(args, image, shapes) {
  let region = args.region ?? { x: 0, y: 0, width: image.width, height: image.height };
  if (args.annotationId !== undefined) {
    if (args.region !== undefined) invalid('region 与 annotationId 只能选一个');
    const shape = shapes.find(item => item.id === args.annotationId);
    if (!shape) invalid('指定标注不存在');
    const [left, top, right, bottom] = bounds(shape, shape.type === 'rect' || shape.type === 'circle' ? 0 : shape.strokeWidth ?? 1);
    const x = Math.max(0, left), y = Math.max(0, top);
    region = { x, y, width: Math.min(right, image.width) - x, height: Math.min(bottom, image.height) - y };
  }
  const { x, y, width, height } = region;
  if (![x, y, width, height].every(Number.isSafeInteger) || x < 0 || y < 0 || width < 1 || height < 1
    || x + width > image.width || y + height > image.height) invalid('裁剪范围不在设备屏幕内');
  return region;
}

function resample(image, scale) {
  const width = Math.max(1, Math.round(image.width * scale));
  const height = Math.max(1, Math.round(image.height * scale));
  if (width * height > 4 * 1024 * 1024 || Math.max(width, height) > 32768) throw new AndroidError('OUTPUT_LIMIT', '缩放结果过大');
  const rgba = Buffer.alloc(width * height * 4);
  for (let y = 0; y < height; y++) {
    const row = Math.floor((y + 0.5) * image.height / height) * image.width;
    for (let x = 0; x < width; x++) {
      const offset = (row + Math.floor((x + 0.5) * image.width / width)) * 4;
      const dst = (y * width + x) * 4;
      for (let i = 0; i < 4; i++) rgba[dst + i] = image.rgba[offset + i];
    }
  }
  return { width, height, rgba };
}

export async function screenshotResult(metadata, bytes, image, args, tab, root, context) {
  const { scale = 1, format = 'png', quality, includeAnnotations = false } = args;
  if (!['png', 'jpeg'].includes(format) || (quality !== undefined && (format !== 'jpeg'
    || !Number.isInteger(quality) || quality < 1 || quality > 100))) invalid('仅 JPEG 支持 1–100 的 quality');
  if (!Number.isFinite(scale) || scale < 0.1 || scale > 4) invalid('scale 必须为 0.1–4');
  if (args.path !== undefined) checkedName(args.path, format);
  const annotated = includeAnnotations || args.annotationId !== undefined;
  if (annotated && (!tab || tab.geometryVersion !== metadata.mapping.geometryVersion || tab.generation !== metadata.generation)) {
    throw new AndroidError('ANDROID_ANNOTATION_CONFLICT', '标注与当前画面几何版本不匹配');
  }
  const shapes = annotated ? structuredClone(tab.shapes) : [];
  const annotationRevision = annotated ? tab.annotationRevision : null;
  const region = selectRegion(args, image, shapes);
  const { signal } = context;
  const cropped = region.width !== image.width || region.height !== image.height;
  const rendered = includeAnnotations && shapes.length > 0;
  const derived = cropped || rendered || scale !== 1 || format !== 'png';
  const original = { width: image.width, height: image.height, sha256: metadata.sha256, bytes: bytes.length, format: 'png' };
  if (rendered) image = await overlay(image, shapes, signal);
  const annotationLegend = image.legend ?? [];
  if (cropped) image = await cropImageAsync(image, region, { signal });
  if (scale !== 1) image = resample(image, scale);
  if (format === 'jpeg') {
    const { default: jpeg } = await import('jpeg-js');
    bytes = jpeg.encode({ ...image, data: image.rgba }, quality ?? 90).data;
  } else if (derived) bytes = await encodePngRgbaAsync(image, { signal });
  if (bytes.length > maxBytes) throw new AndroidError('OUTPUT_LIMIT', '派生截图超过 8 MiB');
  signal?.throwIfAborted();
  if (annotated && (tab.geometryVersion !== metadata.mapping.geometryVersion || tab.annotationRevision !== annotationRevision)) {
    throw new AndroidError('ANDROID_ANNOTATION_CONFLICT', '截图期间标注已更新');
  }
  const result = { ...metadata, original, derived, format, annotationLegend, width: image.width, height: image.height,
    sha256: derived ? digest(bytes) : metadata.sha256, bytes: bytes.length,
    quality: format === 'jpeg' ? quality ?? 90 : null, region, annotationRevision, annotationsRendered: rendered,
    resampling: scale === 1 ? null : 'bitmap-nearest', scaleX: image.width / region.width, scaleY: image.height / region.height };
  if (args.path !== undefined) Object.assign(result, await save(root, context, args.path, result, bytes));
  return { ...result, png: Buffer.from(bytes) };
}
