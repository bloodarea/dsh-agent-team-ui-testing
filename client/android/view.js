    const ANDROID_CSS = `
.utb-android { display: flex; flex: 1 1 auto; flex-direction: column; min-width: 0; min-height: 0; container-type: inline-size; }
.utb-android *, .utb-android-dialog, .utb-android-dialog * { box-sizing: border-box; }
.utb-android-toolbar { flex-wrap: wrap; column-gap: 6px; }
.utb-android-tools { display: flex; align-items: center; flex-wrap: wrap; gap: 2px; min-width: 0; }
.utb-android-toolbar .utb-sep { margin-inline: 3px; }
.utb-android-address { display: flex; flex: 1 1 196px; min-width: min(100%, 155px); gap: 2px; }
.utb-android-address .utb-addr { width: 100%; text-overflow: ellipsis; }
.utb-android-address .utb-addr:disabled { opacity: .65; }
.utb-android-addr-wrap { min-width: 0; }
.utb-android-addr-wrap .utb-addr { padding-right: 56px; }
.utb-android-addr-actions.utb-android-menu-wrap,
.utb-android-route-actions.utb-android-menu-wrap { position: absolute; top: 2px; bottom: 2px; z-index: 21; display: inline-flex; align-items: center; }
.utb-android-addr-actions.utb-android-menu-wrap { right: 26px; }
.utb-android-route-actions.utb-android-menu-wrap { right: 2px; z-index: 22; }
.utb-android-addr-actions .utb-btn,
.utb-android-route-actions .utb-btn { width: 24px; height: 24px; border-radius: 4px; }
.utb-android-addr-actions .utb-android-menu,
.utb-android-route-actions .utb-android-menu { top: calc(100% + 12px); }
.utb-android-menu.utb-android-route-menu { box-sizing: border-box; width: min(360px, calc(100vw - 16px)); min-width: 0; grid-template-columns: minmax(0, 1fr); max-height: min(420px, 65vh); overflow: auto; }
.utb-android-route-menu .utb-android-menu-item { box-sizing: border-box; min-width: 0; display: grid; grid-template-columns: minmax(0, 1fr); gap: 3px; line-height: 1.4; padding: 7px 8px; }
.utb-android-route-menu .utb-android-menu-item > * { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.utb-android-route-menu .utb-android-menu-item[aria-pressed="true"] { background: var(--dsw-alias-bg-layer-2); opacity: 1; cursor: default; }
.utb-android-route-menu .utb-android-menu-item[aria-pressed="true"] span::before { content: '✓  '; }
.utb-android-tabs.utb-tabs { gap: 3px; }
.utb-android-tab.utb-tab { gap: 4px; padding: 3px 5px; }
.utb-android-tab-add:focus-visible, .utb-android-tab-close:focus-visible { outline: 2px solid var(--dsw-alias-brand-primary); outline-offset: -2px; }
.utb-android-work { display: flex; flex: 1 1 0; min-width: 0; min-height: 0; }
.utb-android-navigation { flex: none; box-sizing: border-box; width: 100%; height: var(--utb-android-chin, 36px); display: flex; align-items: center; justify-content: center; gap: 18px; padding: 0 14px; background: var(--glass-obsidian, #08080a); color: rgba(245, 245, 247, .68); position: relative; z-index: 10; }
.utb-android-navigation button { appearance: none; border: none; background: transparent; cursor: pointer; position: relative; overflow: hidden; display: inline-flex; align-items: center; justify-content: center; width: 44px; height: 26px; padding: 0; border-radius: 999px; color: inherit; outline: none; transition: color .24s ease, background .24s ease, transform .1s ease; touch-action: manipulation; }
.utb-android-navigation button::before { content: ''; position: absolute; inset: 0; background: radial-gradient(circle at center, rgba(255, 255, 255, .16) 0%, rgba(255, 255, 255, 0) 72%); opacity: 0; transition: opacity .22s ease; pointer-events: none; z-index: 1; }
.utb-android-navigation button:hover:enabled::before { opacity: 1; }
.utb-android-navigation button:hover:enabled { color: #fff; }
.utb-android-navigation button:hover:enabled svg { filter: drop-shadow(0 0 6px rgba(255, 255, 255, .45)); }
.utb-android-navigation button:active:enabled { transform: scale(.95); }
.utb-android-navigation button:focus-visible { outline: 2px solid #f5f5f766; outline-offset: 2px; }
.utb-android-navigation button:disabled { opacity: .35; cursor: not-allowed; }
.utb-android-navigation button svg { width: 14px; height: 14px; stroke: currentColor; stroke-width: 1.5; fill: none; stroke-linecap: round; stroke-linejoin: round; position: relative; z-index: 2; pointer-events: none; transition: filter .22s ease, opacity .22s ease; }
.utb-android-rotate { display: inline-flex; align-items: center; justify-content: center; flex: none; width: 26px; height: 26px; padding: 0; border: 1px solid var(--dsw-alias-border-l1); border-radius: 6px; background: var(--dsw-alias-bg-layer-1); color: var(--dsw-alias-label-secondary); cursor: pointer; }
.utb-android-rotate:hover:enabled { background: var(--dsw-alias-bg-layer-2); color: var(--dsw-alias-label-primary); }
.utb-android-rotate[aria-pressed="true"] { color: var(--dsw-alias-label-primary); }
.utb-android-rotate:disabled { opacity: .5; cursor: not-allowed; }
.utb-android-stage.utb-stage {
  min-width: 0; padding: 14px; isolation: isolate;
}
.utb-android-stage.utb-android-stage-plain {
  align-items: flex-start; justify-content: flex-start; padding: 0;
  background-color: var(--dsw-alias-bg-base); background-image: none;
}
.utb-android-chip { display: inline-flex; align-items: center; gap: 5px; padding: 3px 7px; border: 1px solid var(--dsw-alias-border-l1); border-radius: 6px; background: var(--dsw-alias-bg-layer-1); color: var(--dsw-alias-label-secondary); font-size: 11px; line-height: 16px; }
.utb-android-toast { position: fixed; z-index: 100; inset: auto; margin: 0; transform: translateX(-50%); width: max-content; max-width: calc(100vw - 32px); padding: 7px 12px; border-radius: 8px; border: 1px solid var(--dsw-alias-border-l2); box-shadow: 0 4px 16px #0003; background: var(--dsw-alias-bg-base); color: var(--dsw-alias-label-primary); overflow-wrap: anywhere; text-align: center; pointer-events: none; }
.utb-android-toast::backdrop { display: none; }
.utb-android-empty { width: min(100%, 348px); max-height: 100%; overflow: auto; padding: 15px; border: 1px solid var(--dsw-alias-border-l1); border-radius: 10px; background: var(--dsw-alias-bg-layer-1); text-align: center; }
.utb-android-empty svg { color: var(--dsw-alias-label-secondary); }
.utb-android-empty h2 { font-size: 14px; margin: 7px 0 4px; }
.utb-android-empty p { margin: 0 0 12px; color: var(--dsw-alias-label-secondary); }
.utb-android-phone-space { position: relative; z-index: 1; flex: 0 0 auto; }
.utb-android-phone { position: absolute; inset: 0 auto auto 0; display: flex; flex-direction: column; --glass-obsidian: #08080a; --metal-outer: linear-gradient(145deg, #4b4b50 0%, #27272b 22%, #19191c 50%, #3a3a40 78%, #1f1f23 100%); --metal-btn: linear-gradient(180deg, #5c5c63 0%, #34343a 52%, #202024 100%); --metal-btn-h: linear-gradient(90deg, #5c5c63 0%, #34343a 52%, #202024 100%); --metal-spec: rgba(255, 255, 255, .28); --antenna-band: rgba(10, 10, 12, .72); border-radius: 34px; background: var(--metal-outer); box-shadow: 0 28px 60px -16px rgba(0, 0, 0, .82), 0 8px 20px -6px rgba(0, 0, 0, .55), inset 0 1px .5px var(--metal-spec), inset 0 -1px 1px rgba(0, 0, 0, .55); }
.utb-android-antenna { position: absolute; width: 4px; height: 4px; background: var(--antenna-band); z-index: 6; pointer-events: none; }
.utb-android-antenna-l-top { left: 0; top: 40px; }
.utb-android-antenna-l-bot { left: 0; bottom: 40px; }
.utb-android-antenna-r-top { right: 0; top: 40px; }
.utb-android-antenna-r-bot { right: 0; bottom: 40px; }
.utb-android-glass { flex: 1 1 0; min-height: 0; width: 100%; border-radius: 30px; background: var(--glass-obsidian); overflow: hidden; display: flex; flex-direction: column; box-shadow: inset 0 0 0 1px rgba(255, 255, 255, .08); }
.utb-android-top-bezel { height: var(--utb-android-top, 18px); background: var(--glass-obsidian); display: flex; align-items: center; justify-content: center; gap: 8px; flex: none; }
.utb-android-earpiece { width: 34px; height: 2.5px; border-radius: 99px; background: #1c1c1f; box-shadow: inset 0 1px 1px rgba(0, 0, 0, .9); }
.utb-android-camera { width: 5px; height: 5px; border-radius: 50%; background: radial-gradient(circle at 35% 35%, #3a3a40, #09090b 75%); }
.utb-android-screen-frame { flex: 1 1 0; min-height: 0; margin: 0 var(--utb-android-side, 5px); border-radius: 8px; overflow: hidden; display: flex; flex-direction: column; position: relative; }
.utb-android-screen { --android-ink: #231b2d; --android-muted: #5d5369; --android-surface: #fffaff; --android-control: #674a93;
  position: relative; isolation: isolate; display: flex; flex-direction: column; flex: 1 1 0; height: auto; min-height: 0; overflow: hidden;
  border-radius: inherit; background: #f7f2fa; color: var(--android-ink); font: 13px/1.35 system-ui, sans-serif;
}
.utb-android-screen button, .utb-android-screen input { font: inherit; color: inherit; }
.utb-android-screen button { cursor: pointer; }
.utb-android-screen button:focus-visible, .utb-android-screen input:focus-visible { outline: 2px solid var(--android-control); outline-offset: 2px; }
.utb-android-screen[data-utb-android-pick="true"], .utb-android-screen[data-utb-android-pick="true"] * { cursor: crosshair; }
.utb-android-screen.utb-android-live-screen { display: grid; grid-template: minmax(0,1fr) / minmax(0,1fr); place-items: center; background: #09090c; }
[data-utb-android-form-factor="tablet"] .utb-android-phone { border-radius: 22px; box-shadow: 0 26px 56px -15px rgba(0, 0, 0, .8), inset 0 1px .5px var(--metal-spec), inset 0 -1px 1px rgba(0, 0, 0, .55); }
[data-utb-android-form-factor="tablet"] .utb-android-glass { border-radius: 18.5px; }
[data-utb-android-form-factor="tablet"] .utb-android-screen-frame { border-radius: 6px; }
[data-utb-android-form-factor="watch"] .utb-android-phone { border-radius: 44px; box-shadow: 0 24px 50px -12px rgba(0, 0, 0, .82), inset 0 1.5px 1px var(--metal-spec), inset 0 -1.5px 2px rgba(0, 0, 0, .6); }
[data-utb-android-form-factor="watch"] .utb-android-glass { border-radius: 39.5px; box-shadow: inset 0 0 0 1px rgba(255, 255, 255, .09); }
[data-utb-android-form-factor="watch"] .utb-android-screen-frame { margin: var(--utb-android-top, 7px) var(--utb-android-side, 7px) 0; border-radius: 30px 30px 10px 10px; }
[data-utb-android-form-factor="watch"] .utb-android-navigation { gap: 8px; padding: 0 10px; }
[data-utb-android-form-factor="watch"] .utb-android-navigation button { width: 32px; height: 18px; }
[data-utb-android-form-factor="watch"] .utb-android-navigation button svg { width: 11px; height: 11px; }
.utb-android-phone-space[data-utb-android-form-factor="watch"]::before { content: ''; position: absolute; inset: -30px 21%; border-radius: 14px; background: linear-gradient(90deg, #18181a 0%, #26262a 24%, #2d2d32 50%, #26262a 76%, #18181a 100%); }
.utb-android-frame { position: relative; outline: none; touch-action: none; user-select: none; }
.utb-android-frame:focus-within { outline: 2px solid var(--dsw-alias-brand-primary); outline-offset: -2px; }
.utb-android-frame img { display: block; width: 100%; height: 100%; pointer-events: none; }
.utb-android-frame canvas { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
.utb-android-screen-message { margin: 16px; color: #ddd; text-align: center; overflow-wrap: anywhere; }
.utb-android-keyboard { position: absolute; left: 0; top: 0; width: 1px; height: 1px; padding: 0; border: 0; opacity: 0; pointer-events: none; }
.utb-android-drop-result-action[data-error="true"] { color: var(--dsw-alias-state-error-primary); overflow-wrap: anywhere; }
.utb-android-phone-status { position: relative; display: flex; flex: none; align-items: center; justify-content: space-between; height: 29px; padding: 0 15px; font-size: 10px; font-weight: 650; color: var(--android-ink); }
.utb-android-phone-status::after { position: absolute; content: ''; top: 9px; left: calc(50% - 4px); width: 8px; height: 8px; border: 1px solid #aca5b7; border-radius: 50%; background: #282331; }
.utb-android-app-title { display: flex; align-items: center; justify-content: space-between; height: 48px; flex: none; padding: 0 15px; font-size: 20px; font-weight: 650; }
.utb-android-app-version { padding: 3px 6px; border-radius: 6px; background: #eee5f6; color: var(--android-muted); font-size: 10px; font-weight: 550; }
.utb-android-phone-main { flex: 1; min-height: 0; padding: 3px 12px 12px; }
.utb-android-phone-search { display: flex; align-items: center; gap: 4px; padding: 0 6px 0 10px; border-radius: 18px; background: #ebe3f0; color: var(--android-muted); }
.utb-android-phone-search input { flex: 1; width: 100%; min-width: 0; height: 36px; padding: 0 4px; border: 0; background: transparent; }
.utb-android-phone-search input::placeholder { color: var(--android-muted); }
.utb-android-phone-search button { padding: 2px 5px; border: 0; border-radius: 8px; background: none; color: var(--android-control); }
.utb-android-screen .utb-android-promo { display: grid; place-content: center start; gap: 4px; width: 100%; min-height: 86px; margin: 12px 0; padding: 11px 16px; border: 0; border-radius: 14px; background: linear-gradient(112deg, #51336f, #714e9a); text-align: left; color: #fff; }
.utb-android-promo strong { font-size: 17px; }
.utb-android-promo span { font-size: 11px; }
.utb-android-phone-section { margin: 12px 0 7px; font-size: 14px; font-weight: 650; }
.utb-android-products { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.utb-android-product { display: grid; gap: 5px; padding: 7px; border: 1px solid #e9dfee; border-radius: 13px; background: var(--android-surface); }
.utb-android-product-name { font-size: 11px; font-weight: 600; }
.utb-android-product-price { font-weight: 720; color: #4f3277; }
.utb-android-art { position: relative; display: grid; place-items: center; height: 79px; border-radius: 8px; background: #e9dafa; color: #624485; }
.utb-android-art[data-kind="keyboard"] { background: #dce9ef; color: #35536b; }
.utb-android-art[data-kind="headphones"]::before { content: ''; width: 41px; height: 34px; border: 4px solid currentColor; border-bottom: 0; border-radius: 22px 22px 0 0; }
.utb-android-art[data-kind="headphones"]::after { position: absolute; top: 46px; left: calc(50% - 23px); content: ''; width: 11px; height: 15px; border-radius: 5px; background: currentColor; box-shadow: 35px 0 currentColor; }
.utb-android-art[data-kind="keyboard"]::before { content: ''; width: 60px; height: 31px; transform: rotate(-11deg); border: 4px solid currentColor; border-radius: 6px; background: repeating-linear-gradient(90deg, #fff8 0 4px, transparent 4px 7px), repeating-linear-gradient(0deg, #fff8 0 3px, transparent 3px 7px), #476b84; }
.utb-android-screen .utb-android-app-action { min-height: 27px; padding: 5px 7px; border: 0; border-radius: 9px; background: var(--android-control); color: white; font-size: 11px; font-weight: 600; }
.utb-android-app-action:hover { filter: brightness(1.13); }
.utb-android-app-summary { display: grid; gap: 8px; padding: 14px; border-radius: 13px; background: var(--android-surface); color: var(--android-muted); }
.utb-android-app-nav { display: grid; flex: none; grid-template-columns: repeat(4, 1fr); gap: 1px; padding: 4px 4px 1px; border-top: 1px solid #e8ddec; background: #f2eaf6; }
.utb-android-app-nav button { display: grid; justify-items: center; gap: 2px; padding: 4px 1px; border: 0; border-radius: 12px; background: none; color: var(--android-muted); font-size: 10px; }
.utb-android-app-nav button[aria-current="page"] { background: #e7d8fa; color: #482975; font-weight: 700; }
.utb-android-gesture { display: grid; flex: none; place-items: center; height: 19px; background: #f2eaf6; }
.utb-android-gesture::after { content: ''; width: 86px; height: 4px; border-radius: 4px; background: #30273c; }
.utb-android-boxes { position: absolute; z-index: 1; inset: 0; pointer-events: none; }
.utb-android-bound { position: absolute; border: 1px dashed #5a347e9c; border-radius: 2px; }
.utb-android-bound[data-highlight="true"] { z-index: 1; border: 2px solid #2771d7; background: #4194fa20; }
.utb-android-tree-window.utb-floating-window { display: flex; flex-direction: column; width: min(360px, calc(100vw - 16px)); max-height: calc(100dvh - 16px); }
.utb-android-tree-window .utb-floating-window-bar { flex: 0 0 auto; }
.utb-android-tree-window .utb-floating-window-bar > span:first-child { flex: 1 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.utb-android-tree-actions { display: inline-flex; align-items: center; }
.utb-android-tree-body { display: flex; flex: 1 1 auto; flex-direction: column; min-height: 0; max-height: calc(100dvh - 80px); }
.utb-android-tree-head { display: flex; align-items: center; gap: 6px; padding: 5px 8px; flex: none; border-bottom: 1px solid var(--dsw-alias-border-l1); }
.utb-android-tree-head .utb-seg { min-width: 0; }
.utb-android-tree-head .utb-seg-btn { min-width: 0; padding-inline: 6px; }
.utb-android-node-details-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.utb-android-node-actions { display: inline-flex; align-items: center; gap: 4px; flex-wrap: wrap; }
.utb-android-node-actions .utb-android-action { padding: 2px 7px; font-size: 11px; }
.utb-android-tree-filter { display: flex; flex: none; padding: 6px 8px; }
.utb-android-tree-filter .utb-addr { width: 100%; }
.utb-android-tree-list { position: relative; flex: 0 1 auto; min-height: 60px; max-height: 340px; margin: 0; padding: 0 4px 4px; overflow: auto; list-style: none; }
.utb-android-tree-node { display: grid; gap: 2px; width: 100%; padding: 4px 4px 4px var(--android-indent); border: 1px solid transparent; border-radius: 5px; font: inherit; text-align: left; background: transparent; color: var(--dsw-alias-label-primary); cursor: pointer; }
.utb-android-tree-node:hover, .utb-android-tree-node[data-utb-android-hovered="true"] { background: var(--dsw-alias-bg-layer-2); }
.utb-android-tree-node[aria-pressed="true"] { border-color: var(--dsw-alias-brand-primary); background: color-mix(in srgb, var(--dsw-alias-brand-primary) 12%, transparent); }
.utb-android-tree-node strong, .utb-android-tree-node code, .utb-android-tree-node span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 11px; }
.utb-android-tree-node code { color: var(--dsw-alias-label-secondary); }
.utb-android-tree-node span { color: var(--dsw-alias-label-secondary); }
.utb-android-node-details { flex: 0 1 auto; max-height: 180px; padding: 6px 8px; overflow: auto; border-top: 1px solid var(--dsw-alias-border-l1); }
.utb-android-lease-toggle { padding: 0; border: 0; background: transparent; font: inherit; color: inherit; }
.utb-mode.utb-android-lease-toggle { color: var(--dsw-alias-label-secondary); }
.utb-android-detail-grid { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 3px 9px; margin: 4px 0 0; font-size: 11px; }
.utb-android-detail-grid dt, .utb-android-muted { color: var(--dsw-alias-label-secondary); }
.utb-android-detail-grid dd { margin: 0; overflow-wrap: anywhere; }
.utb-android-tree-empty { margin: 8px; color: var(--dsw-alias-label-secondary); }
.utb-android-dialog { width: min(510px, calc(100vw - 24px)); max-width: none; max-height: calc(100dvh - 24px); padding: 0; border: 1px solid var(--dsw-alias-border-l2); border-radius: 11px; color: var(--dsw-alias-label-primary); background: var(--dsw-alias-bg-base); box-shadow: 0 16px 56px #0005; font: inherit; }
.utb-android-dialog::backdrop { background: #0006; }
.utb-android-dialog-head { position: sticky; z-index: 1; top: 0; display: flex; align-items: center; justify-content: space-between; gap: 6px; padding: 8px 12px; border-bottom: 1px solid var(--dsw-alias-border-l1); background: var(--dsw-alias-bg-layer-1); }
.utb-android-dialog-head h2 { margin: 0; font-size: 14px; }
.utb-android-dialog-body { display: grid; gap: 10px; padding: 12px; }
.utb-android-dialog-body p, .utb-android-dialog-body h3 { margin: 0; }
.utb-android-dialog-body h3 { font-size: 13px; }
.utb-android-device-list { display: grid; gap: 6px; margin: 0; padding: 0; list-style: none; }
.utb-android-device { display: flex; align-items: center; justify-content: space-between; gap: 6px; padding: 8px; border: 1px solid var(--dsw-alias-border-l1); border-radius: 8px; background: var(--dsw-alias-bg-layer-1); }
.utb-android-device-info { display: grid; gap: 2px; min-width: 0; }
.utb-android-device-info > span { overflow-wrap: anywhere; color: var(--dsw-alias-label-secondary); font-size: 11px; }
.utb-android-device[data-current="true"] { border-color: var(--dsw-alias-brand-primary); }
.utb-android-action { flex: none; padding: 4px 9px; border: 1px solid var(--dsw-alias-border-l2); border-radius: 6px; background: var(--dsw-alias-bg-layer-1); color: var(--dsw-alias-label-primary); font: inherit; font-size: 12px; cursor: pointer; }
.utb-android-action:hover:not(:disabled) { background: var(--dsw-alias-bg-layer-2); }
.utb-android-action:disabled { opacity: .5; cursor: not-allowed; }
.utb-android-action[data-primary="true"] { border-color: var(--dsw-alias-brand-primary); color: var(--dsw-alias-brand-primary); }
.utb-android-action:focus-visible, .utb-android-tree-node:focus-visible { outline: 2px solid var(--dsw-alias-brand-primary); outline-offset: -2px; }
.utb-android-dialog[data-utb-android-device-modal="true"] { width: min(600px, calc(100vw - 24px)); }
.utb-android-dialog[data-utb-android-device-modal="true"] .utb-android-dialog-body { display: flex; flex-direction: column; min-height: 0; overflow: hidden; padding: 0; }
.utb-android-mgr { display: flex; flex: 1 1 auto; flex-direction: column; min-width: 0; min-height: 0; }
.utb-android-mgr-tabs { display: flex; flex-wrap: wrap; gap: 6px; padding: 12px 16px 0; }
.utb-android-mgr-tab { padding: 4px 10px; border: 1px solid transparent; border-radius: 6px; background: transparent; color: var(--dsw-alias-label-secondary); font: inherit; font-size: 12px; cursor: pointer; }
.utb-android-mgr-tab:hover { background: var(--dsw-alias-bg-layer-2); color: var(--dsw-alias-label-primary); }
.utb-android-mgr-tab[aria-selected="true"] { border-color: var(--dsw-alias-border-l2); background: var(--dsw-alias-bg-layer-2); color: var(--dsw-alias-label-primary); font-weight: 600; }
.utb-android-mgr-body { flex: 1 1 auto; min-height: 0; overflow: auto; padding: 14px 16px 16px; }
.utb-android-mgr-list { display: grid; gap: 8px; max-height: min(46vh, 380px); margin: 0; padding: 0; overflow: auto; list-style: none; }
.utb-android-device { display: flex; align-items: center; flex-wrap: nowrap; justify-content: space-between; gap: 12px; padding: 11px 14px; border: 1px solid var(--dsw-alias-border-l1); border-radius: 8px; background: var(--dsw-alias-bg-layer-1); }
.utb-android-device-main { display: grid; flex: 1 1 220px; gap: 3px; min-width: 0; }
.utb-android-device-connect { width: 100%; padding: 0; border: 0; border-radius: 0; background: transparent; color: inherit; font: inherit; text-align: left; cursor: pointer; }
.utb-android-device-connect:hover .utb-android-device-title { color: var(--dsw-alias-label-primary); }
.utb-android-device-connect:focus-visible { outline: 2px solid var(--dsw-alias-brand-primary); outline-offset: 2px; }
.utb-android-device-top { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; min-width: 0; }
.utb-android-device-title { overflow-wrap: anywhere; color: var(--dsw-alias-label-primary); font-size: 13px; font-weight: 600; }
.utb-android-status-dot { flex: none; width: 7px; height: 7px; border-radius: 50%; background: var(--dsw-alias-state-success-primary); box-shadow: 0 0 0 3px color-mix(in srgb, var(--dsw-alias-state-success-primary) 16%, transparent); }
.utb-android-status-dot[data-status="warn"] { background: var(--dsw-alias-state-warn-primary); box-shadow: 0 0 0 3px color-mix(in srgb, var(--dsw-alias-state-warn-primary) 16%, transparent); }
.utb-android-state-dot { flex: none; width: 8px; height: 8px; border-radius: 50%; background: var(--dsw-alias-label-tertiary); }
.utb-android-state-dot[data-state="on"] { background: var(--dsw-alias-state-success-primary); box-shadow: 0 0 0 3px color-mix(in srgb, var(--dsw-alias-state-success-primary) 16%, transparent); animation: utb-pulse 1.4s ease-in-out infinite; }
.utb-android-device-meta { overflow-wrap: anywhere; color: var(--dsw-alias-label-secondary); font-size: 11px; line-height: 1.45; }
.utb-android-quick-info > .utb-android-device-meta, .utb-android-device-connect .utb-android-device-meta { padding-left: 13px; }
.utb-android-tag { display: inline-flex; align-items: center; padding: 0 5px; border: 1px solid var(--dsw-alias-border-l2); border-radius: 999px; color: var(--dsw-alias-label-secondary); font-size: 10px; line-height: 16px; white-space: nowrap; }
.utb-android-tag[data-tone="ok"] { color: var(--dsw-alias-state-success-primary); border-color: color-mix(in srgb, var(--dsw-alias-state-success-primary) 45%, transparent); }
.utb-android-tag[data-tone="warn"] { color: var(--dsw-alias-state-warn-primary); border-color: color-mix(in srgb, var(--dsw-alias-state-warn-primary) 45%, transparent); }
.utb-android-tag[data-tone="danger"] { color: var(--dsw-alias-state-error-primary); border-color: color-mix(in srgb, var(--dsw-alias-state-error-primary) 45%, transparent); }
.utb-android-device-ops { display: flex; flex: 0 0 auto; align-items: center; flex-wrap: nowrap; gap: 6px; justify-content: flex-end; }
.utb-android-device-ops .utb-select { max-width: 190px; height: 28px; font-size: 11px; }
.utb-android-row-icon { display: inline-flex; flex: none; align-items: center; justify-content: center; width: 28px; height: 28px; padding: 0; border: 1px solid transparent; border-radius: 6px; background: transparent; color: var(--dsw-alias-label-secondary); cursor: pointer; }
.utb-android-row-icon:hover { background: var(--dsw-alias-bg-layer-2); color: var(--dsw-alias-label-primary); }
.utb-android-mono { font-family: ui-monospace, Consolas, monospace; }
.utb-android-action[data-tone="danger"] { color: var(--dsw-alias-state-error-primary); border-color: color-mix(in srgb, var(--dsw-alias-state-error-primary) 40%, var(--dsw-alias-border-l2)); }
.utb-android-mgr-form { display: grid; gap: 16px; }
.utb-android-form-section { display: grid; gap: 10px; }
.utb-android-section-label { color: var(--dsw-alias-label-secondary); font-size: 12px; font-weight: 500; }
.utb-android-mode-seg.utb-seg { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 4px; }
.utb-android-mgr-form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px 12px; }
.utb-android-field { display: grid; gap: 5px; min-width: 0; color: var(--dsw-alias-label-secondary); font-size: 11px; }
.utb-android-field-span { grid-column: 1 / -1; }
.utb-android-field-label { color: var(--dsw-alias-label-secondary); font-size: 12px; }
.utb-android-field .utb-addr, .utb-android-field input { width: 100%; min-width: 0; }
.utb-android-input-wrap { position: relative; display: flex; align-items: center; }
.utb-android-input-suffix-room { padding-right: 32px; }
.utb-android-input-suffix { position: absolute; top: 50%; right: 3px; display: inline-flex; align-items: center; justify-content: center; width: 26px; height: 26px; padding: 0; transform: translateY(-50%); border: 0; border-radius: 4px; background: transparent; color: var(--dsw-alias-label-secondary); cursor: pointer; }
.utb-android-input-suffix:hover { background: var(--dsw-alias-bg-layer-2); color: var(--dsw-alias-label-primary); }
.utb-android-checkbox-row { grid-column: 1 / -1; display: flex; align-items: center; gap: 8px; min-width: 0; color: var(--dsw-alias-label-secondary); font-size: 12px; cursor: pointer; }
.utb-android-checkbox-row input { width: 14px; height: 14px; margin: 0; accent-color: var(--dsw-alias-brand-primary); }
.utb-android-emulator-presets { grid-column: 1 / -1; display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
.utb-android-preset-label { color: var(--dsw-alias-label-secondary); font-size: 11px; }
.utb-android-preset-chip { height: 24px; padding: 0 9px; border: 1px solid var(--dsw-alias-border-l1); border-radius: 999px; background: var(--dsw-alias-bg-layer-1); color: var(--dsw-alias-label-secondary); font: inherit; font-size: 11px; cursor: pointer; }
.utb-android-preset-chip:hover { border-color: var(--dsw-alias-border-l2); background: var(--dsw-alias-bg-layer-2); color: var(--dsw-alias-label-primary); }
.utb-android-static-channel { display: inline-flex; align-items: center; height: 28px; padding: 0 9px; border: 1px solid var(--dsw-alias-border-l1); border-radius: 6px; background: var(--dsw-alias-bg-layer-1); color: var(--dsw-alias-label-secondary); font-size: 11px; white-space: nowrap; }
.utb-android-channel-cards { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; }
.utb-android-channel-card { display: grid; gap: 3px; padding: 8px; border: 1px solid var(--dsw-alias-border-l1); border-radius: 8px; background: var(--dsw-alias-bg-layer-1); color: var(--dsw-alias-label-primary); font: inherit; font-size: 12px; text-align: left; cursor: pointer; }
.utb-android-channel-card:hover { background: var(--dsw-alias-bg-layer-2); }
.utb-android-channel-card[aria-pressed="true"] { border-color: var(--dsw-alias-brand-primary); background: color-mix(in srgb, var(--dsw-alias-brand-primary) 10%, var(--dsw-alias-bg-layer-1)); }
.utb-android-channel-card > span { color: var(--dsw-alias-label-secondary); font-size: 11px; line-height: 1.45; }
.utb-android-add-footer { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 10px 16px; border-top: 1px solid var(--dsw-alias-border-l1); }
.utb-android-add-footer-right { display: flex; align-items: center; gap: 6px; }
.utb-android-dropzone { display: grid; place-items: center; gap: 9px; width: 100%; min-height: 190px; padding: 24px 22px; border: 1px dashed var(--dsw-alias-border-l2); border-radius: 10px; background: var(--dsw-alias-bg-layer-1); color: var(--dsw-alias-label-primary); font: inherit; text-align: center; cursor: pointer; }
.utb-android-dropzone:hover, .utb-android-dropzone.is-dragover { border-color: var(--dsw-alias-brand-primary); background: color-mix(in srgb, var(--dsw-alias-brand-primary) 10%, var(--dsw-alias-bg-layer-1)); }
.utb-android-dropzone strong { font-size: 14px; line-height: 1.5; }
.utb-android-dropzone > span:not(.utb-android-dropzone-icon) { max-width: min(36ch, 100%); color: var(--dsw-alias-label-secondary); font-size: 12px; line-height: 1.7; }
.utb-android-dropzone-icon { margin-bottom: 2px; color: var(--dsw-alias-label-secondary); }
.utb-android-dropzone-hint { margin-top: 3px; font-size: 10.5px; }
.utb-android-drop-dialog { display: grid; gap: 12px; }
.utb-android-drop-results { display: grid; gap: 5px; }
.utb-android-drop-results-head { color: var(--dsw-alias-label-secondary); font-size: 11px; }
.utb-android-drop-result { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 6px 8px; border: 1px solid var(--dsw-alias-border-l1); border-radius: 6px; background: var(--dsw-alias-bg-layer-1); font-size: 11px; }
.utb-android-drop-result-name { overflow-wrap: anywhere; color: var(--dsw-alias-label-primary); }
.utb-android-drop-result-action { flex: none; color: var(--dsw-alias-state-success-primary); }
.utb-android-empty { padding: 28px 16px; border: 1px dashed var(--dsw-alias-border-l2); border-radius: 8px; color: var(--dsw-alias-label-secondary); font-size: 12px; text-align: center; }
.utb-android-quick { display: grid; align-content: start; gap: 12px; width: 100%; min-width: 0; padding: 18px 20px 20px; text-align: left; }
.utb-android-quick-head { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; }
.utb-android-quick-head h2 { margin: 0; font-size: 16px; font-weight: 600; }
.utb-android-quick-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.utb-android-quick-actions .utb-android-action { display: inline-flex; align-items: center; gap: 5px; }
.utb-android-quick-list { display: grid; gap: 8px; margin: 0; padding: 0; list-style: none; }
.utb-android-quick-row { display: flex; align-items: center; flex-wrap: wrap; justify-content: space-between; gap: 12px; padding: 12px 14px; border: 1px solid var(--dsw-alias-border-l1); border-radius: 8px; background: var(--dsw-alias-bg-layer-2); }
.utb-android-quick-info { display: grid; flex: 1 1 190px; gap: 3px; min-width: 0; }
.utb-android-quick-info strong { overflow-wrap: anywhere; }
.utb-android-quick-info > .utb-android-device-meta { overflow-wrap: anywhere; color: var(--dsw-alias-label-secondary); font-size: 11px; }
.utb-android-quick-ops { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.utb-android-hw { position: absolute; z-index: 15; display: flex; flex-direction: column; gap: 6px; }
.utb-android-hw button { appearance: none; position: relative; touch-action: manipulation; padding: 0; border: none; cursor: pointer; background: var(--metal-btn); transition: transform .08s ease, filter .14s ease; }
.utb-android-hw button:enabled:hover { filter: brightness(1.24); }
.utb-android-hw button:enabled:active { filter: brightness(.8); }
.utb-android-hw button:focus-visible { outline: 2px solid #77bfff; outline-offset: 1px; }
.utb-android-hw button:disabled { opacity: .45; cursor: not-allowed; }
.utb-android-hw button::after { content: ''; position: absolute; inset: -2px; }
[data-utb-android-form-factor="phone"] .utb-android-hw-vol { top: 96px; left: -3px; gap: 8px; }
[data-utb-android-form-factor="phone"] .utb-android-hw-vol button { width: 3px; height: 34px; border-radius: 2px 0 0 2px; box-shadow: inset 1px 0 0 var(--metal-spec), -1px 0 3px rgba(0, 0, 0, .55); }
[data-utb-android-form-factor="phone"] .utb-android-hw-vol button:enabled:active { transform: translateX(1px); }
[data-utb-android-form-factor="phone"] .utb-android-hw-power { top: 112px; right: -3px; }
[data-utb-android-form-factor="phone"] .utb-android-hw-power button { width: 3px; height: 48px; border-radius: 0 2px 2px 0; box-shadow: inset -1px 0 0 var(--metal-spec), 1px 0 3px rgba(0, 0, 0, .55); }
[data-utb-android-form-factor="phone"] .utb-android-hw-power button:enabled:active { transform: translateX(-1px); }
[data-utb-android-form-factor="tablet"][data-utb-android-orientation="portrait"] .utb-android-hw-power { top: -3px; right: 26px; }
[data-utb-android-form-factor="tablet"][data-utb-android-orientation="portrait"] .utb-android-hw-power button { width: 28px; height: 3px; border-radius: 2px 2px 0 0; background: var(--metal-btn-h); box-shadow: inset 0 1px 0 var(--metal-spec), 0 -1px 3px rgba(0, 0, 0, .55); }
[data-utb-android-form-factor="tablet"][data-utb-android-orientation="portrait"] .utb-android-hw-power button:enabled:active { transform: translateY(1px); }
[data-utb-android-form-factor="tablet"][data-utb-android-orientation="portrait"] .utb-android-hw-vol { top: 42px; left: auto; right: -3px; gap: 6px; }
[data-utb-android-form-factor="tablet"][data-utb-android-orientation="portrait"] .utb-android-hw-vol button { width: 3px; height: 26px; border-radius: 0 2px 2px 0; box-shadow: inset -1px 0 0 var(--metal-spec), 1px 0 3px rgba(0, 0, 0, .55); }
[data-utb-android-form-factor="tablet"][data-utb-android-orientation="portrait"] .utb-android-hw-vol button:enabled:active { transform: translateX(-1px); }
[data-utb-android-form-factor="tablet"][data-utb-android-orientation="landscape"] .utb-android-hw-vol { top: 86px; left: -3px; gap: 8px; }
[data-utb-android-form-factor="tablet"][data-utb-android-orientation="landscape"] .utb-android-hw-vol button { width: 3px; height: 30px; border-radius: 2px 0 0 2px; box-shadow: inset 1px 0 0 var(--metal-spec), -1px 0 3px rgba(0, 0, 0, .55); }
[data-utb-android-form-factor="tablet"][data-utb-android-orientation="landscape"] .utb-android-hw-vol button:enabled:active { transform: translateX(1px); }
[data-utb-android-form-factor="tablet"][data-utb-android-orientation="landscape"] .utb-android-hw-power { top: 102px; right: -3px; }
[data-utb-android-form-factor="tablet"][data-utb-android-orientation="landscape"] .utb-android-hw-power button { width: 3px; height: 38px; border-radius: 0 2px 2px 0; box-shadow: inset -1px 0 0 var(--metal-spec), 1px 0 3px rgba(0, 0, 0, .55); }
[data-utb-android-form-factor="tablet"][data-utb-android-orientation="landscape"] .utb-android-hw-power button:enabled:active { transform: translateX(-1px); }
[data-utb-android-form-factor="watch"] .utb-android-hw-vol { display: none; }
[data-utb-android-form-factor="watch"] .utb-android-hw-power { top: 52px; right: -10px; }
[data-utb-android-form-factor="watch"] .utb-android-hw-power button { width: 10px; height: 40px; border-radius: 2px 5px 5px 2px; background-image: repeating-linear-gradient(180deg, rgba(255, 255, 255, .34) 0px, rgba(255, 255, 255, .34) 1px, rgba(16, 16, 18, .86) 1px, rgba(16, 16, 18, .86) 3px), var(--metal-btn-h); background-size: 100% 12px, 100% 100%; box-shadow: 2px 0 6px rgba(0, 0, 0, .65), inset -1px 0 0 var(--metal-spec); }
[data-utb-android-form-factor="watch"] .utb-android-hw-power button:enabled:active { transform: translateX(-2px); }
.utb-android-frame[data-gesture="drag"] { cursor: grabbing; }
.utb-android-tools-right { margin-left: auto; }
.utb-android-menu-wrap { position: relative; display: inline-flex; }
.utb-android-menu { position: absolute; z-index: 30; top: calc(100% + 5px); right: 0; display: grid; gap: 1px; min-width: 215px; padding: 5px; border: 1px solid var(--dsw-alias-border-l2); border-radius: 9px; background: var(--dsw-alias-bg-base); box-shadow: 0 12px 32px #0006; }
.utb-android-menu-wide { min-width: 255px; }
.utb-android-menu-label { padding: 5px 7px 3px; color: var(--dsw-alias-label-tertiary); font-size: 10.5px; }
.utb-android-menu-sep { height: 1px; margin: 4px 2px; background: var(--dsw-alias-border-l1); }
.utb-android-menu-item { display: flex; align-items: center; justify-content: space-between; gap: 12px; width: 100%; padding: 5px 8px; border: 0; border-radius: 5px; background: transparent; color: var(--dsw-alias-label-primary); font: inherit; font-size: 12px; text-align: left; white-space: nowrap; cursor: pointer; }
.utb-android-menu-item:hover { background: var(--dsw-alias-bg-layer-2); }
.utb-android-menu-item:disabled { opacity: .45; cursor: not-allowed; }
.utb-android-menu-item[data-tone="danger"] { color: var(--dsw-alias-state-error-primary); }
.utb-android-menu-item code { color: var(--dsw-alias-label-tertiary); font: 10px ui-monospace, Consolas, monospace; }
.utb-android-menu-note { padding: 4px 8px; color: var(--dsw-alias-label-tertiary); font-size: 10.5px; line-height: 1.45; white-space: normal; }
.utb-android-banner { position: absolute; z-index: 6; inset: 10px 10px auto; display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding: 8px 10px; border: 1px solid color-mix(in srgb, var(--dsw-alias-state-warn-primary) 45%, var(--dsw-alias-border-l2)); border-radius: 8px; background: var(--dsw-alias-bg-base); color: var(--dsw-alias-label-primary); box-shadow: 0 8px 24px #0005; font-size: 12px; }
.utb-android-banner span { flex: 1 1 190px; }
.utb-android-banner[data-utb-android-annot-notice] { position: static; flex: none; margin: 4px 8px; max-height: 30%; overflow: auto; overflow-wrap: anywhere; box-shadow: none; }
.utb-android-selfdrawn { position: absolute; inset: 0; z-index: 2; display: grid; place-content: center; justify-items: center; gap: 9px; padding: 22px; text-align: center; color: #e7e5e4; background: radial-gradient(circle at 50% 35%, #51428a, #201828 70%); }
.utb-android-selfdrawn svg { color: #cbbcf5; }
.utb-android-selfdrawn strong { font-size: 15px; }
.utb-android-selfdrawn span { color: #cfc7e2; font-size: 12px; }
.utb-android-selfdrawn em { max-width: 210px; color: #b8afcd; font-size: 10.5px; font-style: normal; line-height: 1.55; }
.utb-android-secure { position: absolute; inset: 0; z-index: 4; display: grid; place-content: center; justify-items: center; gap: 8px; padding: 22px; background: #09090c; color: #e5e5e5; text-align: center; }
.utb-android-secure svg { color: #a3a3a3; }
.utb-android-secure strong { font-size: 14px; }
.utb-android-secure span { color: #9ca3af; font-size: 11px; }
.utb-android-permission { position: absolute; z-index: 5; top: 50%; left: 50%; display: grid; gap: 8px; width: 82%; padding: 14px; transform: translate(-50%, -50%); border: 1px solid var(--dsw-alias-border-l2); border-radius: 14px; background: var(--dsw-alias-bg-base); color: var(--dsw-alias-label-primary); box-shadow: 0 15px 34px #0007; font: 12px/1.45 system-ui, sans-serif; }
.utb-android-permission > strong { font-size: 13px; }
.utb-android-permission > span { color: var(--dsw-alias-label-secondary); font-size: 10.5px; }
.utb-android-permission-actions { display: flex; justify-content: flex-end; gap: 6px; }
.utb-android-screen[data-theme="dark"] { --android-ink: #ece6f4; --android-muted: #b6aec2; --android-surface: #2c2734; --android-control: #b39ae9; background: #1b1820; }
.utb-android-screen[data-theme="dark"] .utb-android-phone-search { background: #302a39; }
.utb-android-screen[data-theme="dark"] .utb-android-product { border-color: #3d3549; background: var(--android-surface); }
.utb-android-screen[data-theme="dark"] .utb-android-art { background: #3a2e4d; color: #d8c8f0; }
.utb-android-screen[data-theme="dark"] .utb-android-art[data-kind="keyboard"] { background: #243641; color: #9ec7db; }
.utb-android-screen[data-theme="dark"] .utb-android-app-version { background: #332a3f; color: var(--android-muted); }
.utb-android-screen[data-theme="dark"] .utb-android-app-nav { border-top-color: #332b40; background: #221d2a; }
.utb-android-screen[data-theme="dark"] .utb-android-app-nav button { color: var(--android-muted); }
.utb-android-screen[data-theme="dark"] .utb-android-app-nav button[aria-current="page"] { background: #3b2f51; color: #f2eaff; }
.utb-android-screen[data-theme="dark"] .utb-android-gesture { background: #221d2a; }
.utb-android-screen[data-theme="dark"] .utb-android-gesture::after { background: #c9c2d4; }
.utb-android-screen[data-theme="dark"] .utb-android-product-price { color: #d3bdff; }
.utb-android-screen[data-theme="dark"] .utb-android-app-summary { background: var(--android-surface); }
.utb-android-screen[data-theme="dark"] .utb-android-product-name { color: var(--android-ink); }
.utb-android-screen[data-theme="dark"] .utb-android-app-title { color: var(--android-ink); }
@container (max-width: 470px) {
  .utb-android-mgr-form-grid, .utb-android-channel-cards { grid-template-columns: 1fr; }
  .utb-android-field-span, .utb-android-checkbox-row, .utb-android-emulator-presets { grid-column: auto; }
  .utb-android-device { align-items: stretch; flex-wrap: wrap; }
  .utb-android-device-ops { flex: 1 1 100%; }
}
@media (prefers-reduced-motion: reduce) {
  .utb-android-state-dot[data-state="on"] { animation: none; }
}
`;

    function ANDROID_factor(w, h) {
      const aspect = Math.max(w, h) / Math.min(w, h);
      if (aspect <= 1.12 && Math.max(w, h) <= 600) return 'watch';
      return aspect <= 1.65 ? 'tablet' : 'phone';
    }

    function ANDROID_fitFrame(width, height, area, preset, fit, zoom) {
      const { w, h, id } = preset;
      // Shell chrome from the "无缝电容触控设备外壳原型" (space black + always-on backlight).
      const { pad, side, top, chin } = {
        phone: { pad: 4, side: 5, top: 18, chin: 36 },
        tablet: { pad: 3.5, side: 8, top: 12, chin: 36 },
        watch: { pad: 4.5, side: 7, top: 7, chin: 26 },
      }[id];
      const extraWidth = 2 * (pad + side);
      const extraHeight = 2 * pad + top + chin;
      const automatic = width && height && ANDROID_factor(width, height) === id;
      const aspect = automatic ? width / height : w / h;
      const baseWidth = automatic && (width > height) !== (w > h) ? h : w;
      const baseHeight = baseWidth / aspect;
      const margin = id === 'watch' ? 60 : 0;
      const scale = fit ? Math.max(.001, Math.min((area.width - extraWidth) / baseWidth,
        (area.height - margin - extraHeight) / baseHeight)) : zoom;
      const innerWidth = baseWidth * scale, innerHeight = baseHeight * scale;
      const ratio = width && height ? Math.min(innerWidth / width, innerHeight / height) : 0;
      const frameSize = { width: width * ratio, height: height * ratio };
      const shell = { width: innerWidth + extraWidth, height: innerHeight + extraHeight, padding: `${pad}px`, boxSizing: 'border-box' };
      const bezel = { '--utb-android-side': `${side}px`, '--utb-android-top': `${top}px`, '--utb-android-chin': `${chin}px` };
      return { ratio, frameSize, shell, bezel };
    }
    const ANDROID_ADD_MODES = [
      { id: 'usb', label: 'USB 有线', transport: 'USB', endpoint: '' },
      { id: 'wifi', label: '无线 Wi-Fi', transport: 'Wi-Fi', endpoint: '' },
      { id: 'emulator', label: '模拟器', transport: '模拟器', endpoint: '127.0.0.1' },
    ];
    const ANDROID_EMULATOR_PRESETS = [
      { name: 'MuMu 模拟器', label: 'MuMu (16384)', port: '16384' },
      { name: '雷电模拟器', label: '雷电 (5555)', port: '5555' },
      { name: '夜神模拟器', label: '夜神 (62001)', port: '62001' },
      { name: '蓝叠模拟器', label: '蓝叠 (5555)', port: '5555' },
    ];
    const ANDROID_LEASE_LABELS = Object.freeze({
      human: '人类持有',
      agent: 'Agent 独占',
      observer: '观察只读',
    });
    function ANDROID_TabLabel(device) {
      return device ? `${device.name} (${device.transport})` : '新设备连接';
    }
    const ANDROID_ICON_PATHS = {
      device: 'M8 2h8a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2ZM11 18h2',
      tree: 'M9 3h6v4H9zM12 7v3M5 10h14M7 10v4M17 10v4M4 14h6v5H4zM14 14h6v5h-6z',
      camera: 'M5 6h3l2-2h4l2 2h3a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2Zm10 7a3 3 0 1 0-6 0 3 3 0 0 0 6 0Z',
      record: 'M21 12a9 9 0 1 0-18 0 9 9 0 0 0 18 0Zm-6 0a3 3 0 1 0-6 0 3 3 0 0 0 6 0Z',
      apps: 'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z',
      gear: 'M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.74l-.22.38a2 2 0 0 0 .74 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.74 2.73l.22.38a2 2 0 0 0 2.73.74l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.74l.22-.38a2 2 0 0 0-.74-2.73l-.15-.09a2 2 0 0 1-1-1.74v-.51a2 2 0 0 1 1-1.73l.15-.1a2 2 0 0 0 .74-2.73l-.22-.38a2 2 0 0 0-2.73-.74l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2ZM15 12a3 3 0 1 0-6 0 3 3 0 0 0 6 0Z',
      help: 'M21 12a9 9 0 1 0-18 0 9 9 0 0 0 18 0ZM9.7 9a2.4 2.4 0 1 1 3.8 2c-.8.5-1.5 1-1.5 2m0 3h.01',
      search: 'M15.5 15.5 20 20M17 10.5a6.5 6.5 0 1 0-13 0 6.5 6.5 0 0 0 13 0Z',
      home: 'm3 11 9-7 9 7m-2-1v10H5V10m5 10v-6h4v6',
      categories: 'M4 4h6v6H4zm10 0h6v6h-6zM4 14h6v6H4zm10 0h6v6h-6z',
      cart: 'M3 4h2l2.6 11h10.7L21 8H6m3 11h.01m8 0h.01',
      account: 'M16 8a4 4 0 1 0-8 0 4 4 0 0 0 8 0ZM5 20v-1a7 7 0 0 1 14 0v1Z',
      plus: 'M12 5v14M5 12h14',
      save: 'M6 3h12v18l-6-4-6 4V3Z',
      test: 'M13 2 3 14h9l-1 8 10-12h-9l1-8z',
      trash: 'M3 6h18M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2',
      edit: 'M4 20h4L19 9l-4-4L4 16v4ZM14 6l4 4',
      layers: 'M12 3 3 8l9 5 9-5-9-5ZM3 13l9 5 9-5M3 17l9 5 9-5',
      lock: 'M5 11h14a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-6a2 2 0 0 1 2-2Zm2 0V7a5 5 0 0 1 10 0v4',
      caret: 'm6 9 6 6 6-6',
      refresh: 'M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7',
      upload: 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12',
    };

    function ANDROID_Icon({ name, size = 16 }) {
      return h('svg', { width: size, height: size, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor',
        strokeWidth: 1.7, strokeLinecap: 'round', strokeLinejoin: 'round', 'aria-hidden': true },
      h('path', { d: ANDROID_ICON_PATHS[name] }));
    }

    function ANDROID_Tool({ name, label, title = label, children, className = '', buttonRef, ...props }) {
      return h('button', { type: 'button', className: `utb-btn ${className}`.trim(), 'aria-label': label, title, ref: buttonRef,
        'data-utb-android-action': name, ...props }, children);
    }

    function ANDROID_Action({ label, children = label, ...props }) {
      return h('button', { type: 'button', className: 'utb-android-action', 'aria-label': label, title: label, ...props }, children);
    }

    function ANDROID_NodeDetails({ node, bounds, onCopyLocator, onReference }) {
      return h('div', { className: 'utb-android-node-details', 'data-utb-android-node-details': node?.id ?? '' },
        h('div', { className: 'utb-android-node-details-head' },
          h('strong', null, '节点属性'),
          node && h('div', { className: 'utb-android-node-actions' },
            h(ANDROID_Action, {
              label: '复制定位符', 'data-utb-android-copy-locator': 'true',
              onClick: () => onCopyLocator(node),
            }, '复制定位符'),
            h(ANDROID_Action, {
               label: '引用到对话', 'data-utb-android-reference-node': 'true',
               disabled: !onReference, onClick: () => onReference(node),
            }, '引用到对话'))),
        node ? h('dl', { className: 'utb-android-detail-grid' },
          h('dt', null, 'resource-id'), h('dd', null, h('code', null, node.resourceId)),
          h('dt', null, 'class'), h('dd', null, node.type),
          h('dt', null, 'text'), h('dd', null, node.text || '—'),
          h('dt', null, 'bounds'), h('dd', null, bounds ? `[${bounds.join(', ')}]` : '—'))
          : h('div', { className: 'utb-android-muted' }, '点击树节点或在画面中拾取'));
    }

    function ANDROID_Tree({ id, connected, selfDrawn, nodes, treeError, treeNote, loading, filterRevision, hovered, selected, onHover, onSelect, onRefresh, onCopyLocator, onReference, onClose, anchor, stage, active }) {
      const [filter, setFilter] = React.useState('');
      const list = React.useRef(null);
      React.useEffect(() => { setFilter(''); }, [filterRevision]);
      const query = filter.trim().toLowerCase();
      const visibleNodes = nodes.filter(({ type, resourceId, text }) => `${type} ${resourceId} ${text}`.toLowerCase().includes(query));
      React.useLayoutEffect(() => {
        if (!selected || !list.current) return;
        const row = list.current.querySelector(`[data-utb-android-tree-node="${CSS.escape(String(selected))}"]`)?.parentElement;
        if (!row) return;
        const { scrollTop, clientHeight } = list.current;
        if (row.offsetTop < scrollTop) list.current.scrollTop = row.offsetTop;
        else if (row.offsetTop + row.offsetHeight > scrollTop + clientHeight) {
          list.current.scrollTop = row.offsetTop + row.offsetHeight - clientHeight;
        }
      }, [selected, filter]);
      return h(FloatingWindow, {
        id, label: 'UI 控件树', className: 'utb-android-tree-window', anchor, stage,
        active, autoFocus: true, minimumClearance: 160, onClose, 'data-utb-android-tree': 'true',
        headerActions: h('div', { className: 'utb-android-tree-actions' },
          h(ANDROID_Tool, {
            name: 'refresh-tree', label: connected ? '刷新原生控件树' : '刷新原生控件树（请先连接设备）',
            disabled: !connected || loading, 'data-utb-android-tree-refresh': 'true', onClick: onRefresh,
          }, h(ANDROID_Icon, { name: 'refresh', size: 14 }))),
      }, h('div', { className: 'utb-android-tree-body' },
        h('div', { className: 'utb-android-tree-head' },
          h('div', { className: 'utb-seg', role: 'group', 'aria-label': '控件树模式' },
            h('button', { type: 'button', className: 'utb-seg-btn', 'aria-pressed': true, title: 'Android 原生控件树', 'data-utb-android-tree-mode': 'native' }, '原生树'),
            h('span', { title: 'WebView DOM 适配器未接入' }, h('button', { type: 'button', className: 'utb-seg-btn', disabled: true,
              'aria-label': 'WebView DOM', 'aria-description': 'WebView DOM 适配器未接入', title: 'WebView DOM 适配器未接入',
              'data-utb-android-tree-mode': 'webview' }, 'WebView DOM')))),
        h('div', { className: 'utb-android-tree-filter' }, h('input', { type: 'search', className: 'utb-addr', value: filter,
          onChange: (event) => setFilter(event.target.value), disabled: !connected, placeholder: '过滤 resource-id / text / class',
          'aria-label': '过滤控件树', 'data-utb-android-tree-filter': 'true' })),
        treeNote && h('p', { className: 'utb-android-tree-empty', role: 'status' }, treeNote),
        h('ul', { ref: list, className: 'utb-android-tree-list', 'aria-label': '原生控件节点' },
          visibleNodes.length ? visibleNodes.map((node) => h('li', { key: node.id }, h('button', { type: 'button',
            className: 'utb-android-tree-node', style: { '--android-indent': `${6 + node.depth * 12}px` },
            title: `${node.type} · ${node.resourceId}${node.text ? ` · ${node.text}` : ''}`,
            'data-utb-android-tree-node': node.id, 'aria-pressed': selected === node.id,
            'data-utb-android-hovered': String(hovered === node.id),
            onPointerEnter: () => onHover(node.id), onPointerLeave: () => onHover(null),
            onClick: () => onSelect(node.id),
          }, h('strong', null, node.type), h('code', null, node.resourceId), node.text && h('span', null, node.text))))
            : h('li', { className: 'utb-android-tree-empty' }, treeError || (loading ? '正在采集原生控件树…' : !connected
              ? '连接设备后显示原生控件树'
              : selfDrawn ? '自绘视图降级态 (self_drawn)：没有可用原生控件节点' : '没有匹配的控件'))),
        connected && h(ANDROID_NodeDetails, {
          node: nodes.find((node) => node.id === selected), bounds: nodes.find((node) => node.id === selected)?.bounds,
          onCopyLocator, onReference,
        })));
    }

    const ANDROID_KEYS = {
      Backspace: 'KEYCODE_DEL', Enter: 'KEYCODE_ENTER',
      Escape: 'KEYCODE_BACK', ArrowLeft: 'KEYCODE_DPAD_LEFT', ArrowRight: 'KEYCODE_DPAD_RIGHT',
      ArrowUp: 'KEYCODE_DPAD_UP', ArrowDown: 'KEYCODE_DPAD_DOWN',
    };

    function ANDROID_Phone({ activity, screen, scale, area, preset, fit, frame, frameError, nodes, matchingTree,
      showBounds, selected, hovered, picking, onHover, onPick, onInput, inputReady, pointerEnabled, darkTheme,
      permission, secure, selfDrawn, onImageError }) {
      const gesture = React.useRef(null);
      const keyboard = React.useRef(null);
      const composing = React.useRef(false);
      const highlighted = hovered ?? selected;
      const width = frame?.width || 0;
      const height = frame?.height || 0;
      const { ratio, frameSize, shell, bezel } = ANDROID_fitFrame(width, height, area, preset, fit, scale);
      const canLocate = matchingTree && !frameError && !secure;

      function point(event, clamp = false) {
        const rect = event.currentTarget.getBoundingClientRect();
        if (!rect.width || !rect.height || !width || !height) return null;
        const x = Math.floor((event.clientX - rect.left) * width / rect.width);
        const y = Math.floor((event.clientY - rect.top) * height / rect.height);
        if (!clamp && (x < 0 || x >= width || y < 0 || y >= height)) return null;
        return { x: Math.max(0, Math.min(width - 1, x)), y: Math.max(0, Math.min(height - 1, y)) };
      }

      function findNode(coordinates) {
        if (!coordinates || !canLocate) return null;
        const { x, y } = coordinates;
        let best = null;
        let bestArea = Infinity;
        for (const node of nodes) {
          if (!node.bounds) continue;
          const [left, top, right, bottom] = node.bounds;
          if (x < left || x >= right || y < top || y >= bottom) continue;
          const area = (right - left) * (bottom - top);
          if (!best || node.depth > best.depth || (node.depth === best.depth && area < bestArea)) {
            best = node;
            bestArea = area;
          }
        }
        return best?.id ?? null;
      }

      function pointerDown(event) {
        if (event.button !== 0 || event.isPrimary === false || !pointerEnabled || (!picking && !inputReady)) return;
        const coordinates = point(event);
        if (!coordinates) return;
        event.preventDefault();
        if (!picking) keyboard.current?.focus({ preventScroll: true });
        event.currentTarget.setPointerCapture?.(event.pointerId);
        gesture.current = { ...coordinates, width, height, geometryVersion: frame.geometryVersion, picking, pointerId: event.pointerId,
          clientX: event.clientX, clientY: event.clientY, time: event.timeStamp };
      }

      function pointerMove(event) {
        if (picking) onHover(findNode(point(event)));
        const start = gesture.current;
        if (!start || start.pointerId !== event.pointerId || start.picking || start.movedAt != null) return;
        if (Math.hypot(event.clientX - start.clientX, event.clientY - start.clientY) >= 5) {
          start.movedAt = event.timeStamp;
          event.currentTarget.dataset.gesture = 'drag';
        }
      }

      function clearGesture(event) {
        if (gesture.current?.pointerId !== event.pointerId) return;
        gesture.current = null;
        delete event.currentTarget.dataset.gesture;
      }

      function pointerUp(event) {
        const start = gesture.current;
        if (!start || start.pointerId !== event.pointerId) return;
        clearGesture(event);
        if (!pointerEnabled || start.width !== width || start.height !== height || start.geometryVersion !== frame.geometryVersion || start.picking !== picking) return;
        const end = point(event, !picking);
        if (!end) return;
        if (picking) {
          const id = findNode(end);
          if (id != null) onPick(id);
          return;
        }
        if (!inputReady) return;
        const elapsed = event.timeStamp - start.time;
        const moved = start.movedAt != null || Math.hypot(event.clientX - start.clientX, event.clientY - start.clientY) >= 5;
        const drag = moved && (start.movedAt ?? event.timeStamp) - start.time >= 500;
        const swipe = moved || elapsed >= 500;
        const args = { kind: swipe ? 'swipe' : 'tap', x: start.x, y: start.y, frameWidth: width, frameHeight: height };
        if (Number.isInteger(start.geometryVersion)) args.geometryVersion = start.geometryVersion;
        if (swipe) Object.assign(args, { x2: moved ? end.x : start.x, y2: moved ? end.y : start.y,
          durationMs: Math.max(50, Math.min(10000, Math.round(drag ? event.timeStamp - (start.movedAt ?? start.time) : elapsed))) });
        if (drag) args.dragAndDrop = true;
        onInput(args);
      }

      function sendText(element) {
        const text = element.value;
        element.value = '';
        if (text && pointerEnabled && inputReady && !picking) onInput({ kind: 'text', text });
      }

      function keyboardDown(event) {
        if (!pointerEnabled || !inputReady || picking || composing.current || event.nativeEvent.isComposing
          || event.ctrlKey || event.altKey || event.metaKey) return;
        const key = ANDROID_KEYS[event.key];
        if (key) {
          event.preventDefault();
          onInput({ kind: 'key', key });
        }
      }

      return h('div', { className: 'utb-android-phone-space', 'data-utb-android-form-factor': preset.id,
        'data-utb-android-orientation': shell.width > shell.height ? 'landscape' : 'portrait',
        'data-utb-android-preset-frame': `${preset.w}x${preset.h}`, style: { width: shell.width, height: shell.height } },
        h('div', { className: 'utb-android-phone', style: { ...shell, ...bezel } },
          preset.id === 'phone' && ['l-top', 'l-bot', 'r-top', 'r-bot'].map((corner) => h('span', {
            key: corner, className: `utb-android-antenna utb-android-antenna-${corner}`, 'aria-hidden': true,
          })),
          h('div', { className: 'utb-android-glass' },
            preset.id !== 'watch' && h('div', { className: 'utb-android-top-bezel' },
              preset.id === 'phone' && h('span', { className: 'utb-android-earpiece' }),
              h('span', { className: 'utb-android-camera' })),
            h('div', { className: 'utb-android-screen-frame' },
              h('div', {
                className: 'utb-android-screen utb-android-live-screen', 'data-utb-android-screen': activity ?? '',
                'data-utb-android-pick': String(picking), 'data-theme': darkTheme === true ? 'dark' : darkTheme === false ? 'light' : 'unknown',
                'data-utb-android-secure': String(secure ?? ''), 'data-utb-android-self-drawn': String(selfDrawn ?? ''),
                'data-utb-android-permission': String(permission ?? ''), 'data-utb-android-selfdrawn': selfDrawn === true ? 'true' : undefined,
                'aria-label': 'Android 设备画面',
                title: selfDrawn === true ? '已检测到自绘 SurfaceView，部分元素可能没有原生节点' : undefined,
              }, frame && !frameError && h('div', {
                ref: screen, className: 'utb-android-frame', style: frameSize,
                'data-utb-android-node': 'content',
                onPointerDown: pointerDown, onPointerUp: pointerUp,
                onPointerCancel: clearGesture, onLostPointerCapture: clearGesture,
                onPointerMove: pointerMove,
                onPointerLeave: picking ? () => onHover(null) : undefined,
              }, h('img', { src: frame.url, alt: 'Android 设备实时画面', draggable: false, onError: () => onImageError(frame) }),
                frame.video && h('canvas', { ref: frame.video, width: frame.width, height: frame.height, 'aria-hidden': true }),
                h('textarea', {
                  ref: keyboard, className: 'utb-android-keyboard', 'aria-label': '向 Android 设备输入文本',
                  'aria-description': 'ADB 支持可打印 ASCII 文本',
                  tabIndex: pointerEnabled && inputReady && !picking ? 0 : -1, autoComplete: 'off', spellCheck: false,
                  onKeyDown: keyboardDown,
                  onCompositionStart: () => { composing.current = true; },
                  onCompositionEnd: (event) => { composing.current = false; sendText(event.currentTarget); },
                  onInput: (event) => { if (!composing.current && !event.nativeEvent.isComposing) sendText(event.currentTarget); },
                }),
                h('div', { className: 'utb-android-boxes', 'aria-hidden': true, 'data-utb-android-bounds': String(showBounds) },
                  canLocate && nodes.map(({ id, bounds }) => {
                    if (!bounds || (!showBounds && id !== highlighted)) return null;
                    const [x1, y1, x2, y2] = bounds;
                    return h('div', { key: id, className: 'utb-android-bound', 'data-utb-android-bound': id,
                      'data-highlight': String(id === highlighted),
                      style: { left: x1 * ratio, top: y1 * ratio, width: (x2 - x1) * ratio, height: (y2 - y1) * ratio } });
                  }))),
                (!frame || frameError) && h('p', { className: 'utb-android-screen-message', role: 'status' }, frameError || '正在获取设备画面…'),
                secure === true && h('div', { className: 'utb-android-secure', 'data-utb-android-secure-screen': 'true' },
                  h(ANDROID_Icon, { name: 'lock', size: 34 }), h('strong', null, '受 FLAG_SECURE 保护'))),
            ),
            h('div', { className: 'utb-android-navigation', role: 'group', 'aria-label': 'Android 系统导航' },
              [
                ['KEYCODE_APP_SWITCH', '多任务（最近使用的应用）', h('rect', { x: 6, y: 6, width: 12, height: 12, rx: 2.5 })],
                ['KEYCODE_HOME', '返回主页', h('circle', { cx: 12, cy: 12, r: 6 })],
                ['KEYCODE_BACK', '返回上一页', h('polyline', { points: '15 18 9 12 15 6' })],
              ].map(([key, label, shape]) => h('button', {
                key, type: 'button', title: label, 'aria-label': label, 'data-utb-android-nav-key': key, disabled: !inputReady,
                onClick: () => onInput({ kind: 'key', key }),
              }, h('svg', { width: 14, height: 14, viewBox: '0 0 24 24', stroke: 'currentColor', strokeWidth: 1.5, strokeLinecap: 'round', strokeLinejoin: 'round', fill: 'none', 'aria-hidden': true }, shape)))),
          ),
          h('div', { className: 'utb-android-hw utb-android-hw-vol', role: 'group', 'aria-label': '机身音量键' },
            h('button', { type: 'button', 'aria-label': '音量加', title: '音量 +', 'data-utb-android-hw': 'volup',
              disabled: !inputReady, onClick: () => onInput({ kind: 'key', key: 'KEYCODE_VOLUME_UP' }) }),
            h('button', { type: 'button', 'aria-label': '音量减', title: '音量 -', 'data-utb-android-hw': 'voldown',
              disabled: !inputReady, onClick: () => onInput({ kind: 'key', key: 'KEYCODE_VOLUME_DOWN' }) })),
          h('div', { className: 'utb-android-hw utb-android-hw-power', role: 'group', 'aria-label': '机身电源键' },
            h('button', { type: 'button', 'aria-label': '电源键', title: '电源 / 锁屏唤醒', 'data-utb-android-hw': 'power',
              disabled: !inputReady, onClick: () => onInput({ kind: 'key', key: 'KEYCODE_POWER' }) }))));
    }

    function ANDROID_Dialog({ kind, title, onClose, children }) {
      const dialog = React.useRef(null);
      const titleId = React.useId();
      React.useLayoutEffect(() => {
        const element = dialog.current;
        element.showModal();
        element.querySelector('[data-utb-android-dialog-initial]')?.focus({ preventScroll: true });
        return () => { if (element.open) element.close(); };
      }, []);
      return h('dialog', { ref: dialog, className: 'utb-android-dialog', role: 'dialog', 'aria-modal': true,
        'aria-labelledby': titleId, [`data-utb-android-${kind}-modal`]: 'true',
        onClick: (event) => {
          if (event.target === event.currentTarget) {
            event.stopPropagation();
            onClose();
          }
        },
        onCancel: (event) => { event.preventDefault(); event.stopPropagation(); onClose(); },
      }, h('div', { className: 'utb-android-dialog-head' },
        h('h2', { id: titleId }, title), h(ANDROID_Tool, { name: 'close-dialog', label: `关闭${title}`, onClick: onClose }, '×')),
      h('div', { className: 'utb-android-dialog-body' }, children));
    }

    function ANDROID_FileDrop({ onFiles, busy, apkOnly }) {
      const input = React.useRef(null);
      const [dragOver, setDragOver] = React.useState(false);
      function submit(fileList) { onFiles(Array.from(fileList || [])); }
      return h(React.Fragment, null,
        h('input', {
          ref: input, type: 'file', multiple: !apkOnly, accept: apkOnly ? '.apk' : undefined,
          disabled: busy, hidden: true, 'data-utb-android-drop-input': 'true',
          onChange: (event) => { submit(event.target.files); event.target.value = ''; },
        }),
        h('button', {
          type: 'button', className: `utb-android-dropzone${dragOver ? ' is-dragover' : ''}`,
          'data-utb-android-dropzone': 'true', 'aria-label': apkOnly ? '安装本地 APK' : '拖入 APK 或文件到手机', disabled: busy,
          onClick: () => input.current?.click(),
          onDragEnter: (event) => { event.preventDefault(); setDragOver(true); },
          onDragOver: (event) => {
            event.preventDefault();
            if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy';
            setDragOver(true);
          },
          onDragLeave: (event) => {
            if (event.relatedTarget && event.relatedTarget.nodeType && event.currentTarget.contains(event.relatedTarget)) return;
            setDragOver(false);
          },
          onDrop: (event) => {
            event.preventDefault();
            event.stopPropagation();
            setDragOver(false);
            if (!busy) submit(event.dataTransfer?.files);
          },
        },
          h('span', { className: 'utb-android-dropzone-icon' }, h(ANDROID_Icon, { name: 'upload', size: 28 })),
          h('strong', null, apkOnly ? '把 APK 拖到这里' : '把 APK 或文件拖到这里'),
          h('span', null, apkOnly ? 'APK 会安装到当前设备' : 'APK 会安装到当前设备，其他文件会推送到 /sdcard/Download'),
          h('span', { className: 'utb-android-dropzone-hint' }, busy ? '正在处理文件…' : '也可以点击选择文件')));
    }

    function ANDROID_DeviceWarning(entry) {
      if (entry.auth === 'unauthorized') return '待手机授权';
      if (entry.auth === 'offline') return '离线';
      return entry.miuiBlocked && entry.channel === 'adb' ? 'MIUI 点击受限' : '';
    }

    function ANDROID_QuickConnect({ devices, tabs, ready, busy, message, onConnect, onDisconnect, onSave, onEdit, onDelete, onTest, onOpenManager }) {
      return h('div', { className: 'utb-android-quick', 'data-utb-android-quick-connect': 'true' },
        h('div', { className: 'utb-android-quick-head' },
          h('h2', null, '选择 Android 设备'),
          h('div', { className: 'utb-android-quick-actions' },
            h(ANDROID_Action, {
               label: '添加设备', 'data-utb-android-quick-add': 'true', 'aria-haspopup': 'dialog', disabled: !ready,
              onClick: (event) => onOpenManager('add', event),
            }, h(ANDROID_Icon, { name: 'plus' }), '添加设备'),
            h(ANDROID_Tool, {
              name: 'open-manage', label: '管理设备', title: '管理设备', 'aria-haspopup': 'dialog',
               'data-utb-android-quick-manage': 'true', disabled: !ready, onClick: (event) => onOpenManager('list', event),
            }, h(ANDROID_Icon, { name: 'gear' })))),
        devices.length ? h('ul', { className: 'utb-android-quick-list', 'aria-label': 'Android 设备' }, devices.map((entry) => {
          const authorized = entry.auth === 'authorized';
          const needsAuthorization = entry.auth === 'unauthorized';
          const warning = ANDROID_DeviceWarning(entry);
          const bound = tabs.some((tab) => tab.deviceId === entry.id);
          return h('li', { key: entry.id, className: 'utb-android-quick-row', 'data-utb-android-device': entry.id, 'data-utb-android-device-auth': entry.auth },
            h('div', { className: 'utb-android-quick-info' },
              h('div', { className: 'utb-android-device-top' },
                h('span', { className: 'utb-android-status-dot', 'data-status': warning ? 'warn' : 'ready', 'aria-hidden': true }),
                h('strong', { className: 'utb-android-device-title' }, entry.name),
                warning && h('span', { className: 'utb-android-tag', 'data-tone': 'warn', 'data-utb-android-warning': 'true' }, warning)),
               h('span', { className: 'utb-android-device-meta' }, [entry.transport, entry.version && `Android ${entry.version}`].filter(Boolean).join(' · '))),
            h('div', { className: 'utb-android-quick-ops' },
              h('span', {
                className: 'utb-android-tag', 'data-tone': entry.saved ? 'ok' : undefined,
                'data-utb-android-device-persist': entry.saved ? 'saved' : 'detected',
              }, entry.saved ? '已保存设备' : '探测设备'),
              !entry.saved && h('button', {
                type: 'button', className: 'utb-android-row-icon', title: '保存为持久设备档案',
                'aria-label': `保存 ${entry.name} 为持久设备档案`, 'data-utb-android-device-save': entry.id, disabled: !ready || busy,
                onClick: (event) => { event.stopPropagation(); onSave(entry.id); },
              }, h(ANDROID_Icon, { name: 'save' })),
              entry.saved && h('button', {
                type: 'button', className: 'utb-android-row-icon', title: '编辑设备',
                'aria-label': `编辑 ${entry.name}`, 'data-utb-android-device-edit': entry.id, disabled: !ready || busy,
                onClick: (event) => { event.stopPropagation(); onEdit(entry, event); },
              }, h(ANDROID_Icon, { name: 'edit' })),
              entry.saved && h('button', {
                type: 'button', className: 'utb-android-row-icon', title: '删除设备档案',
                'aria-label': `删除 ${entry.name}`, 'data-utb-android-device-delete': entry.id, disabled: !ready || busy,
                onClick: (event) => { event.stopPropagation(); onDelete(entry.id); },
              }, h(ANDROID_Icon, { name: 'trash' })),
              authorized && h('button', {
                type: 'button', className: 'utb-android-row-icon', title: '测试连接',
                 'aria-label': `测试连接 ${entry.name}`, 'data-utb-android-device-test': entry.id, disabled: !ready || busy,
                onClick: (event) => { event.stopPropagation(); onTest(entry); },
              }, h(ANDROID_Icon, { name: 'test' })),
              bound ? h(ANDROID_Action, {
                 label: `断开连接 ${entry.name}`, 'data-utb-android-device-disconnect': entry.id, disabled: !ready || busy,
                onClick: (event) => { event.stopPropagation(); onDisconnect(entry); },
               }, '断开连接') : h(ANDROID_Action, {
                 label: needsAuthorization ? `授权并连接 ${entry.name}` : `连接 ${entry.name}`,
                 'data-primary': 'true', 'data-utb-android-device-connect': entry.id, disabled: !ready || busy,
                onClick: (event) => { event.stopPropagation(); onConnect(entry); },
               }, needsAuthorization ? '授权并连接' : '连接')));
        })) : h('div', { className: 'utb-android-empty', 'data-utb-android-quick-empty': 'true' },
          message || '暂无设备，点击「添加设备」扫描或填写连接信息'));
    }

    function ANDROID_DeviceManager({
      devices, tabs, initialTab = 'list', initialEditing = null, onConnect, onDisconnect, onSave, onEdit, onDelete, onUpdateChannel, onAdd, onTest, onScan, onNotice, busy,
    }) {
      const firstMode = ANDROID_ADD_MODES[0];
      const initialEdit = initialEditing || null;
      const splitEdit = (entry) => {
        if (!entry) return { endpoint: firstMode.endpoint, port: firstMode.port || '' };
        if (entry.mode !== 'emulator') return { endpoint: entry.endpoint, port: '' };
        const network = /^(.*):(\d+)$/u.exec(entry.endpoint);
        return network ? { endpoint: network[1], port: network[2] } : { endpoint: entry.endpoint, port: '' };
      };
      const initialForm = splitEdit(initialEdit);
      const [editing, setEditing] = React.useState(initialEdit);
      const [tab, setTab] = React.useState(initialEdit ? 'add' : initialTab === 'add' ? 'add' : 'list');
      const [mode, setMode] = React.useState(initialEdit?.mode || firstMode.id);
      const [name, setName] = React.useState(initialEdit?.name || '');
      const [endpoint, setEndpoint] = React.useState(initialForm.endpoint);
      const [pairCode, setPairCode] = React.useState(initialEdit ? '' : firstMode.pairCode || '');
      const [port, setPort] = React.useState(initialForm.port);
      const [wifiNeedPair, setWifiNeedPair] = React.useState(false);
      const [pairPort, setPairPort] = React.useState('');
      const [emulatorNameAutofilled, setEmulatorNameAutofilled] = React.useState(false);
      const [channel, setChannel] = React.useState(initialEdit?.channel || 'adb');
      const scanRevision = React.useRef(0);
      function chooseMode(next) {
        const def = ANDROID_ADD_MODES.find((item) => item.id === next) || firstMode;
        scanRevision.current++;
        setMode(def.id);
        setName('');
        setEndpoint(def.endpoint);
        setPairCode(def.pairCode || '');
        setPort(def.port || '');
        setWifiNeedPair(false);
        setPairPort('');
        setEmulatorNameAutofilled(false);
        setChannel('adb');
      }
      function validPairCode() {
        const code = pairCode.trim();
        return code.length === 6 && [...code].every((ch) => ch >= '0' && ch <= '9');
      }
      function validPort(value) {
        return /^\d+$/.test(value.trim()) && Number(value) >= 1 && Number(value) <= 65535;
      }
      function formInvalid() {
        if (mode === 'usb' && !endpoint.trim()) return '请先填写 USB 序列号';
        if (mode === 'wifi') {
          const delimiter = endpoint.lastIndexOf(':');
          if (delimiter < 1 || !endpoint.slice(0, delimiter).trim() || !validPort(endpoint.slice(delimiter + 1))) return '请填写 IP 与有效的连接端口';
          if (wifiNeedPair) {
            if (!validPort(pairPort)) return '请填写有效的配对端口';
            if (!validPairCode()) return '请输入 6 位无线配对码';
          }
        }
        if (mode === 'emulator' && !/^emulator-\d+$/.test(endpoint.trim()) && !validPort(port)) return '请填写有效的 ADB 端口或扫描运行中的模拟器';
        return '';
      }
      function buildProfile() {
        const invalid = formInvalid();
        if (invalid) { onNotice(invalid); return null; }
        const isEmulator = mode === 'emulator';
        return {
          name: name.trim() || (isEmulator ? '本地模拟器' : '新 Android 设备'),
          mode, endpoint: endpoint.trim() || '127.0.0.1', channel: isEmulator ? 'adb' : channel,
          ...(isEmulator && port.trim() && !/^emulator-\d+$/.test(endpoint.trim()) ? { port: Number(port) } : {}),
          ...(mode === 'wifi' && wifiNeedPair ? { pairPort: Number(pairPort), pairCode: pairCode.trim() } : {}),
        };
      }

      async function submit(connectNow) {
        const profile = buildProfile();
        if (!profile) return;
        if (await onAdd(profile, connectNow, editing?.id) && !connectNow) {
          setEditing(null);
          setTab('list');
        }
      }

      async function scanMode() {
        const revision = ++scanRevision.current;
        const found = await onScan({ mode, ...(mode === 'emulator' && !endpoint.startsWith('emulator-')
          ? { host: endpoint.trim() || '127.0.0.1', ...(validPort(port) ? { port: Number(port) } : {}) } : {}) });
        if (!found || revision !== scanRevision.current) return;
        const transport = ANDROID_ADD_MODES.find((item) => item.id === mode).transport;
        const matches = found.filter((entry) => entry.transport === transport && (entry.endpoint || entry.serial));
        if (!matches.length) { onNotice(`未扫描到${transport}设备`); return; }
        const first = matches.find((entry) => entry.auth === 'authorized') || matches[0];
        const address = first.endpoint || first.serial;
        const network = mode === 'emulator' ? /^(.*):(\d+)$/.exec(address) : null;
        setEndpoint(network ? network[1] : mode === 'usb' ? first.serial || address : address);
        if (mode === 'emulator') setPort(network ? network[2] : '');
        if (!name.trim() || emulatorNameAutofilled) {
          setName(first.name);
          setEmulatorNameAutofilled(mode === 'emulator');
        }
        onNotice(`扫描到 ${matches.length} 台设备，已填入 ${first.name}`);
      }
      function chooseEmulatorPreset(preset) {
        if (endpoint.startsWith('emulator-')) setEndpoint('127.0.0.1');
        setPort(String(preset.port));
        if (!name.trim() || emulatorNameAutofilled) {
          setName(preset.name);
          setEmulatorNameAutofilled(true);
        }
      }
      function testForm() {
        const profile = buildProfile();
        if (profile) onTest({ profile });
      }
      const field = (label, control, span = false) => h('label', {
        className: `utb-android-field${span ? ' utb-android-field-span' : ''}`,
      }, h('span', { className: 'utb-android-field-label' }, label), control);
      const namePlaceholder = mode === 'usb' ? '例如 Vivo X200 Pro' : mode === 'wifi' ? '例如 Xiaomi 14' : '例如 MuMu 模拟器';
      const fields = [field('设备名称', h('input', {
        type: 'text', className: 'utb-addr', 'data-utb-android-add-name': 'true', value: name, placeholder: namePlaceholder,
        maxLength: 80, onChange: (event) => {
          setName(event.target.value);
          if (mode === 'emulator') setEmulatorNameAutofilled(false);
        },
      }), mode === 'emulator')];
      if (mode === 'usb') {
        fields.push(field('USB 序列号', h('div', { className: 'utb-android-input-wrap' },
          h('input', {
            type: 'text', className: 'utb-addr utb-android-input-suffix-room', 'aria-label': 'USB 序列号',
            'data-utb-android-add-endpoint': 'true', value: endpoint, placeholder: '自动扫描或手动输入',
            maxLength: 120, onChange: (event) => setEndpoint(event.target.value),
          }),
          h('button', {
            type: 'button', className: 'utb-android-input-suffix', title: '重新扫描 USB 设备', 'aria-label': '重新扫描 USB 设备',
             'data-utb-android-add-scan': 'true', disabled: busy, onClick: scanMode,
          }, h(ANDROID_Icon, { name: 'refresh' })))));
      } else if (mode === 'wifi') {
        fields.push(field('IP 与端口', h('input', {
          type: 'text', className: 'utb-addr', 'data-utb-android-add-endpoint': 'true', value: endpoint,
          placeholder: '192.168.1.108:5555', maxLength: 120, onChange: (event) => setEndpoint(event.target.value),
        })));
        fields.push(h('label', { className: 'utb-android-checkbox-row' },
          h('input', {
            type: 'checkbox', checked: wifiNeedPair, 'data-utb-android-add-wifi-pair': 'true',
            onChange: (event) => setWifiNeedPair(event.target.checked),
          }), h('span', null, '首次连接需要配对码 (Android 11+)')));
        if (wifiNeedPair) {
          fields.push(field('配对端口', h('input', {
            type: 'text', className: 'utb-addr', 'data-utb-android-add-pair-port': 'true', value: pairPort,
            placeholder: '37891', maxLength: 10, onChange: (event) => setPairPort(event.target.value),
          })));
          fields.push(field('6 位配对码', h('input', {
            type: 'text', className: 'utb-addr', 'data-utb-android-add-code': 'true', value: pairCode,
            placeholder: '482910', maxLength: 6, inputMode: 'numeric', onChange: (event) => setPairCode(event.target.value),
          })));
        }
      } else {
        fields.push(field('IP 地址', h('input', {
          type: 'text', className: 'utb-addr', 'data-utb-android-add-endpoint': 'true', value: endpoint,
          placeholder: '127.0.0.1', maxLength: 120, onChange: (event) => setEndpoint(event.target.value),
        })));
        fields.push(field('ADB 端口', h('div', { className: 'utb-android-input-wrap' },
          h('input', {
            type: 'text', className: 'utb-addr utb-android-input-suffix-room', 'aria-label': 'ADB 端口',
            'data-utb-android-add-port': 'true', value: port, placeholder: '16384', maxLength: 10,
            onChange: (event) => setPort(event.target.value),
          }),
          h('button', {
            type: 'button', className: 'utb-android-input-suffix', title: '扫描本地运行中的模拟器',
             'aria-label': '扫描本地运行中的模拟器', 'data-utb-android-add-emulator-scan': 'true', disabled: busy, onClick: scanMode,
          }, h(ANDROID_Icon, { name: 'refresh' })))));
        fields.push(h('div', { className: 'utb-android-emulator-presets', 'data-utb-android-emulator-presets': 'true' },
          h('span', { className: 'utb-android-preset-label' }, '常用端口:'),
          ANDROID_EMULATOR_PRESETS.map((preset) => h('button', {
            key: `${preset.name}:${preset.port}`, type: 'button', className: 'utb-android-preset-chip',
            'data-utb-android-emulator-preset': preset.port, 'data-name': preset.name, 'data-port': preset.port,
            onClick: () => chooseEmulatorPreset(preset),
          }, preset.label))));
      }
      const channelSection = mode !== 'emulator' && h('div', { className: 'utb-android-form-section' },
        h('div', { className: 'utb-android-section-label' }, '控制通道'),
        h('div', { className: 'utb-android-channel-cards', role: 'group', 'aria-label': '控制通道' },
          [
            { id: 'adb', title: 'ADB 原生', tag: '推荐', desc: '免装包、低延迟' },
             { id: 'accessibility', dataId: 'helper_apk', title: '无障碍助手', tag: '', desc: '使用设备上的无障碍输入服务' },
          ].map((item) => h('button', {
            key: item.id, type: 'button', className: 'utb-android-channel-card',
             'aria-pressed': channel === item.id, 'data-utb-android-add-channel': item.dataId || item.id, onClick: () => setChannel(item.id),
          },
            h('strong', null, item.title, item.tag ? h('span', { className: 'utb-android-tag', 'data-tone': 'ok', style: { marginLeft: '4px' } }, item.tag) : null),
            h('span', null, item.desc)))));
      const addForm = h('div', { className: 'utb-android-mgr-form', 'data-utb-android-add-device': 'true' },
        h('div', { className: 'utb-android-form-section' },
          h('div', { className: 'utb-android-section-label' }, '连接方式'),
          h('div', { className: 'utb-seg utb-android-mode-seg', role: 'group', 'aria-label': '连接方式' },
            ANDROID_ADD_MODES.map((def) => h('button', {
              key: def.id, type: 'button', className: 'utb-seg-btn', 'aria-pressed': mode === def.id,
              'data-utb-android-add-mode': def.id, onClick: () => chooseMode(def.id),
            }, def.label))),
          h('div', { className: 'utb-android-mgr-form-grid' }, fields)),
        channelSection);
      const list = h('ul', { className: 'utb-android-mgr-list', 'aria-label': '已有设备列表' }, devices.length ? devices.map((entry) => {
         const warning = ANDROID_DeviceWarning(entry);
         const bound = tabs.some((tab) => tab.deviceId === entry.id);
        return h('li', {
          key: entry.id, className: 'utb-android-device', 'data-utb-android-device': entry.id, 'data-utb-android-device-auth': entry.auth,
        },
          h('button', {
            type: 'button', className: 'utb-android-device-main utb-android-device-connect',
            'data-utb-android-mgr-connect': entry.id,
             title: entry.auth === 'unauthorized' ? `授权并连接 ${entry.name}` : `连接 / 切换到 ${entry.name}`,
             disabled: busy, onClick: () => onConnect(entry),
          },
            h('span', { className: 'utb-android-device-top' },
              h('span', { className: 'utb-android-status-dot', 'data-status': warning ? 'warn' : 'ready', 'aria-hidden': true }),
              h('strong', { className: 'utb-android-device-title' }, entry.name),
              warning && h('span', { className: 'utb-android-tag', 'data-tone': 'warn', 'data-utb-android-warning': 'true' }, warning)),
            h('span', { className: 'utb-android-device-meta utb-android-mono' },
              [entry.transport, entry.version && `Android ${entry.version}`, entry.endpoint].filter(Boolean).join(' · '))),
          h('div', { className: 'utb-android-device-ops' },
            h('span', {
              className: 'utb-android-tag', 'data-tone': entry.saved ? 'ok' : undefined,
              'data-utb-android-device-persist': entry.saved ? 'saved' : 'detected',
            }, entry.saved ? '已保存设备' : '探测设备'),
            entry.transport === '模拟器'
              ? h('span', {
                className: 'utb-android-static-channel', 'data-utb-android-mgr-channel-static': entry.id,
                title: '模拟器固定使用 ADB 原生', 'aria-label': `${entry.name} 控制通道：ADB 原生（固定）`,
              }, 'ADB 原生')
              : h('select', {
                className: 'utb-select', 'aria-label': `${entry.name} 控制通道`, title: '控制通道',
                 'data-utb-android-mgr-channel': entry.id, value: entry.channel, disabled: busy,
                onChange: (event) => onUpdateChannel(entry.id, event.target.value),
              },
                h('option', { value: 'adb' }, 'ADB 原生'),
                 h('option', { value: 'accessibility' }, '无障碍助手')),
            bound && h(ANDROID_Action, {
              label: `断开连接 ${entry.name}`, 'data-utb-android-mgr-disconnect': entry.id, disabled: busy,
              onClick: (event) => { event.stopPropagation(); onDisconnect(entry); },
            }, '断开连接'),
            !entry.saved && h('button', {
              type: 'button', className: 'utb-android-action',
              title: `保存 ${entry.name} 为持久设备档案`, 'aria-label': `保存 ${entry.name} 为持久设备档案`,
              'data-utb-android-mgr-save': entry.id, disabled: busy,
              onClick: (event) => { event.stopPropagation(); onSave(entry.id); },
            }, '保存'),
            h('button', {
              type: 'button', className: 'utb-android-row-icon', title: '编辑设备',
              'aria-label': `编辑 ${entry.name}`, 'data-utb-android-mgr-edit': entry.id, disabled: busy || !entry.saved,
              onClick: (event) => { event.stopPropagation(); onEdit(entry, event); },
            }, h(ANDROID_Icon, { name: 'edit' })),
            h('button', {
              type: 'button', className: 'utb-android-row-icon', title: '删除设备',
               'aria-label': `删除 ${entry.name}`, 'data-utb-android-mgr-delete': entry.id, disabled: busy || !entry.saved,
              onClick: (event) => { event.stopPropagation(); onDelete(entry.id); },
            }, h(ANDROID_Icon, { name: 'trash' }))));
      }) : h('li', { className: 'utb-android-empty', 'data-utb-android-mgr-empty': 'true' }, '暂无已保存的设备'));
      const addFooter = tab === 'add' && h('div', { className: 'utb-android-add-footer', 'data-utb-android-add-footer': 'true' },
         h(ANDROID_Action, { label: editing ? '测试连接修改后的设备' : '测试连接新设备', 'data-utb-android-add-test': 'true', disabled: busy, onClick: testForm }, '测试连接'),
        h('div', { className: 'utb-android-add-footer-right' },
          editing && h(ANDROID_Action, { label: '取消编辑', 'data-utb-android-add-cancel-edit': 'true', disabled: busy, onClick: () => { setEditing(null); setTab('list'); } }, '取消编辑'),
           h(ANDROID_Action, { label: editing ? '保存修改' : '仅保存新设备', 'data-utb-android-add-save': 'true', disabled: busy, onClick: () => submit(false) }, editing ? '保存修改' : '仅保存'),
          h(ANDROID_Action, {
            label: '保存并连接新设备', 'data-primary': 'true', 'data-utb-android-add-save-connect': 'true',
             disabled: busy, onClick: () => submit(true),
          }, '保存并连接')));
      return h('div', { className: 'utb-android-mgr', 'data-utb-android-device-manager': tab },
        h('div', { className: 'utb-android-mgr-tabs', role: 'tablist', 'aria-label': '设备管理分类' },
          h('button', {
            type: 'button', role: 'tab', className: 'utb-android-mgr-tab', 'aria-selected': tab === 'list' ? 'true' : 'false',
            'data-utb-android-mgr-tab': 'list', onClick: () => { setEditing(null); setTab('list'); },
          }, `已有设备 (${devices.length})`),
          h('button', {
            type: 'button', role: 'tab', className: 'utb-android-mgr-tab', 'aria-selected': tab === 'add' ? 'true' : 'false',
            'data-utb-android-mgr-tab': 'add', onClick: () => { if (!editing) chooseMode(firstMode.id); setTab('add'); },
          }, editing ? '编辑设备' : '+ 添加新设备')),
        h('div', { className: 'utb-android-mgr-body' }, tab === 'list' ? list : addForm),
        addFooter);
    }

    function ANDROID_Spec() {
      return h(React.Fragment, null,
        h('p', null, '连接设备后可以查看画面和原生控件树，并向设备发送输入。对于自绘容器，原生控件树只能提供系统暴露的节点。'),
        h('p', { className: 'utb-android-muted' }, 'WebView DOM、Flutter Android 和 React Native 专用适配器未接入。日志查询和运行时白盒诊断未接入此面板。'));
    }

    function ANDROID_TabBar({ tabs, devices, activeTabId, onSelect, onClose, onAdd, onLock, ready, busy }) {
      return h('div', {
        className: 'utb-tabs utb-android-tabs', role: 'tablist', 'aria-label': 'Android 设备标签页',
        'data-utb-android-tabs': 'true', 'data-utb-android-tab-count': String(tabs.length),
      }, tabs.map((tab) => {
        const dev = tab.deviceId ? devices.find((entry) => entry.id === tab.deviceId) || null : null;
        const label = ANDROID_TabLabel(dev);
        const active = tab.id === activeTabId;
        return h('div', {
          key: tab.id, role: 'tab', tabIndex: active ? 0 : -1, className: 'utb-tab utb-android-tab',
          'aria-selected': active ? 'true' : 'false', 'aria-label': label,
           title: dev ? `${label} · ${tab.locked ? '已加锁' : '未加锁'}` : label,
          'data-utb-android-tab': tab.id, 'data-utb-android-tab-device': dev?.id || '',
          'data-utb-android-tab-locked': dev ? (tab.locked === true ? 'true' : 'false') : '',
          onClick: () => onSelect(tab.id),
          onKeyDown: (event) => {
            if (event.target !== event.currentTarget) return;
            if (event.key !== 'Enter' && event.key !== ' ') return;
            event.preventDefault();
            onSelect(tab.id);
          },
        },
          dev && h('button', {
            type: 'button', className: 'utb-tab-lock',
            'data-utb-tab-lock': tab.id, 'data-utb-tab-locked': tab.locked === true ? 'true' : 'false',
            'aria-pressed': tab.locked === true,
             title: tab.locked ? '标签已加锁：点击解锁' : '标签未加锁：点击加锁',
             'aria-label': `${label} 标签锁：${tab.locked ? '已加锁，点击解锁' : '未加锁，点击加锁'}`, disabled: busy,
            onClick: (event) => { event.stopPropagation(); onLock(tab.id); },
          }, h(IconTabLock, { locked: tab.locked === true })),
          h('span', { className: 'utb-tab-label' }, label),
          h('button', {
            type: 'button', className: 'utb-tab-close utb-android-tab-close',
            'data-utb-android-tab-close': tab.id,
             title: dev ? '断开并关闭标签' : '关闭标签', disabled: busy,
            'aria-label': '关闭标签：' + label,
            onClick: (event) => { event.stopPropagation(); onClose(tab.id); },
          }, '×'));
        }),
        h('button', {
          type: 'button', className: 'utb-tab-new utb-android-tab-add', 'data-utb-android-tab-add': 'true',
           title: '新建设备会话标签页', 'aria-label': '新建设备会话标签页', disabled: !ready || busy, onClick: onAdd,
        }, '+'));
    }

    function ANDROID_ErrorText(error, fallback) {
      return typeof error === 'string' ? error : error?.message || error?.code || fallback;
    }

    function ANDROID_Workspace({ shared, screenRef, backend, visible = true, onTarget }) {
      const annotationTool = shared.annotation;
      const sizingTool = shared.sizing;
      const [snapshot, setSnapshot] = React.useState(null);
      const [stateError, setStateError] = React.useState('');
      const [observing, setObserving] = React.useState(false);
      const [busy, setBusy] = React.useState(false);
      const [uploading, setUploading] = React.useState(false);
      const [treeOpen, setTreeOpen] = React.useState(false);
      const [treeAnchor, setTreeAnchor] = React.useState(null);
      const [treeRevision, setTreeRevision] = React.useState(0);
      const [filterRevision, setFilterRevision] = React.useState(0);
      const [picking, setPicking] = React.useState(false);
      const [showBounds, setShowBounds] = React.useState(false);
      const [hovered, setHovered] = React.useState(null);
      const [selected, setSelected] = React.useState(null);
      const [treeResult, setTreeResult] = React.useState(null);
      const [frameResult, setFrameResult] = React.useState(null);
      const [deviceStatus, setDeviceStatus] = React.useState(null);
      const [statusRevision, setStatusRevision] = React.useState(0);
      const [routeResult, setRouteResult] = React.useState(null);
      const [notice, setNotice] = React.useState(null);
      const [dropResults, setDropResults] = React.useState([]);
      const [dialog, setDialog] = React.useState(null);
      const [deviceManagerTab, setDeviceManagerTab] = React.useState('list');
      const [deviceManagerEditing, setDeviceManagerEditing] = React.useState(null);
      const [openMenu, setOpenMenu] = React.useState('');
      const toolbarRef = React.useRef(null);
      const stage = React.useRef(null);
      const [area, setArea] = React.useState({ width: 0, height: 0 });
      React.useLayoutEffect(() => {
        const observer = new ResizeObserver(([{ contentRect: { width, height } }]) => {
          if (width && height) setArea(previous => previous.width === width && previous.height === height
            ? previous : { width, height });
        });
        observer.observe(stage.current);
        return () => observer.disconnect();
      }, []);
      const rootRef = React.useRef(null);
      const toastRef = React.useRef(null);
      const localScreen = React.useRef(null);
      const screen = screenRef || localScreen;
      const opener = React.useRef(null);
      const deviceButton = React.useRef(null);
      const treeButton = React.useRef(null);
      const session = React.useRef(null);
      const target = React.useRef(null);
      const management = React.useRef(null);
      const stateRevision = React.useRef(0);
      const inputGuard = React.useRef(null);
      const treeId = React.useId();
      const available = Boolean(backend?.available);
      const state = snapshot?.backend === backend ? snapshot?.value : null;
      const tabs = state?.tabs ?? [];
      const savedDevices = state?.devices ?? [];
      const activeTab = tabs.find((tab) => tab.id === state?.activeTabId);
      const device = savedDevices.find((entry) => entry.id === activeTab?.deviceId);
      const connected = Boolean(activeTab?.deviceId);
      const dependency = state?.dependency;
      const dependencyError = dependency?.status === 'unavailable' ? ANDROID_ErrorText(dependency, 'Android 依赖不可用') : '';
      const online = available && connected && !dependencyError && device?.auth === 'authorized';
      const tabId = activeTab?.id;
      const generation = activeTab?.generation;
      const lease = activeTab?.lease;
      const targetKey = online ? JSON.stringify([tabId, generation, activeTab.deviceId]) : '';
      const watching = visible && observing;
      const ready = Boolean(available && activeTab && !dependencyError);
      const inputReady = online && watching && !busy && !uploading && lease === 'human';
      const frameState = frameResult?.key === targetKey && frameResult?.backend === backend ? frameResult : null;
      const frame = frameState?.frame || null;
      const geometry = frame ? `${frame.width}x${frame.height}:${frame.geometryVersion ?? ''}` : '';
      const frameError = frameState?.error || (connected && !online
        ? dependencyError || (!available ? 'Android 后端不可用'
          : device?.auth === 'unauthorized' ? '请在手机上确认 USB 调试授权' : '设备离线，请重新连接') : '');
      const currentStatus = deviceStatus?.key === targetKey && deviceStatus?.backend === backend ? deviceStatus : null;
      const { activity, darkTheme, permission, secure, selfDrawn, proxyOn } = currentStatus?.value || {};
      const foregroundPackage = currentStatus?.value?.package;
      const tree = watching && treeResult?.key === targetKey && treeResult?.backend === backend && treeResult?.geometry === geometry
        && treeResult?.revision === treeRevision && treeResult?.activity === activity ? treeResult : null;
      const treeSample = tree?.value;
       const treeChangedDuringSample = treeSample?.observations?.includes('foreground-changed-during-native-tree-sample');
      const frameRotation = frame?.rotation ?? treeSample?.frameRotation;
      const matchingTree = Boolean(frame && treeSample && !treeChangedDuringSample
        && treeSample.width === frame.width && treeSample.height === frame.height
        && (!Number.isInteger(treeSample.rotation) || !Number.isInteger(frameRotation) || treeSample.rotation === frameRotation));
      const nodes = treeChangedDuringSample ? [] : treeSample?.nodes || [];
      const routes = routeResult?.key === targetKey && routeResult?.backend === backend && routeResult?.activity === activity ? routeResult : null;
      const canvasScale = Math.max(.01, Math.min(2, Number(sizingTool.scale) || 1));
      const sizingWidth = Number(sizingTool.width) || 0;
      const sizingHeight = Number(sizingTool.height) || 0;
      const preset = { w: sizingWidth || 393, h: sizingHeight || 852 };
      preset.id = ANDROID_factor(preset.w, preset.h);
      const autoKey = React.useRef('');
      React.useLayoutEffect(() => {
        if (!targetKey) { autoKey.current = ''; return; }
        if (!frame) return;
        const key = `${targetKey}:${frame.width}x${frame.height}`;
        if (autoKey.current === key) return;
        autoKey.current = key;
        sizingTool.selectDevicePreset(ANDROID_factor(frame.width, frame.height));
      }, [targetKey, frame?.width, frame?.height]);

      React.useLayoutEffect(() => {
        if (!visible || !rootRef.current) { setObserving(false); return; }
        let intersecting = true;
        const sync = () => setObserving(intersecting && document.visibilityState !== 'hidden');
        const observer = typeof IntersectionObserver === 'function' ? new IntersectionObserver(([entry]) => {
          intersecting = entry.isIntersecting;
          sync();
        }) : null;
        sync();
        observer?.observe(rootRef.current);
        document.addEventListener('visibilitychange', sync);
        return () => { observer?.disconnect(); document.removeEventListener('visibilitychange', sync); };
      }, [visible]);

      React.useLayoutEffect(() => {
        const controller = new AbortController();
        session.current = controller;
        stateRevision.current++;
        setStateError('');
        setBusy(false);
        management.current = null;
        return () => controller.abort();
      }, [backend, available]);

      async function request(action, args, signal) {
        const result = await backend.request(action, args, signal);
        if (result?.ok === false) throw new Error(ANDROID_ErrorText(result.error || result, 'Android 请求失败'));
        return result;
      }

      function adoptState(value) {
        if (!Array.isArray(value?.tabs) || !Array.isArray(value?.devices)) throw new Error('Android 后端未返回设备标签与设备列表');
        setSnapshot({ backend, value });
        setStateError(ANDROID_ErrorText(value.error, ''));
      }

      React.useEffect(() => {
        if (!available || !watching) return;
        const controller = new AbortController();
        let timer;
        async function update() {
          const revision = stateRevision.current;
          try {
            if (!management.current) {
              const value = await request('state', {}, controller.signal);
              if (!controller.signal.aborted && revision === stateRevision.current) adoptState(value);
            }
          } catch (error) {
            if (!controller.signal.aborted && revision === stateRevision.current) setStateError(ANDROID_ErrorText(error, '无法读取 Android 设备状态'));
          } finally {
            if (!controller.signal.aborted) timer = window.setTimeout(update, 3000);
          }
        }
        update();
        return () => { controller.abort(); window.clearTimeout(timer); };
      }, [backend, available, watching]);

      React.useLayoutEffect(() => {
        setPicking(false);
        setShowBounds(false);
        setSelected(null);
        setHovered(null);
        setOpenMenu('');
        setDialog(null);
        setDropResults([]);
      }, [backend, tabId, generation, targetKey]);

      React.useLayoutEffect(() => {
        setUploading(false);
        setTreeResult(null);
        setPicking(false);
        if (!targetKey || !watching) return;
        const controller = new AbortController();
        target.current = { args: { tabId, generation }, controller, input: Promise.resolve(), pending: 0, uploading: false };
        return () => { controller.abort(); target.current = null; };
      }, [backend, targetKey, watching]);

      React.useLayoutEffect(() => {
        inputGuard.current = { ready: inputReady, geometry };
      }, [inputReady, geometry]);

      React.useEffect(() => {
        if (!targetKey || !watching) return;
        const controller = new AbortController();
        let timer;
        let ownedUrl;
        let previousCapture;
        let retryVideo = 0;
        async function refresh() {
          // Only one frame in flight. Schedule the next request after the response.
          let delay = 0;
          try {
            const next = await backend.frame({ tabId, generation }, controller.signal);
            if (controller.signal.aborted || !next?.url || !Number.isSafeInteger(next.width) || !Number.isSafeInteger(next.height)
              || next.width < 1 || next.height < 1) {
              if (next?.url) URL.revokeObjectURL(next.url);
              if (!controller.signal.aborted) throw new Error('Android 后端未返回有效画面');
              return;
            }
            const arrival = performance.now();
            const fps = previousCapture === undefined ? null : 1000 / Math.max(1, arrival - previousCapture);
            previousCapture = arrival;
            if (ownedUrl && ownedUrl !== next.url) URL.revokeObjectURL(ownedUrl);
            ownedUrl = next.url;
            const stream = backend.video && device?.mode === 'emulator' && window.VideoDecoder && window.EncodedVideoChunk
              && window.AbortSignal?.any && arrival >= retryVideo;
            const preview = stream ? { ...next, video: { current: null } } : next;
            setFrameResult({ key: targetKey, backend, frame: preview, fps, error: '' });
            if (stream) {
              let started = false;
              try {
                await ANDROID_playVideo(backend, { tabId, generation }, preview, controller.signal, (rate, latencyMs) => {
                  started = true;
                  setFrameResult({ key: targetKey, backend, frame: { ...preview, latencyMs }, fps: rate, error: '' });
                });
              } catch { /* Reacquire geometry via PNG after rotation or a lost stream. */ }
              retryVideo = performance.now() + (started ? 0 : 60000);
              previousCapture = undefined;
            }
          } catch (error) {
            delay = 1300;
            previousCapture = undefined;
            if (!controller.signal.aborted) setFrameResult({ key: targetKey, backend, frame: null, error: ANDROID_ErrorText(error, '获取设备画面失败') });
          } finally {
            if (!controller.signal.aborted) timer = window.setTimeout(refresh, delay);
          }
        }
        refresh();
        return () => {
          controller.abort();
          window.clearTimeout(timer);
          if (ownedUrl) URL.revokeObjectURL(ownedUrl);
          setFrameResult((value) => value?.key === targetKey && value?.backend === backend ? null : value);
        };
      }, [backend, targetKey, watching]);

      React.useLayoutEffect(() => {
        onTarget?.(watching && geometry ? { tabId, generation, width: frame.width, height: frame.height, geometryVersion: frame.geometryVersion } : null);
      }, [onTarget, backend, tabId, generation, watching, geometry]);
      React.useLayoutEffect(() => () => onTarget?.(null), [onTarget]);

      React.useEffect(() => {
        if (!targetKey || !watching) return;
        const controller = new AbortController();
        let timer;
        async function refresh() {
          try {
            const value = await request('status', { tabId, generation }, controller.signal);
            if (!controller.signal.aborted) setDeviceStatus({ key: targetKey, backend, value });
          } catch (error) {
            if (!controller.signal.aborted) setDeviceStatus({ key: targetKey, backend, error: ANDROID_ErrorText(error, '无法读取前台应用状态') });
          } finally {
            if (!controller.signal.aborted) timer = window.setTimeout(refresh, 2400);
          }
        }
        refresh();
        return () => { controller.abort(); window.clearTimeout(timer); };
      }, [backend, targetKey, watching, statusRevision]);

      const needsTree = treeOpen || picking || showBounds;
      React.useEffect(() => {
        if (!targetKey || !watching || !needsTree || !geometry) return;
        const controller = new AbortController();
        const context = { key: targetKey, backend, geometry, revision: treeRevision, activity };
        async function updateTree() {
          try {
            const value = await request('tree', { tabId, generation }, controller.signal);
            if (controller.signal.aborted) return;
            if (!Array.isArray(value?.nodes)) throw new Error('Android 后端未返回有效的控件树');
            setTreeResult({ ...context, value });
          } catch (error) {
            if (!controller.signal.aborted) setTreeResult({ ...context, error: ANDROID_ErrorText(error, '采集原生控件树失败') });
          }
        }
        const timer = window.setTimeout(updateTree, 120);
        return () => { controller.abort(); window.clearTimeout(timer); };
      }, [backend, targetKey, watching, geometry, needsTree, treeRevision, activity]);

      React.useEffect(() => {
        if (openMenu !== 'route' || !targetKey || !watching) return;
        const controller = new AbortController();
        const context = { key: targetKey, backend, activity };
        setRouteResult(null);
        async function updateRoutes() {
          try {
            const value = await request('routes', { tabId, generation }, controller.signal);
            if (!Array.isArray(value?.routes)) throw new Error('Android 后端未返回有效的路由列表');
            if (!controller.signal.aborted) setRouteResult({ ...context, value: value.routes, current: value.current, package: value.package });
          } catch (error) {
            if (!controller.signal.aborted) setRouteResult({ ...context, error: ANDROID_ErrorText(error, '读取应用路由失败') });
          }
        }
        updateRoutes();
        return () => controller.abort();
      }, [backend, targetKey, watching, openMenu, activity]);

      React.useEffect(() => {
        if (!notice) return;
        const timer = window.setTimeout(() => setNotice(null), 3000);
        return () => window.clearTimeout(timer);
      }, [notice]);

      React.useEffect(() => {
        const toast = toastRef.current;
        const root = rootRef.current;
        if (!toast || !root) return;
        if (!notice) {
          if (typeof toast.hidePopover === 'function' && toast.matches(':popover-open')) toast.hidePopover();
          return;
        }
        const dialogElement = root.querySelector('.utb-android-dialog[open]');
        const dialogRect = dialogElement ? dialogElement.getBoundingClientRect() : null;
        const rootRect = root.getBoundingClientRect();
        const centerX = dialogRect ? dialogRect.left + dialogRect.width / 2 : rootRect.left + rootRect.width / 2;
        const top = dialogRect ? Math.max(8, dialogRect.top - 42) : rootRect.top + 12;
        toast.style.left = `${Math.round(centerX)}px`;
        toast.style.top = `${Math.round(top)}px`;
        if (typeof toast.showPopover === 'function') {
          if (toast.matches(':popover-open')) toast.hidePopover();
          toast.showPopover();
        }
      }, [notice, dialog]);

      React.useEffect(() => {
        if (!openMenu) return undefined;
        const closeOutside = (event) => {
          if (!event.composedPath().includes(toolbarRef.current)) setOpenMenu('');
        };
        document.addEventListener('pointerdown', closeOutside, true);
        return () => document.removeEventListener('pointerdown', closeOutside, true);
      }, [openMenu]);

      React.useEffect(() => {
        const onEscape = (event) => {
          if (event.key !== 'Escape' || dialog) return;
          if (openMenu) {
            event.preventDefault();
            event.stopPropagation();
            setOpenMenu('');
            return;
          }
          if (picking) {
            event.preventDefault();
            event.stopPropagation();
            togglePicking();
          }
        };
        document.addEventListener('keydown', onEscape);
        return () => document.removeEventListener('keydown', onEscape);
      }, [openMenu, dialog, picking]);

      React.useLayoutEffect(() => {
        if (dialog || !opener.current) return;
        const trigger = opener.current.isConnected ? opener.current : deviceButton.current;
        opener.current = null;
        trigger?.focus({ preventScroll: true });
      }, [dialog]);

      function notify(text) { setNotice({ text }); }

      async function manage(action, callback) {
        const scope = session.current;
        if (!available || !scope || scope.signal.aborted || !watching || management.current) return null;
        management.current = scope;
        stateRevision.current++;
        setBusy(true);
        try {
          return await callback(scope.signal);
        } catch (error) {
          if (!scope.signal.aborted) notify(`${action}失败：${ANDROID_ErrorText(error, 'Android 请求失败')}`);
          return null;
        } finally {
          if (management.current === scope && !scope.signal.aborted) {
            management.current = null;
            setBusy(false);
          }
        }
      }

      function tabAction(action, args = {}) {
        return manage('更新设备标签', async (signal) => {
          const result = await request(action, args, signal);
          if (!signal.aborted) adoptState(result);
        });
      }

      function deviceArgs(args) {
        return { ...args, tabId, generation };
      }

      function openDeviceManager(initialTab, event) {
        opener.current = event.currentTarget;
        setDeviceManagerEditing(null);
        setDeviceManagerTab(initialTab === 'add' ? 'add' : 'list');
        setDialog('device');
      }

      function editDevice(entry, event) {
        opener.current = event?.currentTarget || opener.current;
        setDeviceManagerEditing(entry);
        setDeviceManagerTab('add');
        setDialog('device');
      }

      function connectDevice(entry, takeoverToken) {
        if (entry.auth === 'unauthorized') notify('请在手机上确认 USB 调试授权');
        return manage('连接设备', async (signal) => {
          const result = await request('device.connect', deviceArgs({ id: entry.id, takeoverToken }), signal);
          if (signal.aborted) return;
          if (result.takeoverToken) {
            setDialog({ takeoverToken: result.takeoverToken, entry, tabId, generation });
            return;
          }
          adoptState(result);
          setDialog(null);
          notify(`已连接 ${entry.name}`);
        });
      }

      function disconnectDevice(entry) {
        const bound = tabs.filter((tab) => tab.deviceId === entry.id);
        if (!bound.length) return Promise.resolve(null);
        return manage('断开连接', async (signal) => {
          for (const tab of bound) {
            await request('tab.close', { tabId: tab.id }, signal);
            if (signal.aborted) return null;
          }
          const value = await request('state', {}, signal);
          if (signal.aborted) return null;
          adoptState(value);
          notify(`已断开 ${entry.name}`);
          return true;
        });
      }

      function testDevice(args) {
        return manage('测试连接', async (signal) => {
          const result = await request('device.test', deviceArgs(args), signal);
          if (signal.aborted) return;
          const label = result.device?.name || args.profile?.name || '设备';
          const latency = Number.isFinite(result.latencyMs) ? `，耗时 ${result.latencyMs} ms` : '';
          notify(`${label} 连接测试成功${latency}`);
        });
      }

      function mergeDevices(entries) {
        setSnapshot((previous) => {
          if (previous?.backend !== backend) return previous;
          const merged = new Map(previous.value.devices.map((entry) => [entry.id, entry]));
          for (const entry of entries) merged.set(entry.id, entry);
          return { backend, value: { ...previous.value, devices: Array.from(merged.values()) } };
        });
      }

      function scanDevices(args) {
        return manage('扫描设备', async (signal) => {
          const result = await request('device.scan', deviceArgs(args), signal);
          if (signal.aborted) return null;
          mergeDevices(result.devices);
          return result.devices;
        });
      }

      function addDevice(profile, connectNow, editingId) {
        return manage('保存设备', async (signal) => {
          const saved = await request('device.save', deviceArgs(editingId ? { id: editingId, profile } : { profile }), signal);
          if (signal.aborted) return null;
          if (!saved.device) throw new Error('Android 后端未返回已保存的设备');
          mergeDevices([saved.device]);
          const actionLabel = editingId ? '已更新' : '已保存';
          if (!connectNow) { notify(`${actionLabel} ${saved.device.name}`); return true; }
          try {
            // The pairing code belongs only to this request and is never persisted in the view snapshot.
            const result = await request('device.connect', deviceArgs(editingId ? { id: editingId } : { profile }), signal);
            if (signal.aborted) return null;
            if (result.takeoverToken) {
              setDialog({ takeoverToken: result.takeoverToken, entry: saved.device, tabId, generation });
              return null;
            }
            adoptState(result);
            setDialog(null);
            notify(`${actionLabel}并连接 ${saved.device.name}`);
            return true;
          } catch (error) {
            if (!signal.aborted) notify(`${actionLabel} ${saved.device.name}，连接失败：${ANDROID_ErrorText(error, 'Android 请求失败')}`);
            return null;
          }
        });
      }

      function saveDevice(id) {
        return manage('保存设备', async (signal) => {
          const saved = await request('device.save', deviceArgs({ id }), signal);
          if (signal.aborted) return null;
          if (!saved.device) throw new Error('Android 后端未返回已保存的设备');
          mergeDevices([saved.device]);
          notify(`已保存 ${saved.device.name}`);
          return true;
        });
      }

      function updateDeviceChannel(id, channel) {
        return manage('更新控制通道', async (signal) => {
          const result = await request('device.channel', deviceArgs({ id, channel }), signal);
          if (signal.aborted) return;
          if (result.device) mergeDevices([result.device]);
          else {
            const value = await request('state', {}, signal);
            if (!signal.aborted) adoptState(value);
          }
          if (!signal.aborted) notify('已更新控制通道');
        });
      }

      function deleteDevice(id) {
        return manage('删除设备档案', async (signal) => {
          await request('device.remove', deviceArgs({ id }), signal);
          if (signal.aborted) return;
          setSnapshot((previous) => previous?.backend === backend
            ? { backend, value: { ...previous.value, devices: previous.value.devices.filter((entry) => entry.id !== id) } } : previous);
          const value = await request('state', {}, signal);
          if (!signal.aborted) { adoptState(value); notify('已删除设备档案'); }
        });
      }

      async function operate(action, args, label, success, expected = target.current) {
        if (!expected || expected.controller.signal.aborted) return false;
        try {
          const result = await request(action, { ...args, ...expected.args }, expected.controller.signal);
          if (expected.controller.signal.aborted) return false;
          if (action === 'navigate') {
            const page = result.component?.split('.').at(-1) || '未知页面';
            if (args.kind === 'activity' && result.component !== args.value) notify(`应用未停留在所选页面，当前为 ${page}`);
            else if (args.kind === 'deeplink') notify(`已发送深链，当前为 ${page}`);
            else notify(`已切换到 ${page}`);
          }
          if (action === 'theme' || action === 'proxy') {
            const field = action === 'theme' ? 'darkTheme' : 'proxyOn';
            if (typeof result?.[field] === 'boolean') {
              setDeviceStatus((value) => value?.key === targetKey && value.backend === backend && value.value
                ? { ...value, value: { ...value.value, [field]: result[field] } } : value);
            }
          }
          if (success) notify(success);
          const navigationKey = args.kind === 'key' && ['KEYCODE_BACK', 'KEYCODE_HOME', 'KEYCODE_APP_SWITCH', 'KEYCODE_POWER'].includes(args.key);
          if (action !== 'input' || navigationKey) setStatusRevision((value) => value + 1);
          if (action !== 'input' || navigationKey || args.kind === 'tap' || args.kind === 'swipe') {
            setTreeRevision((value) => value + 1);
          }
          return true;
        } catch (error) {
          if (!expected.controller.signal.aborted) notify(`${label}失败：${ANDROID_ErrorText(error, 'Android 请求失败')}`);
          return false;
        }
      }

      function sendInput(args) {
        const current = target.current;
        if (!inputReady || !current) return;
        if (current.pending >= 12) { notify('输入操作过多，请稍后继续'); return; }
        current.pending++;
        const coordinates = args.kind === 'tap' || args.kind === 'swipe';
        current.input = current.input.then(() => {
          const guard = inputGuard.current;
          if (!guard?.ready || current !== target.current) return;
          if (coordinates && guard.geometry !== geometry) { notify('画面已变化，请在新画面上重新操作'); return; }
          const feedback = { KEYCODE_VOLUME_UP: '已发送音量加', KEYCODE_VOLUME_DOWN: '已发送音量减', KEYCODE_POWER: '已发送电源键' };
          return operate('input', args, '发送输入', feedback[args.key], current);
        })
          .finally(() => { current.pending--; });
      }

      function appAction(operation, label, appPackage = foregroundPackage) {
        if (!inputReady || !appPackage) return;
        operate('app', { operation, package: appPackage }, label, `已执行${label} · ${appPackage}`);
      }

      function pick(id) {
        if (!nodes.some((node) => node.id === id)) return;
        openTree();
        setSelected(id);
      }

      function togglePicking() {
        setHovered(null);
        if (!picking) { setSelected(null); setTreeRevision((value) => value + 1); }
        setPicking(!picking);
      }

      function openTree(trigger) {
        const button = trigger || treeButton.current;
        const rect = button?.getBoundingClientRect();
        if (!needsTree) setTreeRevision((value) => value + 1);
        setTreeAnchor(rect ? { x: rect.left, y: rect.bottom + 4 } : null);
        setTreeOpen(true);
      }

      function closeTree(restoreFocus) {
        setTreeOpen(false);
        setTreeAnchor(null);
        setHovered(null);
        if (restoreFocus) (connected ? treeButton.current : deviceButton.current)?.focus({ preventScroll: true });
      }

      function refreshTree() {
        setFilterRevision((value) => value + 1);
        setTreeRevision((value) => value + 1);
        setSelected(null);
        setHovered(null);
      }

      function locatorFor(node) {
        return node.locator || (node.resourceId ? `resource-id=${JSON.stringify(node.resourceId)}`
          : `class=${JSON.stringify(node.type)}${node.text ? `; text=${JSON.stringify(node.text)}` : ''}`);
      }

      async function copyLocator(node) {
        const locator = locatorFor(node);
        try {
          await navigator.clipboard.writeText(locator);
          notify(`已复制定位符：${locator}`);
        } catch (error) {
          notify(`剪贴板不可用。定位符：${locator}`);
        }
      }

      async function referenceNode(node) {
        const current = target.current;
        if (!current || !backend.reference) return;
        try {
          await backend.reference({ ...current.args, nodeId: node.id, locator: locatorFor(node),
            type: node.type, resourceId: node.resourceId, text: node.text, bounds: node.bounds });
          if (!current.controller.signal.aborted) notify('已引用节点到对话');
        } catch (error) {
          if (!current.controller.signal.aborted) notify(`引用失败：${ANDROID_ErrorText(error, '无法引用控件')}`);
        }
      }

      async function handleDroppedFiles(files, apkOnly) {
        const current = target.current;
        if (!current || !inputReady || current.uploading || !files.length) return;
        current.uploading = true;
        setUploading(true);
        setDropResults([]);
        const results = [];
        const signal = current.controller.signal;
        try {
          for (const file of files) {
            if (signal.aborted) return;
            try {
              if (apkOnly && !/\.apk$/i.test(file.name)) throw new Error('请选择 APK 文件');
              const result = await backend.upload({ ...current.args, file }, signal);
              if (signal.aborted) return;
              const kind = result.kind || (result.operation === 'install' ? 'apk' : result.operation === 'push' ? 'file' : null);
              if (kind !== 'apk' && kind !== 'file') throw new Error('Android 后端未返回有效文件处理结果');
              results.push({ name: result.name, kind, action: kind === 'apk' ? '已安装' : `已推送${result.destination ? `到 ${result.destination}` : ''}` });
            } catch (error) {
              if (signal.aborted) return;
              results.push({ name: file.name, kind: 'error', action: ANDROID_ErrorText(error, '文件处理失败') });
            }
            setDropResults([...results]);
          }
          const failed = results.filter((result) => result.kind === 'error').length;
          notify(failed ? `文件处理完成，${failed} 项失败` : `已处理 ${results.length} 个文件`);
          setTreeRevision((value) => value + 1);
        } finally {
          current.uploading = false;
          if (!signal.aborted) setUploading(false);
        }
      }

      const icon = (name) => h(ANDROID_Icon, { name });
      const separator = () => h('span', { className: 'utb-sep', 'aria-hidden': true });
      const deviceTool = (name, label, content, onClick, props) => h(ANDROID_Tool, { name, label, disabled: !online, onClick,
        title: online ? label : `${label}（设备未就绪）`, ...props }, content);
      const closeDialog = () => setDialog(null);
      const menuItem = (label, onClick, extra) => h('button', {
        type: 'button', className: 'utb-android-menu-item', role: 'menuitem', ...extra,
        onClick: (event) => { event.stopPropagation(); setOpenMenu(''); onClick(event); },
      }, label);
      const menuAction = (text, command) => h(React.Fragment, null, h('span', null, text), h('code', null, command));
      const stateDot = (value, attribute) => {
        const state = value === true ? 'on' : value === false ? 'off' : 'unknown';
        return h('span', { className: 'utb-android-state-dot', 'data-state': state, [attribute]: state,
          title: state === 'unknown' ? '状态未知' : state === 'on' ? '已开启' : '已关闭', 'aria-hidden': true });
      };
      function openDrop(kind, event) {
        opener.current = event.currentTarget;
        setDropResults([]);
        setDialog(kind);
      }
      const appMenu = h('div', { className: 'utb-android-menu-wrap utb-android-addr-actions' },
        h(ANDROID_Tool, {
          name: 'app-ops', label: '应用运维操作（当前标签页；重启/强停/清数据/装包/卸载）',
          disabled: !inputReady, 'aria-haspopup': 'menu', 'aria-expanded': openMenu === 'app',
          'aria-pressed': openMenu === 'app', 'data-utb-android-app-ops': 'true',
          onClick: () => setOpenMenu(openMenu === 'app' ? '' : 'app'),
        }, icon('gear')),
        openMenu === 'app' && h('div', { className: 'utb-android-menu', role: 'menu', 'aria-label': '当前前台应用运维', 'data-utb-android-app-menu': 'true' },
          h('div', { className: 'utb-android-menu-label' }, '当前前台应用运维'),
          menuItem(menuAction('重启当前 App', 'am start'), () => appAction('restart', '重启应用'), { disabled: !inputReady || !foregroundPackage }),
          menuItem(menuAction('强行停止', 'force-stop'), () => appAction('stop', '强行停止'), { disabled: !inputReady || !foregroundPackage }),
          menuItem(menuAction('清除应用数据', 'pm clear'), () => setDialog({ operation: 'clear', package: foregroundPackage }),
            { disabled: !inputReady || !foregroundPackage }),
          h('div', { className: 'utb-android-menu-sep' }),
          menuItem('安装本地 APK...', (event) => openDrop('apk', event), { disabled: !inputReady, 'aria-haspopup': 'dialog' }),
          menuItem('卸载当前应用', () => setDialog({ operation: 'uninstall', package: foregroundPackage }),
            { disabled: !inputReady || !foregroundPackage, 'data-tone': 'danger' })));
      function routeItems(kind) {
        return routes?.value?.filter((route) => route.kind === kind).map((route) => menuItem(kind === 'deeplink'
          ? h('span', null, route.value) : menuAction(route.label || route.value, route.value),
          () => operate('navigate', { kind, value: route.value, ...(routes.package ? { package: routes.package } : {}) }, '打开路由'), {
            key: route.value, title: route.value, disabled: !inputReady || (kind === 'activity' && route.value === (routes.current || activity)),
            ...(kind === 'activity' ? { 'data-utb-android-route': route.value, 'aria-pressed': route.value === (routes.current || activity) }
              : { 'data-utb-android-route-deeplink': route.value }),
          }));
      }
      const routeMenu = h('div', { className: 'utb-android-menu-wrap utb-android-route-actions' },
        h('button', {
          type: 'button', className: 'utb-btn utb-android-route-picker', disabled: !online,
          'aria-label': '选择应用页面或路由', 'aria-haspopup': 'menu', 'aria-expanded': openMenu === 'route',
          'aria-pressed': openMenu === 'route', title: '选择应用页面或路由', 'data-utb-android-route-picker': 'true',
          onClick: () => setOpenMenu(openMenu === 'route' ? '' : 'route'),
        }, h(IconChevron, null)),
        openMenu === 'route' && h('div', {
          className: 'utb-android-menu utb-android-route-menu', role: 'menu', 'aria-label': '应用页面和路由',
          'data-utb-android-route-menu': 'true',
        },
          h('div', { className: 'utb-android-menu-label' }, '应用页面 / 路由'),
          !routes || routes.error || !routes.value?.length
            ? h('div', { className: 'utb-android-menu-note', role: 'status' }, !routes ? '正在读取路由…' : routes.error || '未发现可用应用路由')
            : h(React.Fragment, null, routeItems('activity'), h('div', { className: 'utb-android-menu-sep' }),
              h('div', { className: 'utb-android-menu-label' }, 'DeepLink'), routeItems('deeplink'))));
      const moreMenu = h('div', { className: 'utb-android-menu-wrap' },
        h(ANDROID_Tool, {
          name: 'more', label: '更多控制（画面显示 / 全局代理 / 拖拽传文件 / 设备环境）',
          'aria-haspopup': 'menu', 'aria-expanded': openMenu === 'more', 'aria-pressed': openMenu === 'more',
          'data-utb-android-more': 'true', onClick: () => setOpenMenu(openMenu === 'more' ? '' : 'more'),
        }, h(IconMore, null)),
        openMenu === 'more' && h('div', {
          className: 'utb-android-menu utb-android-menu-wide', role: 'menu', 'aria-label': 'Android 更多控制',
          'data-utb-android-more-menu': 'true',
        },
          h('div', { className: 'utb-android-menu-label' }, '画面显示'),
          menuItem(h(React.Fragment, null, h('span', null, '叠加控件边界框'), stateDot(showBounds, 'data-utb-android-bounds-state')),
            () => { if (!needsTree) setTreeRevision((value) => value + 1); setShowBounds((value) => !value); },
            { disabled: !online, 'data-utb-android-bounds-toggle': 'true', 'aria-pressed': showBounds }),
          h('div', { className: 'utb-android-menu-sep' }),
          h('div', { className: 'utb-android-menu-label' }, 'P0-B 网络与文件'),
          menuItem(h(React.Fragment, null, h('span', null, 'ADB 全局代理'), stateDot(proxyOn, 'data-utb-android-proxy-state')),
            () => operate('proxy', { enabled: !proxyOn }, '配置全局代理'),
            { disabled: !inputReady || typeof proxyOn !== 'boolean', 'data-utb-android-proxy-toggle': 'true', 'aria-pressed': proxyOn ?? undefined }),
          menuItem('拖入 APK / 文件到手机...', (event) => openDrop('drop', event),
            { disabled: !inputReady, 'data-utb-android-drop-open': 'true', 'aria-haspopup': 'dialog' }),
          h('div', { className: 'utb-android-menu-sep' }),
          h('div', { className: 'utb-android-menu-label' }, '设备环境与边界场景'),
          menuItem('切换手机深色 / 浅色外观', () => operate('theme', { enabled: !darkTheme }, '切换手机外观'),
            { disabled: !inputReady || typeof darkTheme !== 'boolean', 'data-utb-android-dark-toggle': 'true', 'aria-pressed': darkTheme ?? undefined }),
          menuItem('打开权限弹窗测试场景', () => operate('fixture', { scenario: 'permission' }, '打开权限测试场景'),
            { disabled: !inputReady, 'data-utb-android-permission-toggle': 'true' }),
          menuItem(secure ? '退出 FLAG_SECURE 测试场景' : '打开 FLAG_SECURE 测试场景',
            () => operate('fixture', { scenario: secure ? 'exit' : 'secure' }, '切换安全黑屏测试场景'),
            { disabled: !inputReady, 'data-utb-android-secure-toggle': 'true', 'aria-pressed': secure ?? undefined }),
          menuItem(selfDrawn ? '退出自绘 SurfaceView 测试场景' : '打开自绘 SurfaceView 测试场景',
            () => operate('fixture', { scenario: selfDrawn ? 'exit' : 'surface' }, '切换自绘测试场景'),
            { disabled: !inputReady, 'data-utb-android-selfdrawn-toggle': 'true', 'aria-pressed': selfDrawn ?? undefined }),
          h('div', { className: 'utb-android-menu-sep' }),
          menuItem('查看开发规约 & Agent 白盒工具说明', (event) => {
            opener.current = event.currentTarget;
            setDialog('spec');
          }, { 'data-utb-android-spec-open': 'true' })));
      const treeWindow = treeOpen && h(ANDROID_Tree, {
        key: targetKey, id: treeId, anchor: treeAnchor, stage, active: true,
        connected: online, selfDrawn: tree?.value?.selfDrawn ?? selfDrawn, nodes, hovered, selected, filterRevision,
        loading: online && !tree && !frameError,
        treeError: tree?.error || frameError || (treeChangedDuringSample ? '采集期间前台页面发生变化，请刷新控件树'
          : treeSample?.availability === 'unavailable' ? '设备未提供可用的原生控件树' : ''),
        treeNote: nodes.length && !matchingTree ? '控件树与当前画面坐标不一致，刷新控件树后可拾取'
          : nodes.length && treeSample?.availability === 'partial' ? '设备仅提供了部分原生控件节点' : '',
        onHover: setHovered, onSelect: setSelected, onRefresh: refreshTree,
        onCopyLocator: copyLocator, onReference: backend?.reference ? referenceNode : null, onClose: () => closeTree(true),
      });
      const stageClass = `utb-stage utb-android-stage${connected ? '' : ' utb-android-stage-plain'}`;
      const disconnectedMessage = !available ? 'Android 后端不可用' : dependencyError || stateError || (!state ? '正在读取 Android 设备…' : '');
      const appConfirmation = typeof dialog === 'object' ? dialog?.operation : null;
      const apkOnly = dialog === 'apk';

      return h('div', {
        ref: rootRef,
         className: 'utb-android', 'data-utb-android-root': 'true', 'data-utb-android-demo': 'false',
         'data-utb-android-connected': String(online), 'data-utb-android-active-device': activeTab?.deviceId || '',
         'data-utb-android-active-tab': tabId || '', 'data-utb-android-tabs-count': String(tabs.length),
      }, h('style', null, ANDROID_CSS),
        h('div', { ref: toolbarRef, className: 'utb-bar utb-android-toolbar', 'data-utb-android-toolbar': 'true', role: 'group', 'aria-label': 'Android 调试工具栏' },
          h('div', { className: 'utb-android-tools' },
             deviceTool('back', '返回上一页（KEYCODE_BACK）', h(IconArrow, { dir: 'back' }),
               () => sendInput({ kind: 'key', key: 'KEYCODE_BACK' }), { disabled: !inputReady }),
             deviceTool('restart', '重启当前前台应用', h(IconReload),
               () => appAction('restart', '重启应用'), { disabled: !inputReady || !foregroundPackage })),
          h('div', { className: 'utb-android-address' },
            h('div', { className: 'utb-addr-wrap utb-android-addr-wrap' },
              h('input', { type: 'text', className: 'utb-addr', disabled: !connected, readOnly: true,
                 'aria-label': '当前应用 Activity / DeepLink', title: activity || (connected ? '前台 Activity 未知' : '未连接设备'),
                 'data-utb-android-activity': 'true', value: activity || '',
                 placeholder: connected ? '前台 Activity 未知' : '未连接设备',
              }), appMenu, routeMenu)),
          h('div', { className: 'utb-android-tools' },
            h(ANDROID_Tool, { name: 'device-manager', label: `设备管理（${savedDevices.length} 台设备）`, buttonRef: deviceButton,
               'aria-haspopup': 'dialog', disabled: !ready, onClick: (event) => openDeviceManager('list', event) },
            icon('device')),
            ),
          h('div', { className: 'utb-android-tools utb-android-tools-right' },
            deviceTool('toggle-tree', treeOpen ? '收起 UI 控件树' : '展开 UI 控件树', icon('tree'),
              (event) => treeOpen ? closeTree(false) : openTree(event.currentTarget), { buttonRef: treeButton, 'aria-pressed': treeOpen, 'aria-expanded': treeOpen, 'aria-controls': treeOpen ? treeId : undefined }),
            h(ANDROID_Tool, {
              name: 'annotate', label: '标注', title: annotationTool.syncError || '标注',
              disabled: !annotationTool.on && (!frame || !annotationTool.ready || sizingTool.on || picking),
              'aria-pressed': annotationTool.on,
              'data-utb-annot-entry': annotationTool.on ? 'on' : annotationTool.ready ? 'ready' : 'unsupported',
              'data-utb-android-annot-entry': 'true', onClick: annotationTool.toggle,
            }, h(IconAnnot, null)),
            h(ANDROID_Tool, {
              name: 'size', label: '尺寸调整', title: '尺寸调整',
              disabled: annotationTool.on || picking,
              'aria-pressed': sizingTool.on, 'data-utb-android-size-entry': 'true', onClick: sizingTool.toggle,
            }, h(IconSize, null)),
            deviceTool('pick', '拾取元素', h(IconInspect), togglePicking, { 'aria-pressed': picking,
               disabled: !frame || Boolean(frameError) || secure === true || annotationTool.on || sizingTool.on,
               title: online ? '拾取元素（开启时点按画面选择节点，Esc 退出）' : '拾取元素（设备未就绪）' }),
            separator(),
            moreMenu)),
         h(ANDROID_TabBar, { tabs, devices: savedDevices, activeTabId: tabId, ready: available && Boolean(state), busy,
           onSelect: (id) => { if (id !== tabId) tabAction('tab.select', { tabId: id }); },
           onClose: (id) => tabAction('tab.close', { tabId: id }), onAdd: () => tabAction('tab.add'),
           onLock: (id) => tabAction('tab.lock', { tabId: id, locked: !tabs.find((tab) => tab.id === id)?.locked }),
         }),
        annotationTool.syncError && h('div', { className: 'utb-android-banner', role: 'status', 'data-utb-android-annot-notice': 'true' },
          h('span', null, `标注同步提醒 · ${annotationTool.syncError}`),
          h(ANDROID_Action, { 'data-utb-android-annot-retry': 'true', onClick: annotationTool.retry },
            annotationTool.cancelOnRetry ? '放弃编辑并重读' : '立即重试')),
        annotationTool.bar(),
        sizingTool.bar(),
        h('div', { className: 'utb-android-work' },
          h('div', { ref: stage, className: stageClass, 'data-utb-android-stage': 'true' },
            connected ? h(React.Fragment, null,
                h(ANDROID_Phone, { key: targetKey, activity, screen, area, preset, fit: sizingTool.fit, scale: canvasScale, frame, frameError, nodes, showBounds, selected, hovered,
                 matchingTree, picking, onHover: setHovered, onPick: pick,
                  onInput: sendInput, inputReady, pointerEnabled: !annotationTool.on && secure !== true,
                 darkTheme, permission, secure, selfDrawn,
                 onImageError: (failed) => setFrameResult((value) => value?.frame === failed ? { ...value, frame: null, error: '无法显示设备画面' } : value),
               }))
               : h(ANDROID_QuickConnect, { devices: savedDevices, tabs, ready, busy, message: disconnectedMessage,
                 onConnect: connectDevice, onDisconnect: disconnectDevice, onSave: saveDevice, onEdit: editDevice, onDelete: deleteDevice,
                 onTest: (entry) => testDevice({ id: entry.id }), onOpenManager: openDeviceManager }),
            annotationTool.layer(),
             connected && secure === true && h('div', { className: 'utb-android-banner', role: 'status', 'data-utb-android-secure-banner': 'true' },
               h('span', null, '检测到 FLAG_SECURE 保护窗口，设备画面不可见'),
               h(ANDROID_Action, {
                 label: '返回桌面', 'data-utb-android-secure-home': 'true', disabled: !inputReady,
                 onClick: () => sendInput({ kind: 'key', key: 'KEYCODE_HOME' }),
              }, '返回桌面')),
          ),
        ),
         treeWindow && (reactDom?.createPortal ? reactDom.createPortal(treeWindow, document.body, `android-tree:${tabId}`) : treeWindow),
        h('footer', { className: 'utb-status', 'data-utb-android-status': 'true' },
          h('span', {
            className: 'utb-mode utb-android-lease-toggle',
            'data-mode': connected ? (lease === 'human' ? 'human' : lease === 'agent' ? 'agent' : undefined) : undefined,
             'data-utb-android-lease-label': connected ? lease || '' : '',
            'data-lease': connected ? lease : undefined, 'data-utb-android-lease-readonly': 'true',
             title: connected ? '当前控制权租约（只读）' : '未连接设备',
           }, h('span', { className: 'utb-dot', 'aria-hidden': true }), connected ? `租约：${ANDROID_LEASE_LABELS[lease] || '未知'}` : '未连接'),
          separator(),
           frame && h('span', { className: 'utb-perf', 'data-utb-android-metrics': 'true', title: '设备分辨率、采集延迟与面板实测刷新率' },
             [`${frame.width} × ${frame.height}`, Number.isFinite(frame.latencyMs) ? `${frame.latencyMs} ms` : null,
               Number.isFinite(frameState.fps) ? `${frameState.fps.toFixed(1)} FPS` : null].filter(Boolean).join(' · ')),
           connected && proxyOn === true && h('span', { className: 'utb-android-tag', 'data-tone': 'warn', 'data-utb-android-proxy-badge': 'true' }, '全局代理已开启'),
          h('span', { className: 'utb-gap' }),
           h('span', { className: 'utb-activity', role: 'status', 'data-utb-android-status-info': 'true' }, disconnectedMessage || frameError
             || currentStatus?.error || (annotationTool.on ? '标注模式' : picking ? (tree?.error
               || (matchingTree ? '拾取模式 · Esc 退出' : '等待与当前画面匹配的控件树 · Esc 退出'))
               : online ? [foregroundPackage, currentStatus?.value?.pid ? `PID ${currentStatus.value.pid}` : null].filter(Boolean).join(' · ') : '未连接设备'))),
        h('div', {
          ref: toastRef, popover: 'manual', role: 'status', 'aria-live': 'polite', 'aria-atomic': true,
          'data-utb-android-toast': 'true', className: 'utb-android-toast',
        }, notice?.text || ''),
        dialog === 'device' && h(ANDROID_Dialog, { key: `device:${deviceManagerTab}`, kind: 'device', title: 'Android 设备管理', onClose: closeDialog },
          h(ANDROID_DeviceManager, {
            devices: savedDevices, tabs, initialTab: deviceManagerTab, initialEditing: deviceManagerEditing,
            onConnect: (entry) => connectDevice(entry), onDisconnect: disconnectDevice, onSave: saveDevice, onEdit: editDevice, onDelete: deleteDevice, onUpdateChannel: updateDeviceChannel,
             onAdd: addDevice, onTest: testDevice, onScan: scanDevices, onNotice: notify, busy,
          })),
         (dialog === 'drop' || apkOnly) && h(ANDROID_Dialog, { key: dialog, kind: 'drop', title: apkOnly ? '安装本地 APK' : '拖入 APK 或文件到手机', onClose: closeDialog },
          h('div', { className: 'utb-android-drop-dialog' },
             h(ANDROID_FileDrop, { onFiles: (files) => handleDroppedFiles(files, apkOnly), busy: uploading || !inputReady, apkOnly }),
            dropResults.length > 0 && h('div', { className: 'utb-android-drop-results', 'data-utb-android-drop-results': 'true' },
              h('div', { className: 'utb-android-drop-results-head' }, '最近一次处理'),
              dropResults.map((result, index) => h('div', {
                key: `${result.kind}:${result.name}:${index}`, className: 'utb-android-drop-result',
                'data-utb-android-drop-result': result.kind,
              }, h('code', { className: 'utb-android-drop-result-name' }, result.name),
               h('span', { className: 'utb-android-drop-result-action', 'data-error': String(result.kind === 'error') }, result.action)))))),
         dialog?.takeoverToken && h(ANDROID_Dialog, { key: 'takeover', kind: 'app-confirm', title: '设备正在其他会话中使用', onClose: closeDialog },
           h('p', null, `接管「${dialog.entry.name}」会断开原会话的设备连接、中止预览并释放控制权。是否连接到当前标签？`),
           h('div', { className: 'utb-android-add-footer-right' },
             h(ANDROID_Action, { label: '取消', 'data-utb-android-dialog-initial': 'true', onClick: closeDialog }),
             h(ANDROID_Action, { label: '断开并接管', 'data-tone': 'danger', disabled: busy || dialog.tabId !== tabId || dialog.generation !== generation,
               onClick: () => { closeDialog(); connectDevice(dialog.entry, dialog.takeoverToken); } }))),
         appConfirmation && h(ANDROID_Dialog, { key: appConfirmation, kind: 'app-confirm',
           title: appConfirmation === 'clear' ? '清除应用数据' : '卸载应用', onClose: closeDialog },
           h('p', null, appConfirmation === 'clear' ? `清除 ${dialog.package} 的所有应用数据？` : `从当前设备卸载 ${dialog.package}？`),
           h('div', { className: 'utb-android-add-footer-right' },
             h(ANDROID_Action, { label: '取消', 'data-utb-android-dialog-initial': 'true', onClick: closeDialog }),
             h(ANDROID_Action, { label: appConfirmation === 'clear' ? '确认清除' : '确认卸载', 'data-tone': 'danger',
               disabled: !inputReady || foregroundPackage !== dialog.package, onClick: () => {
                 appAction(appConfirmation, appConfirmation === 'clear' ? '清除应用数据' : '卸载应用', dialog.package);
                 closeDialog();
               } }))),
        dialog === 'spec' && h(ANDROID_Dialog, { key: 'spec', kind: 'spec', title: '开发规约 & Agent 白盒工具说明', onClose: closeDialog }, h(ANDROID_Spec)));
    }
