import { lstatSync, realpathSync } from 'node:fs';
import { isAbsolute, relative, resolve, sep } from 'node:path';

const IMAGE_DESCRIPTIONS = {
  browser_screenshot: '网页截图',
  browser_vision_image: '静态视觉证据',
  browser_vision_compare: '视觉差异图',
};

function evidenceFile(tool, value) {
  if (tool === 'browser_network_evidence') {
    const file = value?.file;
    if (value?.ok !== true || value.action !== 'export' || file?.pathKind !== 'persist') return null;
    return { path: file.relativePath, description: file.format === 'har' ? '网络证据（HAR）' : '网络证据（JSONL）' };
  }
  if (!Object.hasOwn(IMAGE_DESCRIPTIONS, tool)) return null;
  const file = tool === 'browser_screenshot' ? value?.capture?.file : value?.file;
  if (file?.persistence !== 'persistent' || file.ephemeral !== false || file.pathKind !== 'relative') return null;
  return { path: file.path, description: IMAGE_DESCRIPTIONS[tool], rootSource: file.root };
}

function isInside(root, path) {
  const name = relative(root, path);
  return name !== '' && name !== '..' && !name.startsWith('..' + sep) && !isAbsolute(name);
}

/** Publish only persistent, workspace-owned files after DSH accepts the tool result. */
export function createEvidenceDeliverables(ctx, { agents, rootFor, log }) {
  const pending = new WeakMap();
  if (typeof ctx.on !== 'function') return () => {};

  function turnOf(session) {
    const boundary = agents()?.turnBoundaryOf?.(session);
    return boundary?.openTurnStartSeq != null && Number.isSafeInteger(boundary.lastTurn) && boundary.lastTurn > 0
      ? boundary.lastTurn : null;
  }

  ctx.on('tools/result', (exec, result) => {
    const delivery = pending.get(exec);
    if (!delivery) return;
    pending.delete(exec);
    if (result.isError || exec.signal?.aborted) return;
    const { session, turn, path, description } = delivery;
    try {
      if (turnOf(session) !== turn || !lstatSync(path).isFile()) return;
      session.append('deliverables/presented', { turn, callId: exec.callId, files: [{ path, description }] });
    } catch (error) {
      log('ui-testing: evidence delivery unavailable: ' + (error?.code || error?.name || 'unknown'));
    }
  });

  return (exec, tool, value) => {
    const file = evidenceFile(tool, value);
    const session = exec?.agent?.session;
    const cwd = session?.header?.cwd;
    if (typeof file?.path !== 'string' || !file.path || isAbsolute(file.path)
        || typeof cwd !== 'string' || !isAbsolute(cwd) || typeof exec.callId !== 'string'
        || typeof session.append !== 'function' || exec.signal?.aborted) return;
    try {
      const turn = turnOf(session);
      if (turn === null) return;
      const { root, source } = rootFor(exec);
      if (typeof root !== 'string' || !isAbsolute(root) || (file.rootSource && file.rootSource !== source)) return;
      const candidate = resolve(root, file.path);
      if (!isInside(root, candidate) || !lstatSync(candidate).isFile()) return;
      const path = realpathSync(candidate);
      if (!isInside(realpathSync(root), path) || !isInside(realpathSync(cwd), path)) return;
      pending.set(exec, { session, turn, path, description: file.description });
    } catch (error) {
      log('ui-testing: evidence delivery unavailable: ' + (error?.code || error?.name || 'unknown'));
    }
  };
}
