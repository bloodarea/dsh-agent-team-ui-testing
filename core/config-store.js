/**
 * Durable config store (M0 §4.1).
 *
 * - The directory is supplied by the caller; no machine path is hardcoded.
 * - Load is synchronous and idempotent. A corrupt file is backed up and replaced by defaults
 *   instead of crashing the host.
 * - Writes use revision CAS + atomic tmp/rename; on POSIX the file is 0600 and the directory
 *   0700. Windows cannot express POSIX mode bits through chmod; there the profile relies on
 *   its directory ACLs.
 * - Without a writable directory the store still loads in memory mode but every write throws.
 */
import { randomBytes } from 'node:crypto';
import {
  chmodSync,
  closeSync,
  existsSync,
  mkdirSync,
  openSync,
  readFileSync,
  renameSync,
  unlinkSync,
  writeFileSync,
} from 'node:fs';
import { join } from 'node:path';
import { DEFAULT_CONFIG, enforceSingleProvider, normalizeConfig, resolveSnapshot, validatePatch } from './config.js';
import { ENVIRONMENTS, ERROR_CODES } from './contracts.js';
import { AdapterError } from './errors.js';
import { workspaceKeyOf } from './identity.js';

const SLEEP_BUFFER = new Int32Array(new SharedArrayBuffer(4));

function sleepSync(ms) {
  if (ms > 0) Atomics.wait(SLEEP_BUFFER, 0, 0, ms);
}

function clone(value) {
  return structuredClone(value);
}

