import { randomUUID, createHash } from 'node:crypto';
import { AndroidError } from './adb.js';
import { packagePattern } from './operation-evidence.js';
import { frameEvidence, processEvidence, exitEvidence, systemEvents, windowEvidence, logEvidence } from './diagnostic-evidence.js';

export function tools({ read, host, page, target, writable, packageName, integer, number, string, enumeration }) {
  const app = { ...target, packageName };
  const limit = integer(1, 100);
  const query = { ...target, limit, fromMs: integer(0, Number.MAX_SAFE_INTEGER, 'Host 观测时间 Unix 毫秒。'), toMs: integer(0, Number.MAX_SAFE_INTEGER), afterSeq: integer(0, Number.MAX_SAFE_INTEGER) };
  const start = { ...app, durationMs: integer(1000, 120000), intervalMs: integer(500, 10000) };
  const session = name => ({ start: host(`diag.${name}.start`, start), status: read(`diag.${name}.status`, target),
    stop: host(`diag.${name}.stop`, target), reset: host(`diag.${name}.reset`, target) });
  return {
    android_app_info: ['读取指定包或前台应用版本、SDK、安装更新时间与 PID。', read('diag.app', app)],
    android_process: ['读取指定包或前台应用主进程和子进程的 PID、RSS、CPU 与内存摘要。', read('diag.process', app)],
    android_activity: ['读取当前 Activity、最近任务栈与已采样的历史变更。', read('diag.activity', { ...target, limit })],
    android_window: ['读取窗口焦点、系统栏、输入法和历史窗口采样。', read('diag.window', { ...target, limit })],
    android_environment: ['读取设备型号、系统版本、语言、时区、电池和默认网络概况。', read('diag.environment', target)],
    android_crash: ['读取应用进程退出、ANR、崩溃和重启证据。闪退后请指定原应用包名。', read('diag.crash', app)],
    android_performance: ['读取当前应用 CPU、内存、系统启动耗时记录及真实帧统计摘要。', read('diag.performance', app)],
    android_frame_stats: ['解析 gfxinfo 原生渲染帧，默认慢帧阈值 16.67ms。无有效样本不能排除卡顿。', read('diag.frames', { ...app, limit, slowMs: number(1, 700) })],
    android_logcat_session: ['持续轮询指定应用主进程日志，按 Host 观测时间、标签、设备时间与级别筛选。默认 30 秒。', {
      ...session('log'), query: read('diag.log.query', { ...query, tag: string(128), level: enumeration('V','D','I','W','E','F','A'), deviceFromMs: integer(0, Number.MAX_SAFE_INTEGER) }) }],
    android_trace_session: ['持续采集指定应用系统事件和性能采样。perfetto 另行同步录制设备级系统 Trace，可能包含其他应用元数据，须经授权。', {
      ...session('trace'), perfetto: page('diag.trace.perfetto', { ...writable, seconds: integer(1, 8) }),
      chunk: read('diag.trace.chunk', { ...target, traceId: string(64), offset: integer(0, 4194304) }, ['traceId']) }],
    android_trace_query: ['按 Host 时间、事件类别与序号查询当前 Agent 的系统事件、性能和窗口观测。', read('diag.trace.query', { ...query, kind: string(128) })],
  };
}

const stores = new WeakMap();
const fail = (code, message) => { throw new AndroidError(code, message, 409); };
function stateFor(tab, context) {
  let owners = stores.get(tab);
  if (!owners) stores.set(tab, owners = new Map());
  const key = JSON.stringify([tab.generation, context.actor, context.actorSessionId ?? context.sessionId]);
  if (!owners.has(key)) {
    if (owners.size >= 8) {
      const idle = [...owners].find(([, s]) => !s.log?.running && !s.trace?.running);
      if (!idle) fail('ANDROID_BUSY', '诊断会话已满');
      owners.delete(idle[0]);
    }
    owners.set(key, { log: { rows: [], seq: 0 }, trace: { rows: [], seq: 0 } });
  }
  return owners.get(key);
}

function stop(session) {
  if (!session.running) return;
  session.running = false;
  clearTimeout(session.timer);
  clearTimeout(session.deadline);
  session.controller.abort();
  session.stoppedAt = Date.now();
}

export function cleanup({ tab }) {
  for (const state of stores.get(tab)?.values() ?? []) {
    stop(state.log);
    stop(state.trace);
  }
  stores.delete(tab);
}

