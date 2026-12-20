// 18-dic-2026 (foto de Juan David en Control de zonas): lector 2D que «teclea» con la distribución de teclado en ESPAÑOL. La vCard llega deformada («:» → «Ñ», «;» → «ñ», «-» → «'»,
// Bloq Mayús invierte mayúsculas y además «:» ↔ «;» se cruzan, saltos de línea perdidos o uno por Enter). Solo cuenta el código de la persona («gwt.<id>.<firma>» o, en
// escarapelas viejas, la cédula de NOTE); sin código, aviso claro. Nombres y números FICTICIOS (la cadena de la foto con otros datos). Correr: node tests/js/qr_lector_teclado_es_check.js
const assert = require('assert');
global.self = global;
global.GWVcard = require('../../static/js/vcard.js');
global.SearchCore = require('../../static/js/search-core.js');
global.QrCode = require('../../static/js/qr.js');
global.EVENT_ID = 7;
global.showToast = () => {};
const V = global.GWVcard, Q = global.QrCode, SC = global.SearchCore;
const PF = require('../../static/js/person-finder.js');

const CED = '80123456', TAG = 'gwt.123456.k3j9a8x0p2qz';
const invert = (t) => t.replace(/[A-Za-z]/g, (c) => (c === c.toUpperCase() ? c.toLowerCase() : c.toUpperCase())).replace(/[\u00d1\u00f1]/g, (c) => (c === '\u00d1' ? '\u00f1' : '\u00d1'));          // Bloq Mayús

// ---- 1) el pedazo de la foto (sin código): parece vCard, no trae código → aviso, nunca búsqueda por nombre
const FOTO = 'UIZñññFNÑ,ALES DE COLOMBIAPEREZ RUI,ZORGÑEMPAQUES FICTICI,';
assert.ok(V.looksLikeCard(FOTO) && Q.contactNoCode(FOTO), 'la cadena de la foto es un QR de contacto sin código');
assert.ok(Q.contactNoCode(invert(FOTO)), 'con Bloq Mayús también');
assert.strictEqual(SC.classifyQuery(FOTO).kind, 'vacio', 'no se busca por nombre deformado');
assert.ok(/no trae el código de la persona/.test(Q.NO_CODE_MSG));

// ---- 2) escarapela VIEJA ya impresa: la cédula en NOTE (con y sin «GW»)
const viejaGW = 'BEGINÑVCARDVERSIONÑ3.0NÑPEREZ RUIZñJORGEñññFNÑJORGE PEREZ RUIZORGÑEMPAQUES FICTICIOS DE COLOMBIATELÑ3001234567NOTEÑGWÑ' + CED + 'ENDÑVCARD';
const variantes = {
  'sin saltos': viejaGW,
  'sin GW': viejaGW.replace('NOTEÑGWÑ', 'NOTEÑ'),
  'Bloq Mayús': invert(viejaGW),
  'con saltos': ['BEGINÑVCARD', 'VERSIONÑ3.0', 'NÑPEREZ RUIZñJORGEñññ', 'FNÑJORGE PEREZ RUIZ', 'ORGÑEMPAQUES FICTICIOS DE COLOMBIA', 'TELÑ3001234567', 'NOTEÑGWÑ' + CED, 'ENDÑVCARD'].join('\n'),
  'sin la primera línea': viejaGW.slice('BEGINÑVCARD'.length),
  'empieza a la mitad': viejaGW.slice(40),
  'NOTE con «:»': viejaGW.replace('NOTEÑGWÑ', 'NOTE:'),
};
for (const [k, t] of Object.entries(variantes)) {
  assert.strictEqual(V.unwrap(t), CED, 'vieja ' + k);
  assert.ok(!Q.contactNoCode(t), 'vieja ' + k + ': trae código');
  const q = SC.classifyQuery(t);
  assert.ok(q.kind === 'qr' && q.cedula === CED, 'vieja ' + k + ': se busca la cédula exacta');
}

