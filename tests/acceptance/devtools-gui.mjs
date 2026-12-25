#!/usr/bin/env node
/**
 * Real-GUI acceptance for the Chrome DevTools floating window.
 *
 * Builds its OWN isolated DSH web instance: fresh temporary DSH_HOME, copied web-profile config,
 * a read-only node_modules symlink, an ephemeral loopback port (never 3080/3081) and `--no-open`.
 * The launch token is read from the instance's own stdout and never printed, logged or reported.
 *
 * A trusted click opens the empty portal. Navigation and tab selection load the selected page's
 * native inspector in its iframe. CDP verifies the inspector document and Elements content in
 * the iframe execution context. The suite also checks top-level targets, preview continuity, and
 * the UI's close behavior with and without a selected page.
 *
 * Run:  node tests/acceptance/devtools-gui.mjs
 * Env:  DSH_BIN (default `dsh`), DSH_ACCEPTANCE_CHROME / DSH_REAL_BROWSER_CHROME
 *         (default tests/acceptance/chrome-wrapper.sh), DSH_DEVTOOLS_GUI_TIMEOUT_MS (default 360000).
 * Exit codes: 0 pass (environment NOT_RUN may still be recorded), 1 assertion failure, 2 blocked/fatal.
 * Evidence: tests/acceptance/runs/devtools-gui-<stamp>/ and tests/acceptance/evidence/devtools-gui-<stamp>/.
 */
import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync } from 'node:fs';
import { mkdir, mkdtemp, readFile, rm, symlink, writeFile } from 'node:fs/promises';
import { createServer } from 'node:net';
import { createServer as createHttpServer } from 'node:http';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const STAMP = new Date().toISOString().replace(/[:.]/g, '-');
const RUN_DIR = join(HERE, 'runs', `devtools-gui-${STAMP}-${process.pid}`);
const EVIDENCE_DIR = join(HERE, 'evidence', `devtools-gui-${STAMP}`);
const DEFAULT_PROFILE = join(process.env.HOME || '', '.dsh', 'profiles', 'web');
const CHROME_BIN = process.env.DSH_ACCEPTANCE_CHROME || process.env.DSH_REAL_BROWSER_CHROME || join(HERE, 'chrome-wrapper.sh');
const DSH_BIN = process.env.DSH_BIN || 'dsh';
const CHROME_PROFILE_PREFIX = 'dsh-devtools-gui-';
const DSH_HOME_PREFIX = 'dsh-devtools-gui-home-';
const TOTAL_TIMEOUT_MS = Number(process.env.DSH_DEVTOOLS_GUI_TIMEOUT_MS || 360000) || 360000;

const logLines = [];
function log(line = '') {
  const text = String(line);
  logLines.push(text);
  console.log(text);
}
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const errorMessage = (error) => String((error && error.stack) || (error && error.message) || error);

const state = { token: '', cookie: '', chrome: undefined, fixture: undefined, dsh: undefined, scopeHeaders: null, exceptions: [], evidence: [] };
function sanitize(text) {
  let value = String(text === undefined || text === null ? '' : text);
  if (state.token) value = value.split(state.token).join('[REDACTED_TOKEN]');
  value = value.replace(/([?&]token=)[^\s&"'<>]+/g, '$1[REDACTED_TOKEN]');
  if (state.cookie) {
    for (const pair of state.cookie.split('; ')) {
      const eq = pair.indexOf('=');
      if (eq > 0) value = value.split(pair.slice(eq + 1)).join('[REDACTED_COOKIE]');
    }
  }
  return value;
}
function waitFor(check, { timeoutMs = 15000, intervalMs = 100, label = 'condition' } = {}) {
  return new Promise((resolve, reject) => {
    const started = Date.now();
    let lastError;
    const tick = async () => {
      try {
        const value = await check();
        if (value) return resolve(value);
      } catch (error) { lastError = error; }
      if (Date.now() - started >= timeoutMs) {
        return reject(new Error(`timed out after ${timeoutMs}ms waiting for ${label}${lastError ? ` (last: ${errorMessage(lastError)})` : ''}`));
      }
      setTimeout(tick, intervalMs);
    };
    tick();
  });
}
async function pickPort() {
  for (let attempt = 0; attempt < 20; attempt += 1) {
    const port = await new Promise((resolve, reject) => {
      const server = createServer();
      server.once('error', reject);
      server.listen(0, '127.0.0.1', () => {
        const address = server.address();
        server.close(() => resolve(address.port));
      });
    });
    if (port !== 3080 && port !== 3081) return port;
  }
  throw new Error('could not allocate a non-3080/3081 loopback port');
}

/* ------------------------------------------------------------------------------------------------
 * Checks / NOT_RUN.
 * ---------------------------------------------------------------------------------------------- */
const checks = [];
const notRuns = [];
const observations = {};
function safeValue(value) {
  try {
    const text = JSON.stringify(value);
    return text === undefined ? String(value) : JSON.parse(text.replace(/[\u2028\u2029]/g, ' '));
  } catch { return String(value); }
}
function check(id, label, pass, expected, actual) {
  checks.push({ id, label, pass: Boolean(pass), expected: safeValue(expected), actual: safeValue(actual) });
  log(`  [${pass ? 'PASS' : 'FAIL'}] ${id} ${label}`);
  if (!pass) log(`         expected: ${JSON.stringify(expected)}\n         actual  : ${JSON.stringify(actual)}`);
}
function notRun(id, label, reason, detail) {
  notRuns.push({ id, label, reason: String(reason), detail: safeValue(detail) });
  log(`  [NOT_RUN] ${id} ${label} — ${reason}`);
}

/* ------------------------------------------------------------------------------------------------
 * CDP client (Node 22 global WebSocket).
 * ---------------------------------------------------------------------------------------------- */
class Cdp {
  constructor(url) { this.url = url; this.nextId = 1; this.pending = new Map(); this.listeners = new Set(); this.closed = false; }
  connect() {
    return new Promise((resolve, reject) => {
      const ws = new WebSocket(this.url);
      this.ws = ws;
      ws.onopen = () => resolve(this);
      ws.onerror = () => reject(new Error('cdp open failed'));
      ws.onclose = () => {
        this.closed = true;
        for (const entry of this.pending.values()) entry.reject(new Error('cdp closed'));
        this.pending.clear();
      };
      ws.onmessage = (event) => {
        let message;
        try { message = JSON.parse(event.data); } catch { return; }
        if (message.id !== undefined) {
          const entry = this.pending.get(message.id);
          if (!entry) return;
          this.pending.delete(message.id);
          if (message.error) entry.reject(new Error(`${message.error.message || 'cdp error'} [${entry.method}]`));
          else entry.resolve(message.result);
          return;
        }
        for (const listener of this.listeners) listener(message);
      };
    });
  }
  send(method, params = {}, timeoutMs = 30000, sessionId) {
    if (this.closed) return Promise.reject(new Error('cdp closed'));
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject, method });
      this.ws.send(JSON.stringify({ id, method, params, sessionId }));
      const timer = setTimeout(() => {
        if (this.pending.has(id)) { this.pending.delete(id); reject(new Error('cdp timeout: ' + method)); }
      }, timeoutMs);
      timer.unref?.();
    });
  }
  on(listener) { this.listeners.add(listener); return () => this.listeners.delete(listener); }
  close() { try { if (this.ws) this.ws.close(); } catch { /* ignore */ } }
}

