import assert from 'node:assert/strict';
import test from 'node:test';
import { createBlenderTelemetry, assertTelemetryShape, attachTelemetryToTool } from '../../targets/three-d/spec/telemetry.js';

function fixture() {
  let time = 0;
  const telemetry = createBlenderTelemetry({ now: () => 1700000000000 + time, clock: () => time });
  return { telemetry, advance(ms) { time += ms; } };
}

function sample() {
  const { telemetry, advance } = fixture();
  telemetry.stage('model');
  for (const [tool, action, ok, errorCode] of [
    ['blender_scene_query', 'query', true], ['blender_scene_apply', 'apply', true],
    ['blender_scene_apply', 'apply', false, 'SCRIPT_EXEC_FAILED'],
    ['blender_verify', 'verify', true], ['blender_project', 'export', true],
  ]) {
    advance(10);
    telemetry.recordToolCall(tool, action, { ok, elapsedMs: 10, errorCode });
  }
  telemetry.recordScriptExec({ ok: true, elapsedMs: 10, rollbacks: 0 });
  telemetry.recordScriptExec({ ok: false, elapsedMs: 10, rollbacks: 1 });
  telemetry.endStage('model');
  telemetry.recordVerify({ status: 'inconclusive', assertions: [{ status: 'pass' }, { status: 'fail' }, { status: 'unknown' }, { status: 'pass' }] });
  telemetry.recordReferenceDiff({ silhouetteIoU: 0.875 });
  telemetry.recordRender({ trianglesEvaluated: 2048 });
  telemetry.recordExport({ format: 'glb', bytes: 1024 });
  telemetry.recordExport({ format: 'obj', bytes: 512 });
  telemetry.recordExport({ format: 'glb', bytes: 256 });
  return telemetry;
}

test('unmeasured fields are null/empty; observed zeros remain zero', () => {
  const { telemetry } = fixture();
  assert.deepEqual(telemetry.summary(), {
    toolCallsTotal: null, toolCallsByTool: null, scriptExecCount: null, rollbackCount: null,
    totalElapsedMs: null, stageTimingsMs: null, verifyAssertions: null,
    silhouetteIoU: null, finalTrianglesEvaluated: null, exportFormats: [], exportBytes: null,
  });
  telemetry.recordVerify({ status: 'pass', assertions: [] });
  telemetry.recordScriptExec({ ok: true, elapsedMs: 0, rollbacks: 0 });
  telemetry.recordRender({ trianglesEvaluated: 0 });
  telemetry.recordReferenceDiff({ silhouetteIoU: 0 });
  telemetry.recordExport({ format: 'obj', bytes: 0 });
  telemetry.stage('empty'); telemetry.endStage('empty');
  assert.deepEqual(telemetry.summary(), {
    toolCallsTotal: null, toolCallsByTool: null, scriptExecCount: 1, rollbackCount: 0,
    totalElapsedMs: 0, stageTimingsMs: { empty: 0 }, verifyAssertions: { pass: 0, fail: 0, unknown: 0 },
    silhouetteIoU: 0, finalTrianglesEvaluated: 0, exportFormats: ['obj'], exportBytes: 0,
  });
});

test('five calls count successes and failures while retaining action and errorCode', () => {
  const telemetry = sample();
  assert.equal(telemetry.summary().toolCallsTotal, 5);
  assert.deepEqual(telemetry.summary().toolCallsByTool, {
    blender_scene_query: 1, blender_scene_apply: 2, blender_verify: 1, blender_project: 1,
  });
  assert.equal(telemetry.toolCalls.filter(call => call.ok === false).length, 1);
  assert.deepEqual(telemetry.toolCalls[2], {
    tool: 'blender_scene_apply', action: 'apply', ok: false, elapsedMs: 10,
    errorCode: 'SCRIPT_EXEC_FAILED', timestamp: 1700000000030,
  });
});

test('script executions and explicit rollbacks accumulate independently of calls', () => {
  const telemetry = sample();
  assert.equal(telemetry.summary().scriptExecCount, 2);
  assert.equal(telemetry.summary().rollbackCount, 1);
  const { telemetry: unmeasured } = fixture();
  unmeasured.recordScriptExec({ ok: true });
  assert.equal(unmeasured.summary().scriptExecCount, 1);
  assert.equal(unmeasured.summary().rollbackCount, null);
});

