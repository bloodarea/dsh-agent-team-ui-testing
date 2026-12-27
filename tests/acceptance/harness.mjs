/**
 * Acceptance harness: loads the *real* plugin entry (../../index.js), mounts it on a fake Cordis
 * context, and exposes the registered agent tools plus the plugin's HTTP handler.
 *
 * The browser under test is the plugin's own headless Chromium (index.js spawns it through
 * CDP). Nothing in this file talks to CDP directly: all page operations go through the exact
 * tool implementations the Agent would call. The fake context implements the Cordis surface
 * index.js actually uses:
 *
 *   effect(fn, label)        -> runs fn() now, returns a disposer
 *   tools.register(def)      -> captures the tool definition, returns a disposer
 *   webServer.register(entry)-> captures the HTTP handler, returns a disposer
 *   webServer.registerUpgrade({path, handler}) -> captures the upgrade route
 *   ctx.get('connection')    -> configurable fake connection service (requestRejection)
 *   skills.register(skill)   -> captures the skill registration, returns a disposer
 *   logger.info(text)        -> captures plugin logs
 *   inject(deps, cb)         -> invokes cb with this same context immediately
 *
 * For the WebSocket frame pipeline the harness also starts a *real* node:http server
 * (startPluginHttpServer) that dispatches to the captured prefix route and upgrade routes, plus
 * a Node 22 native WebSocket client helper (connectFrameWebSocket) and an upgrade handler
 * invoker with a socket stub (invokeUpgradeRoute) for auth/loopback security probes.
 *
 * Everything is zero-dependency and read-only for the repository besides the evidence directory.
 */
import { EventEmitter } from 'node:events';
import { existsSync, mkdtempSync, readFileSync, readdirSync, realpathSync, rmSync, writeFileSync } from 'node:fs';
import { readdir, stat } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { apply } from '../../index.js';

/**
 * The tool surface implemented by index.js, 37 execution tools:
 *   10 T1 (docs/architecture.md + docs/viewport-control.md §7 `browser_viewport`)
 * + 1 P0-D annotations (`browser_annotation`, docs/viewport-control.md)
 * + 1 P0-E multi-tab (`browser_tabs`, docs/internal/p0e-multitab-contract.md §3)
 * + 7 T2 (docs/t2-structured-gui.md §2.2) + 6 T3 (docs/t3-vision.md §2.1)
 * + 7 network P0 (docs/network-p0.md §2)
 * + 5 Web T4 dynamic behavior (contract docs/t4-dynamic-behavior.md §7, implementation contract
 *   docs/t4-dynamic-behavior.md §2: dynamic_session / motion_observe / motion_analyze /
 *   motion_control / dynamic_correlate).
 *
 * `required` is the *registered JSON schema* required array only. The contract's runtime
 * constraints (exactly one of ref/selector, exactly one of direction/to, wait condition legality,
 * network `action` enumerations) are NOT expressible as a required array - they are validated at
 * execution time - so `required: []` here never means "no arguments allowed".
 */
/**
 * The always-disclosed discovery/selection entry. It is registered next to the 37 execution tools
 * but is not a Web operation, so it is kept out of EXPECTED_TOOLS (whose groups mirror the
 * operation inventory). Suites that count the registration surface add it explicitly.
 */
export const DISCOVERY_TOOL = 'browser_tools';

