// Run diagnostics live beside the tools; no telemetry fields enter their payloads.
const clocks = new WeakMap();
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const nonnegative = value => typeof value === 'number' && Number.isFinite(value) && value >= 0;
const count = value => Number.isSafeInteger(value) && value >= 0;
const name = (value, field) => {
  if (typeof value !== 'string' || !value.trim()) throw new TypeError(`${field} must be a nonempty string.`);
  return value;
};
const numeric = (value, field, predicate = nonnegative) => {
  if (value != null && !predicate(value)) throw new TypeError(`${field} has an invalid numeric value.`);
  return value ?? null;
};

/**
 * Measurements are nullable until observed. summary() is a detached snapshot and
 * never samples time: totalElapsedMs covers creation through the latest record.
 * Completed stages accumulate; an active stage has no measured duration yet.
 * toolCalls exposes detached diagnostic records, including original error codes.
 */
export function createBlenderTelemetry({ now = () => Date.now(), clock = () => performance.now() } = {}) {
  const started = clock();
  const calls = []; const byTool = new Map(); const stages = new Map(); const active = new Map();
  const formats = new Set();
  let elapsed = null; let scripts = null; let rollbacks = null; let assertions = null;
  let iou = null; let triangles = null; let exportBytes = null; let incompleteExport = false;
  const touch = () => { elapsed = numeric(clock() - started, 'totalElapsedMs'); };
  const telemetry = {
    get toolCalls() { return calls.map(call => ({ ...call })); },
    recordToolCall(tool, action, { ok, elapsedMs, errorCode } = {}) {
      name(tool, 'tool');
      const duration = numeric(elapsedMs, 'elapsedMs');
      calls.push({ tool, action: action ?? null, ok: ok ?? null, elapsedMs: duration, errorCode: errorCode ?? null, timestamp: now() });
      byTool.set(tool, (byTool.get(tool) ?? 0) + 1);
      touch();
    },
    recordScriptExec({ ok, elapsedMs, rollbacks: recordedRollbacks } = {}) {
      // Script executions are a separate observation, never inferred from tool names.
      numeric(elapsedMs, 'elapsedMs');
      const rollback = numeric(recordedRollbacks, 'rollbacks', count);
      scripts = (scripts ?? 0) + 1;
      if (rollback !== null) rollbacks = (rollbacks ?? 0) + rollback;
      touch();
    },
    recordVerify(report) {
      const rows = report?.assertions ?? report?.data?.assertions;
      if (!Array.isArray(rows)) throw new TypeError('verifyAssertions requires a report.assertions array.');
      const added = { pass: 0, fail: 0, unknown: 0 };
      for (const row of rows) {
        const status = typeof row === 'string' ? row : row?.status;
        if (!Object.hasOwn(added, status)) throw new TypeError('verifyAssertions contains an invalid assertion status.');
        added[status]++;
      }
      assertions ??= { pass: 0, fail: 0, unknown: 0 };
      for (const status of Object.keys(added)) assertions[status] += added[status];
      touch();
    },
    recordReferenceDiff(metrics) {
      iou = numeric(metrics?.silhouetteIoU, 'silhouetteIoU', value => nonnegative(value) && value <= 1);
      touch();
    },
    recordRender({ trianglesEvaluated } = {}) {
      triangles = numeric(trianglesEvaluated, 'finalTrianglesEvaluated', count);
      touch();
    },
    recordExport({ format, bytes } = {}) {
      name(format, 'format');
      const measuredBytes = numeric(bytes, 'exportBytes', count);
      formats.add(format);
      incompleteExport ||= measuredBytes === null;
      exportBytes = incompleteExport ? null : (exportBytes ?? 0) + measuredBytes;
      touch();
    },
    stage(stageName) {
      name(stageName, 'stage');
      if (active.has(stageName)) throw new Error(`Stage already active: ${stageName}`);
      active.set(stageName, clock());
      touch();
    },
    endStage(stageName) {
      name(stageName, 'stage');
      if (!active.has(stageName)) throw new Error(`Stage not active: ${stageName}`);
      const duration = numeric(clock() - active.get(stageName), `stageTimingsMs.${stageName}`);
      stages.set(stageName, (stages.get(stageName) ?? 0) + duration);
      active.delete(stageName);
      touch();
    },
    summary() {
      return {
        toolCallsTotal: calls.length ? calls.length : null,
        toolCallsByTool: calls.length ? Object.fromEntries(byTool) : null,
        scriptExecCount: scripts,
        rollbackCount: rollbacks,
        totalElapsedMs: elapsed,
        stageTimingsMs: stages.size ? Object.fromEntries(stages) : null,
        verifyAssertions: assertions ? { ...assertions } : null,
        silhouetteIoU: iou,
        finalTrianglesEvaluated: triangles,
        exportFormats: [...formats],
        exportBytes,
      };
    },
  };
  clocks.set(telemetry, clock);
  return telemetry;
}

