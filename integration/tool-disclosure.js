/** Agent-local schema selection. This cache grants no environment or tool permissions. */
export const DISCOVERY_TOOL = 'browser_tools';
/** Switch the target environment an Agent works against (the Agent-side `/config/select`). */
export const ENVIRONMENT_SWITCH_TOOL = 'environment_switch';
export const DIAGNOSTIC_TOOLS = Object.freeze(['browser_state', 'browser_capabilities']);

// Recipes follow operation dependencies: advanced work retains navigation, target selection,
// structured observation and input. Network is optional for purely visual dynamic work.
export const TOOL_GROUPS = Object.freeze({
  basic: Object.freeze({
    description: '网页导航、结构化观察与输入、截图、样式、标签页和标注',
    requires: Object.freeze([]),
    tools: Object.freeze([
      'browser_navigate', 'browser_eval', 'browser_screenshot', 'browser_input',
      'browser_computed_style', 'browser_devtools_css', 'browser_viewport', 'browser_tabs', 'browser_annotation',
      'browser_snapshot', 'browser_click', 'browser_type', 'browser_scroll',
      'browser_fill_form', 'browser_node_state', 'browser_wait_for',
    ]),
  }),
  network: Object.freeze({
    description: '请求元数据、独立 HTTP、网络采集/正文/链路/控制/证据/订阅',
    requires: Object.freeze(['basic']),
    tools: Object.freeze([
      'browser_network', 'browser_http_request', 'browser_network_session',
      'browser_network_events', 'browser_network_detail', 'browser_network_trace',
      'browser_network_control', 'browser_network_evidence', 'browser_network_subscribe',
    ]),
  }),
  security: Object.freeze({
    description: '安全测试边界（Origin 白名单/预算/停止）、Cookie 元数据读取、受控凭据导出/导入（导出需人类签发授权，HttpOnly 需专项授权）',
    requires: Object.freeze(['basic']),
    tools: Object.freeze([
      'browser_security_scope', 'browser_cookies', 'browser_surface', 'browser_script', 'browser_findings',
      'browser_biz',
    ]),
  }),
  vision: Object.freeze({
    description: '静态图像处理、定位、差异、视觉输入、基线和验收',
    requires: Object.freeze(['basic']),
    tools: Object.freeze([
      'browser_vision_image', 'browser_vision_find', 'browser_vision_compare',
      'browser_vision_act', 'browser_vision_baseline', 'browser_vision_check',
    ]),
  }),
  dynamic: Object.freeze({
    description: '动态采帧、观察/分析、时间轴控制；网络关联或纯网络会话另选 network',
    requires: Object.freeze(['basic']),
    tools: Object.freeze([
      'browser_dynamic_session', 'browser_motion_observe', 'browser_motion_analyze',
      'browser_motion_control', 'browser_dynamic_correlate',
    ]),
  }),
});