async function launchChrome(bin) {
  const profileDir = await mkdtemp(join(tmpdir(), CHROME_PROFILE_PREFIX));
  const proc = spawn(bin, [
    '--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profileDir}`,
    '--no-first-run', '--no-default-browser-check', '--disable-gpu', '--hide-scrollbars',
    '--mute-audio', '--window-size=1440,900', 'about:blank',
  ], { stdio: ['ignore', 'ignore', 'pipe'] });
  let stderr = '';
  proc.stderr.on('data', (chunk) => { stderr = (stderr + String(chunk)).slice(-2000); });
  try {
    const devtoolsPort = await waitFor(async () => {
      try {
        const text = await readFile(join(profileDir, 'DevToolsActivePort'), 'utf8');
        const port = Number(text.split('\n')[0]);
        return port > 0 ? port : undefined;
      } catch { return undefined; }
    }, { timeoutMs: 20000, label: 'GUI Chromium DevToolsActivePort' });
    const list = await fetch(`http://127.0.0.1:${devtoolsPort}/json/list`).then((response) => response.json());
    const page = list.find((target) => target.type === 'page');
    if (!page) throw new Error('no page target in GUI chromium');
    const cdp = new Cdp(page.webSocketDebuggerUrl);
    await cdp.connect();
    return { proc, profileDir, devtoolsPort, cdp, stderrTail: () => stderr };
  } catch (error) {
    try { proc.kill('SIGKILL'); } catch { /* ignore */ }
    await rm(profileDir, { recursive: true, force: true }).catch(() => {});
    throw error;
  }
}

async function pageEvaluate(expression, { timeoutMs = 20000 } = {}) {
  const result = await state.chrome.cdp.send('Runtime.evaluate', {
    expression, returnByValue: true, awaitPromise: true, userGesture: true,
  }, timeoutMs);
  if (result.exceptionDetails) {
    const text = result.exceptionDetails.exception && result.exceptionDetails.exception.description
      ? result.exceptionDetails.exception.description : result.exceptionDetails.text;
    throw new Error('GUI evaluation failed: ' + String(text).slice(0, 500));
  }
  return result.result ? result.result.value : undefined;
}

/* ------------------------------------------------------------------------------------------------
 * Isolated DSH (same isolation as viewport-gui.mjs; never 3080/3081).
 * ---------------------------------------------------------------------------------------------- */
async function prepareDshHome() {
  const home = await mkdtemp(join(tmpdir(), DSH_HOME_PREFIX));
  const profileDir = join(home, 'profiles', 'web');
  await mkdir(profileDir, { recursive: true });
  const files = ['package.json', 'cordis.patch.yml', 'compatibility.json', 'pnpm-lock.yaml', 'cordis.yml'];
  const copied = [];
  for (const name of files) {
    const source = join(DEFAULT_PROFILE, name);
    if (!existsSync(source)) continue;
    await writeFile(join(profileDir, name), await readFile(source));
    copied.push(name);
  }
  const nodeModules = join(DEFAULT_PROFILE, 'node_modules');
  if (!existsSync(nodeModules)) throw new Error(`user profile node_modules missing: ${nodeModules}`);
  await symlink(nodeModules, join(profileDir, 'node_modules'), 'dir');
  return { home, profileDir, copied };
}

