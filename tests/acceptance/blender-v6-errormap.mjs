import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile, mkdtemp, mkdir, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createBlenderCoordinator } from '../../targets/three-d/environment.js';
import { createBlenderTools, mapBlenderErrorCode } from '../../targets/three-d/tools.js';
import { validateToolInput } from '../../tools/blender/schema.js';

const runtimeGeneration = 'a'.repeat(32);

function kernelError(code, details = {}) {
  return Object.assign(new Error(`mock kernel ${code}`), { code, details });
}

async function fixture(t, { errorCode, errorDetails = {} } = {}) {
  const workspaceRoot = await mkdtemp(join(tmpdir(), 'blender-v6-errormap-'));
  await mkdir(join(workspaceRoot, 'assets'), { recursive: true });
  t.after(() => rm(workspaceRoot, { recursive: true, force: true }));
  const context = { workspaceKey: `workspace:v6-errormap:${process.pid}`, owner: `session_v6_errormap:${process.pid}`, workspaceRoot };
  const calls = [];
  const viewport = {
    status: () => ({ connection: { connected: true, runtimeGeneration, hello: { version: '5.3.0' } } }),
    async command(request) {
      calls.push(structuredClone(request));
      if (errorCode) throw kernelError(errorCode, errorDetails);
      return { items: [], truncated: false };
    },
  };
  const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
  const record = coordinator.record(context);
  const tools = new Map(createBlenderTools({ getViewport: () => viewport, coordinator, resolveContext: async () => context })
    .map(tool => [tool.name, tool]));
  const invoke = async (name, args) => {
    const input = validateToolInput(name, args);
    assert.deepEqual(input, { valid: true, errors: [] }, `input contract for ${name}: ${JSON.stringify(input.errors)}`);
    return tools.get(name).execute(args, {});
  };
  return { workspaceRoot, context, record, calls, invoke };
}

function queryArgs(record) {
  return { action: 'query', targetId: record.targetId, generation: record.generation, kind: 'full' };
}

test('INSTANCE_LIMIT_EXCEEDED maps to RESOURCE_LIMIT and preserves rollback evidence', async t => {
  const f = await fixture(t, { errorCode: 'INSTANCE_LIMIT_EXCEEDED', errorDetails: { rolledBack: true, effectState: 'none' } });
  await assert.rejects(f.invoke('blender_scene_query', queryArgs(f.record)), error => {
    assert.equal(error.code, 'RESOURCE_LIMIT');
    assert.equal(error.details.runtimeCode, 'INSTANCE_LIMIT_EXCEEDED');
    assert.equal(error.details.rolledBack, true);
    assert.equal(error.details.effectState, 'none');
    assert.equal(error.details.committedSteps, 0);
    return true;
  });
});

test('unknown Blender runtime code keeps INTERNAL fallback semantics', async t => {
  const f = await fixture(t, { errorCode: 'UNKNOWN_V6_RUNTIME_CODE' });
  await assert.rejects(f.invoke('blender_scene_query', queryArgs(f.record)), error => {
    assert.equal(error.code, 'INTERNAL');
    assert.equal(error.details.runtimeCode, 'UNKNOWN_V6_RUNTIME_CODE');
    assert.equal(error.details.effectState, 'none');
    return true;
  });
});

test('public tool envelope maps ASSET_PATH_ESCAPE to FORBIDDEN', async t => {
  const f = await fixture(t, { errorCode: 'ASSET_PATH_ESCAPE' });
  await writeFile(join(f.workspaceRoot, 'assets', 'safe.png'), Buffer.from('fixture'));
  await assert.rejects(f.invoke('blender_project', {
    action: 'loadAsset', targetId: f.record.targetId, generation: f.record.generation,
    assetKind: 'image', path: 'assets/safe.png', colorspace: 'sRGB', name: 'safe',
  }), error => {
    assert.equal(error.code, 'FORBIDDEN');
    assert.equal(error.details.runtimeCode, 'ASSET_PATH_ESCAPE');
    return true;
  });
});

test('runtime error inventory has an explicit non-INTERNAL mapping', async () => {
  const files = {
    core: ['core/errors.js', /^\s{2}([A-Z][A-Z0-9_]+):\s*\[/gmu],
    schema: ['schemas/blender/errors.v1.json', /"code":\s*"([A-Z][A-Z0-9_]+)"/gu],
    viewport: ['targets/three-d/runtime.js', /new ViewportError\(\s*'([A-Z][A-Z0-9_]+)'/gu],
    runtime: ['targets/three-d/agent_runtime.py', /CommandError\(\s*'([A-Z][A-Z0-9_]+)'/gu],
    gn: ['targets/three-d/dsh_blender_kit/gn.py', /code\s*=\s*"([A-Z][A-Z0-9_]+)"/gu],
  };
  const codes = new Set(['BLENDER_COMMAND_FAILED', 'SCRIPT_ERROR', 'ROLLBACK_FAILED']);
  for (const [, [path, pattern]] of Object.entries(files)) {
    const source = await readFile(path, 'utf8');
    for (const match of source.matchAll(pattern)) codes.add(match[1]);
  }
  const mapped = [...codes].sort().map(runtimeCode => ({ runtimeCode, publicCode: mapBlenderErrorCode(runtimeCode) ?? 'INTERNAL' }));
  const unresolved = mapped.filter(row => row.publicCode === 'INTERNAL' && row.runtimeCode !== 'INTERNAL');
  assert.deepEqual(unresolved, [], `unmapped Blender runtime codes: ${JSON.stringify(unresolved)}`);
  console.log(`V6 Blender runtime error map: ${JSON.stringify(mapped)}`);
});
