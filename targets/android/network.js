import { randomUUID } from 'node:crypto';
import { AndroidError } from './adb.js';
import { sdkCall } from './app-sdk.js';

const methods = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'HEAD'];
const maxEvents = 256;
const maxSubscribers = 32;
const maxTimestamp = 8640000000000000;
const source = 'app-debug';
const sessions = new WeakMap();

export function tools({ read, host, page, integer, string, enumeration, target, writable, packageName }) {
  const seq = integer(1, Number.MAX_SAFE_INTEGER, '请求序号，来自当前采集会话。');
  const afterSeq = integer(0, Number.MAX_SAFE_INTEGER);
  const limit = integer(1, 100);
  const time = integer(0, maxTimestamp, 'Host 时间戳（毫秒）。');
  const traceId = { ...string(32, 'W3C Trace ID，32 位十六进制。', 32), pattern: '^[0-9a-fA-F]{32}$' };
  const sessionId = string(64, '由 android_network_session start 或 status 返回。');
  const session = { ...target, sessionId };
  const write = { ...writable, sessionId };
  const required = ['sessionId'];
  const rule = { ...write, route: string(512, '已登记的绝对 HTTP(S) 路由模板，不含查询串。'),
    method: enumeration(...methods), ttlMs: integer(1000, 60000) };
  return {
    android_network_session: ['启动、查询、停止或清除前台测试应用的请求级采集。需要应用调试桥。停止时恢复网络模拟。', {
      start: page('http.start', { ...writable, package: packageName }, ['package']),
      status: read('http.status', target), stop: page('http.stop', write, required), reset: page('http.reset', write, required),
    }],
    android_network_events: ['筛选请求并汇总重复路由、失败和耗时。按序号分页，时间条件为 Host 毫秒。', read('http.events', {
      ...session, method: enumeration(...methods), status: integer(100, 599), search: string(128), traceId,
      fromMs: time, toMs: time, afterSeq, limit,
    }, required)],
    android_network_detail: ['查看一次请求的脱敏 URL、头、JSON 摘要、来源、耗时与结果。',
      read('http.detail', { ...session, seq }, [...required, 'seq'])],
    android_network_trace: ['以一次请求为中心关联输入、日志、画面等时间线，区分 Trace ID 与时间邻近。',
      read('http.trace', { ...session, seq, windowMs: integer(0, 60000) }, [...required, 'seq'])],
    android_network_control: ['对自建应用已登记的单个方法和路由设置短时延迟、离线或合成响应。默认 30 秒，restore 恢复。', {
      delay: page('http.delay', { ...rule, delayMs: integer(1, 10000) }, [...required, 'route', 'method', 'delayMs']),
      offline: page('http.offline', rule, [...required, 'route', 'method']),
      mock: page('http.mock', { ...rule, status: integer(200, 599) }, [...required, 'route', 'method', 'status']),
      restore: page('http.restore', write, required),
    }],
    android_network_evidence: ['分页导出脱敏 JSONL 或 HAR 1.2 文本，返回覆盖范围与丢失计数。',
      read('http.evidence', { ...session, format: enumeration('jsonl', 'har'), afterSeq, limit: integer(1, 20) }, [...required, 'format'])],
    android_network_subscribe: ['当前 Agent 独立订阅请求。open 从 afterSeq 后开始，poll 推进自己的游标，close 取消。', {
      open: host('http.open', { ...session, afterSeq }, required), poll: host('http.poll', { ...session, limit }, required),
      close: host('http.close', session, required),
    }],
  };
}

function fail(code, message) { throw new AndroidError(code, message, 409); }
function valid(value) { if (!value) fail('ANDROID_NETWORK_INVALID', '调试桥返回的请求数据或会话身份无效。'); }
const integerIn = (value, min, max) => Number.isSafeInteger(value) && value >= min && value <= max;

// Only route templates declared in the debug build may cross the device boundary.
// Drop query, fragment, userinfo and non-template path segments even on malformed adapters.
function routeOf(value) {
  if (typeof value !== 'string' || value.length > 512) return null;
  let url;
  try { url = new URL(value); } catch { return null; }
  if (!['http:', 'https:'].includes(url.protocol) || !url.hostname || url.hostname.length > 128) return null;
  const path = url.pathname.split('/').map(part => /^[a-zA-Z:_][a-zA-Z0-9_.:-]{0,39}$/.test(part) || !part ? part : ':redacted');
  return `${url.origin}${path.join('/')}`;
}

