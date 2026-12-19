// 18-dic-2026 («ocultar apellidos si no lo uso», app/lastname.py): con «Apellidos» fuera de FIELD_CONFIGS (el evento no los usa) la tabla de Registro no dibuja su columna y «Nombres» muestra
// el nombre completo; con el campo presente todo queda como siempre. DOM y servidor falsos. Correr: node tests/js/directory_lastname_hidden_check.js
const fs = require('fs');
const assert = require('assert');

class El {
  constructor(tag) { this.tagName = tag; this.children = []; this.style = {}; this.dataset = {}; this.listeners = {}; this.parentNode = null; this._html = ''; this.offsetParent = {}; }
  appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
  insertBefore(c) { c.parentNode = this; this.children.unshift(c); return c; }
  addEventListener(k, f) { this.listeners[k] = f; }
  set innerHTML(v) { this._html = v; this.children = []; }
  get innerHTML() { return this._html; }
  closest() { return null; }
  setAttribute() {}
  querySelector() { return null; }
  querySelectorAll() { return []; }
  replaceChildren(...c) { c.forEach(x => { x.parentNode = this; }); this.children = c; this._html = ''; }
}

async function rowCells(fieldConfigs) {
  const tbody = new El('tbody');
  global.window = { EVENT_ID: 1, STAFF_ROLE: 'coordinador', OPTIONAL_VARIABLES: [], FIELD_CONFIGS: fieldConfigs };
  global.document = { getElementById: id => (id === 'tbody' ? tbody : null), createElement: t => new El(t), visibilityState: 'visible', body: new El('body'), addEventListener: () => {} };
  global.setInterval = () => 1;
  const users = [{ id: '1001', first_name: 'Ana', last_name: 'Mora', status: 'No registrado' }];
  global.fetch = async url => {
    const u = new URL(url, 'http://x');
    const json = (body, headers = {}) => ({ ok: true, status: 200, headers: { get: k => headers[k] ?? null }, json: async () => JSON.parse(JSON.stringify(body)) });
    if (u.pathname === '/api/users/changes') return json({ cursor: '1:1', total: 1, users: [] });
    if (u.pathname === '/api/users') return json(users, { 'X-Total-Count': '1' });
    throw new Error('ruta inesperada ' + url);
  };
  eval(fs.readFileSync('static/js/directory.js', 'utf8'));
  await window.GoldenDirectory.mountSearch({ tbodyId: 'tbody', searchIds: {} }).reload();
  const tr = tbody.children.find(r => r.className !== 'directory-more');
  return Object.fromEntries(tr.children.filter(td => td.dataset.field).map(td => [td.dataset.field, td.innerText]));
}

(async () => {
  const base = [{ key: 'id', label: 'Cédula', locked: true }, { key: 'first_name', label: 'Nombres', locked: true }];
  const shown = await rowCells(base.concat([{ key: 'last_name', label: 'Apellidos', locked: true }]));
  assert.strictEqual(shown.first_name, 'Ana');
  assert.strictEqual(shown.last_name, 'Mora');
  const hidden = await rowCells(base);
  assert.ok(!('last_name' in hidden), 'sin columna de apellidos');
  assert.strictEqual(hidden.first_name, 'Ana Mora', '«Nombres» muestra el nombre completo: lo guardado no se pierde de vista');
  const legacy = await rowCells([]);          // otras pantallas / pruebas sin la lista de campos: como siempre
  assert.strictEqual(legacy.last_name, 'Mora');
  console.log('directory.js: apellidos ocultos OK');
})().catch(e => { console.error(e); process.exit(1); });
