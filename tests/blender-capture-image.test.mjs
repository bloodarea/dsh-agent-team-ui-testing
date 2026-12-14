/**
 * Blender 采集图的交付：附件化 + 工具结果附图。
 *
 * 产品要求是“Blender 的采集图要和 Web 一样在会话里回显”。Web 侧靠工具结果里的
 * `image` 内容块（卡片和模型都读它）；Blender 侧原本只有纯文本 JSON，所以这里盯住
 * 四件事：
 *   1. 采集值本身仍满足 `additionalProperties: false` 的输出 schema（附件不进 data）；
 *   2. 附件保存成功时，`blender_capture` 的 render 先给 image 块；
 *   3. 任务结果（异步渲染取回）同样能附图，进度/失败/取消不能附图；
 *   4. 附件服务缺失或抛错时降级为纯文本，采集产物字段一个不少。
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createBlenderCoordinator } from '../targets/three-d/environment.js';
import { createBlenderCapture, createBlenderTools } from '../targets/three-d/tools.js';
import { ArtifactStore, encodeRgbaPng } from '../targets/three-d/spec/index.js';
import { validateToolOutput } from '../tools/blender/schema.js';

const width = 64; const height = 48;
/** ArtifactStore 的 artifactId 是内容寻址的，不同像素才有不同身份；测试据此隔离缓存。 */
const pngOf = fill => encodeRgbaPng(width, height, new Uint8Array(width * height * 4).fill(fill));

function fakeAttachments() {
  const saved = [];
  return {
    saved,
    service: {
      async saveImage(input) {
        saved.push(input);
        return {
          attachmentId: 'sha256:blender-test', mediaType: input.mediaType,
          bytes: input.data.length, width, height, name: input.name,
        };
      },
    },
  };
}

async function fixture(t, { attachments, fill = 200 } = {}) {
  const rootDir = await mkdtemp(join(tmpdir(), 'blender-capture-image-'));
  t.after(() => rm(rootDir, { recursive: true, force: true }));
  const png = pngOf(fill);
  const context = { workspaceKey: 'workspace:image', owner: 'session_image', projectPath: 'fixture.blend' };
  const runtimeGeneration = 'a'.repeat(32);
  const viewport = {
    status: () => ({ connection: { connected: true, runtimeGeneration, hello: { version: '5.3.0' } } }),
    probe: async () => ({ available: true, compatible: true, version: '5.3.0' }),
    frame: async () => ({ png, generation: runtimeGeneration, workspace: 'layout', shading: 'SOLID' }),
  };
  const coordinator = createBlenderCoordinator({ getViewport: () => viewport });
  const record = coordinator.record(context);
  const live = { targetId: record.targetId, generation: record.generation };
  const store = new ArtifactStore({ rootDir: join(rootDir, 'artifacts'), authorize: request => request.authorizeStore?.(request) ?? false });
  const artifactStore = { put: request => store.put(request) };
  const getAttachments = typeof attachments === 'function' ? attachments : () => attachments;
  const tools = new Map(createBlenderTools({
    getViewport: () => viewport, coordinator, resolveContext: async () => context, artifactStore,
    capture: createBlenderCapture({ getViewport: () => viewport, getArtifactStore: () => artifactStore, getAttachments }),
  }).map(tool => [tool.name, tool]));
  const invoke = (name, args) => tools.get(name).execute(args, { signal: AbortSignal.timeout(30000) });
  const capture = args => invoke('blender_capture', { action: 'capture', ...live, source: 'agentView', ...args });
  const render = (name, value) => tools.get(name).output.render({}, value);
  return { invoke, capture, render };
}

test('采集值不因附件而变形：输出 schema 仍然通过，且不含附件字段', async t => {
  const attachments = fakeAttachments();
  const f = await fixture(t, { attachments: attachments.service });
  const result = await f.capture();
  assert.deepEqual(validateToolOutput('blender_capture', result), { valid: true, errors: [] });
  assert.equal(Object.hasOwn(result.data, 'attachment'), false);
  assert.equal(attachments.saved.length, 1, '每次采集保存一次图片附件');
  assert.equal(attachments.saved[0].mediaType, 'image/png');
  assert.ok(attachments.saved[0].name.endsWith('.png'));
});

