import { constants } from 'node:fs';
import { link, lstat, mkdir, open, opendir, realpath, rename, stat, unlink } from 'node:fs/promises';
import { randomBytes } from 'node:crypto';
import { crc32 } from 'node:zlib';
import { basename, dirname, extname, isAbsolute, join, relative, resolve } from 'node:path';

const MAX_PROJECTS = 500;
const MAX_ENTRIES = 12000;
const MAX_PREVIEW_BYTES = 16 * 1024 * 1024;
const validPart = part => part && !part.startsWith('.') && part !== 'node_modules'
  && !/[\\:\u0000-\u001f\u007f]/u.test(part);
const allowedName = name => typeof name === 'string' && Buffer.byteLength(name) <= 1024
  && name.split('/').every(validPart) && !/^docs\/internal\/olds?(?:\/|$)/iu.test(name);
const missing = error => ['ENOENT', 'ENOTDIR', 'EACCES', 'EPERM'].includes(error.code);
const projectError = (message, status = 400) => Object.assign(new Error(message), { code: 'BLENDER_PROJECT_INVALID', status });

export function isBlenderProjectName(name) {
  return allowedName(name) && /\.blend$/iu.test(name);
}

// Resolve every component without following workspace child links or junctions.
async function workspaceEntry(directory, name, kind) {
  if (!directory || (name !== '' && !allowedName(name))) return null;
  try {
    const root = await realpath(directory);
    let current = root;
    for (const part of name ? name.split('/') : []) {
      current = join(current, part);
      if ((await lstat(current)).isSymbolicLink()) return null;
    }
    const file = await realpath(current);
    const fromRoot = relative(root, file);
    if (isAbsolute(fromRoot) || fromRoot === '..' || fromRoot.startsWith('../') || fromRoot.startsWith('..\\') || file !== resolve(current)) return null;
    const info = await lstat(file);
    return (kind === 'directory' ? info.isDirectory() : info.isFile()) ? { file, info, root } : null;
  } catch (error) { if (missing(error)) return null; throw error; }
}

export async function resolveBlenderProject(directory, name) {
  if (!isBlenderProjectName(name)) return null;
  return (await workspaceEntry(directory, name, 'file'))?.file ?? null;
}

export function blenderProjectPreviewName(name) {
  return `${name.slice(0, -extname(name).length)}_preview.png`;
}

export async function listBlenderProjects(directory, signal, relativeDirectory, query = '') {
  const projects = [], directories = [], projectDetails = [], directoryDetails = [];
  if (!directory) return { projects, directories, projectDetails, directoryDetails, truncated: false };
  const root = await realpath(directory);
  const legacyScan = relativeDirectory === undefined;
  const search = query.trim().toLowerCase();
  const folders = [relativeDirectory ?? ''];
  let entries = 0, truncated = false;
  while (folders.length && !truncated) {
    const prefix = folders.pop();
    signal.throwIfAborted();
    const validated = await workspaceEntry(root, prefix, 'directory');
    if (!validated && prefix === relativeDirectory) throw projectError('当前工作区找不到此目录。', 404);
    if (!validated) continue;
    const folder = await opendir(validated.file).catch(error => { if (missing(error)) return null; throw error; });
    if (!folder && (prefix === relativeDirectory || !prefix)) throw projectError('无法读取此目录。', 404);
    if (!folder) continue;
    for await (const entry of folder) {
      signal.throwIfAborted();
      if (legacyScan && (++entries > MAX_ENTRIES || projects.length >= MAX_PROJECTS)) { truncated = true; break; }
      const name = prefix ? `${prefix}/${entry.name}` : entry.name;
      if (!allowedName(name)) continue;
      const kind = entry.isDirectory() ? 'directory' : entry.isFile() && isBlenderProjectName(name) ? 'file' : null;
      if (!kind) continue;
      if (kind === 'directory' && (legacyScan || search)) folders.push(name);
      if (search && !entry.name.toLowerCase().includes(search)) continue;
      const value = await workspaceEntry(root, name, kind);
      if (!value) continue;
      if (kind === 'directory') {
        directories.push(name);
        directoryDetails.push({ name, modifiedAt: value.info.mtimeMs });
      } else {
        projects.push(name);
        const detail = { name, size: value.info.size, modifiedAt: value.info.mtimeMs };
        if (legacyScan) {
          const version = await blenderProjectVersion(value.file);
          const preview = await openCurrentPreview(root, name, version);
          await preview?.close();
          detail.hasPreview = !!preview;
        }
        projectDetails.push(detail);
      }
    }
  }
  const compare = new Intl.Collator(undefined, { numeric: true }).compare;
  projects.sort(compare); directories.sort(compare);
  projectDetails.sort((a, b) => compare(a.name, b.name));
  directoryDetails.sort((a, b) => compare(a.name, b.name));
  return { projects, directories, projectDetails, directoryDetails, rootLabel: basename(root), truncated };
}

const validPngSize = size => size >= 33 && size <= MAX_PREVIEW_BYTES;

function validPng(bytes) {
  return Buffer.isBuffer(bytes) && validPngSize(bytes.length)
    && bytes.subarray(0, 8).toString('hex') === '89504e470d0a1a0a'
    && bytes.toString('ascii', 12, 16) === 'IHDR'
    && bytes.readUInt32BE(16) > 0 && bytes.readUInt32BE(20) > 0
    && bytes.readUInt32BE(16) * bytes.readUInt32BE(20) <= 8_388_608;
}

const PREVIEW_KEYWORD = 'DSH Blend Project';
const PNG_HEADER_BYTES = 33;

