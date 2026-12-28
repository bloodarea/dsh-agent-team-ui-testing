import { randomUUID } from 'node:crypto';
import { isDeepStrictEqual } from 'node:util';
import { AndroidError } from './adb.js';
import { packagePattern } from './operation-evidence.js';

const fail = (code, message) => { throw new AndroidError(code, message, 409); };
const unsupported = () => fail('ANDROID_SDK_UNAVAILABLE', '请在前台调试构建中注册对应的测试接口。');
const invalid = () => fail('INVALID_ARGUMENT', '测试接口参数无效。');
const stale = () => fail('ANDROID_SDK_STALE', '应用、进程或测试实例已改变，请重新发现能力。');
const sessions = new WeakMap();

export function tools(h) {
  const { string, integer, boolean, number, read, page, target, writable, packageName } = h;
  const id = string(128, '应用声明的稳定 ID。');
  const value = { oneOf: [string(512, undefined, 0), boolean, number(-1e15, 1e15)] };
  const bounds = { offset: integer(0, 2048), limit: integer(1, 100) };
  const query = { ...bounds, type: string(128), contains: string(128) };
  const events = { afterSeq: integer(0, Number.MAX_SAFE_INTEGER), limit: bounds.limit, id, traceId: string(128) };
  const compare = { beforeId: id, afterId: id, ...bounds };
  const group = (name, actions) => Object.fromEntries(Object.entries(actions).map(([op, [args = {}, required = [], write = false]]) =>
    [op, (write ? page : read)(`sdk.${name}.${op}`, { ...write ? writable : target, packageName, ...args }, ['packageName', ...required])]));
  const detail = [{ id }, ['id']];
  const release = [{ id }, ['id'], true];
  const shared = { catalog: [bounds], query: [query], snapshot: [], compare: [compare, ['beforeId', 'afterId']], watch: [events] };
  return {
    android_runtime_capabilities: ['检查前台自建调试应用声明的测试接口和进程身份。', read('sdk.capabilities', { ...target, packageName }, ['packageName'])],
    android_runtime: ['读取调试状态、快照比较、事件增量与线程栈。set 仅接受已注册字段，结束时按 id restore。', group('runtime', {
      ...shared, read: detail, set: [{ id, value }, ['id', 'value'], true], restore: release,
      threads: [bounds], stack: detail, events: [events], trace: [events, ['traceId']], profile: [events],
    })],
    android_instrumentation: ['按 id 启停应用预声明的测试点并查询调用事件。结束时 detach。', group('instrumentation', {
      list: [bounds], attach: [{ id }, ['id'], true], detach: release, events: [events],
    })],
    android_runtime_tree: ['查询应用提供的组件树或指定节点的布局属性及来源。', group('tree', { tree: [query], layout: detail })],
    android_resource: ['查询调试应用资源、依赖、预览、JSON 元数据、事件和快照变化。analyze 提示待核查项。', group('resource', {
      ...shared, list: [query], detail, dependencies: detail, preview: detail, export: [query], analyze: [{ ...bounds, budgetBytes: integer(0, Number.MAX_SAFE_INTEGER) }],
    })],
  };
}

// Android's content CLI serializes a Bundle as text. Use a single URL-safe field so punctuation in data cannot affect framing.
export async function sdkCall(shell, packageName, action, args, instanceId) {
  if (typeof packageName !== 'string' || !packagePattern.test(packageName) || packageName.length > 255) invalid();
  const payload = Buffer.from(JSON.stringify({ action, args, instanceId })).toString('base64url');
  if (payload.length > 16384) invalid();
  const text = await shell(['content', 'call', '--uri', `content://${packageName}.dsh.test`, '--method', 'dsh_v1', '--arg', payload],
    { timeoutMs: 5000, maxBytes: 360448 });
  const encoded = /\bdsh=([A-Za-z0-9_-]+)\}/u.exec(text)?.[1];
  if (!encoded) unsupported();
  let data;
  try { data = JSON.parse(Buffer.from(encoded, 'base64url').toString()); } catch { unsupported(); }
  if (!data || data.error === 'stale') stale();
  if (data.error === 'conflict') fail('ANDROID_SDK_CONFLICT', '该字段已被占用或已在应用内改变。');
  if (data.error) unsupported();
  if (data.packageName !== packageName || !Number.isSafeInteger(data.pid) || data.pid <= 0 || typeof data.instanceId !== 'string'
    || !data.instanceId || data.instanceId.length > 128 || (instanceId !== undefined && data.instanceId !== instanceId)) stale();
  return data;
}

function selected(rows, args) {
  return rows.filter(row => (!args.type || row.type === args.type) && (!args.contains || [row.id, row.name].some(v => typeof v === 'string' && v.includes(args.contains))));
}

function paginate(rows, { offset = 0, limit = 50 }) {
  if (!Number.isSafeInteger(offset) || offset < 0 || !Number.isSafeInteger(limit) || limit < 1 || limit > 100) invalid();
  const items = rows.slice(offset, offset + limit);
  return { items, total: rows.length, offset, truncated: offset + items.length < rows.length };
}

