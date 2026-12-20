// Texto largo de la escarapela (18-dic-2026, Juan David): interruptor de la plantilla `text_overflow` en static/js/badge-render.js.
//   'grow'   «Dar prioridad al texto»: el texto baja de línea a su tamaño, lo de abajo se corre y la escarapela se alarga (plantillas NUEVAS).
//   'shrink' «Respetar el tamaño»: achica la letra y corta con «…» (lo de antes; plantillas guardadas SIN el campo).
// Se corre con: node tests/js/badge_text_flow_check.js
const assert = require("assert");
const R = require("../../static/js/badge-render.js");

const PXMM = 96 / 25.4;
const approx = (t, px) => t.length * px * 0.6;                          // misma aproximación que badge_text_fit_check.js (en el navegador, la fuente real)
const opts = { measureFor: () => approx };

// Escarapela 62 mm vertical con ancho máximo (1 mm a cada lado): nombre, apellido, empresa y QR debajo
const vertical = (mode) => ({
  width_mm: 62, height_mm: 100, ...(mode ? { text_overflow: mode } : {}),
  elements: [
    { id: "n", type: "text_variable", variable: "first_name", x: 1, y: 10, width: 60, height: 9, rotation: 0, font_size: 18, font_weight: "bold", text_case: "upper" },
    { id: "a", type: "text_variable", variable: "last_name", x: 1, y: 20, width: 60, height: 9, rotation: 0, font_size: 18, font_weight: "bold", text_case: "upper" },
    { id: "e", type: "text_variable", variable: "entity", x: 1, y: 31, width: 60, height: 6, rotation: 0, font_size: 12 },
    { id: "q", type: "qr", variables: ["id"], x: 19, y: 40, width: 24, height: 24, rotation: 0 },
    { id: "f", type: "text_static", content: "ORUM", x: 1, y: 90, width: 60, height: 6, rotation: 0, font_size: 10 },
  ],
});
const PERSONA = { first_name: "JIMMY DAMIAN ARANGO RUIZ", last_name: "", entity: "EMPAQUES INDUSTRIALES DE COLOMBIA S.A.S." };
const byId = (r) => Object.fromEntries(r.elements.map((e) => [e.id, e]));

// ---- modo de la plantilla: sin el campo (plantillas guardadas) = «shrink»; solo 'grow' o 'shrink' son válidos
assert.strictEqual(R.overflowMode({}), "shrink");
assert.strictEqual(R.overflowMode({ text_overflow: null }), "shrink");
assert.strictEqual(R.overflowMode({ text_overflow: "otro" }), "shrink");
assert.strictEqual(R.overflowMode({ text_overflow: "grow" }), "grow");
assert.deepStrictEqual(R.OVERFLOW_MODES, ["grow", "shrink"]);

// ---- líneas: por palabras; una palabra más ancha que la caja se parte (nada se pierde)
{
  const px = 18 * 96 / 72, m = (t) => approx(t, px), w = 60 * PXMM;
  const lines = R.wrapText("JIMMY DAMIAN ARANGO RUIZ", w, m);
  assert.ok(lines.length >= 2, "el nombre largo pasa a 2 líneas o más");
  assert.strictEqual(lines.join(" "), "JIMMY DAMIAN ARANGO RUIZ");
  lines.forEach((l) => assert.ok(m(l) <= w + 0.01));
  const long = R.wrapText("SUPERCALIFRAGILISTICOESPIALIDOSOEXTRAORDINARIO", 20 * PXMM, m);
  assert.ok(long.length >= 2);
  assert.strictEqual(long.join(""), "SUPERCALIFRAGILISTICOESPIALIDOSOEXTRAORDINARIO", "la palabra partida conserva todas sus letras");
  long.forEach((l) => assert.ok(m(l) <= 20 * PXMM + 0.01));
  assert.deepStrictEqual(R.wrapText("", w, m), []);
  assert.deepStrictEqual(R.wrapText(null, w, m), []);
}

