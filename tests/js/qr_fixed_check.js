// QR con destino fijo (15-dic-2026): «Un enlace» y «Un archivo» en static/js/badge-render.js. Correr: node tests/js/qr_fixed_check.js
const assert = require('assert');
global.window = {}; global.document = { fonts: {} };
require('../../static/js/badge-render.js');
const R = global.window.BadgeRender;

assert.ok(R.QR_MODES.includes('url') && R.QR_MODES.includes('file'));
assert.strictEqual(R.qrMode({ qr_mode: 'url' }), 'url');
assert.strictEqual(R.qrMode({}), 'vcard', 'sin modo: vCard como siempre');

let t = R.qrText({ qr_mode: 'url', qr_url: 'https://golden-eventos.com/x' }, '123|Ana', { first_name: 'Ana' });
assert.strictEqual(t.text, 'https://golden-eventos.com/x'); assert.strictEqual(t.fixed, true);
t = R.qrText({ qr_mode: 'url' }, '123|Ana', {});
assert.strictEqual(t.text, '123|Ana', 'sin enlace: solo el código'); assert.strictEqual(t.fixed, false);

t = R.qrText({ qr_mode: 'file', qr_file: { token: 'a'.repeat(32), name: 'prog.pdf', url: 'https://app.golden-eventos.com/archivo/' + 'a'.repeat(32) + '/prog.pdf' } }, '123', {});
assert.strictEqual(t.text, 'https://app.golden-eventos.com/archivo/' + 'a'.repeat(32) + '/prog.pdf');
t = R.qrText({ qr_mode: 'file' }, '123', {});
assert.strictEqual(t.text, '123', 'sin archivo: solo el código');
assert.strictEqual(R.qrFileUrl({ qr_file: { token: 'b'.repeat(32), name: 'x.pdf' } }), '', 'sin url ni origen: vacío (cae al código)');

assert.deepStrictEqual(R.normalizeQrUrl('golden-eventos.com/a?b=1'), { ok: true, url: 'https://golden-eventos.com/a?b=1' });
assert.strictEqual(R.normalizeQrUrl('').ok, false);
assert.strictEqual(R.normalizeQrUrl('javascript:alert(1)').ok, false);
assert.strictEqual(R.normalizeQrUrl('ftp://x.com').ok, false);
assert.strictEqual(R.normalizeQrUrl('https://con espacio.com').ok, false);
assert.strictEqual(R.normalizeQrUrl('https://sinpunto').ok, false);
console.log('qr_fixed_check OK');
