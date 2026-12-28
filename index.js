/**
 * Host half of the UI testing plugin — the plugin entry and the public Host seams.
 *
 * This file keeps the decisions that belong to the Host: which tools exist and how they are
 * disclosed, config/scope resolution, identity (principal) resolution, HTTP authentication and
 * routing, readiness aggregation and diagnostics wiring, plus the environment registrations it
 * assembles by environment id. The Web platform implementation — browser process, page runtimes,
 * page registry, protocol tables — lives in `targets/web/host.js` and is reached only through
 * imports; the Web environment's registration entry lives in `targets/web/environment.js`.
 */
import { execFileSync, spawn } from 'node:child_process';
import { accessSync, constants as fsConstants, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, statSync, unlinkSync } from 'node:fs';
import { chmod, mkdtemp, readFile, realpath, rm } from 'node:fs/promises';
import { homedir, tmpdir } from 'node:os';
import { delimiter, extname, isAbsolute, join, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createHash, randomUUID, timingSafeEqual } from 'node:crypto';
import http from 'node:http';
import https from 'node:https';
import net from 'node:net';
import { performance } from 'node:perf_hooks';

import { attachFramePush } from './frame-push.js';
import { resolveProviderExecutable, verifyProviderProduct } from './targets/web/adapter.js';
import { createWebToolSurface } from './targets/web/tools.js';
import { createWebInvoker } from './targets/web/invoke.js';
import { createWebRoutes } from './targets/web/routes.js';
import { createBlenderViewport, encodeViewportResponse, parseViewportRequest } from './targets/three-d/runtime.js';
import { createBlenderProjectDirectory, listBlenderProjects, readBlenderProjectPreview, resolveBlenderProject } from './targets/three-d/projects.js';
import { readBlenderReference, referenceError } from './targets/three-d/references.js';
import { createWebFramePush } from './targets/web/frame-transport.js';
import { createWebTransition } from './targets/web/transition.js';
import { BrowserError, Cdp, asBrowserError, checkAbort, abortable, redactUrl, redactText, validateTarget } from './browser-safety.js';
import {
  classifySelectWrite, normalizeSelectProjection, normalizeSelectWriteRequest,
  selectProbeDeclaration, selectWriteExpression,
} from './select-control.js';
import { openPageContextMenu, applyPageContextAction } from './context-menu.js';
import { createCrossEnvironment } from './integration/cross-environment.js';
import { createDiagnose } from './integration/diagnose.js';
import { createEvidenceDeliverables } from './integration/evidence-deliverables.js';
import { createEnvironmentDirectory } from './core/environments.js';
import { createWebEnvironmentEntry } from './targets/web/environment.js';
import { createBlenderEnvironmentEntry } from './targets/three-d/environment.js';
import { androidDriver, createAndroidEnvironment } from './targets/android/environment.js';
import { ANDROID_ROUTES, handleAndroidRoute } from './targets/android/routes.js';
import { nativeReadinessSnapshot, refreshNativeReadiness } from './targets/android/native.js';
import { createBlenderCapture } from './targets/three-d/tools.js';
import { ArtifactStore, SpecStore } from './targets/three-d/spec/index.js';
import { safeDirectory } from './targets/three-d/spec/disk.js';
import { createFakeEnvironmentEntry } from './targets/fake/environment.js';
import { createToolDisclosure, DISCOVERY_TOOL, DIAGNOSTIC_TOOLS as DISCLOSURE_DIAGNOSTIC_TOOLS, ENVIRONMENT_SWITCH_TOOL } from './integration/tool-disclosure.js';
import { nowMonoMs } from './core/clock.js';
import { webProviderSupport } from './core/config.js';
import {
  ACTOR_SELECTION_KEY_PREFIX, AUTHORIZE_REASON, CONTROL_EVENT, CONTROL_STATE, EFFECT,
  PAGE_GROUP_KEY_PREFIX, PAGE_TARGET_KEY_PREFIX, PRINCIPAL_ROLE, PRINCIPAL_SOURCE, RESOURCE,
  applyControlTransition, authorize, authorizeAll, makeActorSelectionKey, makeControl,
  makeOwnership, makePageAccess, makePageGroupKey, makePageTargetKey, makePrincipal,
  operationEffect, parsePageGroupKey, projectPermissions,
} from './core/index.js';
import { defaultTabPrincipalResolver, resolvePrincipal } from './integration/tab-principal.js';
import {
  AGENT_HOLD_MS, ANNOTATION_AGENT_ACTIONS, ANNOTATION_AGENT_DEFAULT_STROKE, ANNOTATION_AGENT_MAX_SHAPES_PER_CALL, ANNOTATION_ERASE_DEFAULT_RADIUS, ANNOTATION_FOREGROUND_TTL_MS,
  ANNOTATION_LIMITS, ANNOTATION_SPACE, ANNOTATION_TYPES, ANNOTATION_VERSION, BrowserHost, CAPTURE_LIMITS,
  CAPTURE_PERSIST_RULES, CAPTURE_WARNING_VOCABULARY, CLOSED_HISTORY_LIMIT, DYNAMIC_ASSERTION_TYPES, DYNAMIC_BASES, DYNAMIC_DIRECTIONS,
  DYNAMIC_INTERNAL, DYNAMIC_LIMITS, DYNAMIC_MILESTONE, DYNAMIC_REGISTERED_TOOLS, DYNAMIC_SOURCES, DYNAMIC_TOOL_NAMES,
  FrameSource, HTTP_DEFAULTS, HTTP_LIMITS, HttpClient, IDLE_MS_DEFAULT, IMAGE_INLINE_BASE64_LIMIT,
  LEGACY_SCOPE, MAX_PAGES_DEFAULT, MODIFIER_BITS, NETWORK_LIMIT, NETWORK_SUBTARGETS, POPUP_NOTICES_LIMIT,
  PROFILE_RM_RETRIES, PROFILE_RM_RETRY_DELAY_MS, ROUTE_PREFIX, Runtime, RuntimeRegistry, T2_FORM_KINDS,
  T2_LIMITS, T4_LIMITS, TAB_ACQUIRE_TIMEOUT_DEFAULT_MS, TAB_ACQUIRE_TIMEOUT_MAX_MS, TAB_WAIT_POLL_DEFAULT_MS, TAB_WAIT_POLL_MAX_MS,
  TAB_WAIT_POLL_MIN_MS, TAB_WAIT_TIMEOUT_DEFAULT_MS, TAB_WAIT_TIMEOUT_MAX_MS, UNASSIGNED_SCOPE, UNSCOPED_ROOT, UNSCOPED_SCOPE_FACTORY,
  VIEWER_TTL_MS, VIEW_LIMITS, VIEW_PRESETS, WORKSPACE_ISOLATION_DEFAULTS, addCaptureWarning, annotationLimits,
  assertCaptureBudget, captureEnvRoot, captureRootFor, checkPixelSize, chromeCandidatePaths, createBaselineStore,
  createCaptureMapping, decodePng, delay, detectImageAnomaly, dynamicActionTarget, dynamicCapabilityConstraints,
  dynamicJsonProjection, dynamicMonoNow, elementPickRequest, ensureWebHostModules, envPositiveInt, expandViewPatch,
  expectedPixelSize, headerValue, inlineImageDelivery, inspectPng, losslessJson,
  network, normalizeAgentAnnotationCall, normalizeAnnotationPublish, normalizeCaptureRequest, normalizeModifiers, normalizeViewportRequest,
  pathScope, pickComputedStyle, pickElementAt, projectAttachment, projectCaptureMapping, publishCapture,
  readAnnotationBody, readComputedStyleFallback, resolveCapturePath, resolveChromeExecutable, sessionScope, t2BooleanField,
  t2IntegerField, t2ModifierList, t2NumberField, t2Object, t2RejectUnknown, t2StringField,
  vision, workspaceScope,
} from './targets/web/host.js';

// The Web runtime and its platform helpers stay importable from the plugin entry: this file is the
// assembly point, and existing hosts and tests import them from here.
export {
  BrowserHost, CAPTURE_WARNING_VOCABULARY, DYNAMIC_LIMITS, FrameSource, HttpClient, IMAGE_INLINE_BASE64_LIMIT,
  Runtime, RuntimeRegistry, WORKSPACE_ISOLATION_DEFAULTS, chromeCandidatePaths, inlineImageDelivery,
  pickComputedStyle, readComputedStyleFallback, resolveChromeExecutable,
} from './targets/web/host.js';
export { BrowserError, Cdp } from './browser-safety.js';

/**
 * Cordis service lookup (property form as a fallback).
 *
 * The page registry needs the native roster for a control transfer, but reading a Cordis context is
 * the Host's job: the registry receives this function instead of a context it would query itself.
 */
function hostService(ctx, name) {
  try {
    if (ctx && typeof ctx.get === 'function') {
      const value = ctx.get(name);
      if (value !== undefined) return value;
    }
  } catch { /* fall back to the property form */ }
  try { return ctx ? ctx[name] : undefined; } catch { return undefined; }
}

export const loadWebHostModules = ensureWebHostModules;
// Read-only diagnostic: did this host ever load the Web-only module chain?
export { webHostModuleFacts } from './targets/web/host.js';

export const inject = ['tools', 'webServer'];

/**
 * Chromium/Chrome executable discovery (contract §9.3).
 *
 * Nothing is resolved at module load: a deployment may mount the browser later, a test may set
 * `DSH_UI_TESTING_CHROME` after importing this module, and a missing browser must not make the
 * whole plugin fail to load. Resolution happens once, lazily, right before the spawn, and the
 * result is cached (keyed by the configured value, so changing the env var re-resolves).
 * Everything reported back is a path — the configuration never holds secrets.
 */

const SCOPE_HEADER_VERSION = 'x-ui-testing-scope-version';

const SCOPE_HEADER_SESSION = 'x-ui-testing-session-id';

const SCOPE_HEADER_SCOPE = 'x-ui-testing-scope';

const SCOPE_HEADER_BINDING = 'x-ui-testing-scope-binding';
/**
 * Optional hint for a session-scoped GUI request: `primary` means "render this workspace's primary
 * tab, do not apply the Agent session's selectedTab" (P0-E). The panel's own view is authoritative
 * for the panel; the Agent selection only routes tools. Only the literal `primary` is accepted and
 * only together with a sessionId — a binding already names its runtime.
 */

const SCOPE_HEADER_TAB = 'x-ui-testing-scope-tab';

const SCOPE_TAB_PRIMARY = 'primary';
/**
 * "This runtime is my selected tab and I am visible" (P0-D `browser_annotation`).
 *
 * Only the authenticated panel sends it, and only while it is displaying that tab — a selected
 * internal tab, its DSH seat visible, and the GUI page itself not hidden. It is a claim, not a
 * permission: the Host only turns it into a short freshness window, and `read` never needs it.
 */

const SCOPE_HEADER_FOREGROUND = 'x-ui-testing-gui-foreground';

const SCOPE_SPECIAL_VALUES = new Set(['recent', 'unassigned']);

function scopeToken(value, name) {
  if (typeof value !== 'string') return undefined;
  const text = value.trim();
  if (!text) return undefined;
  if (text.length > 256 || /[\u0000-\u001f\u007f]/u.test(text)) throw new BrowserError('SCOPE_INVALID', `${name} 不合法`);
  return text;
}

function scopeSpecial(value) {
  const text = String(value).trim().toLowerCase();
  if (!SCOPE_SPECIAL_VALUES.has(text)) throw new BrowserError('SCOPE_INVALID', `scope 只支持 recent/unassigned，收到 ${value}`);
  return { mode: text };
}

/** `x-ui-testing-scope-tab` / `tab=`: only the literal `primary`, only with a sessionId. */

/** `x-ui-testing-scope-tab` / `tab=`: only the literal `primary`, only with a sessionId. */
function scopeTabHint(value) {
  if (value === undefined || value === null || value === '') return undefined;
  if (String(value).trim().toLowerCase() !== SCOPE_TAB_PRIMARY) {
    throw new BrowserError('SCOPE_INVALID', `scope-tab 只支持 ${SCOPE_TAB_PRIMARY}，收到 ${value}`);
  }
  return SCOPE_TAB_PRIMARY;
}