function analyze(rows, args) {
  const names = new Map(), findings = [];
  const totals = { bytes: 0, gpuBytes: 0, bytesKnown: 0, gpuBytesKnown: 0 };
  for (const row of rows) {
    for (const key of ['bytes', 'gpuBytes']) if (Number.isSafeInteger(row[key]) && row[key] >= 0) {
      totals[key] += row[key];
      totals[`${key}Known`]++;
    }
    if (row.name) {
      const key = JSON.stringify([row.type, row.name]);
      if (names.has(key)) findings.push({ id: row.id, reason: 'duplicate-name', other: names.get(key) });
      else names.set(key, row.id);
    }
    if (row.state === 'loading' || row.progress < 1 && Number.isFinite(row.progress)) findings.push({ id: row.id, reason: 'pending' });
    if (row.sceneExited === true && row.refs > 0 && row.cached !== true) findings.push({ id: row.id, reason: 'retained-reference' });
  }
  if (totals.bytes > args.budgetBytes) findings.push({ reason: 'over-budget', bytes: totals.bytes });
  return { totals, resourceCount: rows.length, ...paginate(findings, args), leakVerdict: 'inconclusive' };
}

function compare(snapshots, key, args) {
  const before = snapshots.get(args.beforeId), after = snapshots.get(args.afterId);
  if (!before || !after || before.key !== key || after.key !== key) stale();
  const changes = [];
  for (const id of new Set([...before.rows.keys(), ...after.rows.keys()])) {
    const a = before.rows.get(id), b = after.rows.get(id);
    if (!isDeepStrictEqual(a, b)) changes.push({ id, change: !a ? 'added' : !b ? 'removed' : 'changed', before: a, after: b });
  }
  return { beforeAt: before.at, afterAt: after.at, ...paginate(changes, args) };
}

function summarizeEvents(data, args, op, emit) {
  if (!Array.isArray(data.events) || !Number.isSafeInteger(data.droppedThrough)) unsupported();
  const since = args.afterSeq ?? 0;
  let last = data.droppedThrough;
  for (const event of data.events) {
    if (!Number.isSafeInteger(event?.seq) || event.seq <= last || typeof event.id !== 'string') unsupported();
    last = event.seq;
  }
  const matching = data.events.filter(e => e.seq > since && (!args.id || args.id === e.id) && (!args.traceId || e.traceId === args.traceId));
  const page = paginate(matching, args);
  const result = { ...page, nextSeq: page.truncated ? page.items.at(-1).seq : Math.max(last, since), droppedThrough: data.droppedThrough,
    gap: data.droppedThrough > since };
  for (const event of page.items) emit?.('sdk-event', { id: event.id, traceId: event.traceId, seq: event.seq, deviceTimeMs: event.timeMs, durationMs: event.durationMs });
  if (op === 'profile') {
    const counters = new Map();
    for (const event of page.items) {
      const metric = counters.get(event.id) ?? { id: event.id, count: 0, timed: 0, totalMs: 0 };
      metric.count++;
      if (Number.isFinite(event.durationMs) && event.durationMs >= 0) { metric.totalMs += event.durationMs; metric.timed++; }
      counters.set(event.id, metric);
    }
    result.profile = [...counters.values()];
  }
  return result;
}

function sessionFor(tab, actor) {
  let agents = sessions.get(tab);
  if (!agents) sessions.set(tab, agents = new Map());
  if (!agents.has(actor)) {
    if (agents.size >= 32) fail('ANDROID_BUSY', '调试接口 Agent 数量已达上限。');
    agents.set(actor, { snapshots: new Map(), pending: new Map() });
  }
  return agents.get(actor);
}

const allowed = {
  runtime: ['catalog', 'query', 'read', 'snapshot', 'compare', 'watch', 'set', 'restore', 'threads', 'stack', 'events', 'profile', 'trace'],
  instrumentation: ['list', 'attach', 'detach', 'events'],
  tree: ['tree', 'layout'],
  resource: ['catalog', 'query', 'list', 'detail', 'dependencies', 'snapshot', 'compare', 'watch', 'preview', 'export', 'analyze'],
};

