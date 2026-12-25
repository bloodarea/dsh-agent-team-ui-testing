/**
 * Guard the DELIVERY-PLAN §3 acceptance table against structural damage.
 *
 * This table is hand-edited across many sessions. A careless full-row replace
 * can silently swallow the following rows (three rows collapse into one), and a
 * careless de-duplication can drop a row entirely. Both failures look plausible
 * when skimmed, so the shape is asserted here instead of trusted.
 *
 * Run: node tests/acceptance/check-delivery-plan-table.mjs
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = fileURLToPath(new URL('../../', import.meta.url));
const PLAN = join(ROOT, 'docs/internal/olds/blender-agent-v1-v8/DELIVERY-PLAN.md');

/** Slices that must each own exactly one row in the §3 table. */
const REQUIRED = [
  'V7-W1-BASELINE', 'V7-W1-ASSEMBLY', 'V7-W1-SHEET', 'V7-W1-MATERIAL',
  'V7-W1-LOOKDEV', 'V7-W1-ORGANIC', 'V7-W2-SKILLWRITE', 'V7-W2-ASSERTS',
  'V7-W3-BLIND', 'V7-W3-RUN-B', 'V7-W3-RUN-C', 'V7-W3-FIX-SCHEMA',
  'V7-W3-FIX-HAND', 'V7-W3-FIX-GRID', 'V7-W3-FIX-SHELL', 'V7-W1-KITLIVE',
  'V7-M4-02', 'V7-M4-02B', 'V7-M4-03', 'V7-M3-03',
  'V7-W5-DOCS', 'V7-W5-PANEL', 'V7-W5-REPORT', 'V7-W5-FINAL', 'V7-ACCEPTANCE',
];

const text = readFileSync(PLAN, 'utf8');
const lines = text.split('\n');
const start = lines.findIndex((line) => line.startsWith('## 3. '));
if (start < 0) throw new Error('§3 acceptance section not found');

const rows = [];
for (let i = start + 1; i < lines.length; i += 1) {
  const line = lines[i];
  if (line.startsWith('## 4.') || line.startsWith('### 3.1')) break;
  const match = /^\| W\d \| `([^`]+)`/.exec(line);
  // Four columns (wave, slice, status, evidence) means five unescaped pipes.
  // An escaped `\|` inside code spans is author text, not a column boundary.
  if (match) rows.push({ line: i + 1, id: match[1], pipes: (line.replace(/\\\|/g, '').match(/\|/g) ?? []).length });
}

const problems = [];
for (const row of rows) {
  if (row.pipes !== 5) problems.push(`line ${row.line} ${row.id}: ${row.pipes} pipes (want 5)`);
}
const seen = new Map();
for (const row of rows) seen.set(row.id, (seen.get(row.id) ?? 0) + 1);
for (const [id, count] of seen) if (count > 1) problems.push(`${id}: ${count} duplicate rows`);
for (const id of REQUIRED) if (!seen.has(id)) problems.push(`${id}: row missing`);

const summary = `${rows.length} rows, ${seen.size} distinct slices, ${problems.length} problem(s)`;
console.log(problems.length ? `✖ ${summary}` : `✔ ${summary}`);
for (const problem of problems) console.log(`  - ${problem}`);
process.exitCode = problems.length ? 1 : 0;
