import assert from 'node:assert/strict';
import test from 'node:test';
import { run } from '../../targets/android/memory.js';

function harness() {
  const current = { package: 'test.demo', pid: 42, component: 'test.demo/.Main' };
  const emitted = [];
  let step = 0;
  const env = {
    tab: { generation: 1 }, context: { actorSessionId: 'agent' }, signal: new AbortController().signal,
    emit: (...args) => emitted.push(args),
    execute: async op => op === 'status' ? { ...current } : { ...current, entries: [
      { pid: 42, timestamp: '10:20', message: 'concurrent copying GC freed 100 objects, paused 2us total 17.5ms' },
      { pid: 43, timestamp: '10:20', message: 'java.lang.OutOfMemoryError' },
      { pid: 42, timestamp: '10:21', message: 'java.lang.OutOfMemoryError: sensitive data' },
    ] },
    shell: async cmd => {
      assert.deepEqual(cmd, ['dumpsys', 'meminfo', String(current.pid)]);
      step++;
      return `** MEMINFO in pid ${current.pid} [test.demo] **\n  Native Heap 300 122\n App Summary\n Java Heap: ${200 + step} 123\n Native Heap: 137 140\n Graphics: 12\n TOTAL PSS: ${700 + step} TOTAL RSS: 990 TOTAL SWAP PSS: 32\n Views: 45 ViewRootImpl: 1\n AppContexts: 4 Activities: 1\n WebViews: 0`;
    },
  };
  return { env, current, emitted, call: (op, args = {}) => run(`memory.${op}`, args, env) };
}

test('memory measures App Summary columns, bounded GC and OOM evidence without log bodies', async () => {
  const { call, emitted } = harness();
  const before = await call('snapshot', { includeLogs: true });
  assert.deepEqual(before.metrics, { pssKiB: 701, rssKiB: 990, javaHeapKiB: 201, nativeHeapKiB: 137, graphicsKiB: 12,
    views: 45, activities: 1, appContexts: 4, webViews: 0 });
  assert.equal(before.logs.gc[0].totalMs, 17.5);
  assert.equal(before.logs.oomCount, 1);
  assert.equal(JSON.stringify(before).includes('sensitive'), false);
  const after = await call('snapshot');
  const result = await call('compare', { beforeId: before.snapshotId, afterId: after.snapshotId });
  assert.equal(result.changes.pssKiB.delta, 1);
  assert.equal(result.changes.pssKiB.sustainedGrowth, null);
  assert.equal(emitted.length, 2);
});

test('memory sessions retain only the last 64 samples and reject stale reads, process and generation changes', async () => {
  const { call, env, current } = harness();
  const { sessionId, samples } = await call('start');
  await assert.rejects(call('start'), { code: 'ANDROID_MEMORY_BUSY' });
  await assert.rejects(call('sample', { sessionId, count: 6 }), { code: 'INVALID_ARGUMENT' });
  for (let i = 0; i < 64; i++) await call('sample', { sessionId });
  const result = await call('analyze', { sessionId });
  assert.equal(result.changes.javaHeapKiB.sustainedGrowth, true);
  assert.equal(result.leakConfirmed, null);
  assert.equal(result.evicted, 1);
  assert.equal(result.count, 64);
  await assert.rejects(call('compare', { beforeId: samples[0].snapshotId, afterId: result.afterId }), { code: 'ANDROID_MEMORY_SNAPSHOT_MISSING' });
  current.pid++;
  await assert.rejects(call('sample', { sessionId }), { code: 'ANDROID_MEMORY_TARGET_CHANGED' });
  env.context.actorSessionId = 'other';
  await assert.rejects(call('observe', { sessionId }), { code: 'ANDROID_MEMORY_SESSION_MISSING' });
  env.context.actorSessionId = 'agent';
  await call('stop', { sessionId });
  await assert.rejects(call('sample', { sessionId }), { code: 'ANDROID_MEMORY_STOPPED' });
  await call('reset', { sessionId });
  await assert.rejects(call('observe', { sessionId }), { code: 'ANDROID_MEMORY_SESSION_MISSING' });
  const next = await call('start');
  env.tab.generation++;
  await assert.rejects(call('observe', { sessionId: next.sessionId }), { code: 'ANDROID_MEMORY_SESSION_MISSING' });
});

test('memory rejects mismatched reports, tolerates missing scoped logs and old TOTAL format', async () => {
  const { call, env, current } = harness();
  env.shell = async () => 'Permission denied';
  await assert.rejects(call('snapshot'), { code: 'ANDROID_MEMORY_UNAVAILABLE' });
  env.shell = async () => '** MEMINFO in pid 42 [test.other] **\n TOTAL 280 99 100';
  await assert.rejects(call('snapshot'), { code: 'ANDROID_MEMORY_TARGET_CHANGED' });
  env.shell = async () => '** MEMINFO in pid 42 [test.demo:ui] **\n TOTAL 280 99 100';
  env.execute = async op => { if (op === 'logcat') throw Error('denied'); return { ...current }; };
  const snapshot = await call('snapshot', { includeLogs: true });
  assert.equal(snapshot.logs.available, false);
  assert.equal(snapshot.metrics.pssKiB, 280);
  assert.equal(snapshot.metrics.rssKiB, null);
  const shell = env.shell;
  env.shell = async () => { current.pid++; return shell(); };
  await assert.rejects(call('snapshot'), { code: 'ANDROID_MEMORY_TARGET_CHANGED' });
});

test('managed heap graph handles cycles, shared children and unreachable nodes', async () => {
  const { call } = harness();
  const args = { roots: ['r'], watch: ['a', 'z'], nodes: [
    { id: 'r', bytes: 5, refs: ['a', 's'] }, { id: 'a', bytes: 10, refs: ['b', 's'] },
    { id: 'b', bytes: 20, refs: ['a'] }, { id: 's', bytes: 80, refs: [] }, { id: 'z', bytes: 1, refs: [] },
  ] };
  const { objects } = await call('heap', args);
  assert.deepEqual(objects[0].rootPath, ['r', 'a']);
  assert.equal(objects[0].retainedBytes, 30);
  assert.equal(objects[1].reachable, false);
  args.nodes[0].refs.push('missing');
  await assert.rejects(call('heap', args), { code: 'INVALID_ARGUMENT' });
});