export async function run(action, args, { tab, context, execute, shell, signal, emit }) {
  const [, group, op, extra] = action.split('.');
  if (action !== 'sdk.capabilities' && (extra !== undefined || !Object.hasOwn(allowed, group) || !allowed[group].includes(op))) invalid();
  const { packageName, id } = args;
  const foreground = await execute('status', {}, signal);
  if (!foreground.package || foreground.package !== packageName || !foreground.pid) stale();
  const cap = await sdkCall(shell, packageName, 'capabilities', {});
  if (cap.pid !== foreground.pid) stale();
  if (action === 'sdk.capabilities') return cap;
  if (!Array.isArray(cap.groups) || !cap.groups.includes(group)) unsupported();
  const state = sessionFor(tab, context.actorSessionId ?? context.sessionId);
  const identity = { packageName, instanceId: cap.instanceId, pid: cap.pid, source: 'android-debug-provider', adapter: cap.adapter };
  const key = JSON.stringify([tab.generation, packageName, cap.instanceId, group]);
  const call = async (method, params = {}) => {
    const data = await sdkCall(shell, packageName, `${group}.${method}`, params, cap.instanceId);
    if (data.pid !== cap.pid) stale();
    return data;
  };
  if (op === 'compare') return { ...identity, ...compare(state.snapshots, key, args) };
  if (['set', 'restore', 'attach', 'detach'].includes(op)) {
    if (!id || typeof id !== 'string' || id.length > 128) invalid();
    const field = JSON.stringify([key, id]);
    const release = op === 'restore' || op === 'detach';
    const now = Date.now();
    for (const [k, pending] of state.pending) if (pending.expires < now) state.pending.delete(k);
    if (!release && (state.pending.has(field) || state.pending.size >= 16)) fail('ANDROID_SDK_CONFLICT', '请先恢复先前的调试状态。');
    const entry = release ? state.pending.get(field) : { packageName, instanceId: cap.instanceId, id,
      restore: group === 'runtime' ? 'runtime.restore' : 'instrumentation.detach', token: randomUUID(), expires: now + 65000 };
    if (!entry) stale();
    // Save the recovery token before dispatch in case transport fails after the app accepts the change.
    if (!release) state.pending.set(field, entry);
    let data;
    try {
      data = await call(op, { id, token: entry.token, value: op === 'set' ? args.value : undefined });
    } catch (error) {
      // A rejected acquisition never owned this field. Keep the token on ambiguous transport failure.
      if (!release && error.code === 'ANDROID_SDK_CONFLICT') state.pending.delete(field);
      throw error;
    }
    if (release) state.pending.delete(field);
    emit?.(action, { id, packageName, pid: cap.pid });
    return { ...identity, id, value: data.value, restored: data.restored, ttlMs: data.ttlMs };
  }
  if (['events', 'watch', 'profile', 'trace'].includes(op)) {
    const data = await call('events');
    return { ...identity, ...summarizeEvents(data, args, op, emit) };
  }
  if (op === 'preview') {
    const { preview } = await call('preview', { id });
    if (typeof preview !== 'string' || !/^data:image\/(?:png|jpeg);base64,[A-Za-z0-9+/]+=*$/u.test(preview)) unsupported();
    return { ...identity, id, preview };
  }
  const { rows, complete } = await call(['threads', 'stack'].includes(op) ? 'threads' : 'rows');
  if (!Array.isArray(rows) || rows.length > 2048 || rows.some(row => typeof row?.id !== 'string' || !row.id || row.id.length > 128)) unsupported();
  const index = new Map(rows.map(row => [row.id, row]));
  if (index.size !== rows.length) unsupported();
  identity.complete = complete === true;
  if (op === 'snapshot') {
    if (!identity.complete) fail('ANDROID_SDK_INCOMPLETE', '不完整目录无法用于快照比较。');
    const snapshotId = randomUUID(), at = Date.now();
    state.snapshots.set(snapshotId, { key, rows: index, at });
    if (state.snapshots.size > 8) state.snapshots.delete(state.snapshots.keys().next().value);
    emit?.(action, { snapshotId, count: rows.length, packageName });
    return { ...identity, snapshotId, at, count: rows.length };
  }
  if (op === 'analyze') return { ...identity, ...analyze(rows, args) };
  if (['detail', 'read', 'stack', 'layout', 'dependencies'].includes(op)) {
    const row = index.get(id);
    if (!row) fail('ANDROID_SDK_NOT_FOUND', '调试目录中没有此 ID。');
    if (op === 'dependencies') {
      if (!Array.isArray(row.dependencies)) unsupported();
      return { ...identity, id, dependencies: row.dependencies.map(ref => ({ id: ref, resolved: index.has(ref) })),
        referencedBy: rows.filter(item => Array.isArray(item.dependencies) && item.dependencies.includes(id)).map(item => item.id) };
    }
    if (op === 'layout') {
      if (!row.layout || typeof row.layout !== 'object') unsupported();
      return { ...identity, id, properties: Object.entries(row.layout).map(([name, value]) => ({ name, value, source: row.sources?.[name] ?? 'android-debug-provider' })) };
    }
    return { ...identity, item: row };
  }
  if (op === 'catalog' || op === 'threads') return { ...identity, ...paginate(rows.map(({ id, type, name, writable, state }) => ({ id, type, name, writable, state })), args) };
  return { ...identity, ...paginate(selected(rows, args), args), ...(op === 'export' && { format: 'json', content: 'resource-metadata' }) };
}

export async function cleanup({ tab, shell }) {
  const agents = sessions.get(tab);
  sessions.delete(tab);
  for (const state of agents?.values() ?? []) for (const entry of [...state.pending.values()].reverse()) {
    if (entry.expires < Date.now()) continue;
    await sdkCall(shell, entry.packageName, entry.restore, { id: entry.id, token: entry.token }, entry.instanceId).catch(() => {});
  }
}
