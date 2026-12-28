import { chromium } from 'playwright-core';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';

const require = createRequire(import.meta.url);

export async function launchBrowser() {
  const executablePath = process.env.DSH_ACCEPTANCE_CHROME;
  return chromium.launch(executablePath ? { executablePath } : { channel: 'chrome' });
}

// Exercise the packaged client through its actual module factory and slot registrations.
// The page belongs to the test, no DSH profile or running session is touched.
export async function loadPlugin(page) {
  for (const name of ['react', 'react-dom']) {
    await page.addScriptTag({ path: join(dirname(require.resolve(name)), 'umd', `${name}.production.min.js`) });
  }
  await page.evaluate(() => {
    window.panelSlots = [];
    window.__ModuleLoader__ = { load({ factory }) {
      const plugin = factory(name => {
        if (name === 'react') return window.React;
        if (name === 'react-dom') return window.ReactDOM;
        throw new Error(`Unknown module ${name}`);
      });
      plugin.apply({
        get() {},
        slots: {
          inject(name, callback) { return callback(); },
          register(spec, component) { window.panelSlots.push({ spec, component }); },
        },
      });
    } };
  });
  await page.addScriptTag({ path: join(import.meta.dirname, '../../dist/client.js') });
}
