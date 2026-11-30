import test from 'node:test';
import assert from 'node:assert/strict';
import { createBlenderCoordinator } from '../../targets/three-d/environment.js';
import { createBlenderTools } from '../../targets/three-d/tools.js';

function fixture(kernelResult, toolName = 'blender_control') {
  const context = { workspaceKey: 'workspace:control-output', owner: 'fixture-session' };
  const calls = [];
  const viewport = {
    status: () => ({ connection: { connected: true, runtimeGeneration: 'a'.repeat(32), hello: { version: '5.3.0' } } }),
    async command(request) {
      calls.push(structuredClone(request));
      if (typeof kernelResult === 'function') return kernelResult(request, calls.length);
      if (kernelResult instanceof Error) throw kernelResult;
      return structuredClone(kernelResult);
    },
  };
  const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
  const record = coordinator.record(context);
  const tool = createBlenderTools({ getViewport: () => viewport, coordinator,
    resolveContext: async () => context }).find(item => item.name === toolName);
  const invoke = (action, extra = {}) => tool.execute({ action, targetId: record.targetId, generation: record.generation, ...extra });
  return { calls, record, invoke };
}

test('checkpoint projects the runtime receipt to the declared output fields', async () => {
  const f = fixture({ checkpointId: 'cp_1', label: 'test', owner: null, status: 'runtime-status', sceneRevision: 99 });
  const result = await f.invoke('checkpoint', { label: 'test' });
  assert.equal(result.ok, true, 'the envelope output schema accepted the result');
  assert.equal(result.data.checkpointId, 'cp_1');
  assert.equal(result.data.label, undefined);
  assert.equal(result.data.owner, undefined, 'null allowlisted fields are omitted');
  assert.equal(result.data.status, 'checkpointed');
  assert.equal(result.data.sceneRevision, f.record.sceneRevision);
  assert.equal(f.calls.at(-1).op, 'control.checkpoint');
});

test('rollback drops restored and reports the rollback status', async () => {
  const f = fixture({ restored: true, checkpointId: 'cp_1' });
  const result = await f.invoke('rollback', { checkpointId: 'cp_1' });
  assert.equal(result.ok, true, 'the envelope output schema accepted the result');
  assert.equal(result.data.checkpointId, 'cp_1');
  assert.equal(result.data.restored, undefined);
  assert.equal(result.data.status, 'rolled_back');
  assert.equal(f.calls.at(-1).op, 'control.rollback');
});

test('checkpoint does not leak unknown runtime fields', async () => {
  const f = fixture({ checkpointId: 'cp_1', someUnknownField: 'x' });
  const result = await f.invoke('checkpoint');
  assert.equal(result.ok, true, 'unknown runtime fields do not invalidate the envelope');
  assert.equal(result.data.someUnknownField, undefined);
  assert.deepEqual(Object.keys(result.data).sort(), ['checkpointId', 'sceneRevision', 'status']);
});

function kernelError(code, details) {
  const error = new Error('mock kernel failure');
  error.code = code;
  if (details !== undefined) error.details = details;
  return error;
}

test('rollback preserves unknown effectState from kernel error details', async () => {
  const f = fixture(kernelError('ROLLBACK_FAILED', { effectState: 'unknown' }));
  await assert.rejects(f.invoke('rollback', { checkpointId: 'cp_1' }), error => {
    assert.equal(error.details.effectState, 'unknown');
    return true;
  });
});

test('script errors preserve committed effectState from kernel error details', async () => {
  const f = fixture(kernelError('SCRIPT_ERROR', { effectState: 'committed' }));
  await assert.rejects(f.invoke('rollback', { checkpointId: 'cp_1' }), error => {
    assert.equal(error.details.effectState, 'committed');
    return true;
  });
});

