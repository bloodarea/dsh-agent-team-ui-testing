import { spawn } from 'node:child_process';
import { access, stat } from 'node:fs/promises';
import { homedir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { AndroidError } from './adb.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const AGENT_PATH = path.join(HERE, 'native-agent.bundle.js');
const HOST_PATH = path.join(HERE, 'native-host.py');
const REMOTE_SERVER = '/data/local/tmp/frida-server-dsh';
const REMOTE_NAME = 'frida-server-dsh';
const PYTHON = process.env.DSH_ANDROID_PYTHON || process.env.DSH_PYTHON || process.env.PYTHON
  || (process.platform === 'win32' ? 'python' : 'python3');

export const NATIVE_TOOL_NAMES = Object.freeze([
  'android_memory_search', 'android_memory_rw', 'android_pointer_chain', 'android_memory_freeze',
  'android_hook_intercept', 'android_code_inject', 'android_code_patch',
]);

// The device is rooted only when a process-level tool needs Frida. While adbd
// is root, the runtime routes ordinary shell/SDK commands through `su 2000`
// so debuggable-app providers still see the expected ADB shell UID.
const rooted = new Set();
const weRooted = new Set();
const sessions = new WeakMap();
const activeSessions = new Set();

export function rootedSerial(serial) { return rooted.has(serial); }

function fail(code, message, status = 409) { throw new AndroidError(code, message, status); }

const numericTypes = ['i8', 'u8', 'i16', 'u16', 'i32', 'u32', 'i64', 'u64', 'f32', 'f64'];
const valueTypes = [...numericTypes, 'bytes', 'utf8'];

export function tools({ target, string, integer, number, boolean, enumeration, array, read, page }) {
  const address = string(128, '0x 十六进制或十进制地址字符串。');
  const type = enumeration(...numericTypes);
  const allType = enumeration(...valueTypes);
  const value = number(-Number.MAX_SAFE_INTEGER, Number.MAX_SAFE_INTEGER);
  const hex = { ...string(512, '连续 hex 字节（两位一组，最多 256 字节）。', 2), pattern: '^(?:[0-9a-fA-F]{2})+$' };
  const rangeBorders = {
    rangeStart: address, rangeEnd: address,
  };
  const pointerScan = {
    ...target, target: address, maxDepth: integer(1, 4), maxOffset: integer(0, 4096),
    limit: integer(1, 100), writableOnly: boolean, maxBytes: integer(1, 536870912),
    timeoutMs: integer(1000, 60000), ...rangeBorders,
  };
  return {
    android_memory_search: ['进程数值扫描：start 建立候选地址集，refine 用当前值/变化筛选，list 查看候选（默认仅预览，地址为 0x 十六进制），reset 清除。需要 Frida 与匹配 ABI 的 frida-server；首次调用可能需要 adb root。', {
      start: read('native.search.start', { ...target, type, value, writableOnly: boolean,
        maxBytes: integer(1, 536870912), maxResults: integer(1, 1000000), alignment: integer(1, 8), ...rangeBorders },
        ['type', 'value']),
      refine: read('native.search.refine', { ...target, operation: enumeration('equal', 'changed', 'unchanged', 'greater', 'less'), value },
        ['operation']),
      list: read('native.search.list', { ...target, limit: integer(1, 100) }),
      reset: read('native.search.reset', { ...target }),
    }],
    android_memory_rw: ['按地址读写进程内存。read 支持数值/hex/UTF-8；write 写入后回读并返回前后 hex。数值 64 位类型以十进制字符串返回。', {
      read: read('native.memory.read', { ...target, address, type: allType, length: integer(1, 4096) }, ['address', 'type']),
      write: page('native.memory.write', { ...target, address, type: allType, value, text: string(1024, 'utf8 写入文本。'),
        hex, length: integer(1, 4096) }, ['address', 'type']),
    }],
    android_pointer_chain: ['进程指针链。resolve 按 base+offsets 逐级解引用（offsets 最后一项到达目标地址，base 可为地址或“模块名+偏移”）；scan 在可写范围中反向搜索指向 target 的指针并给出可回放链。', {
      resolve: read('native.pointer.resolve', { ...target, base: string(256, '地址，或“模块名+偏移”。'),
        offsets: array(integer(-2147483648, 2147483647), 1, 16), valueType: type },
        ['base', 'offsets']),
      scan: read('native.pointer.scan', pointerScan, ['target']),
      list: read('native.pointer.list', { ...target }),
    }],
    android_memory_freeze: ['周期重写指定地址的数值。set 立即写入并每 50ms 重写；list 查看写入计数；clear 可指定 freezeId 或清空全部。', {
      set: page('native.freeze.set', { ...target, address, type, value }, ['address', 'type', 'value']),
      list: read('native.freeze.list', { ...target }),
      clear: page('native.freeze.clear', { ...target, freezeId: string(96, 'freezeId。') }),
    }],
    android_hook_intercept: ['Hook 调用拦截。attach 支持 java（className/method/overloads 参数类型列表）或 export（module/symbol）；list 查看调用计数与最近参数/返回；detach 恢复原实现。', {
      attach: page('native.hook.attach', { ...target, kind: enumeration('java', 'export'), className: string(255),
        method: string(128), overloads: array(string(256), 1, 8), module: string(128), symbol: string(256), maxEvents: integer(1, 100) },
        ['kind']),
      list: read('native.hook.list', { ...target, hookId: string(96) }),
      detach: page('native.hook.detach', { ...target, hookId: string(96) }, ['hookId']),
    }],
    android_code_inject: ['向目标进程注入 Frida JavaScript 脚本并读取 send() 消息。load 需要 script 与可选 name；list 默认返回最近 8 条消息；unload 卸载脚本。脚本清理或进程结束时停止。', {
      load: page('native.inject.load', { ...target, script: string(65536, 'Frida JavaScript 源码。'), name: string(80) }, ['script']),
      list: read('native.inject.list', { ...target, limit: integer(1, 32) }),
      unload: page('native.inject.unload', { ...target, scriptId: string(96) }, ['scriptId']),
    }],
    android_code_patch: ['进程代码补丁。apply 写入 hex 字节并保留原字节；revert 恢复原字节并回读；list 查看补丁；selftest 在目标进程内分配可执行页，写入返回 42 的代码，改为 77 再恢复为 42 并调用验证。', {
      apply: page('native.patch.apply', { ...target, address, hex }, ['address', 'hex']),
      revert: page('native.patch.revert', { ...target, patchId: string(96) }, ['patchId']),
      list: read('native.patch.list', { ...target }),
      selftest: page('native.patch.selftest', { ...target }),
    }],
  };
}

async function readableFile(filename) {
  try { await access(filename); return (await stat(filename)).isFile(); }
  catch { return false; }
}

function serverCandidates() {
  return [
    process.env.DSH_ANDROID_FRIDA_SERVER, process.env.DSH_FRIDA_SERVER,
    path.join(homedir(), '.dsh', 'ui-testing', 'android', 'frida-server'),
    path.join(HERE, 'frida-server'),
    path.resolve(HERE, '../../frida/frida-server'),
  ].filter(Boolean);
}

async function findServer() {
  for (const candidate of serverCandidates()) if (await readableFile(candidate)) return candidate;
  fail('ANDROID_NATIVE_FRIDA_SERVER_MISSING',
    '能力不支持：缺少 Frida server（frida-server-binary），native 7 项依赖 Frida。请用户下载匹配版本与 ABI 的 frida-server；Agent 不应代用户下载或安装，可在用户提供文件后配置到 ~/.dsh/ui-testing/android/frida-server 或设置 DSH_ANDROID_FRIDA_SERVER。见 docs/android/native.md。');
}

const READINESS_TTL_MS = 2000;
let readinessCache = null;
let readinessCheckedAt = 0;
let readinessInFlight = null;

function probeHostFrida() {
  return new Promise(resolve => {
    let settled = false;
    let stdout = '';
    let stderr = '';
    const child = spawn(PYTHON, ['-B', '-c', 'import frida; print(frida.__version__)'], {
      stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true,
    });
    const finish = value => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      try { child.kill(); } catch { /* already exited */ }
      resolve(value);
    };
    const timer = setTimeout(() => finish({ available: false, version: null, error: '探测超时' }), 5000);
    child.stdout.setEncoding('utf8');
    child.stderr.setEncoding('utf8');
    child.stdout.on('data', chunk => { stdout = (stdout + chunk).slice(-2000); });
    child.stderr.on('data', chunk => { stderr = (stderr + chunk).slice(-2000); });
    child.on('error', error => finish({ available: false, version: null, error: error.code || error.message }));
    child.on('close', code => {
      const version = stdout.trim().split(/\r?\n/).filter(Boolean).pop() || null;
      if (code === 0 && version) finish({ available: true, version, error: null });
      else finish({ available: false, version: null,
        error: stderr.trim().split(/\r?\n/).filter(Boolean).pop() || `Python exit ${code}` });
    });
  });
}

