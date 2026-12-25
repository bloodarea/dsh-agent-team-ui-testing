    const WEB_DEVTOOLS_LABEL = 'Chrome DevTools';

    function webDevtoolsTarget({ activeView, activeViewId, ui, running, snapshotCurrent }) {
      if (!activeView) return { status: 'empty', message: '当前没有选中的标签页。' };
      if (activeView.id !== activeViewId || !snapshotCurrent || ui?.runtimeId !== activeView.runtimeId) {
        return { status: 'connecting', message: '正在连接当前标签页…' };
      }
      if (!guiCanLoadDevtools()) {
        return { status: 'unavailable', message: '请在运行 DSH 的电脑上通过本机地址打开调试工具。' };
      }
      const devtools = ui.devtools;
      const inspector = running && devtools?.available === true ? validateDevtoolsUrl(devtools.url) : null;
      if (!inspector) return { status: 'unavailable', message: '当前标签页的调试工具暂不可用。' };
      // Chromium's remote inspector adds a second screencast. Its standard DevTools application
      // uses the same page WebSocket and gives the tools the entire iframe.
      const tools = new URL(inspector);
      tools.pathname = '/devtools/devtools_app.html';
      return { status: 'ready', url: tools.href, key: `${ui.runtimeId}:${devtools.pageGeneration}:${tools.href}` };
    }

    function validateDevtoolsCollaborationUrl(raw, directUrl) {
      if (typeof raw !== 'string' || raw.length > 2048) return null;
      try {
        const url = new URL(raw);
        const expected = new URL(directUrl);
        if (url.protocol !== 'http:' || url.hostname !== '127.0.0.1' || !url.port
          || url.origin === expected.origin || !url.href.startsWith(url.origin + '/') || url.hash
          || !/^\/[a-f0-9-]{36}\/devtools\/devtools_app\.html$/.test(url.pathname)
          || url.search !== expected.search) return null;
        return url.href;
      } catch { return null; }
    }

    function WebDevtoolsFrame({ target, context, scope, onReference }) {
      const frame = React.useRef(null);
      const port = React.useRef(null);
      const referenceHandler = React.useRef(onReference);
      referenceHandler.current = onReference;
      const [frontend, setFrontend] = React.useState(null);
      const [connected, setConnected] = React.useState(false);
      React.useEffect(() => {
        const abort = new AbortController();
        if (context.runtimeId && context.documentKey) {
          callHost('devtools/open', { context }, { scope, signal: abort.signal }).then((result) => {
            const url = validateDevtoolsCollaborationUrl(result.url, target.url);
            if (!abort.signal.aborted) setFrontend({ url: url || target.url, collaboration: Boolean(url) });
          }).catch(() => {
            if (!abort.signal.aborted) setFrontend({ url: target.url, collaboration: false });
          });
        } else {
          setFrontend({ url: target.url, collaboration: false });
        }
        return () => {
          abort.abort();
          port.current?.close();
          port.current = null;
        };
      }, [context.runtimeId, context.documentKey, target.url, scope]);
      React.useEffect(() => {
        if (!frontend?.collaboration || connected) return;
        const timeout = window.setTimeout(() => {
          port.current?.close();
          port.current = null;
          setFrontend({ url: target.url, collaboration: false });
        }, 12000);
        return () => window.clearTimeout(timeout);
      }, [frontend, connected, target.url]);
      if (!frontend) return h('div', { className: 'utb-web-devtools-empty', role: 'status' }, '正在连接当前标签页…');
      return h('iframe', { ref: frame, className: 'utb-web-devtools-frame', title: WEB_DEVTOOLS_LABEL,
        src: frontend.url, referrerPolicy: 'no-referrer', sandbox: 'allow-scripts allow-same-origin allow-downloads',
        allow: 'clipboard-write', onLoad: () => {
          if (!frontend.collaboration || !frame.current?.contentWindow) return;
          port.current?.close();
          const channel = new MessageChannel();
          const currentPort = channel.port1;
          port.current = currentPort;
          currentPort.onmessage = ({ data }) => {
            if (port.current !== currentPort) return;
            if (data?.kind === 'ready') setConnected(true);
            if (['element', 'network'].includes(data?.kind)) {
              referenceHandler.current?.(context, data, () => port.current === currentPort);
            }
          };
          frame.current.contentWindow.postMessage({ type: 'dsh-devtools-connect' }, new URL(frontend.url).origin, [channel.port2]);
        } });
    }

    function WebDevtoolsWindow({ anchor, target, onClose, context, scope, scopeEpoch, onReference, cookieConsentAction, status }) {
      return h(FloatingWindow, { label: WEB_DEVTOOLS_LABEL, className: 'utb-web-devtools',
        anchor, autoFocus: true, active: true, minimumClearance: 180,
        headerActions: h('div', { className: 'utb-devtools-header-actions' },
          status && h('span', { role: 'status', className: 'utb-devtools-status' }, status), cookieConsentAction),
        'data-utb-devtools-window': target.status, onClose },
        target.url
          ? h(WebDevtoolsFrame, { key: `${scopeEpoch}:${target.key}:${context?.documentKey || ''}`, target,
            context: context || {}, scope, onReference })
          : h('div', { className: 'utb-web-devtools-empty', role: 'status' }, target.message));
    }
