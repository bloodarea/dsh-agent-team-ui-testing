    function FloatingWindow({ label, className = '', contentSized, stage, anchor, active, onActivate,
      onClose, autoFocus, minimumClearance = 88, headerActions, children, ...attributes }) {
      const panel = React.useRef(null);
      const drag = React.useRef(null);
      const [initialPosition] = React.useState(() => {
        if (anchor) return anchor;
        const top = stage.current?.getBoundingClientRect().top || 0;
        return { x: Math.max(32, window.innerWidth - 412), y: Math.max(16, top + 48) };
      });
      const [dragPosition, setDragPosition] = React.useState(null);
      const position = dragPosition ?? initialPosition;
      const anchorTop = anchor ? `clamp(0px, ${anchor.y}px, max(0px, calc(100dvh - ${minimumClearance}px)))` : undefined;
      const [bounds, setBounds] = React.useState({ width: 382, height: 36 });
      React.useLayoutEffect(() => {
        const element = panel.current;
        const measure = () => {
          const { width, height } = element.getBoundingClientRect();
          setBounds((current) => current.width === width && current.height === height ? current : { width, height });
        };
        const observer = new ResizeObserver(measure);
        observer.observe(element);
        measure();
        return () => observer.disconnect();
      }, []);

      React.useEffect(() => {
        if (autoFocus) panel.current?.focus({ preventScroll: true });
      }, [autoFocus, anchor]);

      return h('section', { ...attributes, ref: panel,
        className: `utb-floating-window${contentSized ? ' is-content-sized' : ''} ${className}`.trimEnd(),
        role: 'dialog', 'aria-label': label, onPointerDown: onActivate, onFocus: onActivate,
        tabIndex: autoFocus ? -1 : undefined,
        onKeyDown: autoFocus ? (event) => {
          if (event.key !== 'Escape') return;
          event.preventDefault();
          event.stopPropagation();
          onClose();
        } : undefined,
        style: { '--utb-floating-window-anchor-top': anchorTop,
          left: `clamp(0px, ${position.x}px, max(0px, calc(100vw - ${bounds.width}px)))`,
          top: !dragPosition && anchorTop ? anchorTop : `clamp(0px, ${position.y}px, max(0px, calc(100dvh - ${bounds.height}px)))`,
          zIndex: active ? 2901 : 2900 } },
        h('div', { className: 'utb-floating-window-bar',
          onPointerDown: (event) => {
            if (event.button !== 0 || event.target.closest('button, input, label, select')) return;
            const rect = panel.current.getBoundingClientRect();
            drag.current = { id: event.pointerId, x: event.clientX - rect.left, y: event.clientY - rect.top };
            event.currentTarget.setPointerCapture(event.pointerId);
          },
          onPointerMove: (event) => {
            const start = drag.current;
            if (start?.id !== event.pointerId) return;
            setDragPosition({ x: event.clientX - start.x, y: event.clientY - start.y });
          },
          onLostPointerCapture: () => { drag.current = null; },
        }, h('span', null, label), headerActions,
        h('button', { type: 'button', className: 'utb-floating-window-close', 'aria-label': `关闭${label}`, onClick: onClose }, '×')),
        children);
    }