// ---- 3) escarapela NUEVA: el código en X-GW (o en NOTE de las impresas el 18-dic), deformado
const nueva = V.build({ first_name: 'Jorge', last_name: 'Perez Ruiz', org: 'Empaques Ficticios', phone: '3001234567', note: TAG });
const deform = (t) => t.replace(/:/g, '\u00d1').replace(/;/g, '\u00f1').replace(/-/g, "'");
for (const [k, t] of Object.entries({
  'deformada sin saltos': deform(nueva).replace(/\n/g, ''),
  'deformada con saltos': deform(nueva),
  'Bloq Mayús': invert(deform(nueva).replace(/\n/g, '')),
  'punto cambiado': deform(nueva).replace(/\n/g, '').replace('gwt.123456.', 'gwtÑ123456Ñ'),
  'sin BEGIN': deform(nueva).split('\n').slice(2).join(''),
  'MECARD': deform(V.buildMecard({ first_name: 'Jorge', last_name: 'Perez', phone: '300', note: TAG })),
  'NOTE del 18-dic': deform(nueva.replace('X-GW:', 'NOTE:GW:')).replace(/\n/g, ''),
})) {
  assert.strictEqual(V.unwrap(t), TAG, 'nueva ' + k);
  assert.ok(Q.isDynamic(t) && Q.tagAttId(Q.unwrap(t)) === '123456', 'nueva ' + k + ': la puerta la resuelve con el servidor');
}
assert.strictEqual(V.unwrap('gwt.501.'), 'gwt.501.', 'impresa sin red: firma vacía intacta');
assert.strictEqual(V.unwrap(deform(V.build({ first_name: 'Ana', note: 'gwt.501.' })).replace(/\n/g, '')), 'gwt.501.');
// lo normal no cambia
assert.strictEqual(V.unwrap('Muñoz'), 'Muñoz'); assert.ok(!V.looksLikeCard('María Muñoz Peña') && !V.looksLikeCard('80123456') && !Q.contactNoCode('juan'));

// ---- 4) lector que manda un Enter por línea (deformado): collect junta hasta ENDÑVCARD
let out = [];
for (const line of variantes['con saltos'].split('\n')) out.push(Q.collect(line));
assert.deepStrictEqual(out.slice(0, -1).filter((x) => x !== null), []);
assert.strictEqual(V.unwrap(out[out.length - 1]), CED);
assert.strictEqual(Q.collect('ENDÑVCARD'), null, 'un final suelto no se busca');

// ---- 5) buscador de Zonas / Inventario (person-finder): de punta a punta
const people = [{ id: CED, first_name: 'Jorge', last_name: 'Perez Ruiz', entity: 'Empaques' }, { id: '52123456', first_name: 'Ana', last_name: 'Mora' }];
function make() {
  const handlers = {};
  const input = { value: '', addEventListener: (t, f) => { handlers[t] = f; } };
  const box = { innerHTML: '', hidden: true, addEventListener() {} };
  const picked = [], raws = [], msgs = [];
  const api = PF.attach({ input, box, users: () => people, purpose: 'area', onPick: (u, via) => picked.push([u.id, via]), onRaw: (c) => raws.push(c), onMessage: (m) => msgs.push(m) });
  return { input, box, picked, raws, msgs, type: (t) => { input.value = t; handlers.input(); }, enter: async (t) => { input.value = t; await api.submit(); } };
}
let fetches = [];
global.window = global;
global.fetch = async (url, opts) => {
  const body = JSON.parse(opts.body); fetches.push(body.text);
  if (body.text === TAG || body.text === 'gwt.123456.') return { ok: true, status: 200, json: async () => ({ cedula: CED, first_name: 'Jorge', last_name: 'Perez Ruiz' }) };
  return { ok: false, status: 400, json: async () => ({ detail: 'Código no válido para este evento' }) };
};
(async () => {
  let c = make(); await c.enter(FOTO);
  assert.deepStrictEqual(c.msgs, [Q.NO_CODE_MSG]); assert.strictEqual(c.picked.length + c.raws.length, 0); assert.strictEqual(c.input.value, '', 'la caja queda limpia');
  c = make(); c.type(FOTO); assert.ok(c.box.hidden && !c.box.innerHTML, 'mientras llega no busca por nombre');
  for (const t of Object.values(variantes)) { c = make(); await c.enter(t); assert.deepStrictEqual(c.picked, [[CED, 'qr']], 'vieja por el buscador'); }
  c = make(); for (const line of variantes['con saltos'].split('\n')) await c.enter(line);
  assert.deepStrictEqual(c.picked, [[CED, 'qr']], 'vieja línea por línea'); assert.deepStrictEqual(c.msgs, []);
  c = make(); await c.enter(invert(deform(nueva).replace(/\n/g, '')));
  assert.deepStrictEqual(c.picked, [[CED, 'qr']], 'nueva con Bloq Mayús'); assert.deepStrictEqual(fetches, [TAG], 'al servidor va SOLO el código, en minúsculas');
  // firma dañada: el servidor la rechaza y se ubica por el id (como la impresa sin red)
  fetches = []; c = make(); await c.enter(deform(V.build({ first_name: 'Jorge', note: 'gwt.123456.zzzzzzzzzzzz' })).replace(/\n/g, ''));
  assert.deepStrictEqual(fetches, ['gwt.123456.zzzzzzzzzzzz', 'gwt.123456.']); assert.deepStrictEqual(c.picked, [[CED, 'qr']]);
  // una vCard AJENA bien leída sigue buscándose por nombre (no es «sin código»)
  c = make(); await c.enter('BEGIN:VCARD\nVERSION:3.0\nN:Mora;Ana;;;\nFN:Ana Mora\nEND:VCARD'); assert.deepStrictEqual(c.msgs, []);
  console.log('qr_lector_teclado_es_check OK');
})().catch((e) => { console.error(e); process.exit(1); });
