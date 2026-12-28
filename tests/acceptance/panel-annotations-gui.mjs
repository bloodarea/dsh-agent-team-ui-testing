// node tests/acceptance/panel-annotations-gui.mjs (after npm run build:client)
import assert from 'node:assert/strict';
import { createAndroidRuntime } from '../../targets/android/runtime.js';
import { launchBrowser, loadPlugin } from './panel-browser.mjs';

const device = { id: 'phone', serial: 'usb', transportId: '7', physicalId: 'physical', auth: 'authorized' };
const runtime = createAndroidRuntime({
  visual: { dispose() {}, drop() {} },
  devices: { list: async () => ({ devices: [device] }), connect: async () => ({ device }), verify: async () => device },
  operations: { async execute(_, action) {
    if (action === 'frame') return { width: 360, height: 640, png: Buffer.alloc(0) };
  } },
});
const call = (action, args = {}) => runtime.request(action, args,
  { sessionId: 'root', workspaceKey: 'test', actor: 'agent', actorSessionId: 'test' });
const browser = await launchBrowser();
const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
const errors = [];
let reads = 0;
page.on('pageerror', e => errors.push(e.message));
page.setDefaultTimeout(6000);
try {
  const { tabs: [tab] } = await call('state');
  await call('device.connect', { id: device.id, tabId: tab.id });
  const state = await call('state');
  const identity = { tabId: tab.id, generation: state.tabs[0].generation };
  await call('frame', identity);
  let doc = await call('annotation.read', identity);
  const write = async shapes => {
    doc = await call('annotation.write', { ...identity, geometryVersion: doc.geometryVersion,
      expectedRevision: doc.revision, shapes });
  };
  const shape = { id: 'agent_mark-7', type: 'rect', x: 25, y: 40, width: 120, height: 70, color: '#ff0000', strokeWidth: 3, stroke: true, fill: false };
  for (let revision = doc.revision; revision < 7; revision++) await write([shape]);
  assert.equal(doc.revision, 7);
  let fault = 'dependency';
  const url = 'https://panel.test/';
  let loads = 0;
  await page.route('**/*', async route => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (req.url() === url) {
      loads++;
      return route.fulfill({ contentType: 'text/html', body: '<main style="height:95vh"></main>' });
    }
    if (path === '/plugins/ui-testing/config') return route.fulfill({ json: {
      ok: true, revision: 1, resolved: { environment: 'android', source: { sessionId: 'root' } },
      catalog: [{ id: 'android', label: 'Android' }],
    } });
    if (path === '/plugins/ui-testing/android/frame') return route.fulfill({
      headers: { 'X-Android-Width': '360', 'X-Android-Height': '640', 'X-Android-Geometry-Version': String(doc.geometryVersion) },
      contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="360" height="640"/>',
    });
    if (path !== '/plugins/ui-testing/android/command') return route.abort();
    const { action, args } = req.postDataJSON();
    if (action === 'state') return route.fulfill({ json: state });
    if (action === 'annotation.read') {
      reads++;
      if (fault === 'dependency') return route.fulfill({ status: 503, json: { ok: false, error: '缺少依赖 jpeg-js' } });
      const result = await call(action, args);
      if (fault === 'invalid') result.shapes.at(-1).id = 'bad id';
      return route.fulfill({ json: result });
    }
    if (action === 'annotation.write') errors.push('Unexpected write');
    return route.fulfill({ json: {} });
  });
  await page.goto(url);
  await loadPlugin(page);
  await page.evaluate(() => {
    const panel = window.panelSlots.find(slot => slot.spec.name === 'main').component;
    const root = ReactDOM.createRoot(document.querySelector('main'));
    window.showPanel = visible => root.render(React.createElement(panel,
      { sessionId: 'root', useTabInfo: () => ({ tab: { visible } }) }));
    window.showPanel(true);
  });
  const notice = page.locator('[data-utb-android-annot-notice]');
  const entry = page.locator('[data-utb-android-annot-entry]');
  const retry = page.locator('[data-utb-android-annot-retry]');
  await notice.getByText(/jpeg-js/).waitFor();
  assert.ok(await entry.isDisabled());
  fault = '';
  await retry.click();
  await notice.waitFor({ state: 'hidden' });
  await entry.click();
  const first = page.locator(`[data-utb-annot-id="${shape.id}"]`);
  await first.waitFor();
  console.log('PASS dependency visible, retry, toolbar, revision 7');
  fault = 'invalid';
  const second = { ...shape, id: 'agent_mark-8', y: 155 };
  await write([shape, second]);
  assert.equal(doc.revision, 8);
  await notice.waitFor();
  assert.ok(await first.isVisible());
  fault = '';
  await page.locator(`[data-utb-annot-id="${second.id}"]`).waitFor();
  await notice.waitFor({ state: 'hidden' });
  assert.equal(await page.locator('[data-utb-annot-id]').count(), 2);
  console.log('PASS invalid ID reported, recovered revision 8 without reload');
  await page.evaluate(() => window.showPanel(false));
  await first.waitFor({ state: 'hidden' });
  await write([{ ...shape, id: 'agent_mark-9' }]);
  await page.evaluate(() => window.showPanel(true));
  await page.locator('[data-utb-annot-id="agent_mark-9"]').waitFor();
  assert.equal(await first.count(), 0);
  assert.equal(loads, 1);
  console.log('PASS revision 9 after restoring sidebar visibility');
  assert.deepEqual(errors, []);
} catch (error) {
  console.error({ reads, errors, body: (await page.locator('body').innerText()).slice(0, 350) });
  throw error;
} finally {
  await browser.close();
  await runtime.dispose();
}
