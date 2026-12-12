/**
 * GUI admission compatibility across host contracts (`docs/web/debug-panel.md`).
 *
 * DSH 0.3.0 moved admission into the WebServer: a route handler receives the admitted `PeerScope`
 * as its third argument, `connection.requestRejection` no longer exists, and
 * `connection.browserPeer` became the trusted in-process peer rather than the GUI page's identity.
 * A plugin that still required `requestRejection` therefore answered every panel request with
 * 401 `[UNSUPPORTED]`, which is what the panel and the settings page showed on 0.3.0-rc.1.
 *
 * This scenario drives the plugin's real HTTP handler through the acceptance harness (no Chromium
 * needed: `/config` is the public control plane) and asserts both host shapes:
 *   0.3.0 — owner Peer admits, a non-owner Peer is forbidden, no Peer fails closed;
 *   0.2.x — no Peer still falls back to the legacy `requestRejection` gate.
 *
 * Run: node tests/acceptance/host-gate-compat.mjs
 */
import { createFakeConnectionService, createHarness } from './harness.mjs';

const results = [];
function check(label, ok, evidence) {
  results.push({ label, ok, evidence });
  console.log(`${ok ? 'PASS' : 'FAIL'} ${label}`);
  if (!ok) console.log('  evidence: ' + JSON.stringify(evidence));
}

const CONFIG = '/plugins/ui-testing/config';
// The debug panel reads its own scoped snapshot (settings page uses the legacy/unscoped view), and
// the scoped gate is a separate branch: it must be covered explicitly or the panel stays broken.
const SCOPED = { 'x-ui-testing-scope-version': '1', 'x-ui-testing-session-id': 'sid-a' };
const OWNER = { id: 'peer-gui-owner', principal: { kind: 'owner' } };
const STRANGER = { id: 'peer-stranger', principal: { kind: 'other' } };

/** One harness per host shape: built, driven, disposed. */
async function withHarness(options, drive) {
  const harness = await createHarness(options);
  try {
    return await drive(harness);
  } finally {
    await harness.dispose();
  }
}

const ownerConfig = await withHarness(
  { name: 'compat-0.3.0-owner', connection: createFakeConnectionService({ legacy: false }), peer: OWNER },
  (harness) => harness.request({ method: 'GET', path: CONFIG }),
);
check('0.3.0：无 requestRejection 时 owner Peer 放行 /config（面板能读到宿主配置）',
  ownerConfig.statusCode === 200 && ownerConfig.json?.ok !== false,
  { status: ownerConfig.statusCode, body: ownerConfig.json });

const strangerConfig = await withHarness(
  { name: 'compat-0.3.0-stranger', connection: createFakeConnectionService({ legacy: false }), peer: STRANGER },
  (harness) => harness.request({ method: 'GET', path: CONFIG }),
);
check('0.3.0：非 owner Peer → 403 拒绝（码沿用旧闸的 UNSUPPORTED）',
  strangerConfig.statusCode === 403,
  { status: strangerConfig.statusCode, code: strangerConfig.json?.code, body: strangerConfig.json });

const peerlessConfig = await withHarness(
  { name: 'compat-0.3.0-peerless', connection: createFakeConnectionService({ legacy: false }) },
  (harness) => harness.request({ method: 'GET', path: CONFIG }),
);
check('0.3.0：既无 Peer 也无 requestRejection → 401 fail closed',
  peerlessConfig.statusCode === 401,
  { status: peerlessConfig.statusCode, body: peerlessConfig.json });

const legacyConfig = await withHarness(
  { name: 'compat-0.2.x-legacy', connection: createFakeConnectionService({ rejection: undefined }) },
  (harness) => harness.request({ method: 'GET', path: CONFIG }),
);
check('0.2.x：旧宿主（有 requestRejection、无 Peer）仍按旧闸放行',
  legacyConfig.statusCode === 200,
  { status: legacyConfig.statusCode, body: legacyConfig.json });

const legacyDenied = await withHarness(
  { name: 'compat-0.2.x-denied', connection: createFakeConnectionService({ rejection: 401 }) },
  (harness) => harness.request({ method: 'GET', path: CONFIG }),
);
check('0.2.x：requestRejection=401 仍被拒（旧契约没退步）',
  legacyDenied.statusCode === 401,
  { status: legacyDenied.statusCode, body: legacyDenied.json });

/* The panel's own read is scoped, and the scoped gate is a separate branch in index.js: a Peer fix
 * that only covers the legacy gate leaves exactly the symptom this scenario exists for. */
const scopedOwner = await withHarness(
  { name: 'compat-scoped-owner', connection: createFakeConnectionService({ legacy: false }), peer: OWNER },
  (harness) => harness.request({ method: 'GET', path: CONFIG, headers: SCOPED }),
);
check('0.3.0：scoped（面板路径）owner Peer 放行 /config',
  scopedOwner.statusCode === 200,
  { status: scopedOwner.statusCode, body: scopedOwner.json });

const scopedStranger = await withHarness(
  { name: 'compat-scoped-stranger', connection: createFakeConnectionService({ legacy: false }), peer: STRANGER },
  (harness) => harness.request({ method: 'GET', path: CONFIG, headers: SCOPED }),
);
check('0.3.0：scoped 非 owner Peer → 403 拒绝',
  scopedStranger.statusCode === 403,
  { status: scopedStranger.statusCode, body: scopedStranger.json });

const scopedPeerless = await withHarness(
  { name: 'compat-scoped-peerless', connection: createFakeConnectionService({ legacy: false }) },
  (harness) => harness.request({ method: 'GET', path: CONFIG, headers: SCOPED }),
);
check('0.3.0：scoped 既无 Peer 也无 requestRejection → 401 fail closed',
  scopedPeerless.statusCode === 401,
  { status: scopedPeerless.statusCode, body: scopedPeerless.json });

const failed = results.filter((item) => !item.ok);
console.log('\nhost-gate-compat: ' + (results.length - failed.length) + '/' + results.length + ' PASS');
if (failed.length) process.exit(1);