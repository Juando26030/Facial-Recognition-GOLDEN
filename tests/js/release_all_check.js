// «Pasar a internet» con varios servidores (static/js/gw-release-all.js, 0182): textos ✓/⚠, cuándo pide PASAR y el flujo con los cuadros simulados. Uso: node tests/js/release_all_check.js
const assert = require('assert');
const typed = []; let typedAnswer = true; let pick = 'all';
global.showConfirm = () => Promise.resolve(true);
global.showToast = () => {};
global.GWConfirm = { typed: (html, word) => { typed.push({ html, word }); return Promise.resolve(typedAnswer); } };
const dialogs = [];
global.openGwDialog = (cfg) => {
  dialogs.push(cfg);
  const handlers = {};
  const dlg = { querySelector: (sel) => ({ addEventListener: (_ev, fn) => { handlers[sel] = fn; }, focus: () => {} }) };
  setTimeout(() => { const id = pick === 'all' ? '#gwRelAll' : pick === 'one' ? '#gwRelOne' : '#gwRelCancel'; handlers[id](); }, 0);
  return { dlg, close: () => {} };
};
const R = require('../../static/js/gw-release-all.js');

const me = { name: 'Puerta A', is_caller: true, ok: false, minutes_ago: null, pending: null, recent: false };
const okB = { name: 'B', ok: true, recent: true, minutes_ago: 1, pending: 0 };
const oldC = { name: 'C', ok: false, recent: false, minutes_ago: 180, pending: 0 };
const busyD = { name: 'D', ok: false, recent: true, minutes_ago: 0, pending: 4 };
const neverE = { name: 'E', ok: false, recent: false, minutes_ago: null, pending: null };
assert.strictEqual(R.describe(me).text, 'Este servidor (Puerta A): todo subido ✓');
assert.strictEqual(R.describe(okB).text, 'Servidor B: reportó hace 1 min, 0 pendientes ✓');
assert.strictEqual(R.describe(oldC).text, 'Servidor C: sin reporte hace 3 h ⚠ — lo que tenga sin subir llegará cuando vuelva a tener internet');
assert.ok(/reportó hace menos de 1 min, 4 pendientes ⚠/.test(R.describe(busyD).text));
assert.ok(/nunca ha reportado ⚠/.test(R.describe(neverE).text));
assert.strictEqual(R.ago(3000), '2 días');
assert.ok(!R.needsWord([me, okB]) && R.needsWord([me, okB, oldC]));
assert.ok(R.listHtml([{ ...okB, name: '<x>' }]).includes('&lt;x&gt;'));          // el nombre del servidor va escapado

(async () => {
  const calls = [];
  const base = { prepare: async () => calls.push('prepare'), releaseAll: async (w) => calls.push('all:' + w), leaveOne: async () => calls.push('one') };
  // todos al día: no pide palabra
  assert.strictEqual(await R.run({ ...base, loadNodes: async () => ({ nodes: [me, okB] }) }), 'all');
  assert.deepStrictEqual(calls, ['prepare', 'all:']); assert.strictEqual(typed.length, 0);
  assert.ok(dialogs[0].buttons.some((b) => b.label === 'Salir solo este servidor') && dialogs[0].buttons.some((b) => b.label === 'Pasar todo el evento a internet'));
  // con ⚠: pide PASAR; si no lo escribe, no se hace nada
  calls.length = 0; typedAnswer = false;
  assert.strictEqual(await R.run({ ...base, loadNodes: async () => ({ nodes: [me, oldC] }) }), null);
  assert.deepStrictEqual(calls, ['prepare']); assert.strictEqual(typed[0].word, 'PASAR');
  typedAnswer = true; calls.length = 0;
  assert.strictEqual(await R.run({ ...base, loadNodes: async () => ({ nodes: [me, oldC] }) }), 'all');
  assert.deepStrictEqual(calls, ['prepare', 'all:PASAR']);
  // salir solo este servidor
  pick = 'one'; calls.length = 0;
  assert.strictEqual(await R.run({ ...base, loadNodes: async () => ({ nodes: [me, oldC] }) }), 'one');
  assert.deepStrictEqual(calls, ['prepare', 'one']);
  // en la nube no hay «salir solo este servidor»
  pick = 'all'; const before = dialogs.length;
  await R.run({ loadNodes: async () => ({ nodes: [okB] }), releaseAll: async () => {} });
  assert.ok(!dialogs[before].buttons.some((b) => b.label === 'Salir solo este servidor'));
  // si subir lo propio falla, no se muestra nada ni se libera
  calls.length = 0;
  await assert.rejects(R.run({ ...base, prepare: async () => { throw new Error('sin red'); }, loadNodes: async () => ({ nodes: [] }) }), /sin red/);
  assert.deepStrictEqual(calls, []);
  console.log('release_all_check OK');
})().catch((e) => { console.error(e); process.exit(1); });
