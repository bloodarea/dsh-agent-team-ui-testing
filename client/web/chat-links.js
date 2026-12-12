    const CHAT_LINK_ADDRESS = 'dsh-resource://ui-testing/chat-link';

    function chatWebUrl(href) {
      if (typeof href !== 'string' || !/^https?:\/\//i.test(href)) return null;
      try {
        const url = new URL(href);
        if (url.origin === window.location.origin || url.username || url.password) return null;
        return url.href;
      } catch { return null; }
    }

    function registerChatWebLinks(ctx) {
      if (typeof ctx.inject !== 'function') return;
      ctx.inject(['sidebarRight', 'sidebarRightTabs'], (sub) => {
        const sidebar = sub.sidebarRight;
        if (typeof sub.effect !== 'function' || typeof sidebar?.mounted?.subscribe !== 'function'
            || typeof sidebar.openResource !== 'function') return;

        sub.effect(() => {
          let sessionId;
          let webReady = false;
          let request = null;

          function refresh() {
            const current = sidebar.mounted.getSnapshot();
            if (current !== sessionId) {
              sessionId = current;
              webReady = false;
              request?.abort();
              request = null;
            }
            if (!current || request || document.visibilityState === 'hidden') return;
            const controller = new AbortController();
            request = controller;
            getHostConfig(scopeSnapshot('session', current, '', false), 'panel', controller.signal)
              .then(({ resolved }) => {
                if (request !== controller) return;
                webReady = resolved?.source?.sessionId === current && resolved.environment === 'web';
              }, () => {
                if (request === controller) webReady = false;
              }).finally(() => {
                if (request === controller) request = null;
              });
          }

          function onConfigChanged() {
            webReady = false;
            request?.abort();
            request = null;
            refresh();
          }

          // The Host renders HTTP(S) Markdown links as anchors. Scope the listener to the
          // main conversation and leave modifier clicks, file buttons and other panels alone.
          function onClick(event) {
            if (!webReady || !sessionId || sessionId !== sidebar.mounted.getSnapshot()
                || !event.isTrusted || event.defaultPrevented || event.button !== 0
                || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
            const anchor = event.target?.closest?.('a[href]');
            if (!anchor?.closest('[data-chat-flow]') || anchor.closest('[data-sidebar-right-session]')
                || anchor.hasAttribute('download')) return;
            const url = chatWebUrl(anchor.getAttribute('href'));
            if (!url) return;
            try {
              sidebar.openResource(CHAT_LINK_ADDRESS, { kind: KIND, params: { url, sessionId } });
            } catch { return; }
            event.preventDefault();
            event.stopPropagation();
          }

          const unsubscribe = sidebar.mounted.subscribe(refresh);
          const timer = window.setInterval(refresh, 1000);
          hostConfigBus.listeners.add(onConfigChanged);
          document.addEventListener('visibilitychange', refresh);
          document.addEventListener('click', onClick, true);
          refresh();
          return () => {
            request?.abort();
            request = null;
            unsubscribe();
            window.clearInterval(timer);
            hostConfigBus.listeners.delete(onConfigChanged);
            document.removeEventListener('visibilitychange', refresh);
            document.removeEventListener('click', onClick, true);
          };
        }, 'ui-testing: open chat Web links');
      });
    }

    const openedChatNavigations = new WeakSet();
    function useChatWebNavigation(navigation, sessionId, canNavigate, submit) {
      const submitRef = React.useRef(submit);
      submitRef.current = submit;
      const url = navigation?.address === CHAT_LINK_ADDRESS && navigation.revision > 0
        && navigation.params?.sessionId === sessionId ? chatWebUrl(navigation.params.url) : null;
      React.useEffect(() => {
        if (!canNavigate || !url || openedChatNavigations.has(navigation)) return;
        openedChatNavigations.add(navigation);
        submitRef.current(undefined, url);
      }, [navigation, url, canNavigate]);
      return Boolean(!canNavigate && url && !openedChatNavigations.has(navigation));
    }
