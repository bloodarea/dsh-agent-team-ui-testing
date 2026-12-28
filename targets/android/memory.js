import { randomUUID } from 'node:crypto';
import { setTimeout as delay } from 'node:timers/promises';
import { AndroidError } from './adb.js';

export function tools({ target, string, integer, boolean, array, object, read, host }) {
  const session = { ...target, sessionId: string(64, '当前 Agent 的内存采样会话 ID。') };
  const logs = { includeLogs: boolean };
  const id = string(64, '应用导出的匿名对象 ID。');
  const node = object({ id, bytes: integer(0, 2 ** 40), refs: array(id, 0, 64) }, ['id', 'bytes', 'refs']);
  return {
    android_memory_session: ['前台进程有界内存序列。start 采首帧，sample 按需追加，includeLogs 附近期 GC/OOM 摘要。observe 回看，stop 封存，reset 删除。', {
      start: host('memory.start', { ...target, ...logs }),
      sample: host('memory.sample', { ...session, ...logs, count: integer(1, 5), intervalMs: integer(100, 1500) }, ['sessionId']),
      observe: read('memory.observe', { ...session, limit: integer(1, 32) }, ['sessionId']),
      stop: host('memory.stop', session, ['sessionId']), reset: host('memory.reset', session, ['sessionId']),
    }],
    android_memory_snapshot: ['读取前台进程 dumpsys meminfo 快照，includeLogs 可追加近期 GC/OOM 摘要。', read('memory.snapshot', { ...target, ...logs })],
    android_memory_compare: ['同一前台进程两个快照的增量，按 after 减 before。', read('memory.compare', { ...target, beforeId: string(64), afterId: string(64) }, ['beforeId', 'afterId'])],
    android_memory_analyze: ['分析采样会话的堆、PSS、RSS、图形和对象增长，不能据此确认泄漏。', read('memory.analyze', session, ['sessionId'])],
    android_heap_analyze: ['分析应用导出的匿名托管堆强引用图。roots 是 GC 根，nodes 中 bytes 为浅大小、refs 为出边，watch 为预期应释放对象。',
      read('memory.heap', { ...target, roots: array(id, 1, 128), nodes: array(node, 1, 1024), watch: array(id, 1, 32) }, ['roots', 'nodes', 'watch'])],
  };
}

function fail(code, message) { throw new AndroidError(code, message); }
const invalid = () => fail('INVALID_ARGUMENT', '无效的内存分析参数');
const changed = () => fail('ANDROID_MEMORY_TARGET_CHANGED', '前台进程或采样目标已变化，请重新采集');
const same = (a, b) => a.pid === b.pid && a.package === b.package;

function heap({ roots, nodes, watch }) {
  // Reject dangling edges. Missing nodes would inflate retained sizes on shared paths.
  const validId = id => typeof id === 'string' && id.length > 0 && id.length <= 64;
  if (![roots, nodes, watch].every(list => Array.isArray(list) && list.length) || nodes.length > 1024 || roots.length > 128 || watch.length > 32) invalid();
  const graph = new Map();
  for (const node of nodes) {
    if (!node || !validId(node.id) || graph.has(node.id) || !Array.isArray(node.refs) || node.refs.length > 64 ||
      !Number.isSafeInteger(node.bytes) || node.bytes < 0 || node.bytes > 2 ** 40) invalid();
    graph.set(node.id, node);
  }
  if (![...roots, ...watch].every(id => graph.has(id)) || nodes.some(node => node.refs.some(id => !graph.has(id)))) invalid();
  function traverse(skip) {
    const parents = new Map();
    const queue = [];
    function visit(id, parent) {
      if (id !== skip && !parents.has(id)) { parents.set(id, parent); queue.push(id); }
    }
    for (const id of roots) visit(id, null);
    for (const id of queue) for (const ref of graph.get(id).refs) visit(ref, id);
    return parents;
  }
  const parents = traverse();
  const objects = watch.map(id => {
    if (!parents.has(id)) return { id, reachable: false, retainedBytes: 0 };
    const other = traverse(id);
    let retainedBytes = 0;
    for (const key of parents.keys()) if (!other.has(key)) retainedBytes += graph.get(key).bytes;
    const path = [];
    for (let key = id; key !== null; key = parents.get(key)) path.push(key);
    return { id, reachable: true, retainedBytes, rootPath: path.reverse().slice(0, 32), pathLength: path.length, truncated: path.length > 32 };
  });
  return { source: 'supplied-strong-reference-graph', reachableCount: parents.size, objects, leakConfirmed: null };
}

