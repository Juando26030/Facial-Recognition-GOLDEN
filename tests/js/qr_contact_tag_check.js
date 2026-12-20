// 18-dic-2026 (Juan David: «eliminar que el id salga en vCard» y «vCard por URL sale saturado»): el QR de CONTACTO de la escarapela impresa nunca lleva la cédula
// y en modo enlace lleva SOLO la ruta corta. Se dibuja con renderElement (lo que usan la ventana de impresión, la impresión compartida y el USB), con datos con la
// forma de badge-print-data. Correr: node tests/js/qr_contact_tag_check.js
const assert = require('assert');
const V = require('../../static/js/vcard.js');
const realQr = require('../../static/vendor/qrcode-generator-1.4.4.min.js');

const drawn = [];
function fakeQr(type, level) { const q = realQr(type, level); return { addData: (t) => { drawn.push({ text: t, level }); q.addData(t); }, make: () => q.make(), getModuleCount: () => q.getModuleCount(), createSvgTag: () => '<svg></svg>' }; }
fakeQr.stringToBytes = realQr.stringToBytes; fakeQr.stringToBytesFuncs = realQr.stringToBytesFuncs;
function node() { return { style: {}, dataset: {}, children: [], innerHTML: '', innerText: '', setAttribute() {}, appendChild(c) { this.children.push(c); return c; }, querySelector() { return null; }, querySelectorAll() { return []; } }; }
global.window = { GWVcard: V }; global.GWVcard = V; global.qrcode = fakeQr; global.document = { createElement: node, createElementNS: node };
const BR = require('../../static/js/badge-render.js');
const { isDynamic } = require('../../static/js/qr.js');

const CEDULA = '1016100329';
const TAG = 'gwt.123456.k3j9a8x0p2qz';
const printData = { id: CEDULA, first_name: 'María Fernanda', last_name: 'Rodríguez Castañeda', phone: '3001234567', email: 'maria@correo.com', entity: 'Orum', role: 'Gerente',
  categories: 'VIP', card_url: 'https://app.golden-eventos.com/t/123456.k3j9a8x0p2qz', qr_tag: TAG };
const offlineData = Object.assign({}, printData, { card_url: '', qr_tag: undefined });          // kiosk-sw.js sin red: sin enlace ni código
const el = (mode, extra) => Object.assign({ id: 'q', type: 'qr', x: 0, y: 0, width: 20, height: 20, variables: ['id'], qr_mode: mode }, extra || {});
const draw = (e, data) => { drawn.length = 0; BR.renderElement(e, data, { eventId: 1 }); assert.strictEqual(drawn.length, 1); return drawn[0]; };
const modules = (d) => { const q = realQr(0, d.level); realQr.stringToBytes = realQr.stringToBytesFuncs['UTF-8']; q.addData(d.text); q.make(); return q.getModuleCount(); };

// ---- vCard y MECARD: el código opaco en X-GW (no en NOTE: el celular no lo muestra al guardar), nunca la cédula (con «Cédula» o con «Cédula|Nombre|Apellido» marcados)
for (const vars of [['id'], ['id', 'first_name', 'last_name']]) {
  const vc = draw(el('vcard', { variables: vars, vcard_fields: ['phone', 'email'] }), printData);
  assert.ok(!vc.text.includes(CEDULA), 'vCard sin cédula');
  assert.ok(vc.text.includes('\nX-GW:' + TAG + '\n') && !/NOTE/.test(vc.text) && V.unwrap(vc.text) === TAG && isDynamic(vc.text), 'vCard con el código opaco en X-GW que lee la puerta');
  const mc = draw(el('mecard', { variables: vars }), printData);
  assert.ok(!mc.text.includes(CEDULA) && !/NOTE/.test(mc.text) && mc.text.includes('X-GW:' + TAG + ';') && V.unwrap(mc.text) === TAG, 'MECARD sin cédula ni NOTE');
}
// ---- enlace: SOLO la ruta corta, nivel L, pocos cuadritos
const lk = draw(el('link'), printData);
assert.strictEqual(lk.text, printData.card_url, 'el enlace corto, sin fragmento');
assert.strictEqual(lk.level, 'L');
assert.ok(modules(lk) <= 29, 'enlace corto: versión 3 o menos (' + modules(lk) + ' cuadritos)');
assert.ok(isDynamic(lk.text), 'la puerta reconoce el enlace');
// antes (17-dic): …/tarjeta/<24>#GW:cédula|nombre|apellido con nivel M
const before = { text: V.buildLink('https://app.golden-eventos.com/tarjeta/AbCdEfGhIjKlMnOpQrStUvWx', CEDULA + '|María Fernanda|Rodríguez Castañeda'), level: 'M' };
console.log('QR modo enlace: antes', modules(before), 'cuadritos por lado → ahora', modules(lk));
assert.ok(modules(lk) < modules(before));
// ---- sin red (impresión desde la copia del dispositivo): contacto sin código y sin cédula
for (const mode of ['vcard', 'mecard', 'link']) {
  const off = draw(el(mode), offlineData);
  assert.ok(!off.text.includes(CEDULA) && !/NOTE:|X-GW/.test(off.text), mode + ' sin red: sin cédula ni código');
}
// ---- sin red con el id de la inscripción en la copia (kiosk-sw.js arma `qr_tag` = «gwt.<id>.», firma vacía): el QR lo lleva y la puerta lo reconoce; nunca la cédula
const offTag = Object.assign({}, offlineData, { qr_tag: 'gwt.501.' });
for (const mode of ['vcard', 'mecard', 'link']) {
  const off = draw(el(mode), offTag);
  assert.ok(!off.text.includes(CEDULA) && V.unwrap(off.text) === 'gwt.501.' && isDynamic(off.text), mode + ' sin red: código sin firma');
}
// ---- «Solo el código» sigue siendo la cédula (modo elegido a propósito para el lector) y la escarapela digital sigue con su código dinámico
assert.strictEqual(draw(el('code'), printData).text, CEDULA);
const dyn = 'gwq1.123.4567.0123456789abcdef0123';
drawn.length = 0; BR.renderElement(el('vcard'), printData, { qrPayload: () => dyn });
assert.strictEqual(V.unwrap(drawn[0].text), dyn);
// ---- variables sin cédula (p. ej. el código de la persona): se respetan
assert.strictEqual(V.unwrap(draw(el('vcard', { variables: ['code'] }), Object.assign({}, printData, { code: 'A-77' })).text), 'A-77');
console.log('qr_contact_tag_check OK');