async function probeNativeDependencies() {
  const [hostFrida, server, agentAvailable] = await Promise.all([
    probeHostFrida(),
    (async () => {
      for (const candidate of serverCandidates()) if (await readableFile(candidate)) return candidate;
      return null;
    })(),
    readableFile(AGENT_PATH),
  ]);
  const missing = [];
  const reasons = [];
  const userActions = [];
  if (!hostFrida.available) {
    missing.push('host-python-frida');
    reasons.push(`Host Python 缺少 frida（${PYTHON}）${hostFrida.error ? `：${hostFrida.error}` : ''}`);
    userActions.push('由用户安装 Python frida（例如 python -m pip install --user frida==17.27.4）；Agent 不应代装');
  }
  if (!server) {
    missing.push('frida-server-binary');
    reasons.push('未找到匹配 ABI/版本的 frida-server 二进制');
    userActions.push('由用户下载匹配 ABI/版本的 frida-server；Agent 可在用户提供文件后用 setup-frida.py --configure 配置本地缓存');
  }
  if (!agentAvailable) {
    missing.push('native-agent-bundle');
    reasons.push('缺少设备端 native-agent.bundle.js（插件包不完整）');
  }
  const available = missing.length === 0;
  return {
    available, status: available ? 'ready' : 'unsupported', optional: true, checkedAt: Date.now(),
    python: PYTHON, hostFrida, server: { available: Boolean(server), path: server || null },
    agent: { available: agentAvailable, path: AGENT_PATH }, missing, userActions,
    reason: available ? null : `Frida 可选依赖未就绪：${reasons.join('；')}`,
    next: available
      ? 'native 7 项可用；首次调用会自动 adb root、推送 server、启动并附着。'
      : '请用户安装 Python frida 或提供匹配版本/ABI 的 frida-server；Agent 可在用户提供文件后配置，不得代用户安装或下载。',
  };
}

