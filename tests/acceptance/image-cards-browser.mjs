import { test } from 'node:test';
import assert from 'node:assert/strict';
import { launchBrowser, loadPlugin } from './panel-browser.mjs';

// Real browser and packaged components. Only slot props and the attachment service are fixtures.
test('image cards render, zoom, and retain evidence when attachment loading fails', async t => {
  const browser = await launchBrowser();
  t.after(() => browser.close());
  const page = await browser.newPage();
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await loadPlugin(page);
  const tools = ['browser_screenshot', 'browser_vision_image', 'browser_vision_compare',
    'android_screenshot', 'android_vision_image', 'android_vision_compare', 'android_vision_act',
    'android_vision_check', 'android_evidence', 'blender_capture', 'blender_job'];
  await page.evaluate(names => {
    const canvas = document.createElement('canvas');
    canvas.width = 160;
    canvas.height = 90;
    canvas.getContext('2d').fillRect(0, 0, 160, 90);
    const url = canvas.toDataURL();
    function useDisclosure() {
      const [expanded, change] = React.useState(false);
      return { expanded, toggle: () => change(value => !value) };
    }
    function loadImage({ attachmentId }) {
      if (attachmentId === 'android_evidence') throw new Error('unknown attachment');
      if (attachmentId === 'blender_job') return Promise.reject(new Error('expired attachment'));
      return Promise.resolve(url);
    }
    const root = document.body.appendChild(document.createElement('main'));
    ReactDOM.createRoot(root).render(names.map(toolName => {
      const matches = window.panelSlots.filter(({ spec }) => spec.name === 'tool.call.toolview' && spec.key === toolName);
      if (matches.length !== 1) throw new Error(`Expected one registration for ${toolName}, got ${matches.length}`);
      const content = [{ type: 'image', attachment: { attachmentId: toolName } },
        { type: 'text', text: JSON.stringify({ toolName, width: 160, height: 90 }) }];
      return React.createElement(matches[0].component, { key: toolName, toolName, block: { content }, useDisclosure, loadImage });
    }));
  }, tools);
  for (const tool of tools) {
    const card = page.locator(`[data-ui-testing-image-card="${tool}"]`);
    const header = card.locator('[aria-expanded]');
    assert.match(await header.innerText(), /160×90/);
    await header.press('Enter');
    await card.locator('summary').click();
    assert.equal(JSON.parse(await card.locator('pre:visible').innerText()).toolName, tool);
    const image = card.locator('img');
    if (tool === 'android_evidence' || tool === 'blender_job') {
      assert.equal(await image.count(), 0);
    } else {
      await image.waitFor({ state: 'visible' });
      assert.deepEqual(await image.evaluate(async node => {
        await node.decode();
        return [node.naturalWidth, node.naturalHeight];
      }), [160, 90]);
      if (tool === 'android_screenshot') {
        await image.click();
        const viewer = page.locator('[data-ui-testing-lightbox-image]');
        await viewer.hover();
        await page.mouse.wheel(0, -120);
        await page.waitForFunction(() => {
          const image = document.querySelector('[data-ui-testing-lightbox-image]');
          return image && new DOMMatrix(getComputedStyle(image).transform).a > 1;
        });
        await page.keyboard.press('Escape');
        await viewer.waitFor({ state: 'detached' });
      }
    }
    await header.click();
    assert.equal(await header.getAttribute('aria-expanded'), 'false');
  }
  assert.equal(await page.locator('[data-ui-testing-card-fallback]').count(), 0);
  assert.deepEqual(errors, []);
});
