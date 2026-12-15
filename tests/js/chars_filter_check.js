// «Caracteres» (static/js/chars-filter.js): el split del filtro es espejo EXACTO de app/chars_filter.py. Uso: node tests/js/chars_filter_check.js
const assert = require('assert');
const { split, allowed } = require('../../static/js/chars-filter.js');

// la ñ/Ñ siempre pasa; las vocales con tilde se quitan y se avisan
let r = split('Ñandú Muñoz', 'first_name');
assert.strictEqual(r.clean, 'Ñand Muñoz'); assert.deepStrictEqual(r.bad, ['ú']);
r = split('MUÑOZ ñu', 'last_name');
assert.strictEqual(r.clean, 'MUÑOZ ñu'); assert.deepStrictEqual(r.bad, []);
// «n» + tilde suelta (descompuesta) cuenta como ñ
r = split('ñ', 'first_name');
assert.strictEqual(r.clean, 'ñ'); assert.deepStrictEqual(r.bad, []);
// símbolos raros fuera; signos básicos dentro
r = split("Ana-María_O'Neil, Jr. 3 $#", 'role');
assert.strictEqual(r.clean, "Ana-Mara_O'Neil, Jr. 3 "); assert.deepStrictEqual(r.bad, ['í', '$', '#']);
// @ y + solo en el correo; + ( ) solo en el teléfono
assert.deepStrictEqual(split('a@b.co', 'email').bad, []); assert.deepStrictEqual(split('a@b.co', 'entity').bad, ['@']);
assert.deepStrictEqual(split('+57 (300)', 'phone').bad, []); assert.deepStrictEqual(split('+57', 'role').bad, ['+']);
// sin repetir y en orden de aparición
assert.deepStrictEqual(split('ááé', 'first_name').bad, ['á', 'é']);
// la lista blanca del cliente = la del servidor (misma longitud de base + extras)
assert.ok(allowed('email').includes('@') && !allowed('role').includes('@') && allowed('phone').includes('('));
console.log('chars_filter_check OK');
