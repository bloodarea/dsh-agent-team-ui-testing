import assert from 'node:assert/strict';
import { mkdtemp, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { BrowserError, Cdp } from '../../browser-safety.js';
import { createFakeAgentRegistry, createFakeAgentTeamService, createHarness } from './harness.mjs';

test('live CSS tool reads Elements edits over independent CDP and respects the selected observation tab', async (t) => {
  const cwd = process.cwd();
  const lead = { id: 'css-test-lead', session: { header: { cwd } } };
  const member = { id: 'css-test-member', session: { header: { cwd } } };
  const outsider = { id: 'css-test-outsider', session: { header: { cwd } } };
  const services = {
    agents: createFakeAgentRegistry([lead, member, outsider]),
    agentTeams: createFakeAgentTeamService({
      membership: (agent) => agent === outsider ? undefined : { root: lead, id: 'css-test-team', name: agent.id,
        role: agent === lead ? 'lead' : 'teammate' },
      rows: [{ id: lead.id, role: 'lead', status: 'running' }, { id: member.id, role: 'teammate', status: 'running' }],
    }),
  };
  let configDir;
  if (process.env.DSH_DEVTOOLS_CSS_TEST_PROVIDER === 'edge') {
    configDir = await mkdtemp(join(tmpdir(), 'dsh-devtools-css-edge-'));
    t.after(() => rm(configDir, { recursive: true, force: true }));
    await writeFile(join(configDir, 'config.json'), JSON.stringify({ version: 1, revision: 0, global: {
      view: 'web', environment: 'web', environments: { web: { provider: 'edge', providers: { edge: { enabled: true } } } },
    } }));
  }
  const harness = await createHarness({ name: 'devtools-css', services, configDir });
  const registry = harness.ctx.__internal.plugin.registry;
  let editor;
  const call = (name, args, agent = lead) => harness.invoke(name, args, { agent });
  async function success(name, args, agent) {
    const result = await call(name, args, agent);
    assert.equal(result.ok, true, JSON.stringify(result.error));
    return result.value;
  }
  const observe = (args = {}, agent) => success('browser_devtools_css', { selector: '#sample', ...args }, agent);
  const computed = (view, name) => view.computed.find((entry) => entry.name === name)?.value;
  const declarations = (view, origin, depth = 0) => view.rules.filter((rule) => rule.origin === origin && rule.ancestorDepth === depth)
    .flatMap((rule) => rule.declarations);
  try {
    assert.equal((await call('browser_devtools_css', { selector: '#sample' })).error?.code, 'OBSERVATION_UNAVAILABLE');
    assert.equal(registry.pageCount, 0);
    assert.equal((await harness.evaluateAdmission(lead)).has('browser_devtools_css'), false);
    await success('browser_tools', { action: 'activate', groups: ['basic'] });
    assert.equal((await harness.evaluateAdmission(lead)).has('browser_devtools_css'), true);

    await success('browser_eval', { expression: 'document.body.innerHTML = \'<div id="sample" style="color: purple">primary</div>\'' });
    const child = await success('browser_tabs', { action: 'open' }, member);
    const html = '<style>#sample { color: red; padding: 2px; } main { font-weight: bold; }</style>'
      + '<main><div id="sample" style="background-color: blue;">fixture</div>'
      + '<textarea id="editable" placeholder="Original hint">Original text</textarea>'
      + '<input id="protected" type="pass&#119;ord" value="synthetic-protected">'
      + '<input id="code" autocomplete="one-time-code" value="synthetic-otp">'
      + '<textarea id="access-token">synthetic-token</textarea></main>';
    await success('browser_eval', { expression: `document.body.innerHTML = ${JSON.stringify(html)}` }, member);
    const runtime = [...registry.entries.values()].find((entry) => entry.tabId === child.tabId)?.runtime;
    assert.ok(runtime?.cdp);
    const initialLease = { ...runtime.lease };
    const initialAgentActivity = runtime.agentUntil;
    await success('browser_tabs', { action: 'select', mode: 'observe', tabId: child.tabId });
    assert.equal((await success('browser_tabs', { action: 'current' })).tabId, 'primary');
    assert.equal((await call('browser_tabs', { action: 'select', mode: 'observe', tabId: child.tabId }, outsider)).error?.code, 'TAB_IDENTITY_UNAVAILABLE');

    const baseline = await observe({ action: 'baseline' });
    assert.equal(computed(baseline, 'color'), 'rgb(255, 0, 0)');
    assert.equal(computed(baseline, 'background-color'), 'rgb(0, 0, 255)');
    assert.ok(declarations(baseline, 'regular', 1).some((row) => row.name === 'font-weight' && row.value === 'bold'));
    assert.equal(baseline.tab.id, child.tabId);
    const compareArgs = { action: 'compare', baselineId: baseline.baseline.id };
    assert.equal((await observe(compareArgs)).comparison.status, 'same');
    const otherCaller = await call('browser_devtools_css', { selector: '#sample', ...compareArgs }, member);
    assert.equal(otherCaller.error?.code, 'TARGET_NOT_FOUND');

    // Elements writes use these Chromium protocol commands. Send them from a second page client
    // so the production read cannot rely on any local knowledge of the editor's commands.
    editor = await new Cdp(runtime.cdp.url).connect();
    await editor.send('DOM.enable');
    await editor.send('CSS.enable');
    await editor.send('Page.enable');
    const { root } = await editor.send('DOM.getDocument', { depth: 0 });
    const { nodeId } = await editor.send('DOM.querySelector', { nodeId: root.nodeId, selector: '#sample' });
    const editable = { selector: '#editable', includeHtml: true };
    const editableBaseline = await observe({ ...editable, action: 'baseline' });
    assert.equal(editableBaseline.html.tag, 'textarea');
    assert.equal(editableBaseline.html.text, 'Original text');
    assert.equal(editableBaseline.html.currentValue, 'Original text');
    const rootBaseline = await observe({ selector: 'html', includeHtml: true, action: 'baseline' });
    assert.deepEqual(rootBaseline.html.childTags, ['head', 'body']);
    const { nodeId: editableId } = await editor.send('DOM.querySelector', { nodeId: root.nodeId, selector: '#editable' });
    const { nodeId: htmlId } = await editor.send('DOM.querySelector', { nodeId: root.nodeId, selector: 'html' });
    await editor.send('DOM.setAttributeValue', { nodeId: editableId, name: 'placeholder', value: 'Edited hint' });
    await editor.send('DOM.setAttributeValue', { nodeId: htmlId, name: 'lang', value: 'zh-CN' });
    await editor.send('Runtime.evaluate', { expression: `(() => {
      const element = document.querySelector('#editable');
      element.textContent = 'Edited text';
      element.value = 'Current value';
    })()` });
    const editableChanged = await observe({ ...editable, action: 'compare', baselineId: editableBaseline.baseline.id });
    assert.ok(editableChanged.comparison.html.attributes.some(({ name, before, after }) =>
      name === 'placeholder' && before === 'Original hint' && after === 'Edited hint'));
    assert.deepEqual(editableChanged.comparison.html.text, { before: 'Original text', after: 'Edited text' });
    assert.deepEqual(editableChanged.comparison.html.currentValue, { before: 'Original text', after: 'Current value' });
    const rootChanged = await observe({ selector: 'html', includeHtml: true, action: 'compare', baselineId: rootBaseline.baseline.id });
    assert.ok(rootChanged.comparison.html.attributes.some(({ name, after }) => name === 'lang' && after === 'zh-CN'));
    const protectedInput = await observe({ selector: '#protected', includeHtml: true, properties: ['color'] });
    assert.equal(protectedInput.html.currentValue, null);
    assert.equal(protectedInput.html.attributes.find(({ name }) => name === 'value').value, null);
    assert.doesNotMatch(JSON.stringify(protectedInput), /synthetic-protected/);
    for (const selector of ['#code', '#access-token']) {
      const sensitive = await observe({ selector, includeHtml: true, properties: ['color'] });
      assert.equal(sensitive.html.currentValue, null);
      assert.equal(sensitive.html.text, null);
      assert.doesNotMatch(JSON.stringify(sensitive), /synthetic-(?:otp|token)/);
    }
    const matched = await editor.send('CSS.getMatchedStylesForNode', { nodeId });
    const rule = matched.matchedCSSRules.find((match) => match.rule.selectorList.text === '#sample').rule.style;
    const inline = matched.inlineStyle;
    await editor.send('CSS.setStyleTexts', { edits: [{ styleSheetId: rule.styleSheetId, range: rule.range,
      text: ' color: green; /* padding: 2px; */ ' }] });
    await editor.send('CSS.setStyleTexts', { edits: [{ styleSheetId: inline.styleSheetId, range: inline.range,
      text: 'background-color: gold; --api-token: synthetic-canary;' }] });
    const { frameTree } = await editor.send('Page.getFrameTree');
    const { styleSheetId } = await editor.send('CSS.createStyleSheet', { frameId: frameTree.frame.id });
    await editor.send('CSS.setStyleSheetText', { styleSheetId, text: '#sample { border: 3px solid; --url: url(https://example.invalid/synthetic-canary); }' });

    const changed = await observe(compareArgs);
    assert.equal(changed.comparison.status, 'changed');
    assert.equal(changed.comparison.declarationsChanged, true);
    assert.ok(changed.comparison.computedChanged.includes('color'));
    assert.equal(computed(changed, 'color'), 'rgb(0, 128, 0)');
    assert.equal(computed(changed, 'background-color'), 'rgb(255, 215, 0)');
    assert.ok(declarations(changed, 'regular').some((row) => row.name === 'padding' && row.disabled === true && row.value === '2px'));
    assert.ok(declarations(changed, 'inspector').some((row) => row.name === 'border' && row.value === '3px solid'));
    assert.ok(declarations(changed, 'inline').some((row) => row.name === '--api-token' && row.value === null));
    assert.equal(JSON.stringify(changed).includes('synthetic-canary'), false);
    assert.equal(JSON.stringify(changed).includes('style-sheet-'), false);
    assert.equal(JSON.stringify(changed).includes('/devtools/page/'), false);
    assert.deepEqual(runtime.lease, initialLease);
    assert.equal(runtime.agentUntil, initialAgentActivity);

    const filtered = await observe({ properties: ['color', 'background-color'] });
    assert.deepEqual(filtered.computed.map((entry) => entry.name), ['background-color', 'color']);
    assert.equal(declarations(filtered, 'inspector').length, 0);
    assert.equal((await call('browser_devtools_css', { selector: 'main > > div' })).error?.code, 'INVALID_ARGUMENT');
    assert.equal((await call('browser_devtools_css', { selector: 'main, #sample' })).error?.code, 'TARGET_NOT_UNIQUE');

    const send = runtime.cdp.send;
    const initialError = runtime.lastError;
    runtime.cdp.send = function(method, ...args) {
      if (method === 'CSS.getMatchedStylesForNode') throw new BrowserError('CDP_TIMEOUT', 'fixture timeout');
      return send.call(this, method, ...args);
    };
    try {
      assert.equal((await call('browser_devtools_css', { selector: '#sample' })).error?.code, 'CDP_TIMEOUT');
      assert.equal(runtime.running, true);
      assert.equal(runtime.lastError, initialError);
    } finally {
      runtime.cdp.send = send;
    }

    await editor.send('Runtime.evaluate', { expression: 'const node = document.querySelector("#sample"); node.replaceWith(node.cloneNode(true));' });
    assert.equal((await call('browser_devtools_css', { selector: '#sample', ...compareArgs })).error?.code, 'REF_STALE');
    const preNavigation = await observe({ action: 'baseline' });
    let unsubscribe;
    let timer;
    const loaded = new Promise((resolve, reject) => {
      unsubscribe = runtime.cdp.on((message) => {
        if (message.method === 'Page.loadEventFired') resolve();
      });
      timer = setTimeout(() => reject(new Error('Fixture document reload timed out')), 3000);
    });
    try {
      await Promise.all([editor.send('Page.reload'), loaded]);
    } finally {
      clearTimeout(timer);
      unsubscribe();
    }
    assert.notEqual(runtime.documentEpoch(), preNavigation.documentEpoch);
    assert.equal((await call('browser_devtools_css', { selector: '#sample', action: 'compare',
      baselineId: preNavigation.baseline.id })).error?.code, 'TARGET_NOT_FOUND');
    await success('browser_tabs', { action: 'select', mode: 'observe', tabId: 'primary' });
    assert.equal((await call('browser_devtools_css', { selector: '#sample', ...compareArgs })).error?.code, 'TARGET_NOT_FOUND');
    assert.equal(computed(await observe(), 'color'), 'rgb(128, 0, 128)');
  } finally {
    editor?.close();
    await harness.dispose();
  }
});