test('unreachable checkpoints map to a non-retryable state conflict', async () => {
  const f = fixture(kernelError('CHECKPOINT_UNREACHABLE', { effectState: 'none', checkpointId: 'cp_1', staleReason: 'export' }));
  await assert.rejects(f.invoke('rollback', { checkpointId: 'cp_1' }), error => {
    assert.equal(error.code, 'REVISION_CONFLICT');
    assert.equal(error.category, 'state');
    assert.equal(error.retryable, false);
    assert.equal(error.details.runtimeCode, 'CHECKPOINT_UNREACHABLE');
    assert.equal(error.details.effectState, 'none');
    assert.equal(error.details.checkpointId, 'cp_1');
    assert.equal(error.details.staleReason, 'export');
    return true;
  });
});

test('kernel errors without an effectState default to none', async () => {
  const f = fixture(kernelError('SCRIPT_ERROR'));
  await assert.rejects(f.invoke('rollback', { checkpointId: 'cp_1' }), error => {
    assert.equal(error.details.effectState, 'none');
    return true;
  });
});

test('scene apply preserves first-batch BUSY with no committed steps', async () => {
  for (const details of [{ effectState: 'none' }, undefined]) {
    const f = fixture(kernelError('BLENDER_BUSY', details), 'blender_scene_apply');
    const sceneRevision = f.record.sceneRevision;
    await assert.rejects(f.invoke('apply', { mode: 'apply', ops: [
      { stepId: 'step_1', opId: 'collection.ensure', opVersion: 1, args: { sceneId: 'scn_busy' } },
    ] }), error => {
      assert.equal(error.code, 'BUSY');
      assert.equal(error.category, 'state');
      assert.equal(error.retryable, true);
      assert.equal(error.details.runtimeCode, 'BLENDER_BUSY');
      assert.equal(error.details.effectState, 'none');
      assert.equal(error.details.committedSteps, 0);
      return true;
    });
    assert.equal(f.calls.length, 1);
    assert.equal(f.calls[0].op, 'scene.apply');
    assert.equal(f.record.sceneRevision, sceneRevision);
    assert.equal(f.record.dirty, false);
  }
});

test('unmapped runtime errors map to their public taxonomy codes and preserve runtimeCode', async (t) => {
  for (const [runtimeCode, publicCode] of [
    ['OVERWRITE_REQUIRED', 'PROJECT_CONFLICT'],
    ['TARGET_MISMATCH', 'GENERATION_MISMATCH'],
    ['UNMANAGED_WRITE', 'FORBIDDEN'],
    ['TIMEOUT', 'OPERATION_TIMEOUT'],
  ]) {
    await t.test(`${runtimeCode} maps to ${publicCode}`, async () => {
      const f = fixture(kernelError(runtimeCode));
      await assert.rejects(f.invoke('rollback', { checkpointId: 'cp_1' }), error => {
        assert.equal(error.code, publicCode);
        assert.equal(error.details.runtimeCode, runtimeCode);
        return true;
      });
    });
  }
});

test('scene apply reports unknown when the second batch fails after committed steps', async () => {
  const f = fixture((request, callCount) => {
    if (callCount === 2) throw kernelError('BLENDER_BUSY', { effectState: 'none' });
    return { results: request.payload.ops.map(({ opId }) => ({ opId })) };
  }, 'blender_scene_apply');
  const sceneRevision = f.record.sceneRevision;
  const ops = Array.from({ length: 33 }, (_, index) => ({
    stepId: `step_${index + 1}`, opId: 'collection.ensure', opVersion: 1, args: { sceneId: 'scn_batches' },
  }));
  await assert.rejects(f.invoke('apply', { mode: 'apply', ops }), error => {
    assert.equal(error.code, 'BUSY');
    assert.equal(error.details.runtimeCode, 'BLENDER_BUSY');
    assert.equal(error.details.effectState, 'unknown');
    assert.equal(error.details.committedSteps, 32);
    return true;
  });
  assert.deepEqual(f.calls.map(request => [request.op, request.payload.ops.length]), [
    ['scene.apply', 32], ['scene.apply', 1],
  ]);
  assert.equal(f.record.sceneRevision, sceneRevision + 1);
  assert.equal(f.record.dirty, true);
});
