import Ajv from 'ajv';
import { ANDROID_TOOL_GROUPS } from '../../integration/tool-disclosure.js';
import { AndroidError } from './adb.js';
import { tools as structuredTools } from './structured.js';
import { tools as gestureTools } from './gesture.js';
import { tools as captureTools } from './capture.js';
import { tools as visionTools } from './vision.js';
import { tools as motionTools } from './motion.js';
import { tools as displayControlTools } from './display-control.js';
import { tools as diagnosticsTools } from './diagnostics.js';
import { tools as memoryTools } from './memory.js';
import { tools as networkTools } from './network.js';
import { tools as appSdkTools } from './app-sdk.js';
import { tools as nativeTools, NATIVE_TOOL_NAMES } from './native.js';

const string = (maxLength, description, minLength = 1) => ({ type: 'string', minLength, maxLength, description });
const enumeration = (...values) => ({ type: 'string', enum: values });
const integer = (minimum, maximum, description) => ({ type: 'integer', minimum, maximum, description });
const number = (minimum, maximum) => ({ type: 'number', minimum, maximum });
const boolean = { type: 'boolean' };
const array = (items, minItems, maxItems) => ({ type: 'array', items, minItems, maxItems });
const object = (properties = {}, required = []) => ({ type: 'object', additionalProperties: false, properties, required });
const makeAction = (runtime, executionClass, properties = {}, required = []) => ({ runtime, executionClass, properties, required });
const read = (runtime, properties, required) => makeAction(runtime, 'readOnly', properties, required);
const host = (runtime, properties, required) => makeAction(runtime, 'hostOnly', properties, required);
const page = (runtime, properties, required) => makeAction(runtime, 'page', { leaseId, ...properties }, required);

const tabId = string(128, '设备标签 ID。默认使用当前 Agent 所选标签。');
const generation = integer(1, Number.MAX_SAFE_INTEGER, '来自设备标签的连接代次。');
const geometryVersion = integer(1, Number.MAX_SAFE_INTEGER, '来自当前截图、显示空间或标注文档的几何版本。');
const leaseId = string(128, '当前 Agent 持有的控制租约 ID。');
const target = { tabId, generation };
const writable = { ...target, leaseId };
const id = string(128, '设备清单中的 ID。');
const channel = enumeration('adb', 'accessibility');
const packageName = { ...string(255, '已授权的 Android 测试应用包名。'), pattern: '^[A-Za-z][A-Za-z0-9_]*(\\.[A-Za-z][A-Za-z0-9_]*)+$' };
const pixel = integer(0, 32767);
const positivePixel = integer(1, 32768);
const region = object({ x: pixel, y: pixel, width: positivePixel, height: positivePixel }, ['x', 'y', 'width', 'height']);
const ratio = number(0, 1);
const frameId = string(128, '当前目标的截图 frameId。');
const motionSessionId = string(128, '当前目标的动态采帧会话 ID。');
const asciiText = { ...string(512, '要输入的可打印 ASCII 文本。%s 为保留序列。'), pattern: '^(?!.*%s)[ -~]+$' };

const coordinate = number(-32768, 32768);
const annotationStyle = {
  id: { ...string(96), pattern: '^[\\w-]+$' },
  color: { type: 'string', pattern: '^#[0-9A-Fa-f]{6}$' },
  strokeWidth: integer(1, 20), fill: boolean, stroke: boolean,
};
const segment = { x1: coordinate, y1: coordinate, x2: coordinate, y2: coordinate };
const shapeFields = {
  circle: { cx: coordinate, cy: coordinate, rx: number(0.001, 32768), ry: number(0.001, 32768) },
  rect: { x: coordinate, y: coordinate, width: number(0.001, 32768), height: number(0.001, 32768) },
  line: segment,
  arrow: { ...segment, head: object({ length: number(0, 32768), width: number(0, 32768) }, ['length', 'width']) },
  brush: { points: array(array(coordinate, 2, 2), 2, 512) },
  text: { x: coordinate, y: coordinate, fontSize: integer(20, 20), text: string(200, undefined, 0) },
};
const annotationShape = { oneOf: Object.entries(shapeFields).map(([type, fields]) =>
  object({ type: enumeration(type), ...annotationStyle, ...fields }, ['type', 'id', 'color', 'strokeWidth', 'fill', 'stroke',
    ...Object.keys(fields).filter(key => key !== 'head')])) };

