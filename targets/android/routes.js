import { createWriteStream } from 'node:fs';
import { readFileSync } from 'node:fs';
import { once } from 'node:events';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { Transform } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { AndroidError } from './adb.js';

const MAX_FILE_BYTES = 128 * 1024 * 1024;
function clientBuild() {
  try { return JSON.parse(readFileSync(new URL('../../dist/client-build.json', import.meta.url), 'utf8')).buildId || null; }
  catch { return null; }
}
const PANEL_ACTIONS = new Set([
  'state', 'tab.add', 'tab.select', 'tab.close', 'tab.lock', 'device.scan', 'device.test', 'device.save', 'device.remove',
  'device.channel', 'device.connect', 'status', 'tree', 'input', 'routes', 'navigate', 'app', 'theme', 'proxy', 'fixture',
  'annotation.read', 'annotation.write',
]);
export const ANDROID_ROUTES = new Set(['/android/command', '/android/frame', '/android/upload', '/android/video']);

async function upload(req, url, signal, invoke) {
  const args = { tabId: url.searchParams.get('tabId'), generation: Number(url.searchParams.get('generation')) };
  const name = url.searchParams.get('name');
  const size = Number(req.headers['content-length']);
  if (!args.tabId || !Number.isSafeInteger(args.generation) || args.generation < 1 || !name || name.length > 200
    || /[\u0000-\u001f\u007f<>:"/\\|?*]/u.test(name) || ['.', '..'].includes(name)) {
    throw new AndroidError('INVALID_ARGUMENT', '需要有效的目标和文件名');
  }
  if (!Number.isSafeInteger(size) || size < 1 || size > MAX_FILE_BYTES) {
    throw new AndroidError('ANDROID_UPLOAD_SIZE', '文件须大于 0 字节且不超过 128 MiB', 413);
  }
  const dir = await mkdtemp(join(tmpdir(), 'dsh-android-'));
  try {
    const path = join(dir, /\.apk$/iu.test(name) ? 'upload.apk' : 'upload');
    let bytes = 0;
    const limit = new Transform({ transform(chunk, _encoding, callback) {
      bytes += chunk.length;
      callback(bytes > size ? new AndroidError('ANDROID_UPLOAD_SIZE', '上传大小与声明不符', 413) : null, chunk);
    } });
    await pipeline(req, limit, createWriteStream(path, { flags: 'wx', mode: 0o600 }), { signal });
    if (bytes !== size) throw new AndroidError('ANDROID_UPLOAD_SIZE', '上传未完成', 400);
    return await invoke('upload', { ...args, name, path });
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
}

export async function handleAndroidRoute(req, res, { action, url, readJson, sendJson, resolveContext, runtime }) {
  if (req.method !== 'POST') {
    res.setHeader('Allow', 'POST');
    sendJson(res, 405, { ok: false, code: 'METHOD_NOT_ALLOWED', error: 'Android 请求需要 POST' });
    return;
  }
  const controller = new AbortController();
  const onClose = () => controller.abort();
  res.once('close', onClose);
  const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(action === '/android/video' ? 590000 : action === '/android/upload' ? 180000 : 35000)]);
  try {
    const context = await resolveContext(signal);
    const invoke = (operation, args) => runtime.request(operation, args, context);
    if (action === '/android/upload') {
      const value = await upload(req, url, signal, invoke);
      if (!res.destroyed) sendJson(res, 200, { ok: true, ...value });
      return;
    }
    const body = await readJson(req);
    if (action === '/android/video') {
      const video = await invoke('video', body);
      try {
        video.validate();
        res.writeHead(200, { 'Content-Type': 'application/octet-stream', 'Cache-Control': 'no-store, no-transform',
          'X-Content-Type-Options': 'nosniff', 'X-Android-Origin-Ms': String(video.origin) });
        for await (const chunk of video.socket) {
          video.validate();
          if (!res.write(chunk)) await once(res, 'drain', { signal });
        }
        res.end();
      } finally { await video.close(); }
      return;
    }
    if (action === '/android/frame') {
      const frame = await invoke('frame', body);
      if (res.destroyed) return;
      res.writeHead(200, { 'Content-Type': 'image/png', 'Content-Length': frame.png.length, 'Cache-Control': 'no-store',
        'X-Content-Type-Options': 'nosniff', 'X-Android-Width': frame.width, 'X-Android-Height': frame.height,
        'X-Android-Latency-Ms': frame.latencyMs, 'X-Android-Captured-At': frame.capturedAt,
        'X-Android-Geometry-Version': frame.geometryVersion,
        ...(Number.isInteger(frame.rotation) ? { 'X-Android-Rotation': frame.rotation } : {}) });
      res.end(frame.png);
      return;
    }
    if (!body || Object.keys(body).some(key => !['action', 'args'].includes(key)) || !PANEL_ACTIONS.has(body.action)) {
      throw new AndroidError('INVALID_ARGUMENT', '未知的 Android 面板操作');
    }
    const value = await invoke(body.action, body.args);
    if (!res.destroyed) sendJson(res, 200, { ok: true, clientBuild: clientBuild(), ...value });
  } catch (error) {
    if (res.headersSent) { res.destroy(); return; }
    if (res.destroyed) return;
    sendJson(res, Number.isInteger(error.status) ? error.status : error?.code === 'INVALID_ARGUMENT' ? 400 : 500,
      { ok: false, code: error.code ?? 'ANDROID_INTERNAL', error: error.code ? error.message : 'Android 请求处理失败' });
  } finally {
    res.off('close', onClose);
  }
}
