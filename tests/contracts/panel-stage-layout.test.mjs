import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const read = (file) => readFileSync(new URL(`../../${file}`, import.meta.url), 'utf8');

test('公共舞台使用点状工作台背景，不在左上角显示标签', () => {
  const styles = read('client/shared/panel-styles.js');
  assert.ok(styles.includes(
    'background-image: radial-gradient(color-mix(in srgb, var(--dsw-alias-label-secondary) 19%, transparent) .75px, transparent .75px);',
  ));
  assert.ok(styles.includes('background-size: 16px 16px;'));
  assert.ok(!styles.includes('.utb-stage-label {'));
  assert.doesNotMatch(read('client/panel/toolbar-and-status.js'), /utb-stage-label|data-utb-stage-label|const label = env === 'default'/);
  assert.doesNotMatch(read('client/web/view.js'), /utb-stage-label|webStageLabel/);
  assert.doesNotMatch(read('client/blender/view.js'), /stageLabel/);
  assert.doesNotMatch(read('client/blender/viewport.js'), /utb-stage-label|stageLabel/);
  assert.doesNotMatch(read('client/android/view.js'), /utb-stage-label|data-utb-stage-label/);
});

test('Web、3D 与默认视图的工具栏按组渲染分隔线', () => {
  const sharedBar = read('client/panel/toolbar-and-status.js');
  assert.match(sharedBar, /const sep = \(\) => h\('span', \{ className: 'utb-sep'/);
  assert.ok((sharedBar.match(/sep\(\)/g) || []).length >= 2);
  const web = read('client/web/view.js');
  assert.match(web, /const barSep = \(\) => h\('span', \{ className: 'utb-sep'/);
  assert.ok((web.match(/barSep\(\)/g) || []).length >= 3);
});