test('verify counts assertion statuses independently of the overall inconclusive status', () => {
  const telemetry = sample();
  assert.deepEqual(telemetry.summary().verifyAssertions, { pass: 2, fail: 1, unknown: 1 });
  telemetry.recordVerify({ data: { assertions: [{ status: 'unknown' }] } });
  assert.deepEqual(telemetry.summary().verifyAssertions, { pass: 2, fail: 1, unknown: 2 });
});

test('exports deduplicate formats and sum measured bytes', () => {
  assert.deepEqual(sample().summary().exportFormats, ['glb', 'obj']);
  assert.equal(sample().summary().exportBytes, 1792);
  const { telemetry } = fixture();
  telemetry.recordExport({ format: 'fbx' });
  telemetry.recordExport({ format: 'obj', bytes: 20 });
  assert.equal(telemetry.summary().exportBytes, null, 'a partial byte sum must not claim a complete total');
});

test('wrapper preserves schemas, synchronous return identity, receiver and arguments', () => {
  const { telemetry, advance } = fixture();
  const result = Object.freeze({ ok: true, data: { value: 7 } });
  const args = { action: 'query' }; const context = { session: 'test' };
  const tool = {
    name: 'blender_scene_query', parameters: { type: 'object' }, outputSchema: { type: 'object' }, output: { schema: {} },
    execute(received, exec) {
      assert.equal(this.name, 'blender_scene_query');
      assert.equal(received, args); assert.equal(exec, context); advance(12); return result;
    },
  };
  const wrapped = attachTelemetryToTool(tool, telemetry);
  assert.notEqual(wrapped, tool);
  for (const field of ['parameters', 'outputSchema', 'output']) assert.equal(wrapped[field], tool[field]);
  const returned = wrapped.execute(args, context);
  assert.deepEqual(returned, result); assert.equal(returned, result);
  assert.equal(telemetry.summary().toolCallsTotal, 1);
  assert.equal(telemetry.toolCalls[0].elapsedMs, 12);
  assert.equal(telemetry.toolCalls[0].ok, true);
  assert.deepEqual(Object.keys(returned), ['ok', 'data']);
});

test('wrapper counts synchronous throws and rethrows the exact error', () => {
  const { telemetry, advance } = fixture();
  const error = Object.assign(new Error('failure'), { code: 'RUNTIME_UNAVAILABLE' });
  const wrapped = attachTelemetryToTool({ name: 'broken', execute() { advance(9); throw error; } }, telemetry);
  assert.throws(() => wrapped.execute({ action: 'query' }), cause => cause === error);
  assert.equal(telemetry.summary().toolCallsTotal, 1);
  assert.equal(telemetry.toolCalls[0].errorCode, 'RUNTIME_UNAVAILABLE');
  assert.equal(telemetry.toolCalls[0].ok, false);
  assert.equal(telemetry.toolCalls[0].elapsedMs, 9);
});

test('wrapper preserves async values and rejected error identity', async () => {
  const { telemetry, advance } = fixture();
  const result = { status: 'pass', assertions: [] };
  const error = Object.assign(new Error('async failure'), { errorCode: 'ASYNC_FAILURE' });
  const wrapped = attachTelemetryToTool({ name: 'async_tool', async execute({ action }) {
    advance(4); if (action === 'reject') throw error; return result;
  } }, telemetry);
  assert.equal(await wrapped.execute({ action: 'resolve' }), result);
  await assert.rejects(wrapped.execute({ action: 'reject' }), cause => cause === error);
  assert.deepEqual(telemetry.summary().toolCallsByTool, { async_tool: 2 });
  assert.equal(telemetry.toolCalls[1].errorCode, 'ASYNC_FAILURE');
});

test('diagnostic failures do not replace tool results or errors', async () => {
  const error = new Error('original'); const result = { value: 1 };
  const sink = { recordToolCall() { throw new Error('sink unavailable'); } };
  assert.equal(attachTelemetryToTool({ name: 'sync', execute: () => result }, sink).execute(), result);
  const rejected = attachTelemetryToTool({ name: 'async', execute: async () => { throw error; } }, sink);
  await assert.rejects(rejected.execute(), cause => cause === error);
});