export const EXPECTED_TOOLS = Object.freeze([
  // --- T1 (docs/architecture.md) -------------------------------------------------------------
  Object.freeze({ name: 'browser_navigate', required: ['url'] }),
  Object.freeze({ name: 'browser_eval', required: ['expression'] }),
  Object.freeze({ name: 'browser_screenshot', required: [] }),
  Object.freeze({ name: 'browser_input', required: ['events'] }),
  Object.freeze({ name: 'browser_network', required: [] }),
  Object.freeze({ name: 'browser_computed_style', required: ['selector'] }),
  Object.freeze({ name: 'browser_http_request', required: ['url'] }),
  Object.freeze({ name: 'browser_state', required: [] }),
  Object.freeze({ name: 'browser_capabilities', required: [] }),
  // P0-E (docs/internal/p0e-multitab-contract.md §3): one new tool, 35 → 36.
  Object.freeze({ name: 'browser_tabs', required: ['action'] }),
  // Shared viewport (docs/viewport-control.md §7): `action` is the only registered required field;
  // "get accepts no other field / set needs at least one view field" is enforced at execution time.
  Object.freeze({ name: 'browser_viewport', required: ['action'] }),
  // P0-D annotations (docs/viewport-control.md): 36 → 37. `action` is the only registered required
  // field; "read accepts no other field / draw needs shapes / erase needs ids or point / the
  // foreground claim" are enforced at execution time.
  Object.freeze({ name: 'browser_annotation', required: ['action'] }),
  // --- T2 (docs/t2-structured-gui.md §2.2) ------------------------------------------------
  Object.freeze({ name: 'browser_snapshot', required: [] }),
  Object.freeze({ name: 'browser_click', required: [] }),
  Object.freeze({ name: 'browser_type', required: ['text'] }),
  Object.freeze({ name: 'browser_scroll', required: [] }),
  Object.freeze({ name: 'browser_fill_form', required: ['fields'] }),
  Object.freeze({ name: 'browser_node_state', required: [] }),
  Object.freeze({ name: 'browser_wait_for', required: [] }),
  // --- T3 (docs/t3-vision.md §2.1) --------------------------------------------------------
  // The `required` arrays are fixed by the contract: conditional requirements (drag needs `to`,
  // move forbids button/clickCount/steps/durationMs, baseline per-action field sets) are enforced
  // at execution time, never smuggled into the registered schema.
  Object.freeze({ name: 'browser_vision_image', required: [] }),
  Object.freeze({ name: 'browser_vision_find', required: ['query'] }),
  Object.freeze({ name: 'browser_vision_compare', required: ['before', 'after'] }),
  Object.freeze({ name: 'browser_vision_act', required: ['productId', 'action', 'point'] }),
  Object.freeze({ name: 'browser_vision_baseline', required: ['action'] }),
  Object.freeze({ name: 'browser_vision_check', required: ['cases'] }),
  // --- network P0 (docs/network-p0.md §2) --------------------------------------------------
  // `action` is required by every tool whose behaviour is action-dispatched; `events`, `detail`
  // and the diagnostic-only tools take no required argument (their runtime constraints, e.g.
  // "events needs since or cursor", are enforced at execution time).
  Object.freeze({ name: 'browser_network_session', required: ['action'] }),
  Object.freeze({ name: 'browser_network_events', required: [] }),
  Object.freeze({ name: 'browser_network_detail', required: [] }),
  Object.freeze({ name: 'browser_network_trace', required: ['action'] }),
  Object.freeze({ name: 'browser_network_control', required: ['action'] }),
  Object.freeze({ name: 'browser_network_evidence', required: ['action'] }),
  Object.freeze({ name: 'browser_network_subscribe', required: ['action'] }),
  // --- FR-11 Cookie Store (cookie-store.js): 37 → 38 ---------------------------------------
  Object.freeze({ name: 'browser_cookies', required: ['action'] }),
  // --- FR-01 Scope & Safety Controller (security-scope.js): 38 → 39 ------------------------
  Object.freeze({ name: 'browser_security_scope', required: ['action'] }),
  // --- FR-02 Attack Surface Discovery (attack-surface.js): 39 → 40 -------------------------
  Object.freeze({ name: 'browser_surface', required: ['action'] }),
  // --- FR-03/FR-04 JavaScript static analysis (script-analysis.js): 40 → 41 -------------------
  Object.freeze({ name: 'browser_script', required: ['action'] }),
  // --- FR-09/FR-10 security findings + rules (finding.js): 41 → 42 ---------------------------
  Object.freeze({ name: 'browser_findings', required: ['action'] }),
  // --- FR-08 business logic (business-logic.js): 42 → 43 -------------------------------------
  Object.freeze({ name: 'browser_biz', required: ['action'] }),
  // --- Web T4 dynamic behavior (docs/t4-dynamic-behavior.md §7.2) --------------------------
  // Only the contract-fixed root `required` entries are registered; every conditional rule
  // (captureVisual->source, source->encoding, window xor frameIds, action-specific control
  // fields, ...) is enforced at execution time by the plugin.
  Object.freeze({ name: 'browser_dynamic_session', required: ['action'] }),
  Object.freeze({ name: 'browser_motion_observe', required: ['motionSessionId'] }),
  Object.freeze({ name: 'browser_motion_analyze', required: ['motionSessionId', 'assertions'] }),
  Object.freeze({ name: 'browser_motion_control', required: ['motionSessionId', 'action'] }),
  Object.freeze({ name: 'browser_dynamic_correlate', required: ['dynamicSessionId'] }),
]);

/** The seven Web T2 tools declared in docs/t2-structured-gui.md §2.2. */
export const T2_TOOLS = Object.freeze(EXPECTED_TOOLS.filter((tool) => [
  'browser_snapshot', 'browser_click', 'browser_type', 'browser_scroll',
  'browser_fill_form', 'browser_node_state', 'browser_wait_for',
].includes(tool.name)));

/** The six Web T3 static-vision tools declared in docs/t3-vision.md §2.1. */
export const T3_TOOLS = Object.freeze(EXPECTED_TOOLS.filter((tool) => [
  'browser_vision_image', 'browser_vision_find', 'browser_vision_compare',
  'browser_vision_act', 'browser_vision_baseline', 'browser_vision_check',
].includes(tool.name)));

/** The seven network P0 tools declared in docs/network-p0.md §2. */
export const NETWORK_TOOLS = Object.freeze(EXPECTED_TOOLS.filter((tool) => [
  'browser_network_session', 'browser_network_events', 'browser_network_detail',
  'browser_network_trace', 'browser_network_control', 'browser_network_evidence',
  'browser_network_subscribe',
].includes(tool.name)));

/** The five Web T4 dynamic-behavior tools declared in docs/t4-dynamic-behavior.md §7.2. */
export const T4_TOOLS = Object.freeze(EXPECTED_TOOLS.filter((tool) => [
  'browser_dynamic_session', 'browser_motion_observe', 'browser_motion_analyze',
  'browser_motion_control', 'browser_dynamic_correlate',
].includes(tool.name)));

/** Alias kept for suites that name the group by capability id (`web.t4.dynamic-behavior`). */
export const DYNAMIC_TOOLS = T4_TOOLS;

/** The Web T1 tools (9 original + `browser_viewport` + `browser_annotation`), excluded from every
 * newer group. `browser_annotation` is P0-D but is registered in the same table section. */
export const T1_TOOLS = Object.freeze(EXPECTED_TOOLS.filter((tool) => !T2_TOOLS.some((t2) => t2.name === tool.name)
  && !T3_TOOLS.some((t3) => t3.name === tool.name)
  && !NETWORK_TOOLS.some((net) => net.name === tool.name)
  && !T4_TOOLS.some((t4) => t4.name === tool.name)));

/**
 * The tools that existed before the network P0 round (T1 + T2 + T3, 23 after the viewport round).
 * Suites that assert "the old surface did not regress" compare against this list instead of the
 * full 35, so the historical assertion keeps its original strength while each newer group is
 * asserted separately.
 */