/** Async cached preflight used by Android discovery, capabilities and native calls. */
export async function refreshNativeReadiness({ force = false } = {}) {
  if (!force && readinessCache && Date.now() - readinessCheckedAt < READINESS_TTL_MS) return readinessCache;
  if (!force && readinessInFlight) return readinessInFlight;
  const probe = (async () => {
    const result = await probeNativeDependencies();
    readinessCache = result;
    readinessCheckedAt = Date.now();
    return result;
  })();
  readinessInFlight = probe;
  try { return await probe; }
  finally { if (readinessInFlight === probe) readinessInFlight = null; }
}

/** Sync snapshot for synchronous disclosure checks; refreshed before android_tools/capabilities. */
export function nativeReadinessSnapshot() {
  return readinessCache ?? {
    available: false, status: 'checking', optional: true, pending: true, missing: [], userActions: [],
    reason: 'Frida 可选依赖尚未检测完成（更新工具目录时自动探测）',
    next: '调用 android_tools status 或 android_capabilities 触发只读检查。',
  };
}

async function readUid(adb, serial) {
  const text = await adb.shell(serial, ['id', '-u'], { timeoutMs: 5000 });
  const uid = Number.parseInt(String(text).trim(), 10);
  if (!Number.isInteger(uid)) fail('ANDROID_NATIVE_ROOT_UNAVAILABLE', '无法读取 adbd 执行用户 UID。');
  return uid;
}

async function ensureRoot(adb, serial) {
  let uid = await readUid(adb, serial);
  if (uid === 0) { rooted.add(serial); return; }
  let output = '';
  try { output = String(await adb.run(['-s', serial, 'root'], { timeoutMs: 15000 })); }
  catch (error) { output = error.stderr || error.message || ''; }
  await delay(1200);
  try { await adb.run(['-s', serial, 'wait-for-device'], { timeoutMs: 20000 }); } catch { /* checked below */ }
  await delay(600);
  try { uid = await readUid(adb, serial); } catch { uid = null; }
  if (uid !== 0) {
    rooted.delete(serial);
    fail('ANDROID_NATIVE_ROOT_REQUIRED',
      '进程级工具需要 Frida 注入，但当前设备的 adbd 无法切到 root。请使用允许 adb root 的 userdebug/模拟器设备；其余 Android 工具不受影响。' +
      (output ? ` adb 输出：${output.trim().slice(0, 240)}` : ''));
  }
  rooted.add(serial);
  weRooted.add(serial);
}