async function startIsolatedDsh() {
  const { home, profileDir, copied } = await prepareDshHome();
  const port = await pickPort();
  const proc = spawn(DSH_BIN, ['web', '--port', String(port), '--no-open'], {
    env: {
      ...process.env,
      DSH_HOME: home,
      DSH_PROFILE: 'web',
      DSH_UI_TESTING_CHROME: process.env.DSH_UI_TESTING_CHROME || CHROME_BIN,
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  let output = '';
  const capture = (chunk) => { output += String(chunk); };
  proc.stdout.on('data', capture);
  proc.stderr.on('data', capture);
  proc.on('exit', (code, signal) => log(`[dsh] exited code=${code} signal=${signal}`));
  state.dsh = { proc, home, profileDir, port, copied, output: () => output, base: `http://127.0.0.1:${port}` };
  const pattern = new RegExp(`dsh web: (http://127\\.0\\.0\\.1:${port}/\\?token=([A-Za-z0-9_-]+))`);
  const matched = await waitFor(() => {
    const match = pattern.exec(output);
    return match ? { url: match[1], token: match[2] } : undefined;
  }, { timeoutMs: 120000, intervalMs: 250, label: 'isolated dsh launch URL' });
  state.token = matched.token;
  state.dsh.launchUrl = matched.url;
  await waitFor(async () => {
    try {
      const response = await fetch(state.dsh.base + '/', { signal: AbortSignal.timeout(3000) });
      return response.status < 500;
    } catch { return false; }
  }, { timeoutMs: 40000, intervalMs: 400, label: 'isolated dsh HTTP listener' });
  return state.dsh;
}

async function authenticate(launchUrl) {
  const response = await fetch(launchUrl, { redirect: 'manual', signal: AbortSignal.timeout(20000) });
  const cookies = response.headers.getSetCookie();
  if (!cookies.length) throw new Error(`launch URL did not issue a cookie (status ${response.status})`);
  const simplified = cookies.map((value) => value.split(';')[0]);
  state.cookie = simplified.join('; ');
  return simplified;
}

/* ------------------------------------------------------------------------------------------------
 * GUI helpers.
 * ---------------------------------------------------------------------------------------------- */
async function guiReady(timeoutMs = 45000) {
  return waitFor(async () => {
    const info = await pageEvaluate(`({
      ready: document.readyState,
      boot: !!window.__DSH_BOOT__,
      root: !!(document.querySelector('#root') && document.querySelector('#root').children.length),
    })`);
    return info && info.ready === 'complete' && info.boot && info.root ? info : undefined;
  }, { timeoutMs, label: 'GUI shell ready' });
}
async function dismissShellDialogs() {
  const dismissed = await pageEvaluate(`(() => {
    let closed = 0;
    for (const dialog of [...document.querySelectorAll('[role="dialog"]')]) {
      const button = [...dialog.querySelectorAll('button')].find((node) => /关闭|close/i.test((node.getAttribute('aria-label') || '') + (node.textContent || '')));
      if (button) { button.click(); closed += 1; }
    }
    return closed;
  })()`);
  if (dismissed) await sleep(700);
}
async function ensureLeftSidebar() {
  const expanded = await pageEvaluate(`(() => {
    if (document.querySelector('button[aria-label="收起侧边栏"]')) return true;
    const expand = document.querySelector('button[aria-label="展开侧边栏"]');
    if (expand) { expand.click(); return false; }
    return false;
  })()`);
  if (!expanded) await sleep(400);
}
async function openPanel() {
  await dismissShellDialogs();
  await ensureLeftSidebar();
  await waitFor(async () => {
    const clicked = await pageEvaluate(`(() => {
      const button = document.querySelector('button[aria-label="更多"]:not(.utb-btn)');
      if (!button) return 'no-more';
      button.click();
      return 'clicked';
    })()`);
    if (clicked !== 'clicked') return undefined;
    await sleep(350);
    return pageEvaluate(`(() => {
      const direct = [...document.querySelectorAll('.utb-menu-row')].find((el) => (el.textContent || '').includes('调试视图'));
      const fallback = direct || [...document.querySelectorAll('button, a, [role="menuitem"]')]
        .find((el) => (el.textContent || '').trim() === '调试视图');
      if (!fallback) return false;
      fallback.click();
      return true;
    })()`);
  }, { timeoutMs: 15000, intervalMs: 200, label: '更多 → 调试视图' });
  await waitFor(async () => pageEvaluate(`!!document.querySelector('.utb')`), { timeoutMs: 15000, label: 'debug panel mounted' });
}

function hookGuiEvents() {
  state.chrome.cdp.on((message) => {
    if (message.method === 'Network.requestWillBeSent') {
      const request = message.params.request || {};
      const headers = request.headers || {};
      const url = String(request.url || '');
      if (!state.scopeHeaders && url.startsWith(state.dsh.base + '/plugins/ui-testing/state')) {
        const version = headerValue(headers, 'x-ui-testing-scope-version');
        const sessionId = headerValue(headers, 'x-ui-testing-session-id');
        const binding = headerValue(headers, 'x-ui-testing-scope-binding');
        const special = headerValue(headers, 'x-ui-testing-scope');
        const captured = {};
        if (version) captured['X-UI-Testing-Scope-Version'] = version;
        if (sessionId) {
          captured['X-UI-Testing-Session-Id'] = sessionId;
          captured['X-UI-Testing-Scope-Tab'] = headerValue(headers, 'x-ui-testing-scope-tab') || 'primary';
        }
        else if (binding) captured['X-UI-Testing-Scope-Binding'] = binding;
        else if (special) captured['X-UI-Testing-Scope'] = special;
        if (captured['X-UI-Testing-Scope-Version']) {
          state.scopeHeaders = captured;
          log('[env] panel scope captured');
        }
      }
    }
    if (message.method === 'Runtime.exceptionThrown' && !message.sessionId) {
      const details = message.params.exceptionDetails || {};
      state.exceptions.push(String((details.exception && details.exception.description) || details.text).slice(0, 400));
    }
  });
}
function headerValue(headers, name) {
  if (!headers) return '';
  for (const [key, value] of Object.entries(headers)) if (String(key).toLowerCase() === name) return String(value);
  return '';
}

async function pageHostFetch(path, { method = 'GET', headers = {}, body } = {}) {
  const url = '/plugins/ui-testing' + path;
  const expression = `(async () => {
    const response = await fetch(${JSON.stringify(url)}, {
      method: ${JSON.stringify(method)},
      headers: ${JSON.stringify(headers)},
      ${body === undefined ? '' : `body: ${JSON.stringify(JSON.stringify(body))},`}
      credentials: 'same-origin',
      cache: 'no-store',
    });
    const text = await response.text();
    let json; try { json = JSON.parse(text); } catch { json = text; }
    return { status: response.status, json, text: String(text).slice(0, 600) };
  })()`;
  return pageEvaluate(expression);
}
function requireScope() {
  if (!state.scopeHeaders) throw new Error('panel scope headers not captured yet');
  return state.scopeHeaders;
}
async function hostState(binding) {
  const headers = binding
    ? { 'X-UI-Testing-Scope-Version': requireScope()['X-UI-Testing-Scope-Version'], 'X-UI-Testing-Scope-Binding': binding }
    : requireScope();
  const response = await pageHostFetch('/state', { headers });
  if (response.status !== 200 || !response.json || response.json.ok === false) {
    throw new Error(`GET /state -> ${response.status}: ${sanitize(response.text)}`);
  }
  return response.json;
}

/* Real trusted mouse click at viewport coordinates. */
async function clickAt(x, y) {
  await state.chrome.cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y, button: 'none', buttons: 0 });
  await state.chrome.cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', buttons: 1, clickCount: 1 });
  await state.chrome.cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', buttons: 0, clickCount: 1 });
  await sleep(120);
}
async function centerOf(selectorExpression) {
  const rect = await pageEvaluate(`(() => {
    const el = ${selectorExpression};
    if (!el) return null;
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return null;
    return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
  })()`);
  if (!rect) throw new Error('element not visible: ' + selectorExpression);
  return rect;
}
const MORE_SELECTOR = '.utb-more button[aria-label="更多"]';
const OPEN_SELECTOR = '[data-utb-devtools="open-window"]';
const WINDOW_SELECTOR = '[data-utb-devtools-window]';
const CLOSE_SELECTOR = `${WINDOW_SELECTOR} button[aria-label="关闭Chrome DevTools"]`;
const IFRAME_SELECTOR = `${WINDOW_SELECTOR} iframe[title="Chrome DevTools"]`;

async function clickSelector(selector) {
  const { x, y } = await centerOf(`document.querySelector(${JSON.stringify(selector)})`);
  await clickAt(x, y);
}

async function openDevtools() {
  await clickSelector(MORE_SELECTOR);
  await waitFor(() => pageEvaluate(`!!document.querySelector(${JSON.stringify(OPEN_SELECTOR)})`), { label: 'DevTools menu item' });
  await clickSelector(OPEN_SELECTOR);
}

async function devtoolsWindow() {
  return pageEvaluate(`(() => {
    const panel = document.querySelector(${JSON.stringify(WINDOW_SELECTOR)});
    if (!panel) return null;
    const iframe = panel.querySelector('iframe');
    return {
      status: panel.dataset.utbDevtoolsWindow,
      role: panel.getAttribute('role'),
      label: panel.getAttribute('aria-label'),
      portal: panel.parentElement === document.body,
      closeButton: !!panel.querySelector('button[aria-label="关闭Chrome DevTools"]'),
      text: panel.querySelector('[role="status"]')?.textContent || '',
      iframe: iframe ? { src: iframe.src, referrerPolicy: iframe.referrerPolicy, title: iframe.title } : null,
    };
  })()`);
}

async function selectedTab() {
  return pageEvaluate(`(() => {
    const panel = document.querySelector('.utb');
    const tab = panel?.querySelector('[data-utb-tab][aria-selected="true"]');
    return {
      id: tab?.dataset.utbTab || '',
      binding: panel?.dataset.utbScopeBinding || '',
      runtimeId: panel?.dataset.utbRuntimeId || '',
      count: panel?.querySelectorAll('[data-utb-tab]').length || 0,
    };
  })()`);
}

async function setAddressBar(url, binding) {
  const rect = await centerOf(`document.querySelector('.utb-addr')`);
  await clickAt(rect.x, rect.y);
  await state.chrome.cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'a', code: 'KeyA', windowsVirtualKeyCode: 65, modifiers: 2 });
  await state.chrome.cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'a', code: 'KeyA', windowsVirtualKeyCode: 65, modifiers: 2 });
  await state.chrome.cdp.send('Input.insertText', { text: url });
  await sleep(150);
  let value = await pageEvaluate(`document.querySelector('.utb-addr') ? document.querySelector('.utb-addr').value : null`);
  if (value !== url) {
    // Keyboard input can be swallowed by a controlled input in some shells: fall back to the
    // native value setter + a real input event so React's onChange updates the draft.
    value = await pageEvaluate(`(() => {
      const input = document.querySelector('.utb-addr');
      if (!input) return null;
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      setter.call(input, ${JSON.stringify(url)});
      input.dispatchEvent(new Event('input', { bubbles: true }));
      return input.value;
    })()`);
    await sleep(150);
  }
  const pressEnter = async () => {
    await state.chrome.cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 });
    await state.chrome.cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 });
  };
  await pressEnter();
  const changed = await waitFor(async () => {
    const snapshot = await hostState(binding);
    return String(snapshot.ui?.address || '') === url ? snapshot : undefined;
  }, { timeoutMs: 2500, intervalMs: 150, label: 'address-bar submit' }).catch(() => undefined);
  if (!changed) {
    // Last resort: submit the same form the Enter key would have submitted.
    await pageEvaluate(`(async () => {
      const input = document.querySelector('.utb-addr');
      const form = input && input.closest('form');
      if (form) form.requestSubmit();
      await new Promise((resolve) => setTimeout(resolve, 50));
      return true;
    })()`);
  }
  const consent = '[data-utb-consent-prompt] .utb-consent-accept';
  if (await pageEvaluate(`!!document.querySelector(${JSON.stringify(consent)})`)) await clickSelector(consent);
  (observations.addressBar ??= []).push({
    typed: url,
    inputValue: value,
    alert: await pageEvaluate(`(() => { const el = document.querySelector('.utb-sr[role="alert"]'); return el ? el.textContent : ''; })()`),
  });
  await sleep(200);
}

