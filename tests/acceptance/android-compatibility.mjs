import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createAdb } from '../../targets/android/adb.js';
import { foregroundEvidence } from '../../targets/android/operation-evidence.js';
import { run as sdk } from '../../targets/android/app-sdk.js';
import { run as network } from '../../targets/android/network.js';

const packageName = 'org.example.debug';
const foreground = { package: packageName, pid: 123 };
const resumed = `topResumedActivity=ActivityRecord{123 u10 ${packageName}/.Main t7}`;

for (const controller of ['com.android.packageinstaller', 'com.google.android.permissioncontroller', 'com.vendor.permissions']) {
  test(`permission window isolates the background SDK (${controller})`, async () => {
    const state = foregroundEvidence(resumed, `mCurrentFocus=Window{cafe u10 ${controller}/.GrantPermissionsActivity}`);
    assert.equal(state.package, controller);
    assert.equal(state.permission, controller !== 'com.vendor.permissions');
    assert.match(state.resumedComponent, /^org\.example\.debug\//);
    const env = { execute: async () => ({ ...state, pid: 456 }), shell: () => assert.fail('background SDK was queried') };
    await assert.rejects(sdk('sdk.capabilities', { packageName }, env), { code: 'ANDROID_SDK_STALE' });
  });
}

for (const [name, reply] of [
  ['no provider', 'Result: null'],
  ['denied', 'SecurityException: Permission Denial'],
  ['tree only', `Result: Bundle[{dsh=${Buffer.from(JSON.stringify({ packageName, pid: 123, instanceId: 'a', groups: ['tree'] })).toString('base64url')}}]`],
]) {
  test(`missing SDK groups cannot start collection (${name})`, async () => {
    const actions = [];
    const env = { tab: {}, context: { sessionId: 'agent' }, execute: async () => foreground,
      shell: async args => {
        actions.push(JSON.parse(Buffer.from(args.at(-1), 'base64url')).action);
        return reply;
      } };
    for (const action of ['sdk.runtime.catalog', 'sdk.resource.snapshot']) {
      await assert.rejects(sdk(action, { packageName }, env), { code: 'ANDROID_SDK_UNAVAILABLE' });
    }
    const result = await network('http.start', { package: packageName }, env);
    assert.equal(result.active, false);
    assert.equal(result.coverage, 'no-request-source');
    assert.deepEqual(actions, ['capabilities', 'capabilities', 'capabilities']);
  });
}

// Never select an arbitrary connected device. Live checks require an explicit per-device contract.
const matrix = process.env.DSH_ANDROID_MATRIX;
test('live Android compatibility profiles', { skip: matrix === undefined && 'DSH_ANDROID_MATRIX not provided' }, async t => {
  const profiles = JSON.parse(matrix);
  assert.ok(Array.isArray(profiles) && profiles.length > 0);
  const adb = createAdb();
  for (const [index, { serial, api, abi, manufacturer, user, shellUid, focusedPackage }] of profiles.entries()) {
    await t.test(`profile ${index + 1}`, async () => {
      assert.ok(typeof serial === 'string' && serial.trim());
      const read = async (...args) => (await adb.shell(serial, args, { timeoutMs: 10000 })).trim();
      const observed = {
        api: await read('getprop', 'ro.build.version.sdk'),
        abi: await read('getprop', 'ro.product.cpu.abi'),
        manufacturer: await read('getprop', 'ro.product.manufacturer'),
        user: await read('am', 'get-current-user'),
        shellUid: await read('id', '-u'),
      };
      assert.match(observed.api, /^\d+$/);
      assert.match(observed.user, /^\d+$/);
      assert.match(observed.shellUid, /^\d+$/);
      assert.ok(observed.abi && observed.manufacturer);
      assert.deepEqual(observed, { api, abi, manufacturer, user, shellUid });
      const state = foregroundEvidence('', await read('dumpsys', 'window', 'windows'));
      assert.ok(state.windowId && state.focusedComponent);
      assert.equal(state.package, focusedPackage);
      assert.equal(await read('am', 'get-current-user'), user);
    });
  }
});