export const BLENDER_DISCOVERY_TOOLS = Object.freeze(['blender_tools', 'blender_capabilities']);
export const BLENDER_TOOL_GROUPS = Object.freeze(Object.fromEntries(Object.entries({
  project: ['blender_project', 'blender_control', 'blender_job'],
  scene: ['blender_scene_query', 'blender_scene_apply', 'blender_spec_apply', 'blender_control', 'blender_job'],
  view: ['blender_view', 'blender_capture', 'blender_control', 'blender_job'],
  reference: ['blender_reference_analyze', 'blender_spec_revision', 'blender_job'],
  verify: ['blender_verify', 'blender_capture', 'blender_job'],
  jobs: ['blender_job'],
}).map(([id, tools]) => [id, Object.freeze({ description: `Blender ${id}`, requires: Object.freeze([]), tools: Object.freeze(tools) })])));
export const ANDROID_DISCOVERY_TOOLS = Object.freeze(['android_tools', 'android_capabilities']);
export const ANDROID_TOOL_GROUPS = Object.freeze(Object.fromEntries(Object.entries({
  p0: { description: '设备、标签、截图、视图、标注、控制和网络观测', requires: [], tools: [
    'android_tabs', 'android_devices', 'android_screenshot', 'android_display', 'android_annotation', 'android_control', 'android_network',
    'android_evidence', 'android_display_control',
  ] },
  t1: { description: '设备状态、原生输入、应用与路由、测试环境设置、日志', requires: [], tools: [
    'android_state', 'android_status', 'android_input', 'android_routes', 'android_navigate', 'android_app', 'android_theme', 'android_proxy', 'android_fixture', 'android_logcat',
    'android_gesture', 'android_ime', 'android_layout',
  ] },
  t2: { description: '结构树、节点定位及输入、条件等待', requires: [], tools: [
    'android_tree', 'android_node_state', 'android_tap', 'android_type', 'android_scroll', 'android_wait_for',
    'android_fill_form', 'android_scroll_until',
  ] },
  t3: { description: '图片处理、定位、操作与回归检查', requires: ['p0'], tools: ['android_vision_find', 'android_vision_compare',
    'android_vision_image', 'android_vision_act', 'android_vision_baseline', 'android_vision_check'] },
  t4: { description: '动态采帧、回看、动画与关联分析', requires: [], tools: ['android_motion_session', 'android_motion_analyze',
    'android_motion_observe', 'android_motion_control', 'android_dynamic_correlate'] },
  network: { description: '应用请求与响应证据、订阅和测试控制', requires: [], tools: ['android_network_session',
    'android_network_events', 'android_network_detail', 'android_network_trace', 'android_network_control', 'android_network_evidence', 'android_network_subscribe'] },
  memory: { description: '内存采样、快照与堆引用分析', requires: [], tools: ['android_memory_session', 'android_memory_snapshot',
    'android_memory_compare', 'android_memory_analyze', 'android_heap_analyze'] },
  runtime: { description: '应用测试接口、控件树与预声明插桩点', requires: [], tools: ['android_runtime_capabilities',
    'android_runtime', 'android_instrumentation', 'android_runtime_tree'] },
  resource: { description: '应用资源、依赖与生命周期', requires: [], tools: ['android_resource'] },
  trace: { description: '应用、进程、窗口、崩溃、日志及系统追踪', requires: [], tools: ['android_app_info', 'android_process',
    'android_window', 'android_activity', 'android_crash', 'android_logcat_session', 'android_environment', 'android_trace_session', 'android_trace_query'] },
  performance: { description: '性能与渲染帧耗时', requires: [], tools: ['android_performance', 'android_frame_stats'] },
  native: { description: '进程级数值、指针、冻结、Hook、注入与补丁（Frida）', requires: ['p0'], tools: [
    'android_memory_search', 'android_memory_rw', 'android_pointer_chain', 'android_memory_freeze',
    'android_hook_intercept', 'android_code_inject', 'android_code_patch'] },
}).map(([id, { description, requires, tools }]) => [id, Object.freeze({
  description, requires: Object.freeze(requires), tools: Object.freeze(tools),
})])));
const catalogFor = (snapshot) => {
  if (snapshot?.environment === 'android') return ANDROID_TOOL_GROUPS;
  if (snapshot?.environment === 'three-d') return BLENDER_TOOL_GROUPS;
  return TOOL_GROUPS;
};
const discoveryFor = (snapshot) => {
  if (snapshot?.environment === 'android') return ANDROID_DISCOVERY_TOOLS;
  if (snapshot?.environment === 'three-d') return BLENDER_DISCOVERY_TOOLS;
  return ['web', 'fake'].includes(snapshot?.environment) ? [DISCOVERY_TOOL, ...DIAGNOSTIC_TOOLS] : [];
};
const objectAgent = (agent) => agent !== null && typeof agent === 'object';

