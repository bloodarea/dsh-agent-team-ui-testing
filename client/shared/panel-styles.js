    const CSS = `
.utb { height: 100%; min-height: 0; display: flex; flex-direction: column; color: var(--dsw-alias-label-primary); background: var(--dsw-alias-bg-base); font: 13px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
.utb * { box-sizing: border-box; }
.utb-top { display: flex; align-items: center; gap: 10px; flex: 0 0 auto; min-height: 44px; padding: 6px 10px; background: var(--dsw-alias-bg-layer-1); border-bottom: 1px solid var(--dsw-alias-border-l1); }
.utb-env-icon { display: grid; place-items: center; width: 30px; height: 30px; flex: 0 0 auto; color: var(--dsw-alias-label-secondary); background: var(--dsw-alias-bg-base); border: 1px solid var(--dsw-alias-border-l1); border-radius: 9px; }
.utb-env-text { display: flex; align-items: center; min-height: 30px; min-width: 0; }
.utb-env-title { font-size: 13px; font-weight: 600; line-height: 17px; color: var(--dsw-alias-label-primary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.utb-env-pick { position: relative; display: inline-flex; align-items: center; flex: 0 0 auto; }
.utb-select { appearance: none; -webkit-appearance: none; height: 26px; padding: 0 26px 0 10px; font: inherit; font-size: 12px; color: var(--dsw-alias-label-primary); background: var(--dsw-alias-bg-base); border: 1px solid var(--dsw-alias-border-l2); border-radius: 8px; cursor: pointer; }
.utb-select:focus-visible { outline: 2px solid var(--dsw-alias-brand-primary); outline-offset: 1px; }
.utb-select option:disabled { color: var(--dsw-alias-label-secondary); }
.utb-env-caret { position: absolute; right: 7px; display: grid; place-items: center; pointer-events: none; color: var(--dsw-alias-label-secondary); }
.utb-env-error { max-width: 220px; font-size: 11px; line-height: 14px; color: #f59e0b; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.utb-sr { position: absolute; width: 1px; height: 1px; margin: -1px; padding: 0; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0; }
.utb-bar { display: flex; align-items: center; gap: 4px; padding: 6px 8px; flex: 0 0 auto; background: var(--dsw-alias-bg-layer-1); border-bottom: 1px solid var(--dsw-alias-border-l1); }
.utb-btn { display: inline-flex; align-items: center; justify-content: center; width: 28px; height: 28px; padding: 0; flex: 0 0 auto; color: var(--dsw-alias-label-secondary); background: transparent; border: 1px solid transparent; border-radius: 6px; cursor: pointer; }
.utb-btn:hover:not(:disabled) { color: var(--dsw-alias-label-primary); background: var(--dsw-alias-bg-layer-2); }
.utb-btn[aria-pressed="true"] { color: var(--dsw-alias-brand-primary); background: var(--dsw-alias-bg-layer-2); }
.utb-btn:disabled { opacity: .38; cursor: not-allowed; }
.utb-addr { flex: 1 1 auto; min-width: 0; height: 28px; padding: 0 10px; font: inherit; color: var(--dsw-alias-label-primary); background: var(--dsw-alias-bg-base); border: 1px solid var(--dsw-alias-border-l1); border-radius: 6px; }
.utb-addr::placeholder { color: var(--dsw-alias-label-secondary); }
.utb-addr[data-invalid="true"] { border-color: var(--dsw-alias-state-error-primary); outline-color: var(--dsw-alias-state-error-primary); }
.utb-addr:focus-visible, .utb-btn:focus-visible, .utb-menu-item:focus-visible, .utb-num:focus-visible, .utb-addr-hist:focus-visible, .utb-addr-audio:focus-visible { outline: 2px solid var(--dsw-alias-brand-primary); outline-offset: 1px; }
.utb-addr-wrap { position: relative; display: flex; align-items: center; flex: 1 1 auto; min-width: 0; }
.utb-addr-wrap .utb-addr { flex: 1 1 auto; padding-right: 56px; }
/* 地址栏内侧的两个按钮：历史（最右，right:2px）与声音（左邻，right:26px）。 */
.utb-addr-hist, .utb-addr-audio { position: absolute; top: 2px; bottom: 2px; display: inline-flex; align-items: center; justify-content: center; width: 24px; padding: 0; border: 0; border-radius: 4px; background: transparent; color: var(--dsw-alias-label-secondary); cursor: pointer; }
.utb-addr-hist { right: 2px; }
.utb-addr-audio { right: 26px; }
.utb-addr-hist:hover, .utb-addr-audio:hover { background: var(--dsw-alias-bg-layer-2); color: var(--dsw-alias-label-primary); }
.utb-addr-hist:disabled, .utb-addr-audio:disabled { opacity: .45; cursor: not-allowed; }
.utb-addr-hist[data-utb-history-toggle="open"] { background: var(--dsw-alias-bg-layer-2); color: var(--dsw-alias-label-primary); }
.utb-addr-audio[aria-pressed="true"], .utb-addr-audio[aria-pressed="true"]:hover { color: var(--dsw-alias-brand-primary); }
.utb-addr-pop { right: 0; left: auto; min-width: 100%; max-width: 560px; max-height: 264px; overflow: auto; }
.utb-addr-pop-head { padding: 4px 8px 6px; font-size: 12px; line-height: 16px; color: var(--dsw-alias-label-secondary); }
.utb-addr-pop-empty { padding: 8px; font-size: 12px; color: var(--dsw-alias-label-secondary); }
.utb-addr-label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.utb-more { position: relative; flex: 0 0 auto; }
.utb-pop { position: absolute; right: 0; top: calc(100% + 4px); z-index: 20; min-width: 208px; padding: 4px; background: var(--dsw-alias-bg-base); border: 1px solid var(--dsw-alias-border-l1); border-radius: 8px; box-shadow: 0 8px 24px rgba(0,0,0,.28); }
.utb-menu-item { display: flex; align-items: center; gap: 8px; width: 100%; padding: 7px 10px; font: inherit; text-align: left; color: var(--dsw-alias-label-primary); background: transparent; border: 0; border-radius: 6px; cursor: pointer; }
.utb-menu-item:hover:not(:disabled) { background: var(--dsw-alias-bg-layer-2); }
.utb-menu-item:disabled { color: var(--dsw-alias-label-secondary); opacity: .6; cursor: not-allowed; }
/* 原生 <select> 的面板侧浮层（浏览器弹层在 UI 图层，帧里看不到）。
   观感复用 .utb-pop 那一套 token；定位由 selectPopLayout 纯函数给出。 */
.utb-select-pop { overflow-y: auto; overflow-x: hidden; padding: 4px; background: var(--dsw-alias-bg-base); border: 1px solid var(--dsw-alias-border-l1); border-radius: 8px; box-shadow: 0 8px 24px rgba(0,0,0,.28); outline: none; }
.utb-select-pop:focus-visible { outline: 2px solid var(--dsw-alias-brand-primary); outline-offset: 1px; }
.utb-select-pop-item { display: block; width: 100%; padding: 4px 8px; font-size: 12px; line-height: 18px; color: var(--dsw-alias-label-primary); border-radius: 6px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; cursor: pointer; }
.utb-context-menu button { background: transparent; font-family: inherit; }
.utb-select-pop-item:hover { background: var(--dsw-alias-bg-layer-2); }
.utb-select-pop-item[data-utb-select-item="active"] { background: var(--dsw-alias-bg-layer-3, var(--dsw-alias-bg-layer-2)); color: var(--dsw-alias-brand-primary); }
.utb-select-pop-item[data-utb-select-item="disabled"] { color: var(--dsw-alias-label-secondary); opacity: .55; cursor: not-allowed; }
/* Canvas 同步/输入本地提示：纯客户端状态，不写 Runtime lastError，不伪造 view revision。 */
.utb-sync-retry { font: inherit; padding: 2px 8px; border-radius: 6px; border: 1px solid var(--dsw-alias-border-l1); background: var(--dsw-alias-bg-layer-2); color: var(--dsw-alias-label-primary); cursor: pointer; }
/* 内部浏览器标签栏（同一个调试视图内，地址栏下方；仅由开关控制显隐，单标签也占行）。 */
.utb-tabs { display: flex; align-items: center; gap: 4px; flex: 0 0 auto; padding: 4px 6px; overflow-x: auto; overflow-y: hidden; border-bottom: 1px solid var(--dsw-alias-border-l1); background: var(--dsw-alias-bg-layer-1); scrollbar-width: thin; }
.utb-tab { display: inline-flex; align-items: center; gap: 4px; flex: 0 0 auto; max-width: 220px; padding: 3px 6px; border: 1px solid var(--dsw-alias-border-l1); border-radius: 6px; background: var(--dsw-alias-bg-layer-2); color: var(--dsw-alias-label-secondary); font: 12px/1.5 inherit; white-space: nowrap; cursor: pointer; }
.utb-tab[aria-selected="true"], .utb-tab[aria-pressed="true"] { color: var(--dsw-alias-label-primary); border-color: var(--dsw-alias-brand-primary); background: var(--dsw-alias-bg-layer-3, var(--dsw-alias-bg-layer-2)); }
.utb-tab-label { overflow: hidden; text-overflow: ellipsis; }
.utb-tab-close { flex: 0 0 auto; width: 18px; height: 18px; padding: 0; border: 0; border-radius: 4px; background: transparent; color: inherit; font: 14px/18px inherit; cursor: pointer; }
.utb-tab-close:hover { background: var(--dsw-alias-bg-layer-2); }
/* 标签保活锁（人力开关，仅面板）：每个标签最左侧，未锁定为弱色描边，锁定为品牌色实心。 */
.utb-tab-lock { display: inline-flex; align-items: center; justify-content: center; flex: 0 0 auto; width: 18px; height: 18px; padding: 0; border: 0; border-radius: 4px; background: transparent; color: var(--dsw-alias-state-success-primary); cursor: pointer; }
.utb-tab-lock:hover { background: var(--dsw-alias-bg-layer-2); }
.utb-tab-lock[data-utb-tab-locked="true"] { color: var(--dsw-alias-state-warn-primary); }
.utb-tab-lock:disabled { opacity: .45; cursor: default; }
.utb-tab-new { display: inline-flex; align-items: center; justify-content: center; flex: 0 0 auto; width: 24px; height: 22px; padding: 0; border: 1px solid var(--dsw-alias-border-l1); border-radius: 6px; background: var(--dsw-alias-bg-layer-2); color: var(--dsw-alias-label-secondary); font: 16px/20px inherit; cursor: pointer; }
.utb-tab-new:hover { color: var(--dsw-alias-label-primary); }
.utb-tab-new:disabled { opacity: .45; cursor: default; }
/* Preview geometry stays fixed while notices and their actions change. */
.utb-tab-note { display: flex; flex: 0 0 28px; box-sizing: border-box; height: 28px; min-width: 0; align-items: center; gap: 8px; padding: 0 8px; border-bottom: 1px solid var(--dsw-alias-border-l1); background: var(--dsw-alias-bg-layer-1); color: var(--dsw-alias-label-secondary); font-size: 12px; line-height: 18px; }
.utb-tab-note > a, .utb-tab-note > button { flex: 0 0 auto; white-space: nowrap; }
.utb-tab-note-text { flex: 1 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.utb-tabs-glyph { font-size: 13px; line-height: 1; }
.utb-size { display: flex; align-items: center; gap: 8px; padding: 6px 8px; flex: 0 0 auto; flex-wrap: wrap; row-gap: 4px; font-size: 12px; color: var(--dsw-alias-label-secondary); background: var(--dsw-alias-bg-layer-1); border-bottom: 1px solid var(--dsw-alias-border-l1); }
/* P0-D 标注栏（用户 2026-11-02 要求）：独立横栏，正常单行 41px，窄面板换行不覆盖预览区。 */
.utb-annot-bar { display: flex; align-items: center; gap: 6px; padding: 6px 8px; flex: 0 0 auto; flex-wrap: wrap; row-gap: 4px; min-height: 41px; font-size: 12px; color: var(--dsw-alias-label-secondary); background: var(--dsw-alias-bg-layer-1); border-bottom: 1px solid var(--dsw-alias-border-l1); }
.utb-annot-group { display: inline-flex; align-items: center; gap: 4px; flex: 0 0 auto; flex-wrap: wrap; row-gap: 4px; }
.utb-annot-tool { width: 28px; height: 28px; }
.utb-annot-check { display: inline-flex; align-items: center; gap: 4px; flex: 0 0 auto; white-space: nowrap; cursor: pointer; }
.utb-annot-check input:disabled { cursor: not-allowed; }
.utb-annot-color-group { position: relative; display: inline-flex; align-items: center; flex: 0 0 auto; }
.utb-annot-color-trigger { display: inline-flex; align-items: center; gap: 6px; height: 28px; padding: 0 8px; flex: 0 0 auto; border: 1px solid var(--dsw-alias-border-l2); border-radius: 6px; background: var(--dsw-alias-bg-base); color: var(--dsw-alias-label-primary); font: inherit; cursor: pointer; }
.utb-annot-color-trigger:hover:not(:disabled) { background: var(--dsw-alias-bg-layer-2); }
.utb-annot-color-trigger[aria-expanded="true"] { border-color: var(--dsw-alias-brand-primary); }
.utb-annot-color-trigger:disabled { opacity: .55; cursor: not-allowed; }
.utb-annot-color-dot { width: 16px; height: 16px; flex: 0 0 auto; border: 1px solid var(--dsw-alias-border-l2); border-radius: 4px; background: var(--utb-annot-color); }
.utb-annot-color-current { font: 11px/1 ui-monospace, Consolas, monospace; }
.utb-annot-color-caret { color: var(--dsw-alias-label-secondary); font-size: 10px; line-height: 1; }
.utb-annot-color-menu { position: absolute; left: 0; top: calc(100% + 6px); z-index: 40; display: grid; gap: 8px; width: 260px; padding: 10px; border: 1px solid var(--dsw-alias-border-l2); border-radius: 10px; background: var(--dsw-alias-bg-base); color: var(--dsw-alias-label-primary); box-shadow: 0 10px 28px rgba(0, 0, 0, .32); }
.utb-annot-color-menu-head { color: var(--dsw-alias-label-secondary); font-size: 11px; line-height: 1.4; }
.utb-annot-color-menu-sep { height: 1px; background: var(--dsw-alias-border-l1); }
.utb-annot-swatches { display: grid; grid-template-columns: repeat(7, 24px); justify-content: space-between; gap: 8px 0; }
.utb-annot-swatch { position: relative; display: block; width: 24px; height: 24px; padding: 0; flex: 0 0 auto; background: transparent; border: 0; border-radius: 50%; cursor: pointer; }
.utb-annot-swatch-color { display: block; width: 100%; height: 100%; border: 1px solid var(--dsw-alias-border-l2); border-radius: 50%; clip-path: circle(50%); }
.utb-annot-swatch:hover:not(:disabled) .utb-annot-swatch-color { border-color: var(--dsw-alias-label-primary); }
.utb-annot-swatch::after { content: ""; position: absolute; inset: -3px; border: 2px solid transparent; border-radius: 50%; pointer-events: none; }
.utb-annot-swatch[aria-pressed="true"]::after { border-color: var(--dsw-alias-brand-primary); }
.utb-annot-swatch:focus-visible { outline: 2px solid var(--dsw-alias-brand-primary); outline-offset: 3px; border-radius: 50%; }
.utb-annot-swatch-check { display: block; flex: 0 0 auto; pointer-events: none; }
.utb-annot-swatch:disabled { opacity: .55; cursor: not-allowed; }
.utb-annot-color-picker { display: grid; gap: 8px; }
.utb-annot-picker-sv { position: relative; height: 112px; border-radius: 6px; cursor: crosshair; touch-action: none; outline: none; }
.utb-annot-picker-sv:focus-visible { box-shadow: 0 0 0 2px var(--dsw-alias-brand-primary); }
.utb-annot-picker-sv-thumb { position: absolute; width: 12px; height: 12px; transform: translate(-50%, -50%); border: 2px solid #fff; border-radius: 50%; background: transparent; box-shadow: 0 0 0 1px rgba(0, 0, 0, .55), inset 0 0 0 1px rgba(0, 0, 0, .25); pointer-events: none; }
.utb-annot-picker-tools { display: flex; align-items: center; gap: 8px; }
.utb-annot-picker-eyedrop { display: inline-flex; align-items: center; justify-content: center; width: 24px; height: 24px; padding: 0; flex: 0 0 auto; border: 1px solid transparent; border-radius: 6px; background: transparent; color: var(--dsw-alias-label-secondary); cursor: pointer; }
.utb-annot-picker-eyedrop:hover:not(:disabled) { color: var(--dsw-alias-label-primary); background: var(--dsw-alias-bg-layer-2); }
.utb-annot-picker-eyedrop:focus-visible { outline: 2px solid var(--dsw-alias-brand-primary); outline-offset: 1px; }
.utb-annot-picker-eyedrop:disabled { opacity: .45; cursor: not-allowed; }
.utb-annot-picker-preview { width: 24px; height: 24px; flex: 0 0 auto; border: 1px solid var(--dsw-alias-border-l2); border-radius: 50%; box-shadow: inset 0 0 0 1px rgba(255, 255, 255, .2); }
.utb-annot-picker-hue-wrap { position: relative; display: block; flex: 1 1 auto; min-width: 0; height: 24px; cursor: pointer; }
.utb-annot-picker-hue-track { position: absolute; left: 0; right: 0; top: 50%; height: 12px; transform: translateY(-50%); border-radius: 999px; overflow: hidden; background: linear-gradient(90deg, #ff0000, #ffff00, #00ff00, #00ffff, #0000ff, #ff00ff, #ff0000); pointer-events: none; }
.utb-annot-picker-hue-thumb { position: absolute; top: 50%; width: 12px; height: 16px; transform: translate(-50%, -50%); border: 2px solid #fff; border-radius: 999px; box-shadow: 0 0 0 1px rgba(0, 0, 0, .6); pointer-events: none; }
.utb-annot-picker-hue { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; padding: 0; appearance: none; -webkit-appearance: none; opacity: 0; cursor: pointer; background: transparent; border: 0; }
.utb-annot-picker-hue-wrap:focus-within { outline: 2px solid var(--dsw-alias-brand-primary); outline-offset: 2px; border-radius: 6px; }
.utb-annot-picker-hue-wrap:has(.utb-annot-picker-hue:disabled) { opacity: .55; cursor: not-allowed; }
.utb-annot-color-encoding { display: flex; align-items: center; gap: 4px; }
.utb-annot-color-field { display: flex; align-items: center; gap: 3px; flex: 1 1 0; min-width: 0; color: var(--dsw-alias-label-secondary); font-size: 10px; }
.utb-annot-color-field-input { flex: 1 1 auto; min-width: 0; width: 0; height: 26px; padding: 2px 4px; border: 1px solid var(--dsw-alias-border-l1); border-radius: 5px; background: var(--dsw-alias-bg-base); color: var(--dsw-alias-label-primary); font: 11px/1.4 ui-monospace, Consolas, monospace; text-align: center; }
.utb-annot-color-field-input { appearance: textfield; -moz-appearance: textfield; }
.utb-annot-color-field-input::-webkit-inner-spin-button, .utb-annot-color-field-input::-webkit-outer-spin-button { margin: 0; -webkit-appearance: none; }
.utb-annot-color-field-input:focus-visible { outline: 2px solid var(--dsw-alias-brand-primary); outline-offset: -2px; }
.utb-annot-color-field-input:disabled { opacity: .55; cursor: not-allowed; }
.utb-annot-hex { flex: 1 1 auto; min-width: 0; height: 26px; padding: 2px 7px; border: 1px solid var(--dsw-alias-border-l1); border-radius: 6px; background: var(--dsw-alias-bg-base); color: var(--dsw-alias-label-primary); font: 12px/1.4 ui-monospace, Consolas, monospace; }
.utb-annot-hex:focus-visible { outline: 2px solid var(--dsw-alias-brand-primary); outline-offset: -2px; }
.utb-annot-hex[aria-invalid="true"] { border-color: var(--dsw-alias-state-error-primary); }
.utb-annot-hex:disabled { opacity: .55; cursor: not-allowed; }
.utb-annot-color-format { position: relative; display: inline-flex; flex: 0 0 auto; }
.utb-annot-color-format-btn { display: inline-flex; align-items: center; gap: 4px; height: 24px; padding: 0 6px 0 9px; border: 1px solid var(--dsw-alias-border-l1); border-radius: 5px; background: var(--dsw-alias-bg-base); color: var(--dsw-alias-label-primary); font: 11px/1 ui-monospace, Consolas, monospace; cursor: pointer; }
.utb-annot-color-format-btn:hover:not(:disabled) { background: var(--dsw-alias-bg-layer-2); }
.utb-annot-color-format-btn[aria-expanded="true"] { border-color: var(--dsw-alias-brand-primary); }
.utb-annot-color-format-btn:disabled { opacity: .55; cursor: not-allowed; }
.utb-annot-color-format-caret { color: var(--dsw-alias-label-secondary); font-size: 9px; }
.utb-annot-color-format-menu { position: absolute; right: 0; bottom: calc(100% + 4px); z-index: 1; display: grid; gap: 1px; min-width: 68px; padding: 4px; border: 1px solid var(--dsw-alias-border-l2); border-radius: 7px; background: var(--dsw-alias-bg-base); box-shadow: 0 8px 20px rgba(0, 0, 0, .3); }
.utb-annot-color-format-option { padding: 5px 8px; border: 0; border-radius: 4px; background: transparent; color: var(--dsw-alias-label-primary); font: 11px/1.2 ui-monospace, Consolas, monospace; text-align: left; cursor: pointer; }
.utb-annot-color-format-option:hover { background: var(--dsw-alias-bg-layer-2); }
.utb-annot-color-format-option[aria-selected="true"] { background: var(--dsw-alias-bg-layer-2); color: var(--dsw-alias-brand-primary); }
.utb-annot-width { width: 54px; }
/* v2：横栏右侧的可见文案按钮「清除画布」（§11.4）与状态栏同步提示（§11.3）。 */
.utb-annot-shot { width: auto; min-width: 0; height: 28px; padding: 0 10px; font-size: 12px; line-height: 1; white-space: nowrap; border-color: var(--dsw-alias-border-l1); background: var(--dsw-alias-bg-base); }
.utb-annot-clear { width: auto; min-width: 0; height: 28px; padding: 0 10px; margin-left: auto; font-size: 12px; line-height: 1; white-space: nowrap; border-color: var(--dsw-alias-border-l1); background: var(--dsw-alias-bg-base); }
.utb-annot-delete { width: auto; min-width: 0; height: 28px; padding: 0 10px; font-size: 12px; line-height: 1; white-space: nowrap; border-color: var(--dsw-alias-border-l1); background: var(--dsw-alias-bg-base); }
/* 选中态（选择/框选）：品牌色光晕 + 半透明包围框 + 并行胶囊；纯面板 SVG 视觉，不进截图、不改图形数据。 */
.utb-annot-select-halo { opacity: .4; pointer-events: none; }
.utb-annot-select-halo * { stroke: #0b6bff !important; fill: none !important; stroke-width: 8 !important; vector-effect: non-scaling-stroke; }
.utb-annot-select-halo polygon { fill: #0b6bff !important; stroke: #0b6bff !important; }
.utb-annot-select-halo text { fill: #0b6bff !important; stroke: none !important; }
.utb-annot-select-group { pointer-events: none; }
.utb-annot-select-fill { fill: rgba(11, 107, 255, .16); stroke: none; pointer-events: none; }
.utb-annot-select-edge { fill: none; stroke: #fff; stroke-width: 3; vector-effect: non-scaling-stroke; pointer-events: none; }
.utb-annot-select-ants { fill: none; stroke: #0b6bff; stroke-width: 1.6; stroke-dasharray: 5 3; vector-effect: non-scaling-stroke; pointer-events: none; animation: utb-annot-ants 1s linear infinite; }
@keyframes utb-annot-ants { to { stroke-dashoffset: -8; } }
@media (prefers-reduced-motion: reduce) { .utb-annot-select-ants { animation: none; } }
.utb-annot-selected-status { flex: 0 0 auto; color: var(--dsw-alias-brand-primary); font-variant-numeric: tabular-nums; white-space: nowrap; }
.utb-annot-marquee-box { fill: color-mix(in srgb, var(--dsw-alias-brand-primary) 10%, transparent); stroke: var(--dsw-alias-brand-primary); stroke-width: 1; stroke-dasharray: 4 3; vector-effect: non-scaling-stroke; pointer-events: none; }
.utb-annot-sync { flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--dsw-alias-state-warn-primary); }
.utb-annot-layer { display: block; overflow: hidden; }
.utb-annot-layer:focus-visible { outline: 2px solid var(--dsw-alias-brand-primary); outline-offset: -2px; }
.utb-annot-text-input { position: absolute; margin: 0; padding: 0 2px; font-family: system-ui, -apple-system, "Segoe UI", sans-serif; font-weight: 400; line-height: 1.2; background: var(--dsw-alias-bg-base); border: 1px dashed currentColor; border-radius: 2px; outline: none; z-index: 3; }
/* 选元素模式：纯面板 DOM 的悬浮框（pointer-events:none，被 .utb-box 裁剪，不进 Host 截图）。 */
.utb-pick-layer { position: absolute; inset: 0; overflow: hidden; pointer-events: none; z-index: 3; }
.utb-pick-outline { position: absolute; pointer-events: none; border: 2px solid var(--dsw-alias-brand-primary); border-radius: 1px; background: color-mix(in srgb, var(--dsw-alias-brand-primary) 12%, transparent); box-shadow: 0 0 0 1px rgba(0, 0, 0, .28); }
.utb-pick-tag { position: absolute; max-width: 100%; padding: 1px 5px; font: 11px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace; color: #fff; background: var(--dsw-alias-brand-primary); border-radius: 4px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; pointer-events: none; }
.utb-pick-note { color: var(--dsw-alias-brand-primary); }
.utb-pick-note[data-utb-pick-status="ok"] { color: var(--dsw-alias-state-success-primary); }
.utb-pick-note[data-utb-pick-status="error"] { color: var(--dsw-alias-state-error-primary); }
.utb-num { width: 62px; height: 26px; padding: 0 6px; font: inherit; font-size: 12px; color: var(--dsw-alias-label-primary); background: var(--dsw-alias-bg-base); border: 1px solid var(--dsw-alias-border-l1); border-radius: 6px; }
.utb-num:disabled { opacity: .55; cursor: not-allowed; }
.utb-size-left { display: flex; align-items: center; gap: 6px; flex: 0 0 auto; flex-wrap: wrap; row-gap: 4px; }
.utb-size-right { display: flex; align-items: center; gap: 6px; flex: 1 1 auto; flex-wrap: wrap; row-gap: 4px; justify-content: flex-end; min-width: 0; }
.utb-pos { width: 58px; }
.utb-pos-label { flex: 0 0 auto; font-variant-numeric: tabular-nums; }
.utb-check { display: inline-flex; align-items: center; gap: 5px; cursor: pointer; }
/* 用户 2026-11-03 第 1/4 条：分页选择器（填充/外框、拖拽/适应窗口）。 */
.utb-seg { display: inline-flex; align-items: stretch; height: 24px; flex: 0 0 auto; border: 1px solid var(--dsw-alias-border-l1); border-radius: 7px; overflow: hidden; background: var(--dsw-alias-bg-base); }
.utb-seg-btn { display: inline-flex; align-items: center; justify-content: center; gap: 2px; height: 100%; padding: 0 5px; font: inherit; font-size: 12px; line-height: 22px; color: var(--dsw-alias-label-secondary); background: transparent; border: 0; border-right: 1px solid var(--dsw-alias-border-l1); cursor: pointer; white-space: nowrap; }
.utb-seg-dot { width: 8px; height: 8px; flex: 0 0 8px; display: block; }
.utb-seg-btn:last-child { border-right: 0; }
.utb-seg-btn:hover:not(:disabled) { color: var(--dsw-alias-label-primary); background: var(--dsw-alias-bg-layer-2); }
.utb-seg-btn[aria-pressed="true"] { color: var(--dsw-alias-brand-primary); background: color-mix(in srgb, var(--dsw-alias-brand-primary) 12%, transparent); }
.utb-seg-btn:disabled { opacity: .38; cursor: not-allowed; }
.utb-seg-btn:focus-visible { outline: 2px solid var(--dsw-alias-brand-primary); outline-offset: -2px; }
.utb-dim { font-variant-numeric: tabular-nums; }
.utb-num.utb-zoom { width: 54px; text-align: right; }
.utb-stage {
  position: relative; flex: 1 1 auto; min-height: 0; overflow: auto;
  display: flex; align-items: safe center; justify-content: safe center;
  background-color: var(--dsw-alias-bg-layer-2);
  background-image: radial-gradient(color-mix(in srgb, var(--dsw-alias-label-secondary) 19%, transparent) .75px, transparent .75px);
  background-size: 16px 16px;
}
.utb-box { flex: 0 0 auto; overflow: hidden; background: var(--dsw-alias-bg-base); }
.utb-box[data-fitted="true"] { box-shadow: 0 0 0 1px var(--dsw-alias-border-l2); }
/* Canvas blank = dark checkerboard (user request). Fixed host px, not view.scale. The <img>
   above it covers the box whenever the frame proves the whole viewport (O=0), so old pixels
   are unchanged; only true composited blank shows through. */
.utb-box[data-utb-canvas="on"] {
  background-color: ${CANVAS_CHECKER.dark};
  background-image: repeating-conic-gradient(${CANVAS_CHECKER.dark} 0% 25%, ${CANVAS_CHECKER.light} 0% 50%);
  background-size: ${CANVAS_CHECKER.size * 2}px ${CANVAS_CHECKER.size * 2}px;
  background-position: 0 0;
}
.utb-frame { display: block; border: 0; background: #fff; }
.utb-empty { max-width: 320px; padding: 24px; text-align: center; color: var(--dsw-alias-label-secondary); }
.utb-empty strong { display: block; margin-bottom: 6px; color: var(--dsw-alias-label-primary); font-weight: 600; }
.utb-tab-note[data-uts-config-error], .utb-tab-note.utb-address-error { color: var(--dsw-alias-state-error-primary); }
.utb-status { display: flex; align-items: center; gap: 8px; flex: 0 0 auto; height: 26px; padding: 0 10px; font-size: 11.5px; color: var(--dsw-alias-label-secondary); background: var(--dsw-alias-bg-layer-1); border-top: 1px solid var(--dsw-alias-border-l1); }
.utb-mode { display: inline-flex; align-items: center; gap: 6px; flex: 0 0 auto; font-weight: 500; }
.utb-mode[data-mode="idle"] { color: var(--dsw-alias-state-success-primary); }
.utb-mode[data-mode="human"] { color: var(--dsw-alias-state-warn-primary); }
.utb-mode[data-mode="agent"] { color: var(--dsw-alias-brand-primary); }
.utb-dot { width: 6px; height: 6px; border-radius: 50%; background: currentColor; box-shadow: 0 0 0 2px color-mix(in srgb, currentColor 22%, transparent); }
.utb-mode[data-mode="agent"] .utb-dot { animation: utb-pulse 1.4s ease-in-out infinite; }
@keyframes utb-pulse { 0%, 100% { opacity: 1; } 50% { opacity: .35; } }
.utb-sep { width: 1px; height: 11px; flex: 0 0 auto; background: var(--dsw-alias-border-l1); }
.utb-perf { flex: 0 0 auto; font-variant-numeric: tabular-nums; color: var(--dsw-alias-label-secondary); }
.utb-gap { flex: 1 1 auto; min-width: 8px; }
.utb-activity { flex: 0 1 auto; min-width: 0; max-width: 62%; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; color: var(--dsw-alias-label-secondary); }
@media (prefers-reduced-motion: reduce) { .utb-mode[data-mode="agent"] .utb-dot { animation: none; } }
.utb-menu-row.utb-menu-row { display: flex; flex-direction: row; align-items: center; justify-content: flex-start; align-self: stretch; gap: 6px; width: 100%; min-height: 34px; margin: 0; padding: 6px 8px; font: inherit; font-size: 13px; line-height: 20px; text-align: left; color: var(--dsw-alias-label-primary); background: transparent; border: 0; border-radius: 12px; cursor: pointer; }
.utb-menu-row.utb-menu-row > span { flex: 1 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: left; }
.utb-menu-row.utb-menu-row > svg { flex: 0 0 auto; }
.utb-menu-row.utb-menu-row:hover { background: rgba(164, 183, 229, 0.14); background: color-mix(in srgb, var(--dsw-alias-label-primary) 14%, transparent); }
.utb-menu-row.utb-menu-row:focus-visible { outline: 2px solid var(--dsw-alias-brand-primary); outline-offset: -2px; }
/* 视图层没有该环境时的占位：问号图标 + 说明，不留空白面板 */
/* 公共区：无视图环境的禁用态外壳（渲染结构，不派发操作）。 */
/* 公共区：无视图环境的空白画布（可画标注）。 */
.utb-box[data-utb-shell="blank-box"] {
  display: grid;
  place-items: center;
  /* 视图窗：与 web 的页面框同语义——独立表面 + 边框 + 不超出预览区，标注只画在窗内。 */
  max-width: 100%;
  max-height: 100%;
  background: var(--dsw-alias-bg-base);
  box-shadow: 0 0 0 1px var(--dsw-alias-border-l2), 0 8px 24px rgba(0, 0, 0, .32);
}
.utb-blank-hint { max-width: calc(100% - 16px); padding: 12px; text-align: center; font-size: 12px; line-height: 18px; color: var(--dsw-alias-label-secondary); overflow-wrap: anywhere; }
.utb-stage.utb-blender-stage { position: relative; display: flex; min-height: 0; overflow: auto; }
.utb-blender-box { position: relative; flex: none; margin: auto; }
.utb-blender-timeline { flex: none; width: 100%; min-width: 0; }
.utb-blender-timeline img { display: block; width: 100%; height: auto; touch-action: none; user-select: none; }
.utb-blender-box img { display: block; width: 100%; height: 100%; touch-action: none; user-select: none; }
.utb-blender-stage > .utb-blank-hint { position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%); width: max-content; z-index: 3; background: var(--dsw-alias-bg-shell); }
.utb-blender-stage > .utb-blank-hint .utb-btn { padding-inline: 6px; width: auto; white-space: nowrap; }
.utb-blender-project { display: flex; flex: 1 1 180px; min-width: 0; align-items: center; gap: 4px; }
.utb-blender-project .utb-addr { padding-right: 28px; text-overflow: ellipsis; }
.utb-blender-project-picker[aria-expanded="true"] { background: var(--dsw-alias-bg-layer-2); color: var(--dsw-alias-label-primary); }
.utb-file-dialog, .utb-file-dialog * { box-sizing: border-box; }
.utb-file-dialog { width: min(980px, calc(100vw - 32px)); height: min(680px, calc(100dvh - 48px)); max-width: none; max-height: none; margin: auto; padding: 0; border: 1px solid var(--dsw-alias-border-l2, #515151); border-radius: 9px; color: var(--dsw-alias-label-primary, #eee); background: var(--dsw-alias-bg-base, #242424); font: 13px/1.5 system-ui, sans-serif; box-shadow: 0 20px 70px #0008; overflow: hidden; }
.utb-file-dialog[open] { display: flex; flex-direction: column; }
.utb-file-dialog::backdrop { background: #0008; }
.utb-file-dialog button, .utb-file-dialog input, .utb-file-dialog select { color: inherit; font: inherit; }
.utb-file-dialog button { cursor: pointer; }
.utb-file-dialog button:disabled { opacity: .4; cursor: default; }
.utb-file-dialog :focus-visible { outline: 2px solid var(--dsw-alias-brand-primary, #6399ed); outline-offset: -2px; }
.utb-file-dialog input, .utb-file-dialog select { min-width: 0; border: 1px solid var(--dsw-alias-border-l1, #444); border-radius: 4px; background: var(--dsw-alias-bg-base, #202020); }
.utb-file-title { display: flex; align-items: center; gap: 10px; margin: 0; padding: 8px 10px 8px 14px; flex: none; font-size: 13px; font-weight: 600; background: var(--dsw-alias-bg-layer-1, #303030); }
.utb-file-title > span { min-width: 0; flex: 1; font-size: 12px; font-weight: 400; color: var(--dsw-alias-label-secondary, #aaa); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.utb-file-title > button { border: 0; background: transparent; width: 26px; height: 26px; font-size: 22px; line-height: 1; border-radius: 4px; }
.utb-file-title > button:hover { background: var(--dsw-alias-bg-layer-2, #444); }
.utb-file-toolbar { display: flex; gap: 6px; align-items: center; flex: none; padding: 7px 10px; background: var(--dsw-alias-bg-layer-1, #303030); border-bottom: 1px solid var(--dsw-alias-border-l1, #444); }
.utb-file-icon-button { display: grid; place-items: center; width: 28px; height: 28px; flex: none; padding: 0; border: 1px solid transparent; border-radius: 4px; background: var(--dsw-alias-bg-layer-2, #414141); }
.utb-file-icon-button:hover:not(:disabled) { background: var(--dsw-alias-bg-layer-3, #555); }
.utb-file-icon-button[aria-pressed="true"] { color: var(--dsw-alias-label-primary, #eee); background: var(--dsw-alias-bg-layer-3, #454545); border-color: var(--dsw-alias-label-tertiary, #888); }
.utb-file-nav, .utb-file-views { display: flex; gap: 1px; flex: none; }
.utb-file-location { display: flex; align-items: center; flex: 1; min-width: 100px; gap: 5px; }
.utb-file-root { flex: none; font-size: 11px; color: var(--dsw-alias-label-secondary, #aaa); }
.utb-file-location > input { width: 100%; height: 28px; padding: 0 8px; }
.utb-file-search { display: flex; align-items: center; width: clamp(90px, 14vw, 180px); height: 28px; padding: 0 6px; gap: 4px; background: var(--dsw-alias-bg-base, #202020); border: 1px solid var(--dsw-alias-border-l1, #444); border-radius: 4px; }
.utb-file-search > svg { flex: none; }
.utb-file-search > input { width: 100%; height: 24px; padding: 0; border: 0; background: transparent; }
.utb-file-options { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 12px; flex: none; padding: 7px 12px; background: var(--dsw-alias-bg-layer-2, #363636); border-bottom: 1px solid var(--dsw-alias-border-l1, #444); }
.utb-file-options > form, .utb-file-options label { display: flex; align-items: center; gap: 8px; }
.utb-file-options input:not([type="checkbox"]), .utb-file-options select { height: 27px; padding: 0 7px; }
.utb-file-options button { padding: 3px 12px; border: 1px solid var(--dsw-alias-border-l2, #555); border-radius: 4px; background: var(--dsw-alias-bg-layer-1, #303030); }
.utb-file-body { display: flex; flex: 1; min-height: 0; }
.utb-file-preview { display: flex; flex-direction: column; flex: 0 0 260px; min-width: 0; padding: 12px; border-right: 1px solid var(--dsw-alias-border-l1, #444); background: var(--dsw-alias-bg-layer-1, #292929); }
.utb-file-preview-heading { color: var(--dsw-alias-label-secondary, #aaa); font-size: 12px; }
.utb-file-preview-surface { display: grid; place-items: center; flex: 1; min-height: 0; overflow: hidden; }
.utb-file-preview-surface > img { display: block; width: 100%; height: 100%; max-height: 100%; object-fit: contain; }
.utb-file-empty { display: flex; align-items: center; flex-direction: column; gap: 12px; padding: 12px; text-align: center; color: var(--dsw-alias-label-secondary, #aaa); }
.utb-file-empty > svg { opacity: .55; }
.utb-file-empty > strong { font-size: 13px; font-weight: 500; }
.utb-file-empty > span { font-size: 12px; line-height: 1.7; }
.utb-file-preview-caption { display: flex; flex-direction: column; gap: 3px; padding-top: 10px; font-size: 12px; overflow-wrap: anywhere; color: var(--dsw-alias-label-secondary, #aaa); }
.utb-file-preview-caption > strong { font-weight: 500; color: var(--dsw-alias-label-primary, #eee); }
.utb-file-browser { display: flex; flex: 1; flex-direction: column; min-width: 0; }
.utb-file-columns { display: grid; grid-template-columns: minmax(0, 1fr) 145px 78px; flex: none; height: 29px; border-bottom: 1px solid var(--dsw-alias-border-l1, #444); background: var(--dsw-alias-bg-layer-1, #303030); }
.utb-file-columns[hidden] { display: none; }
.utb-file-columns > button { padding: 0 9px; text-align: left; border: 0; border-right: 1px solid var(--dsw-alias-border-l1, #444); font-size: 12px; background: transparent; }
.utb-file-columns > button:last-child { border: 0; text-align: right; }
.utb-file-list { flex: 1; min-height: 0; overflow: auto; overscroll-behavior: contain; padding: 3px 0; background: var(--dsw-alias-bg-base, #242424); }
.utb-file-entry { display: grid; grid-template-columns: minmax(0, 1fr) 145px 78px; width: 100%; min-height: 27px; padding: 3px 9px; text-align: left; border: 0; background: transparent; }
.utb-file-entry:nth-child(2n) { background: color-mix(in srgb, var(--dsw-alias-label-primary, white) 3%, transparent); }
.utb-file-entry:hover { background: var(--dsw-alias-bg-layer-2, #3a3a3a); }
.utb-file-entry.is-selected { background: color-mix(in srgb, var(--dsw-alias-brand-primary, #477db8) 55%, transparent); }
.utb-file-entry-name { display: flex; align-items: center; gap: 7px; min-width: 0; }
.utb-file-entry-name > svg { flex: none; color: var(--dsw-alias-label-secondary, #aaa); }
.utb-file-entry.is-folder .utb-file-entry-name > svg { color: #b9a05a; }
.utb-file-entry-name > span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.utb-file-entry-date, .utb-file-entry-size { font-size: 11px; align-self: center; white-space: nowrap; padding-left: 8px; }
.utb-file-entry-size { text-align: right; }
.utb-file-list.is-compact { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); align-content: start; gap: 2px; padding: 6px; }
.utb-file-list.is-compact .utb-file-entry, .utb-file-list.is-grid .utb-file-entry { display: flex; }
.utb-file-list:not(.is-list) .utb-file-entry-date, .utb-file-list:not(.is-list) .utb-file-entry-size { display: none; }
.utb-file-list.is-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(115px, 1fr)); align-content: start; gap: 8px; padding: 12px; }
.utb-file-list.is-grid .utb-file-entry { height: 108px; padding: 10px 6px; justify-content: center; border-radius: 5px; }
.utb-file-list.is-grid .utb-file-entry-name { flex-direction: column; width: 100%; gap: 9px; }
.utb-file-list.is-grid .utb-file-entry-name > span { max-width: 100%; }
.utb-file-thumbnail { display: grid; place-items: center; width: 100%; height: 56px; flex: none; }
.utb-file-thumbnail > img { display: block; width: 100%; height: 56px; object-fit: contain; }
.utb-file-list-message { padding: 18px; color: var(--dsw-alias-label-secondary, #aaa); grid-column: 1 / -1; }
.utb-file-search-status { display: flex; flex: none; align-items: center; gap: 8px; padding: 7px 10px; color: var(--dsw-alias-label-secondary, #aaa); border-top: 1px solid var(--dsw-alias-border-l1, #444); }
.utb-file-search-spinner { flex: none; width: 14px; height: 14px; border: 2px solid currentColor; border-right-color: transparent; border-radius: 50%; animation: utb-file-spin .8s linear infinite; }
@keyframes utb-file-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .utb-file-search-spinner { animation: none; } }
.utb-file-error { flex: none; padding: 6px 12px; color: var(--dsw-alias-state-error-primary, #ef8585); border-top: 1px solid var(--dsw-alias-border-l1, #444); }
.utb-file-footer { display: flex; align-items: center; gap: 10px; flex: none; padding: 10px 12px; border-top: 1px solid var(--dsw-alias-border-l1, #444); background: var(--dsw-alias-bg-layer-1, #303030); }
.utb-file-footer > input { flex: 1; height: 32px; padding: 0 9px; }
.utb-file-footer > button { flex: 0 0 118px; height: 32px; border: 1px solid var(--dsw-alias-border-l2, #555); border-radius: 4px; background: var(--dsw-alias-bg-layer-2, #444); }
.utb-file-footer > .utb-file-open:enabled { color: var(--dsw-alias-label-primary, #eee); background: var(--dsw-alias-bg-layer-3, #454545); border-color: var(--dsw-alias-label-tertiary, #888); }
.utb-file-footer > .utb-file-open:enabled:hover { background: var(--dsw-alias-bg-layer-2, #363636); }
.utb-file-footer > .utb-file-open:disabled { color: var(--dsw-alias-label-secondary, #aaa); background: var(--dsw-alias-bg-layer-1, #303030); opacity: 1; }
@media (max-width: 820px) { .utb-file-toolbar { flex-wrap: wrap; } .utb-file-location { flex-basis: calc(100% - 190px); } .utb-file-search { flex: 1; } .utb-file-preview { flex-basis: 210px; } .utb-file-columns, .utb-file-entry { grid-template-columns: minmax(0, 1fr) 110px 65px; } }
@media (max-width: 560px) { .utb-file-dialog { width: calc(100vw - 16px); height: calc(100dvh - 24px); } .utb-file-preview { flex-basis: 135px; padding: 8px; } .utb-file-preview-caption { font-size: 11px; } .utb-file-columns, .utb-file-entry { grid-template-columns: minmax(0, 1fr) 58px; } .utb-file-entry-date, .utb-file-columns > button:nth-child(2) { display: none; } .utb-file-footer > button { flex-basis: 68px; } .utb-file-footer { gap: 6px; } }
.utb-blender-display-bar { justify-content: safe flex-end; }
.utb-blender-display-bar .utb-btn { flex: 0 0 auto; width: auto; padding-inline: 8px; font-size: 12px; white-space: nowrap; }
.utb-floating-window { position: fixed; width: min(380px, calc(100vw - 16px)); overflow: hidden; border: 1px solid var(--dsw-alias-border-l1, #454545); border-radius: 8px; background: var(--dsw-alias-bg-layer-2, #262626); color: var(--dsw-alias-label-primary, #eee); box-shadow: 0 10px 28px #0006; font: 13px/1.5 system-ui, sans-serif; }
.utb-floating-window.is-content-sized { width: max-content; min-width: min(180px, calc(100vw - 16px)); max-width: calc(100vw - 16px); }
.utb-floating-window-bar { display: flex; align-items: center; justify-content: space-between; min-height: 32px; padding-left: 10px; background: var(--dsw-alias-bg-layer-1, #303030); cursor: grab; touch-action: none; user-select: none; }
.utb-floating-window-bar:active { cursor: grabbing; }
.utb-floating-window-close { align-self: stretch; width: 32px; padding: 0; border: 0; background: transparent; color: inherit; font: 20px/1 system-ui, sans-serif; cursor: pointer; }
.utb-floating-window-close:hover, .utb-floating-window-close:focus-visible { background: var(--dsw-alias-bg-layer-3, #454545); }
.utb-web-devtools { width: min(1024px, calc(100vw - 16px)); box-sizing: border-box; }
.utb-devtools-status { color: var(--dsw-alias-label-secondary, #aaa); font-size: 12px; }
.utb-devtools-header-actions { margin-inline: auto 6px; display: flex; align-items: center; gap: 8px; }
.utb-devtools-consent-button { display: inline-flex; align-items: center; gap: 6px; padding: 2px 8px; border: 1px solid var(--dsw-alias-border-l1, #454545); border-radius: 4px; background: var(--dsw-alias-bg-layer-2, #262626); color: inherit; font: inherit; font-size: 12px; white-space: nowrap; }
.utb-devtools-consent-button:enabled { cursor: pointer; }
.utb-devtools-consent-button:enabled:hover { background: var(--dsw-alias-bg-layer-3, #454545); }
.utb-devtools-consent-button:disabled { opacity: 0.55; }
.utb-devtools-consent-chevron { width: 6px; height: 6px; border: solid currentColor; border-width: 0 1px 1px 0; transform: translateY(-1px) rotate(45deg); }
.utb-devtools-consent-button[aria-expanded="true"] .utb-devtools-consent-chevron { transform: translateY(1px) rotate(225deg); }
.utb-network-reference { display: inline-block; max-width: 100%; vertical-align: baseline; }
.utb-network-reference > summary { padding: 0 7px; border: 1px solid #80808059; border-radius: 6px; background: #80808029; cursor: pointer; }
.utb-network-reference > pre { max-height: 360px; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; }
.utb-web-devtools-frame, .utb-web-devtools-empty { display: block; width: 100%; height: min(42dvh, 54vw, calc(100dvh - max(50px, var(--utb-floating-window-anchor-top, 0px) + 40px))); box-sizing: border-box; }
.utb-web-devtools-frame { border: 0; background: var(--dsw-alias-bg-base, #252525); }
.utb-web-devtools-empty { display: grid; place-items: center; padding: 16px; color: var(--dsw-alias-label-secondary, #aaa); text-align: center; }
.utb-blender-editor-frame { display: grid; justify-items: center; outline-offset: -2px; }
.utb-blender-editor-frame img { display: block; max-width: 100%; max-height: calc(100dvh - max(62px, var(--utb-floating-window-anchor-top, 0px) + 40px)); touch-action: none; user-select: none; }
.utb-blender-editor-loading { display: block; padding: 12px; }
.utb-blender-reference-body { display: flex; flex-direction: column; gap: 8px; padding: 10px; max-height: min(65dvh, calc(100dvh - max(60px, var(--utb-floating-window-anchor-top, 0px) + 40px))); box-sizing: border-box; }
.utb-blender-reference-list { display: grid; gap: 6px; min-height: 0; overflow: auto; overscroll-behavior: contain; }
.utb-blender-reference-body > :not(.utb-blender-reference-list) { flex: none; }
.utb-blender-reference-row { position: relative; min-width: 0; }
.utb-blender-reference { min-width: 0; border: 1px solid var(--dsw-alias-border-l1); border-radius: 6px; background: var(--dsw-alias-bg-layer-1); }
.utb-blender-reference summary { padding: 7px 36px 7px 9px; cursor: pointer; }
.utb-blender-reference-remove { position: absolute; top: 4px; right: 4px; width: 26px; height: 26px; border-radius: 4px; color: var(--dsw-alias-label-secondary); }
.utb-blender-reference-remove:disabled { opacity: .5; cursor: default; }
.utb-blender-reference summary:hover { background: var(--dsw-alias-bg-layer-3); }
.utb-blender-reference small { display: block; margin-left: 14px; color: var(--dsw-alias-label-secondary); overflow-wrap: anywhere; }
.utb-blender-reference img { display: block; width: auto; height: auto; max-width: calc(100% - 16px); max-height: 48dvh; object-fit: contain; margin: 0 auto 8px; }
.utb-blender-reference > [role="status"] { display: block; padding: 0 9px 8px; color: var(--dsw-alias-label-secondary); }
.utb-blender-reference-message { margin: 0; overflow-wrap: anywhere; color: var(--dsw-alias-label-secondary); }
.utb-blender-reference-drop { min-height: 62px; padding: 8px; border: 1px dashed var(--dsw-alias-border-l2, var(--dsw-alias-border-l1)); border-radius: 6px; color: var(--dsw-alias-label-secondary); background: transparent; font: inherit; cursor: pointer; }
.utb-blender-reference-drop:hover:not([aria-disabled="true"]), .utb-blender-reference-drop.is-dragging { color: var(--dsw-alias-label-primary); background: var(--dsw-alias-bg-layer-3); border-color: var(--dsw-alias-brand-primary); }
.utb-blender-reference-drop:focus-visible, .utb-blender-reference summary:focus-visible { outline: 2px solid var(--dsw-alias-brand-primary); outline-offset: -2px; }
.utb-blender-reference-drop[aria-disabled="true"] { cursor: default; }

.utb-noview { flex: 1 1 auto; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; padding: 24px; text-align: center; }
.utb-noview-icon { display: grid; place-items: center; width: 44px; height: 44px; border-radius: 12px; color: var(--dsw-alias-label-tertiary); background: color-mix(in srgb, var(--dsw-alias-label-primary) 6%, transparent); }
.utb-noview-text { display: flex; flex-direction: column; gap: 4px; font-size: 12px; line-height: 18px; }
.utb-noview-text strong { font-size: 13px; color: var(--dsw-alias-label-primary); }
.utb-noview-text p { margin: 0; color: var(--dsw-alias-label-tertiary); }

.utb-consent, .utb-consent * { box-sizing: border-box; }
.utb-consent { position: fixed; inset: 0; z-index: 1000; width: min(440px, calc(100vw - 32px)); height: fit-content; max-height: calc(100dvh - 32px); margin: auto; overflow: auto; padding: 16px 18px; border: 1px solid var(--dsw-alias-border-l2, #515151); border-radius: 9px; color: var(--dsw-alias-label-primary, #eee); background: var(--dsw-alias-bg-base, #242424); font: 13px/1.5 system-ui, sans-serif; box-shadow: 0 12px 36px #0006; }
.utb-cookie-consent {
  --utb-cookie-consent-width: min(440px, calc(100vw - 32px));
  --utb-cookie-consent-top: clamp(0px, var(--utb-cookie-consent-bottom), calc(100dvh - 112px));
  inset: var(--utb-cookie-consent-top) auto auto
    clamp(16px, calc(var(--utb-cookie-consent-right) - var(--utb-cookie-consent-width)), calc(100vw - var(--utb-cookie-consent-width) - 16px));
  width: var(--utb-cookie-consent-width);
  max-height: calc(100dvh - var(--utb-cookie-consent-top) - 16px);
  padding: 10px 12px;
  margin: 0;
}
.utb-consent h2 { margin: 0 0 8px; font-size: 14px; font-weight: 600; }
.utb-consent p { margin: 0 0 8px; overflow-wrap: anywhere; }
.utb-consent-url { font-size: 12px; color: var(--dsw-alias-label-secondary, #bbb); }
.utb-consent-controls { display: flex; flex-direction: column; gap: 10px; }
.utb-consent-inherit { display: flex; align-items: center; gap: 6px; color: var(--dsw-alias-label-secondary, #bbb); cursor: pointer; }
.utb-consent-inherit input { margin: 0; accent-color: var(--dsw-alias-brand-primary, #6399ed); }
.utb-consent-actions { display: flex; gap: 6px; margin-inline-start: auto; }
.utb-consent-actions button { padding: 5px 12px; border: 1px solid var(--dsw-alias-border-l1, #444); border-radius: 5px; background: var(--dsw-alias-bg-layer-2, #303030); color: inherit; font: inherit; cursor: pointer; }
.utb-consent-actions button:hover:not(:disabled) { background: var(--dsw-alias-bg-layer-3, #454545); }
.utb-consent-actions button:disabled { opacity: .45; cursor: default; }
.utb-consent-actions button:focus-visible { outline: 2px solid var(--dsw-alias-brand-primary, #6399ed); outline-offset: -2px; }
.utb-consent-actions .utb-consent-accept { border-color: var(--dsw-alias-brand-primary, #6399ed); }

`;