// Never pass through arbitrary headers, field names, strings, arrays, or nested values.
function sanitize(part) {
  const headers = {};
  const body = {};
  for (const key of ['content-type', 'accept']) {
    const raw = part?.headers?.[key];
    const mime = typeof raw === 'string' ? raw.split(';')[0].trim().toLowerCase() : null;
    if (['application/json', 'text/plain', 'text/html', 'application/x-www-form-urlencoded', 'application/octet-stream'].includes(mime)) headers[key] = mime;
  }
  const length = part?.headers?.['content-length'];
  if (integerIn(length, 0, Number.MAX_SAFE_INTEGER)) headers['content-length'] = String(length);
  for (const key of ['count', 'total', 'status', 'code', 'ok', 'success']) {
    const value = part?.body?.[key];
    if (typeof value === 'boolean' || integerIn(value, -1000000, 1000000)) body[key] = value;
  }
  return { headers, body, bodyCoverage: Object.keys(body).length ? 'json-allowlist' : 'unavailable' };
}

function normalize(raw, offset, uncertaintyMs) {
  const url = routeOf(raw?.url);
  valid(url && methods.includes(raw.method) && integerIn(raw.at, 1, maxTimestamp)
    && integerIn(raw.durationMs, 0, 86400000) && integerIn(raw.at + offset, 1, maxTimestamp)
    && (integerIn(raw.status, 100, 599) || raw.status === null));
  const error = ['timeout', 'offline', 'cancelled', 'transport'].includes(raw.error) ? raw.error : null;
  const traceId = typeof raw.traceId === 'string' && /^(?!0{32}$)[0-9a-f]{32}$/i.test(raw.traceId) ? raw.traceId.toLowerCase() : null;
  const mode = ['normal', 'delay', 'offline', 'mock'].includes(raw.mode) ? raw.mode : 'unknown';
  return { seq: raw.seq, source, at: raw.at + offset, deviceAt: raw.at, uncertaintyMs, traceId,
    durationMs: raw.durationMs, method: raw.method, url, status: raw.status, mode, error,
    request: sanitize(raw.request), response: sanitize(raw.response) };
}

function summary({ request, response, ...rest }) { return rest; }
function report(s) {
  if (!s) return { active: false, coverage: 'not-started', fallback: 'android_network' };
  return { sessionId: s.id, source, package: s.package, pid: s.pid, active: s.active, coverage: 'instrumented-completed-requests',
    control: s.mode, retained: s.rows.length, lastSeq: s.last, dropped: s.last - s.rows.length, capacity: maxEvents,
    unavailable: s.unavailable ?? null, redaction: 'route-template,header-and-json-allowlists',
    ...(s.unavailable ? { fallback: 'android_network' } : {}) };
}

async function call(s, shell, action, args = {}) {
  const data = await sdkCall(shell, s.package, `network.${action}`, { sessionId: s.id, ...args }, s.instanceId);
  valid(data.sessionId === s.id && data.pid === s.pid && data.instanceId === s.instanceId && data.packageName === s.package);
  valid(['normal', 'offline', 'delay', 'mock'].includes(data.mode));
  return data;
}

async function foreground(env, packageName, pid) {
  const state = await env.execute('status', {}, env.signal);
  if (state.permission || state.package !== packageName || !state.pid || (pid != null && pid !== state.pid)) {
    fail('ANDROID_NETWORK_TARGET_CHANGED', '请确认原测试应用和进程仍在前台。');
  }
  return state;
}

async function collect(s, env, stop = false) {
  // A single snapshot fits in the SDK's 256 KiB response budget (128 compact records).
  const before = Date.now();
  const data = await call(s, env.shell, stop ? 'stop' : 'read', { afterSeq: s.last });
  const after = Date.now();
  valid(integerIn(data.now, 1, maxTimestamp) && Array.isArray(data.events) && data.events.length <= 128
    && integerIn(data.lastSeq, s.last, Number.MAX_SAFE_INTEGER) && typeof data.active === 'boolean'
    && (!stop || (!data.active && data.mode === 'normal')));
  const start = data.lastSeq - data.events.length;
  valid(start >= s.last);
  const rows = data.events.map((row, index) => {
    valid(row?.seq === start + index + 1);
    return normalize(row, Math.round((before + after) / 2) - data.now, Math.ceil((after - before) / 2));
  });
  s.rows.push(...rows);
  if (s.rows.length > maxEvents) s.rows.splice(0, s.rows.length - maxEvents);
  Object.assign(s, { last: data.lastSeq, active: data.active, mode: data.mode, unavailable: null });
  for (const row of rows) env.emit('network', { ...summary(row), sessionId: s.id });
}