test('shape validator accepts empty and measured summaries and identifies field paths', () => {
  assert.deepEqual(assertTelemetryShape(fixture().telemetry.summary()), { ok: true, violations: [] });
  assert.deepEqual(assertTelemetryShape(sample().summary()), { ok: true, violations: [] });
  const summary = sample().summary();
  for (const field of Object.keys(summary)) {
    const incomplete = { ...summary }; delete incomplete[field];
    assert.deepEqual(assertTelemetryShape(incomplete), { ok: false, violations: [`${field}: missing field`] });
  }
  for (const field of Object.keys(summary)) {
    assert.deepEqual(assertTelemetryShape({ ...summary, [field]: 'wrong' }), { ok: false, violations: [`${field}: invalid type or value`] });
  }
  assert.deepEqual(assertTelemetryShape({ ...summary, toolCallsByTool: { broken: -1 }, verifyAssertions: { pass: 1, fail: '0' } }).violations,
    ['toolCallsByTool.broken: invalid type or value', 'verifyAssertions.fail: invalid type or value', 'verifyAssertions.unknown: missing field']);
  assert.equal(assertTelemetryShape(null).ok, false);
});

test('summary is deterministic, detached, and reflects the latest geometry and IoU', () => {
  const { telemetry, advance } = fixture();
  telemetry.recordRender({ trianglesEvaluated: 10 }); telemetry.recordReferenceDiff({ silhouetteIoU: 0.1 });
  advance(50); telemetry.recordRender({ trianglesEvaluated: 20 }); telemetry.recordReferenceDiff({ silhouetteIoU: 0.9 });
  const first = telemetry.summary(); advance(1000);
  assert.deepEqual(telemetry.summary(), first, 'summary must not sample the clock');
  assert.equal(first.totalElapsedMs, 50);
  assert.equal(first.finalTrianglesEvaluated, 20); assert.equal(first.silhouetteIoU, 0.9);
  const measured = sample(); const snapshot = measured.summary();
  snapshot.toolCallsByTool.blender_verify = 100; snapshot.stageTimingsMs.model = 99;
  snapshot.verifyAssertions.fail = 100; snapshot.exportFormats.push('fake'); measured.toolCalls[2].errorCode = 'changed';
  assert.deepEqual(measured.summary(), sample().summary());
  assert.equal(measured.toolCalls[2].errorCode, 'SCRIPT_EXEC_FAILED');
});

test('stages measure completed intervals and accumulate repeated stage names', () => {
  const { telemetry, advance } = fixture();
  assert.throws(() => telemetry.endStage('model'), /Stage not active/);
  telemetry.stage('model'); advance(10);
  assert.equal(telemetry.summary().stageTimingsMs, null);
  assert.throws(() => telemetry.stage('model'), /Stage already active/);
  telemetry.stage('verify'); advance(5); telemetry.endStage('verify'); telemetry.endStage('model');
  telemetry.stage('model'); advance(2); telemetry.endStage('model');
  assert.deepEqual(telemetry.summary().stageTimingsMs, { verify: 5, model: 17 });
  assert.equal(telemetry.summary().totalElapsedMs, 17);
});

test('invalid measurements fail before modifying counters', () => {
  const { telemetry } = fixture(); const original = telemetry.summary();
  assert.throws(() => telemetry.recordToolCall('', 'query'), /tool/);
  assert.throws(() => telemetry.recordToolCall('tool', 'query', { elapsedMs: -1 }), /elapsedMs/);
  assert.throws(() => telemetry.recordScriptExec({ rollbacks: -1 }), /rollbacks/);
  assert.throws(() => telemetry.recordVerify({ status: 'pass' }), /verifyAssertions/);
  assert.throws(() => telemetry.recordVerify({ assertions: [{ status: 'inconclusive' }] }), /verifyAssertions/);
  assert.throws(() => telemetry.recordReferenceDiff({ silhouetteIoU: 2 }), /silhouetteIoU/);
  assert.throws(() => telemetry.recordRender({ trianglesEvaluated: 1.5 }), /finalTrianglesEvaluated/);
  assert.throws(() => telemetry.recordExport({ format: 'obj', bytes: NaN }), /exportBytes/);
  assert.deepEqual(telemetry.summary(), original);
});

// A reproducible sample from actual collector calls, suitable for harness reports.
console.log(`TELEMETRY_SAMPLE=${JSON.stringify(sample().summary())}`);
