import { performance } from 'node:perf_hooks';
import { createHash } from 'node:crypto';
import { setTimeout as sleep } from 'node:timers/promises';
import { AndroidError } from './adb.js';

export const STRUCTURE_LIMITS = Object.freeze({ limit: 200, offset: 10000, selectorLength: 1024, waitMs: 10000 });
export const SELECTOR_FIELDS = Object.freeze(['id', 'resourceId', 'text', 'type', 'package', 'contentDescription']);
const directions = ['up', 'down', 'left', 'right'];

function fail(code, message, status = 400, details) {
  const error = new AndroidError(code, message, status);
  if (details) error.details = details;
  throw error;
}

function invalid(message) {
  fail('ANDROID_INVALID_ARGUMENT', message);
}

function object(value, fields, name) {
  if (!value || typeof value !== 'object' || Array.isArray(value)
    || Object.keys(value).some(key => !fields.includes(key))) invalid(`${name} 字段无效。`);
}

function structureArgs(args, fields, name, forInput = false) {
  object(args, [...fields, 'tabId', 'generation', ...(forInput ? ['leaseId'] : [])], name);
}

function integer(value, min, max, defaultValue, name) {
  if (value === undefined) return defaultValue;
  if (!Number.isInteger(value) || value < min || value > max) invalid(`${name} 超出范围。`);
  return value;
}

const flags = ['checked', 'selected', 'focused', 'clickable', 'enabled'];
const fuzzy = ['textContains', 'textPrefix', 'textRegex', 'resourceIdSuffix'];
const relations = ['parent', 'child', 'ancestor', 'sibling'];
const simple = [...SELECTOR_FIELDS, ...flags, ...fuzzy];

function pattern(value) {
  // Bound backtracking even when a model supplies the pattern and an app controls the text.
  if (value.length > 128 || /[(){}|]|\\[1-9]/u.test(value) || (value.match(/[+*?]/g)?.length ?? 0) > 1) invalid('不支持该正则表达式。');
  try { return new RegExp(value, 'u'); } catch { invalid('正则表达式无效。'); }
}

function simpleMatch(selector) {
  const tests = Object.entries(selector).filter(([key]) => simple.includes(key)).map(([key, value]) => {
    if (flags.includes(key) ? typeof value !== 'boolean' : typeof value !== 'string' || !value || value.length > STRUCTURE_LIMITS.selectorLength) invalid('选择器条件无效。');
    if (key === 'textRegex') {
      const regex = pattern(value);
      return node => node.text?.length <= 1024 && regex.test(node.text);
    }
    if (key === 'textContains') return node => node.text?.includes(value);
    if (key === 'textPrefix') return node => node.text?.startsWith(value);
    if (key === 'resourceIdSuffix') return node => node.resourceId?.endsWith(value);
    return node => node[key] === value;
  });
  return node => tests.every(test => test(node));
}

function validateSelector(selector, forInput = false) {
  object(selector, [...simple, ...relations, 'ref', 'snapshotId', 'index', 'region'], 'selector');
  const fields = Object.keys(selector);
  if (!fields.some(key => !['snapshotId', 'index'].includes(key))) invalid('缺少选择条件。');
  if (forInput && !fields.some(key => ['resourceId', 'text', 'contentDescription', 'ref', ...fuzzy].includes(key))) invalid('输入需要节点标识。');
  if ('ref' in selector || 'snapshotId' in selector) {
    if (!/^a[1-9]\d{0,10}$/.test(selector.ref) || !/^[a-f0-9]{64}$/.test(selector.snapshotId)) invalid('ref 与 snapshotId 必须配对。');
  }
  const { region, index } = selector;
  integer(index, 0, STRUCTURE_LIMITS.offset, undefined, 'index');
  if ('region' in selector) {
    object(region, ['x', 'y', 'width', 'height'], 'region');
    for (const key of ['x', 'y', 'width', 'height']) if (integer(region[key], ['x', 'y'].includes(key) ? 0 : 1, 32768, null, key) === null) invalid('区域不完整。');
  }
  const relatives = relations.filter(key => key in selector).map(key => {
    object(selector[key], simple, key);
    if (!Object.keys(selector[key]).length) invalid('关系选择器不能为空。');
    return [key, simpleMatch(selector[key])];
  });
  return { ...selector, relatives, test: simpleMatch(selector) };
}