async function guiPageTargets() {
  const list = await fetch(`http://127.0.0.1:${state.chrome.devtoolsPort}/json/list`).then((response) => response.json());
  return list.filter((target) => target.type === 'page');
}
// Chrome can isolate inspector frames in a separate renderer. Track the default context for the
// actual iframe by its DOM frame ID in either the main CDP session or an attached iframe session.
async function watchFrameContexts(cdp) {
  const contexts = new Map();
  cdp.on(({ method, params, sessionId }) => {
    if (method === 'Target.attachedToTarget' && params.targetInfo.type === 'iframe') {
      cdp.send('Runtime.enable', {}, 10000, params.sessionId).catch(() => {});
    } else if (method === 'Runtime.executionContextCreated' && params.context.auxData?.isDefault) {
      const { id, auxData } = params.context;
      contexts.set(auxData.frameId, { id, sessionId });
    } else if (method === 'Runtime.executionContextDestroyed' || method === 'Runtime.executionContextsCleared' || method === 'Target.detachedFromTarget') {
      for (const [frameId, context] of contexts) {
        if (method === 'Target.detachedFromTarget' ? context.sessionId === params.sessionId
          : context.sessionId === sessionId && (method === 'Runtime.executionContextsCleared' || context.id === params.executionContextId)) {
          contexts.delete(frameId);
        }
      }
    }
  });
  await cdp.send('Runtime.enable');
  await cdp.send('Target.setAutoAttach', { autoAttach: true, waitForDebuggerOnStart: false, flatten: true });
  return contexts;
}