/**
 * HTTP scope protocol. No scope headers at all = the old protocol (`legacy:default`); any scope
 * header without a protocol version, or two different identities in one request, is a 400.
 */

function parseHttpScope(req) {
  const headers = (req && req.headers) || {};
  const version = headerValue(headers, SCOPE_HEADER_VERSION);
  const sessionId = headerValue(headers, SCOPE_HEADER_SESSION);
  const special = headerValue(headers, SCOPE_HEADER_SCOPE);
  const binding = headerValue(headers, SCOPE_HEADER_BINDING);
  const tab = headerValue(headers, SCOPE_HEADER_TAB);
  const present = [version, sessionId, special, binding, tab].filter((value) => value !== undefined && value !== '');
  if (present.length === 0) return { mode: 'legacy' };
  if (version === undefined || version === '') throw new BrowserError('SCOPE_INVALID', `缺少 ${SCOPE_HEADER_VERSION}`);
  if (version !== '1') throw new BrowserError('SCOPE_INVALID', `不支持的 scope 版本：${version}`);
  const identities = [sessionId, special, binding].filter((value) => value !== undefined && value !== '');
  if (identities.length > 1) throw new BrowserError('SCOPE_INVALID', '同一请求只能给出一种 scope 身份（sessionId / scope / binding）');
  if (identities.length === 0) throw new BrowserError('SCOPE_INVALID', 'scopeVersion=1 必须给出 sessionId、scope 或 binding');
  const tabHint = scopeTabHint(tab);
  if (tabHint && !sessionId) throw new BrowserError('SCOPE_INVALID', 'scope-tab 只能与 sessionId 一起使用');
  if (binding) return { mode: 'binding', runtimeId: scopeToken(binding, 'binding') };
  if (special) return scopeSpecial(special);
  return { mode: 'session', sessionId: scopeToken(sessionId, 'sessionId'), tab: tabHint };
}

/** The WS query form of the same protocol: ?scopeVersion=1&sessionId=… / &scope=… / &binding=… */

/** The WS query form of the same protocol: ?scopeVersion=1&sessionId=… / &scope=… / &binding=… */
function parseScopeQuery(rawUrl) {
  let url;
  try { url = new URL(rawUrl || '/', 'http://localhost'); }
  catch { throw new BrowserError('SCOPE_INVALID', '非法的 WebSocket 地址'); }
  const version = url.searchParams.get('scopeVersion');
  const sessionId = url.searchParams.get('sessionId');
  const special = url.searchParams.get('scope');
  const binding = url.searchParams.get('binding');
  const tab = url.searchParams.get('tab');
  if (version === null) {
    if (sessionId !== null || special !== null || binding !== null || tab !== null) throw new BrowserError('SCOPE_INVALID', '缺少 scopeVersion');
    return { mode: 'legacy' };
  }
  if (version !== '1') throw new BrowserError('SCOPE_INVALID', `不支持的 scope 版本：${version}`);
  const identities = [sessionId, special, binding].filter((value) => value !== null && value !== '');
  if (identities.length > 1) throw new BrowserError('SCOPE_INVALID', '同一连接只能给出一种 scope 身份（sessionId / scope / binding）');
  if (identities.length === 0) throw new BrowserError('SCOPE_INVALID', 'scopeVersion=1 必须给出 sessionId、scope 或 binding');
  const tabHint = scopeTabHint(tab);
  if (tabHint && !sessionId) throw new BrowserError('SCOPE_INVALID', 'scope-tab 只能与 sessionId 一起使用');
  if (binding) return { mode: 'binding', runtimeId: scopeToken(binding, 'binding') };
  if (special) return scopeSpecial(special);
  return { mode: 'session', sessionId: scopeToken(sessionId, 'sessionId'), tab: tabHint };
}

/** Status for the workspace-isolation error taxonomy (everything else stays 500 for compat). */

/** Status for the workspace-isolation error taxonomy (everything else stays 500 for compat). */
function scopeHttpStatus(code) {
  switch (code) {
    // Optimistic-concurrency loss on the shared viewport (docs/viewport-control.md).
    case 'VIEWPORT_CONFLICT': return 409;
    case 'BUSY': return 409;
    case 'SCOPE_INVALID': return 400;
    case 'SCOPE_FORBIDDEN': return 403;
    case 'SCOPE_NOT_FOUND': return 404;
    case 'SCOPE_UNAVAILABLE': return 503;
    case 'RUNTIME_LIMIT': return 503;
    // Team/page access model (M2a, ruling §7.3). The HTTP surface must answer with the same code
    // the tool surface uses, otherwise a refused page write looks like a Host crash over HTTP.
    case 'TAB_FORBIDDEN': return 403;
    case 'TAB_NOT_FOUND': return 404;
    case 'TARGET_GONE': return 410;
    case 'TAB_CONTROL_CHANGED': return 409;
    case 'TAB_OWNERSHIP_STALE': return 409;
    case 'TAB_OBSERVATION_STALE': return 409;
    case 'TAB_LIMIT': return 409;
    case 'TAB_IDENTITY_UNAVAILABLE': return 503;
    case 'OBSERVATION_UNAVAILABLE': return 503;
    case 'TARGET_NOT_BOUND': return 400;
    case 'INVALID_ARGUMENT': return 400;
    default: return 500;
  }
}

/**
 * Codes that are *pre-dispatch refusals* and must never become a page's `lastError` (ruling §7.3).
 *
 * A page's lastError answers "what went wrong with this page". "You may not write it", "your
 * revision is stale" and "the budget is full" are answers about the *caller*, and writing them onto
 * the target would blame the page — and its owner — for somebody else's refusal.
 */

const NON_PAGE_ERROR_CODES = new Set([
  'TAB_FORBIDDEN', 'TAB_NOT_FOUND', 'TAB_CONTROL_CHANGED', 'TAB_OWNERSHIP_STALE',
  'TAB_OBSERVATION_STALE', 'TAB_IDENTITY_UNAVAILABLE', 'TAB_LIMIT', 'OBSERVATION_UNAVAILABLE',
  'RUNTIME_LIMIT', 'TARGET_NOT_BOUND', 'INVALID_ARGUMENT', 'SCOPE_FORBIDDEN', 'SCOPE_NOT_FOUND',
]);

async function readSessionDirectory(ctx, sessionId, { cwd, signal } = {}) {
  let dir = typeof cwd === 'string' && cwd ? cwd : undefined;
  let liveSession = false;
  if (!dir) {
    const sessions = hostService(ctx, 'sessions');
    if (sessions && typeof sessions.get === 'function') {
      let session;
      try { session = sessions.get(sessionId); }
      catch { throw new BrowserError('SCOPE_UNAVAILABLE', '会话服务读取失败', { scope: 'session' }); }
      if (session) {
        liveSession = true;
        const headerCwd = session.header && session.header.cwd;
        if (typeof headerCwd === 'string' && headerCwd) dir = headerCwd;
      }
    }
  }
  if (!dir) {
    const persistence = hostService(ctx, 'sessionPersistence');
    if (persistence && typeof persistence.stat === 'function') {
      let stat;
      try { stat = await persistence.stat(sessionId, signal ? { signal } : undefined); }
      catch (error) {
        if (signal?.aborted) throw new BrowserError('ABORTED', '操作已取消');
        throw new BrowserError('SCOPE_UNAVAILABLE', '会话存储读取失败', { scope: 'session' });
      }
      if (stat === undefined) {
        // `undefined` is the only "definitely absent" answer; a thrown error is a 503 above.
        if (!liveSession) throw new BrowserError('SCOPE_NOT_FOUND', '会话不存在', { scope: 'session' });
      } else {
        const headerCwd = stat && stat.header && stat.header.cwd;
        if (typeof headerCwd === 'string' && headerCwd) dir = headerCwd;
        else liveSession = true;
      }
    }
  }
  return dir;
}

async function resolveSessionScope(ctx, sessionId, options = {}) {
  const dir = await readSessionDirectory(ctx, sessionId, options);
  const registryService = hostService(ctx, 'workspaceRegistry');
  const rescueBySession = () => {
    if (!registryService || typeof registryService.list !== 'function') return undefined;
    let list;
    try { list = registryService.list(); }
    catch { throw new BrowserError('SCOPE_UNAVAILABLE', '工作区注册表读取失败', { scope: 'workspace' }); }
    if (!Array.isArray(list)) return undefined;
    const matches = list.filter((workspace) => workspace && typeof workspace.id === 'string'
      && Array.isArray(workspace.sessionIds) && workspace.sessionIds.includes(sessionId));
    return matches.length === 1 ? workspaceScope(matches[0].id) : undefined;
  };
  const missingPath = (error) => Boolean(error) && (error.code === 'ENOENT' || error.code === 'ENOTDIR');
  if (dir) {
    let canonical;
    try { canonical = await realpath(dir); }
    catch (error) {
      // ENOENT/ENOTDIR: the directory is gone -> membership rescue or a degraded scope.
      // EACCES/EIO/...: a storage/permission fault, never "unregistered directory".
      if (!missingPath(error)) throw new BrowserError('SCOPE_UNAVAILABLE', '工作目录不可读', { scope: 'path' });
      canonical = undefined;
    }
    if (canonical) {
      if (registryService && typeof registryService.resolveByPath === 'function') {
        let workspace;
        try {
          // DSH WorkspaceRegistry.resolveByPath returns Promise<Workspace | undefined>.
          workspace = await registryService.resolveByPath(canonical);
        } catch (error) {
          // A path removed between realpath() and the registry lookup is a missing directory,
          // not a registry fault: membership rescue first, then the degraded path scope (we still
          // hold the canonical spelling from realpath()).
          if (missingPath(error)) {
            const rescuedOnRace = rescueBySession();
            if (rescuedOnRace) return rescuedOnRace;
            return pathScope(canonical);
          }
          throw new BrowserError('SCOPE_UNAVAILABLE', '工作区注册表读取失败', { scope: 'workspace' });
        }
        if (workspace && typeof workspace.id === 'string' && workspace.id) return workspaceScope(workspace.id);
      }
      // Exact realpath equality only: a parent directory must never claim a nested workspace.
      const rescued = rescueBySession();
      if (rescued) return rescued;
      return pathScope(canonical);
    }
    const rescued = rescueBySession();
    if (rescued) return rescued;
  }
  if (!sessionId) return UNASSIGNED_SCOPE;
  return sessionScope(sessionId);
}

async function resolveBlenderWorkspace(ctx, scope, signal) {
  const fallback = { key: `${scope.mode}:${scope.sessionId || scope.runtimeId || ''}`, root: null };
  if (scope.mode !== 'session') return fallback;
  const registry = hostService(ctx, 'workspaceRegistry');
  const listed = registry?.list?.();
  const workspaces = Array.isArray(listed) ? listed : [];
  const matches = workspaces.filter((item) => Array.isArray(item?.sessionIds) && item.sessionIds.includes(scope.sessionId));
  if (matches.length > 1) return null;
  const directory = matches.length ? null : await readSessionDirectory(ctx, scope.sessionId, { signal });
  const cwd = directory && isAbsolute(directory) ? await realpath(directory).catch((error) => {
    if (error.code === 'ENOENT' || error.code === 'ENOTDIR') return null;
    throw error;
  }) : null;
  const resolved = cwd && await registry?.resolveByPath?.(cwd);
  const workspace = matches[0] || (resolved && workspaces.find((item) => item?.id === resolved.id)) || resolved;
  const workspaceId = workspace?.id;
  if (!workspaceId && Array.isArray(listed)) return null;
  const directoryRoot = workspace?.path ?? workspace?.root ?? workspace?.cwd ?? workspace?.directory ?? cwd;
  const root = typeof directoryRoot === 'string' && isAbsolute(directoryRoot) ? directoryRoot : null;
  const key = workspaceId ? `workspace:${workspaceId}` : cwd ? `path:${cwd}` : fallback.key;
  return { key, root, workspaceId };
}