function aggregate(rows) {
  const groups = new Map();
  for (const row of rows) {
    const key = `${row.method} ${row.url}`;
    const item = groups.get(key) ?? { method: row.method, url: row.url, count: 0, failures: 0, maxMs: 0, totalMs: 0 };
    item.count++;
    item.totalMs += row.durationMs;
    item.maxMs = Math.max(item.maxMs, row.durationMs);
    if (row.status == null || row.status >= 400 || row.error) item.failures++;
    groups.set(key, item);
  }
  return [...groups.values()].sort((a, b) => b.count - a.count);
}

const harHeaders = part => Object.entries(part.headers).map(([name, value]) => ({ name, value }));
function har(rows) {
  const entries = rows.map(row => {
    const { request, response } = row;
    const req = { method: row.method, url: row.url, httpVersion: '', headers: harHeaders(request), cookies: [],
      queryString: [], headersSize: -1, bodySize: -1 };
    if (request.bodyCoverage === 'json-allowlist') req.postData = { mimeType: 'application/json', text: JSON.stringify(request.body) };
    const text = response.bodyCoverage === 'json-allowlist' ? JSON.stringify(response.body) : '';
    return { startedDateTime: new Date(row.at).toISOString(), time: row.durationMs, request: req,
      response: { status: row.status ?? 0, statusText: '', httpVersion: '', headers: harHeaders(response), cookies: [],
        content: { size: Buffer.byteLength(text), mimeType: text ? 'application/json' : '', text }, redirectURL: '', headersSize: -1, bodySize: -1 },
      cache: {}, timings: { send: 0, wait: row.durationMs, receive: 0 }, _timingCoverage: 'total-only', _android: summary(row) };
  });
  return JSON.stringify({ log: { version: '1.2', creator: { name: 'DSH Android', version: '1' }, entries } });
}

function trace(row, timeline, windowMs) {
  const entries = [];
  for (const event of timeline) {
    const at = event.kind === 'network' ? event.data?.at : event.at;
    const linked = row.traceId && row.traceId === event.data?.traceId;
    if (!linked && (at < row.at - windowMs || at > row.at + row.durationMs + windowMs)) continue;
    // Link back by seq, never mirror unredacted log lines or input values into HTTP evidence.
    entries.push({ at, kind: event.kind, seq: event.seq, basis: linked ? 'trace-id' : 'time-proximity' });
  }
  return { entries: entries.sort((a, b) => a.at - b.at).slice(0, 100), truncated: entries.length > 100 };
}

