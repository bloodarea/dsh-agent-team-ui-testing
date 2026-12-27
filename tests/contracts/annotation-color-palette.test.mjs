import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const read = (file) => readFileSync(new URL(`../../${file}`, import.meta.url), 'utf8');

test('shared annotation palette exposes fourteen common colors for Web and Blender', () => {
  const publisher = read('client/annotations/publisher.js');
  assert.ok(publisher.includes('const ANNOT_PRESET_COLORS = Object.freeze(['));
  for (const value of ['#ff3b30', '#ff9500', '#ffcc00', '#34c759', '#248a3d', '#00c7be', '#007aff', '#5856d6', '#af52de', '#ff2d92', '#a2845e', '#8e8e93', '#ffffff', '#000000']) {
    assert.ok(publisher.includes(`value: '${value}'`), 'missing preset color ' + value);
  }
  assert.equal((publisher.match(/Object\.freeze\(\{ value: '#[0-9a-f]{6}', label:/g) || []).length, 14);
});

test('shared annotation hex input accepts common hex formats and rejects malformed values', () => {
  const publisher = read('client/annotations/publisher.js');
  const fn = /^ {4}function annotNormalizeHexColorInput\(value\) \{[\s\S]*?^ {4}\}/mu.exec(publisher)?.[0];
  assert.ok(fn, 'missing annotNormalizeHexColorInput');
  const normalize = new Function(`${fn}; return annotNormalizeHexColorInput;`)();
  assert.equal(normalize('#FF3B30'), '#ff3b30');
  assert.equal(normalize('FF3B30'), '#ff3b30');
  assert.equal(normalize('#abc'), '#aabbcc');
  assert.equal(normalize('aF0'), '#aaff00');
  assert.equal(normalize('  #007AFF '), '#007aff');
  for (const bad of ['', '#', '#abcd', '#12345', '#1234567', '#gggggg', 'xyz', '12', null, undefined]) {
    assert.equal(normalize(bad), null, 'malformed hex must be rejected: ' + String(bad));
  }
});

test('shared color helpers round-trip RGB, HSL and HSB/HSV values', () => {
  const publisher = read('client/annotations/publisher.js');
  const api = new Function(`${publisher}; return { annotHexToRgb, annotHexToHsv, annotHsvToHex, annotHsvToRgb, annotHsvToHsl, annotHslToRgb, annotHslToHsv, annotRgbToHsv };`)();
  for (const hex of ['#ff3b30', '#12abf0', '#007aff', '#34c759', '#af52de', '#ffffff', '#000000', '#808080']) {
    const hsv = api.annotHexToHsv(hex);
    assert.equal(api.annotHsvToHex(hsv.h, hsv.s, hsv.v), hex, 'HSV roundtrip failed for ' + hex);
    const hsl = api.annotHsvToHsl(hsv.h, hsv.s, hsv.v);
    const back = api.annotHslToHsv(hsl.h, hsl.s, hsl.l);
    assert.equal(api.annotHsvToHex(back.h, back.s, back.v), hex, 'HSL roundtrip failed for ' + hex);
    const rgb = api.annotHsvToRgb(hsv.h, hsv.s, hsv.v);
    assert.deepEqual(rgb, api.annotHexToRgb(hex), 'RGB conversion failed for ' + hex);
  }
  assert.deepEqual(api.annotHexToRgb('#12abf0'), { r: 18, g: 171, b: 240 });
});

test('Web and Blender shared annotation bar renders an in-panel picker with encoding format dropdown', () => {
  const view = read('client/panel/annotation-view.js');
  const state = read('client/panel/state.jsfrag');
  const styles = read('client/shared/panel-styles.js');
  for (const marker of [
    'ANNOT_PRESET_COLORS.map((item) => h(\'button\'',
    "'data-utb-annot-color-swatch': item.value",
    "'data-utb-annot-color-trigger': 'true'",
    "'data-utb-annot-color-menu': 'true'",
    "'data-utb-annot-color-picker': 'true'",
    "'data-utb-annot-picker-sv': 'true'",
    "'data-utb-annot-picker-hue': 'true'",
    "'data-utb-annot-eyedrop': 'true'",
    'new window.EyeDropper().open()',
    "'data-utb-annot-color-format-btn': 'true'",
    "'data-utb-annot-color-format-menu': 'true'",
    "'data-utb-annot-color-format-option': item.id",
    "'data-utb-annot-color-field': field",
    'ANNOT_COLOR_FORMATS.map((item) => h(',
    "'data-utb-annot-hex': 'true'",
    "annotNormalizeHexColorInput(annotColorDraft)",
    "setAnnotColorDraft",
    "setAnnotColorFormatOpen",
    "applyPickerHsv",
    "encodingFields, formatControl",
    "className: 'utb-annot-swatch-color'",
    "className: 'utb-annot-swatch-check'",
    'annotContrastTextColor(item.value)',
    "clipPath: 'circle(50%)'",
  ]) {
    assert.ok(view.includes(marker), 'missing shared color control: ' + marker);
  }
  assert.ok(state.includes('const [annotColorDraft, setAnnotColorDraft] = React.useState(ANNOT_DEFAULT.color);'));
  assert.ok(state.includes('const [annotColorOpen, setAnnotColorOpen] = React.useState(false);'));
  assert.ok(state.includes('const annotColorMenuRef = React.useRef(null);'));
  assert.ok(state.includes("const [annotColorFormat, setAnnotColorFormat] = React.useState('rgb');"));
  assert.ok(state.includes('const [annotColorFormatOpen, setAnnotColorFormatOpen] = React.useState(false);'));
  assert.ok(state.includes('const annotColorFormatRef = React.useRef(null);'));
  assert.ok(state.includes('const [annotPicker, setAnnotPicker] = React.useState(() => annotHexToHsv(ANNOT_DEFAULT.color));'));
  for (const style of ['.utb-annot-color-group', '.utb-annot-color-trigger', '.utb-annot-color-menu', '.utb-annot-swatch', '.utb-annot-hex', '.utb-annot-picker-sv', '.utb-annot-picker-hue-wrap', '.utb-annot-picker-hue-track', '.utb-annot-picker-hue-thumb', '.utb-annot-picker-hue', '.utb-annot-picker-eyedrop', '.utb-annot-color-format-menu', '.utb-annot-color-field-input']) {
    assert.ok(styles.includes(style), 'missing shared annotation color style: ' + style);
  }
  assert.ok(view.includes("className: 'utb-annot-picker-hue-track'"), 'hue strip must render a dedicated rounded track');
  assert.ok(view.includes("className: 'utb-annot-picker-hue-thumb'"), 'hue strip must render its own thumb');
  assert.ok(styles.includes('.utb-annot-picker-hue-track { position: absolute; left: 0; right: 0; top: 50%; height: 12px; transform: translateY(-50%); border-radius: 999px; overflow: hidden;'),
    'hue strip must have fully rounded pill ends');
  // The color UI must stay inside the panel: no native color picker or external popup control.
  assert.ok(!view.includes("type: 'color'"), 'native color picker must not be used');
  assert.ok(!view.includes('utb-annot-color-native'), 'external/native color picker marker must be removed');
  assert.ok(styles.includes('.utb-annot-color-menu { position: absolute; left: 0; top: calc(100% + 6px); z-index: 40;'));
  assert.ok(view.includes("display: 'grid', placeItems: 'center', width: '100%', height: '100%', background: item.value,"),
    'swatch color fill must be an inline-styled circular child');
  assert.ok(styles.includes('.utb-annot-swatch-color { display: block; width: 100%; height: 100%; border: 1px solid var(--dsw-alias-border-l2); border-radius: 50%; clip-path: circle(50%); }'),
    'common color swatches must be circular');
  const swatchStart = view.indexOf("ANNOT_PRESET_COLORS.map((item) => h('button'");
  const swatchEnd = view.indexOf("h('div', { className: 'utb-annot-color-menu-sep' })", swatchStart);
  assert.ok(swatchStart >= 0 && swatchEnd > swatchStart, 'missing common-color swatch block');
  const swatchBlock = view.slice(swatchStart, swatchEnd);
  assert.ok(!swatchBlock.includes('setAnnotColorOpen(false)'),
    'choosing a common color must keep the color picker open');
  assert.ok(!swatchBlock.includes('setAnnotColorFormatOpen(false)'),
    'choosing a common color must keep the picker panel open');
  assert.ok(styles.includes('.utb-annot-swatches { display: grid; grid-template-columns: repeat(7, 24px); justify-content: space-between; gap: 8px 0; }'),
    'fourteen swatches must fill the menu width as a seven-column grid');
  assert.ok(styles.includes('.utb-annot-swatch[aria-pressed="true"]::after { border-color: var(--dsw-alias-brand-primary); }'),
    'selected swatch must use an outer ring');
  assert.ok(!styles.includes('inset 0 0 0 2px var(--dsw-alias-bg-overlay)'),
    'selected swatch must not shrink behind a white inset border');
  assert.ok(!swatchBlock.includes('boxShadow'), 'swatches must not add inline selected borders');
  assert.ok(!styles.includes('.utb-annot-color:disabled'));
  assert.ok(!styles.includes('.utb-annot-color-format-row'), 'format selector must share the encoding row');
  assert.ok(!view.includes('utb-annot-color-format-row'), 'format selector must not be rendered on a separate row');
});