function descendants(tree, parents) {
  const ids = new Set(parents);
  const result = new Set();
  // UIAutomator emits parents before children.
  for (const node of tree.nodes) if (ids.has(node.parentId)) {
    ids.add(node.id);
    result.add(node.id);
  }
  return result;
}

function findNodes(tree, match, within) {
  if (!match) return tree.nodes;
  const { region, ref, snapshotId, index, test, relatives } = match;
  if (ref && snapshotId !== tree.snapshotId) fail('ANDROID_STALE_REF', '节点引用已失效，请重新读取结构树。', 409);
  let nodes = tree.nodes.filter((node, i) => (!ref || ref === `a${i + 1}`) && (!within || within.has(node.id)) && test(node));
  if (region) nodes = nodes.filter(({ bounds: [l, t, r, b] }) => l >= region.x && t >= region.y && r <= region.x + region.width && b <= region.y + region.height);
  for (const [key, predicate] of relatives) {
    const related = tree.nodes.filter(predicate);
    const ids = new Set(related.map(node => node.id));
    const parents = new Map();
    for (const { parentId } of related) parents.set(parentId, (parents.get(parentId) ?? 0) + 1);
    const under = key === 'ancestor' && descendants(tree, ids);
    nodes = nodes.filter(node => key === 'parent' ? ids.has(node.parentId)
      : key === 'ancestor' ? under.has(node.id) : key === 'child' ? parents.has(node.id)
        : node.parentId != null && parents.get(node.parentId) > Number(ids.has(node.id)));
  }
  return index === undefined ? nodes : nodes.slice(index, index + 1);
}

function usableBounds(tree, node) {
  if (!Array.isArray(node.bounds) || node.bounds.length !== 4 || !node.bounds.every(Number.isSafeInteger)
    || !Number.isSafeInteger(tree.width) || !Number.isSafeInteger(tree.height)) return null;
  const [left, top, right, bottom] = node.bounds;
  const clipped = [Math.max(0, left), Math.max(0, top), Math.min(tree.width, right), Math.min(tree.height, bottom)];
  return clipped[2] > clipped[0] && clipped[3] > clipped[1] ? clipped : null;
}

function nodeState(tree, node) {
  const hasViewport = Number.isSafeInteger(tree.width) && tree.width > 0 && Number.isSafeInteger(tree.height) && tree.height > 0;
  const visibleBounds = node.visibleToUser === false ? null : usableBounds(tree, node);
  const visible = node.visibleToUser === false ? false : hasViewport ? visibleBounds !== null : null;
  const visibilityEvidence = [];
  if (typeof node.visibleToUser === 'boolean') visibilityEvidence.push('uiautomator-visibility');
  if (hasViewport) visibilityEvidence.push('uiautomator-bounds');
  return { node, visible, enabled: node.enabled ?? null, visibleBounds, visibilityEvidence };
}

function abortIfNeeded(signal) {
  if (signal?.aborted) fail('ANDROID_ABORTED', 'Android 操作已取消。', 499);
}

async function readTree(execute, signal, { tab, context, emit } = {}) {
  abortIfNeeded(signal);
  const tree = await execute('tree', {}, signal);
  abortIfNeeded(signal);
  if (!Array.isArray(tree?.nodes)) fail('ANDROID_TREE_UNAVAILABLE', '当前目标未返回结构树。', 409);
  const snapshotId = createHash('sha256').update(JSON.stringify([tab?.id, tab?.generation, tab?.device?.id,
    context?.actorSessionId, tree.package, tree.activity, tree.windowId, tree.rotation, tree.width, tree.height,
    tree.availability, tree.nodes])).digest('hex');
  emit?.('structure', { snapshotId, package: tree.package, activity: tree.activity, count: tree.nodes.length });
  return { ...tree, snapshotId };
}