const adbKey = { oneOf: [
  enumeration('BACK', 'HOME', 'APP_SWITCH', 'VOLUME_UP', 'VOLUME_DOWN', 'POWER', 'ENTER', 'DPAD_UP', 'DPAD_DOWN',
    'DPAD_LEFT', 'DPAD_RIGHT', 'DPAD_CENTER', 'DEL', 'ESCAPE', 'TAB', 'MENU'),
  { type: 'integer', enum: [3, 4, 19, 20, 21, 22, 23, 24, 25, 26, 61, 66, 67, 82, 111, 187] },
] };
const pointInput = { ...writable, x: pixel, y: pixel, frameWidth: positivePixel, frameHeight: positivePixel, geometryVersion };
const pointRequired = ['x', 'y', 'frameWidth', 'frameHeight'];
const helpers = { string, enumeration, integer, number, boolean, array, object, read, host, page, target, writable,
  geometryVersion, packageName, pixel, positivePixel, region, ratio, frameId, motionSessionId, annotationShape };

const tools = {
  android_capabilities: ['读取 Android 依赖、设备状态和工具披露目录。', host('capabilities')],
  android_tabs: ['列出、创建、选择或关闭当前会话域的设备标签。', {
    list: read('tab.list'), add: host('tab.add'),
    select: host('tab.select', { ...target, readOnly: boolean }, ['tabId']), close: host('tab.close', writable, ['tabId']),
  }],
  android_devices: ['查找已可见的设备、测试或连接设备，以及维护当前工作区的设备记录。配对与新增远端地址由面板处理。', {
    wait: read('device.wait', { id, mode: enumeration('usb', 'wifi', 'emulator'), bootCompleted: boolean, timeoutMs: integer(1, 120000) }),
    history: read('device.history'), summary: read('device.summary'),
    scan: host('device.scan', { mode: enumeration('usb', 'wifi', 'emulator') }),
    test: host('device.test', { id, channel }, ['id']),
    save: host('device.save', { id, channel }, ['id']),
    remove: host('device.remove', { id, leaseId }, ['id']),
    channel: host('device.channel', { id, channel, leaseId }, ['id', 'channel']),
    connect: host('device.connect', { ...writable, id, channel }, ['id']),
  }],
  android_display: ['读取当前设备像素空间、宽高及几何版本。', read('display', target)],
  android_control: ['读取、获取、续期或释放当前设备的短时控制租约。', {
    status: read('control', target),
    acquire: host('control', { ...target, leaseId, ttlMs: integer(1000, 30000) }),
    renew: host('control', { ...target, leaseId, ttlMs: integer(1000, 30000) }, ['leaseId']),
    release: host('control', writable, ['leaseId']),
  }, 'action', true],
  android_network: ['读取代理配置或有界的中继观测记录。每条连接只提取首次方法和状态，详尽请求由受信上游代理取证。', {
    status: read('network.status', target), events: read('network.events', { ...target, limit: integer(1, 100) }),
  }],
  android_state: ['读取当前会话域中的设备清单、选择和标签状态。', read('state')],
  android_status: ['读取已连接设备及其前台应用的当前状态。', read('status', target)],
  android_input: ['向已授权测试应用派发原生输入。坐标使用当前截图的设备像素及宽高。', {
    tap: page('input', pointInput, pointRequired),
    swipe: page('input', { ...pointInput, x2: pixel, y2: pixel, durationMs: integer(1, 10000) }, [...pointRequired, 'x2', 'y2']),
    key: page('input', { ...writable, key: adbKey }, ['key']),
    text: page('input', { ...writable, text: asciiText }, ['text']),
  }, 'kind', true],
  android_routes: ['读取目标当前前台测试应用可用的 Activity 或深链。', read('routes', target)],
  android_navigate: ['打开 routes 返回的已授权 Activity 或深链。', page('navigate', { ...writable,
    kind: enumeration('activity', 'deeplink'), value: string(2048), package: packageName }, ['kind', 'value'])],
  android_app: ['重启、停止、清除数据或卸载当前前台且已授权的测试应用。', page('app', { ...writable,
    operation: enumeration('restart', 'stop', 'clear', 'uninstall'), package: packageName }, ['operation', 'package'])],
  android_theme: ['切换目标设备深色主题。', page('theme', { ...writable, enabled: boolean }, ['enabled'])],
  android_proxy: ['启用或撤销预配置的设备代理。', page('proxy', { ...writable, enabled: boolean }, ['enabled'])],
  android_fixture: ['切换测试组件的权限、安全画面或自绘场景，或者退出该场景。原生权限弹窗由人类处理。',
    page('fixture', { ...writable, scenario: enumeration('permission', 'secure', 'surface', 'exit') }, ['scenario'])],
  android_logcat: ['读取当前前台应用进程的有界 Android 日志。', read('logcat', { ...target,
    limit: integer(1, 500), level: enumeration('V', 'D', 'I', 'W', 'E', 'F', 'S'), foregroundOnly: { type: 'boolean', const: true } })],
  ...structuredTools(helpers),
  ...gestureTools(helpers),
  ...captureTools(helpers),
  ...visionTools(helpers),
  ...motionTools(helpers),
  ...displayControlTools(helpers),
  ...diagnosticsTools(helpers),
  ...memoryTools(helpers),
  ...networkTools(helpers),
  ...appSdkTools(helpers),
  ...nativeTools(helpers),
  android_dynamic_correlate: ['按绝对毫秒时间窗或 traceId 查询当前设备时间线。时间邻近不能证明因果关系。',
    read('dynamic.correlate', { ...target, traceId: string(128), fromMs: integer(0, Number.MAX_SAFE_INTEGER),
      toMs: integer(0, Number.MAX_SAFE_INTEGER), limit: integer(1, 200), kind: string(64) })],
};