export async function run(action, args, env) {
  const { tab, context, shell } = env;
  const owner = context.actorSessionId ?? context.sessionId;
  const s = sessions.get(tab);
  if (action === 'http.status' && !s?.active) return report(s);
  if (action === 'http.start') {
    if (s) fail('ANDROID_NETWORK_BUSY', '请先由原 Agent 停止并重置现有采集会话。');
    const state = await foreground(env, args.package);
    let caps;
    try { caps = await sdkCall(shell, args.package, 'capabilities', {}); }
    catch (error) {
      env.signal?.throwIfAborted();
      if (['ABORTED', 'GENERATION_MISMATCH', 'FORBIDDEN'].includes(error.code)) throw error;
    }
    if (!caps || !Array.isArray(caps.groups) || !caps.groups.includes('network')) {
      return { active: false, coverage: 'no-request-source', source, fallback: 'android_network',
        reason: '当前测试应用未提供可用的 network 调试桥。中继仅覆盖连接首个请求，CONNECT 状态只表示握手。' };
    }
    valid(caps.instanceId && caps.pid === state.pid && caps.packageName === args.package);
    const next = { id: randomUUID(), owner, package: args.package, pid: state.pid, instanceId: caps.instanceId,
      last: 0, rows: [], cursors: new Map(), active: true, mode: 'normal' };
    try {
      const data = await call(next, shell, 'start');
      valid(data.active === true && data.mode === 'normal');
    } catch (error) {
      // A lost reply may follow a successful start. The provider checks both instance and session ID.
      await call(next, shell, 'stop', { afterSeq: 0 }).catch(() => {});
      throw error;
    }
    sessions.set(tab, next);
    return report(next);
  }
  if (!s || (action !== 'http.status' && args.sessionId !== s.id)) fail('ANDROID_NETWORK_STALE', '请求会话已失效或不属于当前目标。');
  if (['http.stop', 'http.reset', 'http.delay', 'http.offline', 'http.mock', 'http.restore'].includes(action)
      && s.owner !== owner) fail('FORBIDDEN', '仅启动采集的 Agent 可更改请求会话或模拟规则。');
  if (action === 'http.reset') {
    if (s.active) fail('ANDROID_NETWORK_BUSY', '请先停止采集并恢复模拟规则。');
    sessions.delete(tab);
    return report(null);
  }
  if (action === 'http.stop') {
    if (s.active || s.unavailable === 'bridge-lost-stop-unverified') {
      try { await collect(s, env, true); }
      catch (error) {
        if (!['ANDROID_SDK_STALE', 'ANDROID_SDK_UNAVAILABLE'].includes(error.code)) throw error;
        const unavailable = error.code === 'ANDROID_SDK_STALE' ? 'instance-changed-restore-unverified' : 'bridge-lost-stop-unverified';
        Object.assign(s, { active: false, mode: 'unknown', unavailable });
      }
    }
    return report(s);
  }
  if (['http.delay', 'http.offline', 'http.mock', 'http.restore'].includes(action)) {
    if (!s.active) fail('ANDROID_NETWORK_STOPPED', '采集已停止。');
    const mode = action === 'http.restore' ? 'normal' : action.slice(5);
    const { route, method, delayMs, status, ttlMs = 30000 } = args;
    if (mode !== 'normal') {
      if (!route || routeOf(route) !== route) fail('INVALID_ARGUMENT', '请使用不含查询串的绝对路由模板。');
      await foreground(env, s.package, s.pid);
    }
    const data = await call(s, shell, 'control', { mode, route, method, delayMs, status, ttlMs });
    valid(data.mode === mode && data.active === true);
    s.mode = mode;
    return { ...report(s), ...(mode === 'normal' ? {} : { method, route, ttlMs }) };
  }
  if (action === 'http.open') {
    if (!s.cursors.has(owner) && s.cursors.size >= maxSubscribers) fail('ANDROID_NETWORK_BUSY', '订阅已达上限。');
    s.cursors.set(owner, args.afterSeq ?? 0);
    return { ...report(s), cursor: s.cursors.get(owner) };
  }
  if (action === 'http.close') return { ...report(s), closed: s.cursors.delete(owner) };
  if (action === 'http.poll' && !s.cursors.has(owner)) fail('ANDROID_NETWORK_NOT_SUBSCRIBED', '当前 Agent 尚未订阅。');
  if (s.active) {
    try { await collect(s, env); }
    catch (error) {
      env.signal?.throwIfAborted();
      if (['ABORTED', 'GENERATION_MISMATCH', 'FORBIDDEN', 'ANDROID_NETWORK_INVALID'].includes(error.code)) throw error;
      s.unavailable = 'bridge-unavailable-cached-only';
    }
  }
  if (action === 'http.status') return report(s);
  if (action === 'http.detail' || action === 'http.trace') {
    const row = s.rows.find(item => item.seq === args.seq);
    if (!row) fail('ANDROID_NETWORK_NOT_FOUND', '请求未采集、已丢失或已淘汰。');
    return { ...report(s), event: row, ...(action === 'http.trace' ? trace(row, env.timeline, args.windowMs ?? 1000) : {}) };
  }
  if (!['http.events', 'http.poll', 'http.evidence'].includes(action)) fail('INVALID_ARGUMENT', '未知请求操作。');
  if (args.fromMs > args.toMs) fail('INVALID_ARGUMENT', '时间范围无效。');
  const after = action === 'http.poll' ? s.cursors.get(owner) : args.afterSeq ?? 0;
  const filtered = s.rows.filter(row => row.seq > after && (!args.method || row.method === args.method)
    && (!args.status || row.status === args.status) && (!args.traceId || row.traceId === args.traceId.toLowerCase())
    && !(row.at < args.fromMs || row.at > args.toMs) && (!args.search || JSON.stringify(row).toLowerCase().includes(args.search.toLowerCase())));
  const page = filtered.slice(0, args.limit ?? (action === 'http.evidence' ? 10 : 50));
  const cursor = page.at(-1)?.seq ?? after;
  const result = { ...report(s), cursor, more: page.length < filtered.length, matched: filtered.length };
  if (action === 'http.evidence') return { ...result, format: args.format, content: args.format === 'har' ? har(page)
    : page.map(row => JSON.stringify({ sessionId: s.id, package: s.package, ...row }) + '\n').join('') };
  if (action === 'http.poll') {
    s.cursors.set(owner, cursor);
    return { ...result, missed: Math.max(0, cursor - after - page.length), events: page.map(summary) };
  }
  const groups = aggregate(filtered);
  return { ...result, events: page.map(summary), groups: groups.slice(0, 50), groupsTruncated: groups.length > 50 };
}

export async function cleanup({ tab, shell }) {
  const s = sessions.get(tab);
  sessions.delete(tab);
  if (s?.active || s?.unavailable === 'bridge-lost-stop-unverified') {
    const data = await call(s, shell, 'stop', { afterSeq: s.last });
    valid(data.active === false && data.mode === 'normal');
  }
}
