/**
 * Runtime diagnostics streamed as NDJSON. The Host checks registration and adapter resolution,
 * then verifies transport, dependencies and the target through the selected environment.
 * Observe never starts a target. Start uses the runtime's normal launch path.
 * The request accepts environment, optional legacy provider, mode and requestId.
 *
 *   - `durationMs` comes from the Host monotonic clock; a stage that did not run reports `null`.
 *   - `seq` is unique and strictly increasing for the whole run.
 *   - five-state (`PASS|WARN|FAIL|SKIPPED|UNKNOWN`) is kept separate from `phase`.
 */

import { createHash } from 'node:crypto';

import { ENVIRONMENTS, KNOWN_ENVIRONMENTS } from '../core/index.js';

const NDJSON = 'application/x-ndjson; charset=utf-8';
const STAGE_BUDGET_MS = { 1: 3000, 2: 2000, 3: 3000, 4: 2000, 5: 5000 };
const RUN_BUDGET_MS = 30000;
const START_BUDGET_MS = 15000;
const BODY_KEYS = new Set(['provider', 'mode', 'requestId', 'environment']);
/**
 * Hard ceilings for the read-only capability probes. They are exported so the acceptance suite can
 * assert the rejection paths directly: `POST /diagnose` takes no probe arguments, so an out-of-range
 * parameter can only be exercised against this validator.
 */
export const PROBE_LIMITS = Object.freeze({
  snapshotMaxNodes: 100,
  computedStyleMaxProperties: 5,
  networkMaxLimit: 10,
  computedStyleSelectors: Object.freeze(['body', 'html']),
  probeBudgetMs: 8000,
  probeTimeoutMs: 3000,
});

/**
 * Validate one dispatcher call. Returns `{ ok: true, value }` with the *narrowed* arguments, or
 * `{ ok: false, reason }`. Anything outside the read-only allow-list is rejected, never silently
 * widened: these probes must not click, type, navigate or start a capture session.
 */
export function validateProbeArgs(tool, args) {
  const input = args && typeof args === 'object' && !Array.isArray(args) ? args : null;
  const keys = input ? Object.keys(input) : [];
  const onlyKeys = (allowed) => keys.filter((key) => !allowed.includes(key));
  if (tool === 'browser_capabilities') {
    if (keys.length) return { ok: false, reason: 'browser_capabilities 不接受参数：' + keys.join(',') };
    return { ok: true, value: {} };
  }
  if (tool === 'browser_eval') {
    if (!input || input.expression !== '1') return { ok: false, reason: 'browser_eval 只允许只读表达式 \'1\'' };
    if (onlyKeys(['expression']).length) return { ok: false, reason: 'browser_eval 不接受额外参数' };
    return { ok: true, value: { expression: '1' } };
  }
  if (tool === 'browser_snapshot') {
    if (!input) return { ok: true, value: { maxNodes: 50 } };
    const extra = onlyKeys(['maxNodes']);
    if (extra.length) return { ok: false, reason: 'browser_snapshot 不接受参数：' + extra.join(',') };
    const maxNodes = input.maxNodes === undefined ? 50 : input.maxNodes;
    if (!Number.isInteger(maxNodes) || maxNodes < 1 || maxNodes > PROBE_LIMITS.snapshotMaxNodes) {
      return { ok: false, reason: 'maxNodes 必须是 1..' + PROBE_LIMITS.snapshotMaxNodes + ' 的整数' };
    }
    return { ok: true, value: { maxNodes } };
  }
  if (tool === 'browser_screenshot') {
    if (!input) return { ok: true, value: {} };
    if (keys.length) return { ok: false, reason: 'browser_screenshot 只允许空参数（拒绝 ' + keys.join(',') + '：不落盘、不裁剪、不改比例）' };
    return { ok: true, value: {} };
  }
  if (tool === 'browser_computed_style') {
    if (!input) return { ok: false, reason: 'browser_computed_style 需要 selector 与 properties' };
    const extra = onlyKeys(['selector', 'properties']);
    if (extra.length) return { ok: false, reason: 'browser_computed_style 不接受参数：' + extra.join(',') };
    if (!PROBE_LIMITS.computedStyleSelectors.includes(input.selector)) {
      return { ok: false, reason: 'selector 只允许 ' + PROBE_LIMITS.computedStyleSelectors.join('/') + '，收到 ' + String(input.selector) };
    }
    const properties = input.properties;
    if (!Array.isArray(properties) || properties.length < 1 || properties.length > PROBE_LIMITS.computedStyleMaxProperties) {
      return { ok: false, reason: 'properties 必须是长度 1..' + PROBE_LIMITS.computedStyleMaxProperties + ' 的数组' };
    }
    if (!properties.every((name) => typeof name === 'string' && /^[a-zA-Z-]{1,40}$/.test(name))) {
      return { ok: false, reason: 'properties 只能是 CSS 属性名' };
    }
    return { ok: true, value: { selector: input.selector, properties: properties.slice(0, PROBE_LIMITS.computedStyleMaxProperties) } };
  }
  if (tool === 'browser_network') {
    if (!input) return { ok: true, value: { limit: 5 } };
    const extra = onlyKeys(['limit']);
    if (extra.length) return { ok: false, reason: 'browser_network 只接受 limit（不启动采集）：' + extra.join(',') };
    const limit = input.limit === undefined ? 5 : input.limit;
    if (!Number.isInteger(limit) || limit < 1 || limit > PROBE_LIMITS.networkMaxLimit) {
      return { ok: false, reason: 'limit 必须是 1..' + PROBE_LIMITS.networkMaxLimit + ' 的整数' };
    }
    return { ok: true, value: { limit } };
  }
  return { ok: false, reason: '诊断调度器不支持该操作：' + String(tool) };
}

/** The only operations this dispatcher may run. Everything else is refused above. */
/**
 * Fallback dispatch whitelist (plan §HTTP、WS 与诊断).
 *
 * The authoritative list is what the resolved environment *declares*
 * (`entry.diagnostics.allowedTools`); this map only keeps the historical behaviour for a host whose
 * environment registers no diagnostics block at all.
 */
const DISPATCHER_ALLOWED = new Map([
  ['browser_capabilities', true],
  ['browser_eval', true],
  ['browser_snapshot', true],
  ['browser_screenshot', true],
  ['browser_computed_style', true],
  ['browser_network', true],
]);

/** The environment this diagnostic run is about (the snapshot is authoritative). */
function environmentIdFor(ctx) {
  // 诊断针对的是"要诊断的那个环境"，不是面板当前的视图：设置页会显式给出 environment。
  const target = ctx?.targetEnvironment;
  if (typeof target === 'string' && target) return target;
  const id = ctx?.snapshot?.environment;
  return typeof id === 'string' && id ? id : 'web';
}