function metrics(text, current) {
  const headers = [...text.matchAll(/MEMINFO in pid (\d+) \[([^\]]+)\]/gu)];
  if (!headers.length) fail('ANDROID_MEMORY_UNAVAILABLE', '未取得进程内存报告');
  const [, pid, name] = headers[0];
  if (headers.length !== 1 || Number(pid) !== current.pid || (name !== current.package && !name.startsWith(`${current.package}:`))) changed();
  const value = pattern => {
    const found = pattern.exec(text);
    return found ? Number(found[1]) : null;
  };
  const result = {
    pssKiB: value(/\bTOTAL PSS:\s*(\d+)/u) ?? value(/^\s*TOTAL:?\s+(\d+)/mu),
    rssKiB: value(/\bTOTAL RSS:\s*(\d+)/u), javaHeapKiB: value(/^\s*Java Heap:\s*(\d+)/mu),
    nativeHeapKiB: value(/^\s*Native Heap:\s*(\d+)/mu), graphicsKiB: value(/^\s*Graphics:\s*(\d+)/mu),
    views: value(/\bViews:\s*(\d+)/u), activities: value(/\bActivities:\s*(\d+)/u),
    appContexts: value(/\bAppContexts:\s*(\d+)/u), webViews: value(/\bWebViews:\s*(\d+)/u),
  };
  if (result.pssKiB === null) fail('ANDROID_MEMORY_UNAVAILABLE', '报告中没有可识别的 TOTAL PSS');
  return result;
}

async function recentLogs({ execute, signal }, current) {
  let logs;
  try { logs = await execute('logcat', { limit: 200, foregroundOnly: true }, signal); }
  catch { signal?.throwIfAborted(); return { available: false }; }
  if (!same(current, logs)) changed();
  const gc = [], oom = [];
  for (const { message, timestamp, pid } of logs.entries) {
    if (pid !== current.pid) continue;
    if (/\b(?:OutOfMemoryError|OOM)\b/u.test(message)) oom.push(timestamp);
    if (!/\bGC (?:freed|concurrent|paused)\b/iu.test(message)) continue;
    const duration = /\btotal\s+([\d.]+)(us|ms|s)\b/u.exec(message);
    gc.push({ timestamp, totalMs: duration ? Number(duration[1]) * ({ us: 0.001, ms: 1, s: 1000 })[duration[2]] : null });
  }
  return { available: true, source: 'recent-logcat', completeHistory: false, gcCount: gc.length, gc: gc.slice(-8), oomCount: oom.length, oom: oom.slice(-8) };
}

async function capture(env, includeLogs, expected) {
  const { execute, shell, signal } = env;
  const current = await execute('status', {}, signal);
  if (!current.package || !Number.isSafeInteger(current.pid) || current.pid <= 0) fail('ANDROID_FOREGROUND_PID_UNAVAILABLE', '需要已验证的前台进程');
  if (expected && !same(expected, current)) changed();
  const text = await shell(['dumpsys', 'meminfo', String(current.pid)], { signal, maxBytes: 512 * 1024 });
  const capturedAt = Date.now();
  const values = metrics(text, current);
  const logs = includeLogs ? await recentLogs(env, current) : undefined;
  if (!same(current, await execute('status', {}, signal))) changed();
  return { snapshotId: randomUUID(), source: 'dumpsys-meminfo', package: current.package, pid: current.pid,
    component: current.component, capturedAt, metrics: values, logs };
}