export const LEGACY_TOOLS = Object.freeze(EXPECTED_TOOLS.filter((tool) => !NETWORK_TOOLS.some((net) => net.name === tool.name)
  && !T4_TOOLS.some((t4) => t4.name === tool.name)));

export const PROFILE_PREFIX = 'dsh-ui-testing-';

/**
 * Capture output isolation (docs/capture-p0.md §6).
 *
 * `browser_screenshot` writes PNGs to `DSH_UI_TESTING_CAPTURE_DIR` when set, otherwise to
 * `<calling session cwd>/output/capture/<actionId>.png`. Acceptance suites must never write into
 * the repository, so a suite that has not chosen a root itself gets a private temporary one here,
 * removed best-effort on exit. This is test infrastructure, not product behaviour: production
 * runs keep the session-workspace default.
 *
 * A caller that already set the variable (tests/acceptance/capture-p0.mjs sets its own per-run
 * root before importing this module) keeps its root and owns the cleanup, so
 * `CAPTURE_TMP_ROOT` is `undefined` for it.
 */
export const CAPTURE_TMP_ROOT = (() => {
  const configured = process.env.DSH_UI_TESTING_CAPTURE_DIR;
  if (typeof configured === 'string' && configured.trim() !== '') return undefined;
  let dir;
  try {
    dir = mkdtempSync(join(tmpdir(), 'dsh-ui-testing-capture-'));
  } catch {
    return undefined;
  }
  process.env.DSH_UI_TESTING_CAPTURE_DIR = dir;
  process.once('exit', () => {
    try { rmSync(dir, { recursive: true, force: true }); } catch { /* best effort */ }
  });
  return dir;
})();

/** The temporary capture root this harness installed (undefined when the caller supplied one). */
export function captureTempRoot() {
  return CAPTURE_TMP_ROOT;
}

export function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export function waitFor(check, { timeoutMs = 10000, intervalMs = 100, label = 'condition' } = {}) {
  return new Promise((resolve, reject) => {
    const started = Date.now();
    let lastError;
    const tick = async () => {
      try {
        const value = await check();
        if (value) return resolve(value);
      } catch (error) {
        lastError = error;
      }
      if (Date.now() - started >= timeoutMs) {
        const detail = lastError ? ` (last error: ${lastError.message})` : '';
        return reject(new Error(`timed out after ${timeoutMs}ms waiting for ${label}${detail}`));
      }
      setTimeout(tick, intervalMs);
    };
    tick();
  });
}

/** Profile directories the plugin creates under tmpdir() (`mkdtemp(join(tmpdir(), 'dsh-ui-testing-'))`). */
export async function snapshotProfileDirs() {
  try {
    const names = await readdir(tmpdir());
    return names.filter((name) => name.startsWith(PROFILE_PREFIX)).map((name) => join(tmpdir(), name));
  } catch {
    return [];
  }
}

/**
 * Find headless Chromium main processes whose `--user-data-dir` is one of the plugin's temp
 * profiles. Only /proc is read; no process is signalled unless the caller explicitly asks.
 */
export function scanPluginChromeProcesses() {
  const found = [];
  let entries;
  try {
    entries = readdirSync('/proc');
  } catch {
    return found;
  }
  for (const entry of entries) {
    if (!/^\d+$/.test(entry)) continue;
    let raw;
    try {
      raw = readFileSync(`/proc/${entry}/cmdline`);
    } catch {
      continue;
    }
    if (!raw.length) continue;
    const args = raw.toString('utf8').split('\0').filter(Boolean);
    if (!args.length) continue;
    if (!args.some((arg) => arg === '--headless=new')) continue;
    const profileArg = args.find((arg) => arg.startsWith('--user-data-dir='));
    if (!profileArg) continue;
    const profileDir = profileArg.slice('--user-data-dir='.length);
    if (!profileDir.includes(PROFILE_PREFIX)) continue;
    let parentPid;
    try {
      const status = readFileSync(`/proc/${entry}/stat`, 'utf8');
      parentPid = Number(status.slice(status.lastIndexOf(')') + 2).split(' ')[1]);
    } catch { continue; }
    found.push({ pid: Number(entry), parentPid, profileDir, bin: args[0], args });
  }
  return found;
}

export function isProcessAlive(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}

export async function pathExists(target) {
  try {
    await stat(target);
    return true;
  } catch {
    return false;
  }
}

