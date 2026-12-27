      function shellAnnotBar(options) {
        const captureSupported = !options || options.capture !== false;
        const annotColorDisabled = annotTool === 'eraser' || annotIsSelectionTool(annotTool);
        const annotHexDraftValid = annotNormalizeHexColorInput(annotColorDraft) !== null;
        const pickerRgb = annotHsvToRgb(annotPicker.h, annotPicker.s, annotPicker.v);
        const pickerHsl = annotHsvToHsl(annotPicker.h, annotPicker.s, annotPicker.v);
        const formatLabel = (ANNOT_COLOR_FORMATS.find((item) => item.id === annotColorFormat) || ANNOT_COLOR_FORMATS[0]).label;
        const eyedropSupported = typeof window !== 'undefined' && typeof window.EyeDropper === 'function';
        const eyedropIcon = h('svg', {
          width: 16, height: 16, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor',
          strokeWidth: 1.8, strokeLinecap: 'round', strokeLinejoin: 'round', 'aria-hidden': true,
        },
          h('path', { d: 'm2 22 1-1h3l9-9' }),
          h('path', { d: 'M3 21v-3l9-9' }),
          h('path', { d: 'm15 6 3.4-3.4a1 1 0 0 1 1.4 0l1.6 1.6a1 1 0 0 1 0 1.4L18 9' }),
          h('path', { d: 'm12 9 3 3' }));
        const applyPickerHsv = (h, s, v) => {
          const hue = ((Number(h) || 0) % 360 + 360) % 360;
          const saturation = Math.max(0, Math.min(1, Number(s) || 0));
          const value = Math.max(0, Math.min(1, Number(v) || 0));
          setAnnotPicker({ h: hue, s: saturation, v: value });
          const hex = annotHsvToHex(hue, saturation, value);
          changeAnnotStyle({ color: hex });
          setAnnotColorDraft(hex);
        };
        const applyAnnotColor = (value) => {
          const normalized = annotNormalizeHexColorInput(value) || String(value).toLowerCase();
          changeAnnotStyle({ color: normalized });
          setAnnotColorDraft(normalized);
          setAnnotPicker(annotHexToHsv(normalized));
        };
        const pickScreenColor = async () => {
          if (typeof window === 'undefined' || typeof window.EyeDropper !== 'function') return;
          try {
            const result = await new window.EyeDropper().open();
            const normalized = annotNormalizeHexColorInput(result && result.sRGBHex);
            if (normalized !== null) applyAnnotColor(normalized);
          } catch (error) {
            // 用户取消屏幕吸管或浏览器拒绝时保留当前颜色。
          }
        };
        const applyPickerRgb = (patch) => {
          const next = { ...pickerRgb, ...patch };
          const hsv = annotRgbToHsv(next.r, next.g, next.b);
          applyPickerHsv(hsv.s === 0 ? annotPickerRef.current.h : hsv.h, hsv.s, hsv.v);
        };
        const applyPickerHsl = (patch) => {
          const next = { ...pickerHsl, ...patch };
          const hsv = annotHslToHsv(next.h, next.s, next.l);
          applyPickerHsv(hsv.s === 0 ? ((Number(next.h) || 0) % 360 + 360) % 360 : hsv.h, hsv.s, hsv.v);
        };
        const handleSvPointer = (event) => {
          if (annotColorDisabled) return;
          const rect = event.currentTarget.getBoundingClientRect();
          if (!rect.width || !rect.height) return;
          const saturation = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
          const value = Math.max(0, Math.min(1, 1 - (event.clientY - rect.top) / rect.height));
          applyPickerHsv(annotPickerRef.current.h, saturation, value);
        };
        const colorNumberField = (label, value, min, max, field, onChange) => h('label', { className: 'utb-annot-color-field' },
          h('span', null, label),
          h('input', {
            type: 'number', className: 'utb-annot-color-field-input', min, max, step: 1,
            value: String(Math.round(value)), 'aria-label': `颜色 ${label}`, 'data-utb-annot-color-field': field,
            disabled: annotColorDisabled,
            onChange: (e) => {
              if (String(e.target.value).trim() === '') return;
              const numeric = Number(e.target.value);
              if (!Number.isFinite(numeric)) return;
              onChange(Math.max(min, Math.min(max, numeric)));
            },
          }));
        const hexField = h('input', {
          type: 'text', className: 'utb-annot-hex', value: annotColorDraft, maxLength: 7, spellCheck: false,
          autoComplete: 'off', placeholder: '#RRGGBB', 'aria-label': '十六进制颜色代码',
          'aria-invalid': !annotColorDisabled && !annotHexDraftValid ? 'true' : undefined,
          title: '输入十六进制颜色：支持 #RRGGBB / RRGGBB / #RGB，Enter 应用',
          'data-utb-annot-hex': 'true', disabled: annotColorDisabled,
          onChange: (e) => {
            const value = String(e.target.value || '');
            setAnnotColorDraft(value);
            const normalized = annotNormalizeHexColorInput(value);
            if (normalized !== null) {
              changeAnnotStyle({ color: normalized });
              setAnnotPicker(annotHexToHsv(normalized));
            }
          },
          onBlur: () => {
            const normalized = annotNormalizeHexColorInput(annotColorDraft);
            if (normalized !== null) applyAnnotColor(normalized);
            else setAnnotColorDraft(annotColor);
          },
          onKeyDown: (e) => {
            if (e.key !== 'Enter') return;
            e.preventDefault();
            const normalized = annotNormalizeHexColorInput(annotColorDraft);
            if (normalized !== null) applyAnnotColor(normalized);
          },
        });
        const encodingFields = annotColorFormat === 'hex' ? hexField
          : annotColorFormat === 'rgb' ? h(React.Fragment, null,
            colorNumberField('R', pickerRgb.r, 0, 255, 'r', (value) => applyPickerRgb({ r: value })),
            colorNumberField('G', pickerRgb.g, 0, 255, 'g', (value) => applyPickerRgb({ g: value })),
            colorNumberField('B', pickerRgb.b, 0, 255, 'b', (value) => applyPickerRgb({ b: value })))
          : annotColorFormat === 'hsl' ? h(React.Fragment, null,
            colorNumberField('H', pickerHsl.h, 0, 360, 'hsl-h', (value) => applyPickerHsl({ h: value })),
            colorNumberField('S', pickerHsl.s * 100, 0, 100, 'hsl-s', (value) => applyPickerHsl({ s: value / 100 })),
            colorNumberField('L', pickerHsl.l * 100, 0, 100, 'hsl-l', (value) => applyPickerHsl({ l: value / 100 })))
          : h(React.Fragment, null,
            colorNumberField('H', annotPicker.h, 0, 360, 'hsb-h', (value) => applyPickerHsv(value, annotPickerRef.current.s, annotPickerRef.current.v)),
            colorNumberField('S', annotPicker.s * 100, 0, 100, 'hsb-s', (value) => applyPickerHsv(annotPickerRef.current.h, value / 100, annotPickerRef.current.v)),
            colorNumberField('B', annotPicker.v * 100, 0, 100, 'hsb-b', (value) => applyPickerHsv(annotPickerRef.current.h, annotPickerRef.current.s, value / 100)));
        const formatControl = h('div', { className: 'utb-annot-color-format', ref: annotColorFormatRef },
          captureSupported && h('button', {
            type: 'button', className: 'utb-annot-color-format-btn', 'data-utb-annot-color-format-btn': 'true',
            'aria-haspopup': 'listbox', 'aria-expanded': annotColorFormatOpen ? 'true' : 'false',
            'aria-label': `颜色编码格式：${formatLabel}`, title: '切换颜色编码格式',
            disabled: annotColorDisabled,
            onClick: (e) => { e.stopPropagation(); setAnnotColorFormatOpen(!annotColorFormatOpen); },
          }, formatLabel, h('span', { className: 'utb-annot-color-format-caret', 'aria-hidden': true }, '▾')),
          annotColorFormatOpen && h('div', {
            className: 'utb-annot-color-format-menu', role: 'listbox', 'aria-label': '颜色编码格式',
            'data-utb-annot-color-format-menu': 'true',
          }, ANNOT_COLOR_FORMATS.map((item) => h('button', {
            key: item.id, type: 'button', className: 'utb-annot-color-format-option', role: 'option',
            'aria-selected': annotColorFormat === item.id ? 'true' : 'false',
            'data-utb-annot-color-format-option': item.id,
            onClick: (e) => { e.stopPropagation(); setAnnotColorFormat(item.id); setAnnotColorFormatOpen(false); },
          }, item.label))));
        return annotOn && h('div', { className: 'utb-annot-bar', id: annotPanelId, role: 'group', 'aria-label': '标注工具', ref: annotBarRef },
          h('div', { className: 'utb-annot-group', role: 'group', 'aria-label': '标注工具选择' },
            ANNOT_TOOLS.map((tool) => annotToolButton(tool.id, tool.label))),
          h('div', {
            className: 'utb-seg utb-annot-seg',
            role: 'group',
            'aria-label': '填充与外框',
            'data-utb-annot-seg': 'fill-stroke',
          },
            h('button', {
              type: 'button',
              className: 'utb-seg-btn',
              'data-utb-annot-mode': 'fill',
              'aria-label': '填充',
              title: '填充（仅圆形/矩形；当前色不透明）',
              'aria-pressed': annotStyleMode === 'fill',
              disabled: !annotIsClosedTool(annotTool),
              onClick: () => changeAnnotStyleMode('fill'),
            }, segDot(annotStyleMode === 'fill', 'fill-stroke'), '填充'),
            h('button', {
              type: 'button',
              className: 'utb-seg-btn',
              'data-utb-annot-mode': 'stroke',
              'aria-label': '外框',
              title: '外框（仅圆形/矩形；当前色 + 粗细）',
              'aria-pressed': annotStyleMode === 'stroke',
              disabled: !annotIsClosedTool(annotTool),
              onClick: () => changeAnnotStyleMode('stroke'),
            }, segDot(annotStyleMode === 'stroke', 'fill-stroke'), '外框')),
          h('div', { className: 'utb-annot-color-group', ref: annotColorMenuRef },
            h('button', {
              type: 'button', className: 'utb-annot-color-trigger',
              'data-utb-annot-color-trigger': 'true',
              'aria-haspopup': 'dialog', 'aria-expanded': annotColorOpen ? 'true' : 'false',
              'aria-controls': annotColorOpen ? annotPanelId + '-color-menu' : undefined,
              'aria-label': `颜色：${annotColor}，打开面板内选色下拉`,
              title: '颜色（面板内选色下拉）',
              disabled: annotColorDisabled,
              onClick: () => {
                if (annotColorDisabled) return;
                if (!annotColorOpen) {
                  setAnnotColorDraft(annotColor);
                  setAnnotPicker(annotHexToHsv(annotColor));
                }
                setAnnotColorOpen(!annotColorOpen);
                setAnnotColorFormatOpen(false);
              },
            },
              h('span', { className: 'utb-annot-color-dot', style: { '--utb-annot-color': annotColor, borderRadius: '50%', clipPath: 'circle(50%)' }, 'aria-hidden': true }),
              h('span', { className: 'utb-annot-color-current' }, annotColor),
              h('span', { className: 'utb-annot-color-caret', 'aria-hidden': true }, '▾')),
            annotColorOpen && h('div', {
              id: annotPanelId + '-color-menu',
              className: 'utb-annot-color-menu', role: 'dialog', 'aria-label': '选择标注颜色',
              'data-utb-annot-color-menu': 'true',
            },
              h('div', { className: 'utb-annot-color-menu-head' }, '常用颜色'),
              h('div', { className: 'utb-annot-swatches', role: 'group', 'aria-label': '常用颜色' },
                ANNOT_PRESET_COLORS.map((item) => h('button', {
                  key: item.value, type: 'button', className: 'utb-annot-swatch',
                  style: { '--utb-annot-swatch': item.value, overflow: 'visible' },
                  'data-utb-annot-color-swatch': item.value,
                  'aria-label': `选择颜色：${item.label} ${item.value}`,
                  title: `${item.label} ${item.value}`,
                  'aria-pressed': annotColor.toLowerCase() === item.value,
                  disabled: annotColorDisabled,
                  onClick: () => {
                    applyAnnotColor(item.value);
                  },
                }, h('span', {
                  className: 'utb-annot-swatch-color', 'aria-hidden': true,
                  style: {
                    display: 'grid', placeItems: 'center', width: '100%', height: '100%', background: item.value,
                    borderRadius: '50%', clipPath: 'circle(50%)',
                  },
                }, annotColor.toLowerCase() === item.value ? h('svg', {
                  className: 'utb-annot-swatch-check', width: 12, height: 12, viewBox: '0 0 16 16',
                  fill: 'none', stroke: 'currentColor', strokeWidth: 2.4, strokeLinecap: 'round', strokeLinejoin: 'round',
                  style: { color: annotContrastTextColor(item.value) }, 'aria-hidden': true,
                }, h('path', { d: 'M3.5 8.5l3 3 6-7' })) : null)))),
              h('div', { className: 'utb-annot-color-menu-sep' }),
              h('div', { className: 'utb-annot-color-picker', 'data-utb-annot-color-picker': 'true' },
                h('div', {
                  className: 'utb-annot-picker-sv', role: 'slider', tabIndex: 0,
                  'aria-label': '饱和度与明度', title: '拖拽选择饱和度与明度（方向键微调）',
                  'data-utb-annot-picker-sv': 'true',
                  style: { background: `linear-gradient(to top, #000, transparent), linear-gradient(to right, #fff, transparent), hsl(${annotPicker.h} 100% 50%)` },
                  onPointerDown: (e) => {
                    if (annotColorDisabled) return;
                    e.preventDefault();
                    e.currentTarget.setPointerCapture?.(e.pointerId);
                    handleSvPointer(e);
                  },
                  onPointerMove: (e) => {
                    if (!e.currentTarget.hasPointerCapture?.(e.pointerId)) return;
                    handleSvPointer(e);
                  },
                  onKeyDown: (e) => {
                    const directions = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] };
                    const direction = directions[e.key];
                    if (!direction) return;
                    e.preventDefault();
                    e.stopPropagation();
                    const current = annotPickerRef.current;
                    const step = e.shiftKey ? 0.1 : 0.03;
                    applyPickerHsv(current.h,
                      Math.max(0, Math.min(1, current.s + direction[0] * step)),
                      Math.max(0, Math.min(1, current.v + direction[1] * step)));
                  },
                },
                  h('span', { className: 'utb-annot-picker-sv-thumb', style: { left: `${annotPicker.s * 100}%`, top: `${(1 - annotPicker.v) * 100}%` } })),
                h('div', { className: 'utb-annot-picker-tools' },
                  h('button', {
                    type: 'button', className: 'utb-annot-picker-eyedrop', 'data-utb-annot-eyedrop': 'true',
                    'aria-label': '屏幕吸管取色',
                    title: eyedropSupported ? '屏幕吸管：点击后在屏幕上采样颜色' : '屏幕吸管：当前浏览器不支持 EyeDropper API',
                    disabled: annotColorDisabled || !eyedropSupported,
                    onClick: pickScreenColor,
                  }, eyedropIcon),
                  h('span', {
                    className: 'utb-annot-picker-preview',
                    style: { background: annotColor, borderRadius: '50%', clipPath: 'circle(50%)' },
                    title: `当前颜色 ${annotColor}`,
                  }),
                  h('label', { className: 'utb-annot-picker-hue-wrap', title: '色相（拖动或方向键调整）' },
                    h('span', {
                      className: 'utb-annot-picker-hue-track', 'aria-hidden': true,
                      style: {
                        background: 'linear-gradient(90deg, #ff0000, #ffff00, #00ff00, #00ffff, #0000ff, #ff00ff, #ff0000)',
                        borderRadius: '999px', overflow: 'hidden', clipPath: 'inset(0 round 999px)',
                      },
                    }),
                    h('span', {
                      className: 'utb-annot-picker-hue-thumb', 'aria-hidden': true,
                      style: {
                        left: `${(annotPicker.h / 360) * 100}%`, background: annotHsvToHex(annotPicker.h, 1, 1),
                        borderRadius: '50%', clipPath: 'circle(50%)',
                      },
                    }),
                    h('input', {
                      type: 'range', className: 'utb-annot-picker-hue', min: 0, max: 360, step: 1,
                      value: String(Math.round(annotPicker.h)), 'aria-label': '色相', title: '色相',
                      'data-utb-annot-picker-hue': 'true', disabled: annotColorDisabled,
                      onChange: (e) => applyPickerHsv(Number(e.target.value), annotPickerRef.current.s, annotPickerRef.current.v),
                    }))),
                h('div', { className: 'utb-annot-color-encoding', 'data-utb-annot-color-encoding': annotColorFormat }, encodingFields, formatControl)))),
          h('label', { className: 'utb-annot-check', title: '粗细（1–20 画布 px）' },
            h('span', null, '粗细'),
            h('input', {
              type: 'number',
              className: 'utb-num utb-annot-width',
              min: 1,
              max: 20,
              step: 1,
              value: String(annotWidth),
              'aria-label': '粗细',
              'data-utb-annot-field': 'width',
              disabled: annotTool === 'text' || annotTool === 'eraser' || annotIsSelectionTool(annotTool),
              onChange: (e) => {
                const numeric = Number(e.target.value);
                if (!Number.isFinite(numeric) || String(e.target.value).trim() === '') return;
                changeAnnotStyle({ width: clampNumber(Math.round(numeric), 1, 20) });
              },
            })),
          // v2 §11.4：横栏右侧（粗细之后）的可见文案按钮；仅模式内可见、无二次确认、空态禁用。
          // 「粗细」之后：把当前页面连同标注截成一张图，加入聊天框附件。
          // 禁用条件与「清除画布」同源（没有可视画面 / 正在截图都不派发）。
          h('button', {
            type: 'button',
            className: 'utb-btn utb-annot-shot',
            'aria-label': '截图（含标注）',
            title: '把当前画面连同标注一起截图，加入聊天框附件',
            'data-utb-annot-action': 'capture',
            'data-utb-annot-shot': annotShotBusy ? 'busy' : (annotReady ? 'ready' : 'unsupported'),
            disabled: !annotReady || annotShotBusy,
            onClick: captureAnnotationShot,
          }, annotShotBusy ? '截图中…' : '截图'),
          !envHasFeature(env, 'noticeBar') && annotShotNotice && h('span', {
            className: 'utb-annot-sync',
            role: 'status',
            'aria-live': 'polite',
            'data-utb-annot-shot-notice': 'true',
          }, annotShotNotice),
          annotSelectionCount() > 0 && h('button', {
            type: 'button',
            className: 'utb-btn utb-annot-delete',
            'aria-label': '删除选中的标注',
            title: '删除选中的标注（Delete / Backspace）',
            'data-utb-annot-action': 'delete-selection',
            'data-utb-annot-selection': String(annotSelectionCount()),
            disabled: !annotReady,
            onClick: () => annotDeleteSelection(),
          }, '删除选中（' + annotSelectionCount() + '）'),
          h('button', {
            type: 'button',
            className: 'utb-btn utb-annot-clear',
            'aria-label': '清除画布',
            title: '清除画布',
            'data-utb-annot-action': 'clear',
            disabled: !annotReady || (!annotShapesRef.current.length && !annotBusy && !annotText),
            onPointerDown: annotClearPointerDown,
            onClick: clearAnnotCanvas,
          }, '清除画布'))
      }

      /** 公共区：状态栏。控制权 / 实测帧率与延迟 / 已选标注 / 同步状态 / 活动摘要。 */
      /** 公共区：标注图层（跨环境共用）。无页面环境下由合成映射覆盖空白画布。 */
      function shellAnnotTextInput() {
        return annotText ? h('input', {
         key: 'annot-text-input-' + annotText.id,
         className: 'utb-annot-text-input',
         ref: annotInputRef,
         type: 'text',
         maxLength: 200,
         defaultValue: '',
         'aria-label': '标注文字',
         autoFocus: true,
         style: {
           left: annotText.left,
           top: annotText.top,
           width: 220,
           height: Math.max(18, annotText.fontSize * 1.4),
           fontSize: annotText.fontSize,
           color: annotText.color,
           borderColor: annotText.color,
         },
         onKeyDown: annotTextKey,
         onBlur: () => commitAnnotText(),
         onCompositionStart: () => { annotComposingRef.current = true; },
         onCompositionEnd: () => { annotComposingRef.current = false; },
        }) : null;
      }

      function shellAnnotLayer() {
        return h('svg', {
                  className: 'utb-annot-layer',
                  ref: annotSvgRef,
                  'data-utb-annot-layer': 'true',
                  'data-utb-annot-space': 'canvas-css-px',
                  'data-utb-annot-sync': annotSyncState,
                  'data-utb-annot-revision': String(annotSyncRevision),
                  'data-utb-annot-active-tool': annotTool,
                  'data-utb-annot-selection-count': String(annotSelectionCount()),
                  role: 'img',
                  'aria-label': '标注画布',
                  tabIndex: annotOn ? 0 : -1,
                  viewBox: annotMapNow
                    ? `${annotMapNow.cx} ${annotMapNow.cy} ${annotMapNow.w} ${annotMapNow.h}`
                    : '0 0 1 1',
                  preserveAspectRatio: 'none',
                  style: {
                    position: 'absolute',
                    left: annotMapNow ? annotMapNow.painted.left - annotMapNow.boxRect.left : 0,
                    top: annotMapNow ? annotMapNow.painted.top - annotMapNow.boxRect.top : 0,
                    width: blenderView ? '100%' : annotMapNow ? annotMapNow.painted.width : 1,
                    height: blenderView ? '100%' : annotMapNow ? annotMapNow.painted.height : 1,
                    overflow: 'hidden',
                    zIndex: 2,
                    display: annotMapNow ? 'block' : 'none',
                    pointerEvents: annotOn ? 'auto' : 'none',
                    cursor: annotOn
                      ? (annotMoveRef.current.active && annotMoveRef.current.dragging ? 'grabbing'
                        : annotTool === 'select' || annotTool === 'marquee' ? annotHoverRef.current
                          : annotTool === 'text' ? 'text'
                            : 'crosshair')
                      : 'default',
                    touchAction: 'none',
                    userSelect: 'none',
                  },
                  onPointerDown: onAnnotPointerDown,
                  onPointerMove: onAnnotPointerMove,
                  onPointerUp: onAnnotPointerUp,
                  onPointerCancel: onAnnotPointerCancel,
                  onLostPointerCapture: onAnnotPointerCancel,
                  onPointerLeave: () => annotSetHoverCursor('default'),
                },
                  // 选中光晕先画：同一几何用品牌色加粗描边垫在图形下面，图形本体仍保持原色。
                  annotVisibleShapes.map((shape) => (annotSelectionRef.current.has(shape.id)
                    ? renderAnnotShape(shape, {
                      key: 'annot-halo-' + shape.id,
                      className: 'utb-annot-select-halo',
                      'data-utb-annot-halo': shape.id,
                      'data-utb-annot-state': 'halo',
                      'data-utb-annot-selected': 'true',
                    })
                    : null)),
                  annotVisibleShapes.map((shape) => renderAnnotShape(shape, {
                    'data-utb-annot-selected': annotSelectionRef.current.has(shape.id) ? 'true' : 'false',
                  })),
                  // 选中态：每个选中图形一组「行进蚂蚁」框（白底 + 蓝色虚线 + 蓝色淡填充），
                  // 保证在浅色/深色页面上都能一眼看出；纯面板视觉，不进 Host 截图、不改图形数据。
                  annotVisibleShapes.map((shape) => {
                    if (!annotSelectionRef.current.has(shape.id)) return null;
                    const box = annotShapeBounds(shape);
                    if (!box) return null;
                    const rect = { x: box.x, y: box.y, width: box.w, height: box.h, rx: 2 };
                    return h('g', {
                      key: 'annot-select-' + shape.id,
                      className: 'utb-annot-select-group',
                      'data-utb-annot-select-box': shape.id,
                    },
                      h('rect', Object.assign({}, rect, { className: 'utb-annot-select-fill' })),
                      h('rect', Object.assign({}, rect, { className: 'utb-annot-select-edge' })),
                      h('rect', Object.assign({}, rect, { className: 'utb-annot-select-ants' })));
                  }),
                  annotSelectionCount() > 1 && (() => {
                     const box = annotSelectionBounds();
                     if (!box) return null;
                     const rect = { x: box.x, y: box.y, width: box.w, height: box.h, rx: 2 };
                     return h('g', { key: 'annot-group-bounds', className: 'utb-annot-select-group', 'data-utb-annot-group-box': 'true' },
                       h('rect', Object.assign({}, rect, { className: 'utb-annot-select-edge' })),
                       h('rect', Object.assign({}, rect, { className: 'utb-annot-select-ants' })));
                   })(),
                   h('g', { key: 'annot-draft', 'data-utb-annot-state': 'draft', ref: annotDraftRef }));
      }

      /** 公共区：无页面环境的合成标注映射——画布即视图尺寸，painted 覆盖整块。 */
      function annotBlenderMap() {
        const box = blenderBoxRef.current;
        if (!box || !blenderStatus.width) return null;
        const boxRect = box.getBoundingClientRect();
        if (!(boxRect.width > 0) || !(boxRect.height > 0)) return null;
        const { width: w, height: h } = envDefaultSize('three-d');
        return { painted: boxRect, boxRect, cx: 0, cy: 0, w, h, sx: boxRect.width / w, sy: boxRect.height / h };
      }

      function annotBlankMap() {
        const box = document.querySelector('.utb-box[data-utb-shell="blank-box"]');
        if (!box) return null;
        const boxRect = box.getBoundingClientRect();
        if (!(boxRect.width > 0) || !(boxRect.height > 0)) return null;
        const bw = Math.max(1, Number(width) || 1024);
        const bh = Math.max(1, Number(height) || 768);
        // painted 与 boxRect 同为视口坐标：annotInside 直接用 clientX 比较，annotToCanvas 再除以 sx/sy。
        const painted = { left: boxRect.left, top: boxRect.top, width: boxRect.width, height: boxRect.height };
        return { painted, boxRect, cx: 0, cy: 0, w: bw, h: bh, sx: painted.width / bw, sy: painted.height / bh };
      }

      function annotAndroidMap() {
        const screen = androidAnnotScreenRef.current;
        const target = androidTargetRef.current;
        if (!screen || !target || !androidAnnotationRef.current?.loaded) return null;
        const stage = screen.closest('.utb-stage');
        if (!stage) return null;
        const screenRect = screen.getBoundingClientRect();
        const stageRect = stage.getBoundingClientRect();
        if (!(screenRect.width > 0) || !(screenRect.height > 0)) return null;
        const w = target.width;
        const h = target.height;
        if (!(w > 0 && h > 0)) return null;
        return {
          painted: { left: screenRect.left, top: screenRect.top, width: screenRect.width, height: screenRect.height },
          boxRect: stageRect, cx: 0, cy: 0, w, h,
          sx: screenRect.width / w, sy: screenRect.height / h,
        };
      }
