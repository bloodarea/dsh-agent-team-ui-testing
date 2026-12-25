// Served next to the exact Chromium DevTools modules for the current local browser version.
import * as SDK from './core/sdk/sdk.js';
import * as UI from './ui/legacy/legacy.js';

let channel;
const BODY_LIMIT = 64 * 1024;
const nodeType = SDK.DOMModel.DOMNode;
const requestType = SDK.NetworkRequest.NetworkRequest;
UI.ContextMenu.registerProvider({
  contextTypes: () => [nodeType, requestType],
  loadProvider: async () => ({
    appendApplicableItems(event, menu, item) {
      if (!channel || !event.isTrusted) return;
      let reference;
      if (item instanceof nodeType && item.nodeType() === Node.ELEMENT_NODE) {
        const model = item.domModel();
        // References use the page's main-document locator syntax and root CDP connection.
        if (model.target() !== SDK.TargetManager.TargetManager.instance().primaryPageTarget()
          || item.ownerDocument !== model.existingDocument()) return;
        reference = { kind: 'element', backendNodeId: item.backendNodeId() };
      } else if (item instanceof requestType) {
        let url;
        try { url = new URL(item.url()); } catch { return; }
        if (!['http:', 'https:'].includes(url.protocol)) return;
        const currentChannel = channel;
        menu.headerSection().appendItem('发送到聊天框', () => { void sendNetworkRequest(item, currentChannel); });
        return;
      } else {
        return;
      }
      const currentChannel = channel;
      menu.headerSection().appendItem('发送到聊天框', () => {
        if (currentChannel === channel) currentChannel.postMessage(reference);
      });
    },
  }),
});

async function sendNetworkRequest(item, currentChannel) {
  const request = {
    kind: 'network', method: item.requestMethod, url: item.url(), status: item.statusCode,
    statusText: item.statusText, protocol: item.protocol, remoteAddress: item.remoteAddress(),
    requestHeaders: captureHeaders(item.requestHeaders()), responseHeaders: captureHeaders(item.responseHeaders),
    timing: item.timing, durationMs: item.duration * 1000, latencyMs: item.latency * 1000,
    initiator: captureInitiator(item.initiator()),
    cookies: {
      sent: captureCookies(item.includedRequestCookies().map(({ cookie }) => ({ cookie }))),
      received: captureCookies(item.responseCookies.map((cookie) => ({ cookie }))),
      blockedRequest: captureCookies(item.blockedRequestCookies()),
      blockedResponse: captureCookies(item.blockedResponseCookies()),
    },
  };
  const [requestBody, responseBody] = await Promise.all([
    captureBody(async () => item.requestFormData()),
    captureBody(async () => {
      const data = await item.requestContentData();
      if (typeof data?.error === 'string') return null;
      return data?.isTextContent === false ? { omitted: 'binary' } : data?.text;
    }),
  ]);
  if (!currentChannel || channel !== currentChannel) return;
  currentChannel.postMessage({ ...request, requestBody, responseBody });
}

async function captureBody(read) {
  let timeout;
  try {
    const result = await Promise.race([read(), new Promise((resolve) => {
      timeout = window.setTimeout(() => resolve({ pending: true }), 3500);
    })]);
    if (result?.pending) return { state: 'unavailable', reason: 'pending' };
    if (result?.omitted) return { state: 'omitted', reason: result.omitted };
    if (typeof result !== 'string') return { state: 'unavailable' };
    return result.length > BODY_LIMIT ? { state: 'omitted', reason: 'size-limit' } : { state: 'captured', text: result };
  } catch { return { state: 'unavailable' }; }
  finally { window.clearTimeout(timeout); }
}

function captureHeaders(source) {
  return {
    truncated: source.length > 128 || source.some(({ value }) => value.length > 8192),
    items: source.slice(0, 128).map(({ name, value }) => ({ name,
      value: /^(?:cookie|set-cookie|authorization|proxy-authorization)$/i.test(name) ? '***' : value.slice(0, 8192),
    })),
  };
}

function captureCookies(source) {
  return source.slice(0, 128).map(({ cookie, blockedReasons }) => ({
    ...(cookie && { name: cookie.name(), domain: cookie.domain(), path: cookie.path(),
      httpOnly: cookie.httpOnly(), secure: cookie.secure(), sameSite: cookie.sameSite(), expires: cookie.expires() }),
    ...(blockedReasons && { blockedReasons }),
  }));
}

function captureInitiator(initiator) {
  if (!initiator) return null;
  const stack = [];
  let current = initiator.stack;
  for (let depth = 0; current && depth < 8 && stack.length < 32; depth += 1, current = current.parent) {
    stack.push(...current.callFrames.slice(0, 32 - stack.length).map(({ functionName, url, lineNumber, columnNumber }) => (
      { functionName, url, lineNumber, columnNumber }
    )));
  }
  return { type: initiator.type, url: initiator.url, lineNumber: initiator.lineNumber, columnNumber: initiator.columnNumber, stack };
}

window.addEventListener('message', (event) => {
  if (event.source !== window.parent || event.data?.type !== 'dsh-devtools-connect' || !event.ports[0]) return;
  channel?.close();
  channel = event.ports[0];
  channel.postMessage({ kind: 'ready' });
});