/** Create the fake Cordis context surface used by index.js. */
export function createFakeCordisContext({
  connection, attachments, sessions, sessionPersistence, workspaceRegistry, agents, agentTeams, peer,
} = {}) {
  const toolDefs = new Map();
  const toolOptions = new Map();
  const httpHandlers = [];
  const upgradeHandlers = [];
  const skillRegistrations = [];
  const skillProviders = [];
  const skillControls = [];
  const logs = [];
  const effects = [];
  const events = new EventEmitter();

  const recordEffect = (fn, label) => {
    let cleanup;
    let threw;
    try {
      cleanup = fn();
    } catch (error) {
      threw = error;
    }
    const entry = {
      label: label || 'effect',
      dispose() {
        if (typeof cleanup === 'function') return cleanup();
        return undefined;
      },
    };
    effects.push(entry);
    if (threw) throw threw;
    return () => {
      const index = effects.indexOf(entry);
      if (index >= 0) effects.splice(index, 1);
      return entry.dispose();
    };
  };

  const ctx = {
    // index.js uses ctx.tools.register(...) inside ctx.effect(...).
    tools: {
      register(definition, options) {
        toolDefs.set(definition.name, definition);
        if (options !== undefined) toolOptions.set(definition.name, options);
        return () => {
          toolDefs.delete(definition.name);
          toolOptions.delete(definition.name);
        };
      },
    },
    // index.js registers { kind: 'prefix', path, handler }.
    webServer: {
      register(entry) {
        httpHandlers.push(entry);
        return () => {
          const index = httpHandlers.indexOf(entry);
          if (index >= 0) httpHandlers.splice(index, 1);
        };
      },
      // WebSocket upgrade route: { path, handler: (req, socket, head) => void }.
      registerUpgrade(route) {
        upgradeHandlers.push(route);
        return () => {
          const index = upgradeHandlers.indexOf(route);
          if (index >= 0) upgradeHandlers.splice(index, 1);
        };
      },
    },
    // Optional skills service (index.js guards with ctx.inject(['skills'], ...)).
    // Supports both the legacy `register(skill)` and the provider API used by the environment
    // isolation work, so the same plugin entry runs against real DSH and this fake context.
    skills: {
      register(skill) {
        skillRegistrations.push(skill);
        return () => {
          const index = skillRegistrations.indexOf(skill);
          if (index >= 0) skillRegistrations.splice(index, 1);
        };
      },
      registerProvider(create) {
        if (typeof create !== 'function') throw new TypeError('registerProvider requires a factory');
        const controller = new AbortController();
        const control = {
          signal: controller.signal,
          invalidate() {
            for (const entry of skillProviders) entry.dirty = true;
          },
        };
        const provider = create(control);
        const entry = { provider, dirty: true, control };
        skillProviders.push(entry);
        skillControls.push(control);
        return () => {
          const index = skillProviders.indexOf(entry);
          if (index >= 0) skillProviders.splice(index, 1);
          controller.abort();
        };
      },
    },
    logger: {
      info(text) { logs.push(String(text)); },
      warn(text) { logs.push('WARN ' + String(text)); },
      error(text) { logs.push('ERROR ' + String(text)); },
      debug() {},
    },
    effect: recordEffect,
    attachments,
    on(name, listener) {
      events.on(name, listener);
      return recordEffect(() => () => events.off(name, listener), `event:${name}`);
    },
    async emit(name, ...args) {
      await Promise.all(events.listeners(name).map((listener) => listener(...args)));
    },
    inject(deps, callback) {
      const list = Array.isArray(deps) ? deps : [deps];
      // Mirror optional service injection: absence must exercise the base64 fallback path.
      if (list.some((name) => !ctx[name])) return () => {};
      const sub = { ...ctx, effect: recordEffect };
      sub.skills = ctx.skills;
      const disposer = callback(sub);
      return () => {
        if (typeof disposer === 'function') disposer();
      };
    },
    get(name) {
      if (name === 'tools') return ctx.tools;
      if (name === 'webServer') return ctx.webServer;
      if (name === 'skills') return ctx.skills;
      if (name === 'logger') return ctx.logger;
      if (name === 'connection') return ctx.__internal.connection;
      if (name === 'attachments') return ctx.attachments;
      if (name === 'sessions') return ctx.__internal.sessions;
      if (name === 'sessionPersistence') return ctx.__internal.sessionPersistence;
      if (name === 'workspaceRegistry') return ctx.__internal.workspaceRegistry;
      // M2a identity seam: a host without `agents` (the default) exercises the standalone
      // degradation; a test that injects them exercises the exact-object/roster path.
      if (name === 'agents') return ctx.__internal.agents;
      if (name === 'agentTeams') return ctx.__internal.agentTeams;
      return undefined;
    },
    // Cordis services can also be read as properties (ctx.connection?.requestRejection(...)).
    get connection() { return ctx.__internal.connection; },
    get sessions() { return ctx.__internal.sessions; },
    get sessionPersistence() { return ctx.__internal.sessionPersistence; },
    get workspaceRegistry() { return ctx.__internal.workspaceRegistry; },
    get agents() { return ctx.__internal.agents; },
    get agentTeams() { return ctx.__internal.agentTeams; },
  };
  ctx.__internal = {
    toolDefs, toolOptions, httpHandlers, upgradeHandlers, skillRegistrations, skillProviders,
    skillControls, logs, effects,
    connection: connection ?? undefined,
    sessions, sessionPersistence, workspaceRegistry,
    agents: agents ?? undefined,
    agentTeams: agentTeams ?? undefined,
    peer: peer ?? undefined,
    plugin: undefined,
  };
  return ctx;
}

function findHttpHandler(ctx, pathname) {
  for (const entry of ctx.__internal.httpHandlers) {
    if (entry.kind !== 'prefix') continue;
    if (pathname === entry.path || pathname.startsWith(entry.path + '/')) return entry;
  }
  return undefined;
}

/**
 * Minimal fake IncomingMessage/ServerResponse pair. The plugin's readJson() attaches its
 * listeners synchronously when the handler starts, so emitting the body on next tick works.
 */
export function callHttpHandler(ctx, { method = 'GET', path = '/', body, rawBody, headers = {}, peer } = {}) {
  const entry = findHttpHandler(ctx, path.split('?')[0]);
  if (!entry) return Promise.reject(new Error(`no HTTP handler registered for ${path}`));
  const req = new EventEmitter();
  req.url = path;
  req.method = method;
  // Lower-case header names, exactly like node:http exposes them to the plugin.
  req.headers = Object.fromEntries(Object.entries(headers).map(([name, value]) => [String(name).toLowerCase(), value]));
  req.destroy = () => {};
  const res = {
    statusCode: 0,
    headers: {},
    body: '',
    finished: false,
    writeHead(status, headers) {
      this.statusCode = status;
      this.headers = { ...headers };
      return this;
    },
    end(chunk) {
      if (chunk !== undefined && chunk !== null) this.body += Buffer.isBuffer(chunk) ? chunk.toString('utf8') : String(chunk);
      this.finished = true;
    },
  };
  // A host that admits the request itself (0.3.0+) passes the Peer as the third argument.
  const handlerPromise = entry.handler(req, res, peer);
  process.nextTick(() => {
    if (rawBody !== undefined || body !== undefined) {
      const payload = rawBody !== undefined ? rawBody : JSON.stringify(body);
      req.emit('data', Buffer.from(payload, 'utf8'));
    }
    req.emit('end');
  });
  return Promise.resolve(handlerPromise).then(() => {
    let json;
    try { json = JSON.parse(res.body); } catch { json = undefined; }
    return { statusCode: res.statusCode, headers: res.headers, body: res.body, json };
  });
}

