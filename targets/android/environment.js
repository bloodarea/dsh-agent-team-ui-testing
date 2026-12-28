import { randomUUID } from 'node:crypto';
import { join } from 'node:path';
import { ENVIRONMENT_CAPABILITIES, createTargetTabs, defineEnvironmentEntry } from '../../core/index.js';
import { AndroidError, createAdb } from './adb.js';
import { createAndroidDevices } from './devices.js';
import { createAndroidOperations } from './operations.js';
import { createAndroidCompanion } from './companion.js';
import { createAndroidVisual } from './visual.js';
import { executeAndroidStructure } from './structure.js';
import { createAndroidTools } from './tools.js';
import { createAndroidRuntime } from './runtime.js';

const capabilities = ENVIRONMENT_CAPABILITIES.android;
export function androidDriver(snapshot) {
  const provider = 'android-native';
  const enabled = snapshot?.environment === 'android' && snapshot?.enabledEnvironments?.includes('android')
    && snapshot.environmentConfig?.enabled === true;
  return { provider, blocked: !enabled ? 'environment-disabled'
    : snapshot.provider !== provider ? 'provider-unsupported'
      : snapshot.providerConfig?.enabled !== true ? 'provider-disabled' : null };
}

const familyActions = {
  capture: { capture: 'screenshot', frame: 'frame' },
  network: { status: 'network.status', events: 'network.events', control: 'proxy' },
  display: { get: 'display' },
  canvas: { read: 'annotation.read', write: 'annotation.write' },
  targets: { list: 'tab.list', lease: 'control' },
};

