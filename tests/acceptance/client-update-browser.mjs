import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { launchBrowser, loadPlugin } from './panel-browser.mjs';

test('the running page can defer one build and refresh for the next one', async t => {
  const browser = await launchBrowser();
  t.after(() => browser.close());
  const page = await browser.newPage();
  page.setDefaultTimeout(5000);
  const { buildId } = JSON.parse(await readFile(new URL('../../dist/client-build.json', import.meta.url)));
  let current = buildId;
  let loads = 0;
  await page.route('http://panel.test/**', route => {
    if (route.request().url().endsWith('/client-build')) return route.fulfill({ json: { ok: true, clientBuild: current } });
    loads++;
    return route.fulfill({ contentType: 'text/html', body: '<main></main>' });
  });
  await page.goto('http://panel.test/');
  await loadPlugin(page);
  const notice = page.locator('[data-utb-client-build-notice]');
  const check = () => page.waitForResponse(r => r.url().endsWith('/client-build'));
  const initial = check();
  await page.evaluate(() => {
    const slot = window.panelSlots.find(s => s.spec.id === 'ui-testing.client-build');
    ReactDOM.createRoot(document.querySelector('main')).render(React.createElement(slot.component));
  });
  await initial;
  assert.equal(await notice.count(), 0);
  for (const id of ['111111111111', '222222222222']) {
    current = id;
    await page.evaluate(() => window.dispatchEvent(new Event('online')));
    await notice.waitFor();
    assert.ok((await notice.innerText()).includes(buildId));
    assert.ok((await notice.innerText()).includes(id));
    if (id === '111111111111') {
      await page.getByRole('button', { name: '稍后' }).click();
      await notice.waitFor({ state: 'detached' });
    }
  }
  assert.equal(loads, 1);
  await Promise.all([page.waitForEvent('load'), page.getByRole('button', { name: '刷新客户端' }).click()]);
  assert.equal(loads, 2);
});