/**
 * Mount the real plugin on a fake context.
 * @returns tools/invoke/request helpers plus lifecycle/cleanup helpers.
 */
/**
 * Default fake workspace identity: every session id maps to the same canonical directory, which
 * the fake workspace registry resolves to one stable workspace id. This preserves the historical
 * "one shared runtime inside one apply" semantics for the M0–M2 probes, while still exercising
 * the real session -> cwd -> workspaceRegistry resolution chain.
 */
export function defaultWorkspaceDirectory() {
  return realpathSync(fileURLToPath(new URL('../../', import.meta.url)));
}

export function createFakeSessionsService({ cwd, sessions = new Map() } = {}) {
  return {
    get(id) {
      if (sessions.has(id)) return sessions.get(id);
      return cwd ? { id, header: { cwd } } : undefined;
    },
  };
}

export function createFakeWorkspaceRegistry({ path, id = 'workspace-default', workspaces = [] } = {}) {
  const entries = [...workspaces];
  if (path && id) entries.push({ id, path, sessionIds: [] });
  return {
    // DSH WorkspaceRegistry.resolveByPath is async (Promise<Workspace | undefined>); the fake
    // mirrors that so the real async path is what the acceptance suite exercises.
    async resolveByPath(candidate) {
      const hit = entries.find((workspace) => workspace.path === candidate);
      return hit ? { id: hit.id } : undefined;
    },
    list() { return entries.map((workspace) => ({ ...workspace, sessionIds: [...(workspace.sessionIds || [])] })); },
  };
}

/**
 * Fake Agent registry (`ctx.agents`): exact-object lookup only, like the native service.
 *
 * Returning a *different* object for the same id is the realistic stale-reference case, so tests
 * must be able to express it — pass `objects` and mutate it, or use `replace()`.
 */
export function createFakeAgentRegistry(agents = []) {
  const objects = new Map(agents.map((agent) => [String(agent.id), agent]));
  return {
    objects,
    get(id) { return objects.get(String(id)); },
    replace(agent) { objects.set(String(agent.id), agent); return agent; },
    remove(id) { return objects.delete(String(id)); },
  };
}

/**
 * Fake native Team service (`ctx.agentTeams`): `tryMembership(agent)` + `listMembers(root)`.
 *
 * `membership` may be a value or a function of the exact agent; `rows` the same. A throwing
 * function models the "probe could not prove anything" case the identity resolver must refuse.
 */
export function createFakeAgentTeamService({ membership, rows = [] } = {}) {
  return {
    tryMembership(agent) {
      return typeof membership === 'function' ? membership(agent) : membership;
    },
    listMembers(root) {
      return typeof rows === 'function' ? rows(root) : rows;
    },
  };
}

export function createFakeSessionPersistenceService({ entries = new Map(), error } = {}) {
  return {
    async stat(id) {
      if (error) throw error;
      return entries.get(id);
    },
  };
}