async function inspectorDocument(contexts, expectedUrl, marker) {
  const { cdp } = state.chrome;
  return waitFor(async () => {
    const { root } = await cdp.send('DOM.getDocument', { depth: 0 });
    const { nodeId } = await cdp.send('DOM.querySelector', { nodeId: root.nodeId, selector: IFRAME_SELECTOR });
    if (!nodeId) return undefined;
    const { node } = await cdp.send('DOM.describeNode', { nodeId });
    const context = contexts.get(node.frameId);
    if (!context) return undefined;
    const { result } = await cdp.send('Runtime.evaluate', {
      contextId: context.id,
      returnByValue: true,
      expression: `(() => {
        const marker = ${JSON.stringify(marker)};
        const containsMarker = (root) => (root.textContent || '').includes(marker)
          || [...root.querySelectorAll('*')].some((node) => node.shadowRoot && containsMarker(node.shadowRoot));
        return {
          url: location.href, ready: document.readyState, referrer: document.referrer,
          embedded: window.top !== window, markerFound: containsMarker(document),
        };
      })()`,
    }, 4000, context.sessionId);
    const document = result?.value;
    return document?.url === expectedUrl && document.ready === 'complete' && document.markerFound
      ? { ...document, frameId: node.frameId } : undefined;
  }, { timeoutMs: 20000, label: `inspector iframe renders ${marker}` });
}

async function previewAdvances(binding) {
  const before = Number((await hostState(binding)).seq || 0);
  const after = await waitFor(async () => {
    const seq = Number((await hostState(binding)).seq || 0);
    const decoded = await pageEvaluate(`document.querySelector('.utb-frame')?.naturalWidth > 0`);
    return decoded && seq > before ? seq : undefined;
  }, { timeoutMs: 15000, label: 'decoded GUI preview and advancing Host frame sequence' });
  return { before, after };
}

