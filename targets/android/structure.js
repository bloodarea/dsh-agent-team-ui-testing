import { performance } from 'node:perf_hooks';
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

function validateSelector(selector, forInput = false) {
  object(selector, SELECTOR_FIELDS, 'selector');
  const fields = Object.keys(selector);
  if (!fields.length || fields.some(key => typeof selector[key] !== 'string'
    || !selector[key].length || selector[key].length > STRUCTURE_LIMITS.selectorLength)) {
    invalid('selector 至少需要一个非空精确匹配字段。');
  }
  if (forInput && !fields.some(key => ['resourceId', 'text', 'contentDescription'].includes(key))) {
    invalid('节点输入至少需要 resourceId、text 或 contentDescription 中的一项。');
  }
  return fields.map(key => [key, selector[key]]);
}

function findNodes(tree, match) {
  return tree.nodes.filter(node => match.every(([key, value]) => node[key] === value));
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

async function readTree(execute, signal) {
  abortIfNeeded(signal);
  const tree = await execute('tree', {}, signal);
  abortIfNeeded(signal);
  if (!Array.isArray(tree?.nodes)) fail('ANDROID_TREE_UNAVAILABLE', '当前目标未返回结构树。', 409);
  return tree;
}

function requireObservableTree(tree) {
  if (tree.ok === false || tree.secure === true || tree.selfDrawn === true
    || (typeof tree.availability === 'string' && !['available', 'partial'].includes(tree.availability))) {
    fail('ANDROID_TREE_UNAVAILABLE', '当前结构树无法支持节点定位。', 409, { availability: tree.availability });
  }
}

async function waitForNode(args, match, execute, signal) {
  const state = args.state ?? { visible: true };
  object(state, ['exists', 'visible', 'enabled'], 'state');
  if (!Object.keys(state).length || Object.values(state).some(value => typeof value !== 'boolean')
    || (state.exists === false && Object.keys(state).length > 1)) invalid('等待条件无效。');
  const timeoutMs = integer(args.timeoutMs, 250, STRUCTURE_LIMITS.waitMs, 5000, 'timeoutMs');
  const pollMs = integer(args.pollMs, 100, 1000, 250, 'pollMs');
  const startedAt = performance.now();
  const deadline = AbortSignal.timeout(timeoutMs);
  const polling = signal ? AbortSignal.any([deadline, signal]) : deadline;
  let polls = 0;
  let last = null;
  try {
    while (!polling.aborted && performance.now() - startedAt < timeoutMs) {
      const tree = await readTree(execute, polling);
      requireObservableTree(tree);
      const matches = findNodes(tree, match);
      const observed = matches.length === 1 ? nodeState(tree, matches[0]) : null;
      polls += 1;
      last = { count: matches.length, availability: tree.availability ?? null,
        visible: observed?.visible ?? null, enabled: observed?.enabled ?? null };
      const satisfied = state.exists === false ? matches.length === 0
        : observed && (state.visible === undefined || state.visible === observed.visible)
          && (state.enabled === undefined || state.enabled === observed.enabled);
      if (tree.availability !== 'partial' && satisfied) {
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
export async function executeAndroidStructure(action, args, execute, signal) {
  if (action === 'structure.tree') {
    structureArgs(args, ['selector', 'offset', 'limit'], 'tree');
    const match = args.selector === undefined ? [] : validateSelector(args.selector);
    const offset = integer(args.offset, 0, STRUCTURE_LIMITS.offset, 0, 'offset');
    const limit = integer(args.limit, 1, STRUCTURE_LIMITS.limit, 100, 'limit');
    const tree = await readTree(execute, signal);
    const matches = findNodes(tree, match);
    const nodes = matches.slice(offset, offset + limit);
    return { ...tree, nodes, totalNodes: tree.nodes.length, matched: matches.length, offset,
      nextOffset: offset + nodes.length < matches.length ? offset + nodes.length : null };
  }

  const fields = {
    'structure.state': ['selector'],
    'structure.wait': ['selector', 'state', 'timeoutMs', 'pollMs'],
    'structure.tap': ['selector'],
    'structure.type': ['selector', 'text'],
    'structure.scroll': ['selector', 'direction', 'durationMs'],
  };
  if (!Object.hasOwn(fields, action)) invalid('未知的 Android 结构操作。');
  const forInput = ['structure.tap', 'structure.type', 'structure.scroll'].includes(action);
  structureArgs(args, fields[action], 'Android 结构操作', forInput);
  const match = validateSelector(args.selector, forInput);
  if (action === 'structure.wait') return waitForNode(args, match, execute, signal);
  if (action === 'structure.type' && (typeof args.text !== 'string' || !/^[\x20-\x7e]{1,512}$/.test(args.text) || args.text.includes('%s'))) {
    invalid('结构输入 text 必须是 1–512 个可打印 ASCII 字符，%s 为保留序列。');
  }
  if (action === 'structure.scroll' && !directions.includes(args.direction)) invalid('滑动方向无效。');
  const durationMs = action === 'structure.scroll' ? integer(args.durationMs, 100, 2000, 350, 'durationMs') : null;

  const tree = await readTree(execute, signal);
  requireObservableTree(tree);
  if (tree.availability === 'partial') {
    fail('ANDROID_TREE_UNAVAILABLE', '结构树不完整，无法确认唯一节点。', 409);
  }
  const matches = findNodes(tree, match);
  if (!matches.length) fail('ANDROID_NODE_NOT_FOUND', '未找到匹配的结构节点。', 404);
  if (matches.length !== 1) fail('ANDROID_NODE_AMBIGUOUS', '匹配到多个结构节点。', 409, { count: matches.length });
  const result = nodeState(tree, matches[0]);
  if (!forInput) return { ok: true, ...result };

  const { node, visible, enabled, visibleBounds } = result;
  if (!visible || !enabled) fail('ANDROID_NODE_NOT_INTERACTABLE', '匹配节点必须可见且已启用。', 409);
  if (tree.permission === true || !tree.package || tree.package !== node.package) {
    fail('ANDROID_NODE_NOT_INTERACTABLE', '匹配节点必须属于当前前台应用，系统权限对话框由人类处理。', 409);
  }
  let input;
  if (action === 'structure.tap') {
    if (node.clickable !== true) fail('ANDROID_NODE_NOT_INTERACTABLE', '匹配节点不可点击。', 409);
    const [left, top, right, bottom] = visibleBounds;
    input = { kind: 'tap', x: left + Math.floor((right - left) / 2), y: top + Math.floor((bottom - top) / 2) };
  } else if (action === 'structure.type') {
    if (node.editable !== true || node.focused !== true || node.isPassword !== false) {
      fail('ANDROID_NODE_NOT_INTERACTABLE', '结构输入要求已聚焦且明确为非密码的可编辑节点。', 409);
    }
    input = { kind: 'text', text: args.text };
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
  abortIfNeeded(signal);
  const dispatch = await execute('input', input, signal);
  return { ...dispatch, nodeId: node.id, visibleBounds };
}