// ---- «Dar prioridad al texto», vertical: nombre y empresa largos a 2-3 líneas a SU tamaño, lo de abajo se corre y la escarapela se alarga
{
  const tpl = vertical("grow"), r = R.flowLayout(tpl, PERSONA, opts), el = byId(r), px = 18 * 96 / 72;
  assert.strictEqual(r.mode, "grow");
  assert.ok(el.n._flow.lines.length >= 2 && el.n._flow.lines.length <= 3, "nombre en 2-3 líneas");
  assert.strictEqual(el.n._flow.size, px, "conserva su tamaño de letra");
  assert.strictEqual(el.n._flow.truncated, false);
  assert.ok(el.e._flow.lines.length >= 2 && el.e._flow.lines.length <= 3, "empresa en 2-3 líneas");
  assert.strictEqual(el.e._flow.lines.join(" "), PERSONA.entity, "sin «…» ni palabras perdidas");
  assert.strictEqual(el.e._flow.size, 12 * 96 / 72);
  // misma posición y ancho que les dio el diseñador
  ["n", "a", "e"].forEach((k) => { assert.strictEqual(el[k].x, 1); assert.strictEqual(el[k].width, 60); });
  assert.strictEqual(el.n.y, 10);
  // lo de abajo se corrió exactamente lo que no cupo; el orden se conserva y nada se monta
  assert.ok(el.a.y > 20 && el.a.y >= el.n.y + el.n.height - 0.01, "el apellido baja por debajo del nombre");
  assert.ok(el.e.y >= el.a.y + el.a.height - 0.01, "la empresa baja por debajo del apellido");
  assert.ok(el.q.y > 40 && el.q.y >= el.e.y + el.e.height - 0.01, "el QR se corre hacia abajo");
  assert.strictEqual(el.q.width, 24); assert.strictEqual(el.q.height, 24);
  const dq = el.q.y - 40;
  assert.ok(Math.abs((el.f.y - 90) - dq) < 0.01, "todo lo de abajo se corre lo mismo");
  assert.ok(r.height_mm > 100 && Math.abs(r.height_mm - (el.f.y + el.f.height)) < 0.02, "la escarapela se alarga hasta el último elemento");
  assert.ok(Math.abs(r.grown_mm - (r.height_mm - 100)) < 0.02);
  // la plantilla original no se toca (las posiciones del diseñador son del usuario)
  assert.strictEqual(tpl.elements[3].y, 40); assert.strictEqual(tpl.elements[0].height, 9);
}

// ---- si hay espacio libre debajo, lo usa primero y no corre nada (ni alarga)
{
  const tpl = vertical("grow");
  tpl.elements[3].y = 70;                                              // QR bien abajo: la empresa tiene espacio
  tpl.elements = tpl.elements.filter((e) => e.id !== "n" && e.id !== "a");
  const r = R.flowLayout(tpl, PERSONA, opts), el = byId(r);
  assert.ok(el.e._flow.lines.length >= 2);
  assert.strictEqual(el.q.y, 70); assert.strictEqual(el.f.y, 90);
  assert.strictEqual(r.height_mm, 100); assert.strictEqual(r.grown_mm, 0);
}

// ---- lo que cabe no se mueve
{
  const r = R.flowLayout(vertical("grow"), { first_name: "ANA", last_name: "RUIZ", entity: "ORUM" }, opts), el = byId(r);
  assert.strictEqual(r.height_mm, 100);
  assert.deepStrictEqual(r.elements.map((e) => [e.y, e.height]), vertical("grow").elements.map((e) => [e.y, e.height]));
  assert.deepStrictEqual(el.n._flow.lines, ["ANA"]);
}

// ---- un texto GIRADO no entra al acomodo (como antes)
{
  const tpl = vertical("grow"); tpl.elements[2].rotation = 90;
  const r = R.flowLayout(tpl, { first_name: "ANA", last_name: "", entity: PERSONA.entity }, opts);
  assert.strictEqual(byId(r).e._flow, undefined); assert.strictEqual(byId(r).q.y, 40);
}