async function ensureServer(adb, serial) {
  const running = await serverPid(adb, serial);
  if (running) return;
  const binary = await findServer();
  try {
    await adb.run(['-s', serial, 'push', binary, REMOTE_SERVER], { timeoutMs: 90000, maxBytes: 2 * 1024 * 1024 });
    await adb.shell(serial, ['chmod', '755', REMOTE_SERVER], { timeoutMs: 5000 });
    await adb.run(['-s', serial, 'shell', `nohup ${REMOTE_SERVER} >/dev/null 2>&1 &`], { timeoutMs: 8000 });
  } catch (error) {
    fail('ANDROID_NATIVE_SERVER_START_FAILED', `无法启动 frida-server：${error.stderr?.trim() || error.message}`);
  }
  await delay(1200);
  const pid = await serverPid(adb, serial);
  if (!pid) fail('ANDROID_NATIVE_SERVER_START_FAILED', 'frida-server 启动后未发现进程。请检查设备 ABI 与二进制是否匹配、/data/local/tmp 是否可执行。');
}

async function serverPid(adb, serial) {
  try {
    return String(await adb.shell(serial, ['pidof', REMOTE_NAME], { timeoutMs: 5000 })).trim();
  } catch (error) {
    // Android pidof exits non-zero when the process is absent. That is the
    // normal first-use state, not an ADB transport failure.
    if (error.code === 'ANDROID_ADB_FAILED') return '';
    throw error;
  }
}

class Bridge {
  constructor(child, serial, pid) {
    this.child = child;
    this.serial = serial;
    this.pid = pid;
    this.seq = 0;
    this.pending = new Map();
    this.stderr = '';
    this.buffer = '';
    this.alive = true;
    child.stdout.setEncoding('utf8');
    child.stdout.on('data', chunk => this._stdout(chunk));
    child.stderr.setEncoding('utf8');
    child.stderr.on('data', chunk => { this.stderr = (this.stderr + chunk).slice(-8192); });
    child.on('error', error => this._closed(new AndroidError('ANDROID_NATIVE_HOST_MISSING',
      `无法启动 Frida 宿主桥（${PYTHON}）：${error.message}`, 503)));
    child.on('close', code => this._closed(new AndroidError('ANDROID_NATIVE_BRIDGE',
      `Frida 宿主桥已退出（code=${code}）。${this.stderr.trim().slice(-400)}`, 503)));
  }

  _stdout(chunk) {
    this.buffer += chunk;
    let newline;
    while ((newline = this.buffer.indexOf('\n')) >= 0) {
      const line = this.buffer.slice(0, newline).trim();
      this.buffer = this.buffer.slice(newline + 1);
      if (!line) continue;
      let message;
      try { message = JSON.parse(line); } catch { this.stderr = (this.stderr + `\ninvalid bridge output: ${line.slice(0, 200)}`).slice(-8192); continue; }
      const pending = this.pending.get(message.id);
      if (!pending) continue;
      this.pending.delete(message.id);
      clearTimeout(pending.timer);
      if (message.ok) pending.resolve(message.data);
      else pending.reject(new AndroidError(message.error?.code || 'ANDROID_NATIVE_ERROR',
        message.error?.message || 'Frida 宿主桥返回错误。', 409));
    }
  }

  _closed(error) {
    if (!this.alive) return;
    this.alive = false;
    for (const pending of this.pending.values()) {
      clearTimeout(pending.timer);
      pending.reject(error);
    }
    this.pending.clear();
  }

  request(op, payload = {}, timeoutMs = 110000) {
    if (!this.alive) return Promise.reject(new AndroidError('ANDROID_NATIVE_BRIDGE', 'Frida 宿主桥未运行。', 503));
    const id = ++this.seq;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new AndroidError('ANDROID_NATIVE_TIMEOUT', `Frida 操作超时（${Math.round(timeoutMs / 1000)}s）。`, 408));
      }, timeoutMs);
      this.pending.set(id, { resolve, reject, timer });
      try { this.child.stdin.write(JSON.stringify({ id, op, ...payload }) + '\n'); }
      catch (error) {
        clearTimeout(timer); this.pending.delete(id);
        reject(new AndroidError('ANDROID_NATIVE_BRIDGE', `无法写入 Frida 宿主桥：${error.message}`, 503));
      }
    });
  }

  async close() {
    if (this.alive) {
      try { await this.request('shutdown', {}, 3000); } catch { /* best effort */ }
      try { this.child.stdin.end(); } catch { }
      try { this.child.kill(); } catch { }
    }
    this._closed(new AndroidError('ANDROID_NATIVE_BRIDGE', 'Frida 宿主桥已关闭。', 503));
  }
}

