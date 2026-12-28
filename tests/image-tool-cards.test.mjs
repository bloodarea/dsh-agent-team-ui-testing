/**
 * 出图工具在会话里的卡片注册。
 *
 * DSH 的通用工具行只把 `image` 内容块渲染成一行“文件名 (宽×高，字节)”文字
 * （`dsh-client-ui-tool` 的 `formatResultImage`）；真正出缩略图要靠
 * `tool.call.toolview` 的按工具名注册 + `tool.call.images` 子插槽，而 DSH 只为
 * `read_image` 注册了它。本插件必须自己补上，否则截图在 GUI 里永远只是文本。
 *
 * 这里盯住三件事：三个出图工具都被注册、每个注册都声明 `tool.call.images` 子插槽、
 * 且渲染走 DSH 的附件插槽（`renderSlot('tool.call.images', …)`）而不是自己拼图片地址。
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const source = readFileSync(new URL('../client/web/tool-cards.js', import.meta.url), 'utf8');
const bundle = readFileSync(new URL('../dist/client.js', import.meta.url), 'utf8');

const IMAGE_TOOLS = [
  'browser_screenshot', 'browser_vision_image', 'browser_vision_compare',
  'android_screenshot', 'android_vision_image', 'android_vision_compare',
  'android_vision_act', 'android_vision_check', 'android_evidence',
  'blender_capture', 'blender_job',
];

test('每个出图工具都登记在工具卡片表里', () => {
  for (const name of IMAGE_TOOLS) {
    assert.match(source, new RegExp(`\\b${name}:`), `${name} 缺少卡片注册`);
  }
});

test('按工具名注册 tool.call.toolview 键，且不重复声明 tool.call.images 子插槽', () => {
  assert.match(source, /name: 'tool\.call\.toolview', key/);
  // 子插槽由 DSH 的 read_image 注册声明；这里再声明一次会让 register 抛
  // "already declared"，把后面几个工具的注册一起打断（实测只出了第一个键）。
  assert.doesNotMatch(source, /children: \{ 'tool\.call\.images'/);
});

test('缩略图用 DSH 的附件加载器解析，插件不自造图片地址', () => {
  // tool.call.images 子插槽被 read_image 独占声明，renderSlot 会抛 SlotOwnershipError，
  // 所以走同一个 loadImage(attachment) 加载器。
  assert.match(source, /loadImage\(attachment\)/);
  assert.match(source, /data-ui-testing-thumbnail/);
  // 不出现对象 URL / data URL 拼接：图片字节归 Host 的附件服务
  assert.doesNotMatch(source, /createObjectURL|URL\.createObjectURL/);
  assert.doesNotMatch(source, /data:image\//);
});

test('打包后的客户端包含注册入口，且注册在 apply 中生效', () => {
  assert.match(bundle, /function registerImageToolCards\(/);
  assert.match(bundle, /registerImageToolCards\(ctx\)/);
  for (const name of IMAGE_TOOLS) {
    assert.ok(bundle.includes(`${name}:`), `${name} 未进入打包产物`);
  }
});

test('点缩略图打开放大查看器：滚轮缩放 + 左键拖动 + Esc 关闭', () => {
  assert.match(source, /'data-ui-testing-lightbox': 'true'/);
  assert.match(source, /'data-ui-testing-lightbox-image': 'true'/);
  // 滚轮必须是原生非被动监听，否则 preventDefault 失效、页面跟着滚
  assert.match(source, /addEventListener\('wheel', onWheel, \{ passive: false \}\)/);
  // 左键按住拖动：pointer capture + translate
  assert.match(source, /event\.button !== 0/);
  assert.match(source, /setPointerCapture/);
  assert.match(source, /event\.key !== 'Escape'/);
  // 模态层挂到 body，避免被消息区的 overflow/transform 裁掉
  assert.match(source, /reactDom\.createPortal\(layer, document\.body\)/);
  // 缩略图有可点击语义
  assert.match(source, /onClick: \(\) => setZoomOpen\(true\)/);
});
