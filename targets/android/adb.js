import { spawn } from 'node:child_process';
import { constants } from 'node:fs';
import { access, stat } from 'node:fs/promises';
import { homedir } from 'node:os';
import path from 'node:path';

export class AndroidError extends Error {
  constructor(code, message, status = 400) {
    super(message);
    this.name = 'AndroidError';
    this.code = code;
    this.status = status;
  }
}

function aborted() {
  return new AndroidError('ANDROID_ABORTED', 'Android 操作已取消。', 499);
}

function execute(binary, args, { signal, timeoutMs = 10000, maxBytes = 4 * 1024 * 1024, input } = {}) {
  if (signal?.aborted) return Promise.reject(aborted());
  if (!Number.isSafeInteger(timeoutMs) || timeoutMs < 1 || timeoutMs > 600000 ||
      !Number.isSafeInteger(maxBytes) || maxBytes < 1 || maxBytes > 128 * 1024 * 1024) {
    return Promise.reject(new AndroidError('ANDROID_INVALID_ARGUMENT', 'ADB 超时或输出上限无效。'));
  }

  return new Promise((resolve, reject) => {
    const child = spawn(binary, args, { shell: false, windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'] });
    const stdout = [];
    const stderr = [];
    let length = 0;
    let settled = false;
    const timer = setTimeout(() => stop(new AndroidError('ANDROID_ADB_TIMEOUT', 'ADB 命令超时。', 504)), timeoutMs);
    const cancel = () => stop(aborted());

    function finish(error, result) {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      signal?.removeEventListener('abort', cancel);
      if (error) reject(error);
      else resolve(result);
    }

    function stop(error) {
      child.kill();
      finish(error);
    }

    function collect(chunks, chunk) {
      if (settled) return;
      length += chunk.length;
      if (length > maxBytes) {
        stop(new AndroidError('ANDROID_ADB_OUTPUT_LIMIT', 'ADB 命令输出超过上限。', 502));
        return;
      }
      chunks.push(chunk);
    }

    child.stdout.on('data', (chunk) => collect(stdout, chunk));
    child.stderr.on('data', (chunk) => collect(stderr, chunk));
    child.stdin.on('error', () => {});
    child.on('error', () => finish(new AndroidError('ANDROID_ADB_NOT_FOUND', '无法启动 ADB，请检查可执行文件。', 503)));
    child.on('close', (exitCode) => {
      if (settled) return;
      if (exitCode === 0) {
        finish(null, Buffer.concat(stdout));
        return;
      }
      const error = new AndroidError('ANDROID_ADB_FAILED', 'ADB 命令执行失败。', 502);
      error.exitCode = exitCode;
      if (input === undefined) error.stderr = Buffer.concat(stderr).subarray(0, 8192).toString('utf8');
      finish(error);
    });
    signal?.addEventListener('abort', cancel, { once: true });
    child.stdin.end(input);
  });
}

const windows = process.platform === 'win32';
const executable = windows ? 'adb.exe' : 'adb';

function sdkPaths() {
  const roots = [process.env.ANDROID_HOME, process.env.ANDROID_SDK_ROOT];
  const home = homedir();
  if (windows && process.env.LOCALAPPDATA) roots.push(path.join(process.env.LOCALAPPDATA, 'Android', 'Sdk'));
  if (process.platform === 'darwin') roots.push(path.join(home, 'Library', 'Android', 'sdk'));
  if (process.platform === 'linux') roots.push(path.join(home, 'Android', 'Sdk'));
  return roots.filter(Boolean).map((root) => path.join(root, 'platform-tools', executable));
}

async function usable(filename) {
  if (!filename) return false;
  try {
    if (windows && path.extname(filename).toLowerCase() !== '.exe') return false;
    if (!(await stat(filename)).isFile()) return false;
    await access(filename, constants.X_OK);
    return true;
  } catch {
    return false;
  }
}

async function runningAdbPaths() {
  if (!windows || !process.env.SystemRoot) return [];
  const powershell = path.join(process.env.SystemRoot, 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe');
  try {
    const argv = ['-NoProfile', '-NonInteractive', '-Command',
      '[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); (Get-Process -Name adb -ErrorAction SilentlyContinue).Path'];
    const result = await execute(powershell, argv, { timeoutMs: 3000, maxBytes: 65536 });
    return result.toString('utf8').split(/\r?\n/u).map((line) => line.trim()).filter(path.isAbsolute);
  } catch {
    return [];
  }
}

async function discover() {
  const pathDirs = (process.env.PATH ?? '').split(path.delimiter)
    .map((dir) => windows ? dir.replace(/^"|"$/gu, '') : dir).filter(path.isAbsolute);
  const override = process.env.DSH_UI_TESTING_ADB;
  const explicit = override && (path.isAbsolute(override) || path.basename(override) !== override)
    ? [path.resolve(override)] : override ? pathDirs.map((dir) => path.join(dir, override)) : [];
  for (const filename of new Set([...explicit, ...sdkPaths(), ...pathDirs.map((dir) => path.join(dir, executable))])) {
    if (await usable(filename)) return path.resolve(filename);
  }
  for (const filename of new Set(await runningAdbPaths())) {
    if (await usable(filename)) return filename;
  }
  throw new AndroidError('ANDROID_ADB_NOT_FOUND', '未找到 ADB，请安装 Android SDK Platform-Tools 或设置 DSH_UI_TESTING_ADB。', 503);
}

function validArgs(args) {
  return Array.isArray(args) && args.length > 0 && args.every((arg) => typeof arg === 'string' && !arg.includes('\0'));
}

function remoteQuote(value) {
  return `'${value.replace(/'/gu, "'\\''")}'`;
}

export function createAdb() {
  let pending;
  async function resolve() {
    pending ??= discover().catch((error) => {
      pending = undefined;
      throw error;
    });
    return pending;
  }

  async function run(args, options = {}) {
    if (!validArgs(args) || (options.input !== undefined && typeof options.input !== 'string' && !Buffer.isBuffer(options.input))) {
      throw new AndroidError('ANDROID_INVALID_ARGUMENT', 'ADB 参数无效。');
    }
    if (options.signal?.aborted) throw aborted();
    const binary = await resolve();
    try {
      return await execute(binary, args, options);
    } catch (error) {
      if (error.code === 'ANDROID_ADB_NOT_FOUND') pending = undefined;
      throw error;
    }
  }

  async function shell(serial, args, options = {}) {
    if (typeof serial !== 'string' || !serial || serial.includes('\0') || !validArgs(args)) {
      throw new AndroidError('ANDROID_INVALID_ARGUMENT', 'ADB 设备序列号或远端参数无效。');
    }
    if (options.asUid !== undefined && (!Number.isSafeInteger(options.asUid) || options.asUid < 0 || options.asUid > 32767)) {
      throw new AndroidError('ANDROID_INVALID_ARGUMENT', 'ADB 远端执行用户无效。');
    }
    const transportId = options.transportId === undefined ? null : String(options.transportId);
    if (transportId !== null && !/^[1-9]\d*$/u.test(transportId)) {
      throw new AndroidError('ANDROID_INVALID_ARGUMENT', 'ADB 传输 ID 无效。');
    }
    const selector = transportId === null ? ['-s', serial] : ['-t', transportId];
    let command = args.map(remoteQuote).join(' ');
    if (options.asUid !== undefined) command = `su ${options.asUid} sh -c ${remoteQuote(command)}`;
    const output = await run([...selector, 'shell', command], options);
    return output.toString('utf8');
  }

  return { run, shell, resolve };
}
