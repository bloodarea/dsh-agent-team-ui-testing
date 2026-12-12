import { lookup } from 'node:dns/promises';
import { isIP } from 'node:net';

const TAXONOMY = {
  NAV_FAILED: ['navigation', true], CDP_TIMEOUT: ['timeout', true],
  CDP_DISCONNECTED: ['disconnected', true], TARGET_NOT_FOUND: ['action', false],
  EVAL_ERROR: ['app', false], INVALID_ARGUMENT: ['input', false], BUSY: ['concurrency', true],
  UNSUPPORTED: ['capability', false], INTERNAL: ['internal', false], ABORTED: ['cancelled', true],
  // Headed mode without a window system is a capability refusal; it must never degrade to INTERNAL.
  DISPLAY_UNAVAILABLE: ['capability', false],
  // Independent HTTP client (docs/tools.md): HTTP timeouts are not CDP timeouts
  // (they must never trigger the page "close the browser before releasing the queue" path).
  HTTP_TIMEOUT: ['timeout', true], HTTP_FAILED: ['network', true], HTTP_REDIRECT_LIMIT: ['network', false],
  // Cross-environment foundation (core/errors.js ERROR_TAXONOMY): adapter/config refusals are
  // *classified* outcomes, so they must survive the tool boundary instead of degrading to INTERNAL.
  // Without these entries a disabled environment or a stale config surfaced as `[INTERNAL]`.
  ADAPTER_NOT_FOUND: ['environment', false], ADAPTER_UNSUPPORTED: ['capability', false],
  ADAPTER_DISABLED: ['config', false], CONFIG_CONFLICT: ['config', true],
  CONFIG_INVALID: ['config', false], CONFIG_STALE: ['config', true],
  TARGET_NOT_BOUND: ['target', false], TARGET_GONE: ['target', true],
  GENERATION_MISMATCH: ['state', false], CAPABILITY_UNSUPPORTED: ['capability', false],
  CAPABILITY_UNAVAILABLE: ['environment', true], DEPENDENCY_MISSING: ['environment', false],
  CONNECTION_UNTRUSTED: ['environment', true], PROBE_TIMEOUT: ['environment', true],
  PROVIDER_UNAVAILABLE: ['environment', true], EVIDENCE_INCOMPLETE: ['evidence', false],
  FORBIDDEN: ['capability', false],
  // Workspace isolation (docs/architecture.md): these must never fall back to INTERNAL.
  SCOPE_INVALID: ['input', false], SCOPE_NOT_FOUND: ['scope', false],
  SCOPE_UNAVAILABLE: ['scope', true], SCOPE_FORBIDDEN: ['authorization', false],
  RUNTIME_LIMIT: ['resource', true],
  // Web T2 (structured GUI, docs/t2-structured-gui.md): a ref that no longer points at the node it
  // was minted for, a selector that is not unique, a target that cannot be acted on, and a bounded
  // wait that ran out. RETRYABLE only tells the caller a retry *may* help — a stale ref needs a new
  // snapshot, not a replay.
  REF_STALE: ['action', false], TARGET_NOT_UNIQUE: ['action', false],
  NOT_INTERACTABLE: ['action', false], WAIT_TIMEOUT: ['timeout', true],
  // Shared viewport (docs/viewport-control.md, Lead freeze 2026-11-01): an optimistic
  // concurrency failure, not a bad argument and not a page failure. `state` + retryable=true means
  // "read the current view and decide again"; the patch was NOT applied and page lastError is kept.
  VIEWPORT_CONFLICT: ['state', true],
  // P0 annotations (docs/viewport-control.md): the Agent's annotation write surface has two
  // refusals of its own. `ANNOTATION_NOT_FOREGROUND` is a *precondition on the target surface*
  // (nobody has this tab selected in the debug view, so a drawn note would be invisible) and is
  // not retryable by the caller alone — a human has to select the tab. `ANNOTATION_REVISION_CONFLICT`
  // is the optimistic-concurrency loser of `expectRevision`, retryable after re-reading.
  ANNOTATION_NOT_FOREGROUND: ['action', false],
  ANNOTATION_REVISION_CONFLICT: ['state', true],
  // P0 capture infrastructure (docs/capture-p0.md): the capture pipeline has its own taxonomy so a
  // bad screenshot never masquerades as INTERNAL. Size/format refusals are not retryable (the same
  // page would produce the same bytes); a failed CDP capture and a failed output write are.
  // ABORTED/CDP_TIMEOUT/CDP_DISCONNECTED keep their existing codes for capture too.
  CAPTURE_FAILED: ['capture', true], INVALID_PNG: ['capture', false],
  CAPTURE_SIZE_MISMATCH: ['capture', false], CAPTURE_UPSCALED: ['capture', false],
  CAPTURE_TOO_LARGE: ['resource', false], OUTPUT_PATH_INVALID: ['input', false],
  OUTPUT_EXISTS: ['output', false], OUTPUT_WRITE_FAILED: ['output', true],
  // Web T3 (static vision, docs/t3-vision.md). Every code below is fixed by the contract:
  // a vision refusal must never degrade into INTERNAL, and a product/baseline that cannot be
  // read must never be reported as a visual FAIL. `vision` marks "the image/source side said no",
  // `action` marks "the live page no longer matches the screenshot", `output` marks the managed
  // baseline root on disk, `concurrency` marks the HEAD CAS loser.
  VISION_SOURCE_NOT_FOUND: ['vision', false], VISION_FORMAT_UNSUPPORTED: ['vision', false],
  VISION_LIMIT_EXCEEDED: ['resource', false], VISION_TIMEOUT: ['timeout', true],
  VISION_SIZE_MISMATCH: ['vision', false], VISION_EMPTY_COMPARISON: ['vision', false],
  VISION_STALE_IMAGE: ['action', false], VISION_HIT_MISMATCH: ['action', false],
  VISION_BASELINE_ROOT_UNAVAILABLE: ['output', false], VISION_BASELINE_NAME_INVALID: ['input', false],
  VISION_BASELINE_NOT_FOUND: ['vision', false], VISION_BASELINE_EXISTS: ['output', false],
  VISION_BASELINE_CONFLICT: ['concurrency', false],
  VISION_BASELINE_READ_FAILED: ['output', true], VISION_BASELINE_WRITE_FAILED: ['output', true],
  // Web P0 network collection (docs/network-p0.md). Codes, categories and retryability are
  // fixed by the contract table: `scope` = the session/store is not there, `action` = the cited
  // event is gone, `resource` = a declared budget, `concurrency` = the page/session is owned
  // elsewhere or an id/step name collides, `capability` = no CDP/page or an unsupported CDP call,
  // `output`/`input` = the evidence file side, `authorization` = cross-agent/cross-scope access.
  NET_SESSION_NOT_FOUND: ['scope', false], NET_SESSION_ACTIVE: ['concurrency', false],
  NET_SESSION_NOT_ACTIVE: ['scope', true], NET_CONFIG_INVALID: ['input', false],
  NET_EVENT_NOT_FOUND: ['action', false], NET_BODY_UNAVAILABLE: ['network', true],
  NET_QUOTA_EXCEEDED: ['resource', false], NET_RULE_INVALID: ['input', false],
  NET_RULE_CONFLICT: ['concurrency', false], NET_RULE_NOT_FOUND: ['input', false],
  NET_CONTROL_UNAVAILABLE: ['capability', false], NET_CONTROL_TIMEOUT: ['timeout', true],
  NET_EXPORT_FAILED: ['output', true], NET_IMPORT_FAILED: ['input', false],
  NET_HAR_INVALID: ['input', false], NET_SUBSCRIPTION_NOT_FOUND: ['scope', false],
  NET_SUBSCRIPTION_FORBIDDEN: ['authorization', false], NET_INTEGRITY_FAILED: ['integrity', false],
  NET_SCOPE_FORBIDDEN: ['authorization', false],
  // R1-5（docs/network-p0.md）：新 7 工具的参数/路径/根/写盘错误一律 NET_*，
  // 只有 BUSY/ABORTED/CDP_*/RUNTIME_LIMIT 这些平台码可以透传。
  NET_INVALID_ARGUMENT: ['input', false], NET_OUTPUT_ROOT_UNKNOWN: ['output', false],
  NET_OUTPUT_PATH_INVALID: ['input', false], NET_OUTPUT_WRITE_FAILED: ['output', true],
  // Web T4 (docs/t4-dynamic-behavior.md): the DYNAMIC_* surface is its own taxonomy — a
  // dynamic refusal must never degrade into INTERNAL, and missing frame/clock evidence is an
  // evidence problem, not a page failure. `scope` = the session/event is gone or belongs to
  // another scope, `input` = pure pre-check (zero start/control), `capability` = the requested
  // frame source/encoding/adapter is unavailable (never silently substituted), `evidence` =
  // clock/mapping limits make an exact claim impossible (keep the events, degrade the verdict),
  // `state` = page-generation/control conflict, `resource` = a declared budget.
  DYNAMIC_INVALID_ARGUMENT: ['input', false], DYNAMIC_SESSION_NOT_FOUND: ['scope', false],
  DYNAMIC_EVENT_NOT_FOUND: ['scope', false], DYNAMIC_SESSION_ACTIVE: ['concurrency', false],
  DYNAMIC_SOURCE_UNAVAILABLE: ['capability', false], DYNAMIC_CLOCK_UNCERTAIN: ['evidence', false],
  DYNAMIC_LIMIT_EXCEEDED: ['resource', false], DYNAMIC_TIMEOUT: ['timeout', true],
  DYNAMIC_CONTROL_CONFLICT: ['state', false], DYNAMIC_RESTORE_FAILED: ['state', false],
  DYNAMIC_MAPPING_INCOMPATIBLE: ['evidence', false],
  // P0-E page group (docs/multi-tab.md): a tab that is gone (`scope`), a tab owned by another
  // workspace (`authorization`), the per-workspace/global page capacity (`resource`) and a popup
  // whose first document cannot be hosted (`capability`). None of them may read as INTERNAL.
  TAB_NOT_FOUND: ['scope', false], TAB_FORBIDDEN: ['authorization', false],
  TAB_LIMIT: ['resource', false], POPUP_UNSUPPORTED: ['capability', false],
  // Team/page access model (M1, docs/internal/m0-rulings-20261109.md §7.3). The pre-existing tab
  // codes above only knew about a short lease; long-lived ownership adds *classification* failures
  // that must not degrade to INTERNAL: a control conflict is `state` (read current, decide again —
  // never an automatic BUSY replay), an unprovable identity is `authorization` (no downgrade to a
  // self-made standalone domain), and "cannot observe without disturbing the page" is a
  // `capability` answer, not a page error. TAB_OBSERVATION_STALE is retryable=true because the fix
  // is simply to observe again, while TAB_CONTROL_CHANGED is not: retrying a stale control version
  // would write with authority the caller no longer has.
  TAB_CONTROL_CHANGED: ['state', false], TAB_OWNERSHIP_STALE: ['state', false],
  TAB_IDENTITY_UNAVAILABLE: ['authorization', false], TAB_OBSERVATION_STALE: ['state', true],
  OBSERVATION_UNAVAILABLE: ['capability', false],
  // T4 extend on a stopped/retained session: the session is gone but starting a new one may
  // recover, hence scope + retryable (docs/t4-dynamic-behavior.md §extend).
  DYNAMIC_SESSION_NOT_ACTIVE: ['scope', true],
  // FR-11 Cookie Store (cookie-store.js): every COOKIE_* refusal is a *classified* answer —
  // `input` = bad arguments, `scope` = no runtime/tab, `authorization` = no human approval or a
  // cross-origin/scope mismatch (never silently substituted), `output` = the controlled file side,
  // `resource` = declared export budgets (whole-snapshot failure, never truncation). None of them
  // may degrade to INTERNAL, and none may leak a cookie value in its message (redactText applies).
  COOKIE_INVALID_ARGUMENT: ['input', false], COOKIE_RUNTIME_UNAVAILABLE: ['scope', true],
  COOKIE_ORIGIN_MISMATCH: ['authorization', false], COOKIE_SCOPE_FORBIDDEN: ['authorization', false],
  COOKIE_APPROVAL_REQUIRED: ['authorization', false], COOKIE_APPROVAL_INVALID: ['authorization', false],
  COOKIE_APPROVAL_CONSUMED: ['authorization', false], COOKIE_APPROVAL_EXPIRED: ['authorization', false],
  COOKIE_HTTPONLY_FORBIDDEN: ['authorization', false], COOKIE_QUOTA_EXCEEDED: ['resource', false],
  COOKIE_OUTPUT_PATH_INVALID: ['input', false], COOKIE_OUTPUT_EXISTS: ['output', false],
  COOKIE_OUTPUT_WRITE_FAILED: ['output', true], COOKIE_OUTPUT_ROOT_UNKNOWN: ['output', false],
  COOKIE_CDP_FAILED: ['capability', true], COOKIE_IMPORT_INVALID: ['input', false],
  // FR-01 Scope & Safety Controller (security-scope.js): every SECURITY_SCOPE_* refusal is a
  // *classified* policy answer — `input` = bad configuration, `scope` = session stopped or not
  // configured, `authorization` = an origin/path/passive-mode violation (0 dispatches),
  // `resource` = budget/concurrency ceilings. None degrade to INTERNAL.
  SECURITY_SCOPE_INVALID: ['input', false], SECURITY_SCOPE_NOT_CONFIGURED: ['scope', true],
  SECURITY_SCOPE_STOPPED: ['scope', false], SECURITY_SCOPE_ORIGIN_VIOLATION: ['authorization', false],
  SECURITY_SCOPE_PATH_VIOLATION: ['authorization', false], SECURITY_SCOPE_BUDGET_EXCEEDED: ['resource', false],
  SECURITY_SCOPE_PASSIVE_MODE: ['authorization', false], SECURITY_SCOPE_CONCURRENCY_EXCEEDED: ['resource', false],
  // INF-08/GATE-07: a destructive operation is a policy refusal (0 dispatches), not a
  // capability gap; `authorization` + not retryable is the honest classification.
  SECURITY_SCOPE_DANGEROUS_OPERATION: ['authorization', false],
  // INF-05 rate limit: a declared budget, so `resource` and not retryable (the same burst would
  // hit the same ceiling; the caller must slow down, not repeat).
  SECURITY_SCOPE_RATE_EXCEEDED: ['resource', false],
  // FR-03/FR-04 JavaScript static analysis (script-analysis.js): `capability` = Debugger not armed
  // (an opt-in invasive capability), `input` = bad script selector, `scope` = script gone.
  SCRIPT_NOT_ARMED: ['capability', false], SCRIPT_NOT_FOUND: ['scope', false],
  SCRIPT_INVALID_ARGUMENT: ['input', false], SCRIPT_TOO_LARGE: ['resource', false],
  // FR-09/FR-10 findings: `input` = a malformed finding, `scope` = unknown findingId.
  FINDING_INVALID_ARGUMENT: ['input', false], FINDING_NOT_FOUND: ['scope', false],
  // FR-08 business logic probes: `input` = bad scenario/argument.
  BIZ_INVALID_ARGUMENT: ['input', false],
};