async function expectInspector(id, contexts, tab, url, marker) {
  const snapshot = await waitFor(async () => {
    const current = await hostState(tab.binding);
    return current.running && current.ui?.runtimeId === tab.binding && current.ui?.address === url
      && current.ui.devtools?.available === true ? current : undefined;
  }, { timeoutMs: 20000, label: `scoped inspector for ${url}` });
  const direct = new URL(snapshot.ui.devtools.url);
  const projection = await waitFor(async () => {
    const panel = await devtoolsWindow();
    if (panel?.status !== 'ready' || !panel.iframe?.src) return undefined;
    const frontend = new URL(panel.iframe.src);
    return frontend.hostname === '127.0.0.1' && frontend.origin !== direct.origin
      && /^\/[a-f0-9-]{36}\/devtools\/devtools_app\.html$/.test(frontend.pathname)
      && frontend.search === direct.search ? panel : undefined;
  }, { timeoutMs: 15000, label: `ready portal for ${tab.id}` });
  const inspectorUrl = projection.iframe.src;
  const document = await inspectorDocument(contexts, inspectorUrl, marker);
  check(id, `tab ${tab.id} embeds the Host inspector for ${new URL(url).pathname}`,
    projection.portal
      && projection.iframe.referrerPolicy === 'no-referrer' && document.embedded && document.referrer === '' && document.markerFound,
    { inspectorUrl, marker, embedded: true, referrer: '' }, { projection, document });
  return document;
}
async function captureGuiPng(name) {
  const shot = await state.chrome.cdp.send('Page.captureScreenshot', { format: 'png' });
  const buffer = Buffer.from(shot.data, 'base64');
  await writeFile(join(EVIDENCE_DIR, name), buffer);
  await writeFile(join(RUN_DIR, name), buffer);
  state.evidence.push({ name, bytes: buffer.length });
  return buffer.length;
}

/* ------------------------------------------------------------------------------------------------
 * Main.
 * ---------------------------------------------------------------------------------------------- */