export async function createHarness({
  name = 'harness', connection, attachments, sessions, sessionPersistence, workspaceRegistry,
  configDir, allowTestEnvironments = false, applyOptions,
  // M2a identity seam. `services.agents` = the native Agent registry (`get(id)` -> exact Agent),
  // `services.agentTeams` = the native Team service (`tryMembership(agent)` + `listMembers(root)`).
  // Omitting them is the real "host without those services" case and must keep working through the
  // standalone degradation, so nothing here changes the behaviour of existing callers.
  services = undefined,
  // 0.3.0-shaped hosts admit the request themselves and hand the handler a PeerScope; supplying one
  // here makes every `request()`/upgrade behave like that host. Omitted = the 0.2.x contract.
  peer = undefined,
} = {}) {
  const workspaceDir = defaultWorkspaceDirectory();
  // Isolate authoritative config per harness: never read/write the user's DSH_HOME. The plugin
  // reads this env when apply() runs, so set it before apply. A previous harness's value is
  // restored on dispose so parallel/sequential harnesses cannot delete each other's directory.
  const previousConfigDir = process.env.DSH_UI_TESTING_CONFIG_DIR;
  const previousAllowTest = process.env.DSH_UI_TESTING_ALLOW_TEST_ENV;
  const ownConfigDir = configDir || mkdtempSync(join(tmpdir(), 'dsh-utb-config-'));
  // 新契约下"没有视图选择"就是默认视图（空态），没有 web 工具。绝大多数测试要验证的是 web
  // 工具链本身，所以给夹具一个显式的宿主默认视图；要测空态的用例自己改配置。
  if (!existsSync(join(ownConfigDir, 'config.json'))) {
    writeFileSync(join(ownConfigDir, 'config.json'), JSON.stringify({
      version: 1, revision: 0, global: { view: 'web', environment: 'web' },
    }));
  }
  process.env.DSH_UI_TESTING_CONFIG_DIR = ownConfigDir;
  if (allowTestEnvironments) process.env.DSH_UI_TESTING_ALLOW_TEST_ENV = '1';
  const ctx = createFakeCordisContext({
    connection,
    attachments,
    sessions: sessions ?? createFakeSessionsService({ cwd: workspaceDir }),
    workspaceRegistry: workspaceRegistry ?? createFakeWorkspaceRegistry({ path: workspaceDir }),
    sessionPersistence: sessionPersistence ?? createFakeSessionPersistenceService(),
    agents: services?.agents,
    agentTeams: services?.agentTeams,
    peer,
  });
  // The plugin returns { registry } for the fake-ctx acceptance surface (Cordis ignores it).
  if (services?.tools) ctx.tools = services.tools;
  ctx.__internal.plugin = apply(ctx, applyOptions);
  const tools = ctx.__internal.toolDefs;

  const invoke = async (toolName, args = {}, exec) => {
    const definition = tools.get(toolName);
    if (!definition) throw new Error(`tool not registered: ${toolName}`);
    const startedAt = Date.now();
    try {
      const value = await definition.execute(args, exec);
      const content = definition.output?.render ? await definition.output.render(args, value) : [];
      return { invoked: toolName, args, ok: true, value, content, durationMs: Date.now() - startedAt };
    } catch (error) {
      return {
        invoked: toolName,
        args,
        ok: false,
        threw: true,
        error: {
          name: error && error.name,
          message: String((error && error.message) || error),
          code: error && error.code,
          category: error && error.category,
          retryable: error && error.retryable,
          details: error && error.details,
          keys: error && typeof error === 'object' ? Object.keys(error) : [],
        },
        durationMs: Date.now() - startedAt,
      };
    }
  };

  const request = (options) => callHttpHandler(ctx, { peer: ctx.__internal.peer, ...options });

  // Per-step admission as the real ToolsService would evaluate it: every `when` receives the
  // agent context and a cancelled-free signal. A throwing condition is reported as rejected.
  const evaluateAdmission = async (agent = { id: 'harness-agent', session: { header: { cwd: workspaceDir } } }) => {
    const admitted = new Set();
    const signal = new AbortController().signal;
    for (const [toolName, definition] of tools) {
      const options = ctx.__internal.toolOptions.get(toolName);
      if (!options || typeof options.when !== 'function') {
        admitted.add(toolName);
        continue;
      }
      try {
        if (await options.when({ agent, modelSelection: {}, signal })) admitted.add(toolName);
      } catch {
        // A rejected condition excludes the tool; it must never abort the harness.
      }
    }
    return admitted;
  };

  const listSkills = async (options = {}) => {
    const out = [];
    for (const entry of ctx.__internal.skillProviders) {
      const list = await entry.provider.list(options);
      const candidates = Array.isArray(list) ? list : (list && Array.isArray(list.candidates) ? list.candidates : []);
      out.push(...candidates);
    }
    return out;
  };

  const getSkill = async (skillName, options = {}) => {
    const candidates = await listSkills(options);
    const candidate = candidates.find((item) => item.name === skillName);
    if (!candidate) return undefined;
    for (const entry of ctx.__internal.skillProviders) {
      const definition = await entry.provider.get(candidate, options);
      if (definition) return definition;
    }
    return undefined;
  };

  const dispose = async () => {
    for (const entry of [...ctx.__internal.effects].reverse()) {
      try { await entry.dispose(); } catch { /* cleanup must not mask results */ }
    }
    ctx.__internal.effects.length = 0;
    if (!configDir) {
      try { rmSync(ownConfigDir, { recursive: true, force: true }); } catch { /* best effort */ }
    }
    if (process.env.DSH_UI_TESTING_CONFIG_DIR === ownConfigDir) {
      if (previousConfigDir === undefined) delete process.env.DSH_UI_TESTING_CONFIG_DIR;
      else process.env.DSH_UI_TESTING_CONFIG_DIR = previousConfigDir;
    }
    if (allowTestEnvironments) {
      if (previousAllowTest === undefined) delete process.env.DSH_UI_TESTING_ALLOW_TEST_ENV;
      else process.env.DSH_UI_TESTING_ALLOW_TEST_ENV = previousAllowTest;
    }
  };

  const closeBrowser = async () => {
    try {
      return await request({ method: 'POST', path: '/plugins/ui-testing/close', body: {} });
    } catch (error) {
      return { statusCode: 0, error: String(error && error.message || error) };
    }
  };

  return {
    name,
    ctx,
    tools,
    toolNames: () => [...tools.keys()],
    toolDefinitions: () => [...tools.values()],
    toolOptions: () => new Map(ctx.__internal.toolOptions),
    evaluateAdmission,
    listSkills,
    getSkill,
    invoke,
    request,
    closeBrowser,
    dispose,
    logs: ctx.__internal.logs,
    skillRegistrations: ctx.__internal.skillRegistrations,
    upgradeRoutes: () => [...ctx.__internal.upgradeHandlers],
    httpRoutes: () => [...ctx.__internal.httpHandlers],
    setConnection: (service) => { ctx.__internal.connection = service; },
    getConnection: () => ctx.__internal.connection,
    setSessions: (service) => { ctx.__internal.sessions = service; },
    setSessionPersistence: (service) => { ctx.__internal.sessionPersistence = service; },
    setWorkspaceRegistry: (service) => { ctx.__internal.workspaceRegistry = service; },
    workspaceDir,
  };
}

/* ------------------------------------------------------------------------------------------------
 * WebSocket frame pipeline helpers: real HTTP server around the plugin's registered routes,
 * Node 22 native WebSocket client, binary frame parsing and upgrade-handler socket-stub probing.
 * ---------------------------------------------------------------------------------------------- */

/** Fake `connection` service with a mutable requestRejection result (401 / 403 / undefined).
 *
 * `legacy: false` builds the DSH 0.3.0 shape: no `requestRejection` at all, admission done by the
 * caller and delivered as a PeerScope. Use it together with `createHarness({ peer })` to prove the
 * plugin still admits the panel there.
 */
