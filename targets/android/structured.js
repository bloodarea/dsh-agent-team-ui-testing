import { SELECTOR_FIELDS, STRUCTURE_LIMITS } from './structure.js';

export function tools(h) {
  const { string, integer, number, boolean, object, array, enumeration, read, page, region, target, writable } = h;
  const text = string(STRUCTURE_LIMITS.selectorLength);
  const flags = { checked: boolean, selected: boolean, focused: boolean, clickable: boolean, enabled: boolean };
  const base = {
    ...Object.fromEntries(SELECTOR_FIELDS.map(key => [key, text])), ...flags,
    textContains: text, textPrefix: text, textRegex: string(128, '支持锚点、字符类、点号和至多一个 * + ?，无分组或分支。'), resourceIdSuffix: text,
  };
  const relative = { ...object(base), minProperties: 1 };
  const selector = { ...object({ ...base, ref: string(12), snapshotId: string(64), parent: relative, child: relative,
    sibling: relative, ancestor: relative, region, index: integer(0, STRUCTURE_LIMITS.offset) }), minProperties: 1,
    description: '所有字段同时满足。ref 必须带 snapshotId。region 限定完整边界。index 为筛选后从零开始的序号。写操作需 ref 或文本、资源、描述标识。' };
  const conditions = { ...flags, visible: boolean, exists: boolean, textEquals: string(1024, undefined, 0), textContains: text,
    textGone: text, value: string(1024, undefined, 0) };
  const state = { ...object({ ...conditions, package: text, activity: text, keyboardVisible: boolean, windowChangedFrom: text }), minProperties: 1 };
  const scroll = { ...writable, selector, direction: enumeration('up', 'down', 'left', 'right'), durationMs: integer(100, 2000) };
  const input = string(512);
  const field = object({ selector, kind: enumeration('replace', 'append', 'check', 'seek', 'select', 'date', 'time'),
    text: input, checked: boolean, fraction: number(0, 1), option: selector,
    verify: object({ selector, state: { ...object(conditions), minProperties: 1 } }, ['selector', 'state']) }, ['selector', 'kind']);
  return {
    android_tree: ['分页读取原生结构树。现场节点 ref 和 snapshotId 配对使用，树变化后重读。',
      read('structure.tree', { ...target, selector, offset: integer(0, STRUCTURE_LIMITS.offset), limit: integer(1, STRUCTURE_LIMITS.limit) })],
    android_layout: ['读取唯一节点的布局和可见性，每项注明来源或缺失。', read('structure.layout', { ...target, selector }, ['selector'])],
    android_node_state: ['读取唯一节点当前状态和可见边界。', read('structure.state', { ...target, selector }, ['selector'])],
    android_tap: ['现场复验唯一、可见、启用节点并点击中心；支持节点自身、可点击祖先、可编辑控件或滚动列表行文本，返回实际交互来源。', page('structure.tap', { ...writable, selector }, ['selector'])],
    android_type: ['向已聚焦的非密码节点追加或替换文本。中文、替换需要测试输入法。',
      page('structure.type', { ...writable, selector, text: input, mode: enumeration('append', 'replace') }, ['selector', 'text'])],
    android_scroll: ['在滚动容器内滑动，方向为查看内容方向。', page('structure.scroll', scroll, ['selector', 'direction'])],
    android_scroll_until: ['在 selector 容器内滚动查找唯一可见 until 后代，遇重复内容停止。容器用持久选择器。',
      page('structure.scrollUntil', { ...scroll, until: selector, maxScrolls: integer(1, 30), timeoutMs: integer(250, 60000) }, ['selector', 'direction', 'until'])],
    android_wait_for: ['等待唯一节点或前台状态。默认等可见。exists=false 单用，stableMs 要求满足且树稳定。',
      read('structure.wait', { ...target, selector, state, stableMs: integer(0, 10000), timeoutMs: integer(250, STRUCTURE_LIMITS.waitMs), pollMs: integer(100, 1000) })],
    android_fill_form: ['按序填写并逐项回读。文本用 text，check 用 checked，seek 用水平 fraction，select/date/time 点开后点击 option。后四种需 verify。失败返回 failedIndex 与 completed。',
      page('structure.fill', { ...writable, fields: array(field, 1, 20) }, ['fields'])],
  };
}