function requireObservableTree(tree) {
  if (tree.ok === false || tree.secure === true || tree.selfDrawn === true
    || (typeof tree.availability === 'string' && !['available', 'partial'].includes(tree.availability))) {
    fail('ANDROID_TREE_UNAVAILABLE', '当前结构树无法支持节点定位。', 409, { availability: tree.availability });
  }
}

const globalKeys = ['activity', 'package', 'keyboardVisible', 'windowChangedFrom'];
const texts = ['textEquals', 'textContains', 'textGone', 'value'];

function validateState(state, global) {
  object(state, ['exists', 'visible', ...flags, ...texts, ...(global ? globalKeys : [])], 'state');
  if (!Object.keys(state).length || (state.exists === false && Object.keys(state).length > 1)) invalid('等待条件无效。');
  for (const [key, value] of Object.entries(state)) {
    if (['activity', 'package', 'windowChangedFrom', ...texts].includes(key)) {
      if (typeof value !== 'string' || value.length > 1024 || (!value && !['textEquals', 'value'].includes(key))) invalid('等待文本无效。');
    } else if (typeof value !== 'boolean') invalid('等待条件类型无效。');
  }
}

function satisfiedBy(state, matches, observed, tree) {
  const node = observed?.node;
  return Object.entries(state).every(([key, value]) => {
    if (key === 'windowChangedFrom') return tree.windowId && tree.windowId !== value;
    if (globalKeys.includes(key)) return tree[key] === value;
    if (key === 'exists' && !value) return matches.length === 0;
    if (key === 'textGone') return matches.every(item => item.isPassword !== true && typeof item.text === 'string' && !item.text.includes(value));
    if (!node) return false;
    if (key === 'exists') return true;
    if (key === 'visible') return observed.visible === value;
    if (texts.includes(key) && node.isPassword === true) return false;
    if (key === 'textContains') return node.text?.includes(value);
    if (key === 'textEquals' || key === 'value') return node.text === value;
    return node[key] === value;
  });
}

async function waitForNode(args, match, execute, signal, env) {
  const state = args.state ?? { visible: true };
  validateState(state, true);
  if (!match && Object.keys(state).some(key => !globalKeys.includes(key))) invalid('节点等待需要 selector。');
  const stableMs = integer(args.stableMs, 0, 10000, 0, 'stableMs');
  let stableSince = 0;
  let previous;
  const timeoutMs = integer(args.timeoutMs, 250, STRUCTURE_LIMITS.waitMs, 5000, 'timeoutMs');
  const pollMs = integer(args.pollMs, 100, 1000, 250, 'pollMs');
  const startedAt = performance.now();
  const deadline = AbortSignal.timeout(timeoutMs);
  const polling = signal ? AbortSignal.any([deadline, signal]) : deadline;
  let polls = 0;
  let last = null;
  try {
    while (!polling.aborted && performance.now() - startedAt < timeoutMs) {
      const tree = await readTree(execute, polling, env);
      if (match || stableMs) requireObservableTree(tree);
      if ('keyboardVisible' in state) {
        const dump = await env.shell?.(['dumpsys', 'input_method'], { signal: polling });
        const seen = /\bmInputShown=(true|false)\b/.exec(dump ?? '');
        tree.keyboardVisible = seen ? seen[1] === 'true' : null;
        abortIfNeeded(polling);
      }
      const matches = match ? findNodes(tree, match) : [];
      const observed = matches.length === 1 ? nodeState(tree, matches[0]) : null;
      polls += 1;
      last = { count: matches.length, availability: tree.availability ?? null,
        visible: observed?.visible ?? null, enabled: observed?.enabled ?? null, activity: tree.activity,
        package: tree.package, windowId: tree.windowId, keyboardVisible: tree.keyboardVisible };
      const satisfied = tree.availability !== 'partial' && satisfiedBy(state, matches, observed, tree);
      if (previous !== tree.snapshotId) stableSince = performance.now();
      previous = satisfied ? tree.snapshotId : undefined;
      if (satisfied && performance.now() - stableSince >= stableMs) {
        return { ok: true, polls, elapsedMs: Math.round(performance.now() - startedAt), ...last, node: observed?.node ?? null };
      }
      await sleep(Math.max(0, Math.min(pollMs, timeoutMs - (performance.now() - startedAt))), undefined, { signal: polling });
    }
  } catch (error) {
    abortIfNeeded(signal);
    if (!deadline.aborted) throw error;
  }
  abortIfNeeded(signal);
  fail('ANDROID_WAIT_TIMEOUT', '等待结构节点条件超时。', 408, { timeoutMs, polls, last });
}