export function createFakeConnectionService({ rejection, admit, browserPeer, legacy = true } = {}) {
  let current = rejection;
  const calls = [];
  const admits = [];
  const service = {
    calls,
    admits,
    browserPeer,
    admit(request) {
      admits.push(request);
      return typeof admit === 'function' ? admit(request) : admit;
    },
    setRejection(value) { current = value; },
    getRejection() { return current; },
    setAdmit(value) { this.admit = (request) => { admits.push(request); return typeof value === 'function' ? value(request) : value; }; },
    setBrowserPeer(value) { this.browserPeer = value; },
  };
  if (legacy !== false) {
    service.requestRejection = (request) => {
      calls.push(request);
      return typeof current === 'function' ? current(request) : current;
    };
  }
  return service;
}

/**
 * Start a real node:http server that dispatches to the routes the plugin registered on the fake
 * context: prefix HTTP handler(s) via server.on('request') and exact upgrade routes via
 * server.on('upgrade'). Used to drive the plugin's frame WebSocket surface with a real browser-
 * grade client while still executing the exact production handler code.
 *
 * @returns { url, wsUrl, port, close } — wsUrl is the ws:// base (no path).
 */
export async function startPluginHttpServer(harness, { host = '127.0.0.1', port = 0, peer } = {}) {
  const { createServer } = await import('node:http');
  const httpHandlers = harness.ctx.__internal.httpHandlers;
  const upgradeHandlers = harness.ctx.__internal.upgradeHandlers;
  const sockets = new Set();
  const requests = [];
  const upgrades = [];

  const matchHttp = (pathname) => {
    let best;
    for (const entry of httpHandlers) {
      if (entry.kind === 'prefix' && (pathname === entry.path || pathname.startsWith(entry.path + '/'))) {
        if (!best || entry.path.length > best.path.length) best = entry;
      } else if (entry.kind === 'exact' && pathname === entry.path) {
        best = entry;
      }
    }
    return best;
  };

  const server = createServer((req, res) => {
    requests.push({ method: req.method, url: req.url, at: Date.now() });
    const pathname = new URL(req.url || '/', `http://${host}`).pathname;
    const entry = matchHttp(pathname);
    if (!entry) {
      res.writeHead(404, { 'content-type': 'application/json; charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: 'no route for ' + pathname }));
      return;
    }
    Promise.resolve(entry.handler(req, res, peer)).catch((error) => {
      if (!res.headersSent) {
        res.writeHead(500, { 'content-type': 'application/json; charset=utf-8' });
        res.end(JSON.stringify({ ok: false, error: String((error && error.message) || error) }));
      } else {
        try { res.end(); } catch { /* ignore */ }
      }
    });
  });

  server.on('connection', (socket) => {
    sockets.add(socket);
    socket.on('close', () => sockets.delete(socket));
  });

  server.on('upgrade', (req, socket, head) => {
    const pathname = new URL(req.url || '/', `http://${host}`).pathname;
    upgrades.push({ url: req.url, pathname, at: Date.now() });
    const entry = upgradeHandlers.find((route) => route.path === pathname);
    if (!entry) {
      try {
        socket.write('HTTP/1.1 404 Not Found\r\nconnection: close\r\ncontent-length: 0\r\n\r\n');
      } catch { /* ignore */ }
      try { socket.destroy(); } catch { /* ignore */ }
      return;
    }
    Promise.resolve(entry.handler(req, socket, head, peer)).catch(() => {
      try { socket.destroy(); } catch { /* ignore */ }
    });
  });

  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(port, host, () => {
      server.off('error', reject);
      resolve();
    });
  });
  const address = server.address();
  const actualPort = typeof address === 'object' && address ? address.port : port;
  const base = `http://${host}:${actualPort}`;
  return {
    host,
    port: actualPort,
    url: base,
    wsUrl: `ws://${host}:${actualPort}`,
    server,
    httpHandlers: () => [...httpHandlers],
    upgradeHandlers: () => [...upgradeHandlers],
    requests,
    upgrades,
    close: () => new Promise((resolve) => {
      try { server.closeAllConnections?.(); } catch { /* ignore */ }
      for (const socket of sockets) { try { socket.destroy(); } catch { /* ignore */ } }
      server.close(() => resolve());
      setTimeout(resolve, 1500).unref?.();
    }),
  };
}

/** Parse one binary frame message: [uint32BE headerLength][JSON header][JPEG bytes]. */
export function parseFrameBinary(buffer) {
  if (!buffer || buffer.length < 4) return undefined;
  const headerLength = buffer.readUInt32BE(0);
  if (!Number.isInteger(headerLength) || headerLength <= 0 || 4 + headerLength > buffer.length) return undefined;
  let header;
  try {
    header = JSON.parse(buffer.subarray(4, 4 + headerLength).toString('utf8'));
  } catch {
    return undefined;
  }
  return { header, jpeg: buffer.subarray(4 + headerLength), totalBytes: buffer.length, headerLength };
}

export function isJpegBuffer(buffer) {
  return Boolean(buffer && buffer.length >= 4 && buffer[0] === 0xff && buffer[1] === 0xd8);
}

function handleWsMessage(client, event) {
  const data = event?.data;
  if (typeof data === 'string') {
    let parsed = data;
    try { parsed = JSON.parse(data); } catch { /* keep raw text */ }
    client.textMessages.push(parsed);
    if (parsed && typeof parsed === 'object' && parsed.type === 'hello') client.hellos.push(parsed);
    return;
  }
  let buffer;
  if (data instanceof ArrayBuffer) buffer = Buffer.from(data);
  else if (ArrayBuffer.isView(data)) buffer = Buffer.from(data.buffer, data.byteOffset, data.byteLength);
  else if (Buffer.isBuffer(data)) buffer = data;
  else if (typeof Blob !== 'undefined' && data instanceof Blob) {
    data.arrayBuffer().then((ab) => recordBinaryFrame(client, Buffer.from(ab))).catch(() => {});
    return;
  } else return;
  recordBinaryFrame(client, buffer);
}

