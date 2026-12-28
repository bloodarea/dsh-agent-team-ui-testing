      function annotTimedSignal(base, ms) {
        const controller = new AbortController();
        const cancel = () => controller.abort();
        base.addEventListener('abort', cancel, { once: true });
        const timer = window.setTimeout(() => controller.abort(new DOMException('标注请求超时', 'TimeoutError')), ms);
        // A suspended transport may never settle, even after abort. Release the queue independently.
        const interrupted = new Promise((_, reject) => controller.signal.addEventListener('abort',
          () => reject(controller.signal.reason), { once: true }));
        return { cancel, async run(request) {
          try { return await Promise.race([request(controller.signal), interrupted]); }
          finally {
            window.clearTimeout(timer);
            base.removeEventListener('abort', cancel);
          }
        } };
      }

      function changeFit(checked) {
        if (annotRef.current.on) return; // size-bar controls are disabled in annotation mode
        fitRef.current = checked;
        setFit(checked);
        clearZoomIntent();
        resetZoomAnchor();
        if (checked) {
          viewDirtyRef.current.scale = null;
          syncViewDrafts();
          return;
        }
        // Unchecking fit is a display-preference change only: the input falls back to the
        // shared Host ratio (or the local fit ratio on an old Host) without publishing.
        const view = viewRef.current;
        const percent = view
          ? Math.round(clampNumber(Number(view.scale) * 100, VIEW_LIMITS.scalePercent[0], VIEW_LIMITS.scalePercent[1]))
          : Math.round(fitScale * 100);
        viewDirtyRef.current.scale = null;
        setZoom(String(percent));
      }
      const androidAppendRef = React.useRef(null);
      androidAppendRef.current = pickAppendToChat;
      const androidBackend = React.useMemo(() => {
        const scope = sessionScope;
        async function binary(path, options) {
          const response = await fetch(HOST_BASE + path, { method: 'POST', credentials: 'same-origin',
            ...options, headers: { ...scopeHeaders(scope), ...options.headers } });
          if (!response.ok) {
            const detail = await response.json().catch(() => ({}));
            throw Object.assign(new Error(detail.error || 'Android 请求失败（HTTP ' + response.status + '）'), { code: detail.code });
          }
          return response;
        }
        return {
          available: Boolean(scope),
          request(action, args = {}, signal) {
            return callHost('android/command', { action, args }, { scope, signal });
          },
          video(args, signal) {
            return binary('/android/video', { headers: { 'content-type': 'application/json' }, body: JSON.stringify(args), signal });
          },
          async frame(args, signal) {
            const response = await binary('/android/frame', { headers: { 'content-type': 'application/json' },
              body: JSON.stringify(args), signal });
            const headerNumber = name => {
              const value = response.headers.get('X-Android-' + name);
              return value == null ? null : Number(value);
            };
            const width = headerNumber('Width');
            const height = headerNumber('Height');
            if (!(width > 0 && height > 0)) throw new Error('Android 帧缺少有效尺寸');
            return { url: URL.createObjectURL(await response.blob()), width, height, latencyMs: headerNumber('Latency-Ms'),
              geometryVersion: headerNumber('Geometry-Version'), rotation: headerNumber('Rotation'),
              capturedAt: response.headers.get('X-Android-Captured-At') };
          },
          async upload({ tabId, generation, file }, signal) {
            const query = new URLSearchParams({ tabId, generation: String(generation), name: file.name });
            const response = await binary('/android/upload?' + query, { headers: { 'content-type': 'application/octet-stream' },
              body: file, signal });
            return response.json();
          },
          async reference(node) {
            const snippet = JSON.stringify({ tabId: node.tabId, generation: node.generation,
              locator: node.locator, class: node.type, resourceId: node.resourceId, text: node.text, bounds: node.bounds });
            const result = androidAppendRef.current?.('Android 控件引用\n' + snippet);
            if (!result?.ok) throw new Error(pickChatFailureText(result?.reason));
            return result;
          },
        };
      }, [sessionScope]);

      const onAndroidTarget = React.useCallback((target) => {
        androidTargetRef.current = target;
        setAndroidTarget(target);
      }, []);

      const [androidSyncError, setAndroidSyncError] = React.useState('');
      function androidAnnotationPublish() {
        const entry = androidAnnotationRef.current;
        if (!entry || !entry.loaded || annotMoveRef.current.active) return;
        entry.pending = annotNormalize().shapes;
        if (entry.writing) return;
        entry.writing = true;
        entry.reading?.cancel();
        async function send() {
          while (entry.pending && !entry.signal.aborted) {
            const shapes = entry.pending;
            entry.pending = null;
            try {
              const accepted = await annotTimedSignal(entry.signal, 10000).run(signal =>
                androidBackend.request('annotation.write', { ...entry.identity, shapes,
                  expectedRevision: entry.revision }, signal));
              if (entry.signal.aborted) return;
              if (!Number.isSafeInteger(accepted.revision) || accepted.revision <= entry.revision) {
                throw new Error('Android 标注写入未返回有效版本');
              }
              entry.revision = accepted.revision;
              setAndroidSyncError('');
            } catch (error) {
              if (entry.signal.aborted) return;
              entry.pending = null;
              // Never replay an uncertain write against a newer revision. Reconcile from Host first.
              entry.loaded = false;
              entry.writeError = error.name === 'TimeoutError' ? 'Android 标注写入超时' : (error.message || 'Android 标注同步失败');
              setAndroidSyncError(entry.writeError + '，正在重新读取');
            }
          }
        }
        void send().finally(() => {
          entry.writing = false;
          entry.refresh();
        });
      }

      React.useEffect(() => {
        if (!androidView) return;
        const target = androidTarget;
        setAndroidSyncError('');
        annotCancelTransient();
        annotApplyImported([]);
        if (!visible || !target) return;
        const controller = new AbortController();
        const { tabId, generation } = target;
        const entry = { identity: { tabId, generation,
          geometryVersion: Number.isInteger(target.geometryVersion) ? target.geometryVersion : null }, signal: controller.signal,
          revision: -1, loaded: false, writing: false, pending: null, reading: null, writeError: '' };
        androidAnnotationRef.current = entry;
        let timer;
        async function read() {
          if (entry.signal.aborted || entry.writing) return;
          window.clearTimeout(timer);
          entry.reading?.cancel();
          const request = entry.reading = annotTimedSignal(entry.signal, 8000);
          try {
            const doc = await request.run(signal => androidBackend.request('annotation.read', { tabId, generation }, signal));
            if (entry.signal.aborted || entry.reading !== request || entry.writing) return;
            entry.cancelOnRetry = false;
            if (!Number.isInteger(doc.geometryVersion)) throw new Error('Android 标注文档缺少几何版本，无法加载标注');
            if (!Number.isSafeInteger(doc.revision) || doc.revision < 0) throw new Error('Android 标注文档版本无效');
            // The server document is the authority for annotation geometry. A frame header may be
            // missing or one frame behind; requiring exact target equality used to leave the
            // annotation layer permanently hidden and the annotate button disabled. Adopt the
            // document's version, while still refusing to import during an active local edit.
            if (doc.revision < entry.revision) throw new Error('Android 标注文档版本落后，正在重新读取');
            if (!entry.loaded || doc.revision > entry.revision || doc.geometryVersion !== entry.identity.geometryVersion) {
              annotValidateAndroidShapes(doc.shapes);
              if (annotMoveRef.current.active || annotGestureRef.current.active || annotEditRef.current.active
                || annotEraseRef.current.active || annotMarqueeRef.current.active) {
                entry.cancelOnRetry = true;
                setAndroidSyncError('标注已更新，结束编辑后自动同步，重试将取消未提交的编辑');
                return;
              }
              annotApplyImported(doc.shapes);
              entry.identity.geometryVersion = doc.geometryVersion;
              entry.revision = doc.revision;
              entry.loaded = true;
            }
            setAndroidSyncError(entry.writeError ? entry.writeError + '，已重新读取，请核对标注' : '');
            entry.writeError = '';
          } catch (error) {
            if (!entry.signal.aborted && entry.reading === request && !entry.writing) {
              entry.cancelOnRetry = false;
              setAndroidSyncError(error.name === 'TimeoutError' ? '读取 Android 标注超时，将自动重试' : (error.message || '无法读取 Android 标注'));
            }
          } finally {
            if (entry.reading === request) {
              entry.reading = null;
              if (!entry.signal.aborted && !entry.writing) timer = window.setTimeout(read, 1000);
            }
          }
        }
        entry.refresh = read;
        entry.retry = () => {
          if (entry.signal.aborted) return;
          if (entry.cancelOnRetry) annotCancelTransient();
          void read();
        };
        const onFocus = () => { void read(); };
        const onVisibility = () => { if (document.visibilityState === 'visible') onFocus(); };
        window.addEventListener('focus', onFocus);
        window.addEventListener('online', onFocus);
        window.addEventListener('pageshow', onFocus);
        document.addEventListener('visibilitychange', onVisibility);
        void read();
        return () => {
          controller.abort();
          window.clearTimeout(timer);
          window.removeEventListener('focus', onFocus);
          window.removeEventListener('online', onFocus);
          window.removeEventListener('pageshow', onFocus);
          document.removeEventListener('visibilitychange', onVisibility);
          if (androidAnnotationRef.current === entry) androidAnnotationRef.current = null;
        };
      }, [androidView, androidBackend, androidTarget, visible]);

      function androidViewBody() {
        return [h(ANDROID_Workspace, {
          key: 'android-workspace',
          backend: androidBackend,
          visible,
          onTarget: onAndroidTarget,
          shared: {
            annotation: {
              on: annotOn, ready: annotReady && androidAnnotationRef.current?.loaded === true, toggle: toggleAnnotMode,
              bar: () => shellAnnotBar({ colorFormat: false }), layer: shellAnnotLayer,
              syncError: androidSyncError,
              cancelOnRetry: androidAnnotationRef.current?.cancelOnRetry,
              retry: () => androidAnnotationRef.current?.retry?.(),
            },
            sizing: {
              on: sizing, toggle: toggleSizing, bar: shellSizeBar,
              width, height, fit, zoom, scale,
              selectDevicePreset(id) {
                const preset = envPresets('android').find(item => item.id === id);
                setWidth(String(preset.w));
                setHeight(String(preset.h));
                setFit(true);
              },
            },
          },
          screenRef: androidAnnotScreenRef,
        })];
      }
      /**
       * 用户 2026-11-03 第 4 条：拖拽/适应窗口分页选择器（互斥，最多一个 aria-pressed）。
       * 选拖拽先关 fit（不发布），选适应窗口先退拖拽（保留既有 flush 语义），再各自切换。
       */
      function pressPanMode() {
        if (panModeRef.current) {
          changePanMode(false);
          return;
        }
        if (fitRef.current) changeFit(false);
        changePanMode(true);
      }
      function pressFitMode() {
        if (fitRef.current) {
          changeFit(false);
          return;
        }
        if (panModeRef.current) changePanMode(false);
        changeFit(true);
      }
      /** 用户 2026-11-03 追加：三选一的「默认」——既非拖拽也非适应窗口，只回落共享比例。 */
      function pressPanFitDefault() {
        if (!panModeRef.current && !fitRef.current) return; // already default: no-op
        if (panModeRef.current) changePanMode(false);
        if (fitRef.current) changeFit(false);
      }
      /**
       * 仅 Web 视图的“无头/有头”切换：Host 会关闭共享 Chromium 再按新模式重启（有头=可见窗口+
       * 持久 profile）。切换成功后所有页面都没了：清掉 binding，让面板回到默认空态，需重新打开页面。
       */
      function changeDisplayMode(next) {
        if (next !== 'headless' && next !== 'headed') return;
        if (displaySwitching || next === displayMode || annotRef.current.on) return;
        setDisplaySwitching(true);
        setTabNotice('');
        callHost('display', { mode: next }, { scope: scopeRef.current }).then(() => {
          setDisplaySwitching(false);
          setBindingState({ identityKey, value: '' });
          setActiveViewId('primary');
          showTabNotice(next === 'headed'
            ? '已切换到有头模式：浏览器窗口可见，页面已关闭，请重新打开'
            : '已切换到无头模式：页面已关闭，请重新打开');
        }).catch((error) => {
          setDisplaySwitching(false);
          const code = String((error && error.code) || '');
          showTabNotice(code === 'DISPLAY_UNAVAILABLE'
            ? '有头模式需要图形显示（DISPLAY）'
            : '切换运行模式失败');
        });
      }

      const priorEnv = React.useRef(env);
      React.useLayoutEffect(() => {
        if (priorEnv.current === env) return;
        priorEnv.current = env;
        bumpPanelGeneration();
        setMenu(false);
        setAnnotShotNotice('');
        setEnvNotice('');
        setActiveViewId('primary');
        if (VIEW_ONLY.has(env)) {
          // Android 单独持有界面状态，离开 Web 时保留待同步标注，等 Web 通道恢复后再发布。
          annotRetainDirty(!androidView);
          annotUnsubscribePublisher();
          annotCandidateRef.current = null;
          if (blenderView) setBlenderStatus({ phase: 'idle' });
          if (androidView) {
            setSizing(false);
            exitPickMode();
            resetWebRuntime();
          }
        } else {
          const target = envDefaultSize(env);
          setWidth(String(target.width));
          setHeight(String(target.height));
          panModeRef.current = false;
          setPanMode(false);
          cancelPanDrag();
          changeFit(target.fit);
        }
      }, [env]);

      function changeEnv(next) {
        if (annotRef.current.on || envBusy || !hostResolved || !sessionScope || next === env) return;
        if (!envOptions.some((option) => option.id === next && option.selectable)) return;
        setEnvBusy(true);
        setEnvNotice('');
        selectHostEnvironment(next, hostConfig.state.revision, sessionScope).then((payload) => {
          if (sessionScopeRef.current !== sessionScope) return;
          hostConfig.adopt(payload);
          publishHostConfigChange();
        }).catch((error) => {
          if (sessionScopeRef.current !== sessionScope) return;
          if (error && error.code === 'CONFIG_CONFLICT') {
            hostConfig.reload();
            setEnvNotice('配置已被其他窗口修改，正在重新读取。请重试本次切换。');
            return;
          }
          setEnvNotice('保存视图选择失败：' + (configErrorText(error && error.message) || '未知错误'));
        }).finally(() => { setEnvBusy(false); });
      }
      /**
       * 用户 2026-11-03 第 5/7 条：左侧四个分辨率预设不再只是宽高——点任一预设同时把 X/Y 归零，
       * 并按当前模式处理右侧 `拖拽|适应窗口|默认` 分页选择器（上下文相关，互斥联动）：
       *   - 拖拽中 → 只退出拖拽（fit 本就是 false），右侧落到「默认」；
       *   - 适应窗口中 → **保持**「适应窗口」（fit 是本地显示偏好，不发布比例；新尺寸自动适应）；
       *   - 已是「默认」→ 仍是「默认」。
       * 不改 `scale`/`%`（「默认」语义 = `%` 回落到共享 view.scale）。
       *
       * 宽高与坐标合并进同一个 120ms 的 v1 patch（一次 /viewport，带 expectedRevision）：画布
       * Host 写 `canvasX/canvasY`，无画布但有共享 view 的 Host 写文档滚动 `x/y`，旧 Host（无
       * 共享 view）只写宽高。X/Y 草稿立即显示 0，不等 Host 回显。
       */
      function applySizePreset(preset) {
        if (annotRef.current.on) return; // size-bar controls are disabled in annotation mode
        // 只退出拖拽（会 flush 待发平移写入，其 x/y 随后被本 patch 的 0 覆盖）；绝不关闭
        // 「适应窗口」——它是本地显示偏好，用户从适应窗口点预设应继续适应新尺寸。
        if (panModeRef.current) changePanMode(false);
        changeSizeField('width', String(preset.w));
        changeSizeField('height', String(preset.h));
        if (!viewRef.current) return; // old Host: only width/height are writable
        changePositionField('x', '0');
        changePositionField('y', '0');
        // changePositionField 只改草稿（与输入框一致）；归零必须搭同一合并 patch 提交。
        queueViewPatch({ x: 0, y: 0 });
      }
      function changeZoom(value) {
        changeScaleField(value);
      }
      stageWheelRef.current = onStageWheel;
      sizeWheelRef.current = onSizeWheel;
      annotWidthWheelRef.current = onAnnotWidthWheel;
      const button = (label, children, onClick, disabled, extra) =>
        h('button', Object.assign({ type: 'button', className: 'utb-btn', title: label, 'aria-label': label, onClick, disabled }, extra || {}), children);
      /**
       * 用户 2026-11-03 追加：每个分页选项左侧的固定 8×8 标记位；只有选中项显示绿色小球，
       * 未选中项 visibility:hidden 保留占位（切换时文字不左右跳动）。纯视觉，不参与计算/上报。
       */
      const segDot = (on, group) => h('svg', {
        className: 'utb-seg-dot',
        width: 8,
        height: 8,
        viewBox: '0 0 8 8',
        'aria-hidden': 'true',
        focusable: 'false',
        'data-utb-seg-dot': on ? 'on' : 'off',
        'data-utb-seg-group': group,
        style: { visibility: on ? 'visible' : 'hidden' },
      }, h('circle', { cx: 4, cy: 4, r: 3, fill: '#22c55e' }));
      const annotToolButton = (tool, label) =>
        h('button', {
          type: 'button',
          className: 'utb-btn utb-annot-tool',
          title: label,
          'aria-label': label,
          'data-utb-annot-tool': tool,
          'aria-pressed': annotTool === tool,
          onClick: () => chooseAnnotTool(tool),
        }, h(IconAnnotTool, { tool }));

      // Status priority: a failed seed is more actionable than the generic syncing hint; an input
      // rejection is more urgent than the one-shot blank hint. All are panel-local.
      const syncNotice = (() => {
        if (seedStatus) return { kind: 'seed-failed', text: '画面未同步，请重试同步或重新加载页面', retry: true, reason: seedStatus.reason };
        if (canvasOn && syncMismatch) return { kind: 'syncing', text: '画面同步中，暂时无法操作', retry: true, reason: canvasBarrierState ? canvasBarrierState.reason : '' };
        if (inputNotice) return { kind: 'input-error', text: inputNotice, retry: false, reason: '' };
        if (blankHint) return { kind: 'blank', text: blankHint, retry: false, reason: '' };
        return null;
      })();
      /**
       * Component-local tabs providers, separate from environment body/annotation registration.
       * Missing providers (or null models) expose no targets or actions; never fall back to Web.
       */
      const tabsProvider = ENV_TABS[env];
      const envTabs = typeof tabsProvider === 'function' ? tabsProvider() : null;
      const tabsSupported = Boolean(envTabs);
      // Preference is independent of the item count: a single tab still occupies its own row.
      const showTabs = tabsSupported && tabsVisible;

      /** Web adapter: Host views, browser labels and runtime binding stay outside the shell. */
      function webTabsProvider() {
        if (!stableViews) return null;
        const tabText = (view) => {
          const text = String((view && (view.title || view.hostLabel)) || '新页面').replace(/[\u0000-\u001f\u007f]/gu, '');
          return text.slice(0, 80) || '新页面';
        };
        return {
          label: '浏览器标签页',
          items: readyViewList.map((view) => ({
            id: String(view.id),
            label: tabText(view),
            title: tabText(view),
            closeLabel: (view.kind === 'primary' ? '重置标签 ' : '关闭标签 ') + tabText(view),
            closeTitle: view.kind === 'primary' ? '关闭标签（回到空态）' : '关闭标签',
            closeKind: view.kind === 'primary' ? 'primary' : 'popup',
            locked: view.locked === true,
            // Human keep-alive lock: `locked` comes from the Host row, never derived locally.
            onLock: (id) => toggleTabLock(readyViewList.find((item) => String(item.id) === id)),
            lockLabel: (view.locked ? '解除保活锁 ' : '锁定保活 ') + tabText(view),
            lockTitle: view.locked
              ? '已锁定：这个标签不会被自动回收，点一下解除'
              : '锁定这个标签：阻止 idle/LRU 自动回收，持续保活',
          })),
          activeId: activeView ? String(activeView.id) : '',
          canCreate: true,
          creating: tabOpening,
          createLabel: '新建标签页',
          createTitle: '新建空白标签页',
          onSelect: switchView,
          onClose: (id) => closeView(readyViewList.find((view) => String(view.id) === id)),
          onCreate: newTab,
        };
      }
      const POPUP_REASON_TEXT = {
        'no-opener': '无法确认来源', 'no-source': '无法确认来源', 'no-human-input': '需要真人点击',
        'automatic-popup': '自动弹窗已拦截', 'source-stale': '来源已过期', 'target-forbidden': '目标地址不允许',
        'popup-limit': '子页数量已达上限', 'busy': 'Agent 正在操作', 'initialize-failed': '页面初始化失败',
      };
      const activeBusy = Boolean(activeView && activeView.busy);
      const latestPopupNotice = stableViews && Array.isArray(stableViews.popupNotices) && stableViews.popupNotices.length
        ? stableViews.popupNotices[stableViews.popupNotices.length - 1] : null;
      function retrySync() {
        if (remoteRef.current?.running !== true) return;
        const transport = transportRef.current;
        if (!transport || typeof transport.retrySeedRefresh !== 'function') return;
        try { transport.retrySeedRefresh(seedContext()); } catch { /* transport must not break UI */ }
      }

      /**
       * 环境视图注册表：右上角组合框选哪个目标环境，下面就渲染哪个视图。
       * 目前只有 web 实现了视图；其余目标环境在表里缺席 → 走「视图层暂不支持」占位。
       * 接新环境时只加一项（或改成按宿主适配器声明注册），外壳不用动。
       */