export const PAGE_ACTIONS = new Set(Object.values(tools)
  .flatMap(([, contract]) => Object.hasOwn(contract, 'runtime') ? [contract] : Object.values(contract))
  .filter(action => action.executionClass === 'page').map(action => action.runtime));

const ajv = new Ajv({ strict: true, ownProperties: true });
// Panel HTTP writes bypass tool argument validation. Use the very same wire contract.
export const validAnnotationShape = ajv.compile(annotationShape);

// DSH's declared schema dialect excludes numeric, length and pattern keywords.
// Keep closed objects and action branches for the model, and validate the full contract at dispatch.
function hostSchema(schema) {
  const { type, required, additionalProperties, properties, items, oneOf, minimum, maximum, minLength, maxLength,
    minItems, maxItems, minProperties, description, enum: values, const: constant } = schema;
  const hints = [description];
  if (minimum !== undefined && maximum !== undefined) hints.push(`范围 ${minimum}–${maximum}。`);
  if (minLength !== undefined && maxLength !== undefined) hints.push(`长度 ${minLength}–${maxLength}。`);
  if (minItems !== undefined && maxItems !== undefined) hints.push(`数量 ${minItems}–${maxItems}。`);
  if (minProperties !== undefined) hints.push(`至少 ${minProperties} 个字段。`);
  const documented = hints.filter(Boolean).join(' ');
  return {
    ...(type ? { type } : {}), ...(documented ? { description: documented } : {}),
    ...(required ? { required } : {}), ...(additionalProperties === undefined ? {} : { additionalProperties }),
    ...(properties ? { properties: Object.fromEntries(Object.entries(properties).map(([key, child]) => [key, hostSchema(child)])) } : {}),
    ...(items ? { items: hostSchema(items) } : {}), ...(oneOf ? { oneOf: oneOf.map(hostSchema) } : {}),
    ...(values ? { enum: values } : {}), ...(constant === undefined ? {} : { const: constant }),
  };
}

function actionParameters(actions, discriminator) {
  const names = Object.keys(actions);
  const keys = new Set(Object.values(actions).flatMap(action => Object.keys(action.properties)));
  const properties = { [discriminator]: enumeration(...names) };
  const required = [discriminator];
  for (const key of keys) {
    const allowed = names.filter(name => Object.hasOwn(actions[name].properties, key));
    const needs = allowed.filter(name => actions[name].required.includes(key));
    const variants = allowed.map(name => actions[name].properties[key]);
    const schema = { ...variants[0] };
    const hints = [schema.description];
    // Project the full admissible range while retaining action-specific validation at dispatch.
    for (const bound of ['minimum', 'maximum', 'minItems', 'maxItems']) {
      const bounds = variants.map(variant => variant[bound]);
      if (new Set(bounds).size <= 1) continue;
      schema[bound] = bound.startsWith('min') ? Math.min(...bounds) : Math.max(...bounds);
      hints.push(`${bound} ${allowed.map((name, i) => `${name}=${bounds[i]}`).join('、')}。`);
    }
    if (allowed.length < names.length) hints.push(`用于 ${allowed.join('、')}。`);
    if (needs.length === names.length) required.push(key);
    else if (needs.length) hints.push(`${needs.join('、')} 必填。`);
    properties[key] = { ...schema, description: hints.filter(Boolean).join(' ') || undefined };
  }
  return object(properties, required);
}

