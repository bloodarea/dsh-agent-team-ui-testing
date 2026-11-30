import test, { after } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { registerHooks } from 'node:module';
import { fileURLToPath } from 'node:url';

const runtimeUrl = new URL('../../targets/three-d/runtime.js', import.meta.url).href;
const seamKey = 'dsh.acceptance.blender-v6-workspace-root';
const createdInstances = [];
let nextPid = 52000;

globalThis[Symbol.for(seamKey)] = {
  createInstance(options) {
    // This is a spawn-time snapshot: a real instance chooses its child env from these options.
    const spawnEnv = {};
    if (options.workspaceRoot !== null && options.workspaceRoot !== undefined) {
      spawnEnv.DSH_BLENDER_WORKSPACE_ROOT = options.workspaceRoot;
    }
    const instance = {
      pid: ++nextPid,
      options: { ...options },
      spawnEnv,
      frameCalls: [],
      commandCalls: [],
      async frame(request, projectPath) {
        this.frameCalls.push({ request, projectPath });
        return { instance: this, operation: 'frame' };
      },
      async command(request, signal, projectPath) {
        this.commandCalls.push({ request, signal, projectPath });
        if (request.op === 'asset.load' && this.spawnEnv.DSH_BLENDER_WORKSPACE_ROOT === undefined) {
          throw Object.assign(new Error('Kernel has no startup workspace root.'), { code: 'ASSET_WORKSPACE_UNBOUND' });
        }
        return { instance: this, operation: 'command' };
      },
      async dispose() {},
    };
    createdInstances.push(instance);
    return instance;
  },
};

const hook = registerHooks({
  load(url, context, nextLoad) {
    if (url !== runtimeUrl) return nextLoad(url, context);
    const source = readFileSync(fileURLToPath(url), 'utf8');
    const anchor = 'function createBlenderInstance(options = {}) {';
    assert.equal(source.split(anchor).length, 2, 'runtime test seam remains anchored to one instance factory');
    const replacement = `${anchor}${String.fromCharCode(10)}  return globalThis[Symbol.for(${JSON.stringify(seamKey)})].createInstance(options);`;
    return { format: 'module', source: source.replace(anchor, replacement), shortCircuit: true };
  },
});

const { createBlenderViewport } = await import('../../targets/three-d/runtime.js');
const rootA = resolve(process.cwd(), 'workspace-root-a');
const rootB = resolve(process.cwd(), 'workspace-root-b');
const signal = new AbortController().signal;
const request = op => ({ id: `root-test-${op}`, targetId: 'target_root_test', generation: 1, op, payload: {} });

// Root adoption only updates pool binding. The kernel was started without
// DSH_BLENDER_WORKSPACE_ROOT, so a later loadAsset must still fail closed with
// ASSET_WORKSPACE_UNBOUND; that is expected and must not be papered over here.
test('a: adopts a requested root for an already-running rootless instance', async () => {
  const viewport = createBlenderViewport();
  const allocatedBefore = createdInstances.length;
  try {
    const framed = await viewport.frame({ size: [64, 64] }, signal, 'workspace:adopt');
    const adopted = await viewport.command(request('scene.query'), signal, 'workspace:adopt', undefined, rootA);
    assert.strictEqual(adopted.instance, framed.instance, 'frame and command reuse the same mock instance');
    assert.equal(adopted.instance.pid, framed.instance.pid);
    assert.equal(createdInstances.filter(instance => instance === framed.instance).length, 1);
    assert.equal(createdInstances.length - allocatedBefore, 1);
  } finally {
    await viewport.dispose();
  }
});

test('b: rejects a different root for an instance started with a root', async () => {
  const viewport = createBlenderViewport();
  const allocatedBefore = createdInstances.length;
  try {
    await viewport.frame({ size: [64, 64] }, signal, 'workspace:conflict', undefined, rootA);
    await assert.rejects(
      viewport.command(request('scene.query'), signal, 'workspace:conflict', undefined, rootB),
      error => error.code === 'ASSET_WORKSPACE_UNBOUND' && error.status === 409,
    );
    assert.equal(createdInstances.length - allocatedBefore, 1, 'conflicting root does not allocate a replacement instance');
  } finally {
    await viewport.dispose();
  }
});

test('c: adopting a root does not retrofit the already-started kernel env', async () => {
  const viewport = createBlenderViewport();
  try {
    await viewport.frame({ size: [64, 64] }, signal, 'workspace:kernel-env');
    const instance = createdInstances.at(-1);
    const startupOptions = { ...instance.options };
    const startupEnv = { ...instance.spawnEnv };
    await assert.rejects(
      viewport.command(request('asset.load'), signal, 'workspace:kernel-env', undefined, rootA),
      error => error.code === 'ASSET_WORKSPACE_UNBOUND' && error.message === 'Kernel has no startup workspace root.',
    );
    assert.equal(instance.commandCalls.at(-1).request.op, 'asset.load');
    assert.deepEqual(instance.options, startupOptions);
    assert.deepEqual(instance.spawnEnv, startupEnv);
    assert.equal(instance.options.workspaceRoot, null);
    assert.equal(instance.spawnEnv.DSH_BLENDER_WORKSPACE_ROOT, undefined);
    // Expected: the kernel's loadAsset check sees no startup root and fails closed with
    // ASSET_WORKSPACE_UNBOUND; the runtime must not fabricate a late child-process env value.
  } finally {
    await viewport.dispose();
  }
});

test('d: repeated calls without a root retain rootless reuse behavior', async () => {
  const viewport = createBlenderViewport();
  const allocatedBefore = createdInstances.length;
  try {
    const framed = await viewport.frame({ size: [64, 64] }, signal, 'workspace:no-root');
    const commanded = await viewport.command(request('scene.query'), signal, 'workspace:no-root');
    assert.strictEqual(commanded.instance, framed.instance);
    assert.equal(createdInstances.length - allocatedBefore, 1);
    assert.equal(createdInstances.at(-1), framed.instance);
    assert.equal(framed.instance.options.workspaceRoot, null);
    assert.deepEqual(framed.instance.spawnEnv, {});
  } finally {
    await viewport.dispose();
  }
});

after(() => {
  hook.deregister();
  delete globalThis[Symbol.for(seamKey)];
});
