// Blind runner: infrastructure only. No asset geometry, material or camera recipe.
import assert from 'node:assert/strict';
import { createHash, randomUUID } from 'node:crypto';
import { constants } from 'node:fs';
import { access, mkdir, readFile, readdir, realpath, stat, writeFile } from 'node:fs/promises';
import { extname, isAbsolute, join, relative, resolve, sep } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { execFile, spawn } from 'node:child_process';
import { promisify } from 'node:util';
import { createBlenderViewport } from '../../targets/three-d/runtime.js';
import { createBlenderEnvironmentEntry } from '../../targets/three-d/environment.js';
import { createToolDisclosure } from '../../integration/tool-disclosure.js';
import { ArtifactStore } from '../../targets/three-d/spec/index.js';
import { normalizeCaptureImage } from '../../targets/three-d/spec/reference.js';

const ROOT = fileURLToPath(new URL('../../', import.meta.url));
const CORPUS = join(ROOT, 'tests/acceptance/blind-corpus');
const SHARED_PID = 42228;
const REQUIRED = ['briefId', 'assetType', 'goal', 'budgets', 'deliverables', 'acceptance', 'assumptions', 'stages'];
const GEOMETRY_KEY = /cube.?size|vert(?:ex|ices)|profile|bbox|coordinate|location|rotation|transform|roughness|metallic|base.?color|camera.?position|几何参数|顶点|坐标|剖面/i;
const CODE_TEXT = /\b(?:bpy|kit)\.|\b(?:from_pydata|lathe_profile|loft_sections|sweep_tube)\s*\(|```|\b(?:location|rotation|base_color|roughness|metallic|cubeSize|bbox)\s*[:=]|[\[(]\s*-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?/i;
const fail = (code, message) => { throw Object.assign(new Error(message), { code }); };
const errorInfo = error => ({ code: error?.code ?? error?.name ?? 'ERROR', message: error?.message ?? String(error) });
const rel = path => relative(ROOT, path).split(sep).join('/');
const hash = bytes => createHash('sha256').update(bytes).digest('hex');

/** Closed natural-language shape: no arbitrary objects, numeric leaves or executable recipes. */
export function validateBrief(brief) {
  function guard(value, path = '$') {
    if (typeof value === 'string') {
      if (!value.trim()) fail('BRIEF_INVALID', `${path}: text must not be empty`);
      if (CODE_TEXT.test(value)) fail('BRIEF_GEOMETRY_FORBIDDEN', `${path}: code, numeric tuples and parameter assignments are forbidden`);
    } else if (Array.isArray(value)) {
      if (!value.length) fail('BRIEF_INVALID', `${path}: list must not be empty`);
      value.forEach((item, index) => guard(item, `${path}[${index}]`));
    } else if (value && typeof value === 'object') {
      for (const [key, item] of Object.entries(value)) {
        if (GEOMETRY_KEY.test(key)) fail('BRIEF_GEOMETRY_FORBIDDEN', `${path}.${key}: geometry/material/camera parameters are forbidden`);
        guard(item, `${path}.${key}`);
      }
    } else fail('BRIEF_INVALID', `${path}: only natural-language strings and lists are allowed`);
  }
  guard(brief);
  if (!brief || Array.isArray(brief) || typeof brief !== 'object') fail('BRIEF_INVALID', 'Brief must be an object');
  if (Object.keys(brief).length !== REQUIRED.length || REQUIRED.some(key => !Object.hasOwn(brief, key))) {
    fail('BRIEF_INVALID', `Brief keys must be exactly: ${REQUIRED.join(', ')}`);
  }
  for (const key of ['briefId', 'assetType', 'goal']) if (typeof brief[key] !== 'string') fail('BRIEF_INVALID', `${key} must be text`);
  for (const key of ['budgets', 'deliverables', 'acceptance', 'assumptions']) {
    if (!Array.isArray(brief[key]) || brief[key].some(item => typeof item !== 'string')) fail('BRIEF_INVALID', `${key} must be a list of natural-language text`);
  }
  if (!/^[A-Za-z][A-Za-z0-9_-]*$/.test(brief.briefId)) fail('BRIEF_INVALID', 'briefId must be a safe textual identifier');
  if (!Array.isArray(brief.stages)) fail('BRIEF_INVALID', 'stages must be a list');
  for (const stage of brief.stages) {
    if (!stage || Array.isArray(stage) || typeof stage !== 'object') fail('BRIEF_INVALID', 'Each stage must be an object');
    const keys = ['stageId', 'needs', 'systemIds', 'checks'];
    if (Object.keys(stage).length !== keys.length || keys.some(key => !Object.hasOwn(stage, key))) fail('BRIEF_INVALID', 'Stage keys must be stageId, needs, systemIds, checks');
    if (typeof stage.stageId !== 'string') fail('BRIEF_INVALID', 'stageId must be text');
    for (const key of keys.slice(1)) if (!Array.isArray(stage[key]) || stage[key].some(item => typeof item !== 'string')) fail('BRIEF_INVALID', `${key} must contain text only`);
  }
  return brief;
}

/** No generated substitute, extension fallback, outside-workspace path or undecodable file. */
export async function validateReferenceImage(referenceImagePath) {
  if (typeof referenceImagePath !== 'string' || !referenceImagePath.trim()) fail('REFERENCE_REQUIRED', 'A readable real product PNG/JPEG inside the workspace is required; no substitute is generated.');
  const requested = resolve(ROOT, referenceImagePath);
  let canonical;
  try { canonical = await realpath(requested); await access(canonical, constants.R_OK); }
  catch (error) { fail('REFERENCE_NOT_READABLE', `Reference image is missing or unreadable: ${referenceImagePath} (${error.code})`); }
  const root = await realpath(ROOT);
  const inside = relative(root, canonical);
  if (inside === '..' || inside.startsWith(`..${sep}`) || isAbsolute(inside)) fail('REFERENCE_OUTSIDE_WORKSPACE', 'Reference image must resolve inside the workspace');
  const extension = extname(canonical).toLowerCase();
  if (!['.png', '.jpg', '.jpeg'].includes(extension)) fail('REFERENCE_FORMAT_UNSUPPORTED', 'Reference image must be a real PNG or JPEG; no substitute is generated.');
  const info = await stat(canonical);
  if (!info.isFile() || info.size > 32 * 1024 * 1024) fail('REFERENCE_INVALID', 'Reference must be a regular image file no larger than 32 MiB');
  const bytes = await readFile(canonical);
  const png = bytes.subarray(0, 8).toString('hex') === '89504e470d0a1a0a';
  const jpeg = bytes[0] === 0xff && bytes[1] === 0xd8;
  if ((extension === '.png' && !png) || (extension !== '.png' && !jpeg)) fail('REFERENCE_FORMAT_UNSUPPORTED', 'Reference extension and image signature disagree');
  let decoded;
  // Decode pixels while preserving encoded color metadata; do not claim reference color calibration.
  try { decoded = normalizeCaptureImage(bytes); }
  catch (error) { fail('REFERENCE_DECODE_FAILED', `Reference cannot be decoded; no substitute is generated: ${error.message}`); }
  return { path: rel(canonical), sha256: hash(bytes), widthPx: decoded.widthPx, heightPx: decoded.heightPx, provenance: 'externally supplied; realism and licensing require human review' };
}

async function readSkills() {
  const base = join(ROOT, 'skills/blender-director');
  const files = [];
  async function visit(directory) {
    for (const item of await readdir(directory, { withFileTypes: true })) {
      if (item.isDirectory()) await visit(join(directory, item.name));
      else if (item.isFile() && /\.(md|json)$/.test(item.name)) {
        const path = join(directory, item.name);
        files.push({ path: rel(path), text: await readFile(path, 'utf8') });
      }
    }
  }
  await visit(base);
  return files.sort((a, b) => a.path.localeCompare(b.path));
}

export async function createBlindContext({ brief, referenceImagePath, toolBudget = 80, timeoutMs = 180000 }) {
  validateBrief(brief);
  for (const [key, value] of Object.entries({ toolBudget, timeoutMs })) if (!Number.isSafeInteger(value) || value < 1) fail('BUDGET_INVALID', `${key} must be a positive safe integer`);
  const referenceRequired = brief.briefId.toUpperCase() === 'A' || brief.assetType === '参考图多部件英雄道具';
  const reference = referenceImagePath ? await validateReferenceImage(referenceImagePath) : null;
  return {
    protocol: 'V7 blind creative benchmark', brief: structuredClone(brief),
    skills: await readSkills(), reference,
    preconditions: { referenceRequired, readyForCreativeRun: !referenceRequired || !!reference, blockers: referenceRequired && !reference ? ['REFERENCE_REQUIRED: A 缺少真实多部件产品参考图；不得使用 logo 或程序生成的几何图替代。'] : [] },
    toolBudget, timeoutMs,
    instructions: '从空白工程开始；只按 Brief、参考图及 skills 自主创作。所有场景写入必须通过 invoke 调用真实 blender_* 工具。不得将基础设施 smoke 视为作品验收。',
  };
}

/** The creative executor receives context plus invoke; it owns all creative decisions. */
export async function createBlindSession(options) {
  const context = await createBlindContext(options);
  if (!context.preconditions.readyForCreativeRun) fail('REFERENCE_REQUIRED', context.preconditions.blockers[0]);
  const began = Date.now();
  const run = `${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}-${randomUUID().slice(0, 8)}`;
  const runDir = join(ROOT, 'output/blender-v7/blind', run);
  await mkdir(runDir, { recursive: true });
  await writeFile(join(runDir, 'context.json'), JSON.stringify(context, null, 2));
  const workspaceKey = `v7-blind-${run}`;
  const identity = { workspaceKey, workspaceRoot: ROOT, workspaceId: workspaceKey, owner: workspaceKey };
  const launches = [], steps = [];
  const telemetry = { toolCalls: 0, failures: 0, retries: 0, selfRepairRounds: 0, wallMs: 0, verifySummary: { calls: 0, pass: 0, fail: 0, inconclusive: 0, notRun: true } };
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(Object.assign(new Error('Blind session deadline exceeded'), { code: 'BLIND_TIMEOUT' })), context.timeoutMs);
  timer.unref();
  let live, closed = false, paused = false, pendingRepair = false, previousFailure = null, finishing, phase = 'initialization';
  const viewport = createBlenderViewport({
    blenderExecutable: process.env.DSH_UI_TESTING_BLENDER || 'D:/Blender 5.3/blender.exe',
    workspaceRoot: ROOT, commandTimeoutMs: Math.min(context.timeoutMs, 90000),
    spawnProcess(executable, args, spawnOptions) {
      assert.ok(!args.includes('--background'), 'Real independent GUI instance required');
      const child = spawn(executable, args, spawnOptions);
      launches.push({ executable, args, pid: child.pid, exited: false });
      child.once('exit', (code, signal) => Object.assign(launches.find(item => item.pid === child.pid), { exited: true, code, signal }));
      return child;
    },
  });
  const artifactStore = new ArtifactStore({ rootDir: join(runDir, 'artifacts'), authorize: request => request.authorizeStore?.(request) ?? false });
  const executorIdentity = { id: workspaceKey };
  const disclosure = createToolDisclosure({
    snapshotForAgent: () => ({ environment: 'three-d', provider: 'blender' }),
    environmentAdmitted: (_agent, name) => name.startsWith('blender_'),
    scopeVisible: (_agent, name) => name.startsWith('blender_'),
  });
  const entry = createBlenderEnvironmentEntry({ viewport, artifactStore, getDisclosure: () => disclosure, resolveContext: async () => identity });
  const tools = new Map(entry.tools.map(tool => [tool.name, tool]));
  const environment = { workspaceKey, launches, processes: [], bootstrap: null, blenderVersion: null, launcherPid: null };
  function assertPrivate() {
    const pid = viewport.status(workspaceKey)?.pid;
    if (pid === SHARED_PID) fail('SHARED_INSTANCE_FORBIDDEN', 'Refusing the shared Blender PID');
  }
  async function invoke(tool, args = {}) {
    const seq = steps.length + 1;
    const started = Date.now();
    const action = args.action ?? args.kind ?? 'status';
    const row = { seq, tool, action, ok: false, durationMs: 0 };
    const step = { ...row, phase, args: structuredClone(args) };
    steps.push(step);
    const fingerprint = JSON.stringify([tool, args]);
    if (previousFailure === fingerprint) telemetry.retries++;
    try {
      if (closed) fail('SESSION_CLOSED', 'Blind session is closed');
      abort.signal.throwIfAborted();
      if (telemetry.toolCalls >= context.toolBudget) fail('TOOL_BUDGET_EXCEEDED', 'Blind tool-call budget exhausted');
      telemetry.toolCalls++;
      assertPrivate();
      if (!tools.has(tool)) fail('TOOL_UNKNOWN', `Unknown real Blender tool: ${tool}`);
      const needsLive = !['blender_capabilities', 'blender_tools', 'blender_job'].includes(tool) && !(tool === 'blender_project' && args.action === 'list');
      // Session binding is infrastructure, never part of the creative input.
      const boundArgs = needsLive && live ? { ...args, ...live } : args;
      const value = await tools.get(tool).execute(boundArgs, { signal: abort.signal, agent: executorIdentity });
      if (value?.ok !== true) fail(value?.error?.code ?? 'TOOL_FAILED', value?.error?.message ?? 'Tool returned no successful envelope');
      row.ok = true;
      if (value.data?.sceneRevision !== undefined) row.sceneRevision = value.data.sceneRevision;
      step.result = value;
      if (phase === 'execution' && value.effectState === 'committed' && pendingRepair) { telemetry.selfRepairRounds++; pendingRepair = false; }
      previousFailure = null;
      if (tool === 'blender_verify') {
        telemetry.verifySummary.calls++; telemetry.verifySummary.notRun = false;
        const assertions = value.data?.assertions ?? value.data?.report?.assertions ?? [];
        for (const assertion of assertions) {
          const status = String(assertion.status).toLowerCase();
          if (status === 'pass' || status === 'fail') telemetry.verifySummary[status]++;
          else telemetry.verifySummary.inconclusive++;
        }
        if (!assertions.length) telemetry.verifySummary.inconclusive++;
      }
      return value;
    } catch (error) {
      row.errorCode = error.code ?? error.name;
      step.error = errorInfo(error);
      telemetry.failures++; previousFailure = fingerprint;
      if (!['TOOL_BUDGET_EXCEEDED', 'SESSION_CLOSED'].includes(row.errorCode)) pendingRepair = true;
      if (row.errorCode === 'CONTROL_PAUSED') paused = true;
      throw error;
    } finally {
      row.durationMs = Date.now() - started;
      Object.assign(step, row);
      telemetry.wallMs = Date.now() - began;
      await writeFile(join(runDir, `step-${seq}.json`), JSON.stringify(step, null, 2));
    }
  }
  const report = { taskId: 'V7-W3-BLIND', briefId: context.brief.briefId, mode: 'infrastructure-smoke', creativeAcceptance: 'NOT_RUN', environment, telemetry, steps, cleanup: { leftovers: ['session still open'] } };
  async function finish(failure) {
    if (finishing) return finishing;
    phase = 'cleanup';
    finishing = (async () => {
      if (failure) report.failure = errorInfo(failure);
      const leftovers = [];
      if (!paused && !abort.signal.aborted && live && telemetry.toolCalls + 2 <= context.toolBudget) {
        try {
          await invoke('blender_project', { action: 'new', keepDefaultObjects: false });
          const clean = await invoke('blender_scene_query', { action: 'query', kind: 'scene', includeUnmanaged: true });
          leftovers.push(...clean.data.items.map(item => `scene:${item.name}`));
          report.cleanup.sceneReset = clean.data.items.length === 0;
        } catch (error) { report.cleanup.sceneResetError = errorInfo(error); }
      }
      clearTimeout(timer);
      try { disclosure.dispose(); await entry.dispose(); await viewport.dispose(); }
      catch (error) { leftovers.push(`dispose:${error.message}`); }
      const ownedPids = new Set([...launches.map(item => item.pid), ...environment.processes.map(item => item.pid)]);
      for (const pid of ownedPids) {
        if (!pid) { leftovers.push('launcher:no PID'); continue; }
        try { process.kill(pid, 0); leftovers.push(`pid:${pid}`); }
        catch (error) { if (error.code !== 'ESRCH') leftovers.push(`pid-unverified:${pid}:${error.code}`); }
      }
      report.cleanup.processesChecked = [...ownedPids];
      closed = true;
      telemetry.wallMs = Date.now() - began;
      report.cleanup.leftovers = leftovers;
      report.status = !report.failure && !leftovers.length && !report.cleanup.sceneResetError ? 'PASS' : 'FAIL';
      await writeFile(join(runDir, 'report.json'), JSON.stringify(report, null, 2));
      return report;
    })();
    return finishing;
  }
  try {
    // hello is transport bootstrap only; creative calls below use real blender_* tools.
    environment.bootstrap = await viewport.command({ id: `blind-bootstrap-${run}`, targetId: workspaceKey, generation: 1, op: 'hello', payload: {} }, abort.signal, workspaceKey);
    environment.blenderVersion = environment.bootstrap.version;
    environment.launcherPid = viewport.status(workspaceKey).pid;
    assertPrivate();
    if (process.platform === 'win32') {
      assert.ok(Number.isSafeInteger(environment.launcherPid));
      const script = `@(Get-CimInstance Win32_Process -Filter 'ParentProcessId = ${environment.launcherPid}' | Select-Object @{n='pid';e={$_.ProcessId}},@{n='parentPid';e={$_.ParentProcessId}},@{n='name';e={$_.Name}}) | ConvertTo-Json -Compress`;
      const { stdout } = await promisify(execFile)('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', script], { windowsHide: true, timeout: 15000 });
      environment.processes = [JSON.parse(stdout.trim())].flat();
      assert.ok(environment.processes.some(item => item.name.toLowerCase() === 'blender.exe'), 'Real Blender GUI child must be observed');
      assert.ok(environment.processes.every(item => item.pid !== SHARED_PID), 'Shared Blender must never be part of this session');
    }
    assert.equal(environment.blenderVersion, '5.3.0', 'V7 requires Blender 5.3.0');
    const listing = await invoke('blender_project', { action: 'list' });
    live = listing.data.projects[0]?.live;
    if (!live) fail('TARGET_NOT_BOUND', 'Independent Blender target is not bound');
    await invoke('blender_project', { action: 'new', keepDefaultObjects: false });
    const empty = await invoke('blender_scene_query', { action: 'query', kind: 'scene', includeUnmanaged: true });
    assert.deepEqual(empty.data.items, [], 'Creative executor must start with an empty project');
    report.emptyProjectObserved = true;
    phase = 'execution';
    return { invoke, telemetry, steps, context, finish, reportPath: join(runDir, 'report.json') };
  } catch (error) { await finish(error); error.reportPath = join(runDir, 'report.json'); throw error; }
}

/** Deliberately no artwork: prove write + query + collection readback, without geometry. */
export async function runMinimalExecutor({ invoke, context }) {
  assert.ok(context.skills.some(item => item.path.endsWith('/SKILL.md')));
  await invoke('blender_tools', { action: 'activate', groups: ['project', 'scene'] });
  const script = code => invoke('blender_scene_apply', {
    action: 'apply', mode: 'apply', ops: [{ opId: 'script.exec', opVersion: 1, stepId: 'blind_transport_probe', args: { code } }],
  });
  await script("collection = bpy.data.collections.new('BlindTransportProbe')\nbpy.context.scene.collection.children.link(collection)");
  const query = await invoke('blender_scene_query', { action: 'query', kind: 'scene', includeUnmanaged: true });
  assert.deepEqual(query.data.items, [], 'Empty collection must not introduce geometry');
  // scene_query enumerates objects, so independently assert the collection really exists.
  await script("collection = bpy.data.collections.get('BlindTransportProbe')\nassert collection is not None\nassert len(collection.objects) == 0");
  return { executor: 'minimal transport probe', collectionReadback: true, creativeAcceptance: 'NOT_RUN' };
}

export async function runValidatorSelfTest() {
  const valid = validateBrief(JSON.parse(await readFile(join(CORPUS, 'B/brief.json'), 'utf8')));
  const invalid = JSON.parse(await readFile(join(CORPUS, 'invalid-geometry.json'), 'utf8'));
  const negatives = JSON.parse(await readFile(join(CORPUS, 'negative-cases.json'), 'utf8'));
  const cases = [
    { name: 'required cubeSize negative fixture', value: invalid },
    { name: 'cubeSize added to otherwise valid brief', value: { ...valid, ...invalid } },
    ...negatives.map(item => ({ name: item.name, value: { ...valid, [item.field]: item.value } })),
  ];
  const results = [];
  for (const item of cases) {
    assert.throws(() => validateBrief(item.value), error => error.code === 'BRIEF_GEOMETRY_FORBIDDEN', item.name);
    results.push({ name: item.name, rejected: true, code: 'BRIEF_GEOMETRY_FORBIDDEN' });
  }
  await assert.rejects(validateReferenceImage('tests/acceptance/blind-corpus/A/missing.png'), { code: 'REFERENCE_NOT_READABLE' });
  await assert.rejects(validateReferenceImage('tests/acceptance/blind-corpus/A/brief.json'), { code: 'REFERENCE_FORMAT_UNSUPPORTED' });
  return { status: 'PASS', geometryNegatives: results, referenceNegatives: ['REFERENCE_NOT_READABLE', 'REFERENCE_FORMAT_UNSUPPORTED'] };
}

async function main() {
  const options = Object.fromEntries(process.argv.slice(2).map(arg => { const split = arg.indexOf('='); return split < 0 ? [arg, true] : [arg.slice(0, split), arg.slice(split + 1)]; }));
  const allowed = ['--brief', '--dry-run', '--self-test', '--reference', '--tool-budget', '--timeout-ms'];
  for (const key of Object.keys(options)) if (!allowed.includes(key)) fail('CLI_INVALID', `Unknown option: ${key}`);
  if (options['--self-test']) { console.log(JSON.stringify(await runValidatorSelfTest(), null, 2)); return; }
  const briefId = String(options['--brief'] ?? 'B').toUpperCase();
  if (!['A', 'B', 'C'].includes(briefId)) fail('BRIEF_INVALID', 'Select --brief=A, --brief=B or --brief=C');
  const brief = JSON.parse(await readFile(join(CORPUS, briefId, 'brief.json'), 'utf8'));
  const input = { brief, referenceImagePath: options['--reference'], toolBudget: Number(options['--tool-budget'] ?? 80), timeoutMs: Number(options['--timeout-ms'] ?? 180000) };
  if (options['--dry-run']) {
    console.log(JSON.stringify({ taskId: 'V7-W3-BLIND', dryRun: true, sceneCreated: false, context: await createBlindContext(input) }, null, 2));
    return;
  }
  const session = await createBlindSession(input);
  let failure;
  try { await runMinimalExecutor(session); }
  catch (error) { failure = error; }
  const report = await session.finish(failure);
  console.log(JSON.stringify({ reportPath: rel(session.reportPath), ...report }, null, 2));
  if (report.status !== 'PASS') process.exitCode = 1;
}
if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href === import.meta.url) {
  main().catch(error => { console.error(JSON.stringify({ taskId: 'V7-W3-BLIND', error: errorInfo(error), reportPath: error.reportPath ? rel(error.reportPath) : null })); process.exitCode = 1; });
}
