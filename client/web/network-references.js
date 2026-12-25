    const NETWORK_REF_SOURCE = 'ui-network-request';
    const NETWORK_REF_PREFIX = '[Chrome DevTools 网络请求]\n';
    const NETWORK_REF_END = '\n[/Chrome DevTools 网络请求]';
    let networkReferenceRegistered = false;

    function networkReferenceLabel(request) {
      const url = new URL(request.url);
      const label = `${request.method} ${url.host}${url.pathname}${request.status ? ` · ${request.status}` : ''}`;
      return label.length <= 68 ? label : label.slice(0, 67) + '…';
    }

    function networkReferenceText(request) {
      return NETWORK_REF_PREFIX + JSON.stringify(request, null, 2) + NETWORK_REF_END;
    }

    function insertNetworkReference(sessionId, request) {
      if (!networkReferenceRegistered) return { ok: false, reason: 'unavailable' };
      const label = networkReferenceLabel(request);
      return appendComposerReference(sessionId, { source: NETWORK_REF_SOURCE,
        ref: elementRefEncode(request), label, clipboardText: '@' + label });
    }

    function networkReferenceMatch(text, from) {
      const start = text.indexOf(NETWORK_REF_PREFIX, from);
      if (start < 0) return undefined;
      const suffix = text.indexOf(NETWORK_REF_END, start + NETWORK_REF_PREFIX.length);
      if (suffix < 0) return undefined;
      try {
        const request = JSON.parse(text.slice(start + NETWORK_REF_PREFIX.length, suffix));
        return { id: NETWORK_REF_SOURCE, start, end: suffix + NETWORK_REF_END.length,
          data: { label: networkReferenceLabel(request) } };
      } catch { return undefined; }
    }

    function NetworkReferenceTextNode({ raw, node }) {
      return h('details', { className: 'utb-network-reference' },
        h('summary', null, node.data.label), h('pre', null, raw));
    }

    function registerNetworkReference(ctx) {
      function registerSource(host) {
        if (networkReferenceRegistered) return;
        const triggers = host.get('inputTriggers');
        if (!triggers?.registerSource) return;
        const dispose = triggers.registerSource({
          name: NETWORK_REF_SOURCE, trigger: '@',
          async candidates() { return []; },
          onPick() { return undefined; },
          codec: {
            clipboardText(ref) {
              const request = elementRefDecode(ref);
              return request ? '@' + networkReferenceLabel(request) : ref;
            },
            async serialize(ref) {
              const request = elementRefDecode(ref);
              if (!request) throw new Error('无法读取网络请求引用');
              return networkReferenceText(request);
            },
          },
        });
        networkReferenceRegistered = true;
        ctx.effect(() => () => { networkReferenceRegistered = false; dispose(); }, 'ui-testing: network request reference');
      }
      let transcriptRegistered = false;
      function registerTranscript(host) {
        if (transcriptRegistered) return;
        const userText = host.get('uiConversation')?.userText;
        if (!userText?.register) return;
        const dispose = userText.register({ id: NETWORK_REF_SOURCE, order: 20, match: networkReferenceMatch });
        transcriptRegistered = true;
        ctx.effect(() => dispose, 'ui-testing: network request transcript');
      }
      ctx.slots.inject('conversation.user.text.node', function* () {
        yield ctx.slots.register({ name: 'conversation.user.text.node', key: NETWORK_REF_SOURCE, priority: 100 }, NetworkReferenceTextNode);
      });
      for (const [service, register] of [['inputTriggers', registerSource], ['uiConversation', registerTranscript]]) {
        try { ctx.inject([service], register); } catch { /* immediate registration below */ }
        try { register(ctx); } catch { /* service not available */ }
      }
    }
