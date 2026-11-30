import { normalizeCaptureImage } from './spec/reference.js';

const check = (id, status, detail) => ({ id, status, detail });
const result = (status, reason, ...checks) => ({ status, reason, checks });
const errorDetail = (error) => String(error?.message || error).slice(0, 200);

export function openBlenderDiagnostics({ runId, mode, scopeRequest, sideEffects }, {
  getViewport, createDiagnosticViewport, resolveWorkspace, canStart,
}) {
  let viewport;
  let temporary;
  let startup;
  let viewportOnly = false;
  let workspaceKey;
  let generation;
  let connection = 'not-probed';
  let dependency = 'not-probed';
  let bound = false;
  const checksDetail = [];
  const remember = (id, status, detail) => {
    const item = check(id, status, detail);
    checksDetail.push(item);
    return item;
  };
  const current = () => workspaceKey ? viewport.status(workspaceKey) : null;
  const hasTarget = () => Boolean(generation && current()?.connection?.connected
    && current()?.connection?.runtimeGeneration === generation);
  async function command(op, signal) {
    signal.throwIfAborted();
    if (!hasTarget()) throw new Error('Blender 实例已关闭或更换。');
    return viewport.command({ id: `${runId}:${op}`, targetId: runId, generation: 1,
      runtimeGeneration: generation, op, payload: {} }, signal, workspaceKey);
  }

  return {
    hasTarget: () => hasTarget() && (!temporary || viewportOnly || connection === 'ok'),
    async transport(signal) {
      try {
        const workspace = await resolveWorkspace(scopeRequest, signal);
        signal.throwIfAborted();
        if (workspace) {
          workspaceKey = workspace.key;
          viewport = getViewport();
        }
        if (!current()?.connection?.connected && mode === 'start') {
          if (!canStart()) return result('WARN', 'environment-disabled');
          temporary = createDiagnosticViewport();
          viewport = temporary;
          workspaceKey = runId;
          sideEffects.push({ kind: 'blender-test-start', at: Date.now() });
          startup = viewport.start(workspaceKey, signal);
          await startup;
        }
        const transport = current()?.connection;
        if (!transport?.connected) return result('WARN', 'blender-not-running');
        generation = transport.runtimeGeneration;
        const hello = await command('hello', signal);
        connection = 'ok';
        return result('PASS', null, remember('blender-hello', 'pass', `Blender ${hello.version} · ${hello.supportedOps.length} 项运行时操作`));
      } catch (error) {
        const detail = errorDetail(error);
        const id = 'blender-hello';
        if (error.code === 'BLENDER_VERSION_UNSUPPORTED') {
          viewportOnly = error.details?.viewportOnly === true;
          return result('WARN', 'blender-agent-incompatible', remember(id, 'fail', detail));
        }
        if (error.code === 'BLENDER_BUSY') return result('WARN', 'busy', remember(id, 'skip', detail));
        const reason = generation ? 'blender-handshake-failed' : 'blender-start-failed';
        return result('FAIL', reason, remember(id, 'fail', detail));
      }
    },
    async dependency(signal) {
      try {
        const probe = await getViewport().probe(signal);
        signal.throwIfAborted();
        dependency = probe.compatible ? 'ok' : probe.viewportOnly ? 'degraded' : 'failed';
        const detail = `Blender ${probe.version} · ${probe.path}`;
        if (!probe.available) return result('FAIL', 'blender-dependency-unavailable', check('blender-version', 'fail', detail));
        const version = check('blender-version', 'pass', detail);
        if (!probe.compatible) {
          return result('WARN', 'blender-agent-incompatible', version,
            check('blender-agent-version', 'fail', `Agent 工具要求 Blender ${probe.baseline} 或更新版本`));
        }
        return result('PASS', null, version);
      } catch (error) {
        if (!signal.aborted) dependency = 'failed';
        return result('FAIL', 'blender-dependency-unavailable', check('blender-version', 'fail', errorDetail(error)));
      }
    },
    async target(signal) {
      bound = hasTarget();
      if (!bound) return result('WARN', 'no-bound-target');
      const id = temporary ? 'blender-frame' : 'blender-view';
      if (!temporary && connection !== 'ok') return result('WARN', 'blender-handshake-failed', remember(id, 'skip', '需要先完成 Blender 工具握手。'));
      try {
        const observed = temporary
          ? await viewport.frame({ size: [320, 240], input: [] }, signal, workspaceKey)
          : await command('view.get', signal);
        signal.throwIfAborted();
        if (!hasTarget() || (temporary ? !observed?.png : observed?.viewAvailable !== true)) {
          throw new Error('当前实例没有返回可验证的视口数据。');
        }
        if (temporary && !normalizeCaptureImage(observed.png).pixels.some((value, index) => index % 4 !== 3 && value > 0)) {
          throw new Error('Blender 默认测试场景返回了全黑画面。');
        }
        if (temporary) connection = 'ok';
        return result('PASS', null, remember(id, 'pass', temporary ? `320 × 240 PNG · ${observed.png.length} 字节` : '已读回当前工作区的视口几何。'));
      } catch (error) {
        return result('FAIL', 'blender-view-unavailable', remember(id, 'fail', errorDetail(error)));
      }
    },
    axes() {
      return {
        support: 'supported', enabled: 'true', dependency, connection,
        target: bound ? 'bound' : 'unbound',
        capability: checksDetail.some(item => item.status === 'pass') ? 'partial' : 'not-probed',
        checks: Object.fromEntries(checksDetail.map(item => [item.id, item.status])), checksDetail,
      };
    },
    async dispose() {
      if (!temporary) return;
      await startup?.catch(() => {});
      await temporary.dispose();
      sideEffects.push({ kind: 'blender-test-stop', at: Date.now() });
    },
  };
}