function scrollInput(bounds, direction, durationMs) {
  const [left, top, right, bottom] = bounds;
  const x = left + Math.floor((right - left) / 2);
  const y = top + Math.floor((bottom - top) / 2);
  const insetX = Math.ceil((right - left) / 5);
  const insetY = Math.ceil((bottom - top) / 5);
  const path = {
    up: [x, top + insetY, x, bottom - 1 - insetY],
    down: [x, bottom - 1 - insetY, x, top + insetY],
    left: [left + insetX, y, right - 1 - insetX, y],
    right: [right - 1 - insetX, y, left + insetX, y],
  }[direction];
  if ((direction === 'up' || direction === 'down' ? bottom - top : right - left) < 8) {
    fail('ANDROID_NODE_NOT_INTERACTABLE', '节点的可见区域不足以执行滑动。', 409);
  }
  return { kind: 'swipe', x: path[0], y: path[1], x2: path[2], y2: path[3], durationMs };
}

/** The caller holds the target queue for the full tree read and possible input dispatch. */
export async function executeAndroidStructure(action, args, execute, signal, env = {}) {
  if (action === 'structure.tree') {
    structureArgs(args, ['selector', 'offset', 'limit'], 'tree');
    const match = args.selector === undefined ? null : validateSelector(args.selector);
    const offset = integer(args.offset, 0, STRUCTURE_LIMITS.offset, 0, 'offset');
    const limit = integer(args.limit, 1, STRUCTURE_LIMITS.limit, 100, 'limit');
    const tree = await readTree(execute, signal, env);
    const matches = findNodes(tree, match);
    const nodes = matches.slice(offset, offset + limit).map(node => ({ ...node, ref: `a${tree.nodes.indexOf(node) + 1}` }));
    return { ...tree, nodes, totalNodes: tree.nodes.length, matched: matches.length, offset,
      nextOffset: offset + nodes.length < matches.length ? offset + nodes.length : null };
  }

  const fields = {
    'structure.state': ['selector'],
    'structure.layout': ['selector'],
    'structure.wait': ['selector', 'state', 'timeoutMs', 'pollMs', 'stableMs'],
    'structure.tap': ['selector'],
    'structure.type': ['selector', 'text', 'mode'],
    'structure.scroll': ['selector', 'direction', 'durationMs'],
    'structure.scrollUntil': ['selector', 'direction', 'durationMs', 'until', 'maxScrolls', 'timeoutMs'],
    'structure.fill': ['fields'],
  };
  if (!Object.hasOwn(fields, action)) invalid('未知的 Android 结构操作。');
  const forInput = ['structure.tap', 'structure.type', 'structure.scroll', 'structure.scrollUntil', 'structure.fill'].includes(action);
  structureArgs(args, fields[action], 'Android 结构操作', forInput);
  if (action === 'structure.fill') return fill(args.fields, execute, signal, env);
  const match = action === 'structure.wait' && args.selector === undefined ? null : validateSelector(args.selector, forInput);
  if (action === 'structure.wait') return waitForNode(args, match, execute, signal, env);
  if (action === 'structure.type' && (typeof args.text !== 'string' || !args.text.length || args.text.length > 512 || !['append', 'replace'].includes(args.mode ?? 'append'))) {
    invalid('结构输入需要 1–512 个字符和有效输入模式。');
  }
  const scrolling = action === 'structure.scroll' || action === 'structure.scrollUntil';
  if (scrolling && !directions.includes(args.direction)) invalid('滑动方向无效。');
  const durationMs = scrolling ? integer(args.durationMs, 100, 2000, 350, 'durationMs') : null;
  if (action === 'structure.scrollUntil') return scrollUntil(args, match, durationMs, execute, signal, env);

  const tree = await readTree(execute, signal, env);
  const result = unique(tree, match, forInput);
  if (action === 'structure.layout') return layout(result);
  if (!forInput) return { ok: true, ...result };
  return dispatchNode(action, args, tree, result, execute, signal, durationMs);
}