export function createAndroidEnvironment({ log, configDirectory, resolveContext, disclosure, deliverCapture, refreshDependencies, injected = {} }) {
  let instance;
  const adb = injected.adb ?? createAdb();
  const getRuntime = () => instance ??= createAndroidRuntime({ adb, log,
    devices: injected.devices ?? createAndroidDevices({ adb, dir: join(configDirectory(), 'android-devices') }),
    operations: injected.operations ?? createAndroidOperations({ adb, companion: injected.companion ?? createAndroidCompanion({ adb }) }),
    visual: injected.visual ?? createAndroidVisual({ configDirectory: configDirectory() }), structure: executeAndroidStructure });
  const surface = createAndroidTools({ disclosure, deliverCapture, refreshDependencies, async invoke(action, args, exec) {
    const context = await resolveContext(exec);
    return getRuntime().request(action, args, context);
  } });
  const { definitions: tools, operations } = surface;
  const manifest = (id, kind) => ({ contractVersion: 1, id, class: kind, environment: 'android', capabilities });
  const axesAt = checkedAt => ({ support: { status: 'supported', checkedAt },
    enabled: { status: 'false', checkedAt }, dependency: { status: 'not-probed', checkedAt },
    connection: { status: 'not-probed', checkedAt }, target: { status: 'unbound', checkedAt }, capability: { status: 'not-probed', checkedAt } });

  const invokeP0 = (action) => async ({ args, context }) => {
    const value = await getRuntime().request(action, args, await resolveContext(context));
    if (action.startsWith('annotation.')) value.shapes = value.shapes.map(shape => ({ ...shape, shapeId: shape.id, kind: shape.type }));
    return { value, evidence: value.evidence ?? null };
  };

  const entry = defineEnvironmentEntry({ id: 'android', label: 'Android 原生应用', capabilities, operations, tools,
    executionClassFor: (name, args) => operations[name]?.executionClassFor?.(args) ?? operations[name]?.executionClass ?? null,
    driver: androidDriver, providerSupport: id => id === 'android-native' ? 'supported' : 'unsupported',
    surfaceAvailable: ({ config } = {}) => [config?.global, ...Object.values(config?.workspaces ?? {})].some(scope =>
      scope?.enabledEnvironments?.includes('android') && scope.environments?.android?.providers?.['android-native']?.enabled !== false),
    admitTool: (name, snapshot) => Object.hasOwn(operations, name) ? !androidDriver(snapshot).blocked : undefined,
    providerReadiness({ snapshot, entryConfig, checkedAt, axes }) {
      const enabled = entryConfig?.enabled === true && entryConfig?.providers?.['android-native']?.enabled === true;
      const statuses = enabled ? axes ?? axesAt(checkedAt) : axesAt(checkedAt);
      return { 'android-native': { id: 'android-native', selected: snapshot.provider === 'android-native',
        enabled, support: 'supported', implemented: true, axes: statuses } };
    },
    create() {
      const tabAction = action => async ({ tabId }, context) =>
        getRuntime().request(action, tabId === undefined ? {} : { tabId }, await resolveContext(context));
      const targetAdapter = {
        manifest: manifest('android', 'target'),
        async probe({ snapshot }) {
          const checkedAt = Date.now();
          const axes = axesAt(checkedAt);
          const blocked = androidDriver(snapshot).blocked;
          if (!blocked) {
            axes.enabled = { status: 'true', checkedAt };
            try { await adb.resolve(); axes.dependency = { status: 'ok', checkedAt }; }
            catch (error) { axes.dependency = { status: 'failed', reason: error.code ?? 'dependency-missing', checkedAt }; }
          } else axes.enabled.reason = blocked;
          return { environment: 'android', configRevision: snapshot.revision, checkedAt, axes };
        },
        async createSession({ scope, snapshot }) {
          const session = { sessionId: randomUUID(), scopeId: scope?.id ?? null, environment: 'android',
            configRevision: snapshot.revision, generation: 0, target: null, closed: false,
            async listTargets() { return session.target ? [session.target] : []; },
            async bind() { throw new AndroidError('TARGET_NOT_BOUND', '请通过 Android 设备标签绑定目标', 409); },
            async close() { session.closed = true; }, async dispose() { await session.close(); } };
          return session;
        },
        tabs: createTargetTabs({ environment: 'android', handlers: { list: tabAction('tab.list'), open: tabAction('tab.add'),
          close: tabAction('tab.close'), select: tabAction('tab.select') } }),
        async dispose() {},
      };
      const capabilityAdapter = {
        manifest: { ...manifest('android.adb.tools', 'capability'), operations: Object.keys(operations) },
        operationStatus() {
          return Object.fromEntries(Object.keys(operations).map(name => [name, { support: 'supported',
            availability: name === 'android_tools' || name === 'android_capabilities' ? 'available' : 'not-probed' }]));
        },
        preflight(args) { return { ok: Boolean(args && typeof args === 'object' && !Array.isArray(args)) }; },
        async invoke({ snapshot, context }) {
          if (androidDriver(snapshot).blocked) throw new AndroidError('ADAPTER_DISABLED', 'Android 原生应用未启用', 409);
          const value = await context.execute();
          context.rawResult = value;
          return { value, evidence: value.evidence ?? null };
        },
        async dispose() {},
      };
      const p0Provider = {
        manifest: { ...manifest('android.adb.p0', 'p0'), families: ['A', 'B', 'C', 'D', 'E'] },
        familyStatus() { return Object.fromEntries(['A', 'B', 'C', 'D', 'E'].map(id => [id, {
          support: 'supported', availability: 'not-probed', ...(id === 'B' ? { reason: 'adb-proxy-control' } : {}),
        }])); },
        ...Object.fromEntries(Object.entries(familyActions).map(([family, actions]) => [family,
          Object.fromEntries(Object.entries(actions).map(([method, action]) => [method, invokeP0(action)]))])),
        async dispose() {},
      };
      return { targetAdapter, capabilityAdapter, p0Provider, dispose: async () => { await instance?.dispose(); } };
    },
  }, { log });
  return { entry, request: (action, args, context) => getRuntime().request(action, args, context), sweep: () => instance?.sweep() };
}