/** Frozen copy of the error taxonomy: every thrown code must have an entry (tests enforce it). */
export const ERROR_TAXONOMY = Object.freeze({ ...TAXONOMY });
export class BrowserError extends Error {
  constructor(code, message, details = {}) {
    super(`[${code}] ${redactText(message)}`);
    this.name = 'BrowserError';
    this.code = code;
    [this.category, this.retryable] = TAXONOMY[code] || TAXONOMY.INTERNAL;
    this.details = details;
  }
  payload() {
    return { code: this.code, category: this.category, retryable: this.retryable,
      message: this.message, details: this.details };
  }
}
export function asBrowserError(error) {
  if (error instanceof BrowserError) return error;
  // A classified cross-environment error (core/errors.js `AdapterError`) carries `code`/`category`/
  // `retryable`/`details`. Rebuilding it as a BrowserError keeps the code so a policy refusal reads
  // as `[ADAPTER_DISABLED]` rather than `[INTERNAL]`; the category comes from this module's taxonomy.
  if (error && typeof error.code === 'string' && Object.hasOwn(TAXONOMY, error.code)) {
    const rebuilt = new BrowserError(error.code, String(error.message || error.code));
    if (error.name === 'AdapterError' || error.category !== undefined) {
      rebuilt.name = 'BrowserError';
      rebuilt.adapterCategory = typeof error.category === 'string' ? error.category : null;
      rebuilt.retryable = typeof error.retryable === 'boolean' ? error.retryable : rebuilt.retryable;
    }
    if (error.details !== undefined) rebuilt.details = error.details;
    return rebuilt;
  }
  return new BrowserError('INTERNAL', String(error?.message || error));
}
export function checkAbort(signal) {
  if (signal?.aborted) throw new BrowserError('ABORTED', '操作已取消');
}
export function abortable(promise, signal) {
  checkAbort(signal);
  if (!signal) return promise;
  return new Promise((resolve, reject) => {
    const abort = () => { cleanup(); reject(new BrowserError('ABORTED', '操作已取消')); };
    const cleanup = () => signal.removeEventListener('abort', abort);
    signal.addEventListener('abort', abort, { once: true });
    Promise.resolve(promise).then((value) => { cleanup(); resolve(value); }, (error) => { cleanup(); reject(error); });
  });
}
const sensitive = /token|key|secret|password|auth|code|session/i;
export function redactUrl(raw) {
  try {
    const url = new URL(raw);
    if (url.username) url.username = '***';
    if (url.password) url.password = '***';
    for (const key of [...url.searchParams.keys()]) if (sensitive.test(key)) url.searchParams.set(key, '***');
    if (url.hash) url.hash = '***';
    return url.toString();
  } catch { return String(raw).replace(/\b(token|key|secret|password|auth|code|session)=[^&\s]*/gi, '$1=***'); }
}
export function redactText(value) {
  return String(value).replace(/https?:\/\/[^\s<>"']+/gi, (url) => redactUrl(url));
}
/**
 * Names for the address ranges `blockedRange` can refuse. They are the vocabulary the panel uses
 * to ask a human, so each one names a single range a person can decide about on its own: "allow
 * 192.168/16" is a decision; "allow these two unrelated addresses" is not.
 *
 * `hard` ranges are refused unconditionally: they reach things that are never a testing target
 * (the cloud metadata endpoint, the unspecified address, multicast) or that would make the check
 * itself ambiguous. No consent can turn them on.
 *
 * `private` ranges are the RFC1918 / ULA blocks: legitimate test targets on a LAN, and therefore
 * the only ranges a human may opt into for the lifetime of one Web instance.
 */
export const BLOCKED_RANGES = Object.freeze({
  'ipv4-unspecified': { kind: 'hard', text: '0.0.0.0/8（未指定地址）' },
  'ipv4-link-local': { kind: 'hard', text: '169.254.0.0/16（链路本地 / 云元数据端点）' },
  'ipv4-multicast': { kind: 'hard', text: '224.0.0.0/4 及以上（组播与保留地址）' },
  'ipv4-unresolved': { kind: 'hard', text: '无法识别的地址' },
  'ipv6-unspecified': { kind: 'hard', text: '::（未指定地址）' },
  'ipv6-multicast': { kind: 'hard', text: 'ff00::/8（IPv6 组播）' },
  'ipv6-link-local': { kind: 'hard', text: 'fe80::/10（IPv6 链路本地）' },
  private10: { kind: 'private', text: '10.0.0.0/8（RFC1918 私网）' },
  private172: { kind: 'private', text: '172.16.0.0/12（RFC1918 私网）' },
  private192: { kind: 'private', text: '192.168.0.0/16（RFC1918 私网）' },
  'ipv6-ula': { kind: 'private', text: 'fc00::/7（IPv6 唯一本地地址）' },
});

/**
 * Which BLOCKED_RANGES entry refuses this literal address, or null when it is fine.
 *
 * Split out of the old `blockedAddress(address, allowPrivate)` boolean because the refusal is no
 * longer silent: the Host has to report *which* range matched so the panel can ask about exactly
 * that range. One implementation, so the boolean view and the reported range cannot drift.
 */
export function blockedRange(address) {
  let value = String(address).toLowerCase().replace(/^\[|\]$/g, '');
  if (value.startsWith('::ffff:')) {
    const tail = value.slice(7);
    if (isIP(tail) === 4) value = tail;
    else {
      const parts = tail.split(':');
      if (parts.length === 2) {
        const n = parseInt(parts[0], 16) * 65536 + parseInt(parts[1], 16);
        value = [n >>> 24, (n >>> 16) & 255, (n >>> 8) & 255, n & 255].join('.');
      }
    }
  }
  if (isIP(value) === 4) {
    const [a, b] = value.split('.').map(Number);
    if (a === 0) return 'ipv4-unspecified';
    if (a === 169 && b === 254) return 'ipv4-link-local';
    if (a >= 224) return 'ipv4-multicast';
    if (a === 10) return 'private10';
    if (a === 172 && b >= 16 && b <= 31) return 'private172';
    if (a === 192 && b === 168) return 'private192';
    return null;
  }
  if (isIP(value) === 6) {
    if (value === '::') return 'ipv6-unspecified';
    if (/^ff/i.test(value)) return 'ipv6-multicast';
    if (/^fe[89ab]/i.test(value)) return 'ipv6-link-local';
    if (/^f[cd]/i.test(value)) return 'ipv6-ula';
    return null;
  }
  return 'ipv4-unresolved';
}
/**
 * `blockedRange` as the boolean the rest of Host asks for, honouring the process-wide
 * `allowPrivate` escape hatch (which only ever covered the private ranges).
 */
function blockedAddress(address, allowPrivate) {
  const range = blockedRange(address);
  if (!range) return false;
  return !(allowPrivate && BLOCKED_RANGES[range].kind === 'private');
}
export async function validateTarget(raw, { origins = [], allowPrivate = process.env.DSH_UI_TESTING_ALLOW_PRIVATE === '1', allowedRanges = null, signal, resolve = lookup } = {}) {
  checkAbort(signal);
  let url;
  try { url = new URL(raw); } catch { throw new BrowserError('INVALID_ARGUMENT', '地址不是合法 URL'); }
  if (!['http:', 'https:'].includes(url.protocol)) throw new BrowserError('INVALID_ARGUMENT', '只支持 http/https 地址');
  if (url.username || url.password) throw new BrowserError('INVALID_ARGUMENT', '导航地址不能包含凭据');
  const blockedOrigins = [...origins, process.env.DSH_WEB_URL].filter(Boolean).map((origin) => {
    try { return new URL(origin).origin; } catch { return null; }
  });
  if (blockedOrigins.includes(url.origin)) throw new BrowserError('INVALID_ARGUMENT', '不能导航到 DSH 自身 origin');
  const hostname = url.hostname.replace(/^\[|\]$/g, '');
  let addresses;
  try {
    // `resolve` is an injection point for probes (mixed public/private DNS, zero-dispatch
    // scenarios). Production always uses the real `dns/promises` lookup imported above.
    addresses = isIP(hostname) ? [{ address: hostname }] : await abortable(resolve(hostname, { all: true }), signal);
  } catch (error) {
    if (error instanceof BrowserError) throw error;
    throw new BrowserError('NAV_FAILED', '导航域名解析失败', { url: redactUrl(raw) });
  }
  // Each resolved address is judged on its own range. A name answering with several addresses is
  // only allowed when EVERY answer is allowed: a mixed public/private answer must not slip through
  // on the strength of its public half (the connection may land on the private one).
  const refused = [];
  if (!addresses.length) refused.push('ipv4-unspecified');
  for (const { address } of addresses) {
    const range = blockedRange(address);
    if (!range) continue;
    // Only the PRIVATE ranges can ever be waived. A hard range (metadata endpoint, unspecified,
    // multicast) is refused no matter what the caller passes in — checking `kind` before honouring
    // `allowedRanges` is what keeps a stale or forged grant from opening those.
    if (BLOCKED_RANGES[range].kind === 'private') {
      if (allowedRanges && allowedRanges.has(range)) continue;
      if (allowPrivate) continue;
    }
    if (!refused.includes(range)) refused.push(range);
  }
  if (refused.length) {
    // `ranges` is the machine-readable half of the answer; `consentable` says whether a human may
    // even be asked. A hard range reports as non-consentable so the panel refuses outright
    // instead of offering a button that would have no effect.
    const consentable = refused.filter((range) => BLOCKED_RANGES[range].kind === 'private');
    throw new BrowserError('INVALID_ARGUMENT', '导航目标地址不在允许范围', {
      url: redactUrl(raw),
      ranges: refused,
      rangesText: refused.map((range) => BLOCKED_RANGES[range].text),
      consentable,
    });
  }
  return url.href;
}

/** Minimal cancellable CDP transport. Each settlement removes its timer and abort listener. */
export class Cdp {
  constructor(url) {
    this.url = url; this.nextId = 1; this.pending = new Map(); this.listeners = new Set(); this.closed = false;
  }
  connect({ signal, timeoutMs = 30000 } = {}) {
    checkAbort(signal);
    return new Promise((resolve, reject) => {
      const ws = new WebSocket(this.url);
      this.ws = ws;
      let settled = false;
      const finish = (error) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer); signal?.removeEventListener('abort', abort);
        if (error) { this.close(); reject(error); } else resolve(this);
      };
      const abort = () => finish(new BrowserError('ABORTED', 'CDP 连接已取消'));
      const timer = setTimeout(() => finish(new BrowserError('CDP_TIMEOUT', 'CDP 连接超时')), timeoutMs);
      signal?.addEventListener('abort', abort, { once: true });
      ws.onopen = () => finish();
      ws.onerror = () => finish(new BrowserError('CDP_DISCONNECTED', 'CDP 连接失败'));
      ws.onclose = () => {
        this.closed = true;
        finish(new BrowserError('CDP_DISCONNECTED', 'CDP 连接已关闭'));
        this.rejectPending();
      };
      ws.onmessage = (event) => {
        let message;
        try { message = JSON.parse(event.data); } catch { return; }
        if (message.id !== undefined) {
          const entry = this.pending.get(message.id);
          if (entry) entry.finish(message.error ? new BrowserError('INTERNAL', message.error.message || 'CDP error') : null, message.result);
        } else for (const listener of this.listeners) listener(message);
      };
    });
  }
  send(method, params = {}, { signal, timeoutMs = 30000, sessionId } = {}) {
    if (this.closed) return Promise.reject(new BrowserError('CDP_DISCONNECTED', 'CDP 连接已关闭', { method }));
    if (signal?.aborted) return Promise.reject(new BrowserError('ABORTED', '操作已取消'));
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      const abort = () => finish(new BrowserError('ABORTED', '操作已取消', { method }));
      const finish = (error, value) => {
        if (!this.pending.delete(id)) return;
        clearTimeout(timer); signal?.removeEventListener('abort', abort);
        if (error) reject(error); else resolve(value);
      };
      const timer = setTimeout(() => finish(new BrowserError('CDP_TIMEOUT', 'CDP 超时: ' + method)), timeoutMs);
      this.pending.set(id, { finish, timer, method });
      signal?.addEventListener('abort', abort, { once: true });
      try { this.ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) })); }
      catch {
        finish(new BrowserError('CDP_DISCONNECTED', 'CDP 发送失败'));
        this.close();
      }
    });
  }
  rejectPending() {
    for (const entry of [...this.pending.values()]) entry.finish(new BrowserError('CDP_DISCONNECTED', 'CDP 连接已关闭', { method: entry.method }));
  }
  on(listener) { this.listeners.add(listener); return () => this.listeners.delete(listener); }
  close() { this.closed = true; this.rejectPending(); try { this.ws?.close(); } catch { /* already closed */ } }
}