function unique(tree, match, forInput) {
  requireObservableTree(tree);
  if (tree.availability === 'partial') {
    fail('ANDROID_TREE_UNAVAILABLE', '结构树不完整，无法确认唯一节点。', 409);
  }
  const matches = findNodes(tree, match);
  if (!matches.length) fail('ANDROID_NODE_NOT_FOUND', '未找到匹配的结构节点。', 404);
  if (matches.length !== 1) fail('ANDROID_NODE_AMBIGUOUS', '匹配到多个结构节点。', 409, { count: matches.length });
  const result = nodeState(tree, matches[0]);
  if (!forInput) return result;

  const { node, visible, enabled, visibleBounds } = result;
  if (!visible || !enabled) fail('ANDROID_NODE_NOT_INTERACTABLE', '匹配节点必须可见且已启用。', 409);
  if (tree.permission === true || !tree.package || tree.package !== node.package) {
    fail('ANDROID_NODE_NOT_INTERACTABLE', '匹配节点必须属于当前前台应用，系统权限对话框由人类处理。', 409);
  }
  return result;
}

async function dispatchNode(action, args, tree, { node, visibleBounds }, execute, signal, durationMs) {
  let input;
  let interaction;
  if (action === 'structure.tap') {
    interaction = tapTarget(tree, node);
    if (!interaction) fail('ANDROID_NODE_NOT_INTERACTABLE', '匹配节点及其可交互容器均不接受点击。', 409);
    const [left, top, right, bottom] = visibleBounds;
    input = { kind: 'tap', x: left + Math.floor((right - left) / 2), y: top + Math.floor((bottom - top) / 2) };
  } else if (action === 'structure.type') {
    if (node.editable !== true || node.focused !== true || node.isPassword !== false) {
      fail('ANDROID_NODE_NOT_INTERACTABLE', '结构输入要求已聚焦且明确为非密码的可编辑节点。', 409);
    }
    const ascii = /^[\x20-\x7e]+$/.test(args.text) && !args.text.includes('%s');
    input = { kind: args.mode === 'replace' ? 'replace' : ascii ? 'text' : 'unicode', text: args.text };
    if (Number.isInteger(tree.rotation)) input.expectedRotation = tree.rotation;
  } else if (action === 'seek') {
    if (!/SeekBar$/.test(node.type) || visibleBounds.some((v, i) => v !== node.bounds[i])) fail('ANDROID_NODE_NOT_INTERACTABLE', '需要完整可见的 SeekBar。', 409);
    const [l, t, r, b] = visibleBounds;
    input = { kind: 'tap', x: l + Math.round((r - l - 1) * args.fraction), y: Math.floor((t + b) / 2) };
  } else {
    if (node.scrollable !== true) fail('ANDROID_NODE_NOT_INTERACTABLE', '匹配节点不可滚动。', 409);
    input = scrollInput(visibleBounds, args.direction, durationMs);
  }
  if (input.kind === 'tap' || input.kind === 'swipe') {
    input.frameWidth = tree.width;
    input.frameHeight = tree.height;
    if (Number.isInteger(tree.rotation)) input.frameRotation = tree.rotation;
  }
  input.expectedPackage = tree.package;
  if (tree.windowId) input.expectedWindowId = tree.windowId;
  abortIfNeeded(signal);
  const dispatch = await execute('input', input, signal);
  return { ...dispatch, nodeId: node.id, visibleBounds, ...(interaction ? { interaction } : {}) };
}