function status(session) {
  const { id, packageName, running, startedAt, stoppedAt, intervalMs, samples, errors, lastError, truncatedPolls, rows, seq } = session;
  return { id: id ?? null, packageName, running: !!running, startedAt, stoppedAt, intervalMs, samples, errors, lastError,
    truncatedPolls, retained: rows.length, evicted: seq - rows.length, completeHistory: false };
}

function queryRows(session, args) {
  if (args.fromMs > args.toMs) fail('INVALID_ARGUMENT', '起始时间不得晚于结束时间');
  const rows = session.rows.filter(row => !(row.at < args.fromMs || row.at > args.toMs || row.seq <= args.afterSeq ||
    (args.tag && row.data.tag !== args.tag) || (args.kind && row.kind !== args.kind) ||
    (args.deviceFromMs !== undefined && !(row.data.deviceAt >= args.deviceFromMs)) ||
    (args.level && 'VDIWEFA'.indexOf(row.data.level) < 'VDIWEFA'.indexOf(args.level))));
  const limit = args.limit ?? 25;
  return { ...status(session), matched: rows.length, rows: args.afterSeq == null ? rows.slice(-limit) : rows.slice(0, limit) };
}

function record(session, kind, data, emit) {
  const row = { seq: ++session.seq, at: Date.now(), kind, data };
  session.rows.push(row);
  if (session.rows.length > 300) session.rows.shift();
  // Keep log bodies and device identifiers out of the shared timeline.
  if (kind === 'logcat') emit(kind, { pid: data.pid, level: data.level, tag: data.tag, deviceAt: data.deviceAt });
  else emit(kind, data);
}

