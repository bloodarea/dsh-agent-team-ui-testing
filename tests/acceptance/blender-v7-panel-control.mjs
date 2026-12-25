// Real Blender V7 panel-control server acceptance. No UI clicks, shared runtime or desktop input.
// Run: node tests/acceptance/blender-v7-panel-control.mjs
import assert from 'node:assert/strict';
import { writeFileSync, readFileSync } from 'node:fs';
import { spawn, execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';

process.env.PYTHONDONTWRITEBYTECODE = '1';
const root = fileURLToPath(new URL('../../', import.meta.url));
const reportPath = new URL('../../docs/internal/olds/blender-agent-v1-v8/v7-panel-control-report.md', import.meta.url);
const startedAt = new Date().toISOString();
const workspaceKey = `v7-panel-${process.pid}-${Date.now()}`;
const context = { workspaceKey, workspaceRoot: root, workspaceId: workspaceKey, owner: workspaceKey };
const launches = [], receipts = [], checks = [], samples = [], lifecycle = [], realBlenderPids = [];
const abort = new AbortController();
let runtimeOutput = '', live, fatal, focusError = '', sampler;
let phase = 'initial';
const sourcePaths = ['targets/three-d/environment.js', 'targets/three-d/tools.js', 'targets/three-d/runtime.js', 'targets/three-d/agent_runtime.py', 'index.js'];
const sourceHashes = Object.fromEntries(sourcePaths.map(path => [path, createHash('sha256').update(readFileSync(new URL('../../' + path, import.meta.url))).digest('hex')]));
const errorInfo = e => ({ code: e.code ?? null, message: e.message, category: e.category, retryable: e.retryable, details: e.details });
const viewport = createBlenderViewport({
  blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe',
  workspaceRoot: root, commandTimeoutMs: 90000,
  spawnProcess(executable, args, options) {
    assert.ok(!args.includes('--background'), 'A real GUI runtime is required');
    const child = spawn(executable, args, { ...options, env: { ...options.env, PYTHONDONTWRITEBYTECODE: '1' } });
    launches.push({ executable, args, pid: child.pid, at: new Date().toISOString() });
    child.stdout?.on('data', b => { runtimeOutput = (runtimeOutput + b.toString()).slice(-14000); });
    child.stderr?.on('data', b => { runtimeOutput = (runtimeOutput + b.toString()).slice(-14000); });
    return child;
  },
});
const entry = createBlenderEnvironmentEntry({ viewport, resolveContext: async () => context });
const tools = new Map(entry.tools.map(t => [t.name, t]));
const bound = () => ({ targetId: live.targetId, generation: live.generation });
async function invoke(name, args, label = `${name}.${args.action}`) {
  const row = { id: receipts.length + 1, label, name, args, at: new Date().toISOString() };
  receipts.push(row);
  try { row.value = await tools.get(name).execute(args, { signal: abort.signal }); return row; }
  catch (e) { row.error = errorInfo(e); return row; }
}
function success(row) { assert.ok(!row.error, JSON.stringify(row.error)); return row.value.data; }
async function call(name, args, label) { return success(await invoke(name, args, label)); }
async function query(label) {
  const data = await call('blender_scene_query', { action: 'query', ...bound(), kind: 'scene', includeUnmanaged: true, limit: 1000 }, label);
  assert.equal(data.truncated, false, 'Object inventory must be complete');
  return { sceneRevision: data.sceneRevision, count: data.items.length, names: data.items.map(i => i.name).sort(), items: data.items };
}
const summary = q => ({ sceneRevision: q.sceneRevision, count: q.count, names: q.names });
const geomView = data => {
  const view = data.view ?? data;
  return { rotation: view.rotation, location: view.location, distance: view.distance };
};
function closeView(actual, expected) {
  for (const key of ['rotation', 'location']) {
    assert.equal(actual[key]?.length, expected[key]?.length, `${key} missing`);
    for (let i = 0; i < expected[key].length; i++) assert.ok(Math.abs(actual[key][i] - expected[key][i]) < 1e-5, `${key}[${i}] differs`);
  }
  assert.ok(Math.abs(actual.distance - expected.distance) < 1e-5, 'distance differs');
}
function applyArgs(names, clear = false) {
  // Direct mesh datablocks avoid operator/context dependencies and produce deterministic objects.
  const code = 'import bpy\n' + (clear ? 'for obj in list(bpy.data.objects):\n    bpy.data.objects.remove(obj, do_unlink=True)\n' : '')
    + names.map((name, i) => `mesh = bpy.data.meshes.new('${name}Mesh')\nmesh.from_pydata([(0,0,0),(1,0,0),(0,1,0)], [], [(0,1,2)])\nmesh.update()\nobj = bpy.data.objects.new('${name}', mesh)\nbpy.context.scene.collection.objects.link(obj)\nobj.location.x = ${i * 2}\n`).join('');
  return { action: 'apply', ...bound(), ops: [{ opId: 'script.exec', stepId: `panel_${names.join('_').toLowerCase()}`, args: { code, allowUnmanaged: true } }] };
}
async function check(id, fn) {
  phase = id;
  try { const detail = await fn(); checks.push({ id, verdict: 'PASS', detail }); console.log(`PASS ${id} ${JSON.stringify(detail)}`); }
  catch (e) { const error = errorInfo(e); checks.push({ id, verdict: 'FAIL', error }); console.log(`FAIL ${id} ${JSON.stringify(error)}`); }
}
function startFocusSampler() {
  if (process.platform !== 'win32') { focusError = 'Windows foreground PID sampler is unavailable on this platform'; return Promise.resolve(); }
  return new Promise(resolve => {
    const code = `Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public class V7PanelForeground { [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow(); [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint processId); }'; while ($true) { $h = [V7PanelForeground]::GetForegroundWindow(); [uint32]$foregroundPid = 0; [void][V7PanelForeground]::GetWindowThreadProcessId($h, [ref]$foregroundPid); [Console]::WriteLine(([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds().ToString() + ',' + $foregroundPid.ToString())); Start-Sleep -Milliseconds 100 }`;
    sampler = spawn('powershell.exe', ['-NoLogo', '-NoProfile', '-NonInteractive', '-Command', code], { windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
    let pending = '', ready = false;
    const timer = setTimeout(() => { if (!ready) { focusError = 'No sampler output within 15 seconds'; resolve(); } }, 15000);
    sampler.stdout.on('data', b => {
      pending += b.toString(); const lines = pending.split(/\r?\n/); pending = lines.pop();
      for (const line of lines) {
        const match = /^(\d+),(\d+)$/.exec(line.trim());
        if (match) { samples.push({ at: Number(match[1]), pid: Number(match[2]), phase }); if (!ready) { ready = true; clearTimeout(timer); resolve(); } }
      }
    });
    sampler.stderr.on('data', b => { focusError += b.toString(); });
    sampler.on('error', e => { clearTimeout(timer); focusError += e.message; resolve(); });
    sampler.once('close', () => { clearTimeout(timer); resolve(); });
  });
}
let baseline, pausedAfter, resumedAfter, safeBefore, rollbackBefore, rollbackAfter;
try {
  await startFocusSampler();
  // Capability discovery may probe the executable, but never acquires a shared viewport.
  const capability = await call('blender_capabilities', { action: 'status' }, 'isolated-capabilities');
  lifecycle.push({ capabilities: { readiness: capability.readiness, observed: capability.observed } });
  receipts[0].value.data = { readiness: capability.readiness, observed: capability.observed };
  phase = 'launch';
  await viewport.frame({ input: [], size: [640, 480], editors: [] }, abort.signal, workspaceKey, undefined, root);
  live = (await call('blender_project', { action: 'list' })).projects[0].live;
  if (process.platform === 'win32') {
    try {
      const { stdout } = await promisify(execFile)('powershell.exe', ['-NoLogo', '-NoProfile', '-NonInteractive', '-Command', 'Get-CimInstance Win32_Process -Filter "Name = \'blender.exe\'" | Select-Object ProcessId,ParentProcessId | ConvertTo-Json -Compress'], { windowsHide: true, timeout: 15000 });
      const raw = JSON.parse(stdout || '[]');
      const candidates = Array.isArray(raw) ? raw : [raw];
      const owned = candidates.filter(p => launches.some(l => l.pid === p.ParentProcessId));
      realBlenderPids.push(...owned.map(p => p.ProcessId));
      lifecycle.push({ independentProcessIdentity: owned });
      if (!owned.length) focusError += 'Could not independently correlate a Blender PID to the owned launcher. ';
    } catch (e) { focusError += 'PID correlation failed: ' + e.message; }
  }
  lifecycle.push({ at: new Date().toISOString(), status: viewport.status(workspaceKey), live });
  await call('blender_scene_apply', applyArgs(['PanelSafeA'], true), 'create-baseline-A');
  baseline = await query('baseline-query');
  assert.equal(baseline.count, 1); assert.deepEqual(baseline.names, ['PanelSafeA']);
  const secondWrite = applyArgs(['PanelResumeB']);

  await check('1-pause-write-zero-side-effects', async () => {
    const pause = await call('blender_control', { action: 'pause', ...bound() });
    assert.equal(pause.paused, true);
    const blocked = await invoke('blender_scene_apply', secondWrite, 'paused-second-write');
    pausedAfter = await query('paused-readonly-query');
    const readView = await call('blender_view', { action: 'get', ...bound() }, 'paused-readonly-view');
    const readStatus = await call('blender_control', { action: 'status', resource: 'scene', ...bound() }, 'paused-readonly-status');
    assert.equal(blocked.error?.code, 'CONTROL_PAUSED');
    assert.equal(blocked.error?.details?.effectState, 'none');
    assert.deepEqual(pausedAfter, baseline, 'Complete scene query snapshot changed while paused');
    assert.equal(readStatus.paused, true);
    return { pause, error: blocked.error, before: summary(baseline), after: summary(pausedAfter), sceneSnapshotEqual: true, readonlyScene: true, readonlyView: true, readonlyStatus: true, humanControlState: readView.humanControlState };
  });

  await check('2-resume-write', async () => {
    const resume = await call('blender_control', { action: 'resume', ...bound() });
    assert.equal(resume.paused, false);
    const write = await call('blender_scene_apply', secondWrite, 'same-second-write-after-resume');
    resumedAfter = await query('resumed-query');
    assert.equal(write.status, 'committed');
    assert.ok(resumedAfter.sceneRevision > baseline.sceneRevision);
    assert.equal(resumedAfter.count, baseline.count + 1);
    assert.deepEqual(resumedAfter.names, ['PanelResumeB', 'PanelSafeA']);
    return { resume, error: null, writeStatus: write.status, before: summary(pausedAfter ?? baseline), after: summary(resumedAfter), exactRequestReplayed: true };
  });

  await check('3-paused-human-view-simulation', async () => {
    const beforeScene = await query('before-view-query');
    const beforeView = await call('blender_view', { action: 'get', ...bound() }, 'before-view');
    const requested = { rotation: [0.9238795325, 0.3826834324, 0, 0], location: [1.25, -0.75, 0.5], distance: 7.25 };
    await call('blender_control', { action: 'pause', ...bound() });
    const set = await invoke('blender_view', { action: 'set', ...bound(), changes: requested }, 'paused-view-set-human-simulation');
    const afterSet = await call('blender_view', { action: 'get', ...bound() }, 'paused-view-readback');
    // Always resume before asserting, so a rejected view simulation cannot block rollback coverage.
    const resume = await call('blender_control', { action: 'resume', ...bound() });
    const afterResume = await call('blender_view', { action: 'get', ...bound() }, 'resumed-view-readback');
    const afterScene = await query('after-view-query');
    const detail = { requested, error: set.error ?? null, before: summary(beforeScene), after: summary(afterScene), viewRevisionBefore: beforeView.viewRevision, viewRevisionAfter: afterSet.viewRevision, viewBefore: geomView(beforeView), viewAfterSet: geomView(afterSet), viewAfterResume: geomView(afterResume), resume };
    lifecycle.push({ viewSimulation: detail });
    assert.ok(!set.error, `Paused blender_view.set refused: ${JSON.stringify(set.error)}`);
    closeView(geomView(afterSet), requested); closeView(geomView(afterResume), requested);
    // An Agent scene write must also retain the simulated human camera.
    await call('blender_scene_apply', applyArgs(['PanelContinuedC']), 'agent-continues-after-view');
    const afterContinue = await call('blender_view', { action: 'get', ...bound() }, 'view-after-agent-continues');
    closeView(geomView(afterContinue), requested);
    return { ...detail, viewAfterContinue: geomView(afterContinue), preserved: true };
  });

  await check('4-checkpoint-rollback-safe', async () => {
    safeBefore = await query('safe-scene-query');
    const checkpoint = await call('blender_control', { action: 'checkpoint', label: 'safe', ...bound() });
    assert.ok(checkpoint.checkpointId, 'Checkpoint must return its opaque ID');
    await call('blender_scene_apply', applyArgs(['PanelLaterD', 'PanelLaterE']), 'create-two-after-safe');
    rollbackBefore = await query('before-rollback-query');
    const rollback = await call('blender_control', { action: 'rollback', checkpointId: checkpoint.checkpointId, ...bound() });
    rollbackAfter = await query('after-rollback-query');
    const independent = await viewport.command({ id: 'v7-panel-independent-query', ...bound(), runtimeGeneration: viewport.status(workspaceKey).connection.runtimeGeneration, op: 'scene.query', payload: { kind: 'scene', includeUnmanaged: true, limit: 1000 } }, abort.signal, workspaceKey, undefined, root);
    const detail = { error: null, checkpoint, rollback, safe: summary(safeBefore), before: summary(rollbackBefore), after: summary(rollbackAfter), independentRuntimeQuery: independent };
    lifecycle.push({ rollbackEvidence: detail });
    assert.equal(rollbackBefore.count, safeBefore.count + 2);
    assert.equal(rollbackAfter.count, safeBefore.count);
    assert.deepEqual(rollbackAfter.names, safeBefore.names);
    assert.deepEqual(rollbackAfter.items, safeBefore.items, 'Restored scene snapshot differs from safe snapshot');
    assert.deepEqual((independent.items ?? independent.objects).map(i => i.name).sort(), safeBefore.names);
    return detail;
  });
} catch (e) { fatal = errorInfo(e); console.error('FATAL', JSON.stringify(fatal)); }
finally {
  phase = 'dispose';
  try { await entry.dispose(); await viewport.dispose(); } catch (e) { lifecycle.push({ cleanupError: errorInfo(e) }); }
  if (sampler && sampler.exitCode === null) {
    const closed = new Promise(resolve => sampler.once('close', resolve)); sampler.kill(); await closed;
  }
  const pids = realBlenderPids;
  const intervals = samples.slice(1).map((s, i) => s.at - samples[i].at);
  const focus = { method: 'Read-only GetForegroundWindow + GetWindowThreadProcessId, nominal 100 ms polling; no clicks or input APIs', samples: samples.length, firstAt: samples[0]?.at, lastAt: samples.at(-1)?.at, maxGapMs: intervals.length ? Math.max(...intervals) : null, blenderPids: pids, observedForegroundPids: [...new Set(samples.map(s => s.pid))], blenderForegroundSamples: samples.filter(s => pids.includes(s.pid)), phasesObserved: [...new Set(samples.map(s => s.phase))], error: focusError || null, limitation: 'Sampling cannot exclude focus changes shorter than a sample gap; UI human workflow and live DSH reload are not covered.' };
  const completed = new Date().toISOString();
  const table = [
    '| 服务端项 | 判定 | 关键证据 |', '| --- | --- | --- |',
    ...['1-pause-write-zero-side-effects', '2-resume-write', '3-paused-human-view-simulation', '4-checkpoint-rollback-safe'].map(id => {
      const c = checks.find(i => i.id === id);
      const d = c?.detail ?? (id.startsWith('3-') ? lifecycle.find(i => i.viewSimulation)?.viewSimulation : id.startsWith('4-') ? lifecycle.find(i => i.rollbackEvidence)?.rollbackEvidence : null);
      const fields = d ? { error: d.error ?? null, before: d.before, after: d.after, safe: d.safe, writeStatus: d.writeStatus, viewRevisionBefore: d.viewRevisionBefore, viewRevisionAfter: d.viewRevisionAfter, checkpointId: d.checkpoint?.checkpointId, rollbackStatus: d.rollback?.status, sceneSnapshotEqual: d.sceneSnapshotEqual } : c?.error ?? fatal;
      return `| ${id} | ${c?.verdict ?? 'BLOCKED'} | ${JSON.stringify(fields)} |`;
    }),
  ].join('\n');
  const rollbackFinding = rollbackAfter && safeBefore ? `本次明确未复现清空：安全点 ${safeBefore.count} 对象/rev${safeBefore.sceneRevision}，新增后 ${rollbackBefore.count} 对象/rev${rollbackBefore.sceneRevision}，回滚后 ${rollbackAfter.count} 对象/rev${rollbackAfter.sceneRevision}；对象完整快照恢复到安全点。注意 rollback 自身未推进 Host sceneRevision（${rollbackBefore.sceneRevision}→${rollbackAfter.sceneRevision}），本轮不修改产品行为。` : '本轮未取得完整回滚数据，不能判断场景清空是否复现。';
  const focusFinding = focus.error || !pids.length || !samples.length ? '不可判：采样或实际 Blender PID 身份证据不完整。' : focus.blenderForegroundSamples.length ? 'FAIL：采样到独立 Blender 成为前台窗口。' : `采样点未发现焦点抢占：实际 Blender PID ${pids.join(', ')}；${samples.length} 个采样，最大间隔 ${focus.maxGapMs} ms，命中 0 次。该结论不能覆盖采样间隙。`;
  const report = `# V7-W5-PANEL 服务端人机共控验证\n\n- 时间：${startedAt} — ${completed}（UTC）；独立工作区：\`${workspaceKey}\`。\n- 运行命令：\`node tests/acceptance/blender-v7-panel-control.mjs\`；Python 子进程统一 \`PYTHONDONTWRITEBYTECODE=1\`。\n- 调用生产 \`createBlenderEnvironmentEntry\` 与独立 \`createBlenderViewport\`，未访问共享实例、未点击面板、未重载真实 DSH 插件。面板 Host 路由通过同一 \`blender_control.execute\` 路径的事实来自源码检查；本次执行不证明真实面板绑定与授权链。\n- 只写本脚本与本报告；原始回执保存在下方，不写额外 evidence 文件。checkpoint 的 \`safe\` 为 label，rollback 使用该调用返回的 opaque checkpointId，不能假定 label 就是 ID。\n\n## 服务端四条结论\n\n${table}\n\n## 人类点击 UI 与 M5-01 差距\n\n**人类点击 UI：未验证。** 验收原文要求“由人类直接点击”，Agent 代点不构成该证据，本次只测独立实例服务端等价调用。\n\n| M5-01 原文断言 | 本次覆盖与缺口 |\n| --- | --- |\n| 重载真实 DSH 插件，在创作 Agent 执行任务期间 | 未验证：本脚本加载当前仓库的生产模块，不重载共享 DSH、不运行与人类并发的创作会话。 |\n| ① 人类点击暂停后 Agent 写立即 CONTROL_PAUSED 且零副作用 | 服务端拒绝、revision、完整 scene_query 快照与只读查询均实测；“人类点击”、真实面板至 Host 的链路与并发中止延迟仍需人类。串行暂停返回后立即提交，未证明已经在途的长写可被中断。 |\n| ② 人类手动转视角微调后恢复继续 | 只尝试 paused 时公开 blender_view.set 模拟；若被拒则本条 FAIL，不能由恢复前旧视角未变冒充“人类视角保留”。人类面板输入通路仍需真实点击与手动拖拽。 |\n| ③ 点击回滚上一点退回安全点 | 显式 checkpointId 服务端调用实测；“上一点”按钮自动选择与人类直接点击未验证。 |\n| 全程不抢 Windows 桌面焦点 | 下方为独立服务端批次前台 PID 采样；只对采样点可判，不能证明采样空档或未执行的人类 UI 流程。 |\n\n## 焦点抢占采样\n\n${focusFinding}\n\n\`\`\`json\n${JSON.stringify(focus, null, 2)}\n\`\`\`\n\n## B-F08 对照\n\n${rollbackFinding}\n\n本轮只探显式常规 checkpoint/rollback，没有故意触发 operator 异常自动回滚，不能推翻 B-F08 的上下文切换异常观测。\n\n## 验证命令与台本修正\n\n- 静态语法检查：运行前执行 node --check，PASS（命令成功后才会执行本脚本）。\n- 真机用例保留 FAIL，不把 CONTROL_PAUSED 的视角拒绝当成功。退出码 1 表示至少一条服务端断言失败。\n- 开发过程首轮台本 stepId 大写被 schema 拒绝；随后修正为小写。第二轮额外独立 viewport.command 读探针缺少 identity 字段，未作为产品 FAIL 结论；最终使用完整 id/targetId/generation/runtimeGeneration 协议复跑。两次台本问题都发生于独立实例，最终以下方证据为准。\n- 新报告索引未登记：本任务写入边界只允许脚本与本报告，未修改共享索引。\n\n## 结构化原始证据\n\n\`\`\`json\n${JSON.stringify({ taskId: 'V7-W5-PANEL', startedAt, completed, workspaceKey, sourceHashes, launches, checks, fatal: fatal ?? null, lifecycle, receipts, runtimeOutput }, null, 2)}\n\`\`\`\n`;
  writeFileSync(reportPath, report, 'utf8');
  console.log(JSON.stringify({ reportPath: fileURLToPath(reportPath), checks: checks.map(({ id, verdict }) => ({ id, verdict })), fatal: fatal ?? null, focus }));
  process.exitCode = fatal || checks.length !== 4 || checks.some(c => c.verdict !== 'PASS') ? 1 : 0;
}
