import test from 'node:test';
import assert from 'node:assert/strict';
import { cleanup, run } from '../../targets/android/diagnostics.js';
import { frameEvidence, systemEvents } from '../../targets/android/diagnostic-evidence.js';

const pkg = 'org.sample.game';
const timing = `---PROFILEDATA---
Flags,IntendedVsync,Vsync,FrameCompleted,
0,10000000,0,30000000,
0,50000000,0,750000000,
1,12000000,0,120000000,
0,100,0,9223372036854775807,
0,200,0,100,
---PROFILEDATA---`;
const events = `1700000000.125  100 120 I am_crash: [0,200,org.sample.game,12,Error,details]
1700000001.125  100 120 I am_proc_start: [0,224,123,org.sample.game,service]
1700000001.250  100 120 I wm_activity_launch_time: [0,100,org.sample.game/.Home,510]
1700000001.500  100 120 I am_anr: [0,900,org.sample.game2,other]`;
function fixture() {
  const records = [];
  const shell = async tokens => {
    const command = tokens.join(' ');
    if (command === 'dumpsys activity activities') return 'mResumedActivity: ActivityRecord{4 u0 org.sample.game/.Home t100}';
    if (command === 'dumpsys window windows') return 'mCurrentFocus=Window{4 u0 org.sample.game/.Home}\nstatusBars visible=true';
    if (command === 'dumpsys input_method') return 'mInputShown=true mCurMethodId=org.input/.Service';
    if (command.startsWith('pidof ')) return '224';
    if (command.startsWith('ps ')) return `PID PPID RSS NAME\n224 1 812 ${pkg}\n225 1 913 ${pkg}:renderer\n215 1 300 unrelated`;
    if (command === 'dumpsys cpuinfo') return `CPU usage from 1s to 2s ago\n  12.5% 224/${pkg}: 4% user`;
    if (command.startsWith('dumpsys meminfo ')) return 'TOTAL PSS: 512 TOTAL RSS: 812\nNative Heap: 60';
    if (command.startsWith('dumpsys gfxinfo ')) return timing;
    if (command.startsWith('dumpsys package ')) return `Packages:\n  Package [${pkg}] (123):\n    versionName=1.2\n    versionCode=20 minSdk=26 targetSdk=34`;
    if (command.startsWith('dumpsys activity exit-info')) return `ApplicationExitInfo #0:\n timestamp=2025-02-13 08:00:22 pid=200 process=${pkg} reason=4 (CRASH)\nApplicationExitInfo #1:\n process=other reason=6`;
    if (command.startsWith('logcat -b events')) return events;
    if (command.startsWith('logcat -v epoch')) return ['1700000001.225 224 224 E TestTag : Authorization: Bearer sample', '1700000001.226 224 225 I Debug: ping', '1700000001.227 225 225 I Debug: wrong pid'].join('\n');
    if (command === 'getprop persist.sys.timezone') return 'Asia/Shanghai';
    if (command === 'dumpsys battery') return 'level: 55\n scale: 100';
    throw Object.assign(new Error('unsupported'), { code: 'NOT_AVAILABLE' });
  };
  return { tab: { generation: 1, device: { transportId: '12' } }, context: { actor: 'agent', actorSessionId: 'first' },
    signal: new AbortController().signal, shell, records, emit: (kind, data) => records.push({ kind, data }) };
}

test('gfxinfo durations reject incomplete timing and flagged frames, preserve native clock', () => {
  const stats = frameEvidence(timing);
  assert.equal(stats.count, 2);
  assert.equal(stats.slow, 2);
  assert.equal(stats.frozen, 1);
  assert.equal(stats.p95Ms, 700);
  assert.equal(stats.excluded, 3);
  assert.equal(frameEvidence('Flags,Vsync,FrameCompleted,\n0,1,2').count, 0);
  assert.equal(systemEvents(events, pkg).length, 3);
});