function recordBinaryFrame(client, buffer) {
  client.binaryMessages.push(buffer);
  const parsed = parseFrameBinary(buffer);
  if (!parsed) {
    client.malformedBinary.push(buffer.subarray(0, 64).toString('hex'));
    return;
  }
  client.frames.push({ ...parsed, receivedAt: Date.now() });
}

/**
 * Connect a Node 22 native WebSocket client. Resolves once the handshake opens; rejects on
 * handshake failure/timeout. The returned client accumulates `hellos`, `frames`, text messages.
 */
export function connectFrameWebSocket(url, { timeoutMs = 6000 } = {}) {
  const client = {
    url,
    ws: undefined,
    opened: false,
    closed: false,
    error: undefined,
    closeCode: undefined,
    closeReason: '',
    hellos: [],
    textMessages: [],
    frames: [],
    binaryMessages: [],
    malformedBinary: [],
    openedAt: undefined,
  };
  return new Promise((resolve, reject) => {
    let settled = false;
    let ws;
    try {
      ws = new WebSocket(url);
    } catch (error) {
      client.error = String((error && error.message) || error);
      reject(client);
      return;
    }
    client.ws = ws;
    try { ws.binaryType = 'arraybuffer'; } catch { /* ignore */ }
    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      client.error = 'timeout waiting for websocket open';
      try { ws.close(); } catch { /* ignore */ }
      reject(client);
    }, timeoutMs);
    ws.addEventListener('open', () => {
      client.opened = true;
      client.openedAt = Date.now();
      if (!settled) { settled = true; clearTimeout(timer); resolve(client); }
    });
    ws.addEventListener('message', (event) => handleWsMessage(client, event));
    ws.addEventListener('error', (event) => {
      client.error = String(event?.message || event?.error?.message || 'websocket error');
      if (!settled) { settled = true; clearTimeout(timer); reject(client); }
    });
    ws.addEventListener('close', (event) => {
      client.closed = true;
      client.closeCode = event?.code;
      client.closeReason = event?.reason;
      if (!settled) { settled = true; clearTimeout(timer); reject(client); }
    });
  });
}

/** Await a predicate over a connected WebSocket client's accumulated messages. */
export function waitForWebSocket(client, predicate, { timeoutMs = 8000, intervalMs = 50, label = 'websocket message' } = {}) {
  return waitFor(() => {
    const value = predicate(client);
    return value || undefined;
  }, { timeoutMs, intervalMs, label });
}

export function closeFrameWebSocket(client, { code = 1000, reason = 'acceptance done' } = {}) {
  return new Promise((resolve) => {
    if (!client?.ws || client.closed) return resolve();
    const timer = setTimeout(resolve, 2000);
    client.ws.addEventListener('close', () => { clearTimeout(timer); resolve(); }, { once: true });
    try { client.ws.close(code, reason); } catch { clearTimeout(timer); resolve(); }
  });
}

/**
 * Socket stub for directly invoking a captured upgrade handler (auth / loopback probes).
 * Implements the small Duplex surface upgrade handlers typically use.
 */
export class FakeUpgradeSocket extends EventEmitter {
  constructor({ remoteAddress = '203.0.113.9', remotePort = 41234, localAddress = '127.0.0.1', localPort = 3080 } = {}) {
    super();
    this.remoteAddress = remoteAddress;
    this.remotePort = remotePort;
    this.localAddress = localAddress;
    this.localPort = localPort;
    this.written = [];
    this.writtenBytes = 0;
    this.ended = false;
    this.destroyed = false;
    this.destroyError = undefined;
    this.writable = true;
    this.readable = true;
  }

  write(chunk) {
    if (!this.writable) return false;
    this.written.push(Buffer.from(chunk));
    this.writtenBytes += Buffer.byteLength(chunk);
    return true;
  }

  end(chunk) {
    if (chunk !== undefined) this.write(chunk);
    this.ended = true;
    this.writable = false;
    this.emit('finish');
    return this;
  }

  destroy(error) {
    this.destroyed = true;
    this.destroyError = error;
    this.writable = false;
    this.readable = false;
    this.emit('close');
    return this;
  }

  setTimeout() { return this; }
  setNoDelay() { return this; }
  setKeepAlive() { return this; }
  ref() { return this; }
  unref() { return this; }
  get writtenText() { return Buffer.concat(this.written).toString('latin1'); }
}

/** Invoke the captured upgrade route directly with a forged remote address (no real TCP). */
export function invokeUpgradeRoute(harness, {
  path = '/plugins/ui-testing/frames',
  remoteAddress = '203.0.113.9',
  headers = {},
} = {}) {
  const entry = harness.upgradeRoutes().find((route) => route.path === path);
  if (!entry) return undefined;
  const socket = new FakeUpgradeSocket({ remoteAddress });
  const req = {
    method: 'GET',
    url: path,
    httpVersion: '1.1',
    socket,
    connection: socket,
    complete: false,
    headers: {
      host: 'fixture.example',
      connection: 'Upgrade',
      upgrade: 'websocket',
      'sec-websocket-key': 'dGhlIHNhbXBsZSBub25jZQ==',
      'sec-websocket-version': '13',
      ...headers,
    },
  };
  let thrown;
  let result;
  try {
    result = entry.handler(req, socket, Buffer.alloc(0));
  } catch (error) {
    thrown = error;
  }
  const settled = Promise.resolve(result).then(
    () => ({ thrown: undefined }),
    (error) => ({ thrown: error }),
  );
  return { entry, req, socket, result, thrown, settled };
}