export function createToolDisclosure({ snapshotForAgent, environmentAdmitted, scopeVisible, groupAvailability, ErrorClass = Error }) {
  let states = new WeakMap();
  const tracked = new Set();
  const fail = (code, message, details = {}) => { throw new ErrorClass(code, message, details); };

  function groupState(id, agent, snapshot) {
    let raw = null;
    try { raw = typeof groupAvailability === 'function' ? groupAvailability(id, agent, snapshot) : null; }
    catch { raw = null; }
    if (raw === false) return { available: false, reason: '依赖未就绪' };
    if (raw && typeof raw === 'object') return { ...raw, available: raw.available !== false };
    return { available: true };
  }

  function fingerprint(agent) {
    const snapshot = snapshotForAgent(agent);
    // A revision alone would reset A when B changes configuration. Compare only A's effective
    // admission, workspace and provider. Target navigation/selection does not end a task stage.
    return JSON.stringify([
      agent.id ?? null, agent.session?.header?.cwd ?? null,
      snapshot.environment, snapshot.executionAdapterId, snapshot.provider,
      snapshot.source?.degraded === true, snapshot.source?.rejectedProviderReason ?? null,
      snapshot.enabledEnvironments, snapshot.capabilities, snapshot.environmentConfig?.enabled,
      snapshot.providerConfig,
    ]);
  }

  function stateOf(agent) {
    if (!objectAgent(agent)) return null;
    const key = fingerprint(agent);
    let state = states.get(agent);
    if (!state) {
      state = { fingerprint: key, selected: new Set() };
      states.set(agent, state);
      tracked.add(new WeakRef(agent));
    } else if (state.fingerprint !== key) {
      state.fingerprint = key;
      state.selected.clear();
    }
    return state;
  }

  function selectedTools(state, snapshot, agent) {
    const catalog = catalogFor(snapshot);
    const tools = new Set([...discoveryFor(snapshot), ENVIRONMENT_SWITCH_TOOL]);
    for (const id of state?.selected ?? []) {
      if (groupState(id, agent, snapshot).available === false) continue;
      for (const name of catalog[id]?.tools ?? []) tools.add(name);
    }
    return tools;
  }

  function disclosed(agent, name) {
    // The environment switcher must be usable from every view — including the empty `default`
    // view, which is exactly where an Agent needs it to get anywhere at all.
    if (name === ENVIRONMENT_SWITCH_TOOL) return true;
    if (name === 'browser_fake_probe') return true;
    const snapshot = snapshotForAgent(agent);
    if (name === DISCOVERY_TOOL || DIAGNOSTIC_TOOLS.includes(name)) return discoveryFor(snapshot).includes(name);
    if (BLENDER_DISCOVERY_TOOLS.includes(name)) return snapshot.environment === 'three-d';
    if (ANDROID_DISCOVERY_TOOLS.includes(name)) return snapshot.environment === 'android';
    const catalog = catalogFor(snapshot);
    return Object.entries(catalog).some(([id, group]) => group.tools.includes(name)
      && stateOf(agent)?.selected.has(id) === true
      && groupState(id, agent, snapshot).available !== false);
  }

  function status(agent) {
    const state = stateOf(agent);
    const snapshot = snapshotForAgent(agent);
    const catalog = catalogFor(snapshot);
    const selected = Object.keys(catalog).filter((id) => state?.selected.has(id));
    const wanted = selectedTools(state, snapshot, agent);
    return {
      ok: true, environment: snapshot.environment, provider: snapshot.provider ?? null,
      selected,
      catalog: Object.entries(catalog).map(([id, group]) => {
        const dependency = groupState(id, agent, snapshot);
        const admitted = group.tools.some((name) => environmentAdmitted(agent, name) && scopeVisible(agent, name));
        const available = admitted && dependency.available !== false;
        return {
          id, description: group.description, requires: [...group.requires], count: group.tools.length, available,
          ...(dependency.available === false ? {
            reason: dependency.reason ?? '依赖未就绪',
            missing: Array.isArray(dependency.missing) ? [...dependency.missing] : [],
            next: dependency.next ?? null,
          } : {}),
        };
      }),
      // These are presentation candidates, not a permission verdict or the frozen current step.
      nextRequestTools: [...wanted].filter((name) => environmentAdmitted(agent, name) && scopeVisible(agent, name)),
      effective: 'next-step', lifetime: 'agent-memory; reset on environment/provider/admission change, restore or plugin reload',
    };
  }

  function execute(args, agent) {
    const snapshot = snapshotForAgent(agent);
    const discoveryTool = discoveryFor(snapshot)[0];
    if (!args || typeof args !== 'object' || Array.isArray(args)
      || Object.keys(args).some((key) => !['action', 'groups'].includes(key))) {
      fail('INVALID_ARGUMENT', `${discoveryTool} 只接受 action 和 groups`);
    }
    const catalog = catalogFor(snapshot);
    const action = args.action;
    if (!['status', 'activate', 'reset'].includes(action)) fail('INVALID_ARGUMENT', `未知的 ${discoveryTool} action`);
    if (action !== 'activate' && args.groups !== undefined) fail('INVALID_ARGUMENT', 'groups 仅适用于 activate');
    if (action === 'activate') {
      if (!objectAgent(agent) || typeof agent.id !== 'string' || !agent.id) {
        fail('TOOL_DISCLOSURE_AGENT_REQUIRED', '激活工具需要当前 Agent 身份');
      }
      if (!Array.isArray(args.groups) || args.groups.length === 0 || args.groups.length > Object.keys(catalog).length
        || args.groups.some((id) => typeof id !== 'string' || !Object.hasOwn(catalog, id))) {
        fail('TOOL_DISCLOSURE_UNKNOWN_GROUP', `groups 必须是 ${Object.keys(catalog).join('、')} 的非空数组`);
      }
      const requested = new Set();
      const add = (id) => {
        for (const dependency of catalog[id].requires) add(dependency);
        requested.add(id);
      };
      for (const id of args.groups) add(id);
      // Validate the entire request before changing state. A whitelist may expose only part of
      // a group; selecting it never adds the missing definitions or disposes a restriction.
      for (const id of requested) {
        if (!catalog[id].tools.some((name) => environmentAdmitted(agent, name) && scopeVisible(agent, name))) {
          fail('TOOL_DISCLOSURE_UNAVAILABLE', `能力组 ${id} 在当前环境或工具作用域不可用`, { group: id });
        }
        const dependency = groupState(id, agent, snapshot);
        if (dependency.available === false) {
          fail('TOOL_DISCLOSURE_UNAVAILABLE', `能力组 ${id} 当前不可用：${dependency.reason || '依赖未就绪'}`,
            { group: id, reason: dependency.reason ?? null,
              missing: Array.isArray(dependency.missing) ? [...dependency.missing] : [], next: dependency.next ?? null });
        }
      }
      const state = stateOf(agent);
      for (const id of requested) state.selected.add(id);
    } else if (action === 'reset') {
      if (!objectAgent(agent)) fail('TOOL_DISCLOSURE_AGENT_REQUIRED', '重置工具需要当前 Agent 身份');
      stateOf(agent).selected.clear();
    }
    return status(agent);
  }

  return {
    disclosed, execute, status,
    // Called on every config write, even when an Agent makes no request between away/back changes.
    refresh() {
      for (const ref of tracked) {
        const agent = ref.deref();
        if (agent) stateOf(agent);
        else tracked.delete(ref);
      }
    },
    dispose() { states = new WeakMap(); tracked.clear(); },
  };
}
