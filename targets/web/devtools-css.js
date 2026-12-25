import { randomUUID } from 'node:crypto';
import { BrowserError, redactText } from '../../browser-safety.js';

export const DEVTOOLS_CSS_LIMITS = Object.freeze({
  selectorBytes: 1024,
  properties: 32,
  propertyLength: 128,
  ruleCount: 48,
  declarationCount: 192,
  valueBytes: 512,
  projectionBytes: 24000,
  baselines: 8,
  baselineTtlMs: 10 * 60 * 1000,
});

const CSS_NAME = /^[A-Za-z_-][A-Za-z0-9_-]*$/;
const BASELINE_ID = /^css_[0-9a-f-]{36}$/;
const SENSITIVE_PROPERTY = /(?:api[-_]?key|auth|cookie|credential|pass(?:word|wd)?|secret|session|token)/i;
const URL_VALUE = /\b(?:url|src|image-set)\s*\(|\b(?:https?|wss?|data|blob|file)\s*:|(?:^|[\s"'])\/\//i;
const HTML_LIMITS = Object.freeze({ attributes: 24, children: 24, fieldBytes: 512 });

export function normalizeDevtoolsCssRequest(args) {
  if (!args || typeof args !== 'object' || Array.isArray(args)) {
    throw new BrowserError('INVALID_ARGUMENT', '需要 CSS 观察参数');
  }
  if (Object.keys(args).some((key) => !['action', 'selector', 'properties', 'baselineId', 'includeHtml'].includes(key))) {
    throw new BrowserError('INVALID_ARGUMENT', '包含不支持的 CSS 观察参数');
  }
  const action = args.action === undefined ? 'read' : args.action;
  if (!['read', 'baseline', 'compare'].includes(action)) {
    throw new BrowserError('INVALID_ARGUMENT', 'action 必须为 read、baseline 或 compare', { field: 'action' });
  }
  const selector = typeof args.selector === 'string' ? args.selector.trim() : '';
  if (!selector || Buffer.byteLength(selector) > DEVTOOLS_CSS_LIMITS.selectorBytes) {
    throw new BrowserError('INVALID_ARGUMENT', 'selector 必须为非空且不超过 1024 字节', { field: 'selector' });
  }
  let properties = null;
  if (args.properties !== undefined) {
    if (!Array.isArray(args.properties) || args.properties.length < 1 || args.properties.length > DEVTOOLS_CSS_LIMITS.properties
      || args.properties.some((name) => typeof name !== 'string' || name.length > DEVTOOLS_CSS_LIMITS.propertyLength || !CSS_NAME.test(name))) {
      throw new BrowserError('INVALID_ARGUMENT', 'properties 必须包含 1–32 个 CSS 属性名', { field: 'properties' });
    }
    properties = [...new Set(args.properties.map((name) => name.startsWith('--') ? name : name.toLowerCase()))].sort();
  }
  const baselineId = args.baselineId;
  if (action === 'compare' ? typeof baselineId !== 'string' || !BASELINE_ID.test(baselineId) : baselineId !== undefined) {
    throw new BrowserError('INVALID_ARGUMENT', '仅 compare 需要有效的 baselineId', { field: 'baselineId' });
  }
  if (args.includeHtml !== undefined && typeof args.includeHtml !== 'boolean') {
    throw new BrowserError('INVALID_ARGUMENT', 'includeHtml 必须是布尔值', { field: 'includeHtml' });
  }
  return { action, selector, properties, baselineId, includeHtml: args.includeHtml === true };
}

// Serialized into a read on the exact CDP node. Bound every string before returning it to the host.
function readElementMarkup(limits) {
  const element = this;
  if (element.nodeType !== 1 || !element.isConnected) return null;
  const tag = element.localName;
  const attributes = [];
  let truncated = element.attributes.length > limits.attributes || element.children.length > limits.children;
  let redacted = 0;
  const sensitive = /api[-_]?key|auth|cookie|credential|pass(?:word|wd)?|secret|session|token|one[- ]?time|otp|cc-number|cc-csc/i;
  const sensitiveControl = ['input', 'textarea', 'select'].includes(tag) && (
    tag === 'input' && /^(?:pass[w]ord|hidden|file)$/.test(element.type)
    || ['id', 'name', 'autocomplete', 'aria-label', 'placeholder'].some((name) => sensitive.test(element.getAttribute(name) ?? ''))
  );
  const bound = (value) => {
    if (value.length <= limits.fieldBytes) return value;
    truncated = true;
    return null;
  };
  for (let i = 0; i < Math.min(element.attributes.length, limits.attributes); i += 1) {
    const { name, value } = element.attributes[i];
    if (name.length > 128) { truncated = true; continue; }
    const omit = /^on/i.test(name) || sensitive.test(name) || /^(?:nonce|srcdoc)$/i.test(name)
      || sensitiveControl && /^(?:value|aria-valuetext)$/i.test(name);
    if (omit) redacted += 1;
    attributes.push({ name, value: omit ? null : bound(value) });
  }
  let text = '';
  if (sensitiveControl || /^(?:script|style|template)$/.test(tag)) {
    text = null;
    redacted += 1;
  } else {
    for (let i = 0; i < Math.min(element.childNodes.length, 64); i += 1) {
      const child = element.childNodes[i];
      if (child.nodeType !== 3) continue;
      if (child.length > limits.fieldBytes - text.length) { truncated = true; text = null; break; }
      text += child.data;
    }
    if (element.childNodes.length > 64) truncated = true;
  }
  const childTags = [];
  for (let i = 0; i < Math.min(element.children.length, limits.children); i += 1) {
    childTags.push(bound(element.children[i].localName));
  }
  const result = { tag: bound(tag), attributes, text, childTags };
  if (['input', 'textarea', 'select'].includes(tag)) {
    result.currentValue = sensitiveControl ? null : bound(element.value);
    if (sensitiveControl) redacted += 1;
  }
  result.coverage = { truncated, redacted };
  return result;
}

export async function observeDevtoolsHtml(send, identity, release) {
  const { object } = await send('DOM.resolveNode', identity);
  if (!object?.objectId) throw new BrowserError('OBSERVATION_UNAVAILABLE', 'Chromium 未返回当前 HTML 元素');
  try {
    const observation = await send('Runtime.callFunctionOn', {
      objectId: object.objectId, functionDeclaration: readElementMarkup.toString(),
      arguments: [{ value: HTML_LIMITS }], returnByValue: true, silent: true,
    });
    const html = observation.result?.value;
    if (observation.exceptionDetails || !html) throw new BrowserError('OBSERVATION_UNAVAILABLE', '当前 HTML 元素已不可读取');
    const protect = (value) => {
      if (typeof value !== 'string') return null;
      if (Buffer.byteLength(value) > HTML_LIMITS.fieldBytes) {
        html.coverage.truncated = true;
        return null;
      }
      if (URL_VALUE.test(value) || redactText(value) !== value) {
        html.coverage.redacted += 1;
        return null;
      }
      return value;
    };
    html.attributes = html.attributes.map(({ name, value }) => {
      if (name === 'style' && (value?.includes('\\') || SENSITIVE_PROPERTY.test(value ?? ''))) {
        html.coverage.redacted += 1;
        return { name, value: null };
      }
      return { name, value: protect(value) };
    });
    html.text = protect(html.text);
    if ('currentValue' in html) html.currentValue = protect(html.currentValue);
    return html;
  } finally {
    await release(object.objectId);
  }
}

/** Project author declarations from the current CSS backend, without returning CDP ids or CSS source text. */
export function projectDevtoolsCss(matched, computed, properties) {
  const rules = [];
  const availableNames = new Set();
  const requested = properties && new Set(properties);
  let declarationCount = 0;
  let remainingBytes = DEVTOOLS_CSS_LIMITS.projectionBytes;
  let truncated = false;
  let redacted = 0;

  function protect(value, name) {
    if (typeof value !== 'string') return null;
    if (Buffer.byteLength(value) > DEVTOOLS_CSS_LIMITS.valueBytes) {
      truncated = true;
      return null;
    }
    // CSS escapes can hide a URL or a credential-bearing string from a text redactor.
    if (SENSITIVE_PROPERTY.test(name || '') || value.includes('\\') || URL_VALUE.test(value) || redactText(value) !== value) {
      redacted += 1;
      return null;
    }
    return value;
  }

  function reserve(value) {
    const bytes = Buffer.byteLength(JSON.stringify(value)) + 1;
    if (bytes > remainingBytes) {
      truncated = true;
      return false;
    }
    remainingBytes -= bytes;
    return true;
  }

  function addRule(style, origin, ancestorDepth, selectors) {
    if (!style?.cssProperties?.length) return;
    if (rules.length >= DEVTOOLS_CSS_LIMITS.ruleCount || declarationCount >= DEVTOOLS_CSS_LIMITS.declarationCount) {
      truncated = true;
      return;
    }
    const declarations = [];
    for (const row of style.cssProperties) {
      // Blink appends CSSOM-derived entries to the source declarations, including duplicates
      // and implicit longhands. Keep the authored entries, including disabled/invalid rows.
      if (!row.range && typeof row.text !== 'string') continue;
      const name = row.name;
      if (typeof name !== 'string' || !CSS_NAME.test(name) || name.length > DEVTOOLS_CSS_LIMITS.propertyLength) continue;
      const canonical = name.startsWith('--') ? name : name.toLowerCase();
      const longhands = Array.isArray(row.longhandProperties) ? row.longhandProperties : [];
      if (requested && !requested.has(canonical) && !longhands.some((entry) => requested.has(entry.name))) continue;
      if (declarationCount >= DEVTOOLS_CSS_LIMITS.declarationCount) {
        truncated = true;
        break;
      }
      declarations.push({ name, value: protect(row.value, name), important: row.important === true,
        disabled: row.disabled === true, parsed: row.parsedOk !== false });
      availableNames.add(canonical);
      declarationCount += 1;
    }
    if (!declarations.length) return;
    // Matching selector text may contain private attribute values, including quotes/escapes.
    const containsAttribute = selectors?.includes('[');
    const selector = containsAttribute ? null : protect(selectors);
    if (containsAttribute) redacted += 1;
    const rule = { origin, ancestorDepth, selector, declarations };
    if (reserve(rule)) rules.push(rule);
  }

  function addMatches(matches, depth) {
    for (const match of matches ?? []) {
      const rule = match.rule;
      if (!['regular', 'injected', 'inspector'].includes(rule?.origin)) continue;
      addRule(rule.style, rule.origin, depth, rule.selectorList?.text);
    }
  }

  addRule(matched.inlineStyle, 'inline', 0);
  addMatches(matched.matchedCSSRules, 0);
  for (const [index, inherited] of (matched.inherited ?? []).entries()) {
    addRule(inherited.inlineStyle, 'inline', index + 1);
    addMatches(inherited.matchedCSSRules, index + 1);
  }

  const names = properties ?? [...availableNames].slice(0, DEVTOOLS_CSS_LIMITS.properties);
  if (!properties && availableNames.size > names.length) truncated = true;
  const values = new Map((computed.computedStyle ?? []).map(({ name, value }) => [name, value]));
  const computedValues = [];
  for (const name of names) {
    const entry = { name, available: values.has(name), value: protect(values.get(name), name) };
    if (!reserve(entry)) break;
    computedValues.push(entry);
  }
  return { rules, computed: computedValues, coverage: { truncated, redacted } };
}

/** A bounded in-memory baseline store scoped to a single page Runtime. */
export class DevtoolsCssBaselines {
  #records = new Map();

  #prune(documentEpoch, now) {
    for (const [id, row] of this.#records) {
      if (row.documentEpoch !== documentEpoch || now >= row.expiresAt) this.#records.delete(id);
    }
  }

  read(id, caller, documentEpoch, request, now) {
    this.#prune(documentEpoch, now);
    const row = this.#records.get(id);
    if (!row || row.caller !== caller) {
      throw new BrowserError('TARGET_NOT_FOUND', '当前标签与文档中没有此 CSS 基线');
    }
    if (row.selector !== request.selector || row.includeHtml !== request.includeHtml
      || JSON.stringify(row.properties) !== JSON.stringify(request.properties)) {
      throw new BrowserError('INVALID_ARGUMENT', 'compare 需要与基线相同的 selector、properties 和 includeHtml');
    }
    return row;
  }

  save(caller, documentEpoch, request, backendNodeId, projection, now) {
    this.#prune(documentEpoch, now);
    if (this.#records.size >= DEVTOOLS_CSS_LIMITS.baselines) this.#records.delete(this.#records.keys().next().value);
    const id = 'css_' + randomUUID();
    const expiresAt = now + DEVTOOLS_CSS_LIMITS.baselineTtlMs;
    this.#records.set(id, { caller, documentEpoch, selector: request.selector, properties: request.properties,
      includeHtml: request.includeHtml, backendNodeId, projection, observedAt: now, expiresAt });
    return { id, observedAt: now, expiresAt };
  }
}

export function compareDevtoolsCss(baselineId, baseline, current) {
  const previous = baseline.projection;
  const declarationsChanged = JSON.stringify(previous.rules) !== JSON.stringify(current.rules);
  const oldValues = new Map(previous.computed.map((row) => [row.name, row]));
  const currentValues = new Map(current.computed.map((row) => [row.name, row]));
  const computedChanged = [...new Set([...oldValues.keys(), ...currentValues.keys()])].filter((name) =>
    JSON.stringify(oldValues.get(name)) !== JSON.stringify(currentValues.get(name)));
  const html = previous.html && current.html && compareHtml(previous.html, current.html);
  const partial = Boolean(html?.partial || previous.coverage.truncated || current.coverage.truncated
    || previous.coverage.redacted > 0 || current.coverage.redacted > 0);
  return { baselineId, baselineObservedAt: baseline.observedAt, declarationsChanged, computedChanged,
    ...(html && { html }),
    status: declarationsChanged || computedChanged.length || html?.changed ? 'changed' : partial ? 'inconclusive' : 'same', partial };
}

function compareHtml(before, after) {
  const previous = new Map(before.attributes.map(({ name, value }) => [name, value]));
  const current = new Map(after.attributes.map(({ name, value }) => [name, value]));
  const attributes = [];
  for (const name of new Set([...previous.keys(), ...current.keys()])) {
    const oldValue = previous.get(name);
    const newValue = current.get(name);
    if (oldValue !== newValue) attributes.push({ name, before: oldValue, after: newValue });
  }
  const diff = (key) => JSON.stringify(before[key]) !== JSON.stringify(after[key])
    ? { before: before[key], after: after[key] } : null;
  const text = diff('text');
  const childTags = diff('childTags');
  const currentValue = diff('currentValue');
  const partial = [before, after].some(({ coverage }) => coverage.truncated || coverage.redacted > 0);
  return { changed: Boolean(attributes.length || text || childTags || currentValue), attributes, text, childTags, currentValue, partial };
}