function blenderWorkspaceExists(ctx, workspaceId) {
  if (!workspaceId) return true;
  const registry = hostService(ctx, 'workspaceRegistry');
  if (typeof registry?.get === 'function') return Boolean(registry.get(workspaceId));
  const listed = registry?.list?.();
  return !Array.isArray(listed) || listed.some((item) => item?.id === workspaceId);
}

/**
 * The fake registry a host *without* `ctx.agents` gets (M2a).
 *
 * It can only ever confirm the exact object the host already attached to this execution, and it is
 * one stable instance so the resolver's `membershipRevision` does not churn merely because a fresh
 * adapter object was passed on every call. It is not a second identity source: nothing else may
 * write to it.
 */

const DEGRADED_AGENT_OBJECTS = new Map();

const DEGRADED_AGENT_REGISTRY = {
  get(id) { return DEGRADED_AGENT_OBJECTS.get(String(id)); },
};

/**
 * One stable stand-in object per Session id for the no-registry host.
 *
 * With no Agent registry there is nothing to compare against, so the *domain identity* is the
 * Session id itself. Minting a fresh object per call would look — correctly, to the resolver — like
 * a replaced instance, revoke the previous epoch and refuse every later call; callers legitimately
 * pass copies of `exec.agent` (the acceptance suites spread it to attach a signal), so the copy must
 * not be able to invalidate the domain.
 */

function degradedAgentIdentity(actorId) {
  const id = String(actorId);
  let canonical = DEGRADED_AGENT_OBJECTS.get(id);
  if (canonical === undefined) {
    canonical = Object.freeze({ id, degraded: 'host-has-no-agent-registry' });
    DEGRADED_AGENT_OBJECTS.set(id, canonical);
  }
  return canonical;
}

/**
 * Resolve the calling Agent's trusted Principal.
 *
 * Three host states, three different answers — conflating them is what makes a permission model
 * either useless or unusable:
 *   1. `ctx.agents` present: identity must be *proved*. The exact object must come back from
 *      `agents.get(id)`, and the Team service (when installed) must return a native membership
 *      whose root is still the exact registry object. `tryMembership === undefined` is
 *      TAB_IDENTITY_UNAVAILABLE — never "this must be a standalone session".
 *   2. `ctx.agents` present, `ctx.agentTeams` absent (Team plugin not installed): exact-object
 *      proof plus the host's explicit standalone proof from ruling §2.2. The root is the actor, so
 *      it reaches exactly its own pages.
 *   3. `ctx.agents` absent (the acceptance harness, a non-Team host): there is nothing to compare
 *      against, so the caller degrades to a standalone domain keyed by its own Session id. This is
 *      the *only* allowed degradation and it is deliberately not a wildcard: a missing service
 *      grants "my own domain", never "any page". Note it still cannot be forged — `exec.agent` is
 *      put on the execution by the Host, and no tool argument, header or query can set it.
 */

function resolveToolPrincipal(ctx, exec) {
  const agent = exec && exec.agent;
  if (!agent || typeof agent !== 'object' || typeof agent.id !== 'string' || agent.id.trim() === '') {
    // No subject at all: the documented legacy tool protocol (an old client, or a harness that
    // drives tools without an exec identity). This is *not* "a session we could not verify" — there
    // is no session — so it keeps its own isolated domain (`root:unscoped`, where `legacy:default`
    // already lived) instead of being refused. It can therefore never reach an Agent's page, which
    // is strictly stronger than the old behaviour where the legacy entry shared the workspace.
    return resolvePrincipal(degradedAgentIdentity(UNSCOPED_ROOT), {
      agentRegistry: DEGRADED_AGENT_REGISTRY,
      teamService: undefined,
      standaloneProof: () => true,
    });
  }
  const agents = hostService(ctx, 'agents');
  if (!agents || typeof agents.get !== 'function') {
    return resolvePrincipal(degradedAgentIdentity(agent.id), {
      agentRegistry: DEGRADED_AGENT_REGISTRY,
      teamService: undefined,
      standaloneProof: () => true,
    });
  }
  const agentTeams = hostService(ctx, 'agentTeams');
  const hasTeamService = Boolean(agentTeams)
    && (typeof agentTeams.tryMembership === 'function' || typeof agentTeams.membership === 'function');
  return resolvePrincipal(agent, {
    agentRegistry: agents,
    teamService: hasTeamService ? agentTeams : undefined,
    // Without a Team service the host itself is the proof of "no team": the actor is its own root.
    standaloneProof: hasTeamService ? undefined : () => true,
  });
}

/**
 * Principal for one **diagnostic dispatcher** probe (task-12), or `null` for every other call.
 *
 * `integration/diagnose.js` runs a fixed set of read-only probes against a page it already froze.
 * That page belongs to a *root* (page groups are keyed by workspace × provider × root), so the probe
 * has to act inside that root; the frozen entry records its owner, which is exactly the identity the
 * probe is entitled to use.
 *
 * Why this is not an identity backdoor:
 *   - it exists only when `exec.diagnosticScope.entry` is present, which only the diagnose
 *     dispatcher sets — no tool call, header, argument or RPC can attach it;
 *   - the entry was resolved by the same authenticated GUI scope resolution every other panel route
 *     uses (session header, or a binding that must hit an existing runtime), so the panel could
 *     already read that page through `/state|/frame`;
 *   - the probe set and its arguments come from `DISPATCHER_ALLOWED` + `validateProbeArgs`
 *     (expression `1`, snapshot, screenshot, computedStyle, network list): no navigation, no input,
 *     no arbitrary script, and the response is a structural summary, never page content;
 *   - the principal is `source:'panel'`, is never persisted into any long-lived record and cannot be
 *     handed to another call, so it buys exactly one probe round.
 *
 * It deliberately does NOT consult `ctx.agents`: a panel may diagnose a session whose agent is not
 * currently loaded, and the subject here is the panel acting on its own resolved page — not a turn.
 */

function diagnosticPrincipalFor(exec) {
  const entry = exec?.diagnosticScope?.entry;
  const owner = entry?.ownership?.ownerSessionId || entry?.rootSessionId || null;
  if (!owner) return null;
  return makePrincipal({
    actorSessionId: String(owner),
    rootSessionId: String(entry.rootSessionId || owner),
    role: PRINCIPAL_ROLE.STANDALONE,
    membershipRevision: 1,
    executionEpoch: 1,
    source: PRINCIPAL_SOURCE.PANEL,
    hostEpoch: defaultTabPrincipalResolver().hostEpoch,
  });
}

/** Tools carry the Agent's session header; no exec identity at all is the old protocol. */

/** Tools carry the Agent's session header; no exec identity at all is the old protocol. */
function toolScopeRequest(exec, principal = null) {
  const agent = exec && exec.agent;
  if (!agent || !agent.id) return { mode: 'legacy' };
  const headerCwd = agent.session && agent.session.header && agent.session.header.cwd;
  return {
    mode: 'session',
    sessionId: String(agent.id),
    // The verified identity decides the page domain. A tool call never gets to name its own root:
    // it is whatever `integration/tab-principal.js` proved from the exact agent object.
    ...(principal ? { rootSessionId: principal.rootSessionId, creatorSessionId: principal.actorSessionId } : {}),
    ...(typeof headerCwd === 'string' && headerCwd ? { cwd: headerCwd } : {}),
    ...(exec && exec.signal ? { signal: exec.signal } : {}),
  };
}

/**
 * Resolve a parsed scope request to { key, scope }. A `binding` must hit an existing runtime
 * (404 otherwise) and is owner-only at the HTTP/WS layer; `recent` never falls back to legacy.
 */
/**
 * Resolve a parsed scope request to `{ key, scope, provider, rootSessionId, creatorSessionId }`.
 *
 * The **root** dimension is resolved here and nowhere else (M2a, ruling §7.4):
 *   - a tool call supplies the verified Principal's root (`request.rootSessionId`);
 *   - a bound/recent GUI request inherits the root of the entry it already names (the runtime id is
 *     the only thing it knows, and it was minted inside one group);
 *   - a session-addressed GUI request resolves to *that session's* domain, so a panel bound to a
 *     session still shows exactly the page that session drives — the pre-M5 panel has no verified
 *     actor of its own, and inventing one would be worse than reusing the addressed session id;
 *   - the legacy protocol (no scope headers at all) gets `UNSCOPED_ROOT`, its own domain: an old
 *     client must not silently inherit an Agent's page just because it named the workspace.
 */

async function resolveScopeRequest(ctx, registry, request) {
  if (!request || request.mode === 'legacy') return { ...LEGACY_SCOPE, rootSessionId: UNSCOPED_ROOT };
  if (request.mode === 'unassigned') {
    return { ...UNSCOPED_SCOPE_FACTORY(), rootSessionId: String(request.rootSessionId || UNSCOPED_ROOT) };
  }
  if (request.mode === 'recent') {
    // A tool/GUI request that carries a root only follows that root; a rootless (legacy panel)
    // request keeps the historical global pointer. See RuntimeRegistry#recentEntry.
    const entry = registry.recentEntry(request.rootSessionId);
    const rootSessionId = String(request.rootSessionId || entry?.rootSessionId || UNSCOPED_ROOT);
    return entry
      ? { key: entry.key, scope: entry.scope, provider: entry.provider, rootSessionId: entry.rootSessionId }
      : { ...UNSCOPED_SCOPE_FACTORY(), rootSessionId };
  }
  if (request.mode === 'binding') {
    const entry = registry.findByRuntimeId(request.runtimeId);
    if (!entry) throw new BrowserError('SCOPE_NOT_FOUND', 'scope binding 指向的运行时不存在', { scope: 'binding' });
    // `key` is the entry's own page-group key (root + provider + workspace, or a PageTargetKey);
    // the provider and root travel with it so a bound lookup never has to guess them back.
    return { key: entry.key, scope: entry.scope, provider: entry.provider, rootSessionId: entry.rootSessionId };
  }
  // Bounded: tools pass exec.signal; HTTP/WS requests get a 5s metadata-read budget.
  const resolved = await resolveSessionScope(ctx, request.sessionId, { cwd: request.cwd, signal: request.signal || AbortSignal.timeout(5000) });
  const rootSessionId = String(request.rootSessionId || request.sessionId || UNSCOPED_ROOT);
  return {
    ...resolved,
    rootSessionId,
    creatorSessionId: String(request.creatorSessionId || request.sessionId || rootSessionId),
  };
}

/** A fresh (mutable) copy of the unassigned scope so a root dimension can be attached. */

function emptyMetrics() {
  return {
    ok: true,
    now: Date.now(),
    host: {
      seq: 0, epoch: 0, url: '', captured: 0, cachedOnly: 0, subscribers: 0,
      captureFps: 0, captureIntervalMs: 0, measured: { captureFps: false, captureIntervalMs: false },
      lastFrame: null, ackFailures: 0, push: null, cleanupError: null,
    },
    client: null,
  };
}

/**
 * Per-scope Runtime registry.
 *
 * - `getOrCreate` returns a cold Runtime (no page, no Chromium) so /state and /frames have a
 *   stable runtimeId; only an actual page operation starts the shared BrowserHost.
 * - `reservePageSlot` counts a reservation BEFORE any await that could create a page, so N
 *   concurrent first ensures cannot exceed `maxPages`; eligible idle LRU pages are evicted first.
 * - `recent` is updated only by real interaction / successful operations, never by polling, and
 *   never points at `legacy:default`.
 */

function readJson(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on('data', (chunk) => {
      size += chunk.length;
      if (size > 8388608) {
        reject(new BrowserError('INVALID_ARGUMENT', '请求体过大'));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => {
      const text = Buffer.concat(chunks).toString('utf8');
      if (!text) return resolve({});
      try { resolve(JSON.parse(text)); } catch { reject(new BrowserError('INVALID_ARGUMENT', '请求体不是合法 JSON')); }
    });
    req.on('error', reject);
  });
}

function sendJson(res, status, value) {
  res.writeHead(status, {
    'content-type': 'application/json; charset=utf-8',
    'cache-control': 'no-store',
  });
  res.end(JSON.stringify(value));
}