function reader(shell, signal) {
  const unavailable = [];
  async function get(tokens) {
    signal?.throwIfAborted();
    try {
      const text = await shell(tokens, { signal, timeoutMs: 5000, maxBytes: 4 * 1024 * 1024 });
      signal?.throwIfAborted();
      if (/^\s*(?:Permission Denial|SecurityException|Can't find service|Unknown command|Error:)/im.test(text)) throw new AndroidError('ANDROID_DIAGNOSTIC_REJECTED', '系统拒绝了诊断请求');
      return text;
    } catch (error) {
      signal?.throwIfAborted();
      unavailable.push({ source: tokens.slice(0, 3).join(' '), code: error.code ?? 'ANDROID_DIAGNOSTIC_UNAVAILABLE' });
      return '';
    }
  }
  return { get, unavailable };
}

async function windows(get) {
  return windowEvidence(...await Promise.all([get(['dumpsys', 'activity', 'activities']), get(['dumpsys', 'window', 'windows']), get(['dumpsys', 'input_method'])]));
}

async function environment(get) {
  const [model, os, sdk, locale, fallback, timezone, battery, connection] = await Promise.all([
    ...['ro.product.model', 'ro.build.version.release', 'ro.build.version.sdk', 'persist.sys.locale', 'ro.product.locale', 'persist.sys.timezone'].map(prop => get(['getprop', prop]).then(s => s.trim() || null)),
    get(['dumpsys', 'battery']), get(['dumpsys', 'connectivity'])]);
  const network = /Active default network:\s*(\d+|none)/i.exec(connection)?.[1];
  const active = network && connection.split('\n').find(s => s.includes(`network{${network}}`) || s.includes(`- ${network}]`));
  return { model, os, sdk, locale: locale ?? fallback, timezone,
    battery: Object.fromEntries([...battery.matchAll(/^\s*(level|scale|temperature|status|health):\s*(-?\d+)/gm)].map(m => [m[1], +m[2]])),
    defaultNetwork: network ?? null, transports: active?.match(/\b(WIFI|CELLULAR|ETHERNET|VPN|BLUETOOTH)\b/g) ?? null };
}

async function processes(get, pkg) {
  const parts = await Promise.all([get(['ps', '-A', '-o', 'PID,PPID,RSS,NAME']), get(['dumpsys', 'cpuinfo']), get(['dumpsys', 'meminfo', pkg])]);
  return processEvidence(...parts, pkg);
}

async function events(get, pkg, session) {
  const report = await get(['logcat', '-b', 'events', '-v', 'epoch', '-t', '512']);
  if (session && report.split('\n').length >= 512) session.truncatedPolls++;
  return systemEvents(report, pkg);
}

async function frames(get, pkg, args = {}) {
  const stats = frameEvidence(await get(['dumpsys', 'gfxinfo', pkg, 'framestats']), args.slowMs);
  return { ...stats, frames: stats.frames.slice(-(args.limit ?? 40)), available: stats.count > 0, completeHistory: false };
}

async function mainPid(get, pkg) {
  const raw = (await get(['pidof', pkg])).trim();
  return /^[1-9]\d*$/.test(raw) ? Number(raw) : null;
}

async function sample(session, type, shell, emit, signal) {
  const { packageName: pkg } = session;
  const { get, unavailable } = reader(shell, signal);
  let entries;
  if (type === 'log') {
    const pid = await mainPid(get, pkg);
    entries = pid ? logEvidence(await get(['logcat', '-v', 'epoch', '-b', 'main', '-b', 'system', '-b', 'crash', '-t', '200', `--pid=${pid}`]), pid) : [];
    if (pid && pid !== await mainPid(get, pkg)) fail('ANDROID_PROCESS_CHANGED', '采样期间进程已变化');
    if (entries.length >= 200) session.truncatedPolls++;
    if (session.pid !== pid) record(session, 'process', { previousPid: session.pid ?? null, pid, packageName: pkg }, emit);
    session.pid = pid;
  } else {
    const [foreground, process, stats, system] = await Promise.all([windows(get), processes(get, pkg), frames(get, pkg), events(get, pkg, session)]);
    signal.throwIfAborted();
    const { frames: ignored, ...summary } = stats;
    record(session, 'performance', { packageName: pkg, ...process, frameStats: summary }, emit);
    const { history, ...current } = foreground;
    record(session, 'window', current, emit);
    entries = system;
  }
  // Ring reads overlap. Preserve simultaneous identical entries within a poll.
  const seen = new Map();
  for (const data of entries) {
    const key = JSON.stringify(data);
    const count = (seen.get(key) ?? 0) + 1;
    seen.set(key, count);
    if (count > (session.seen.get(key) ?? 0)) record(session, type === 'log' ? 'logcat' : data.kind, data, emit);
  }
  if (entries.length) session.seen = seen;
  session.samples++;
  if (unavailable.length) { session.errors++; session.lastError = unavailable; }
}

async function start(state, type, pkg, args, { tab, shell, emit, signal, context }) {
  if (state[type].running) fail('ANDROID_BUSY', '诊断采样已启动，请先停止');
  const { durationMs = 30000, intervalMs = 2000 } = args;
  if (!Number.isInteger(durationMs) || durationMs < 1000 || durationMs > 120000 || !Number.isInteger(intervalMs) || intervalMs < 500 || intervalMs > 10000) fail('INVALID_ARGUMENT', '诊断采样的时长或间隔超出范围');
  if (!tab.device?.transportId) fail('ANDROID_TRANSPORT_REQUIRED', '后台采样需要已验证的 ADB 传输 ID');
  const generation = tab.generation;
  const controller = new AbortController();
  const session = state[type] = { id: randomUUID(), packageName: pkg, running: true, controller, startedAt: Date.now(), intervalMs,
    rows: [], samples: 0, seq: 0, errors: 0, truncatedPolls: 0, seen: new Map() };
  session.deadline = setTimeout(() => stop(session), durationMs);
  session.deadline.unref();
  async function poll(first = false) {
    if (!session.running || generation !== tab.generation) return stop(session);
    try { context.assertScope?.(); } catch { return stop(session); }
    try {
      await sample(session, type, shell, emit, first && signal ? AbortSignal.any([controller.signal, signal]) : controller.signal);
    } catch (error) {
      if (first && signal?.aborted) { stop(session); throw error; }
      if (!session.running) return;
      session.errors++;
      session.lastError = [{ code: error.code ?? 'ANDROID_DIAGNOSTIC_UNAVAILABLE' }];
    }
    if (session.running) {
      session.timer = setTimeout(poll, intervalMs);
      session.timer.unref();
    }
  }
  await poll(true);
  return status(session);
}

async function perfetto(state, seconds, { shell, signal, emit }) {
  if (!Number.isInteger(seconds) || seconds < 1 || seconds > 8) fail('INVALID_ARGUMENT', 'Perfetto 录制范围为 1–8 秒');
  const traceId = randomUUID();
  const path = `/data/misc/perfetto-traces/dsh-${traceId}.pftrace`;
  const startedAt = Date.now();
  let data;
  try {
    await shell(['perfetto', '-o', path, '-t', `${seconds}s`, '-b', '1024kb', 'gfx', 'view', 'wm', 'am', 'sched'], { signal, timeoutMs: seconds * 1000 + 10000 });
    const body = (await shell(['base64', path], { signal, maxBytes: 6 * 1024 * 1024 })).replace(/\s/g, '');
    data = Buffer.from(body, 'base64');
    if (!data.length || data.length > 4194304 || data.toString('base64') !== body || data[0] !== 10) fail('ANDROID_TRACE_INVALID', '未读取到有效的 Perfetto Trace');
  } finally {
    await shell(['rm', '-f', path], { signal: AbortSignal.timeout(3000) });
  }
  const summary = { traceId, source: 'perfetto', deviceWide: true, startedAt, endedAt: Date.now(), bytes: data.length,
    sha256: createHash('sha256').update(data).digest('hex') };
  state.artifact = { traceId, data };
  record(state.trace, 'perfetto', summary, emit);
  return summary;
}

export async function run(action, args, env) {
  const { tab, context, signal, shell, emit } = env;
  const state = stateFor(tab, context);
  const { get, unavailable } = reader(shell, signal);
  const [prefix, type, operation] = action.split('.');
  if (prefix !== 'diag') fail('INVALID_ARGUMENT', '未知的诊断工具');
  if (type === 'log' || type === 'trace') {
    const session = state[type];
    if (operation === 'status') return status(session);
    if (operation === 'query') return queryRows(session, args);
    if (operation === 'stop') { stop(session); return status(session); }
    if (operation === 'reset') {
      stop(session);
      if (type === 'trace') delete state.artifact;
      return status(state[type] = { rows: [], seq: 0 });
    }
    if (type === 'trace' && operation === 'perfetto') return perfetto(state, args.seconds ?? 2, env);
    if (type === 'trace' && operation === 'chunk') {
      const { offset = 0 } = args;
      if (!state.artifact || state.artifact.traceId !== args.traceId) fail('ANDROID_TRACE_UNAVAILABLE', '当前设备代次与 Agent 下没有该 Trace');
      const { data } = state.artifact;
      if (!Number.isInteger(offset) || offset < 0 || offset >= data.length) fail('INVALID_ARGUMENT', 'Trace 偏移越界');
      const part = data.subarray(offset, offset + 12288);
      return { offset, bytes: data.length, nextOffset: offset + part.length < data.length ? offset + part.length : null, base64: part.toString('base64') };
    }
  }
  if (type === 'environment') return { ...await environment(get), unavailable };
  if (type === 'activity' || type === 'window') {
    const current = await windows(get);
    const observations = queryRows(state.trace, { kind: 'window', limit: args.limit ?? 10 }).rows;
    record(state.trace, 'window', current, emit);
    return { current, observations, unavailable };
  }
  const pkg = args.packageName ?? (await windows(get)).package;
  if (!pkg || typeof pkg !== 'string' || pkg.length > 255 || !packagePattern.test(pkg)) fail('ANDROID_PACKAGE_UNAVAILABLE', '请明确指定目标应用包名');
  if ((type === 'trace' || type === 'log') && operation === 'start') return start(state, type, pkg, args, env);
  const result = { packageName: pkg, unavailable };
  if (type === 'app') {
    const report = await get(['dumpsys', 'package', pkg]);
    const section = report.split(/(?=^\s*Package \[)/m).find(s => s.trimStart().startsWith(`Package [${pkg}]`));
    return { ...result, found: !!section, pid: await mainPid(get, pkg), versionName: section?.match(/versionName=(\S+)/)?.[1] ?? null,
      versionCode: section?.match(/versionCode=(\d+)/)?.[1] ?? null, targetSdk: section?.match(/targetSdk=(\d+)/)?.[1] ?? null,
      updated: section?.match(/lastUpdateTime=([\d-]+ [\d:]+)/)?.[1] ?? null };
  }
  if (type === 'crash') {
    const exits = exitEvidence(await get(['dumpsys', 'activity', 'exit-info', pkg]), pkg);
    const recentEvents = (await events(get, pkg)).filter(e => /proc_|anr|crash/.test(e.kind)).slice(-50);
    record(state.trace, 'exit-history', { packageName: pkg, exits: exits.length, recentEvents: recentEvents.length }, emit);
    return { ...result, exits, recentEvents, completeHistory: false };
  }
  if (type === 'frames') return { ...result, ...await frames(get, pkg, args) };
  if (type === 'process' || type === 'performance') {
    const report = await processes(get, pkg);
    if (type === 'performance') {
      const { frames: ignored, ...summary } = await frames(get, pkg);
      report.frameStats = summary;
      report.launches = (await events(get, pkg)).filter(e => e.launchMs != null).slice(-10);
    }
    record(state.trace, type, { packageName: pkg, ...report }, emit);
    return { ...result, ...report };
  }
  fail('INVALID_ARGUMENT', '未知的诊断操作');
}