function isPlainObject(value) {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/**
 * 把旧配置里的 `global.environment` 迁移成 `global.view`（只对**已存在的配置文件**生效）。
 *
 * 为什么只能在这里做：`normalizeGlobal` 会把缺失的 `environment` 补成 `web`，归一化之后
 * 「从没写过」和「写了 `environment:"web"`」就分不出来了。而两者的正确语义相反——
 *
 *   - 全新安装（文件不存在）→ 空态，这是 `view-selection.mjs` V1 的契约；
 *   - 已经存过配置的老用户 → 他上次用的就是 Web，升级后不该被扔进空态。
 *
 * 所以迁移必须发生在**读到文件之后、归一化之前**，用「文件存在」这个事实当信号，并且不能挪进
 * `normalizeConfig`：那会让 `normalizeConfig(DEFAULT_CONFIG)` 也带上 view，直接破坏
 * `deepEqual(normalized, structuredClone(DEFAULT_CONFIG))`。
 *
 * 迁移是幂等的：已有 `view` 的配置原样返回，不做二次推断，也不落盘（落盘会平白推进 revision）。
 */
export function migrateLegacyGlobalView(raw) {
  if (!isPlainObject(raw) || !isPlainObject(raw.global)) return raw;
  const global = raw.global;
  if (global.view !== undefined) return raw;
  // 没有 `environment` 就没得迁移：那是真正"没存过选择"的配置，交给默认视图。
  if (typeof global.environment !== 'string' || global.environment.length === 0) return raw;
  return { ...raw, global: { ...global, view: global.environment } };
}

function requireString(value, field) {
  if (typeof value !== 'string' || value.length === 0) {
    throw new AdapterError(ERROR_CODES.INVALID_ARGUMENT, `${field} must be a non-empty string`, {
      details: { field },
    });
  }
  return value;
}

/**
 * Merge one normalized patch entry into an existing environment entry.
 *
 * The environment-level patch must stay a *partial* update: a nested `providers` map is merged per
 * provider id, so writing `{providers:{edge:{enabled:true}}}` never drops the sibling
 * `chrome`/`firefox` switches (a plain `{...existing, ...entry}` spread would).
 */
function mergeEnvironmentEntry(environment, existing, patchEntry) {
  const base = isPlainObject(existing) ? existing : {};
  const next = { ...base, ...clone(patchEntry) };
  if (isPlainObject(patchEntry?.providers)) {
    const providers = {};
    for (const [provider, entry] of Object.entries(base.providers ?? {})) {
      providers[provider] = isPlainObject(entry) ? { ...entry } : entry;
    }
    for (const [provider, entry] of Object.entries(patchEntry.providers)) {
      providers[provider] = {
        ...(isPlainObject(providers[provider]) ? providers[provider] : {}),
        ...clone(entry),
      };
    }
    next.providers = providers;
    // 运行环境互斥：本次打开的那个保留，同环境的其它运行环境一律关闭（含库里已存的）。
    const justEnabled = Object.entries(patchEntry.providers)
      .filter(([, value]) => value && value.enabled === true)
      .map(([id]) => id);
    const preferred = justEnabled[justEnabled.length - 1] ?? null;
    const enforced = enforceSingleProvider(environment, next, { preferred });
    // 打开的开关就是"要跑的那个"：web 的单选执行端跟着它走（显式改选时也一并同步）。
    if (environment === ENVIRONMENTS.WEB && preferred) enforced.provider = preferred;
    return enforced;
  }
  return enforceSingleProvider(environment, next, { preferred: patchEntry?.provider ?? null });
}

function applyGlobalPatch(config, patch) {
  if (patch.view !== undefined) config.global.view = patch.view;
  if (patch.environment !== undefined) {
    config.global.environment = patch.environment;
    // Keep the invariant `load()` relies on: a written global selection records the view too.
    // Writing only `environment` used to produce a file that reads back with a *migrated* `view`,
    // so the on-disk config and the reloaded one disagreed (and the next load would silently
    // reinterpret the selection). `select()` already mirrors the two.
    if (patch.view === undefined) config.global.view = patch.environment;
  }
  if (patch.enabledEnvironments !== undefined) {
    config.global.enabledEnvironments = [...patch.enabledEnvironments];
  }
  if (patch.environments !== undefined) {
    for (const [environment, entry] of Object.entries(patch.environments)) {
      config.global.environments[environment] = mergeEnvironmentEntry(
        environment,
        config.global.environments[environment],
        entry,
      );
    }
  }
  if (patch.targetId !== undefined) {
    const environment = patch.environment ?? config.global.environment;
    config.global.environments[environment] = mergeEnvironmentEntry(
      environment,
      config.global.environments[environment],
      { targetId: patch.targetId },
    );
  }
}

function applyWorkspacePatch(config, workspaceKey, patch) {
  const key = requireString(workspaceKey, 'workspaceKey');
  const workspace = config.workspaces[key] ?? {};
  config.workspaces[key] = workspace;
  if (patch.view !== undefined) workspace.view = patch.view;
  if (patch.environment !== undefined) workspace.environment = patch.environment;
  if (patch.enabledEnvironments !== undefined) {
    workspace.enabledEnvironments = [...patch.enabledEnvironments];
  }
  if (patch.environments !== undefined) {
    workspace.environments = workspace.environments ?? {};
    for (const [environment, entry] of Object.entries(patch.environments)) {
      workspace.environments[environment] = mergeEnvironmentEntry(
        environment,
        workspace.environments[environment],
        entry,
      );
    }
  }
  if (patch.targetId !== undefined) {
    const environment = patch.environment ?? workspace.environment ?? config.global.environment;
    workspace.environments = workspace.environments ?? {};
    workspace.environments[environment] = mergeEnvironmentEntry(
      environment,
      workspace.environments[environment],
      { targetId: patch.targetId },
    );
  }
}

function applySessionPatch(config, agentId, patch) {
  const key = requireString(agentId, 'agentId');
  const session = config.sessions[key] ?? {};
  config.sessions[key] = session;
  if (patch.view !== undefined) session.view = patch.view;
  if (patch.environment !== undefined) session.environment = patch.environment;
  if (patch.targetId !== undefined) session.targetId = patch.targetId;
  // Session-scoped provider choice only; global/workspace enablement stays a global decision.
  if (patch.webProvider !== undefined) session.webProvider = patch.webProvider;
}

/**
 * Host-owned, revisioned config store.
 */
export class ConfigStore {
  /**
   * @param {{dir:string, log?:{warn?:Function,info?:Function,error?:Function},
   *   now?:Function|number, allowTestEnvironments?:boolean, file?:string,
   *   lockFile?:string, lockTimeoutMs?:number, lockPollMs?:number}} input
   */
  constructor({
    dir,
    log = null,
    now = Date.now,
    allowTestEnvironments = false,
    file = 'config.json',
    lockFile = 'config.lock',
    lockTimeoutMs = 2000,
    lockPollMs = 20,
  } = {}) {
    this.dir = requireString(dir, 'dir');
    this.file = requireString(file, 'file');
    this.lockFile = requireString(lockFile, 'lockFile');
    this.path = join(this.dir, this.file);
    this.lockPath = join(this.dir, this.lockFile);
    if (typeof lockTimeoutMs !== 'number' || !Number.isFinite(lockTimeoutMs) || lockTimeoutMs < 0) {
      throw new AdapterError(ERROR_CODES.INVALID_ARGUMENT, 'lockTimeoutMs must be a non-negative number', {
        details: { field: 'lockTimeoutMs' },
      });
    }
    this.lockTimeoutMs = lockTimeoutMs;
    this.lockPollMs = Number.isFinite(lockPollMs) && lockPollMs > 0 ? lockPollMs : 20;
    this.allowTestEnvironments = allowTestEnvironments === true;
    this.log = log;
    this._now = typeof now === 'function' ? now : () => now;
    this._config = null;
    this._loaded = false;
    this._writable = false;
    this._loadError = null;
    this._subscribers = new Set();
    this._disposed = false;
    this._writeSeq = 0;
    this._snapshotCache = new Map();
  }

  _warn(message, details) {
    try {
      this.log?.warn?.(message, details);
    } catch {
      // Logging must never break config loading.
    }
  }

  /**
   * Load (once) from disk. Never throws for missing/unreadable/corrupt storage; those cases fall
   * back to defaults and are recorded in `loadError`.
   *
   * @returns {ConfigStore} this
   */
  load() {
    if (this._loaded) return this;
    this._loaded = true;

    try {
      mkdirSync(this.dir, { recursive: true, mode: 0o700 });
      try {
        chmodSync(this.dir, 0o700);
      } catch {
        // Best effort: an existing directory may not allow chmod; write failures still surface.
      }
      this._writable = true;
    } catch (error) {
      this._writable = false;
      this._loadError = { reason: 'config-dir-unavailable', message: String(error?.message ?? error) };
      this._warn('config directory unavailable; running in memory mode', { dir: this.dir });
      this._config = clone(DEFAULT_CONFIG);
      return this;
    }

    let text;
    try {
      text = readFileSync(this.path, 'utf8');
    } catch (error) {
      if (error?.code === 'ENOENT') {
        this._config = clone(DEFAULT_CONFIG);
        return this;
      }
      this._writable = false;
      this._loadError = { reason: 'config-read-failed', message: String(error?.message ?? error) };
      this._warn('config read failed; running in memory mode', { path: this.path });
      this._config = clone(DEFAULT_CONFIG);
      return this;
    }

    try {
      // 已存在的配置文件才迁移 legacy 视图（见 `migrateLegacyGlobalView`）：全新安装走上面的
      // ENOENT 分支拿到 `DEFAULT_CONFIG`，仍然是空态。
      this._config = normalizeConfig(migrateLegacyGlobalView(JSON.parse(text)));
    } catch (error) {
      this._config = clone(DEFAULT_CONFIG);
      this._recoverCorrupt(error);
    }
    return this;
  }

  _recoverCorrupt(error) {
    const at = Number(this._now());
    let backupPath = `${this.path}.corrupt-${Number.isFinite(at) ? at : 0}`;
    let suffix = 0;
    while (existsSync(backupPath)) {
      suffix += 1;
      backupPath = `${this.path}.corrupt-${Number.isFinite(at) ? at : 0}-${suffix}`;
    }
    try {
      renameSync(this.path, backupPath);
    } catch (renameError) {
      backupPath = null;
      this._warn('could not back up corrupt config file', {
        path: this.path,
        message: String(renameError?.message ?? renameError),
      });
    }
    this._loadError = {
      reason: 'config-corrupt',
      message: String(error?.message ?? error),
      backupPath,
      at: Number.isFinite(at) ? at : null,
    };
    this._warn('config file was corrupt; restored defaults', {
      path: this.path,
      backupPath,
    });
  }

  /**
   * Adopt a newer on-disk revision written by another store instance.
   *
   * CAS against a stale in-memory revision would silently overwrite a concurrent write; refresh
   * first so the conflict is detected. Missing/corrupt files keep the in-memory config.
   */
  _refreshFromDisk() {
    if (!this._writable) return;
    try {
      // Same legacy migration as `load()`: a file written by an older build (still carrying only
      // `global.environment`) must not read as the empty view just because another process owns
      // the write path.
      const disk = normalizeConfig(migrateLegacyGlobalView(JSON.parse(readFileSync(this.path, 'utf8'))));
      if (disk.revision !== this._config.revision) this._config = disk;
    } catch {
      // Keep the in-memory config; the next successful write persists a fresh revision.
    }
  }

  /** Current config as a deep copy. Loads on first use. */
  getConfig() {
    this.load();
    return clone(this._config);
  }

  /** Diagnostic for the last load problem (null when the file was fine). */
  get loadError() {
    return this._loadError === null ? null : clone(this._loadError);
  }

  /**
   * Apply a CAS-guarded patch and persist it atomically under a cross-process lock.
   *
   * The lock file is `<dir>/config.lock`. Waiting is bounded (default 2000 ms); a timeout throws
   * CONFIG_CONFLICT without touching the config file. Inside the lock the revision is re-read from
   * disk before CAS, so two store instances/processes cannot silently overwrite each other.
   *
   * @param {{expectedRevision?:number, scope:'global'|'workspace'|'session', patch:object,
   *   workspaceKey?:string, agentId?:string}} input
   * @returns {{revision:number, config:object}}
   */
  write({ expectedRevision, scope, patch, workspaceKey, agentId, workspacePatch } = {}) {
    this.load();
    if (!this._writable) {
      throw new AdapterError(ERROR_CODES.OUTPUT_WRITE_FAILED, 'config directory is not writable; memory mode cannot persist', {
        details: { path: this.path, loadError: this._loadError },
      });
    }
    const normalizedPatch = validatePatch(
      { scope, patch },
      { allowTestEnvironments: this.allowTestEnvironments },
    );
    // 同一 revision 里附带一条工作区补丁：会话的视图选择要同时记成"这个工作区最后一次选择"，
    // 否则下一个新会话无处继承。两条补丁落一次写、一次 revision，不会出现"会话写了、工作区没写"
    // 的半截状态。
    const normalizedWorkspacePatch = workspacePatch === undefined || workspacePatch === null
      ? null
      : validatePatch(
        { scope: 'workspace', patch: workspacePatch },
        { allowTestEnvironments: this.allowTestEnvironments },
      );
    if (normalizedWorkspacePatch !== null && (typeof workspaceKey !== 'string' || workspaceKey.length === 0)) {
      throw new AdapterError(ERROR_CODES.CONFIG_INVALID, 'workspacePatch requires workspaceKey', {
        details: { field: 'workspaceKey' },
      });
    }
    return this._withLock(() => this._writeLocked({
      expectedRevision,
      scope,
      patch: normalizedPatch,
      workspaceKey,
      agentId,
      workspacePatch: normalizedWorkspacePatch,
    }));
  }

  _writeLocked({ expectedRevision, scope, patch, workspaceKey, agentId, workspacePatch = null }) {
    this._refreshFromDisk();
    if (expectedRevision !== undefined && expectedRevision !== null) {
      if (!Number.isInteger(expectedRevision) || expectedRevision < 0) {
        throw new AdapterError(ERROR_CODES.CONFIG_INVALID, 'expectedRevision must be a non-negative integer', {
          details: { field: 'expectedRevision', value: String(expectedRevision) },
        });
      }
      if (expectedRevision !== this._config.revision) {
        throw new AdapterError(ERROR_CODES.CONFIG_CONFLICT, 'config revision conflict', {
          details: { expected: expectedRevision, actual: this._config.revision },
        });
      }
    }

    const next = clone(this._config);
    if (scope === 'global') {
      applyGlobalPatch(next, patch);
    } else if (scope === 'workspace') {
      applyWorkspacePatch(next, workspaceKey, patch);
    } else {
      applySessionPatch(next, agentId, patch);
    }
    if (workspacePatch) applyWorkspacePatch(next, workspaceKey, workspacePatch);
    // Persist the empty default explicitly so a restart cannot mistake it for a legacy Web choice.
    next.global.view ??= ENVIRONMENTS.DEFAULT;
    next.revision = this._config.revision + 1;

    // normalizeConfig is the final structural gate; it may throw CONFIG_INVALID before any I/O.
    const normalizedNext = normalizeConfig(next);
    this._persist(normalizedNext);
    this._config = normalizedNext;

    const notification = { revision: normalizedNext.revision, config: clone(normalizedNext) };
    for (const subscriber of this._subscribers) {
      try {
        subscriber(notification);
      } catch (error) {
        this._warn('config subscriber threw', { message: String(error?.message ?? error) });
      }
    }
    return { revision: normalizedNext.revision, config: clone(normalizedNext) };
  }

  _withLock(fn) {
    this._acquireLock();
    try {
      return fn();
    } finally {
      this._releaseLock();
    }
  }

  _acquireLock() {
    const deadline = Date.now() + this.lockTimeoutMs;
    for (;;) {
      try {
        const fd = openSync(this.lockPath, 'wx', 0o600);
        try {
          writeFileSync(fd, String(process.pid));
        } catch {
          // Lock ownership is the file's existence, not its contents.
        }
        closeSync(fd);
        return;
      } catch (error) {
        if (error?.code !== 'EEXIST') {
          throw new AdapterError(ERROR_CODES.OUTPUT_WRITE_FAILED, 'failed to acquire the config lock', {
            details: { lockPath: this.lockPath, message: String(error?.message ?? error) },
            cause: error,
          });
        }
        const remaining = deadline - Date.now();
        if (remaining <= 0) {
          throw new AdapterError(ERROR_CODES.CONFIG_CONFLICT, 'timed out waiting for the config lock', {
            details: { lockPath: this.lockPath, timeoutMs: this.lockTimeoutMs },
          });
        }
        sleepSync(Math.min(this.lockPollMs, remaining));
      }
    }
  }

  _releaseLock() {
    try {
      unlinkSync(this.lockPath);
    } catch {
      // Already released (or never created).
    }
  }

  _persist(config) {
    const tmp = join(
      this.dir,
      `.${this.file}.${process.pid}.${++this._writeSeq}.${randomBytes(4).toString('hex')}.tmp`,
    );
    const text = `${JSON.stringify(config, null, 2)}\n`;
    try {
      writeFileSync(tmp, text, { encoding: 'utf8', mode: 0o600 });
      try {
        chmodSync(tmp, 0o600);
      } catch {
        // mode from writeFileSync is already 0600 for a newly created file.
      }
      renameSync(tmp, this.path);
    } catch (error) {
      try {
        unlinkSync(tmp);
      } catch {
        // Nothing to clean up.
      }
      throw new AdapterError(ERROR_CODES.OUTPUT_WRITE_FAILED, 'failed to persist config atomically', {
        details: { path: this.path, message: String(error?.message ?? error) },
        cause: error,
      });
    }
  }

  /**
   * Convenience wrapper over `write` for selecting an environment/target/provider.
   *
   * Workspace scope accepts either an explicit `workspaceKey` or `{agent, cwd, workspaceId}` and
   * derives the key through `workspaceKeyOf`, so config buckets and runtime entries cannot drift.
   *
   * `webProvider` selects the web runtime provider. Session scope writes `sessions.<id>.webProvider`
   * (a session may choose, never change global enablement); global/workspace scope writes
   * `environments.web.provider`.
   *
   * @param {{scope?:'global'|'workspace'|'session', environment?:string, targetId?:string|null,
   *   webProvider?:string|null, agentId?:string, workspaceKey?:string, expectedRevision?:number,
   *   agent?:object, cwd?:string, workspaceId?:string}} input
   */
  select({
    scope = 'session',
    view,
    environment,
    targetId,
    webProvider,
    agentId,
    workspaceKey,
    expectedRevision,
    agent = null,
    cwd = null,
    workspaceId = null,
  } = {}) {
    this.load();
    const resolvedWorkspaceKey = workspaceKey ?? workspaceKeyOf({ agent, cwd, workspaceId });
    const patch = {};
    // `view` 是面板的选择（环境 id 或默认视图）；会话记自己的一份，同时把这个工作区"最后一次
    // 选择"一起记下，供同工作区的新会话继承。
    if (view !== undefined) patch.view = view;
    if (environment !== undefined) {
      // 旧调用方只传 environment：它表达的正是"选择这个环境"，所以同步写成视图选择，
      // 保证 `select({environment})` 与 `select({view})` 落到同一个事实字段上。
      patch.environment = environment;
      if (patch.view === undefined) patch.view = environment;
    }
    if (targetId !== undefined) {
      if (scope === 'session') {
        patch.targetId = targetId;
      } else {
        const selected = environment ?? (scope === 'workspace'
          ? (this._config.workspaces?.[workspaceKey]?.environment ?? this._config.global.environment)
          : this._config.global.environment);
        patch.environments = { [selected]: { targetId } };
      }
    }
    if (webProvider !== undefined) {
      if (scope === 'session') {
        patch.webProvider = webProvider;
      } else {
        patch.environments = {
          ...(patch.environments ?? {}),
          [ENVIRONMENTS.WEB]: { ...(patch.environments?.[ENVIRONMENTS.WEB] ?? {}), provider: webProvider },
        };
      }
    }
    if (Object.keys(patch).length === 0) {
      throw new AdapterError(ERROR_CODES.CONFIG_INVALID, 'select requires view, environment, targetId or webProvider', {
        details: { scope },
      });
    }
    // 没有工作区身份（纯会话作用域）时跳过工作区继承记录：不能因为记不住"上一次选择"就拒绝
    // 保存会话自己的选择。
    const workspaceView = view ?? environment;
    const workspacePatch = scope === 'session' && workspaceView !== undefined && resolvedWorkspaceKey
      ? { view: workspaceView }
      : undefined;
    return this.write({
      expectedRevision,
      scope,
      patch,
      workspaceKey: resolvedWorkspaceKey,
      agentId,
      workspacePatch,
    });
  }

  /**
   * Resolve a snapshot and memoize it for the current config revision (A11).
   *
   * One step must see one immutable snapshot: two reads inside the same revision return the *same*
   * frozen object, so admission, schema declaration, Skill discovery and execution cannot observe
   * different capability lists. A config write bumps `revision`, which yields a new key and a new
   * object — the change is then visible to every reader at once instead of per-reader.
   */
  _memoized(key, resolve) {
    const cacheKey = `${this._config.revision}|${key}`;
    const cached = this._snapshotCache.get(cacheKey);
    if (cached !== undefined) return cached;
    const snapshot = resolve();
    // Keep the cache bounded: a long-lived Host may resolve many agents across many revisions.
    if (this._snapshotCache.size > 256) this._snapshotCache.clear();
    this._snapshotCache.set(cacheKey, snapshot);
    return snapshot;
  }

  /** Resolve the snapshot for a DSH agent (workspace key from workspaceId or realpath(cwd)). */
  resolveForAgent(agent) {
    this.load();
    const workspaceKey = workspaceKeyOf({ agent });
    const agentId = agent?.id ?? agent?.sessionId ?? null;
    const parent = agent?.session?.header?.parentSession ?? null;
    return this._memoized(`agent:${String(agentId)}:${String(parent)}:${String(workspaceKey)}`, () => resolveSnapshot(
      this._config,
      { agent, workspaceKey },
      { allowTestEnvironments: this.allowTestEnvironments },
    ));
  }

  /** Resolve the snapshot for a generic scope ({id|sessionId, workspaceId, cwd, parentSession}). */
  resolveForScope(scope) {
    this.load();
    const sessionId = scope?.id ?? scope?.sessionId ?? null;
    const { cwd, parentSession } = scope ?? {};
    const agent = {
      id: typeof sessionId === 'string' ? sessionId : null,
      session: { header: { cwd, parentSession } },
    };
    // 调用方也可以直接给出工作区键：GUI 会话作用域只有 sessionId，工作区身份由 Host 解析后传入。
    const workspaceKey = typeof scope?.workspaceKey === 'string' && scope.workspaceKey
      ? scope.workspaceKey
      : workspaceKeyOf({ cwd, workspaceId: scope?.workspaceId });
    // 显式环境覆盖（诊断用）：带上它进 memo key，否则同一会话的两次不同目标会命中同一个快照。
    const environmentOverride = typeof scope?.environment === 'string' && scope.environment ? scope.environment : null;
    return this._memoized(JSON.stringify(['scope', sessionId, parentSession, workspaceKey, environmentOverride]), () => resolveSnapshot(
      this._config,
      { agent, workspaceKey, environmentOverride },
      { allowTestEnvironments: this.allowTestEnvironments },
    ));
  }

  /** Subscribe to successful writes. Returns a disposer. */
  subscribe(fn) {
    if (typeof fn !== 'function') {
      throw new AdapterError(ERROR_CODES.INVALID_ARGUMENT, 'subscriber must be a function', {
        details: { field: 'fn' },
      });
    }
    this._subscribers.add(fn);
    return () => {
      this._subscribers.delete(fn);
    };
  }

  /** Drop subscribers. Idempotent. */
  dispose() {
    this._subscribers.clear();
    this._snapshotCache.clear();
    this._disposed = true;
  }
}