function tapTarget(tree, node) {
  if (node.clickable === true) return { mode: 'node-clickable', id: node.id };
  if (node.editable === true) return { mode: 'editable', id: node.id };
  const byId = new Map(tree.nodes.map(item => [item.id, item]));
  const seen = new Set();
  let parent = node.parentId == null ? null : byId.get(node.parentId);
  let scrollable;
  while (parent && !seen.has(parent.id)) {
    seen.add(parent.id);
    if (parent.clickable === true) return { mode: 'clickable-ancestor', id: parent.id };
    if (!scrollable && parent.scrollable === true) scrollable = parent;
    parent = parent.parentId == null ? null : byId.get(parent.parentId);
  }
  // Adapter-backed lists expose their row labels as non-clickable TextView
  // nodes; the scrollable list receives the click. Only report this mode when
  // such an ancestor exists so arbitrary static text is still rejected.
  return scrollable ? { mode: 'scrollable-list-item', id: scrollable.id } : null;
}

function layout({ node, visible, visibleBounds, visibilityEvidence }) {
  const properties = {};
  const record = (key, value, source) => { properties[key] = { value: value ?? null, source: value == null ? 'unavailable' : source }; };
  for (const key of ['bounds', 'depth', 'parentId', 'visibleToUser']) record(key, node[key], 'uiautomator');
  record('visible', visible, 'uiautomator+viewport');
  record('visibleBounds', visibleBounds, 'uiautomator+viewport');
  for (const key of ['padding', 'margin', 'textSize', 'color', 'background', 'alpha', 'elevation', 'ellipsize', 'measuredWidth', 'measuredHeight', 'insets']) {
    record(key, null);
  }
  return { ok: true, nodeId: node.id, properties, visibilityEvidence, unit: 'screen-physical-px' };
}

async function scrollUntil(args, match, durationMs, execute, signal, env) {
  const until = validateSelector(args.until);
  const max = integer(args.maxScrolls, 1, 30, 8, 'maxScrolls');
  const deadline = AbortSignal.timeout(integer(args.timeoutMs, 250, 60000, 30000, 'timeoutMs'));
  const active = signal ? AbortSignal.any([deadline, signal]) : deadline;
  const seen = new Set();
  let scrolled = 0;
  let window;
  try {
    while (true) {
      const tree = await readTree(execute, active, env);
      const current = JSON.stringify([tree.package, tree.activity, tree.windowId, tree.rotation]);
      if (window && window !== current) fail('ANDROID_STALE_REF', '滚动期间前台窗口发生变化。', 409);
      window = current;
      const container = unique(tree, match, true);
      const within = descendants(tree, [container.node.id]);
      const [l, t, r, b] = container.visibleBounds;
      const matches = findNodes(tree, until, within).filter(node => {
        const box = nodeState(tree, node).visibleBounds;
        return node.package === tree.package && box && box[2] > l && box[3] > t && box[0] < r && box[1] < b;
      });
      if (matches.length > 1) fail('ANDROID_NODE_AMBIGUOUS', '容器内存在多个可见目标。', 409);
      if (matches.length === 1) return { ok: true, scrolled, ...nodeState(tree, matches[0]) };
      if (scrolled >= max) return { ok: false, scrolled, reason: 'limit' };
      const digest = createHash('sha256').update(JSON.stringify(tree.nodes.filter(node => within.has(node.id))
        .map(node => [node.resourceId, node.text, node.contentDescription, node.bounds, node.checked, node.selected]))).digest('hex');
      if (seen.has(digest)) return { ok: false, scrolled, reason: 'repeated-content' };
      seen.add(digest);
      await dispatchNode('structure.scroll', args, tree, container, execute, active, durationMs);
      scrolled++;
    }
  } catch (error) {
    abortIfNeeded(signal);
    if (deadline.aborted) return { ok: false, scrolled, reason: 'timeout' };
    throw error;
  }
}

