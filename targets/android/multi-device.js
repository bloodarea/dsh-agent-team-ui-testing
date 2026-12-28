import { setTimeout as sleep } from 'node:timers/promises';
import { AndroidError } from './adb.js';

export function recordDevice(scope, tab, kind) {
  if (!scope) return;
  const events = scope.deviceHistory ??= [];
  events.push({ at: Date.now(), kind, tabId: tab.id, generation: tab.generation, deviceId: tab.device?.id ?? null });
  if (events.length > 128) events.shift();
  if (kind === 'connected' || kind === 'reconnected' || kind === 'takeover') tab.observedOnline = true;
}

export function observeDevices(scope, listed, identityOf) {
  for (const tab of scope.tabs.values()) {
    if (!tab.device) continue;
    const online = listed.some(d => d.auth === 'authorized' && identityOf(d) === identityOf(tab.device)
      && d.transportId === tab.device.transportId);
    if (tab.observedOnline !== undefined && online !== tab.observedOnline) {
      recordDevice(scope, tab, online ? 'reconnected' : 'disconnected');
    }
    tab.observedOnline = online;
  }
}

export async function deviceOverview(action, args, { scope, context, devices, adb, lifecycle, check, identityOf, bindings }) {
  if (action === 'device.history') return { events: structuredClone(scope.deviceHistory ?? []) };
  const timeout = args.timeoutMs ?? 15000;
  if (!Number.isInteger(timeout) || timeout < 1 || timeout > 120000 ||
    (args.mode !== undefined && !['usb', 'wifi', 'emulator'].includes(args.mode)) ||
    (args.bootCompleted !== undefined && typeof args.bootCompleted !== 'boolean')) {
    throw new AndroidError('INVALID_ARGUMENT', '设备等待条件无效');
  }
  const deadline = AbortSignal.timeout(timeout);
  const signal = AbortSignal.any([deadline, lifecycle.signal, context.signal].filter(Boolean));
  let attempts = 0;
  try {
    for (;;) {
      check(context);
      signal.throwIfAborted();
      attempts++;
      const { devices: listed } = await devices.list(scope.workspaceKey, signal);
      check(context);
      signal.throwIfAborted();
      observeDevices(scope, listed, identityOf);
      if (action === 'device.summary') {
        const inventory = [...listed];
        for (const { device } of scope.tabs.values()) {
          if (device && !listed.some(d => identityOf(d) === identityOf(device) || d.id === device.id)) {
            inventory.push({ ...device, auth: 'offline', transportId: null });
          }
        }
        const rows = inventory.map(device => {
          const bound = bindings.get(identityOf(device)) ?? [...scope.tabs.values()].find(tab => tab.device?.id === device.id);
          const local = bound && scope.tabs.has(bound.id) ? bound : null;
          const needsReconnect = !!local && local.device.transportId !== device.transportId;
          return { id: device.id, mode: device.mode, auth: device.auth, available: device.auth === 'authorized' && (!bound || !!local) && !needsReconnect,
            bound: !!bound, tabId: local?.id ?? null, generation: local?.generation ?? null,
            needsReconnect,
            readOnly: !!local && scope.readOnly?.get(context.actorSessionId) === local.id };
        });
        return { total: rows.length, available: rows.filter(d => d.available).length, devices: rows };
      }
      for (const device of listed) {
        if (device.auth !== 'authorized' || (args.id !== undefined && args.id !== device.id) ||
          (args.mode !== undefined && args.mode !== device.mode)) continue;
        if (args.bootCompleted) {
          if (!device.transportId) continue;
          const boot = await adb.shell(device.serial, ['getprop', 'sys.boot_completed'], { transportId: device.transportId, signal });
          check(context);
          signal.throwIfAborted();
          if (boot.trim() !== '1') continue;
        }
        return { ready: true, timedOut: false, attempts, device };
      }
      await sleep(400, undefined, { signal });
    }
  } catch (error) {
    check(context);
    if (deadline.aborted && action === 'device.wait') return { ready: false, timedOut: true, attempts };
    throw error;
  }
}
