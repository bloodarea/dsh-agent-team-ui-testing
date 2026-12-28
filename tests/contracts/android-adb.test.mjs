import assert from 'node:assert/strict';
import { mkdtemp, readdir, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { AndroidError, createAdb } from '../../targets/android/adb.js';
import { createAndroidDevices } from '../../targets/android/devices.js';

const BOOT = '54895bf9-9988-441f-98e9-90a773821faf';
const OTHER_BOOT = '68b56ac9-b4a9-4776-b2ff-d91fee7483fb';

function testAdb() {
  const state = {
    entries: new Map([
      ['127.0.0.1:16384', { auth: 'device', transportId: '2', boot: BOOT }],
      ['emulator-5554', { auth: 'device', transportId: '1', boot: BOOT }],
      ['usb-device', { auth: 'device', transportId: '4', boot: OTHER_BOOT }],
      ['usb-unapproved', { auth: 'unauthorized', transportId: '5' }],
    ]),
    pairs: [],
    connects: [],
  };
  return { state, adb: {
    async run(args, options) {
      if (args[0] === 'devices') {
        return Buffer.from('List of devices attached\n' + [...state.entries.entries()]
          .map(([serial, entry]) => `${serial}\t${entry.auth} model:Fixture transport_id:${entry.transportId}`).join('\n'));
      }
      if (args[0] === 'pair') {
        state.pairs.push({ args, input: options.input });
        return Buffer.from('Successfully paired to 192.0.2.90:41101 [guid=fixture]');
      }
      if (args[0] === 'connect') {
        state.connects.push(args[1]);
        state.entries.set(args[1], { auth: 'device', transportId: '9', boot: '43cbeee1-6b30-4529-ab52-f01eb870ed66' });
        return Buffer.from(`connected to ${args[1]}`);
      }
      if (args[2] === 'get-state') {
        assert.equal(args[0], '-t');
        return Buffer.from('device\n');
      }
      assert.fail(`Unexpected ADB operation: ${args[0]}`);
    },
    async shell(serial, args, options) {
      const entry = state.entries.get(serial);
      assert.equal(options.transportId, entry.transportId);
      assert.equal(args[0], 'sh');
      if (!args[2].includes('ro.product.model')) return `${entry.boot}\n`;
      return `${entry.boot}\nFixture\n12\n${serial === 'usb-device' ? 'V14' : ''}\n\n\n\n`;
    },
  } };
}

test('ADB starts executable directly, captures binary output and bounds errors', async (t) => {
  const oldOverride = process.env.DSH_UI_TESTING_ADB;
  process.env.DSH_UI_TESTING_ADB = process.execPath;
  t.after(() => {
    if (oldOverride === undefined) delete process.env.DSH_UI_TESTING_ADB;
    else process.env.DSH_UI_TESTING_ADB = oldOverride;
  });
  const adb = createAdb();
  assert.equal(await adb.resolve(), process.execPath);
  const payload = "a ' \" ; %PATH% $sample &";
  assert.deepEqual(await adb.run(['-e', 'process.stdout.write(Buffer.from([0, 255])); process.stdout.write(process.argv[1])', payload]),
    Buffer.concat([Buffer.from([0, 255]), Buffer.from(payload)]));
  await assert.rejects(adb.run(['-e', 'console.error("fixture-not-found"); process.exitCode = 3']), (error) =>
    error instanceof AndroidError && error.exitCode === 3 && error.stderr.includes('fixture-not-found'));
  await assert.rejects(adb.run(['-e', 'process.stdin.pipe(process.stderr); process.exitCode = 3'], { input: 'fixture-secret\n' }),
    (error) => error instanceof AndroidError && error.exitCode === 3 && error.stderr === undefined && !error.message.includes('fixture-secret'));
  await assert.rejects(adb.run(['-e', 'console.log("excess")'], { maxBytes: 4 }), { code: 'ANDROID_ADB_OUTPUT_LIMIT' });
  await assert.rejects(adb.run(['-e', 'setTimeout(() => {}, 5000)'], { timeoutMs: 50 }), { code: 'ANDROID_ADB_TIMEOUT' });
  const abort = new AbortController();
  const pending = adb.run(['-e', 'setTimeout(() => {}, 5000)'], { signal: abort.signal });
  setTimeout(() => abort.abort(), 50);
  await assert.rejects(pending, { code: 'ANDROID_ABORTED' });
});

test('Android inventory deduplicates aliases and verifies transport incarnation', async () => {
  const { adb, state } = testAdb();
  const service = createAndroidDevices({ adb, dir: tmpdir() });
  const scope = 'android adb inventory fixture';
  const { devices } = await service.list(scope);
  assert.equal(devices.length, 3);
  const emulator = devices.find(({ mode }) => mode === 'emulator');
  assert.deepEqual(emulator.aliases, ['127.0.0.1:16384', 'emulator-5554']);
  assert.equal(emulator.version, '12');
  assert.equal(emulator.transportId, '1');
  assert.equal(await service.verify(emulator), emulator);
  assert.equal((await service.test(scope, { id: emulator.id })).device.physicalId, emulator.physicalId);
  const localScan = await service.scan(scope, { mode: 'emulator', host: '127.0.0.1', port: 16384 });
  assert.deepEqual(localScan.devices.map(({ endpoint, serial }) => [endpoint, serial]), [['127.0.0.1:16384', 'emulator-5554']]);
  assert.equal(devices.find(({ serial }) => serial === 'usb-device').miuiBlocked, true);
  const usb = await service.scan(scope, { mode: 'usb' });
  assert.deepEqual(usb.devices.map(({ serial }) => serial), ['usb-device', 'usb-unapproved']);
  assert.equal(state.connects.length, 0);
  const unauthorized = usb.devices.find(({ auth }) => auth === 'unauthorized');
  await assert.rejects(service.connect(scope, { id: unauthorized.id }), { code: 'ANDROID_DEVICE_UNAUTHORIZED' });
  state.entries.get('emulator-5554').boot = OTHER_BOOT;
  await assert.rejects(service.verify(emulator), { code: 'ANDROID_DEVICE_CHANGED' });
  state.entries.get('emulator-5554').transportId = '11';
  await assert.rejects(service.verify(emulator), { code: 'ANDROID_DEVICE_CHANGED' });
  state.entries.get('emulator-5554').boot = BOOT;
  const newTransport = await service.verify(emulator);
  assert.equal(newTransport.transportId, '11');
  assert.equal(newTransport.id, emulator.id);
  state.entries.delete('emulator-5554');
  const newSerial = await service.verify(newTransport);
  assert.equal(newSerial.serial, '127.0.0.1:16384');
  assert.equal(newSerial.transportId, '2');
});

test('saved profile survives ADB endpoint disappearance without adopting a different boot', async (t) => {
  const dir = await mkdtemp(path.join(tmpdir(), 'android-reconnect-'));
  t.after(() => rm(dir, { recursive: true, force: true }));
  const { adb, state } = testAdb();
  const service = createAndroidDevices({ adb, dir });
  const scope = 'android reconnect fixture';
  const { device } = await service.save(scope, { profile: {
    name: 'Saved Emulator', endpoint: '127.0.0.1:16384', mode: 'emulator', channel: 'adb',
  } });
  assert.equal(device.physicalId, (await service.list(scope)).devices.find(({ mode }) => mode === 'emulator').physicalId);
  const persisted = JSON.parse(await readFile(path.join(dir, (await readdir(dir))[0]), 'utf8'));
  assert.equal(persisted.profiles[0].physicalId, device.physicalId);
  assert.deepEqual(persisted.profiles[0].aliases, ['127.0.0.1:16384', 'emulator-5554']);
  // An ADB server restart commonly drops the loopback endpoint and renumbers transports.
  state.entries.delete('127.0.0.1:16384');
  state.entries.get('emulator-5554').transportId = '21';
  const listed = await service.list(scope);
  assert.equal(listed.devices.filter(({ saved }) => saved).length, 1);
  const saved = listed.devices.find(({ saved: flag }) => flag);
  assert.equal(saved.id, device.id);
  assert.equal(saved.auth, 'authorized');
  assert.equal(saved.transportId, '21');
  assert.equal(saved.serial, 'emulator-5554');
  const refreshed = await service.verify(device);
  assert.equal(refreshed.id, device.id);
  assert.equal(refreshed.transportId, '21');
  await service.remember(scope, refreshed);
  // A different boot reusing the serial is never adopted as the saved device.
  state.entries.get('emulator-5554').boot = OTHER_BOOT;
  state.entries.get('emulator-5554').transportId = '22';
  await assert.rejects(service.verify(refreshed), { code: 'ANDROID_DEVICE_CHANGED' });
});

test('Wi-Fi pair uses stdin and scoped Android profiles deduplicate atomically', async (t) => {
  const dir = await mkdtemp(path.join(tmpdir(), 'android-profiles-'));
  t.after(() => rm(dir, { recursive: true, force: true }));
  const { adb, state } = testAdb();
  const service = createAndroidDevices({ adb, dir });
  const profile = { name: 'Wi-Fi Fixture', mode: 'wifi', endpoint: '192.0.2.90:41102', channel: 'accessibility',
    pairPort: 41101, pairCode: '601234' };
  const first = await service.save('first', { profile });
  assert.equal(first.device.auth, 'offline');
  assert.equal(state.pairs.length, 0);
  const connected = await service.connect('first', { profile });
  assert.equal(connected.device.id, first.device.id);
  assert.equal(connected.device.channel, 'accessibility');
  assert.equal(connected.device.auth, 'authorized');
  assert.deepEqual(state.pairs, [{ args: ['pair', '192.0.2.90:41101'], input: '601234\n' }]);
  assert.deepEqual(state.connects, ['192.0.2.90:41102']);
  assert.ok(!JSON.stringify(connected).includes('601234'));
  const aliasProfiles = await Promise.all(['127.0.0.1:16384', 'emulator-5554'].map((endpoint) =>
    service.save('first', { profile: { mode: 'emulator', endpoint, channel: 'adb' } })));
  assert.equal(aliasProfiles[0].device.id, aliasProfiles[1].device.id);
  const persisted = createAndroidDevices({ adb, dir });
  assert.equal((await persisted.list('first')).devices.filter(({ saved }) => saved).length, 2);
  assert.equal((await persisted.list('second')).devices.filter(({ saved }) => saved).length, 0);
  await persisted.channel('first', { id: first.device.id, channel: 'adb' });
  const renamed = await persisted.save('first', { id: first.device.id,
    profile: { name: 'Renamed Wi-Fi Fixture', mode: 'wifi', endpoint: '192.0.2.90:41102', channel: 'adb' } });
  assert.equal(renamed.device.id, first.device.id);
  assert.equal(renamed.device.name, 'Renamed Wi-Fi Fixture');
  assert.equal(renamed.device.channel, 'adb');
  assert.equal((await persisted.list('first')).devices.filter(({ saved }) => saved).length, 2);
  const [file] = await readdir(dir);
  assert.ok(!JSON.stringify(JSON.parse(await readFile(path.join(dir, file), 'utf8'))).includes('601234'));
  assert.deepEqual(await persisted.remove('first', { id: first.device.id }), { id: first.device.id });
  assert.equal((await persisted.list('first')).devices.filter(({ saved }) => saved).length, 1);
  await assert.rejects(persisted.scan('first', { mode: 'emulator', host: '192.0.2.100' }), { code: 'ANDROID_INVALID_ARGUMENT' });
});