// ---- horizontal: la escarapela NO se alarga (su alto va a lo ancho de la cinta); lo de abajo se corre solo hasta el borde y, si no alcanza, ese texto se achica
{
  const tpl = { width_mm: 100, height_mm: 58.9, text_overflow: "grow", elements: [
    { id: "n", type: "text_variable", variable: "first_name", x: 1, y: 5, width: 70, height: 10, rotation: 0, font_size: 22, font_weight: "bold" },
    { id: "e", type: "text_variable", variable: "entity", x: 1, y: 17, width: 70, height: 7, rotation: 0, font_size: 14 },
    { id: "q", type: "qr", variables: ["id"], x: 74, y: 5, width: 24, height: 24, rotation: 0 },
    { id: "f", type: "text_static", content: "ORUM", x: 1, y: 40, width: 70, height: 6, rotation: 0, font_size: 10 },
  ] };
  const r = R.flowLayout(tpl, PERSONA, opts), el = byId(r);
  assert.strictEqual(r.height_mm, 58.9); assert.strictEqual(r.grown_mm, 0);
  assert.ok(el.f.y + el.f.height <= 58.9 + 0.01, "lo de abajo no se sale del borde");
  assert.ok(el.e.y > 17, "la empresa se corre por debajo del nombre que creció");
  r.elements.forEach((e) => assert.ok((e.y || 0) + (e.height || 0) <= 58.9 + 0.01, `${e.id} dentro`));
  const huge = { ...tpl, elements: tpl.elements.map((e) => (e.id === "f" ? { ...e, y: 52 } : e)) };
  const r2 = R.flowLayout(huge, { first_name: "MARÍA DE LOS ÁNGELES RODRÍGUEZ VILLAMIZAR DE LA TORRE", entity: PERSONA.entity }, opts);
  assert.strictEqual(r2.height_mm, 58.9);
  r2.elements.forEach((e) => assert.ok((e.y || 0) + (e.height || 0) <= 58.9 + 0.02, `${e.id} dentro (r2)`));
}

// ---- renderBadge: con 'grow' alarga el contenedor y deja el alto final en data-height-mm (label-compose lo usa); con 'shrink' o sin campo, lo de siempre
{
  const fake = () => ({ style: {}, dataset: {}, children: [], attrs: {}, innerHTML: "", setAttribute(k, v) { this.attrs[k] = String(v); }, appendChild(c) { this.children.push(c); return c; }, getContext: () => null });
  global.document = { createElement: fake };
  const box = (tpl) => { const c = fake(); R.renderBadge(c, tpl, PERSONA, {}); return c; };
  const g = box(vertical("grow"));
  assert.ok(parseFloat(g.dataset.heightMm) > 100 && g.style.height === g.dataset.heightMm + "mm");
  const gq = g.children.find((d) => d.dataset.elId === "q");
  assert.ok(!gq.style.cssText.includes("top:40mm"), "el QR se dibuja corrido");
  const gn = g.children.find((d) => d.dataset.elId === "n");
  assert.ok(gn.children[0].textContent.split("\n").length >= 2 && !gn.children[0].textContent.includes("…"));
  for (const mode of ["shrink", undefined]) {                          // modo viejo intacto: misma caja, achica y corta con «…»
    const c = box(vertical(mode));
    assert.strictEqual(c.dataset.heightMm, "100"); assert.strictEqual(c.style.height, "100mm");
    assert.ok(c.children.find((d) => d.dataset.elId === "q").style.cssText.includes("top:40mm"), "el QR no se mueve");
    const e = c.children.find((d) => d.dataset.elId === "e");
    assert.ok(e.dataset.fit === "shrunk" || e.dataset.fit === "truncated", "la empresa se achica (y si no cabe, «…»)");
    const tiny = vertical(mode); Object.assign(tiny.elements[2], { width: 15, height: 3 }); Object.assign(tiny.elements[3], { x: 1, y: 34.5 });
    const t = box(tiny).children.find((d) => d.dataset.elId === "e");
    assert.strictEqual(t.dataset.fit, "truncated"); assert.ok(t.children[0].textContent.endsWith("…"));
  }
  delete global.document;
}

console.log("badge_text_flow_check: OK");