async function main() {
  if (!existsSync(DEFAULT_PROFILE) || !existsSync(join(DEFAULT_PROFILE, 'node_modules'))) {
    notRun('ENV', 'isolated DSH instance', `user DSH profile missing at ${DEFAULT_PROFILE}`);
    return 0;
  }
  if (!existsSync(CHROME_BIN)) {
    notRun('ENV', 'headless Chromium', `chrome binary/wrapper missing: ${CHROME_BIN}`);
    return 0;
  }
  await mkdir(RUN_DIR, { recursive: true });
  await mkdir(EVIDENCE_DIR, { recursive: true });

  const markerPrefix = 'DEVTOOLS_GUI_MARKER_' + Date.now().toString(36);
  const fixtureMarkers = { '/first': `${markerPrefix}_FIRST`, '/second': `${markerPrefix}_SECOND` };
  state.fixture = createHttpServer((req, res) => {
    const marker = Object.hasOwn(fixtureMarkers, req.url) && fixtureMarkers[req.url];
    if (!marker) { res.writeHead(404).end(); return; }
    res.writeHead(200, { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store' });
    res.end(`<!doctype html><html><head><meta charset="utf-8"><title>DevTools GUI fixture</title></head>
<body><h1 id="marker">${marker}</h1><div id="tick">0</div>
<script>setInterval(() => { const t = document.getElementById('tick'); t.textContent = String(Number(t.textContent) + 1); }, 50);</script>
</body></html>`);
  });
  await new Promise((resolve) => state.fixture.listen(0, '127.0.0.1', resolve));
  const fixtureOrigin = `http://127.0.0.1:${state.fixture.address().port}`;
  const firstUrl = fixtureOrigin + '/first';
  const secondUrl = fixtureOrigin + '/second';

  const { scanPluginChromeProcesses } = await import(join(HERE, 'harness.mjs'));
  const baselineChromes = scanPluginChromeProcesses().map((entry) => entry.pid);
  const cleanup = async (reason) => {
    log(`\n[cleanup] ${reason}`);
    if (state.chrome) {
      try { state.chrome.cdp.close(); } catch { /* ignore */ }
      try { state.chrome.proc.kill('SIGTERM'); } catch { /* ignore */ }
      await sleep(500);
      try { state.chrome.proc.kill('SIGKILL'); } catch { /* ignore */ }
      await rm(state.chrome.profileDir, { recursive: true, force: true, maxRetries: 5 }).catch(() => {});
      state.chrome = undefined;
    }
    // Kill the isolated Host first, then reap the plugin Chromium it spawned. The child can be
    // created while the Host is already shutting down, so scan a few times with a bounded wait
    // instead of scanning once (a single scan leaves a late Chrome behind).
    const reapPluginChromium = async () => {
      let killed = 0;
      for (const entry of scanPluginChromeProcesses()) {
        if (baselineChromes.includes(entry.pid)) continue;
        if (!String(entry.profileDir).includes('dsh-ui-testing-')) continue;
        try { process.kill(entry.pid, 'SIGKILL'); killed += 1; log(`[cleanup] killed leftover plugin Chromium pid=${entry.pid}`); } catch { /* ignore */ }
        await rm(entry.profileDir, { recursive: true, force: true }).catch(() => {});
      }
      return killed;
    };
    if (state.dsh) {
      try { state.dsh.proc.kill('SIGTERM'); } catch { /* ignore */ }
      await sleep(800);
      try { state.dsh.proc.kill('SIGKILL'); } catch { /* ignore */ }
      await rm(state.dsh.home, { recursive: true, force: true, maxRetries: 5 }).catch(() => {});
      state.dsh = undefined;
    }
    if (state.fixture) { await new Promise((resolve) => state.fixture.close(resolve)); state.fixture = undefined; }
    for (let round = 0; round < 3; round += 1) {
      if (await reapPluginChromium() === 0) break;
      await sleep(500);
    }
    await sleep(500);
    await reapPluginChromium();
  };

  try {
    log(`[env] fixture: ${fixtureOrigin}`);
    log(`[env] chrome: ${CHROME_BIN}`);
    const dsh = await startIsolatedDsh();
    log(`[env] isolated DSH: ${dsh.base} (port ${dsh.port}); DSH_HOME is a temporary directory`);
    observations.isolatedDsh = { base: dsh.base, port: dsh.port, copied: dsh.copied };
    const cookies = await authenticate(dsh.launchUrl);
    state.chrome = await launchChrome(CHROME_BIN);
    const { cdp } = state.chrome;
    await cdp.send('Page.enable');
    hookGuiEvents();
    const contexts = await watchFrameContexts(cdp);
    await cdp.send('Network.enable');
    log(`[env] GUI chromium devtools port ${state.chrome.devtoolsPort}`);
    for (const cookie of cookies) {
      const eq = cookie.indexOf('=');
      await cdp.send('Network.setCookie', { name: cookie.slice(0, eq), value: cookie.slice(eq + 1), url: new URL(dsh.base).origin + '/' });
    }
    await cdp.send('Page.navigate', { url: dsh.launchUrl });
    await guiReady(45000);
    const location = await pageEvaluate('location.href');
    check('G0.1', 'isolated DSH GUI loads from an ephemeral non-3080/3081 port',
      dsh.port !== 3080 && dsh.port !== 3081 && String(location).startsWith(dsh.base), { base: dsh.base }, { location, port: dsh.port });
    check('G0.2', 'launch token is exchanged away and never appears in the run log',
      !String(location).includes('token=') && !logLines.join('\n').includes(state.token), { tokenInLocation: false, tokenInLog: false },
      { location: sanitize(location) });
    const served = await pageEvaluate(`(async () => {
      const boot = window.__DSH_BOOT__;
      const entry = boot && Array.isArray(boot.entries) ? boot.entries.find((candidate) => candidate.id === 'dsh-agent-team-ui-testing') : undefined;
      if (!entry || !entry.url) return null;
      const response = await fetch(entry.url, { credentials: 'same-origin', cache: 'no-store' });
      return { rev: entry.rev || '', text: await response.text() };
    })()`);
    const servedDigest = served ? createHash('sha256').update(served.text).digest('hex') : '';
    const servedHasDevtools = Boolean(served && served.text.includes('data-utb-devtools-window') && served.text.includes('open-window'));
    observations.servedClient = { rev: served?.rev || '', bytes: served ? Buffer.byteLength(served.text, 'utf8') : 0, sha256: servedDigest.slice(0, 24), hasDevtoolsCode: servedHasDevtools };
    check('G0.3', 'GUI serves the client with the floating DevTools window', servedHasDevtools, true, observations.servedClient);

    log('\n--- G1 open the floating window while cold ---');
    await openPanel();
    await waitFor(() => state.scopeHeaders, { label: 'panel scope headers' });
    check('G1.1', 'debug panel loads without a page exception', state.exceptions.length === 0, [], state.exceptions.slice(0, 3));
    const initial = await hostState();
    const primaryBinding = initial.ui?.runtimeId;
    if (!primaryBinding) throw new Error('the initial scoped state did not identify the primary runtime');
    if (initial.running) {
      await waitFor(() => pageEvaluate(`!!document.querySelector('[data-utb-tab-close="primary"]')`), { label: 'primary tab close button' });
      await clickSelector('[data-utb-tab-close="primary"]');
    }
    await waitFor(async () => (await hostState(primaryBinding)).running === false && !(await selectedTab()).id,
      { label: 'cold primary with no selected tab' });
    const guiIds = async () => (await guiPageTargets()).map(({ id }) => id).sort();
    const originalGuiIds = await guiIds();
    const checkGuiTargets = async (id) => {
      const currentIds = await guiIds();
      check(id, 'GUI keeps the same top-level page targets', JSON.stringify(currentIds) === JSON.stringify(originalGuiIds), originalGuiIds, currentIds);
    };
    await openDevtools();
    const empty = await waitFor(async () => {
      const panel = await devtoolsWindow();
      return panel?.status === 'empty' ? panel : undefined;
    }, { label: 'empty DevTools portal' });
    check('G1.2', 'a trusted click opens the empty body portal with an accessible close button',
      empty.portal && empty.role === 'dialog' && empty.label === 'Chrome DevTools' && empty.closeButton
        && empty.iframe === null && empty.text.includes('没有选中'),
      { status: 'empty', label: 'Chrome DevTools', iframe: null, closeButton: true }, empty);
    await checkGuiTargets('G1.3');

    log('\n--- G2 navigate the primary tab and load the native inspector ---');
    await setAddressBar(firstUrl, primaryBinding);
    const primary = await waitFor(async () => {
      const tab = await selectedTab();
      return tab.id === 'primary' && tab.runtimeId === primaryBinding ? { ...tab, binding: primaryBinding } : undefined;
    }, { label: 'selected primary tab and runtime' });
    const first = await expectInspector('G2.1', contexts, primary, firstUrl, fixtureMarkers['/first']);
    const previewOpen = await previewAdvances(primary.binding);
    check('G2.2', 'the GUI preview decodes and Host frames advance with the inspector open', previewOpen.after > previewOpen.before, 'increasing seq', previewOpen);
    await checkGuiTargets('G2.3');
    await captureGuiPng('devtools-floating-window.png');

    log('\n--- G3 switch the open inspector between two GUI tabs ---');
    await clickSelector('[data-utb-tab-new="strip"]');
    const secondary = await waitFor(async () => {
      const tab = await selectedTab();
      return tab.id && tab.id !== primary.id && tab.count === 2 && tab.binding && tab.binding !== primary.binding
        && tab.runtimeId === tab.binding ? tab : undefined;
    }, { label: 'second selected tab with its own runtime binding' });
    await setAddressBar(secondUrl, secondary.binding);
    const second = await expectInspector('G3.1', contexts, secondary, secondUrl, fixtureMarkers['/second']);
    check('G3.2', 'switching tabs mounts a distinct inspector iframe for the new target',
      second.url !== first.url && second.frameId !== first.frameId,
      { differentUrl: true, differentFrame: true }, { first, second });
    await clickSelector('[data-utb-tab="primary"] .utb-tab-label');
    await waitFor(async () => (await selectedTab()).id === primary.id, { label: 'primary reselected' });
    await expectInspector('G3.3', contexts, primary, firstUrl, fixtureMarkers['/first']);
    await checkGuiTargets('G3.4');

    log('\n--- G4 close the floating window and confirm preview continuity ---');
    await clickSelector(CLOSE_SELECTOR);
    await waitFor(async () => !(await devtoolsWindow()), { label: 'DevTools portal removed by its close button' });
    const previewClosed = await previewAdvances(primary.binding);
    const address = await pageEvaluate(`document.querySelector('.utb-addr')?.value`);
    check('G4.1', 'closing DevTools preserves the selected page and its advancing preview',
      address === firstUrl && (await selectedTab()).id === primary.id && previewClosed.after > previewClosed.before,
      { address: firstUrl, selected: primary.id, seq: 'increasing' }, { address, previewClosed });
    await checkGuiTargets('G4.2');

    log('\n--- G5 close the last page with DevTools still open ---');
    await clickSelector(`[data-utb-tab-close="${secondary.id}"]`);
    await waitFor(async () => (await selectedTab()).count === 1, { label: 'only primary tab remains' });
    await openDevtools();
    await expectInspector('G5.1', contexts, primary, firstUrl, fixtureMarkers['/first']);
    await clickSelector('[data-utb-tab-close="primary"]');
    const last = await waitFor(async () => {
      const panel = await devtoolsWindow();
      const tab = await selectedTab();
      return panel?.status === 'empty' && tab.count === 0 && tab.id === '' ? { panel, tab } : undefined;
    }, { label: 'open portal shows empty after closing the last page' });
    check('G5.2', 'closing the last page leaves the portal open with its empty message and removes the iframe',
      last.panel.iframe === null && last.panel.text.includes('没有选中') && !(await hostState(primary.binding)).running,
      { selected: '', iframe: null, running: false }, last);
    await captureGuiPng('devtools-floating-empty.png');
    await clickSelector(CLOSE_SELECTOR);
    await waitFor(async () => !(await devtoolsWindow()), { label: 'empty DevTools portal removed by its close button' });
    await checkGuiTargets('G5.3');
  } catch (error) {
    check('SUITE.1', 'GUI scenarios completed without an uncaught exception', false, 'no exception', errorMessage(error));
  } finally {
    await cleanup('run finished');
  }

  const failed = checks.filter((entry) => !entry.pass).length;
  const report = {
    suite: 'devtools-gui',
    startedAt: STAMP,
    finishedAt: new Date().toISOString(),
    environment: {
      isolatedDsh: observations.isolatedDsh || null,
      chrome: CHROME_BIN,
      servedClient: observations.servedClient || null,
    },
    fixture: { origin: fixtureOrigin, markers: fixtureMarkers },
    checks,
    notRuns,
    observations,
    evidence: state.evidence,
    summary: { checks: checks.length, passed: checks.length - failed, failed, notRun: notRuns.length },
  };
  await writeFile(join(RUN_DIR, 'report.json'), JSON.stringify(report, null, 2));
  await writeFile(join(RUN_DIR, 'run.log'), logLines.join('\n') + '\n');
  await writeFile(join(EVIDENCE_DIR, 'report.json'), JSON.stringify(report, null, 2));
  log(`\ndevtools-gui: ${checks.length - failed}/${checks.length} PASS, ${failed} failed, ${notRuns.length} NOT_RUN`);
  log(`evidence: ${RUN_DIR}`);
  return failed === 0 ? 0 : 1;
}

const timeout = setTimeout(() => {
  log(`[fatal] total timeout ${TOTAL_TIMEOUT_MS}ms exceeded`);
  process.exit(2);
}, TOTAL_TIMEOUT_MS);
timeout.unref?.();
try {
  const code = await main();
  clearTimeout(timeout);
  process.exit(code);
} catch (error) {
  clearTimeout(timeout);
  log('[fatal] ' + errorMessage(error));
  try { await writeFile(join(RUN_DIR, 'run.log'), logLines.join('\n') + '\n'); } catch { /* ignore */ }
  process.exit(2);
}