test('采集成功时工具结果里先给 image 块，再是原样 JSON', async t => {
  const attachments = fakeAttachments();
  const f = await fixture(t, { attachments: attachments.service });
  const result = await f.capture();
  const blocks = f.render('blender_capture', result);
  assert.equal(blocks.length, 2);
  assert.equal(blocks[0].type, 'image');
  assert.equal(blocks[0].attachment.attachmentId, 'sha256:blender-test');
  // 工具结果要求无损 JSON：附件里不能出现 undefined 字段，否则宿主会拒收渲染结果。
  assert.equal(Object.values(blocks[0].attachment).some(value => value === undefined), false);
  assert.deepEqual(JSON.parse(JSON.stringify(blocks[0].attachment)), blocks[0].attachment);
  assert.equal(blocks[1].type, 'text');
  assert.deepEqual(JSON.parse(blocks[1].text), result);
});

test('任务结果取回时同样附图，进度与失败保持纯文本', async t => {
  const attachments = fakeAttachments();
  const f = await fixture(t, { attachments: attachments.service });
  const result = await f.capture();
  const settled = { ok: true, tool: 'blender_job', action: 'result', effectState: 'committed',
    data: { jobId: 'job_1', state: 'succeeded', status: 'complete', progress: 1, result: result.data } };
  const blocks = f.render('blender_job', settled);
  assert.equal(blocks[0].type, 'image');
  assert.equal(blocks[0].attachment.attachmentId, 'sha256:blender-test');

  for (const value of [
    { ok: true, tool: 'blender_job', action: 'status', effectState: 'none', data: { jobId: 'job_2', state: 'running', status: 'running', progress: 0.4 } },
    { ok: true, tool: 'blender_job', action: 'result', effectState: 'unknown', data: { jobId: 'job_3', state: 'failed', status: 'failed', progress: 1, error: { code: 'BLENDER_FRAME_FAILED' } } },
  ]) {
    const textBlocks = f.render('blender_job', value);
    assert.equal(textBlocks.length, 1);
    assert.equal(textBlocks[0].type, 'text');
  }
});

test('收据阶段（queued，图片还没产生）不伪造图片', async t => {
  const attachments = fakeAttachments();
  const f = await fixture(t, { attachments: attachments.service });
  const receipt = { ok: true, tool: 'blender_capture', action: 'capture', effectState: 'none',
    data: { jobId: 'job_9', status: 'queued', source: 'render' } };
  const blocks = f.render('blender_capture', receipt);
  assert.equal(blocks.length, 1);
  assert.equal(blocks[0].type, 'text');
});

test('附件服务缺失或抛错时降级为纯文本，采集产物字段完整', async t => {
  const cases = [
    { fill: 11, attachments: () => undefined },
    { fill: 22, attachments: () => ({ saveImage: async () => { throw new Error('store offline'); } }) },
  ];
  for (const { fill, attachments } of cases) {
    const f = await fixture(t, { attachments, fill });
    const result = await f.capture();
    assert.deepEqual(validateToolOutput('blender_capture', result), { valid: true, errors: [] });
    assert.equal(typeof result.data.artifactId, 'string');
    assert.equal(result.data.mediaType, 'image/png');
    const blocks = f.render('blender_capture', result);
    assert.equal(blocks.length, 1);
    assert.equal(blocks[0].type, 'text');
  }
});

test('不产出图片的 Blender 工具保持纯文本', async t => {
  const attachments = fakeAttachments();
  const f = await fixture(t, { attachments: attachments.service });
  await f.capture();
  const value = { ok: true, tool: 'blender_view', action: 'get', data: { cameraId: 'cam' } };
  const blocks = f.render('blender_view', value);
  assert.equal(blocks.length, 1);
  assert.equal(blocks[0].type, 'text');
});