function validateField(field) {
  const required = { replace: ['text'], append: ['text'], check: ['checked'], seek: ['fraction', 'verify'],
    select: ['option', 'verify'], date: ['option', 'verify'], time: ['option', 'verify'] };
  if (!Object.hasOwn(required, field?.kind)) invalid('未知表单类型。');
  object(field, ['kind', 'selector', 'verify', ...required[field.kind]], 'field');
  if (required[field.kind].some(key => !Object.hasOwn(field, key))) invalid('表单项参数不完整。');
  if ('text' in field && (typeof field.text !== 'string' || !field.text.length || field.text.length > 512)) invalid('表单文本无效。');
  if ('checked' in field && typeof field.checked !== 'boolean') invalid('checked 无效。');
  if ('fraction' in field && (!Number.isFinite(field.fraction) || field.fraction < 0 || field.fraction > 1)) invalid('fraction 无效。');
  if ('option' in field) validateSelector(field.option, true);
  if ('verify' in field) {
    object(field.verify, ['selector', 'state'], 'verify');
    validateSelector(field.verify.selector);
    validateState(field.verify.state, false);
  }
  return validateSelector(field.selector, true);
}

async function fill(fields, execute, signal, env) {
  if (!Array.isArray(fields) || !fields.length || fields.length > 20) invalid('表单项数必须在 1–20 之间。');
  const plans = fields.map(validateField);
  const completed = [];
  let app;
  const fresh = async () => {
    const tree = await readTree(execute, signal, env);
    if (app && app !== tree.package) fail('ANDROID_FOREGROUND_MISMATCH', '表单前台应用发生变化。', 409);
    app = tree.package;
    return tree;
  };
  for (const [index, field] of fields.entries()) {
    let dispatched = 0;
    try {
      let tree = await fresh();
      let result = unique(tree, plans[index], true);
      const before = result.node;
      // Never resolve a stale snapshot ref after our own mutation. Derive a
      // fresh locator for verification only from a unique stable ID, if any.
      const stable = before.resourceId && tree.nodes.filter(item => item.resourceId === before.resourceId).length === 1
        ? { resourceId: before.resourceId, package: before.package } : field.selector;
      const send = async action => {
        await dispatchNode(action, { ...field, mode: field.kind }, tree, result, execute, signal);
        dispatched++;
      };
      let expected;
      if (field.kind === 'check') {
        if (!before.checkable || typeof before.checked !== 'boolean') fail('ANDROID_NODE_NOT_INTERACTABLE', '控件未公开可切换状态。', 409);
        if (before.checked !== field.checked) await send('structure.tap');
        expected = { checked: field.checked };
      } else if (field.kind === 'append' || field.kind === 'replace') {
        if (!before.editable || before.isPassword !== false) fail('ANDROID_NODE_NOT_INTERACTABLE', '控件不是明确的非密码输入框。', 409);
        if (!before.focused) {
          await send('structure.tap');
          tree = await fresh();
          result = unique(tree, validateSelector(stable, true), true);
          if (before.resourceId !== result.node.resourceId || before.id !== result.node.id || before.type !== result.node.type) fail('ANDROID_STALE_REF', '输入框身份变化。', 409);
        }
        await send('structure.type');
        expected = { textEquals: field.kind === 'replace' ? field.text : (before.text ?? '') + field.text };
      } else if (field.kind === 'seek') {
        await send('seek');
      } else {
        await send('structure.tap');
        tree = await fresh();
        result = unique(tree, validateSelector(field.option, true), true);
        await send('structure.tap');
      }
      const verify = field.verify ?? { selector: stable, state: expected };
      const after = await fresh();
      requireObservableTree(after);
      const nodes = findNodes(after, validateSelector(verify.selector));
      const observed = nodes.length === 1 ? nodeState(after, nodes[0]) : null;
      if (after.availability === 'partial' || !satisfiedBy(verify.state, nodes, observed, after)) fail('ANDROID_FORM_MISMATCH', '表单项回读未满足条件。', 409);
      completed.push({ index, kind: field.kind, dispatched, verified: true, nodeId: observed?.node.id ?? null, snapshotId: after.snapshotId });
    } catch (error) {
      abortIfNeeded(signal);
      return { ok: false, completed, failedIndex: index, dispatched, code: error.code ?? 'ANDROID_FORM_FAILED' };
    }
  }
  return { ok: true, completed };
}
