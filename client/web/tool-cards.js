/* ----------------------------------------------------------------------------------------------------
     * 出图工具在会话里的卡片。
     *
     * `browser_screenshot` / `browser_vision_*` / `android_screenshot` / Android 视觉与证据工具 /
     * `blender_capture` 把 PNG 作为 `image`
     * 内容块放进工具结果（附件由 Host 的附件服务落盘），但 DSH 的通用工具行只会把
     * image 块交给 `formatResultImage` 渲染成一行“文件名 (宽×高，字节)”文字，真正出
     * 缩略图的只有 `read_image`——它独占注册 `tool.call.toolview` 的 `read_image` 键，
     * 并声明 `tool.call.images` 子插槽（该子插槽不能被第二个注册声明，`renderSlot` 也
     * 只允许声明的那个 entry 调用）。所以本模块按工具名注册自己的卡片，缩略图用 DSH
     * 同一个附件加载器 `loadImage(attachment)` 解析成 URL：插件不解析 PNG 字节、不自己
     * 拼对象 URL。
     *
     * 结构上刻意贴近 DSH 自带工具行：24px 行高、13px 次要色文字、左侧折叠箭头；
     * 展开后先出图片，再把采集证据（JSON）收进一层可折叠区，避免大 JSON 淹没图片。
     * ---------------------------------------------------------------------------------------------------- */

    /** 会话里按工具名注册的出图卡片，值只用于行内摘要文案。 */
    const IMAGE_TOOL_CARDS = {
      browser_screenshot: '截图',
      browser_vision_image: '静态视觉',
      browser_vision_compare: '像素差异',
      // Android 侧：截图、视觉派生图/点击后截图和证据回读都可能带 image 块。
      android_screenshot: '截图',
      android_vision_image: '静态视觉',
      android_vision_compare: '像素差异',
      android_vision_act: '操作后截图',
      android_vision_check: '视觉检查',
      android_evidence: '证据',
      // Blender 侧：采集直接出图；任务结果（如异步渲染）取回时也出图，其余动作没有图。
      blender_capture: '采集',
      blender_job: 'Blender 任务',
    };

    /** 行内箭头：DSH 工具行用 chevron 表示可展开，这里保持同一视觉语言。 */
    function ToolCardChevron(props) {
      return h('svg', {
        width: 14,
        height: 14,
        viewBox: '0 0 16 16',
        'aria-hidden': 'true',
        style: {
          flex: 'none',
          transform: props.open ? 'rotate(0deg)' : 'rotate(-90deg)',
          transition: 'transform 120ms ease',
          opacity: props.muted ? 0.35 : 0.8,
        },
      }, h('path', {
        d: 'M4 6.5 8 10.5 12 6.5',
        fill: 'none',
        stroke: 'currentColor',
        strokeWidth: 1.4,
        strokeLinecap: 'round',
        strokeLinejoin: 'round',
      }));
    }

    /** 一个工具结果里的图片引用与文本块；顺序保持 Host 给出的原始顺序。 */
    function splitToolResultParts(block) {
      const parts = block && Array.isArray(block.content) ? block.content : [];
      const images = [];
      const texts = [];
      for (const part of parts) {
        if (!part || typeof part !== 'object') continue;
        if (part.type === 'image' && part.attachment && typeof part.attachment === 'object') {
          images.push({ attachment: part.attachment });
          continue;
        }
        if (part.type === 'text' && typeof part.text === 'string' && part.text.length > 0) texts.push(part.text);
      }
      return { images, texts };
    }

    /** 采集证据里的体积/尺寸摘要；读不到就退回块数，不猜。 */
    function toolResultSummary(texts) {
      for (const text of texts) {
        let parsed;
        try { parsed = JSON.parse(text); } catch { continue; }
        if (!parsed || typeof parsed !== 'object') continue;
        // Web 采集把尺寸放在 capture.png/viewport，Blender 采集放在 data（或在 data.result 上）。
        const data = parsed.data && typeof parsed.data === 'object' ? parsed.data : {};
        const capture = data.result && typeof data.result === 'object' ? data.result : data;
        const bytes = Number(parsed.bytes ?? parsed.capture?.bytes ?? capture.bytes
          ?? parsed.after?.bytes ?? parsed.before?.bytes);
        const width = Number(parsed.capture?.png?.width ?? parsed.viewport?.width ?? capture.width
          ?? parsed.width ?? parsed.capture?.width ?? parsed.after?.width ?? parsed.before?.width);
        const height = Number(parsed.capture?.png?.height ?? parsed.viewport?.height ?? capture.height
          ?? parsed.height ?? parsed.capture?.height ?? parsed.after?.height ?? parsed.before?.height);
        const size = Number.isFinite(width) && Number.isFinite(height) && width > 0 && height > 0
          ? `${width}×${height}` : null;
        const volume = Number.isFinite(bytes) && bytes > 0 ? formatByteSize(bytes) : null;
        const parts = [size, volume].filter(Boolean);
        if (parts.length > 0) return parts.join(' · ');
      }
      return null;
    }

    function formatByteSize(bytes) {
      if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
      if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
      return `${bytes} B`;
    }

    /**
     * 点击缩略图后的放大查看器：滚轮缩放、左键按住拖动、双击复位、Esc/点背景关闭。
     *
     * DSH 自带的 ImageLightbox 只把图放大到固定尺寸，没有缩放与平移，所以这里自己做
     * 一层模态：portal 到 document.body（消息区有 overflow / transform，原地放大一定会
     * 被裁掉），变换只改 transform，避免重排。
     */
    function ImageZoomViewer(props) {
      const { src, alt, onClose } = props;
      const [view, setView] = React.useState({ scale: 1, x: 0, y: 0 });
      const [dragging, setDragging] = React.useState(false);
      const stageRef = React.useRef(null);
      const dragRef = React.useRef(null);

      React.useEffect(() => {
        const onKeyDown = (event) => {
          if (event.key !== 'Escape') return;
          event.stopPropagation();
          onClose();
        };
        window.addEventListener('keydown', onKeyDown, true);
        return () => window.removeEventListener('keydown', onKeyDown, true);
      }, [onClose]);

      React.useEffect(() => {
        const stage = stageRef.current;
        if (!stage || typeof stage.addEventListener !== 'function') return undefined;
        // React 的 onWheel 是被动监听，preventDefault 会失效，所以这里挂原生非被动监听。
        const onWheel = (event) => {
          event.preventDefault();
          const factor = Math.exp(-event.deltaY * 0.0015);
          setView((current) => ({ ...current, scale: Math.min(8, Math.max(0.2, current.scale * factor)) }));
        };
        stage.addEventListener('wheel', onWheel, { passive: false });
        return () => stage.removeEventListener('wheel', onWheel);
      }, []);

      const onPointerDown = (event) => {
        if (event.button !== 0) return;
        event.preventDefault();
        dragRef.current = { x: event.clientX, y: event.clientY, originX: view.x, originY: view.y };
        if (typeof event.currentTarget.setPointerCapture === 'function') event.currentTarget.setPointerCapture(event.pointerId);
        setDragging(true);
      };
      const onPointerMove = (event) => {
        const drag = dragRef.current;
        if (!drag) return;
        setView((current) => ({ ...current, x: drag.originX + (event.clientX - drag.x), y: drag.originY + (event.clientY - drag.y) }));
      };
      const endDrag = (event) => {
        dragRef.current = null;
        setDragging(false);
        if (event && typeof event.currentTarget?.releasePointerCapture === 'function') {
          try { event.currentTarget.releasePointerCapture(event.pointerId); } catch { /* 指针已释放 */ }
        }
      };

      const layer = h('div', {
        'data-ui-testing-lightbox': 'true',
        role: 'dialog',
        'aria-modal': 'true',
        'aria-label': `放大查看 ${alt || '图片'}`,
        ref: stageRef,
        onMouseDown: (event) => { if (event.target === event.currentTarget) onClose(); },
        style: {
          // 视觉与宿主自带的 ImageLightbox 对齐：同一套遮罩/圆角/阴影/关闭按钮 token
          // （dsh-client-ui-primitives 的 ImageLightbox 样式），层级也用它的 1000。
          position: 'fixed', inset: 0, zIndex: 1000,
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          background: 'var(--dsw-alias-bg-mask-1)', backdropFilter: 'var(--dsw-mask-blur)',
          overflow: 'hidden', userSelect: 'none',
        },
      },
        h('img', {
          src,
          alt,
          draggable: false,
          'data-ui-testing-lightbox-image': 'true',
          onPointerDown,
          onPointerMove,
          onPointerUp: endDrag,
          onPointerCancel: endDrag,
          onDoubleClick: () => setView({ scale: 1, x: 0, y: 0 }),
          style: {
            objectFit: 'contain',
            maxWidth: 'min(92vw, 1600px)',
            maxHeight: 'calc(100vh - 80px)',
            transform: `translate(${view.x}px, ${view.y}px) scale(${view.scale})`,
            transformOrigin: 'center center',
            cursor: dragging ? 'grabbing' : 'grab',
            touchAction: 'none',
            transition: dragging ? 'none' : 'transform 60ms linear',
            borderRadius: 'var(--dsw-radius-lg)',
            background: 'var(--dsw-specific-input-major)',
            boxShadow: 'var(--dsw-elevation-prominent)',
          },
        }),
        h('div', {
          style: {
            position: 'absolute', left: 16, bottom: 14,
            fontSize: 12, color: 'var(--dsw-alias-label-secondary)', pointerEvents: 'none',
          },
        }, `滚轮缩放 · 左键拖动 · 双击复位 · Esc 关闭 · ${Math.round(view.scale * 100)}%`),
        h('button', {
          type: 'button',
          'aria-label': '关闭',
          onClick: onClose,
          style: {
            position: 'absolute', top: 20, right: 20, width: 36, height: 36, borderRadius: 999,
            border: '0.5px solid var(--dsw-alias-border-l2-darkmode-thin)',
            background: 'var(--dsw-specific-input-major)', color: 'var(--dsw-alias-label-primary)',
            fontSize: 18, lineHeight: '32px', cursor: 'pointer', padding: 0,
          },
        }, '×'));
      return reactDom && typeof reactDom.createPortal === 'function' ? reactDom.createPortal(layer, document.body) : layer;
    }

    /**
     * 用 DSH 的附件加载器把附件引用解析成可显示的 URL。
     *
     * `tool.call.images` 子插槽由 DSH 的 `read_image` 注册独占声明——别的注册再声明
     * 同名子插槽会直接抛 "already declared"，而 `renderSlot` 又只允许声明过它的
     * entry 调用（SlotOwnershipError，实测渲染为空）。所以这里直接复用同一个加载器
     * `loadImage(attachment)`：它返回 Promise<string>，`peek` 给缓存值。图片字节仍归
     * Host 的附件服务，插件不自己拼对象 URL。
     */
    function useAttachmentUrl(loadImage, attachment) {
      let cached;
      try {
        cached = typeof loadImage === 'function' && typeof loadImage.peek === 'function'
          ? loadImage.peek(attachment)
          : undefined;
      } catch { cached = undefined; }
      const [url, setUrl] = React.useState(() => (typeof cached === 'string' ? cached : null));
      const attachmentId = attachment ? String(attachment.attachmentId ?? attachment.id ?? '') : '';
      React.useEffect(() => {
        if (!attachment || typeof loadImage !== 'function') { setUrl(null); return undefined; }
        let live = true;
        try {
          // 加载器对不认识的附件可能同步抛错；effect 里抛错会越过渲染的 try/catch 直接
          // 命中插槽错误边界，把整行卡片换成一个空位（实测 9 行全变空）。
          Promise.resolve(loadImage(attachment)).then(
            (value) => { if (live) setUrl(typeof value === 'string' ? value : null); },
            () => { if (live) setUrl(null); },
          );
        } catch { setUrl(null); }
        return () => { live = false; };
      }, [loadImage, attachmentId]);
      return url;
    }

    /**
     * 出图工具的工具卡片。
     *
     * 没有图片时退回纯文本（与通用行的可见内容一致），所以这条注册不会藏信息：
     * 采集证据仍然展开可见，只是不再以图片为代价。
     */
    function ImageToolCard(props) {
      try {
        return ImageToolCardBody(props);
      } catch (error) {
        // 兜底：卡片自身出问题时退回纯文本行，而不是把整行换成一个空位
        // （插槽错误边界会把出错的 entry 永久下线，那一行就什么都不剩了）。
        const texts = splitToolResultParts(props.block).texts;
        return h('div', { 'data-ui-testing-card-fallback': String((error && error.message) || error) },
          h('div', { style: { fontSize: 13, color: 'var(--dsw-alias-label-secondary)', lineHeight: '24px' } },
            `工具调用 · ${props.toolName || 'unknown'}（缩放预览不可用，以下是原始结果）`),
          texts.length === 0 ? null : h('pre', {
            style: {
              margin: '4px 0 0', padding: '8px 10px', borderRadius: 8, fontSize: 12, lineHeight: 1.5,
              background: 'var(--dsw-alias-bg-layer-2)', border: '1px solid var(--dsw-alias-border-l1)',
              color: 'var(--dsw-alias-label-secondary)', maxHeight: 240, overflow: 'auto',
              whiteSpace: 'pre-wrap', wordBreak: 'break-all',
            },
          }, texts.join('\n\n')));
      }
    }

    function ImageToolCardBody(props) {
      const disclosure = props.useDisclosure();
      const block = props.block;
      const settled = Boolean(block) && Array.isArray(block.content);
      const { images, texts } = splitToolResultParts(block);
      const label = IMAGE_TOOL_CARDS[props.toolName] || '工具调用';
      const summary = toolResultSummary(texts);
      const firstAttachment = images.length > 0 ? images[0].attachment : null;
      const thumbnailUrl = useAttachmentUrl(props.loadImage, firstAttachment);
      const [zoomOpen, setZoomOpen] = React.useState(false);
      const running = !settled;
      const expandable = !running && (images.length > 0 || texts.length > 0);
      const open = Boolean(disclosure.expanded) && expandable;
      const state = block && block.isError ? 'error' : running ? 'running' : 'ok';

      const separator = () => h('span', { 'aria-hidden': 'true', style: { opacity: 0.4 } }, '·');
      const headerParts = [h('span', null, '工具调用'), separator(), h('span', null, label)];
      if (summary !== null) headerParts.push(separator(), h('span', { style: { opacity: 0.7 } }, summary));
      if (images.length > 0) headerParts.push(separator(), h('span', { style: { opacity: 0.7 } }, `${images.length} 张图`));
      if (state === 'error') headerParts.push(separator(), h('span', null, '失败'));

      const header = h('div', {
        role: 'button',
        tabIndex: 0,
        'aria-expanded': open ? 'true' : 'false',
        onClick: expandable ? disclosure.toggle : undefined,
        onKeyDown: expandable
          ? (event) => {
            if (event.key !== 'Enter' && event.key !== ' ') return;
            event.preventDefault();
            disclosure.toggle();
          }
          : undefined,
        style: {
          display: 'flex',
          alignItems: 'center',
          gap: 6,
          minHeight: 24,
          lineHeight: '24px',
          fontSize: 13,
          color: state === 'error' ? 'var(--dsw-alias-state-error-primary)' : 'var(--dsw-alias-label-secondary)',
          cursor: expandable ? 'pointer' : 'default',
          userSelect: 'none',
        },
      },
        h(ToolCardChevron, { open, muted: !expandable }),
        ...headerParts);

      let body = null;
      if (open) {
        const gallery = thumbnailUrl === null ? null : h('img', {
          src: thumbnailUrl,
          alt: `${label} ${summary === null ? '' : summary}`.trim(),
          'data-ui-testing-thumbnail': props.toolName || 'unknown',
          role: 'button',
          tabIndex: 0,
          title: '点击放大查看',
          onClick: () => setZoomOpen(true),
          onKeyDown: (event) => {
            if (event.key !== 'Enter' && event.key !== ' ') return;
            event.preventDefault();
            setZoomOpen(true);
          },
          style: {
            display: 'block',
            maxWidth: 320,
            maxHeight: 240,
            borderRadius: 8,
            border: '1px solid var(--dsw-alias-border-l1)',
            background: 'var(--dsw-alias-bg-layer-2)',
            objectFit: 'contain',
            cursor: 'zoom-in',
          },
        });
        const evidence = texts.length > 0
          ? h('details', { style: { marginTop: gallery === null ? 0 : 10 } },
            h('summary', {
              style: {
                cursor: 'pointer',
                fontSize: 12,
                color: 'var(--dsw-alias-label-tertiary)',
                padding: '2px 0',
              },
            }, `采集证据 (${texts.length})`),
            h('pre', {
              style: {
                margin: '6px 0 0',
                padding: '8px 10px',
                borderRadius: 8,
                background: 'var(--dsw-alias-bg-layer-2)',
                border: '1px solid var(--dsw-alias-border-l1)',
                color: 'var(--dsw-alias-label-secondary)',
                fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
                fontSize: 12,
                lineHeight: 1.5,
                maxHeight: 240,
                overflow: 'auto',
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-all',
              },
            }, texts.join('\n\n')))
          : null;
        body = h('div', {
          style: { padding: '4px 0 8px 20px', display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: 0 },
        }, gallery, evidence);
      }

      return h('div', { 'data-ui-testing-image-card': props.toolName || 'unknown' },
        header, body,
        zoomOpen && thumbnailUrl !== null
          ? h(ImageZoomViewer, {
            src: thumbnailUrl,
            alt: `${label} ${summary === null ? '' : summary}`.trim(),
            onClose: () => setZoomOpen(false),
          })
          : null);
    }

    /**
     * 把出图工具接到 `tool.call.toolview` 上（Web 三个 + `blender_capture` / `blender_job`）。
     *
     * 不声明 `tool.call.images` 子插槽：它已由 DSH 的 `read_image` 注册声明，重复声明会让
     * `register` 直接抛 "already declared"，把后面的注册一起打断（实测只出了第一个键）。
     */
    function registerImageToolCards(ctx) {
      if (!ctx || !ctx.slots || typeof ctx.slots.inject !== 'function'
        || typeof ctx.slots.register !== 'function') return;
      // 一个 inject 回调里登记全部出图工具：同一插件对同一个插槽名的多次 inject
      // 只会等到一次声明，循环外置会把除第一个键以外的注册丢掉（实测只出了
      // browser_screenshot 的卡片）。
      //
      // 子插槽 `tool.call.images` 由 DSH 的 read_image 注册声明（单例、会话作用域），
      // 这里不重复声明：重复声明会让 register 直接抛 "already declared"，反而把
      // 后面几个键的注册一起打断。组件里对缺失的插槽做了降级。
      ctx.slots.inject('tool.call.toolview', () => {
        for (const key of Object.keys(IMAGE_TOOL_CARDS)) {
          try {
            ctx.slots.register({ name: 'tool.call.toolview', key }, ImageToolCard);
          } catch { /* 单个键注册失败不影响其余出图工具，最差退回 DSH 通用行 */ }
        }
      });
    }