/** Validate all eleven contract fields, reporting exact field paths. */
export function assertTelemetryShape(summary) {
  const violations = [];
  if (!object(summary)) return { ok: false, violations: ['summary: expected an object'] };
  const check = (field, predicate) => {
    if (!Object.hasOwn(summary, field)) violations.push(`${field}: missing field`);
    else if (!predicate(summary[field])) violations.push(`${field}: invalid type or value`);
  };
  const nullable = predicate => value => value === null || predicate(value);
  for (const field of ['toolCallsTotal', 'scriptExecCount', 'rollbackCount', 'finalTrianglesEvaluated', 'exportBytes']) check(field, nullable(count));
  check('totalElapsedMs', nullable(nonnegative));
  check('silhouetteIoU', nullable(value => nonnegative(value) && value <= 1));
  for (const [field, predicate] of [['toolCallsByTool', count], ['stageTimingsMs', nonnegative]]) {
    check(field, nullable(object));
    if (object(summary[field])) for (const [key, value] of Object.entries(summary[field])) {
      if (!key.trim() || !predicate(value)) violations.push(`${field}.${key}: invalid type or value`);
    }
  }
  check('verifyAssertions', nullable(object));
  if (object(summary.verifyAssertions)) for (const status of ['pass', 'fail', 'unknown']) {
    if (!Object.hasOwn(summary.verifyAssertions, status)) violations.push(`verifyAssertions.${status}: missing field`);
    else if (!count(summary.verifyAssertions[status])) violations.push(`verifyAssertions.${status}: invalid type or value`);
  }
  check('exportFormats', value => Array.isArray(value) && value.every(format => typeof format === 'string' && format.trim()) && new Set(value).size === value.length);
  return { ok: violations.length === 0, violations };
}

/** Keep schemas by reference and pass the original result/error through unchanged. */
export function attachTelemetryToTool(toolDefinition, telemetry) {
  if (typeof toolDefinition?.execute !== 'function' || typeof telemetry?.recordToolCall !== 'function') throw new TypeError('A tool.execute function and telemetry collector are required.');
  const clock = clocks.get(telemetry) ?? (() => performance.now());
  return {
    ...toolDefinition,
    execute(...args) {
      const started = clock();
      const record = (ok, error) => {
        // A diagnostic sink must never replace the tool's return value or error.
        try {
          telemetry.recordToolCall(toolDefinition.name, args[0]?.action, {
            ok, elapsedMs: clock() - started, errorCode: error?.code ?? error?.errorCode ?? null,
          });
        } catch { /* The original tool outcome remains authoritative. */ }
      };
      let result;
      try { result = toolDefinition.execute.apply(this, args); }
      catch (error) { record(false, error); throw error; }
      if (result && typeof result.then === 'function') {
        return Promise.resolve(result).then(value => { record(true); return value; }, error => { record(false, error); throw error; });
      }
      record(true);
      return result;
    },
  };
}
