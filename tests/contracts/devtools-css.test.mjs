import assert from 'node:assert/strict';
import test from 'node:test';
import { compareDevtoolsCss, DEVTOOLS_CSS_LIMITS, DevtoolsCssBaselines, normalizeDevtoolsCssRequest,
  projectDevtoolsCss } from '../../targets/web/devtools-css.js';

const properties = (names) => normalizeDevtoolsCssRequest({ selector: '#target', properties: names }).properties;
const ranges = { startLine: 0, startColumn: 2, endLine: 0, endColumn: 9 };
const declaration = (name, value, extra = {}) => ({ name, value, range: ranges, ...extra });

test('CSS request validation bounds selectors, canonicalizes property filters and rejects unknown arguments', () => {
  assert.deepEqual(properties(['HEIGHT', '--X', '--x', 'height']), ['--X', '--x', 'height']);
  for (const args of [
    { selector: '  ' }, { selector: '世'.repeat(400) }, { selector: 'div', tabId: 'primary' },
    { selector: 'div', action: null }, { selector: 'div', action: 'compare' },
    { selector: 'div', baselineId: 'invalid' }, { selector: 'div', properties: ['color;'] }, { selector: 'div', includeHtml: 'true' },
  ]) assert.throws(() => normalizeDevtoolsCssRequest(args), { code: 'INVALID_ARGUMENT' });
});

test('CSS projection preserves authored flags and omits duplicated CSSOM, URL and credential values', () => {
  const projected = projectDevtoolsCss({
    inlineStyle: { cssProperties: [declaration('color', 'red', { important: true }), { name: 'color', value: 'red' }] },
    matchedCSSRules: [{ rule: { origin: 'inspector', selectorList: { text: '[data-key="a]secret"]' },
      style: { cssProperties: [declaration('padding', '3px', { disabled: true }),
        declaration('font-weight', 'invalid', { parsedOk: false }), declaration('background-image', 'url(https://example.invalid/private)'),
        declaration('--session-id', 'sensitive'), declaration('mask-image', '\\75 rl(sensitive)'),
        declaration('color', 'z'.repeat(2000))] } } }],
  }, { computedStyle: [{ name: 'background-image', value: 'url("file:///private")' }] }, null);
  assert.deepEqual(projected.rules[0].declarations, [{ name: 'color', value: 'red', important: true, disabled: false, parsed: true }]);
  assert.equal(projected.rules[1].selector, null);
  assert.equal(projected.rules[1].declarations[0].disabled, true);
  assert.equal(projected.rules[1].declarations[1].parsed, false);
  assert.ok(projected.rules[1].declarations.slice(2).every((row) => row.value === null));
  assert.equal(projected.computed.find(({ name }) => name === 'background-image').value, null);
  assert.equal(projected.coverage.truncated, true);
  assert.ok(projected.coverage.redacted >= 5);
  assert.doesNotMatch(JSON.stringify(projected), /sensitive|example\.invalid|file:\/|secret/);
});

test('CSS observations are bounded and partial captures cannot prove equality', () => {
  const cssProperties = Array.from({ length: 1000 }, (_, i) => declaration(`--prop-${i}`, 'a'.repeat(500)));
  const projected = projectDevtoolsCss({ inlineStyle: { cssProperties } }, {}, null);
  assert.equal(projected.coverage.truncated, true);
  assert.ok(Buffer.byteLength(JSON.stringify(projected)) < DEVTOOLS_CSS_LIMITS.projectionBytes + 100);
  assert.equal(compareDevtoolsCss('id', { projection: projected }, projected).status, 'inconclusive');
  const partialHtml = { ...projectDevtoolsCss({}, {}, null), html: {
    attributes: [], text: null, childTags: [], coverage: { truncated: true, redacted: 0 },
  } };
  const comparison = compareDevtoolsCss('id', { projection: partialHtml }, partialHtml);
  assert.equal(comparison.status, 'inconclusive');
  assert.equal(comparison.html.partial, true);
});

test('CSS baseline isolation locks the caller, document, filter, expiry and bounded retention', () => {
  const store = new DevtoolsCssBaselines();
  const request = normalizeDevtoolsCssRequest({ selector: '#target', properties: ['color'] });
  const projection = projectDevtoolsCss({}, {}, request.properties);
  const first = store.save('caller', 1, request, 17, projection, 10);
  assert.equal(store.read(first.id, 'caller', 1, request, 11).backendNodeId, 17);
  assert.throws(() => store.read(first.id, 'other', 1, request, 11), { code: 'TARGET_NOT_FOUND' });
  assert.throws(() => store.read(first.id, 'caller', 1, { ...request, properties: null }, 11), { code: 'INVALID_ARGUMENT' });
  assert.throws(() => store.read(first.id, 'caller', 1, { ...request, includeHtml: true }, 11), { code: 'INVALID_ARGUMENT' });
  for (let i = 0; i < DEVTOOLS_CSS_LIMITS.baselines; i += 1) store.save('caller', 1, request, 17, projection, 12 + i);
  assert.throws(() => store.read(first.id, 'caller', 1, request, 24), { code: 'TARGET_NOT_FOUND' });
  const next = store.save('caller', 1, request, 17, projection, 25);
  assert.throws(() => store.read(next.id, 'caller', 2, request, 26), { code: 'TARGET_NOT_FOUND' });
  const last = store.save('caller', 2, request, 17, projection, 26);
  assert.throws(() => store.read(last.id, 'caller', 2, request, last.expiresAt), { code: 'TARGET_NOT_FOUND' });
});