export async function blenderProjectVersion(path) {
  if (!path) return null;
  const info = await stat(path, { bigint: true }).catch(error => {
    if (missing(error)) return null;
    throw error;
  });
  return info?.isFile() ? { size: String(info.size), mtimeNs: String(info.mtimeNs), ctimeNs: String(info.ctimeNs) } : null;
}

function previewText(name, version) {
  // JSON escapes non-Latin-1 names so the PNG tEXt payload is valid ASCII.
  const json = JSON.stringify({ name, ...version }).replace(/[^\x20-\x7e]/g, char => `\\u${char.charCodeAt(0).toString(16).padStart(4, '0')}`);
  return Buffer.from(`${PREVIEW_KEYWORD}\0${json}`, 'ascii');
}

function previewChunk(name, version) {
  const text = previewText(name, version);
  const chunk = Buffer.alloc(text.length + 12);
  chunk.writeUInt32BE(text.length);
  chunk.write('tEXt', 4, 'ascii');
  text.copy(chunk, 8);
  chunk.writeUInt32BE(crc32(chunk.subarray(4, -4)), chunk.length - 4);
  return chunk;
}

async function openCurrentPreview(directory, name, version) {
  if (!version) return null;
  const preview = await workspaceEntry(directory, blenderProjectPreviewName(name), 'file');
  const chunk = previewChunk(name, version);
  const prefix = Buffer.alloc(PNG_HEADER_BYTES + chunk.length);
  if (!preview || preview.info.size > MAX_PREVIEW_BYTES || preview.info.size < prefix.length) return null;
  const handle = await open(preview.file, constants.O_RDONLY | (constants.O_NOFOLLOW || 0)).catch(error => {
    if (missing(error) || error.code === 'ELOOP') return null;
    throw error;
  });
  if (!handle) return null;
  let matches = false;
  try {
    const info = await handle.stat();
    if (!info.isFile() || info.size < prefix.length || info.size > MAX_PREVIEW_BYTES) return null;
    const { bytesRead } = await handle.read(prefix, 0, prefix.length, 0);
    matches = bytesRead === prefix.length && validPng(prefix) && prefix.subarray(PNG_HEADER_BYTES).equals(chunk);
    return matches ? handle : null;
  } finally { if (!matches) await handle.close(); }
}

export async function readBlenderProjectPreview(directory, name) {
  const path = await resolveBlenderProject(directory, name);
  if (!path) return null;
  const version = await blenderProjectVersion(path);
  const handle = await openCurrentPreview(directory, name, version);
  if (!handle) return null;
  try {
    const { size } = await handle.stat();
    if (!validPngSize(size)) return null;
    const buffer = Buffer.alloc(size);
    const { bytesRead } = await handle.read(buffer, 0, buffer.length, 0);
    return bytesRead === buffer.length && validPng(buffer) ? buffer : null;
  } finally { await handle.close(); }
}

export async function saveBlenderProjectPreview(directory, name, png, loadedVersion) {
  if (!validPng(png)) return false;
  const projectPath = await resolveBlenderProject(directory, name);
  if (!projectPath) return false;
  const version = await blenderProjectVersion(projectPath);
  if (!version || (loadedVersion && !previewText(name, version).equals(previewText(name, loadedVersion)))) return false;
  const existing = await openCurrentPreview(directory, name, version);
  if (existing) { await existing.close(); return false; }

  const folder = dirname(projectPath);
  const path = join(folder, basename(blenderProjectPreviewName(name)));
  const chunk = previewChunk(name, version);
  if (!validPngSize(png.length + chunk.length)) return false;
  const temp = join(folder, `.dsh-preview-${randomBytes(12).toString('hex')}.tmp`);
  const handle = await open(temp, 'wx', 0o600);
  try {
    try { await handle.writeFile(Buffer.concat([png.subarray(0, PNG_HEADER_BYTES), chunk, png.subarray(PNG_HEADER_BYTES)])); }
    finally { await handle.close(); }
    const latestPath = await resolveBlenderProject(directory, name);
    if (latestPath !== projectPath) return false;
    const latest = await blenderProjectVersion(latestPath);
    if (!latest || !previewText(name, latest).equals(previewText(name, version))) return false;
    const current = await openCurrentPreview(directory, name, version);
    if (current) { await current.close(); return false; }
    const previous = await lstat(path).catch(error => { if (error.code === 'ENOENT') return null; throw error; });
    if (previous) {
      if (!previous.isFile() || previous.isSymbolicLink()) return false;
      await rename(temp, path);
    } else {
      // Publish a complete file without overwriting a concurrently created preview.
      return await link(temp, path).then(() => true, error => {
        if (error.code === 'EEXIST') return false;
        throw error;
      });
    }
    return true;
  } finally { await unlink(temp).catch(error => { if (error.code !== 'ENOENT') throw error; }); }
}

export async function createBlenderProjectDirectory(directory, parent, name) {
  if (typeof parent !== 'string' || typeof name !== 'string' || !validPart(name) || name.includes('/') || name.length > 128) {
    throw projectError('文件夹名称无效。');
  }
  const folder = await workspaceEntry(directory, parent, 'directory');
  if (!folder) throw projectError('当前工作区找不到此目录。', 404);
  try { await mkdir(join(folder.file, name)); }
  catch (error) {
    if (error.code === 'EEXIST') throw projectError('同名文件或文件夹已存在。', 409);
    if (missing(error) || error.code === 'EROFS') throw projectError('无法在此目录创建文件夹。', 403);
    throw error;
  }
  return parent ? `${parent}/${name}` : name;
}