/* ---------------------------------------------------------------------------------------------
 * Independent HTTP(S) client — `browser_http_request` / `web.t1.http-request`.
 *
 * Deliberately shares nothing with the page runtime: no Chromium, no CDP, no page queue, no
 * owner lease, no cookie jar, no page lastError. Contract: docs/tools.md.
 *
 * `node:http` / `node:https` are default-imported and called as `http.request(...)` so a probe
 * can wrap the module property to count dispatches (zero-dispatch assertions).
 * ------------------------------------------------------------------------------------------- */

export function apply(ctx, options = {}) {
  const log = (text) => {
    try {
      if (ctx.logger && typeof ctx.logger.info === 'function') ctx.logger.info(text);
    } catch { /* logging must never break the runtime */ }
  };
  const origins = new Set();
  const registry = new RuntimeRegistry({
    log,
    ctx,
    // The page registry asks the Host for native services (roster proofs) instead of reading the
    // Cordis context itself.
    services: (name) => hostService(ctx, name),
    origins,
    maxPages: envPositiveInt('DSH_UI_TESTING_MAX_PAGES', MAX_PAGES_DEFAULT),
    idleMs: envPositiveInt('DSH_UI_TESTING_IDLE_MS', IDLE_MS_DEFAULT),
    viewerTtlMs: envPositiveInt('DSH_UI_TESTING_VIEWER_TTL_MS', VIEWER_TTL_MS),
  });
  // Environment registrations, assembled by environment id (plan §Host 负责编排，环境实现负责执行).
  // Each entry declares what the environment is (capabilities, tool descriptions) and builds its
  // implementation lazily; everything below resolves entries instead of importing a platform.
  const webTabsLimits = {
    TAB_WAIT_TIMEOUT_DEFAULT_MS, TAB_WAIT_TIMEOUT_MAX_MS,
    TAB_WAIT_POLL_DEFAULT_MS, TAB_WAIT_POLL_MIN_MS, TAB_WAIT_POLL_MAX_MS,
    TAB_ACQUIRE_TIMEOUT_DEFAULT_MS, TAB_ACQUIRE_TIMEOUT_MAX_MS,
  };
  const environments = createEnvironmentDirectory({ log });
  environments.register(createWebEnvironmentEntry({ log, BrowserError, registry, webTabsLimits }));
  environments.register(createFakeEnvironmentEntry({ log }));
  const blenderEnvironment = createBlenderEnvironmentEntry({
    log, getViewport: () => blenderViewport, getDisclosure: () => disclosure,
    resolveDiagnosticWorkspace: async (request, signal) => {
      if (request?.mode !== 'session') return null;
      const workspace = await resolveBlenderWorkspace(ctx, request, signal);
      return workspace && blenderWorkspaceExists(ctx, workspace.workspaceId) ? workspace : null;
    },
    canStartDiagnostic: () => blenderDisabledMessage() === null,
    getArtifactStore: () => blenderArtifactStore, getSpecStore: () => blenderSpecStore,
    // 采集图与 Web 一致地交付给模型和会话卡片：附件服务在 apply 后段才注入，这里用 getter。
    capture: createBlenderCapture({
      getViewport: () => blenderViewport, getArtifactStore: () => blenderArtifactStore,
      getAttachments: () => attachments,
    }),
    resolveContext: async (exec = {}) => {
      if (!exec.agent?.id) return null;
      if (exec.meta?.tool) crossEnvironment.assertToolAllowed(exec.agent, exec.meta.tool);
      const principal = exec.principal ?? resolveToolPrincipal(ctx, exec);
      const workspace = await resolveBlenderWorkspace(ctx, { mode: 'session', sessionId: principal.actorSessionId }, exec.signal);
      if (!workspace || !blenderWorkspaceExists(ctx, workspace.workspaceId)) return null;
      // Scene/view/control access needs a proven workspace identity, not a disk root.
      // File operations validate workspaceRoot separately and remain fail-closed.
      return { workspaceKey: workspace.key, workspaceRoot: workspace.root, workspaceId: workspace.workspaceId, owner: principal.actorSessionId };
    },
    resolveInstanceWorkspace: async (workspaceKey) => {
      const registry = hostService(ctx, 'workspaceRegistry');
      let workspaceId;
      if (workspaceKey.startsWith('workspace:')) workspaceId = workspaceKey.slice('workspace:'.length);
      else if (workspaceKey.startsWith('session:')) {
        const workspace = await resolveBlenderWorkspace(ctx, { mode: 'session', sessionId: workspaceKey.slice('session:'.length) });
        workspaceId = workspace?.workspaceId;
      } else if (workspaceKey.startsWith('path:')) {
        const directory = workspaceKey.slice('path:'.length);
        if (!isAbsolute(directory)) return null;
        const canonical = await realpath(directory).catch(error => {
          if (error.code === 'ENOENT' || error.code === 'ENOTDIR') return null;
          throw error;
        });
        if (canonical) workspaceId = (await registry?.resolveByPath?.(canonical))?.id;
      }
      return workspaceId && blenderWorkspaceExists(ctx, workspaceId) ? { workspaceId } : null;
    },
  });
  environments.register(blenderEnvironment);
  async function resolveAndroidContext(exec, actor = 'agent') {
    const agent = exec.agent;
    if (!agent?.id) throw new BrowserError('FORBIDDEN', '需要已验证的 Android 会话');
    const principal = resolveToolPrincipal(ctx, exec);
    const assertCurrent = () => {
      const snapshot = crossEnvironment.snapshotForAgent(agent);
      if (snapshot.source?.degraded || androidDriver(snapshot).blocked) {
        const error = new BrowserError('ADAPTER_DISABLED', '请启用 Android 原生应用并选择 Android 视图');
        error.status = 409;
        throw error;
      }
      const live = resolveToolPrincipal(ctx, exec);
      if (live.rootSessionId !== principal.rootSessionId || live.role !== principal.role
        || live.executionEpoch !== principal.executionEpoch) throw new BrowserError('FORBIDDEN', 'Android 会话身份已变化');
      return snapshot;
    };
    const snapshot = assertCurrent();
    const resolution = await resolveSessionScope(ctx, principal.actorSessionId, {
      cwd: hostService(ctx, 'agents') ? undefined : agent.session?.header?.cwd,
      signal: exec.signal ? AbortSignal.any([exec.signal, AbortSignal.timeout(5000)]) : AbortSignal.timeout(5000),
    });
    assertCurrent();
    const assertScope = () => {
      if (!crossEnvironment.isViewEnabled('android') || !crossEnvironment.isProviderEnabled('android', 'android-native')) {
        throw new BrowserError('ADAPTER_DISABLED', 'Android 原生应用已禁用');
      }
    };
    return { workspaceKey: resolution.key, sessionId: principal.rootSessionId, actorSessionId: principal.actorSessionId,
      actor, configRevision: snapshot.revision, signal: exec.signal, assertCurrent, assertScope };
  }
  const androidEnvironment = createAndroidEnvironment({ log, resolveContext: resolveAndroidContext,
    configDirectory: () => crossEnvironment.configDirectory, disclosure: () => disclosure,
    refreshDependencies: () => refreshNativeReadiness(),
    injected: options.android, deliverCapture: async (value) => {
      const { png, ...result } = value;
      if (!png) return result;
      if (!attachments?.saveImage) return { ...result, attachmentStatus: 'unavailable' };
      try {
        const jpeg = result.format === 'jpeg';
        const saved = await attachments.saveImage({ data: png, mediaType: jpeg ? 'image/jpeg' : 'image/png',
          name: `${result.frameId ?? 'android'}.${jpeg ? 'jpg' : 'png'}` });
        return { ...result, attachment: projectAttachment(saved) };
      } catch { return { ...result, attachmentStatus: 'unavailable' }; }
    },
  });
  environments.register(androidEnvironment.entry);
  const blenderPanelControl = blenderEnvironment.tools.find(tool => tool.name === 'blender_control');
  const blenderPanelView = blenderEnvironment.tools.find(tool => tool.name === 'blender_view');
  const blenderPanelProject = blenderEnvironment.tools.find(tool => tool.name === 'blender_project');
  // Cross-environment composition root (M2/M3): authoritative config, adapter registry, tool
  // admission, per-execution adapter dispatch, readiness and Skill discovery. It resolves the
  // environment implementations from `environments`; the Web runtime stays in this bundle.
  const crossEnvironment = createCrossEnvironment({
    ctx, registry, log, BrowserError, asBrowserError, webTabsLimits, environments,
  });
  ctx.effect(() => () => crossEnvironment.dispose(), 'ui-testing: cross-environment');
  /**
   * Per-Agent capability selection (in-memory `WeakMap`, disposed with the plugin).
   *
   * `environmentAdmitted` reuses the same snapshot that gates execution, so a group can never be
   * disclosed where the environment refuses it. `scopeVisible` asks the host registry whether the
   * registration is visible to that Agent, which keeps a `tools.restrict()` whitelist authoritative:
   * activation cannot resurrect a denied definition.
   */
  let visibilityProbe;
  const disclosure = createToolDisclosure({
    snapshotForAgent: (agent) => crossEnvironment.snapshotForAgent(agent),
    environmentAdmitted: (agent, name) => name === DISCOVERY_TOOL || name === ENVIRONMENT_SWITCH_TOOL
      || crossEnvironment.toolAdmitted(agent, name),
    groupAvailability: (id) => id === 'native' ? nativeReadinessSnapshot() : { available: true },
    scopeVisible: (agent, name) => {
      const tools = ctx.tools;
      const lookup = tools?.getRegistration ?? tools?.get;
      if (typeof lookup !== 'function') return true;
      const previous = visibilityProbe;
      try {
        // Ask about the role's restriction before activation, without disclosing the group.
        visibilityProbe = { agent, name };
        return lookup.call(tools, name, agent) !== undefined;
      } catch {
        // A host without scoped lookup cannot prove a restriction; fail open for *visibility* only.
        // Execution stays gated by the host's own restrict/guard enforcement.
        return true;
      } finally {
        visibilityProbe = previous;
      }
    },
    ErrorClass: BrowserError,
  });
  ctx.effect(() => () => disclosure.dispose(), 'ui-testing: tool disclosure');
  /**
   * `environment_switch` — the Agent-side twin of the session debug panel selector.
   *
   * It is deliberately host-local (registered here, not by any environment): it has to answer in
   * the empty `default` view and while an environment is disabled, because those are exactly the
   * states an Agent needs to switch *out of*. `list` reports what this Agent may select; `select`
   * writes the same fact the panel writes, so both surfaces agree.
   */
  const environmentSwitchTool = {
    name: ENVIRONMENT_SWITCH_TOOL,
    description: '查看并切换本会话的目标环境，与调试面板右上角的选择器同步。'
      + 'action=list 返回当前选择、每个环境能否切换以及配置的运行实现；action=select 传入 web、three-d 或 default 等环境 id。'
      + '具体浏览器等运行实现由设置页配置，当前不可用的环境会被拒绝。'
      + '切换仅保存配置，后续工具调用使用新环境；工具在 default 空视图也可用。',
    parameters: {
      type: 'object',
      properties: {
        action: { type: 'string', enum: ['list', 'select'], description: 'list 只读；select 写入本会话的环境选择' },
        environment: { type: 'string', description: '仅 select：目标环境 id（web / three-d / default …）' },
        expectedRevision: { type: 'integer', description: '仅 select：可选，配置 revision 的乐观并发校验' },
      },
      required: ['action'],
      additionalProperties: false,
    },
    output: { schema: { type: 'object' }, render: (args, value) => text(value) },
    execute(args, agent) {
      const action = String((args && args.action) || 'list');
      if (action === 'list') return crossEnvironment.environmentChoices(agent);
      if (action === 'select') {
        return crossEnvironment.selectEnvironmentForAgent(agent, {
          environment: args && args.environment,
          expectedRevision: args && args.expectedRevision,
        });
      }
      throw new BrowserError('INVALID_ARGUMENT', 'action 必须是 list 或 select', { field: 'action' });
    },
  };
  // Independent HTTP client: shares only the collected host origins, never a page runtime.
  const httpClient = new HttpClient({ origins: () => [...origins] });
  // Web dispatch pipeline: page resolution, queue, lease, dispatch-time re-check and handler
  // execution. The Host keeps admission, the authorization verdict and the evidence envelope.
  const webInvoker = createWebInvoker({
    log, registry, httpClient, tabLimits: { acquireTimeoutMs: TAB_ACQUIRE_TIMEOUT_DEFAULT_MS },
  });
  // Panel page routes: the Web environment answers them; the Host keeps authentication, the
  // control plane and the error→status mapping.
  const webRoutes = createWebRoutes({ log, registry, BrowserError, asBrowserError });
  const blenderViewport = createBlenderViewport({ configDirectory: crossEnvironment.configDirectory });
  const blenderStorageRoot = join(crossEnvironment.configDirectory, 'blender', 'spec');
  const authorizeBlenderStore = async request => {
    // Only tool-created closures carry the proven Host caller and current grant checks.
    if (typeof request.authorizeStore !== 'function' || await request.authorizeStore(request) !== true) return false;
    const directory = await safeDirectory(crossEnvironment.configDirectory, 'blender', 'spec');
    await chmod(directory, 0o700);
    return true;
  };
  const blenderArtifactStore = new ArtifactStore({ rootDir: join(blenderStorageRoot, 'artifacts'), authorize: authorizeBlenderStore });
  const blenderSpecStore = new SpecStore({ rootDir: blenderStorageRoot, artifactStore: blenderArtifactStore, authorize: authorizeBlenderStore });
  const blenderDisabledMessage = () => {
    if (!crossEnvironment.isViewEnabled('three-d')) return '请先在设置中启用 3D 视图。';
    if (!crossEnvironment.isProviderEnabled('three-d', 'blender')) return '请先在设置中启用 Blender 运行环境。';
    return null;
  };
  const releaseBlender = (workspaceKey) => blenderViewport.release(workspaceKey).catch((error) => {
    log('ui-testing: Blender instance cleanup failed: ' + String(error));
  });
  ctx.effect(() => () => blenderViewport.dispose(), 'ui-testing: Blender viewport');
  ctx.effect(() => crossEnvironment.onConfigChange(() => {
    if (blenderDisabledMessage()) void releaseBlender();
  }), 'ui-testing: Blender settings cleanup');
  if (typeof ctx.on === 'function') ctx.on('domain/changed', (change) => {
    if (change?.domain === 'workspace' && change.table === 'workspaces' && change.operation === 'deleted'
        && typeof change.key === 'string' && change.key) {
      void releaseBlender(`workspace:${change.key}`);
    }
  });

  function rejectBlenderRequest(res, workspace) {
    const disabled = blenderDisabledMessage();
    if (disabled) {
      sendJson(res, 409, { ok: false, code: 'ADAPTER_DISABLED', error: disabled });
      return true;
    }
    if (workspace === null || !blenderWorkspaceExists(ctx, workspace?.workspaceId)) {
      sendJson(res, 404, { ok: false, code: 'SCOPE_NOT_FOUND', error: '当前会话没有可用的 DSH 工作区。' });
      return true;
    }
    return false;
  }
  ctx.effect(() => () => { httpClient.dispose(); }, 'ui-testing: http client');
  /**
   * P0 capture staging root: one per plugin instance, created on first non-persistent capture and
   * removed when the plugin is disposed. Screenshots default to this directory so a plain
   * `browser_screenshot` never writes into the user's workspace. A crash can leave the directory
   * behind (documented limitation); normal dispose removes it best-effort.
   */
  const captureStaging = { root: undefined };
  const ensureCaptureStagingRoot = () => {
    if (!captureStaging.root) captureStaging.root = mkdtempSync(join(tmpdir(), 'dsh-ui-testing-capture-'));
    return captureStaging.root;
  };
  ctx.effect(() => () => {
    const root = captureStaging.root;
    captureStaging.root = undefined;
    if (!root) return;
    try {
      rmSync(root, { recursive: true, force: true, maxRetries: PROFILE_RM_RETRIES, retryDelay: PROFILE_RM_RETRY_DELAY_MS });
    } catch { /* best effort */ }
  }, 'ui-testing: capture staging root');
  let attachments;
  ctx.inject(['attachments'], (sub) => {
    attachments = sub.attachments;
    try { webToolSurface?.setAttachments(sub.attachments); } catch { /* surface not built yet */ }
    sub.effect(() => () => { attachments = undefined; }, 'ui-testing: attachments');
  });
  if (typeof ctx.on === 'function') ctx.on('agent/disposed', ({ agent }) => registry.releaseSession(String(agent.id)));

  // Plugin unload waits for every page/WS/HTTP resource: the effect cleanup returns a promise.
  ctx.effect(() => () => registry.dispose(), 'ui-testing: browser runtimes');

  const connectionService = () => {
    try { return typeof ctx.get === 'function' ? ctx.get('connection') : undefined; } catch { return undefined; }
  };
  /**
   * What a Peer the host already admitted implies for this plugin's own gate.
   *
   * DSH 0.3.0 moved admission into the WebServer: it checks Host/Origin and the credential before
   * dispatch and hands the route handler the admitted `PeerScope` (third HTTP argument, fourth
   * upgrade argument). `connection.requestRejection` is gone in that release, and
   * `connection.browserPeer` stopped being the GUI page's network identity — it is now the trusted
   * in-process Peer — so the old `peer.id === browserPeer.id` comparison could never match a real
   * panel request.
   *
   * `null` means "this host handed us no Peer" (the 0.2.x contract): the caller then keeps using the
   * legacy gate, so one plugin build serves both hosts.
   */
  const peerRejection = (peer) => {
    if (!peer || typeof peer !== 'object') return null;
    // `principal` is the only authenticating fact a Peer carries, and `owner` is the human's own
    // GUI; anything else is a different authenticated caller and gets the same answer as before.
    return peer.principal && peer.principal.kind === 'owner' ? 0 : 403;
  };
  /** Historical raw-UI gate (0.2.x hosts and unscoped legacy protocol only): fail closed on any doubt. */
  const legacyRequestRejection = (req) => {
    const connection = connectionService();
    if (!connection || typeof connection.requestRejection !== 'function') return 401;
    let rejection;
    try { rejection = connection.requestRejection(req); } catch { return 401; }
    if (rejection === undefined || rejection === null || rejection === false) return 0;
    return rejection === 403 ? 403 : 401;
  };
  /**
   * Per-request admission with the historical `requestRejection(req)` shape, so the Web routes, the
   * control plane and the diagnose module keep their seam while the answer now comes from the Peer
   * whenever the host supplied one.
   */
  const admissionFor = (peer) => (req) => {
    const byPeer = peerRejection(peer);
    return byPeer === null ? legacyRequestRejection(req) : byPeer;
  };
  const uiRejection = legacyRequestRejection;

  /**
   * Strict owner-only gate for every scoped request (HTTP and WS).
   *
   * Workspace page isolation is NOT a security boundary (cookies/profile are shared), but the raw
   * UI projection (unredacted address, reload/history, frame stream) is owner-only: the request
   * must be admitted *and* its peer must be the browser's own peer. Missing connection service,
   * missing `admit`, a thrown admission or an unresolvable peer fails closed (401/503); a
   * different peer is 403. Legacy unscoped requests keep the old requestRejection-only gate.
   *
   * Hosts that admit the request themselves (0.3.0+) hand the handler a `PeerScope`; that answer wins
   * and the connection-service path above is only the 0.2.x fallback.
   */
  const scopeAuthorization = (req, peer) => {
    // 0.3.0+: the WebServer already admitted this request and told us who it speaks for. There is
    // nothing left to compare — a non-owner Peer is refused, an owner Peer is the human's own GUI.
    const byPeer = peerRejection(peer);
    if (byPeer !== null) return byPeer;
    const connection = connectionService();
    if (!connection || typeof connection.requestRejection !== 'function') return 401;
    let rejection;
    try { rejection = connection.requestRejection(req); } catch { return 401; }
    if (rejection !== undefined && rejection !== null && rejection !== false) return rejection === 403 ? 403 : 401;
    if (typeof connection.admit !== 'function') return 503;
    let admitted;
    try { admitted = connection.admit(req); } catch { return 401; }
    if (!admitted || typeof admitted !== 'object') return 401;
    // DSH `admit()` returns `{ peer }` or `{ rejection: 401|403 }`.
    if ('rejection' in admitted) return admitted.rejection === 403 ? 403 : 401;
    const peerId = admitted.peer && admitted.peer.id;
    let browserPeer;
    try { browserPeer = connection.browserPeer; } catch { browserPeer = undefined; }
    const ownerId = browserPeer && browserPeer.id;
    if (!peerId || !ownerId) return 503;
    return peerId === ownerId ? 0 : 403;
  };
  const scopeAuthError = (res, status) => {
    const code = status === 403 ? 'SCOPE_FORBIDDEN' : status === 503 ? 'SCOPE_UNAVAILABLE' : 'UNSUPPORTED';
    const error = new BrowserError(code, status === 403 ? '该调试视图不属于当前浏览器会话' : '需要已认证且已绑定的 GUI 会话');
    sendJson(res, status, { ok: false, ...error.payload(), error: error.message });
  };
  const rejectUi = (res, status) => {
    // Authentication failures are answered inline: they are not page errors and must not be
    // written into any runtime's lastError / activity.
    const error = new BrowserError('UNSUPPORTED', '需要已认证的 GUI 会话才能访问该运行时接口');
    sendJson(res, status === 403 ? 403 : 401, { ok: false, ...error.payload(), error: error.message });
  };

  // Frame push (same-origin WebSocket upgrade) is the Web environment's transport wiring; a
  // failure to mount it leaves the `/frame` polling fallback working.
  const webFramePush = createWebFramePush({
    log,
    registry,
    BrowserError,
    authenticate: (req, peer) => scopeAuthorization(req, peer),
    parseScope: parseScopeQuery,
    statusFor: scopeHttpStatus,
    resolveScopeRequest: (scopeRequest) => resolveScopeRequest(ctx, registry, scopeRequest),
    scopeTabPrimary: SCOPE_TAB_PRIMARY,
  });
  ctx.effect(() => webFramePush.mount(ctx), 'ui-testing: frame push');

  // Environment-aware Skill discovery (M3). The provider exposes the common rules plus only the
  // current environment's extension; `get()` re-checks visibility because an explicit skill load
  // does not pass through `list()`. The legacy single-skill registration is the fallback.
  ctx.inject(['skills'], (sub) => {
    try {
      crossEnvironment.registerSkills(sub);
    } catch (error) {
      log('ui-testing skill 未注册：' + String((error && error.message) || error));
    }
  });

  /**
   * HTTP surface. Every existing path/field is unchanged; the scope headers select which
   * workspace runtime the request operates on:
   *   no scope headers            -> legacy:default (old client / old regression only)
   *   scopeVersion=1 + sessionId  -> that session's workspace (server-side cwd lookup only)
   *   scopeVersion=1 + scope      -> recent | unassigned
   *   scopeVersion=1 + binding    -> the existing runtime named by its runtimeId (owner-only)
   * Scoped requests are authenticated (strict owner-only) BEFORE any scope resolution, registry
   * creation or host-origin recording, so a rejected request has zero side effects.
   */
  // Test-only tool invocation (P0-E GUI acceptance). Disabled unless BOTH env vars are set;
  // it never appears in toolDefinitions/capabilities and never changes the public tool surface.
  const TEST_HOOKS_ENABLED = process.env.DSH_UI_TESTING_TEST_HOOKS === '1'
    && Boolean(process.env.DSH_UI_TESTING_TEST_TOKEN);
  const TEST_HOOK_TOKEN = TEST_HOOKS_ENABLED ? String(process.env.DSH_UI_TESTING_TEST_TOKEN) : '';
  const testToolDefs = new Map();
  const testTokenEqual = (provided) => {
    if (typeof provided !== 'string' || !provided || !TEST_HOOK_TOKEN) return false;
    const a = Buffer.from(provided, 'utf8');
    const b = Buffer.from(TEST_HOOK_TOKEN, 'utf8');
    return a.length === b.length && timingSafeEqual(a, b);
  };
  const testLoopback = (req) => {
    const address = String(req.socket?.remoteAddress || '');
    return address === '127.0.0.1' || address === '::1' || address === '::ffff:127.0.0.1';
  };

  /**
   * Provider diagnostics (Host slice): `POST /plugins/ui-testing/diagnose` streams NDJSON and runs
   * five real checks. It reuses the registered tool handlers (never `/test/invoke`) through a
   * restricted dispatcher; `toolDefinitions` is read lazily because it is declared later.
   */
  const diagnose = createDiagnose({
    log,
    crossEnvironment,
    registry,
    // The probe list is the environment's own declaration; this module stays generic.
    environments,
    readJson,
    sendJson,
    nowMonoMs,
    resolveProviderExecutable,
    randomUUID,
    webProviderSupport: (providerId) => {
      try { return webProviderSupport(providerId); } catch { return undefined; }
    },
    toolDefinitions: {
      get(name) { return toolDefinitions.get(name); },
      keys() { return [...toolDefinitions.keys()]; },
      has(name) { return toolDefinitions.has(name); },
    },
  });

  const handle = async (req, res, peer) => {
    // The host decides admission before dispatch when it can (0.3.0+ passes the admitted Peer in);
    // the bound gate keeps the historical `requestRejection(req)` seam for every callee below.
    const requestRejection = admissionFor(peer);
    // No eager Web-module resolution here (A14 / plan §2): config, readiness and the diagnostics
    // control plane must answer on a host that never loads the Web dependency chain. The page
    // routes resolve it themselves on first use, and so does every tool dispatch.
    let action = '/';
    let selected;
    try {
      const url = new URL(req.url || '/', 'http://localhost');
      action = url.pathname.slice(ROUTE_PREFIX.length) || '/';
      if (req.method === 'POST' && action === '/test/invoke' && TEST_HOOKS_ENABLED) {
        if (!testLoopback(req) || !testTokenEqual(headerValue(req.headers, 'x-ui-testing-test-token'))) {
          sendJson(res, 404, { ok: false, code: 'NOT_FOUND' });
          return;
        }
        const body = await readJson(req);
        const keys = body && typeof body === 'object' ? Object.keys(body) : [];
        const allowed = ['tool', 'args', 'agent'];
        const agent = body && body.agent;
        const valid = keys.every((key) => allowed.includes(key))
          && typeof body?.tool === 'string' && body.tool.length > 0
          && agent && typeof agent.id === 'string' && agent.id.length > 0
          && agent.session && agent.session.header && typeof agent.session.header.cwd === 'string'
          && (body.args === undefined || (body.args && typeof body.args === 'object' && !Array.isArray(body.args)));
        if (!valid) throw new BrowserError('INVALID_ARGUMENT', 'test/invoke body 必须只含 {tool,args,agent:{id,session:{header:{cwd}}}}');
        const definition = testToolDefs.get(body.tool);
        if (!definition) {
          sendJson(res, 404, { ok: false, code: 'TOOL_NOT_FOUND' });
          return;
        }
        let execAgent = agent;
        const cwdHint = String(agent.session.header.cwd || '');
        if (cwdHint.startsWith('workspace:')) {
          const workspaceId = cwdHint.slice('workspace:'.length);
          const registryService = hostService(ctx, 'workspaceRegistry');
          const list = registryService && typeof registryService.list === 'function' ? registryService.list() : [];
          const workspace = Array.isArray(list) ? list.find((item) => item && item.id === workspaceId) : undefined;
          const root = workspace && (workspace.path || workspace.root || workspace.cwd || workspace.directory);
          if (!root) throw new BrowserError('SCOPE_NOT_FOUND', 'test workspace 不存在或没有路径', { workspaceId });
          execAgent = { ...agent, session: { ...agent.session, header: { ...agent.session.header, cwd: String(root) } } };
        }
        const value = await definition.execute(body.args || {}, { agent: execAgent, signal: AbortSignal.timeout(30000) });
        sendJson(res, 200, { ok: true, value });
        return;
      }
      // Scope-header presence decides "scoped" BEFORE parsing: authentication must happen before
      // any scope resolution, registry creation, origin recording or parse-error path.
      const scopeHeaders = req.headers || {};
      const scoped = [SCOPE_HEADER_VERSION, SCOPE_HEADER_SESSION, SCOPE_HEADER_SCOPE, SCOPE_HEADER_BINDING]
        .some((name) => {
          const value = headerValue(scopeHeaders, name);
          return value !== undefined && value !== '';
        });
      const buildRequest = req.method === 'GET' && action === '/client-build';
      if (scoped || buildRequest) {
        const status = scopeAuthorization(req, peer);
        if (status) { scopeAuthError(res, status); return; }
      }
      if (buildRequest) {
        // Re-read the small, atomically replaced stamp even when the Host stays running.
        const stamp = await readFile(new URL('./dist/client-build.json', import.meta.url), 'utf8')
          .then(text => JSON.parse(text)?.buildId).catch(() => null);
        sendJson(res, 200, { ok: true, clientBuild: typeof stamp === 'string' && /^[a-f0-9]{12}$/.test(stamp) ? stamp : null });
        return;
      }
      if (ANDROID_ROUTES.has(action)) {
        if (!scoped) { scopeAuthError(res, 401); return; }
        const scope = parseHttpScope(req);
        if (scope.mode !== 'session') { scopeAuthError(res, 403); return; }
        const agents = hostService(ctx, 'agents');
        const agent = typeof agents?.get === 'function' ? agents.get(scope.sessionId) : { id: scope.sessionId };
        if (!agent) { scopeAuthError(res, 403); return; }
        await handleAndroidRoute(req, res, { action, url, readJson, sendJson, runtime: androidEnvironment,
          resolveContext: async signal => {
            const context = await resolveAndroidContext({ agent, signal }, 'human');
            crossEnvironment.prepareEnvironment(crossEnvironment.snapshotForAgent(agent));
            return context;
          },
        });
        return;
      }
      const blenderProjects = action === '/blender/projects' && req.method === 'GET';
      const blenderProjectPreview = action === '/blender/project-preview' && req.method === 'GET';
      const blenderProjectDirectory = action === '/blender/project-directory' && req.method === 'POST';
      const blenderReferences = action === '/blender/references' && ['GET', 'POST'].includes(req.method);
      const blenderReferenceImage = ['GET', 'DELETE'].includes(req.method) && /^\/blender\/references\/([1-9][0-9]{0,15})$/u.exec(action);
      const blenderFrame = action === '/blender/frame' && req.method === 'POST';
      const blenderControl = action === '/blender/control' && req.method === 'POST';
      if (blenderProjects || blenderProjectPreview || blenderProjectDirectory || blenderReferences || blenderReferenceImage || blenderFrame || blenderControl) {
        if (!scoped) { scopeAuthError(res, 401); return; }
        const viewportScope = parseHttpScope(req);
        if ((blenderControl || blenderFrame || blenderProjectDirectory) && viewportScope.mode !== 'session') { scopeAuthError(res, 403); return; }
        if (rejectBlenderRequest(res)) return;
        const controller = new AbortController();
        const onClose = () => controller.abort();
        res.once('close', onClose);
        try {
          const frameRequest = blenderFrame ? parseViewportRequest(await readJson(req)) : null;
          const workspaceSignal = AbortSignal.any([controller.signal, AbortSignal.timeout(5000)]);
          const workspace = await resolveBlenderWorkspace(ctx, viewportScope, workspaceSignal);
          if ((blenderControl || blenderFrame || blenderProjectDirectory) && !workspace) { scopeAuthError(res, 403); return; }
          if (res.destroyed || rejectBlenderRequest(res, workspace)) return;
          let panelExec;
          if (blenderControl || blenderFrame || blenderProjectDirectory) {
            const agents = hostService(ctx, 'agents');
            // A real Host registry must return its exact native Agent object. Only a Host
            // without that service uses the existing standalone/degraded identity path.
            const agent = typeof agents?.get === 'function' ? agents.get(viewportScope.sessionId)
              : { id: viewportScope.sessionId };
            if (!agent) { scopeAuthError(res, 403); return; }
            panelExec = { agent, signal: controller.signal };
            const principal = resolveToolPrincipal(ctx, panelExec);
            const callerWorkspace = await resolveBlenderWorkspace(ctx, { mode: 'session', sessionId: principal.actorSessionId }, workspaceSignal);
            if (!callerWorkspace || callerWorkspace.key !== workspace.key) { scopeAuthError(res, 403); return; }
          }
          const readPanelControl = async () => {
            const state = await blenderPanelControl.execute({ action: 'status', resource: 'scene' }, panelExec);
            const projects = await blenderPanelProject.execute({ action: 'list' }, panelExec);
            const live = projects.data?.projects?.[0]?.live;
            if (!live) throw referenceError('CAPABILITY_UNAVAILABLE', '当前工作区没有可读回的 Blender 实例。', 501);
            const view = await blenderPanelView.execute({ action: 'get', live }, panelExec);
            const controlState = view.data?.controlState ?? view.data?.humanControlState ?? view.data?.view?.humanControlState;
            const checkpoints = state.data?.checkpoints;
            if (!['idle', 'interacting', 'paused'].includes(controlState) || !Array.isArray(checkpoints)) {
              throw referenceError('CAPABILITY_UNAVAILABLE', 'Blender 未返回真实控制状态或检查点清单。', 501);
            }
            return { controlState, checkpointCount: checkpoints.length };
          };
          if (blenderControl) {
            const body = await readJson(req);
            if (!body || typeof body !== 'object' || Array.isArray(body)
                || Object.keys(body).some(key => !['action', 'checkpointId'].includes(key))
                || !['pause', 'resume', 'rollback'].includes(body.action)
                || (body.checkpointId !== undefined && (body.action !== 'rollback' || typeof body.checkpointId !== 'string'
                  || !body.checkpointId || body.checkpointId.length > 128))) {
              throw referenceError('INVALID_ARGUMENT', '控制请求必须为 {action: pause|resume|rollback, checkpointId?}。', 400);
            }
            const connection = blenderViewport.status(workspace.key).connection;
            if (connection?.connected && !connection.hello) await readPanelControl();
            const applied = await blenderPanelControl.execute(body, panelExec);
            const state = await readPanelControl();
            if (!res.destroyed && !rejectBlenderRequest(res, workspace)) sendJson(res, 200, { ok: true, ...state, applied: applied.data });
            return;
          }
          if (blenderReferences || blenderReferenceImage) {
            if (blenderReferences && req.method === 'GET') {
              sendJson(res, 200, { ok: true, ...blenderViewport.listReferences(workspace.key) });
              return;
            }
            const generation = headerValue(req.headers, 'x-dsh-blender-generation');
            if (typeof generation !== 'string' || !/^[a-f0-9]{32}$/u.test(generation)) {
              throw referenceError('INVALID_ARGUMENT', '参考图请求缺少 Blender 实例代次。', 400);
            }
            if (blenderReferenceImage) {
              const id = Number(blenderReferenceImage[1]);
              if (!Number.isSafeInteger(id)) throw referenceError('INVALID_ARGUMENT', '参考图编号无效。', 400);
              if (req.method === 'DELETE') {
                sendJson(res, 200, { ok: true, ...blenderViewport.removeReference(workspace.key, generation, id) });
                return;
              }
              const image = blenderViewport.getReference(workspace.key, generation, id);
              if (!image) throw referenceError('BLENDER_REFERENCE_NOT_FOUND', '找不到这张参考图。', 404);
              res.writeHead(200, { 'Content-Type': image.contentType, 'Content-Length': image.bytes.length,
                'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' });
              res.end(image.bytes);
              return;
            }
            const reference = await readBlenderReference(req, AbortSignal.any([controller.signal, AbortSignal.timeout(60_000)]));
            if (res.destroyed || rejectBlenderRequest(res, workspace)) return;
            const item = blenderViewport.addReference(workspace.key, generation, reference);
            sendJson(res, 201, { ok: true, generation, item });
            return;
          }
          if (blenderProjectDirectory) {
            if (viewportScope.mode !== 'session' || !workspace) { scopeAuthError(res, 403); return; }
            const input = await readJson(req);
            if (!input || typeof input !== 'object' || Array.isArray(input)
                || Object.keys(input).some(key => !['parent', 'name'].includes(key))) {
              throw referenceError('INVALID_ARGUMENT', '文件夹请求必须为 {parent, name}。', 400);
            }
            const path = await createBlenderProjectDirectory(workspace.root, input.parent, input.name);
            if (!res.destroyed && !rejectBlenderRequest(res, workspace)) sendJson(res, 201, { ok: true, path });
            return;
          }
          if (blenderProjectPreview) {
            const projectName = url.searchParams.get('project');
            if (!projectName) throw referenceError('INVALID_ARGUMENT', '预览请求缺少工程名。', 400);
            const image = await readBlenderProjectPreview(workspace.root, projectName);
            if (res.destroyed || rejectBlenderRequest(res, workspace)) return;
            if (!image) { sendJson(res, 404, { ok: false, code: 'BLENDER_PREVIEW_NOT_FOUND', error: '该工程暂无预览图。' }); return; }
            res.writeHead(200, { 'Content-Type': 'image/png', 'Content-Length': image.length,
              'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' });
            res.end(image);
            return;
          }
          if (blenderProjects) {
            const query = url.searchParams.get('q') ?? '';
            const directory = url.searchParams.get('directory') ?? (query.trim() ? '' : undefined);
            const value = await listBlenderProjects(workspace.root,
              directory === undefined ? workspaceSignal : controller.signal, directory, query);
            if (!res.destroyed && !rejectBlenderRequest(res, workspace)) sendJson(res, 200, { ok: true, ...value });
            return;
          }
          let projectPath;
          if (frameRequest.project) {
            projectPath = await resolveBlenderProject(workspace.root, frameRequest.project);
            if (res.destroyed || rejectBlenderRequest(res, workspace)) return;
            if (!projectPath) {
              sendJson(res, 404, { ok: false, code: 'BLENDER_PROJECT_INVALID', error: '当前工作区找不到这个 .blend 工程。' });
              return;
            }
          }
          const result = await blenderViewport.frame(frameRequest, controller.signal, workspace.key, projectPath, workspace.root);
          if (res.destroyed) return;
          const { headers, body } = encodeViewportResponse(result);
          try {
            const state = await readPanelControl();
            headers['X-DSH-Blender-Control-State'] = state.controlState;
            headers['X-DSH-Blender-Checkpoint-Count'] = String(state.checkpointCount);
          } catch (error) {
            if (error.details?.runtimeCode !== 'BLENDER_VERSION_UNSUPPORTED' || error.details.viewportOnly !== true) throw error;
            headers['X-DSH-Blender-Control-State'] = 'unavailable';
          }
          if (res.destroyed || rejectBlenderRequest(res, workspace)) return;
          res.writeHead(200, headers);
          res.end(body);
        } catch (error) {
          if (res.destroyed) return;
          const status = error.status || (['CONTROL_PAUSED', 'BUSY', 'BLENDER_BUSY', 'GENERATION_MISMATCH', 'TARGET_NOT_BOUND',
            'CHECKPOINT_UNAVAILABLE', 'UNDO_CONTEXT_UNAVAILABLE', 'REVISION_CONFLICT'].includes(error.code) ? 409
            : error.code === 'CAPABILITY_UNAVAILABLE' ? 501 : null);
          if (!status) throw error;
          sendJson(res, status, { ok: false, code: error.code, error: error.message });
        } finally {
          res.off('close', onClose);
        }
        return;
      }
      // Host-side provider diagnostics. Handled before the page-route dispatch so it never creates
      // a Runtime or starts Chromium just by being routed (observe must stay cheap).
      if (await diagnose.handleHttp(req, res, {
        action,
        url,
        scopeRequest: parseHttpScope(req),
        scoped,
        requestRejection,
        rejectUi,
        readJson,
        sendJson,
        // Bound resolver: this seam calls `resolveScopeRequest(request)`. Passing the 3-argument
        // module function unbound left `request` undefined, so every diagnose run silently froze
        // the LEGACY scope instead of the panel's own session/binding.
        resolveScopeRequest: (request) => resolveScopeRequest(ctx, registry, request),
      })) return;
      const scopeRequest = parseHttpScope(req);
      if (req.headers?.host) {
        try { origins.add(new URL('http://' + req.headers.host).origin); } catch { /* invalid host */ }
      }
      // Cross-environment control plane: /config, /config/select, /readiness. Consumed before the
      // page-route dispatch so these endpoints never create a Runtime or start Chromium.
      if (await crossEnvironment.handleHttp(req, res, {
        action,
        url,
        scopeRequest,
        scoped,
        requestRejection,
        rejectUi,
        readJson,
        sendJson,
        resolveScopeRequest: (request) => resolveScopeRequest(ctx, registry, request),
      })) return;
      // Page semantics live in the Web environment (`targets/web/routes.js`): frames, state,
      // metrics, element picking, select/annotation writes, input, screenshots, tabs and close.
      // The Host keeps authentication, the control plane above, the projection policy and the
      // error→status mapping.
      const pageState = { selected: null };
      try {
        if (await webRoutes.handleHttp({
          req,
          res,
          url,
          action,
          scopeRequest,
          scoped,
          state: pageState,
          resolveScopeRequest: (request) => resolveScopeRequest(ctx, registry, request),
          assertGuiAllowed: (request) => crossEnvironment.assertGuiAllowed(request),
          requestRejection,
          rejectUi,
          readJson,
          sendJson,
          scopeHttpStatus,
          SCOPE_TAB_PRIMARY,
          SCOPE_HEADER_FOREGROUND,
        })) return;
      } finally {
        // Keep the Host's error projection pointed at the page this request actually touched,
        // including the throwing case.
        selected = pageState.selected;
      }

      const error = new BrowserError('UNSUPPORTED', '未知指令 ' + action);
      sendJson(res, 404, { ok: false, ...error.payload(), error: error.message });
    } catch (error) {
      const classified = asBrowserError(error);
      if (selected && !NON_PAGE_ERROR_CODES.has(classified.code)) {
        // The page-projection write belongs to the Web environment; the Host only decides that
        // this failure counts as a page error.
        webRoutes.noteHttpError(selected, classified.message);
      }
      sendJson(res, scopeHttpStatus(classified.code), { ok: false, ...classified.payload(), error: classified.message });
    }
  };

  ctx.effect(() => ctx.webServer.register({ kind: 'prefix', path: ROUTE_PREFIX, handler: handle }), 'ui-testing: http routes');

  /**
   * Describe the *live* target this tool call is running against, when it has one.
   *
   * Readiness must answer "is the target this session is actually driving bound?", not a static
   * projection: a running page with a runtimeId is a bound target with a connected transport
   * (plan §6.2 six axes, A13). Diagnostics never start a target, so an idle runtime reports null
   * and the axes stay `not-probed`/`unbound` truthfully.
   */

  const text = (value) => [{ type: 'text', text: typeof value === 'string' ? value : JSON.stringify(value) }];
  /**
   * P0 data access for tools (A01): one entry through the environment's P0 provider.
   *
   * The provider owns target binding, generation and the evidence envelope; the tool keeps its
   * public result shape. `raw: true` (default) keeps platform-shaped payloads untouched.
   */
  const p0 = async (exec, family, method, args = {}, extra = {}) => {
    const result = await crossEnvironment.p0Call({
      family,
      method,
      args,
      exec,
      runtime: exec?.runtime ?? null,
      entry: extra.entry ?? null,
      meta: exec?.meta ?? null,
      selection: extra.selection ?? null,
      resolvedScope: extra.resolvedScope ?? null,
      raw: extra.raw !== false,
    });
    return extra.withEvidence === true ? result : result.value;
  };
  /** Tool name → environment that owns its definition (Web surface or an entry's own tools). */
  const toolOwnerEnvironment = new Map();
  const register = (definition, ownerEnvironment = 'web') => {
    const execute = definition.execute;
    toolOwnerEnvironment.set(definition.name, ownerEnvironment);
    if (!definition.timeoutMs) definition.timeoutMs = 30000;
    definition.execute = async (args, exec = {}) => {
      // Execution guard: conditional registration alone is not enough (old calls, /test/invoke,
      // programmatic dispatch). The same snapshot gates the actual dispatch.
      crossEnvironment.assertToolAllowed(exec.agent, definition.name);
      // A14: the Web-only module chain is resolved here, once, before any page/state work — and
      // only when this call actually needs it. Neutral diagnostics must still answer on a host
      // whose Web environment is disabled, so for them the load is optional and failure-tolerant.
      if (definition.name === DISCOVERY_TOOL) {
        // Discovery/selection is host-local state: no page, no CDP, no Web module chain, no
        // principal binding. It must answer even on a host whose Web environment is disabled.
        return disclosure.execute(args, exec.agent);
      }
      if (definition.name === ENVIRONMENT_SWITCH_TOOL) {
        // Switching the target environment is config-only: no page, no CDP, no Web module chain
        // and no principal binding. It must work from the empty `default` view and from a host
        // whose Web environment is disabled, otherwise an Agent could never leave either.
        // Call the captured original: `environmentSwitchTool.execute` is this same (already
        // wrapped) function, so referencing it here would recurse forever.
        return execute(args, exec.agent);
      }
      // Environment-owned tools bypass the Web module chain, principals and page dispatch.
      // Their entry owns workspace identity, leases, transport and the SSOT result envelope.
      if (toolOwnerEnvironment.get(definition.name) !== 'web') {
        const snapshot = crossEnvironment.snapshotForAgent(exec.agent);
        crossEnvironment.prepareEnvironment(snapshot);
        const meta = { actionId: randomUUID(), sessionId: String(exec.agent?.id || 'anonymous'),
          startedAt: Date.now(), tool: definition.name, configRevision: snapshot.revision,
          environment: snapshot.environment, adapterId: snapshot.adapterId };
        const value = await crossEnvironment.invokeTool({
          name: definition.name, args, exec, meta,
          thunk: () => execute(args, { ...exec, meta, sessionId: meta.sessionId }),
          executionClass: crossEnvironment.executionClassFor(definition.name, args),
          resolvedScope: null, runtime: null, entry: null, selection: null,
        });
        const ownsEnvelope = value && Array.isArray(value.evidenceIds) && typeof value.effectState === 'string';
        // Some environment-owned tools (Android request-capture and memory sessions)
        // return their own `sessionId` contract field. The host call metadata must
        // never overwrite it with the Agent session id.
        const result = value && Object.prototype.hasOwnProperty.call(value, 'sessionId')
          ? { ...meta, ...value, agentSessionId: meta.sessionId, finishedAt: Date.now(), target: value?.target ?? '' }
          : { ...value, ...meta, finishedAt: Date.now(), target: value?.target ?? '' };
        return losslessJson(ownsEnvelope ? value : result, definition.name, []);
      }
      if (definition.name !== 'browser_fake_probe') {
        if (DISCLOSURE_DIAGNOSTIC_TOOLS.includes(definition.name)) {
          // Neutral diagnostics must still answer on a host whose Web environment is disabled, so
          // the load stays optional for them. It is NOT silently ignored, though: the failure is
          // remembered (webHostModuleFacts) and reported inside the diagnostic value, because a
          // swallowed load error is exactly how a broken package looked like "Web not enabled".
          try { await ensureWebHostModules(); } catch { /* reported below, never fatal here */ }
        } else {
          await ensureWebHostModules();
        }
      }
      const admissionSnapshot = crossEnvironment.snapshotForAgent(exec.agent);
      const sessionId = String(exec.agent?.id || 'anonymous');
      // M2a: prove *who* is calling before any scope resolution, entry creation or CDP.
      const principal = diagnosticPrincipalFor(exec) || resolveToolPrincipal(ctx, exec);
      // The call's real effects are known before any scope/entry work: they decide which selection
      // this call uses (observation vs work) and later authorise its page part.
      const callEffects = operationEffect(definition.name, args);
      const observeOnlyCall = callEffects.length > 0
        && callEffects.every((row) => row.effect === EFFECT.OBSERVE || row.effect === EFFECT.CALLER_LOCAL);
      const meta = { actionId: randomUUID(), sessionId, startedAt: Date.now(), tool: definition.name,
        configRevision: admissionSnapshot.revision,
        environment: admissionSnapshot.environment,
        adapterId: admissionSnapshot.adapterId,
        // Expressions and input text may contain secrets: record a bounded structural summary.
        args: Object.fromEntries(Object.entries(args || {}).map(([key, value]) => [key,
          key === 'url' ? redactUrl(String(value))
            : key === 'method' && typeof value === 'string' ? { type: 'string', value }
            : Array.isArray(value) ? { count: value.length }
            : typeof value === 'string' ? { type: 'string', length: value.length }
            : typeof value === 'number' && Number.isFinite(value) ? { type: 'number', value }
            : typeof value === 'boolean' ? { type: 'boolean', value }
            : value && typeof value === 'object' ? { type: 'object', count: Object.keys(value).length }
            : { type: typeof value }])),
      };
      const isNetworkRead = definition.networkRead === true;
      // The platform half — page resolution, authorization verdict, preflight, queue, lease,
      // dispatch-time re-check, handler, activity marks — belongs to the Web environment.
      const authorizePage = ({ entry, effects, operation, expectedControlRevision }) => {
        const verdict = authorizeAll({
          principal,
          ...registry.accessOf(entry),
          effects,
          operation,
          ...(expectedControlRevision === undefined ? {} : { expectedControlRevision }),
        });
        return verdict.allowed
          ? { allowed: true, verdict }
          : { allowed: false, verdict, error: registry.accessError(verdict.verdict, operation) };
      };
      const dispatchThroughAdapter = (thunk, executionClass, targetInfo) => crossEnvironment.invokeTool({
        name: definition.name,
        args,
        exec,
        thunk,
        // The wrapper branch decides queue/ensure; the adapter class is the operation's declared
        // class refined by its action (e.g. network_session status=readOnly, start=hostOnly).
        executionClass: crossEnvironment.executionClassFor(definition.name, args) || executionClass,
        resolvedScope: targetInfo.resolvedScope,
        runtime: targetInfo.runtime,
        entry: targetInfo.entry,
        selection: targetInfo.selection,
        meta,
      });
      // Every tool value leaves through this single lossless-JSON boundary. The platform facts the
      // envelope needs (which tab, whether control was auto-acquired) come back from the Web
      // environment; the envelope itself is the Host's public contract.
      const finish = (value, target, outcome = {}) => {
        // Envelope ordering matters per tool family (docs/network-p0.md):
        //  - the 7 network tools own `sessionId` (采集会话 id 或 null); the agent session moves to
        //    `agentSessionId` so the envelope can never overwrite the contract field.
        //  - the legacy 22 tools keep their historical `{...value, ...meta}` order untouched.
        const tabMeta = outcome.tab ?? null;
        const controlMeta = outcome.control
          ? { autoAcquired: true, control: outcome.control.projection }
          : {};
        const result = isNetworkRead
          ? { ...meta, ...value, agentSessionId: meta.sessionId, ...(tabMeta ? { tab: tabMeta } : {}), ...controlMeta, finishedAt: Date.now(), target }
          : { ...value, ...meta, ...(tabMeta ? { tab: tabMeta } : {}), ...controlMeta, finishedAt: Date.now(), target };
        const notes = [];
        const clean = losslessJson(result, definition.name, notes);
        if (!clean || typeof clean !== 'object' || Array.isArray(clean)) throw new BrowserError('INTERNAL', '工具返回值不是对象');
        if (notes.length > 0) clean.sanitized = notes;
        return clean;
      };
      try {
        const outcome = await webInvoker.invoke({
          operation: definition.name,
          definition,
          // The tool's own implementation, captured before the Host wrapped `execute`.
          handler: execute,
          args,
          exec,
          meta,
          sessionId,
          principal,
          callEffects,
          observeOnlyCall,
          environment: admissionSnapshot.environment,
          hooks: {
            resolveScope: (execArg, principalArg) => resolveScopeRequest(
              ctx, registry, toolScopeRequest(execArg, principalArg ?? principal),
            ),
            authorize: authorizePage,
            dispatch: dispatchThroughAdapter,
          },
        });
        const result = finish(outcome.value, outcome.target, outcome);
        offerEvidenceDelivery(exec, definition.name, result);
        return result;
      } catch (error) {
        const classified = asBrowserError(error);
        // Safety net: a network tool must always surface a code-bearing error with a non-empty
        // message; a bare internal error would reach the caller as `{message: ""}`.
        if (!classified.message || String(classified.message).trim() === '') {
          classified.message = `[${classified.code}] ${definition.name} 失败`;
        }
        if (!classified.code) classified.code = 'INTERNAL';
        const evidence = { ...meta, finishedAt: Date.now(), target: meta.target || '' };
        classified.details = losslessJson({ ...classified.details, ...evidence }, definition.name + '.details', []);
        classified.message += ' ' + JSON.stringify(evidence);
        // No direct lastError write here: run() records only page/network operational failures,
        // so BUSY / argument pre-checks / pre-queue cancellation never overwrite an owner's error.
        throw classified;
      }
    };
    testToolDefs.set(definition.name, definition);
    // Per-step admission: the same snapshot decides model-visible schema and dispatch. `when`
    // must never throw (a rejected condition fails the whole step preparation).
    const when = (context = {}) => {
      try {
        // Environment admission first (cheap, no disclosure state), then this Agent's selection.
        // Both must pass: disclosure can only narrow what the environment already allows.
        return crossEnvironment.toolAdmitted(context.agent, definition.name)
          && disclosure.disclosed(context.agent, definition.name);
      } catch {
        return false;
      }
    };
    toolDefinitions.set(definition.name, { definition, when });
    return null;
  };

  // Modern DSH reads an included registry per viewing Agent. Unscoped enumeration supplies
  // the full inventory for name conflicts and role allowlists, never an Agent's selection.
  let inventory = new Set();
  function includedTool(name, agent) {
    const entry = toolDefinitions.get(name);
    if (!entry || !inventory.has(name)) return undefined;
    if (agent === undefined || (visibilityProbe?.agent === agent && visibilityProbe?.name === name)
      || entry.when({ agent })) return entry.definition;
  }
  function syncToolVisibility() {
    let wanted;
    try {
      wanted = crossEnvironment.declarableToolNames();
    } catch (error) {
      log('ui-testing: tool visibility sync skipped: ' + String((error && error.message) || error));
      return;
    }
    if (typeof ctx.tools.include === 'function' && typeof ctx.tools.getRegistration === 'function') {
      inventory = wanted;
      if (!toolDisposers.has('registry')) {
        toolDisposers.set('registry', ctx.tools.include({
          get: includedTool,
          getAll: agent => [...inventory].map(name => includedTool(name, agent)).filter(Boolean),
        }));
      }
      return;
    }
    // Older hosts implement register(definition, { when }).
    for (const [name, dispose] of toolDisposers) {
      if (wanted.has(name)) continue;
      try { dispose(); } catch { /* best effort */ }
      toolDisposers.delete(name);
    }
    for (const name of wanted) {
      if (toolDisposers.has(name)) continue;
      const entry = toolDefinitions.get(name);
      if (!entry) continue;
      try {
        toolDisposers.set(name, ctx.tools.register(entry.definition, { when: entry.when }));
      } catch (error) {
        log('ui-testing: tool registration failed for ' + name + ': ' + String((error && error.message) || error));
      }
    }
  }

  const toolDefinitions = new Map();
  const toolDisposers = new Map();
  const offerEvidenceDelivery = createEvidenceDeliverables(ctx, {
    agents: () => hostService(ctx, 'agents'), rootFor: captureRootFor, log,
  });
  ctx.effect(() => () => {
    for (const dispose of toolDisposers.values()) {
      try { dispose(); } catch { /* best effort */ }
    }
    toolDisposers.clear();
  }, 'ui-testing: tool visibility');

  // Discovery/selection entry (always disclosed). Deliberately short: it lists capability groups
  // and how to select them, and never repeats a tool's parameter schema or a capability contract.
  // The full schemas arrive in the next model step only when this Agent activates their group.






  // ---- Web P0 network surface (docs/network-p0.md): 7 tools, 22 → 29. ---------------------
  // Every one of them is `networkRead`: the read-only actions must resolve the workspace scope but
  // never start Chromium or take the page lease. `session.start` and the page-requiring `control`
  // actions call `runtime.run()` themselves, so BUSY/ABORTED/CDP_* keep their platform semantics.














  // Web T2 tool surface (16 tools total). Every one of these is a page operation: lazy start, the
  // serial page queue and the single-owner lease all apply. Targets are the two mutually exclusive
  // plain strings `ref` / `selector`; `ref` comes from browser_snapshot and never carries a
  // snapshotId — the Runtime keeps that provenance internally.


















  /* -------------------------------------------------------------------------------------------
   * Web T3 static vision (docs/t3-vision.md)
   *
   * Host responsibilities (docs/t3-vision.md): pure argument pre-checks (before
   * ensure/mkdir/CDP), source resolution + pin/release, the per-scope product store, the single
   * delivered PNG (P0 output rules + attachment), the unified `evidence.vision` v1 projection, and
   * the decision rules of `act` (§6) and `check` (§7). Pixel algorithms stay in vision-t3.js and
   * baseline storage in vision-baseline.js; neither module is modified here.
   * ----------------------------------------------------------------------------------------- */





















  // Environment-transition cleanup lives in the Web environment: the Host owns the config
  // notification, the Web runtime owns what a page release means (cancel → rotate → close).
  const webTransition = createWebTransition({
    log,
    registry,
    snapshotForScope: (scope) => crossEnvironment.snapshotForScope(scope),
  });
  const applyConfigTransition = (notification = {}) => webTransition.apply(notification);

  // Initial admission + re-admission on every successful config write: schema declaration follows
  // the same authoritative snapshot that execution uses (plan §5.1/§5.3, A08/A10), and the same
  // notification drives resource release for scopes that no longer own the Web environment (A12).
// The Web environment's tool descriptions and handlers live in the Web module. The Host keeps
  // only the decisions that are its own: admission, per-Agent disclosure and registration.
  const webToolSurface = createWebToolSurface({
    log, crossEnvironment, disclosure, registry, origins, httpClient, text, p0, ensureCaptureStagingRoot, DISCOVERY_TOOL,
  });
  webToolSurface.setAttachments(attachments);
  // The environment switcher is host-owned (no environment registers it) so it survives an empty
  // or disabled view; register it before the environment-owned tools.
  register(environmentSwitchTool, 'host');
  for (const definition of webToolSurface.definitions) register(definition);
  // Every other environment registers what it owns. A fixture therefore adds an entry plus its
  // implementation — nothing here changes (plan §4 验证扩展边界).
  for (const envEntry of environments.entries()) {
    if (!envEntry.tools || envEntry.tools.length === 0) continue;
    if (envEntry.testOnly && !crossEnvironment.allowTestEnvironments) continue;
    for (const definition of envEntry.tools) register(definition, envEntry.id);
  }

  syncToolVisibility();
  crossEnvironment.onConfigChange((notification) => {
    androidEnvironment.sweep()?.catch(error => log(`Android config transition: ${error.code ?? 'failed'}`));
    try { disclosure.refresh(); } catch (error) {
      log('ui-testing: disclosure refresh failed: ' + String((error && error.message) || error));
    }
    try { syncToolVisibility(); } catch (error) {
      log('ui-testing: tool visibility sync failed: ' + String((error && error.message) || error));
    }
    applyConfigTransition(notification).catch((error) => {
      log('ui-testing: config transition cleanup failed: ' + String((error && error.message) || error));
    });
  });
  // Returned for the fake-ctx acceptance harness only (Cordis ignores apply()'s return value);
  // production callers must keep using the HTTP/tool surface, not this handle.
  return { registry, syncToolVisibility, toolDefinitions, applyConfigTransition };
}