test('reads package, foreground, history, exit and launch data scoped to selected application', async () => {
  const env = fixture();
  assert.equal((await run('diag.app', {}, env)).versionName, '1.2');
  const win = await run('diag.window', {}, env);
  assert.equal(win.current.keyboardVisible, true);
  assert.equal(win.current.ime, 'org.input/.Service');
  const activity = await run('diag.activity', {}, env);
  assert.equal(activity.observations.length, 1);
  assert.equal(activity.current.activity, `${pkg}.Home`);
  const perf = await run('diag.performance', {}, env);
  assert.equal(perf.processes.length, 2);
  assert.equal(perf.processes[0].cpuPercent, 12.5);
  assert.equal(perf.memoryKiB.pss, 512);
  assert.equal(perf.memoryKiB.javaHeap, null);
  assert.equal(perf.launches[0].launchMs, 510);
  assert.equal(perf.frameStats.count, 2);
  const crash = await run('diag.crash', { packageName: pkg }, env);
  assert.deepEqual(crash.exits.map(e => e.category), ['crash']);
  assert.equal(crash.recentEvents.length, 2);
  const device = await run('diag.environment', {}, env);
  assert.equal(device.timezone, 'Asia/Shanghai');
  assert.equal(device.battery.level, 55);
  assert.ok(device.unavailable.length);
  await assert.rejects(run('diag.process', { packageName: '-x' }, env), { code: 'ANDROID_PACKAGE_UNAVAILABLE' });
  const missing = await run('diag.frames', { packageName: pkg }, { ...env, shell: async () => 'Permission Denial' });
  assert.equal(missing.available, false);
  assert.equal(missing.unavailable.length, 1);
});

test('log session polls, deduplicates, redacts, filters and isolates agent and target generations', async t => {
  const env = fixture();
  t.after(() => cleanup(env));
  const start = await run('diag.log.start', { intervalMs: 500 }, env);
  assert.equal(start.running, true);
  await assert.rejects(run('diag.log.start', {}, env), { code: 'ANDROID_BUSY' });
  await new Promise(resolve => setTimeout(resolve, 620));
  const result = await run('diag.log.query', { tag: 'TestTag', level: 'E', fromMs: start.startedAt }, env);
  assert.ok(result.samples >= 2);
  assert.equal(result.matched, 1);
  assert.equal(result.rows[0].data.message, 'Authorization=[redacted]');
  assert.equal(env.records.some(e => e.data.message), false);
  assert.equal((await run('diag.log.query', { deviceFromMs: 1700000001226, kind: 'logcat' }, env)).matched, 1);
  assert.equal((await run('diag.log.status', {}, { ...env, context: { actor: 'agent', actorSessionId: 'second' } })).running, false);
  assert.equal((await run('diag.log.stop', {}, env)).running, false);
  env.tab.generation++;
  assert.equal((await run('diag.log.query', {}, env)).matched, 0);
});

test('trace stores real events separately from sampled observations and cleanup releases data', async () => {
  const env = fixture();
  await run('diag.trace.start', {}, env);
  const filtered = await run('diag.trace.query', { kind: 'am_crash' }, env);
  assert.equal(filtered.matched, 1);
  assert.equal(filtered.rows[0].data.pid, 200);
  assert.equal((await run('diag.trace.query', { kind: 'performance' }, env)).rows[0].data.frameStats.p95Ms, 700);
  cleanup(env);
  assert.equal((await run('diag.trace.query', {}, env)).matched, 0);
});

test('Perfetto uses a host-generated path, chunks evidence and removes device files on failures', async () => {
  const env = fixture();
  const commands = [];
  const bytes = Buffer.alloc(13000, 10);
  env.shell = async tokens => {
    commands.push(tokens);
    if (tokens[0] === 'base64') return bytes.toString('base64');
  };
  const trace = await run('diag.trace.perfetto', { seconds: 1 }, env);
  assert.equal(trace.bytes, bytes.length);
  assert.deepEqual(commands[2], ['rm', '-f', commands[0][2]]);
  const chunk = await run('diag.trace.chunk', { traceId: trace.traceId }, env);
  assert.equal(chunk.nextOffset, 12288);
  assert.equal((await run('diag.trace.chunk', { traceId: trace.traceId, offset: chunk.nextOffset }, env)).nextOffset, null);
  await run('diag.trace.reset', {}, env);
  await assert.rejects(run('diag.trace.chunk', { traceId: trace.traceId }, env), { code: 'ANDROID_TRACE_UNAVAILABLE' });
  env.shell = async tokens => { commands.push(tokens); if (tokens[0] === 'perfetto') throw new Error('unavailable'); };
  await assert.rejects(run('diag.trace.perfetto', {}, env), /unavailable/);
  assert.equal(commands.at(-1)[0], 'rm');
});