function trends(samples) {
  const first = samples[0], last = samples.at(-1);
  if (!same(first, last)) changed();
  const changes = {};
  for (const key of Object.keys(first.metrics)) {
    const values = samples.map(row => row.metrics[key]);
    changes[key] = values.includes(null) ? null : {
      delta: values.at(-1) - values[0], peak: Math.max(...values),
      sustainedGrowth: values.length < 3 ? null : values.every((v, i) => !i || v > values[i - 1]),
    };
  }
  return { package: first.package, pid: first.pid, count: samples.length, elapsedMs: last.capturedAt - first.capturedAt,
    beforeId: first.snapshotId, afterId: last.snapshotId, changes, leakConfirmed: null };
}

const stores = new WeakMap();
export async function run(action, args, env) {
  if (action === 'memory.heap') return heap(args);
  const { tab, context, signal, emit } = env;
  const key = context.actorSessionId ?? context.sessionId;
  if (!stores.has(tab)) stores.set(tab, new Map());
  const byAgent = stores.get(tab);
  if (byAgent.get(key)?.generation !== tab.generation) {
    if (byAgent.size >= 16) byAgent.delete(byAgent.keys().next().value);
    byAgent.set(key, { generation: tab.generation, samples: [] });
  }
  const store = byAgent.get(key);
  const collect = async session => {
    const row = await capture(env, args.includeLogs, session?.rows[0]);
    signal?.throwIfAborted();
    if (tab.generation !== store.generation) changed();
    store.samples.push(row);
    if (store.samples.length > 64) store.samples.shift();
    if (session) {
      session.rows.push(row);
      if (session.rows.length > 64) { session.rows.shift(); session.evicted++; }
    }
    emit('memory', { snapshotId: row.snapshotId, capturedAt: row.capturedAt, package: row.package, pid: row.pid, ...row.metrics });
    return row;
  };
  if (action === 'memory.snapshot') return collect();
  if (action === 'memory.compare') {
    const rows = [args.beforeId, args.afterId].map(id => store.samples.find(row => row.snapshotId === id) ?? store.session?.rows.find(row => row.snapshotId === id));
    if (rows.includes(undefined)) fail('ANDROID_MEMORY_SNAPSHOT_MISSING', '快照已淘汰或不属于当前 Agent、标签和代次');
    return trends(rows);
  }
  if (action === 'memory.start') {
    if (store.session?.active) fail('ANDROID_MEMORY_BUSY', '请先停止当前内存会话');
    const session = { sessionId: randomUUID(), active: true, rows: [], evicted: 0 };
    await collect(session);
    store.session = session;
  }
  const session = store.session;
  if (!session || (action !== 'memory.start' && args.sessionId !== session.sessionId)) fail('ANDROID_MEMORY_SESSION_MISSING', '未找到当前目标的内存会话');
  const { sessionId, rows } = session;
  let limit = args.limit ?? 8;
  if (!Number.isInteger(limit) || limit < 1 || limit > 32) invalid();
  if (action === 'memory.reset') {
    store.samples = store.samples.filter(row => !rows.includes(row));
    delete store.session;
    return { sessionId, reset: true };
  } else if (action === 'memory.stop') session.active = false;
  else if (action === 'memory.analyze') return { sessionId, evicted: session.evicted, ...trends(rows) };
  else if (action === 'memory.sample') {
    if (!session.active) fail('ANDROID_MEMORY_STOPPED', '内存会话已停止');
    limit = args.count ?? 1;
    const interval = args.intervalMs ?? 500;
    if (!Number.isInteger(limit) || limit < 1 || limit > 5 || !Number.isInteger(interval) || interval < 100 || interval > 1500) invalid();
    for (let i = 0; i < limit; i++) {
      if (i) await delay(interval, undefined, { signal });
      await collect(session);
    }
  } else if (!['memory.start', 'memory.observe'].includes(action)) invalid();
  return { sessionId, active: session.active, count: rows.length, evicted: session.evicted, samples: rows.slice(-limit) };
}