/** The probes an environment declares, or `null` when the host wired no diagnostics at all. */
function declaredProbes(environments, environmentId) {
  if (!environments || typeof environments.entry !== 'function') return null;
  const entry = environments.entry(environmentId);
  if (!entry) return null;
  const probes = Array.isArray(entry.diagnostics?.probes) ? entry.diagnostics.probes : [];
  return { entry, probes };
}

export function createDiagnose(deps) {
  const {
    log, crossEnvironment, registry, readJson, sendJson, nowMonoMs,
    resolveProviderExecutable, toolDefinitions, randomUUID, webProviderSupport,
  } = deps;
  const mono = typeof nowMonoMs === 'function' ? nowMonoMs : () => Number(process.hrtime.bigint()) / 1e6;
  const wall = () => Date.now();

  const fail = (res, status, code, message) => {
    sendJson(res, status, { ok: false, code, error: message });
    return true;
  };

  /** Five-state helpers ---------------------------------------------------------------- */
  const STAGE_IDS = ['1', '2', '3', '4', '5'];
  const REQUIRED_STAGES = new Set(['1', '2', '3', '4', '5']);

  function handleHttp(req, res, options = {}) {
    const { action, scopeRequest, scoped, requestRejection, rejectUi, resolveScopeRequest } = options;
    if (action !== '/diagnose') return false;
    if (req.method !== 'POST') return fail(res, 405, 'UNSUPPORTED', '只支持 POST /diagnose');
    // Scoped GUI only. `index.js` already ran the strict owner-only gate for scoped requests, so
    // reaching here with `scoped === false` means a legacy/unscoped caller.
    if (!scoped) {
      if (typeof rejectUi === 'function') { rejectUi(res, 401); return true; }
      return fail(res, 401, 'UNSUPPORTED', '需要已认证且已绑定的 GUI 会话');
    }
    run(req, res, { scopeRequest, resolveScopeRequest }).catch((error) => {
      log('ui-testing diagnose failed: ' + String((error && error.stack) || error));
      try { if (!res.headersSent) fail(res, 500, 'INTERNAL', '诊断执行失败'); else res.end(); } catch { /* ignore */ }
    }).catch(() => {});
    return true;
  }

  /**
   * The identity a probe runs as.
   *
   * Page groups are keyed by (workspace, provider, team root), so a synthetic actor derived from the
   * *workspace* id lands in a different group than the page this run froze and every probe answers
   * `TAB_NOT_FOUND`. A probe therefore runs as the **owner of the page it inspects**: the frozen
   * entry records exactly that (`ownerSessionId`, falling back to `rootSessionId`). The cwd is kept
   * from the resolved scope so admission and the config snapshot still resolve the same workspace.
   *
   * This is not "the diagnostician borrows somebody's identity": see `diagnosticPrincipalFor()` in
   * index.js — the probe set is fixed, read-only, and the scope came from this panel's own
   * authenticated resolution.
   */
  function dispatchAgentFor(ctx) {
    const owner = ctx.entry?.ownership?.ownerSessionId || ctx.entry?.rootSessionId || null;
    if (!owner) return ctx.agent;
    return { ...(ctx.agent || {}), id: String(owner) };
  }

  /** A tool dispatch restricted to this contract's fixed operations, through the real handler. */
  async function dispatch(ctx, tool, args, signal) {
    const declaredEntry = deps.environments?.entry?.(environmentIdFor(ctx)) ?? null;
    const declaredAllowed = Array.isArray(declaredEntry?.diagnostics?.allowedTools)
      ? declaredEntry.diagnostics.allowedTools
      : null;
    if (declaredAllowed ? !declaredAllowed.includes(tool) : !DISPATCHER_ALLOWED.has(tool)) {
      throw Object.assign(new Error('诊断调度器不支持该操作：' + tool), { code: 'UNSUPPORTED' });
    }
    const validated = validateProbeArgs(tool, args);
    if (!validated.ok) {
      throw Object.assign(new Error(validated.reason), { code: 'INVALID_ARGUMENT' });
    }
    const guarded = validated.value;
    const entry = toolDefinitions.get(tool);
    if (!entry || !entry.definition || typeof entry.definition.execute !== 'function') {
      throw Object.assign(new Error('工具未注册：' + tool), { code: 'TOOL_NOT_FOUND' });
    }
    const startedAt = mono();
    const value = await entry.definition.execute(guarded, {
      agent: dispatchAgentFor(ctx),
      runtime: ctx.runtime,
      signal,
      // The diagnose run already froze the scope and the runtime it inspected; re-resolving would
      // create a second runtime for the same workspace (or fail for an unassigned scope).
      diagnosticScope: { resolved: ctx.resolved, entry: ctx.entry },
    });
    const call = {
      tool,
      ok: true,
      startedAt: wall(),
      durationMs: Math.round((mono() - startedAt) * 1000) / 1000,
      provider: ctx.provider,
      response: summarise(value),
    };
    ctx.actualCalls.push(call);
    return { value, call };
  }

  /** Bounded structural summary of a tool value (never the whole payload). */
  function summarise(value) {
    if (!value || typeof value !== 'object') return { type: typeof value };
    const out = { keys: Object.keys(value).slice(0, 12) };
    if (typeof value.ok === 'boolean') out.ok = value.ok;
    if (typeof value.value === 'number' || typeof value.value === 'string') out.value = value.value;
    if (value.result && typeof value.result === 'object') {
      out.result = {};
      if (typeof value.result.type === 'string') out.result.type = value.result.type;
      if (typeof value.result.value === 'number' || typeof value.result.value === 'string') out.result.value = value.result.value;
      if (typeof value.result.description === 'string') out.result.description = value.result.description.slice(0, 120);
    }
    if (typeof value.tool === 'string') out.tool = value.tool;
    if (Array.isArray(value.capabilities)) out.capabilities = value.capabilities.length;
    return out;
  }

  async function run(req, res, { scopeRequest, resolveScopeRequest }) {
    const startedMono = mono();
    const startedAt = wall();
    const runId = randomUUID();
    let seq = 0;
    const nextSeq = () => { seq += 1; return seq; };

    // --- body validation (before any side effect) -------------------------------------
    let body = {};
    try { body = await readJson(req); } catch { body = null; }
    if (!body || typeof body !== 'object' || Array.isArray(body)) {
      return fail(res, 400, 'INVALID_ARGUMENT', 'body 必须是对象');
    }
    const keys = Object.keys(body);
    const extra = keys.filter((key) => !BODY_KEYS.has(key));
    if (extra.length) {
      return fail(res, 400, 'INVALID_ARGUMENT', 'body 只允许 {environment?, provider?, mode, requestId}，不接受 ' + extra.join(','));
    }
    const mode = body.mode === 'start' ? 'start' : 'observe';
    if (body.mode !== undefined && body.mode !== 'observe' && body.mode !== 'start') {
      return fail(res, 400, 'INVALID_ARGUMENT', 'mode 必须是 observe|start');
    }
    if (body.provider !== undefined && (typeof body.provider !== 'string' || !body.provider)) {
      return fail(res, 400, 'INVALID_ARGUMENT', 'provider 必须是非空字符串');
    }
    if (body.environment !== undefined && (typeof body.environment !== 'string'
        || !Object.hasOwn(KNOWN_ENVIRONMENTS, body.environment) || KNOWN_ENVIRONMENTS[body.environment].kind === 'view')) {
      return fail(res, 400, 'INVALID_ARGUMENT', '目标环境无效');
    }
    const requestId = typeof body.requestId === 'string' ? body.requestId.slice(0, 128) : null;

    // --- scope freeze -----------------------------------------------------------------
    let resolved = null;
    let scopeFail = null;
    try {
      resolved = await resolveScopeRequest(scopeRequest);
    } catch (error) {
      scopeFail = String((error && error.message) || error);
    }
    if (res.destroyed) return;
    const scope = resolved ? resolved.scope : null;

    res.writeHead(200, {
      'content-type': NDJSON,
      'cache-control': 'no-store',
      'x-accel-buffering': 'no',
      connection: 'keep-alive',
    });
    let closed = false;
    let cancelled = false;
    const runAbort = new AbortController();
    // Only a close *before* we finished writing means the client went away: `req.on('close')`
    // fires as soon as the request body is consumed, which would cancel every run immediately.
    const onClose = () => {
      if (!res.writableEnded) {
        closed = true;
        cancelled = true;
        runAbort.abort();
      }
    };
    res.on('close', onClose);
    res.on('error', onClose);
    const emit = (event) => {
      if (closed || res.writableEnded || res.destroyed) { closed = true; return null; }
      const payload = JSON.stringify({ ...event, seq: nextSeq() });
      try { res.write(payload + '\n'); } catch { closed = true; }
      return payload;
    };

    // Scope could not be resolved: the whole run is UNKNOWN. We never guess with `recent`.
    if (!resolved) {
      emit({ type: 'run-start', runId, provider: body.provider || null, mode, scope: null, configRevision: null, startedAt });
      emit({
        type: 'run-end', runId, finishedAt: wall(),
        overall: { status: 'UNKNOWN', reason: 'scope-unresolved' },
        stages: { ...STAGE_IDS.reduce((acc, id) => ({ ...acc, [id]: { stageId: id, status: 'UNKNOWN', reason: 'scope-unresolved', blockedBy: null, durationMs: null } }), {}) },
        axes: {},
        actualCalls: [],
        sideEffects: [],
        error: scopeFail,
        requestId,
      });
      try { res.end(); } catch { /* ignore */ }
      return;
    }

    const config = crossEnvironment.configStore.getConfig();
    const configRevision = typeof config.revision === 'number' ? config.revision : null;
    // 目标环境：设置页给的 environment > 快照里的环境（除非它是空态视图）> web。
    // 视图选择只决定面板显示什么，它不该让"诊断 web / 诊断 3D"变成一个无环境的运行。
    const requestedEnvironment = typeof body.environment === 'string' ? body.environment : null;
    const scopedSnapshot = crossEnvironment.snapshotForScope(scope);
    const targetEnvironment = (() => {
      if (requestedEnvironment) return requestedEnvironment;
      const current = scopedSnapshot.environment;
      return current && current !== ENVIRONMENTS.DEFAULT ? current : ENVIRONMENTS.WEB;
    })();
    // 用目标环境重建快照：阶段 2 的适配器解析、阶段 5 的只读探针都按它判定。
    const snapshot = targetEnvironment === scopedSnapshot.environment
      ? scopedSnapshot
      : crossEnvironment.snapshotForScope({ ...scope, environment: targetEnvironment });
    const environmentEntry = deps.environments?.entry(targetEnvironment);
    const isWeb = targetEnvironment === ENVIRONMENTS.WEB;
    const provider = body.provider ?? snapshot.provider ?? null;
    const blocked = KNOWN_ENVIRONMENTS[targetEnvironment]?.planned ? 'environment-unsupported'
      : snapshot.environment !== targetEnvironment ? 'environment-disabled'
        : !isWeb && body.provider && body.provider !== snapshot.provider ? 'provider-unsupported'
          : environmentEntry?.driver?.(snapshot)?.blocked ?? null;
    const agent = crossEnvironment.agentForScope(scopeRequest, resolved)
      || { id: scope?.id ?? null, session: { header: { cwd: scope?.cwd ?? null } } };

    emit({
      type: 'run-start', runId, environment: targetEnvironment, provider, mode,
      scope: { id: scope?.id ?? null, kind: scope?.kind ?? null, workspaceId: scope?.workspaceId ?? null },
      configRevision, startedAt, requestId,
    });

    const ctx = {
      provider, mode, agent, configRevision, snapshot, scope, resolved, targetEnvironment,
      runtime: null, entry: null, actualCalls: [], sideEffects: [],
      stage3: null, stage4: null, cancelled: () => cancelled,
      environmentEntry, isWeb, blocked, platform: null,
    };

    // Resolve the runtime *identity* first. observe must not spawn; a cold entry is allowed and
    // recorded. start goes further (ensure) inside stage 3's budget.
    try {
      if (!blocked && environmentEntry?.diagnostics?.open && provider === snapshot.provider) {
        ctx.platform = environmentEntry.diagnostics.open({ runId, mode, scopeRequest, sideEffects: ctx.sideEffects });
      }
      if (isWeb && !blocked) {
        const before = registry.entries.size;
        const runningScope = body.provider === undefined && provider && !resolved.provider
          ? { ...resolved, provider } : resolved;
        ctx.entry = registry.getOrCreate(runningScope);
        ctx.runtime = ctx.entry.runtime;
        if (registry.entries.size > before) {
          ctx.sideEffects.push({ kind: 'cold-entry', at: wall(), provider: ctx.entry.provider, note: 'created a cold runtime entry (no browser started)' });
        }
      }
    } catch (error) {
      ctx.sideEffects.push({ kind: 'cold-entry', error: String((error && error.message) || error), at: wall() });
    }

    const stages = {};
    const runTimer = setTimeout(() => runAbort.abort(), RUN_BUDGET_MS);

    const stageStart = (stageId) => {
      const startedAtMs = wall();
      const startedMonoMs = mono();
      return {
        finish: (status, reason, extra = {}) => {
          const durationMs = Math.round((mono() - startedMonoMs) * 1000) / 1000;
          const event = {
            type: 'stage-end', runId, stageId, phase: 'finished',
            status, reason: reason || null,
            blockedBy: extra.blockedBy ?? null,
            startedAt: startedAtMs, finishedAt: wall(), durationMs,
            checks: extra.checks || [], evidenceRef: extra.evidenceRef || null,
          };
          stages[stageId] = {
            stageId, phase: 'finished', status, reason: reason || null,
            blockedBy: extra.blockedBy ?? null, durationMs,
            startedAt: startedAtMs, finishedAt: event.finishedAt,
            checks: extra.checks || [], evidenceRef: extra.evidenceRef || null,
          };
          emit(event);
          return stages[stageId];
        },
        // A stage that never ran: no start/end pair, no duration. Only a deterministic reason.
        skip: (reason, blockedBy, checks = []) => {
          stages[stageId] = {
            stageId, phase: 'finished', status: 'SKIPPED', reason, blockedBy,
            durationMs: null, startedAt: null, finishedAt: null, checks, evidenceRef: null,
          };
          emit({
            type: 'stage-end', runId, stageId, phase: 'finished', status: 'SKIPPED',
            reason, blockedBy: blockedBy ?? null, startedAt: null, finishedAt: null,
            durationMs: null, checks, evidenceRef: null, skipped: true,
          });
          return stages[stageId];
        },
      };
    };

    const runStage = async (id, check, { timeout = STAGE_BUDGET_MS[id], skip } = {}) => {
      const stage = stageStart(id);
      if (runAbort.signal.aborted) return stage.finish('UNKNOWN', 'cancelled');
      if (skip) return stage.skip(...skip);
      emit({ type: 'stage-start', runId, stageId: id, phase: 'running', startedAt: wall() });
      const result = await withBudget(id, timeout, check, runAbort.signal);
      return result.timeout
        ? stage.finish('UNKNOWN', 'stage-timeout')
        : stage.finish(result.status, result.reason, { checks: result.checks });
    };

    try {
      await runStage('1', signal => stageOne(ctx, dispatch, crossEnvironment, toolDefinitions, signal));
      const firstFailed = stages['1'].status === 'FAIL';
      const skipAdapter = firstFailed ? ['blocked-by-stage-1', '1'] : null;
      await runStage('2', () => stageTwo(ctx, crossEnvironment), { skip: skipAdapter });
      const adapterReady = ['PASS', 'WARN'].includes(stages['2'].status);
      const unavailable = skipAdapter || (blocked || !adapterReady || (!isWeb && !ctx.platform)
        ? ['blocked-by-stage-2', '2'] : null);
      await runStage('3', signal => ctx.platform ? ctx.platform.transport(signal) : stageThree(ctx, signal), {
        timeout: mode === 'start' ? START_BUDGET_MS : STAGE_BUDGET_MS['3'], skip: unavailable,
      });
      await runStage('4', signal => ctx.platform ? ctx.platform.dependency(signal) : stageFour(ctx, resolveProviderExecutable, webProviderSupport, signal), {
        timeout: ctx.platform ? 11000 : STAGE_BUDGET_MS['4'], skip: unavailable,
      });
      let skipTarget = unavailable;
      if (!skipTarget && providerSubjectMismatch(ctx)) {
        skipTarget = ['blocked-by-provider-mismatch', '3', [providerMismatchCheck(ctx)]];
      } else if (!skipTarget && (ctx.platform ? !ctx.platform.hasTarget() : !ctx.runtime?.cdp || ctx.runtime.cdp.closed || stages['3'].status !== 'PASS')) {
        skipTarget = ['blocked-by-stage-3', '3'];
      }
      ctx.stage5SkipReason = skipTarget?.[0];
      await runStage('5', signal => ctx.platform ? ctx.platform.target(signal) : stageFive(ctx, dispatch, signal), {
        timeout: ctx.platform ? STAGE_BUDGET_MS['5'] : PROBE_LIMITS.probeBudgetMs + STAGE_BUDGET_MS['5'], skip: skipTarget,
      });
    } finally {
      clearTimeout(runTimer);
      res.removeListener('close', onClose);
      res.removeListener('error', onClose);
      await ctx.platform?.dispose().catch(error => log('ui-testing diagnose cleanup failed: ' + String(error)));
    }

    const axes = ctx.platform ? ctx.platform.axes() : isWeb ? projectAxes(ctx, provider) : {
      support: environmentEntry?.providerSupport?.(provider) ?? (KNOWN_ENVIRONMENTS[targetEnvironment]?.status || 'unsupported'),
      enabled: 'false', dependency: 'not-probed', connection: 'not-probed', target: 'unbound', capability: 'not-probed',
    };
    const overallStatus = overallOf(stages);
    const overall = {
      status: overallStatus,
      reason: overallStatus === 'PASS' ? '本次诊断检查通过' : firstReason(stages, overallStatus),
    };
    emit({
      type: 'run-end', runId,
      overall,
      stages,
      axes,
      actualCalls: ctx.actualCalls,
      sideEffects: ctx.sideEffects,
      finishedAt: wall(),
      durationMs: Math.round((mono() - startedMono) * 1000) / 1000,
      cancelled: cancelled || undefined,
      requestId,
    });
    try { res.end(); } catch { /* ignore */ }
  }

  /* ------------------------------------------------------------------------------------
   * Stages
   * ---------------------------------------------------------------------------------- */

  async function stageOne(ctx, dispatchTool, crossEnvironment, toolDefinitions, signal) {
    const checks = [];
    let declarable = [];
    let registered = [];
    try {
      declarable = [...crossEnvironment.declarableToolNames()].sort();
      registered = [...toolDefinitions.keys()].sort();
    } catch (error) {
      return { status: 'FAIL', reason: 'registration-unreadable', checks: [{ id: 'definitions', status: 'fail', detail: String((error && error.message) || error) }] };
    }
    const ownOperations = ctx.environmentEntry?.operations;
    if (ownOperations) declarable = declarable.filter(name => Object.hasOwn(ownOperations, name));
    const missing = declarable.filter((name) => !registered.includes(name));
    checks.push({
      id: 'definitions-registered',
      status: missing.length ? 'fail' : 'pass',
      detail: missing.length ? '未注册的定义：' + missing.slice(0, 6).join(',') : '声明集合与已注册定义一致（' + declarable.length + ' 个）',
    });
    if (missing.length) return { status: 'FAIL', reason: 'registration-broken', checks };
    if (ctx.blocked) return { status: 'WARN', reason: ctx.blocked, checks };
    if (!ctx.environmentEntry && !ctx.isWeb) return { status: 'WARN', reason: 'environment-unsupported', checks };
    let admissible = [];
    // 准入投影按本次诊断冻结的快照算：这次问的是"目标环境能不能用"，不是"面板当前视图能不能用"。
    try { admissible = [...crossEnvironment.admissibleToolNames(ctx.agent, ctx.snapshot)].sort(); } catch { admissible = []; }
    const notAdmitted = declarable.filter((name) => !admissible.includes(name));
    checks.push({
      id: 'tool-admission',
      status: notAdmitted.length ? 'warn' : 'pass',
      detail: notAdmitted.length ? '未准入：' + notAdmitted.slice(0, 6).join(',') : '本环境准入通过（' + declarable.length + ' 个）',
    });

    if (!ctx.isWeb) return notAdmitted.length
      ? { status: 'WARN', reason: 'tool-not-admitted', checks }
      : { status: 'PASS', reason: null, checks };

    let callStatus = 'warn';
    let callReason = 'tool-call-not-attempted';
    try {
      await dispatchTool(ctx, 'browser_capabilities', {}, signal);
      callStatus = 'pass';
      callReason = null;
      checks.push({ id: 'tool-call', status: 'pass', detail: 'browser_capabilities 经真实 handler 返回' });
    } catch (error) {
      const code = String((error && error.code) || '');
      callStatus = 'warn';
      callReason = code ? 'tool-call-' + code.toLowerCase() : 'tool-call-failed';
      checks.push({ id: 'tool-call', status: 'warn', detail: String((error && error.message) || error).slice(0, 200), code: code || null });
    }
    if (callStatus !== 'pass') return { status: 'WARN', reason: callReason, checks };
    if (notAdmitted.length) return { status: 'WARN', reason: 'tool-not-admitted', checks };
    return { status: 'PASS', reason: null, checks };
  }

  function stageTwo(ctx, crossEnvironment) {
    const checks = [];
    if (ctx.blocked) return { status: 'WARN', reason: ctx.blocked, checks };
    const revision = ctx.configRevision;
    const configValid = typeof revision === 'number';
    checks.push({ id: 'config-revision', status: configValid ? 'pass' : 'fail', detail: configValid ? 'revision ' + revision : '缺少合法 revision' });
    let adapterOk = false;
    try {
      crossEnvironment.prepareEnvironment(ctx.snapshot);
      const resolvedAdapter = crossEnvironment.adapterRegistry.resolve({
        ...ctx.snapshot, environment: environmentIdFor(ctx),
      });
      adapterOk = Boolean(resolvedAdapter && resolvedAdapter.targetAdapter);
      checks.push({ id: 'adapter-resolve', status: adapterOk ? 'pass' : 'fail', detail: adapterOk ? 'adapter ' + ctx.provider + ' 可解析' : '未解析出适配器' });
    } catch (error) {
      checks.push({ id: 'adapter-resolve', status: 'fail', detail: String(error?.message || error).slice(0, 200) });
    }
    if (!configValid || !adapterOk) return { status: 'FAIL', reason: configValid ? 'adapter-unresolved' : 'config-invalid', checks };
    if (!ctx.isWeb) return { status: 'PASS', reason: null, checks };
    // Real queue/lease facts. An empty queue is NOT evidence that anything executed.
    const runtime = ctx.runtime;
    const queue = runtime
      ? {
        sessionId: typeof runtime.activeOwner === 'string' ? runtime.activeOwner : null,
        inflight: Number(runtime.inflight) || 0,
        active: Number(runtime.active) || 0,
        lease: runtime.lease ? { sessionId: runtime.lease.sessionId, expiresAt: runtime.lease.expiresAt } : null,
      }
      : null;
    checks.push({
      id: 'queue-lease',
      status: queue ? 'pass' : 'warn',
      detail: queue
        ? 'inflight=' + queue.inflight + ' active=' + queue.active + ' lease=' + (queue.lease ? queue.lease.sessionId : 'none')
          // The queue is a fact about the *existing* runtime; when that runtime belongs to another
          // provider the numbers are still true but they are not about the requested provider.
          + (providerSubjectMismatch(ctx)
            ? '（现存运行时属于 ' + String(ctx.entry?.provider || 'unknown') + '，不是本次请求的 ' + String(ctx.provider) + '）'
            : '')
        : '没有运行时条目（冷态）：队列与租约事实不可读，不能据此声称已执行',
    });
    if (!queue) return { status: 'WARN', reason: 'no-runtime-entry', checks };
    return { status: 'PASS', reason: null, checks };
  }

  async function stageThree(ctx, signal) {
    const checks = [];
    const runtime = ctx.runtime;
    if (providerSubjectMismatch(ctx) && (ctx.mode === 'start' || runtime?.cdp && !runtime.cdp.closed)) {
      return { status: 'WARN', reason: 'provider-mismatch', checks: [providerMismatchCheck(ctx)] };
    }
    // `start` is the only mode allowed to create a browser, and it must go through the existing
    // product path (Runtime.ensure → BrowserHost identity validation → page + CDP).
    if (ctx.mode === 'start' && (!runtime || !runtime.cdp || runtime.cdp.closed)) {
      if (!runtime) {
        checks.push({ id: 'ensure', status: 'warn', detail: '没有可 ensure 的运行时条目' });
        return { status: 'WARN', reason: 'no-runtime-entry', checks };
      }
      const ensureStarted = mono();
      ctx.sideEffects.push({ kind: 'ensure', at: wall(), provider: ctx.provider, budgetMs: START_BUDGET_MS });
      try {
        await runtime.ensure(signal);
        checks.push({ id: 'ensure', status: 'pass', detail: 'Runtime.ensure 完成（' + Math.round(mono() - ensureStarted) + 'ms）' });
        ctx.sideEffects.push({ kind: 'spawn', at: wall(), provider: ctx.provider, note: 'browser started by Runtime.ensure' });
        const lease = runtime.lease;
        ctx.sideEffects.push({ kind: 'lease', at: wall(), sessionId: lease ? lease.sessionId : null, expiresAt: lease ? lease.expiresAt : null });
      } catch (error) {
        const code = String((error && error.code) || '');
        const busy = code === 'BUSY' || /BUSY/.test(String((error && error.message) || ''));
        checks.push({ id: 'ensure', status: busy ? 'warn' : 'warn', detail: (code || 'ENSURE_FAILED') + ': ' + String((error && error.message) || error).slice(0, 160), code: code || null });
        // BUSY never steals the lease; any other ensure failure is a preamble gap, not a protocol error.
        return { status: 'WARN', reason: busy ? 'busy' : 'browser-not-running', checks };
      }
    }
    if (!runtime || !runtime.cdp || runtime.cdp.closed) {
      checks.push({ id: 'transport', status: 'warn', detail: '没有现存 CDP transport（observe 不启动浏览器）' });
      return { status: 'WARN', reason: 'browser-not-running', checks };
    }
    try {
      const info = await runtime.send('Browser.getVersion', {}, signal);
      const product = typeof info?.product === 'string' ? info.product : '';
      ctx.stage3 = { product, protocolVersion: typeof info?.protocolVersion === 'string' ? info.protocolVersion : null };
      checks.push({ id: 'browser-get-version', status: 'pass', detail: product || '(empty product)' });
      return { status: 'PASS', reason: null, checks };
    } catch (error) {
      const code = String((error && error.code) || '');
      checks.push({ id: 'browser-get-version', status: 'fail', detail: (code || 'CDP_ERROR') + ': ' + String((error && error.message) || error).slice(0, 160) });
      return { status: 'FAIL', reason: 'cdp-protocol-error', checks };
    }
  }

  async function stageFour(ctx, resolveExecutable, supportOf, signal) {
    const checks = [];
    if (signal?.aborted) return { status: 'UNKNOWN', reason: 'cancelled', checks };
    let resolution = null;
    try {
      const options = ctx.provider === ctx.snapshot.provider ? { overridePath: ctx.snapshot.providerConfig?.executable ?? undefined } : {};
      resolution = resolveExecutable({ provider: ctx.provider, ...options });
    } catch (error) { resolution = { path: null, reason: String((error && error.message) || error) }; }
    const path = resolution && typeof resolution.path === 'string' ? resolution.path : null;
    checks.push({
      id: 'executable-file',
      status: path ? 'pass' : 'warn',
      detail: path ? path : '未找到可执行文件（' + String((resolution && resolution.reason) || 'executable-missing') + '）',
    });
    // Product identity comes from stage 3's real `Browser.getVersion`, never from the protocol name.
    const product = ctx.stage3 && ctx.stage3.product ? ctx.stage3.product : '';
    const isEdge = /Edg\//.test(product);
    const isChrome = /Chrome\//.test(product) && !isEdge;
    const expectedEdge = ctx.provider === 'edge';
    let identity = 'unverified';
    if (product) {
      if (expectedEdge ? isEdge : isChrome) identity = 'match';
      else identity = 'mismatch';
    }
    checks.push({
      id: 'product-identity',
      status: identity === 'match' ? 'pass' : identity === 'mismatch' ? 'fail' : 'warn',
      detail: product
        ? (identity === 'match' ? '产品身份匹配：' + product : '产品身份不符：' + product)
        // Distinguish "nothing is running" from "what is running is not the provider you asked
        // for": the second must not read as "this provider's identity is unknown".
        : (providerSubjectMismatch(ctx)
          ? '未取得产品身份：现存运行时属于 ' + String(ctx.entry?.provider || 'unknown')
            + '，不属于本次请求的 ' + String(ctx.provider) + '（该 provider 没有现存连接）'
          : '未取得产品身份（没有现存连接）'),
    });
    let support = 'unsupported';
    try { support = String(supportOf(ctx.provider) || 'unsupported'); } catch { support = 'unsupported'; }
    checks.push({ id: 'provider-support', status: support === 'supported' ? 'pass' : 'warn', detail: support });
    ctx.stage4 = { status: null, path, identity, product, support };
    if (identity === 'mismatch') { ctx.stage4.status = 'FAIL'; return { status: 'FAIL', reason: 'identity-mismatch', checks }; }
    if (!path) { ctx.stage4.status = 'WARN'; return { status: 'WARN', reason: 'executable-missing', checks }; }
    if (identity !== 'match') { ctx.stage4.status = 'WARN'; return { status: 'WARN', reason: 'identity-unverified', checks }; }
    ctx.stage4.status = 'PASS';
    return { status: 'PASS', reason: null, checks };
  }

  /**
   * True when the page group this run froze belongs to a *different* provider than the one requested.
   *
   * The two subjects of a run are not the same thing: stage 4 resolves an executable for
   * `ctx.provider` (what was asked for), while stage 3/5 inspect `ctx.entry.runtime` (what already
   * exists). When they disagree there is no object of the requested provider to inspect, so every
   * downstream verdict about it — including "the target list works" — would describe the *other*
   * provider. Callers must say so instead of answering.
   */
  function providerSubjectMismatch(ctx) {
    return Boolean(ctx && ctx.entry && ctx.entry.provider && ctx.entry.provider !== ctx.provider);
  }

  /** One check row describing the mismatch, so the reason travels with the evidence. */
  function providerMismatchCheck(ctx) {
    return {
      id: 'provider-match',
      status: 'warn',
      detail: '本次请求 provider=' + String(ctx.provider)
        + '，被诊断的运行时属于 ' + String(ctx.entry?.provider || 'unknown')
        + '：该 provider 下没有可诊断对象，本阶段不给结论',
    };
  }

  async function stageFive(ctx, dispatchTool, signal) {
    const checks = [];
    const runtime = ctx.runtime;
    // Defence in depth: the orchestrator already refuses to call this stage for a mismatched
    // provider. Answering here anyway would grade the *other* provider's page.
    if (providerSubjectMismatch(ctx)) {
      checks.push(providerMismatchCheck(ctx));
      return { status: 'SKIPPED', reason: 'blocked-by-provider-mismatch', checks };
    }
    let targets = [];
    try {
      const listed = await runtime.send('Target.getTargets', {}, signal);
      targets = Array.isArray(listed?.targetInfos) ? listed.targetInfos : [];
      ctx.stage5ListOk = true;
      checks.push({ id: 'target-list', status: 'pass', detail: targets.length + ' 个 target' });
    } catch (error) {
      checks.push({ id: 'target-list', status: 'fail', detail: String((error && error.message) || error).slice(0, 160) });
      return { status: 'FAIL', reason: 'target-list-failed', checks };
    }
    const boundTargetId = runtime.page && runtime.page.targetId ? runtime.page.targetId : null;
    if (!boundTargetId) {
      checks.push({ id: 'binding', status: 'warn', detail: '没有已绑定的 page target（不自动挑页/建页/改绑定）' });
      return { status: 'WARN', reason: 'no-bound-target', checks };
    }
    const pageTarget = targets.find((target) => target && target.targetId === boundTargetId);
    ctx.stage5 = { targetId: boundTargetId, bound: pageTarget?.type === 'page' };
    checks.push({
      id: 'binding',
      status: pageTarget && pageTarget.type === 'page' ? 'pass' : 'warn',
      detail: pageTarget ? 'targetId ' + boundTargetId + '（' + String(pageTarget.type || 'unknown') + '）' : 'targetId ' + boundTargetId + ' 不在当前列表',
    });
    let evalValue;
    try {
      const result = await dispatchTool(ctx, 'browser_eval', { expression: '1' }, signal);
      const payload = result.value && typeof result.value === 'object' ? result.value : {};
      // `browser_eval` answers `{ok, value, type, ...}`; tolerate the nested CDP shape as a fallback.
      evalValue = 'value' in payload
        ? payload.value
        : (payload.result && typeof payload.result === 'object' && 'value' in payload.result ? payload.result.value : undefined);
      checks.push({ id: 'readonly-eval', status: evalValue === 1 ? 'pass' : 'warn', detail: 'browser_eval(\'1\') → ' + String(evalValue) });
    } catch (error) {
      const code = String((error && error.code) || '');
      checks.push({ id: 'readonly-eval', status: 'fail', detail: (code || 'EVAL_FAILED') + ': ' + String((error && error.message) || error).slice(0, 160) });
      return { status: 'FAIL', reason: 'readonly-eval-failed', checks };
    }
    ctx.stage5.evalValue = evalValue;
    if (!pageTarget || pageTarget.type !== 'page') return { status: 'WARN', reason: 'target-not-in-list', checks };
    if (evalValue !== 1) return { status: 'WARN', reason: 'readonly-eval-unexpected', checks };

    // 加深诊断：真的跑几条**只读**能力探测（快照 / 截图 / 计算样式 / 网络元数据读取）。
    // 只看摘要，绝不把页面树或图片塞进 NDJSON；预算 8s 总、单条 3s，BUSY 记 skip 不夺权。
    const probes = await runProbes(ctx, dispatchTool, signal);
    ctx.probes = probes;
    for (const probe of probes) checks.push(probe);
    const probeFailures = probes.filter((probe) => probe.status !== 'pass');
    if (probeFailures.length) {
      return { status: 'WARN', reason: 'capability-partial', checks };
    }
    return { status: 'PASS', reason: null, checks };
  }

  /**
   * Read-only capability probes. Every call still goes through the real handler (admission,
   * adapter, Runtime.run); we only keep a *digest* of the answer, so `run-end` stays small.
   */
  async function runProbes(ctx, dispatchTool, signal) {
    const deadline = mono() + PROBE_LIMITS.probeBudgetMs;
    const out = [];
    const push = (id, status, detail) => { out.push({ id, status, detail }); };
    const summariseScreenshot = (payload) => {
      let image = '';
      for (const candidate of [payload && payload.image, payload && payload.data, payload && payload.base64]) {
        if (typeof candidate === 'string' && candidate.length > 64) { image = candidate; break; }
      }
      const stats = { bytes: 0, width: null, height: null, sha256: null };
      const findNumber = (key) => {
        for (const source of [payload, payload && payload.capture, payload && payload.capture && payload.capture.image, payload && payload.stats]) {
          if (source && typeof source === 'object' && Number.isFinite(source[key])) return source[key];
        }
        return null;
      };
      stats.width = findNumber('width');
      stats.height = findNumber('height');
      if (image) {
        let buffer = null;
        try { buffer = Buffer.from(image, 'base64'); } catch { buffer = null; }
        if (buffer) {
          stats.bytes = buffer.length;
          stats.sha256 = createHash('sha256').update(buffer).digest('hex').slice(0, 16);
        }
      }
      if (!stats.bytes && Number.isFinite(findNumber('bytes'))) stats.bytes = findNumber('bytes');
      return stats;
    };

    const run = async (id, tool, args) => {
      if (mono() > deadline) { push(id, 'skip', 'probe-budget-exhausted'); return; }
      if (ctx.cancelled && ctx.cancelled()) { push(id, 'skip', 'cancelled'); return; }
      try {
        const result = await withBudget('probe-' + id, PROBE_LIMITS.probeTimeoutMs, probeSignal => dispatchTool(ctx, tool, args, probeSignal), signal);
        if (result && result.timeout) { push(id, 'fail', 'probe-timeout'); return; }
        const payload = result && result.value && typeof result.value === 'object' ? result.value : {};
        if (id === 'snapshot') {
          const snapshot = payload.snapshot && typeof payload.snapshot === 'object' ? payload.snapshot : payload;
          const nodes = Array.isArray(snapshot.nodes) ? snapshot.nodes.length
            : (Number.isFinite(snapshot.nodeCount) ? snapshot.nodeCount : null);
          const snapshotId = typeof snapshot.snapshotId === 'string' ? snapshot.snapshotId
            : (typeof payload.snapshotId === 'string' ? payload.snapshotId : null);
          ctx.probeDigests = Object.assign({}, ctx.probeDigests, { snapshot: { nodeCount: nodes, snapshotId } });
          push(id, nodes === null ? 'fail' : 'pass', nodes === null ? '快照未返回节点数' : 'nodeCount=' + nodes + (snapshotId ? ' · id=' + snapshotId : ''));
          return;
        }
        if (id === 'screenshot') {
          const stats = summariseScreenshot(payload);
          ctx.probeDigests = Object.assign({}, ctx.probeDigests, { screenshot: stats });
          push(id, stats.bytes > 0 ? 'pass' : 'fail',
            stats.bytes > 0
              ? 'png ' + stats.bytes + 'B · ' + String(stats.width || '?') + 'x' + String(stats.height || '?') + ' · ' + String(stats.sha256)
              : '截图未返回图像数据');
          return;
        }
        if (id === 'computed-style') {
          const style = payload.style && typeof payload.style === 'object' ? payload.style : payload;
          const display = style && (style.display || (style.properties && style.properties.display));
          push(id, display ? 'pass' : 'fail', display ? 'body.display=' + String(display).slice(0, 24) : '未取到计算样式值');
          return;
        }
        if (id === 'network-read') {
          const requests = Array.isArray(payload.requests) ? payload.requests
            : (Array.isArray(payload.entries) ? payload.entries : (Array.isArray(payload) ? payload : null));
          push(id, requests ? 'pass' : 'fail', requests ? 'read only · ' + requests.length + ' 条（未启动采集）' : '返回结构不合法');
          return;
        }
        push(id, 'fail', '未知探测');
      } catch (error) {
        const code = String((error && error.code) || '');
        if (code === 'BUSY' || /BUSY/.test(String((error && error.message) || ''))) { push(id, 'skip', 'busy（不夺权）'); return; }
        if (code === 'ABORTED' || (error && error.name === 'AbortError')) { push(id, 'skip', 'cancelled'); return; }
        push(id, 'fail', (code || 'PROBE_FAILED') + ': ' + String((error && error.message) || error).slice(0, 120));
      }
    };

    // The probe list belongs to the environment (plan §HTTP、WS 与诊断): the dispatcher is generic
    // and the platform declares what it can answer read-only. "declares no probes" is reported as
    // its own answer, never as a silent empty success.
    const declared = declaredProbes(deps.environments, environmentIdFor(ctx));
    if (declared && declared.probes.length === 0) {
      return [{ id: 'probes', status: 'skip', detail: 'environment-declares-no-probes' }];
    }
    const list = declared
      ? declared.probes
      : [
        { id: 'snapshot', tool: 'browser_snapshot', args: { maxNodes: 50 } },
        { id: 'screenshot', tool: 'browser_screenshot', args: {} },
        { id: 'computed-style', tool: 'browser_computed_style', args: { selector: 'body', properties: ['display'] } },
        { id: 'network-read', tool: 'browser_network', args: { limit: 5 } },
      ];
    for (const probe of list) await run(probe.id, probe.tool, probe.args ?? {});
    return out;
  }

  /* ------------------------------------------------------------------------------------
   * Projection
   * ---------------------------------------------------------------------------------- */

  function projectAxes(ctx, provider) {
    const enabled = !ctx.blocked && ctx.snapshot.enabledProviders?.includes(provider) === true;
    const saved = enabled ? 'true' : 'false';
    let support = 'not-probed';
    try {
      const raw = String((deps.webProviderSupport && deps.webProviderSupport(provider)) || '');
      if (raw) support = raw === 'planned' ? 'planned' : raw;
    } catch { support = 'not-probed'; }
    const stage3 = ctx.stage3;
    const stage4 = ctx.stage4;
    const stage5 = ctx.stage5;
    const dependency = !stage4 ? 'not-probed' : stage4.path && stage4.identity !== 'mismatch' ? 'ok' : 'failed';
    const connection = stage3?.product ? 'ok' : 'not-probed';
    const target = stage5?.targetId && stage5.bound ? 'bound' : 'unbound';
    // capability only claims what was actually measured: a successful read-only eval proves the
    // read-only JS path, nothing else.
    // capability 现在由**真跑过的六条只读探测**决定：全过 → available，部分过 → partial，
    // 一条没跑（冷态/无连接）→ not-probed。没有连接时明确记 skip（不是 fail），避免污染结论。
    const probes = Array.isArray(ctx.probes) ? ctx.probes : [];
    const checks = {};
    const checksDetail = [];
    const addCheck = (id, status, detail) => {
      checks[id] = status;
      checksDetail.push({ id, status, detail });
    };
    if (stage5) {
      addCheck('readonly-eval', stage5.evalValue === 1 ? 'pass' : 'fail', stage5.evalValue === 1 ? '返回 1' : '返回值不是 1');
      addCheck('target-list', ctx.stage5ListOk ? 'pass' : 'fail', ctx.stage5ListOk ? '已列出目标' : '未列出目标');
      for (const probe of probes) addCheck(probe.id, probe.status, probe.detail);
    } else {
      const why = ctx.stage5SkipReason === 'blocked-by-provider-mismatch'
        ? '运行时不属于本次请求的 provider：没有该 provider 的可诊断对象，未执行探测'
        : '无连接：本次诊断没有可用的调试连接，未执行探测';
      for (const id of ['readonly-eval', 'target-list', 'snapshot', 'screenshot', 'computed-style', 'network-read']) {
        addCheck(id, 'skip', why);
      }
    }
    const ran = checksDetail.filter((check) => check.status !== 'skip');
    const passed = checksDetail.filter((check) => check.status === 'pass');
    let capability = 'not-probed';
    if (passed.length && passed.length === checksDetail.length) capability = 'available';
    else if (passed.length) capability = 'partial';
    else capability = 'not-probed';
    return {
      support,
      enabled: saved,
      dependency,
      connection,
      target,
      capability,
      checks,
      checksDetail,
      digests: ctx.probeDigests || {},
      probeCount: { total: checksDetail.length, ran: ran.length, passed: passed.length },
    };
  }

  function overallOf(stages) {
    const list = STAGE_IDS.map((id) => stages[id]).filter(Boolean);
    const statuses = list.map((stage) => stage.status);
    if (statuses.includes('FAIL')) return 'FAIL';
    if (statuses.includes('UNKNOWN')) return 'UNKNOWN';
    if (statuses.includes('WARN')) return 'WARN';
    const requiredSkipped = list.filter((stage) => REQUIRED_STAGES.has(stage.stageId) && stage.status === 'SKIPPED');
    if (requiredSkipped.length) return 'WARN';
    return 'PASS';
  }

  function firstReason(stages, status) {
    const ordered = STAGE_IDS.map(id => stages[id]).filter(Boolean);
    const stage = ordered.find(item => item.status === status) || ordered.find(item => item.status === 'SKIPPED');
    return stage ? stage.reason || 'stage-' + stage.stageId : null;
  }

  return { handleHttp };
}

/** Bound one stage; a timeout is UNKNOWN, never a silent PASS. */
async function withBudget(stageId, budgetMs, factory, outerSignal) {
  const controller = new AbortController();
  let abortStage;
  const aborted = new Promise(resolve => { abortStage = resolve; });
  const onAbort = () => { controller.abort(); abortStage({ timeout: true }); };
  if (outerSignal) {
    if (outerSignal.aborted) onAbort();
    else outerSignal.addEventListener('abort', onAbort, { once: true });
  }
  let timer = null;
  const timeout = new Promise((resolve) => {
    timer = setTimeout(() => {
      controller.abort();
      resolve({ timeout: true });
    }, budgetMs);
  });
  try {
    const result = await Promise.race([
      Promise.resolve().then(() => factory(controller.signal)).then((value) => ({ value })),
      timeout, aborted,
    ]);
    if (result.timeout) return { timeout: true, stageId };
    return result.value;
  } finally {
    if (timer !== null) clearTimeout(timer);
    if (outerSignal) outerSignal.removeEventListener('abort', onAbort);
  }
}
