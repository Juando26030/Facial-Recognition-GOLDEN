// «Dar prioridad al texto» (18-dic-2026): una escarapela que se alargó por el texto se compone con su alto REAL (renderShot deja `gwHeightMm` en la captura) y luego pasa por las MISMAS reglas
// físicas de siempre (giro, recorte, tope de 96 mm de label-compose.fitToPaper). Sin `gwHeightMm` nada cambia. Se corre con: node tests/js/label_grow_check.js
const assert = require("assert");
const QL = require("../../static/js/ql-usb.js");
global.QLUsb = QL;
class Canvas {
  constructor() { this.width = 0; this.height = 0; this.rgba = null; }
  getContext() {
    const self = this;
    return {
      set fillStyle(v) { this._f = v; },
      fillRect() { self.rgba = new Uint8ClampedArray(self.width * self.height * 4).fill(255); },
      drawImage(shot, dx, dy, w, h) { for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { const sx = Math.floor(x * shot.width / w), sy = Math.floor(y * shot.height / h), i = (y * w + x) * 4, j = (sy * shot.width + sx) * 4; for (let k = 0; k < 4; k++) self.rgba[i + k] = shot.rgba[j + k]; } },
      getImageData() { return { data: self.rgba }; },
    };
  }
}
global.window = global;
global.document = { createElement: () => new Canvas() };
const LC = require("../../static/js/label-compose.js");
const DPM = 300 / 25.4;
function shotOf(tplW, tplH, ink) {
  const w = Math.round(tplW * DPM), h = Math.round(tplH * DPM), rgba = new Uint8ClampedArray(w * h * 4).fill(255);
  for (let y = Math.round(ink.y * DPM); y < Math.round((ink.y + ink.h) * DPM); y++) for (let x = Math.round(ink.x * DPM); x < Math.round((ink.x + ink.w) * DPM); x++) { const i = (y * w + x) * 4; rgba[i] = rgba[i + 1] = rgba[i + 2] = 0; }
  return { width: w, height: h, rgba };
}
const p = Object.assign({}, QL.PREF_DEFAULTS, { crop: false });
const ink = { x: 2, y: 2, w: 58, h: 124 };

// la plantilla mide 100 mm pero el texto la alargó a 128: se compone igual que una de 128 mm (sin aplastar la imagen)
const grown = Object.assign(shotOf(62, 128, ink), { gwHeightMm: 128 });
const a = LC.composeBitmap(grown, 62, 100, p), b = LC.composeBitmap(shotOf(62, 128, ink), 62, 128, p);
assert.strictEqual(a.heightMm, 128); assert.strictEqual(a.height, b.height);
assert.deepStrictEqual(Array.from(a.bitmap), Array.from(b.bitmap));
// y el tope físico de siempre: más de 96 mm se reduce proporcionalmente (misma cuenta que la ventana de impresión)
const f = LC.fitToPaper(a);
assert.ok(f.scale < 1 && Math.abs(f.height / DPM - LC.MAX_IMG_MM) < 0.5);
// sin el dato, lo de siempre (el alto que dice quien llama)
const plain = LC.composeBitmap(shotOf(62, 100, { x: 2, y: 2, w: 58, h: 90 }), 62, 100, p);
assert.strictEqual(plain.heightMm, 100);
console.log("label_grow_check: OK");