function assertValid(name, validate, args) {
  if (validate(args)) return;
  const issue = validate.errors[0];
  const field = issue.params.additionalProperty ?? issue.params.missingProperty ?? issue.instancePath;
  throw new AndroidError('INVALID_ARGUMENT', `${name} 参数无效${field ? ` (${field})` : ''}。`);
}

function textOutput(_args, value) {
  return [{ type: 'text', text: JSON.stringify(value) }];
}

function captureOutput(args, value) {
  const { attachment, ...metadata } = value;
  if (!attachment) return textOutput(args, value);
  return [{ type: 'image', attachment }, ...textOutput(args, metadata)];
}

export function createAndroidTools({ invoke, disclosure, deliverCapture, refreshDependencies } = {}) {
  const definitions = [];
  const groups = Object.keys(ANDROID_TOOL_GROUPS);
  const operations = { android_tools: { capability: 'android.p0', executionClass: 'hostOnly' } };
  const discoveryParameters = object({ action: enumeration('status', 'activate', 'reset'),
    groups: array(enumeration(...groups), 1, groups.length) }, ['action']);
  const validateDiscovery = ajv.compile(discoveryParameters);
  definitions.push({ name: 'android_tools', description: '查看、累加激活或重置 Android 能力组。groups 仅用于 activate，下一模型请求生效。',
    parameters: hostSchema(discoveryParameters), output: { schema: { type: 'object' }, render: textOutput }, async execute(args, exec = {}) {
      assertValid('android_tools', validateDiscovery, args);
      if (typeof refreshDependencies === 'function') await refreshDependencies();
      return disclosure().execute(args, exec.agent);
    } });

  for (const [name, [description, contract, discriminator = 'action', forwardDiscriminator = false]] of Object.entries(tools)) {
    const group = groups.find(id => ANDROID_TOOL_GROUPS[id].tools.includes(name)) ?? 'p0';
    const fixed = Object.hasOwn(contract, 'runtime');
    const parameters = fixed ? object(contract.properties, contract.required) : actionParameters(contract, discriminator);
    const validateFixed = fixed ? ajv.compile(parameters) : null;
    const validateActions = fixed ? null : Object.fromEntries(Object.entries(contract).map(([key, action]) => [key,
      ajv.compile(object({ [discriminator]: enumeration(key), ...action.properties }, [discriminator, ...action.required]))]));
    const contractFor = args => fixed ? contract : Object.hasOwn(contract, args?.[discriminator]) ? contract[args[discriminator]] : null;
    operations[name] = { capability: `android.${group}`,
      executionClass: fixed ? contract.executionClass : 'hostOnly', executionClassFor: args => contractFor(args)?.executionClass ?? 'hostOnly' };
    const definition = { name, description, parameters: hostSchema(parameters), output: { schema: { type: 'object' }, render: captureOutput }, async execute(args = {}, exec = {}) {
      const action = contractFor(args);
      if (!action) throw new AndroidError('INVALID_ARGUMENT', `${name} 的 ${discriminator} 无效。`);
      assertValid(name, validateFixed ?? validateActions[args[discriminator]], args);
      const payload = { ...args };
      if (!fixed && !forwardDiscriminator) delete payload[discriminator];
      const result = await invoke(action.runtime, payload, exec);
      if (name === 'android_capabilities') {
        if (typeof refreshDependencies === 'function') await refreshDependencies();
        return { ...result, disclosure: disclosure().status(exec.agent) };
      }
      if (Buffer.isBuffer(result?.png)) {
        if (deliverCapture) return deliverCapture(result, exec);
        const { png, ...metadata } = result;
        return metadata;
      }
      return result;
    } };
    if (NATIVE_TOOL_NAMES.includes(name)) definition.timeoutMs = 120000;
    // scrollUntil has an inner deadline of up to 60s and each iteration reads
    // and scrolls the tree; the outer tool call must stay above that budget.
    if (name === 'android_scroll_until') definition.timeoutMs = 70000;
    definitions.push(definition);
  }
  return { definitions, operations };
}