async function ensureSession(env) {
  const tab = env.tab;
  const adb = env.adb;
  if (!tab?.device?.serial) fail('TARGET_NOT_BOUND', '请先连接 Android 设备', 409);
  const serial = tab.device.serial;
  const status = await env.execute('status', {}, env.signal);
  if (!status?.package || !Number.isSafeInteger(status.pid) || status.pid <= 0) {
    fail('ANDROID_FOREGROUND_PID_UNAVAILABLE', '进程级工具需要可验证的前台应用与 PID。');
  }
  let session = sessions.get(tab);
  if (session && (session.pid !== status.pid || session.package !== status.package || !session.bridge.alive)) {
    activeSessions.delete(session);
    await session.bridge.close();
    sessions.delete(tab);
    session = null;
  }
  if (session) return session;
  await ensureRoot(adb, serial);
  await env.refresh();
  await ensureServer(adb, serial);
  const child = spawn(PYTHON, ['-B', '-u', HOST_PATH], {
    stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true,
    env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1', PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8' },
  });
  const bridge = new Bridge(child, serial, status.pid);
  try {
    const info = await bridge.request('init', { deviceId: serial, pid: status.pid, agent: AGENT_PATH, timeout: 20 }, 30000);
    session = { tab, bridge, adb, serial, pid: status.pid, package: status.package, info };
  } catch (error) {
    await bridge.close();
    if (/No module named ['"]?frida/iu.test(error.message || '')) {
      fail('ANDROID_NATIVE_FRIDA_MISSING',
        `能力不支持：Host Python（${PYTHON}）未安装 frida 包，native 7 项依赖 Frida。请用户安装匹配版本的 Python frida（Agent 不应代装）；用户提供环境后再重试。见 docs/android/native.md。`);
    }
    throw error;
  }
  sessions.set(tab, session);
  activeSessions.add(session);
  return session;
}

function failNativeReadiness(readiness) {
  if (readiness?.hostFrida && !readiness.hostFrida.available) {
    fail('ANDROID_NATIVE_FRIDA_MISSING',
      `能力不支持：Host Python（${PYTHON}）未安装 frida 包，native 7 项依赖 Frida。请用户安装匹配版本的 Python frida（Agent 不应代装）；用户提供环境后再重试。见 docs/android/native.md。`);
  }
  if (readiness?.server && !readiness.server.available) {
    fail('ANDROID_NATIVE_FRIDA_SERVER_MISSING',
      '能力不支持：缺少 Frida server（frida-server-binary），native 7 项依赖 Frida。请用户下载匹配版本与 ABI 的 frida-server；Agent 不应代用户下载或安装，可在用户提供文件后配置到 ~/.dsh/ui-testing/android/frida-server 或设置 DSH_ANDROID_FRIDA_SERVER。见 docs/android/native.md。');
  }
  fail('ANDROID_NATIVE_AGENT_MISSING', '能力不支持：插件缺少设备端 native-agent.bundle.js，native 7 项无法运行。请修复插件包后重试。');
}

export async function run(action, args, env) {
  const method = action.slice('native.'.length);
  if (!method) fail('ANDROID_INVALID_ARGUMENT', '未知的进程级操作。');
  const readiness = await refreshNativeReadiness();
  if (!readiness.available) failNativeReadiness(readiness);
  const payload = { ...args };
  delete payload.tabId;
  delete payload.generation;
  delete payload.leaseId;
  const session = await ensureSession(env);
  let result;
  try {
    result = await session.bridge.request('invoke', { method, args: payload });
  } catch (error) {
    if (error.code === 'ANDROID_NATIVE_BRIDGE' || error.code === 'ANDROID_NATIVE_TIMEOUT') {
      activeSessions.delete(session);
      sessions.delete(env.tab);
      await session.bridge.close();
    }
    throw error;
  }
  return { ...result, process: { pid: session.pid, package: session.package, arch: session.info.arch,
    frida: session.info.frida } };
}

export async function cleanup({ tab }) {
  const session = sessions.get(tab);
  if (!session) return;
  sessions.delete(tab);
  activeSessions.delete(session);
  await session.bridge.close();
  if (!weRooted.has(session.serial)) return;
  const others = [...activeSessions].some(item => item.serial === session.serial);
  if (others) return;
  try { await session.adb.run(['-s', session.serial, 'shell', 'pkill frida-server-dsh'], { timeoutMs: 5000 }); }
  catch { /* server may already be gone */ }
  try { await session.adb.run(['-s', session.serial, 'unroot'], { timeoutMs: 15000 }); }
  catch { /* reported by a later state refresh if still rooted */ }
  rooted.delete(session.serial);
  weRooted.delete(session.serial);
}
