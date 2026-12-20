/* La etiqueta COMPUESTA, una sola vez para todas las salidas (27-oct-2026). La impresión directa por USB (static/js/shared-print.js) y la ventana de impresión del navegador (templates/badge_print.html)
   parten del MISMO bitmap: la plantilla dibujada a 300 dpi, con el giro, el centrado en la cinta, el recorte y «invertir» que resuelve QLUsb (static/js/ql-usb.js) a partir de los valores de impresión
   (los del evento en Parámetros y lo que se ajustó en ⚙️ de este equipo). Así, cambiar el recorte, el margen o el giro cambia las dos salidas igual.
   Es el mismo código que antes vivía en shared-print.js (`renderTemplate` y `composeJob`), sin cambios en la composición: solo se movió aquí para compartirlo.

   - renderShot(stage, template, data, eventId): dibuja la plantilla con BadgeRender y la captura con html2canvas a 300 dpi.
   - composeBitmap(shot, tplW, tplH, p): {bitmap, tapeDots, height, layout, cropped, widthMm, heightMm} (bitmap: Uint8Array tapeDots × height, 1 = tinta).
   - pageSpec(out, mirror): la hoja del navegador para ese bitmap: mide EXACTAMENTE puntos × 25,4 / 300 mm, sin márgenes ni escalado (se centra a lo ancho porque la hoja es del ancho de la imagen). */
(function (root, factory) {
  var api = factory(root);
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.LabelCompose = api;
})(typeof window !== "undefined" ? window : this, function (root) {
  "use strict";
  var DPM = 300 / 25.4;                       // puntos por mm de la QL-800

  async function renderShot(stage, template, data, eventId, holderScale) {
    var BadgeRender = root.BadgeRender, doc = root.document;
    var holder = doc.createElement("div");
    stage.appendChild(holder);
    try {
      await BadgeRender.loadFonts(template);                         // la tipografía elegida ya cargada: la etiqueta impresa no cambia de letra
      BadgeRender.renderBadge(holder, template, data, { eventId: eventId });
      if (doc.fonts && doc.fonts.ready) await doc.fonts.ready;
      await Promise.all(Array.from(holder.querySelectorAll("img")).map(function (img) { return img.decode ? img.decode().catch(function () {}) : null; }));
      // con el ancho REAL (con decimales) de la caja: offsetWidth redondea a px enteros y la etiqueta salía 2-3 puntos más ancha y estirada (25-oct-2026)
      var box = holder.getBoundingClientRect();
      var shot = await root.html2canvas(holder, { width: box.width, height: box.height, scale: (template.width_mm * DPM) / box.width * (holderScale || 1), useCORS: true, backgroundColor: "#ffffff", logging: false });
      // 18-dic-2026, «Dar prioridad al texto»: la escarapela pudo alargarse (BadgeRender deja su alto final en data-height-mm). composeBitmap usa ese alto; el resto de la composición no cambia.
      var grownH = parseFloat(holder.dataset && holder.dataset.heightMm);
      if (grownH > 0 && Math.abs(grownH - template.height_mm) > 0.01) shot.gwHeightMm = grownH;
      return shot;
    } finally {
      holder.remove();
    }
  }

  /* De la plantilla ya dibujada (canvas a 300 dpi) al bitmap de la cinta: tamaño REAL (sin estirar al ancho de la cinta), giro, centrado, recorte e invertir. */
  function composeBitmap(shot, tplW, tplH, p) {
    var QLUsb = root.QLUsb;
    if (shot && shot.gwHeightMm > 0) tplH = shot.gwHeightMm;          // escarapela alargada por el texto (renderShot): su alto real; mismo giro, recorte, margen y tope de 96 mm
    var lay = QLUsb.layout(p, tplW, tplH);
    var w = Math.max(1, Math.round(tplW * DPM * lay.scale)), h = Math.max(1, Math.round(tplH * DPM * lay.scale));
    var canvas = root.document.createElement("canvas");
    canvas.width = w; canvas.height = h;
    var ctx = canvas.getContext("2d");
    ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, w, h);
    ctx.drawImage(shot, 0, 0, w, h);
    var bm = QLUsb.bitmapFromRGBA(ctx.getImageData(0, 0, w, h).data, w, h, 140, false);
    var prep = QLUsb.prepareBitmap(bm, w, h, p, lay);
    var tapeDots = QLUsb.MEDIA[p.tapeWidth].printable;
    return { bitmap: prep.bitmap, tapeDots: tapeDots, height: prep.height, layout: lay, cropped: prep.cropped, widthMm: tplW, heightMm: tplH };
  }

  /* Largo máximo de la etiqueta (29-oct-2026, problema C): la ventana de impresión del navegador (templates/badge_print.html, parámetro INAMOVIBLE MAX_IMG_H = 96) reduce proporcionalmente una
     etiqueta más larga y la deja centrada a lo ancho porque la impresora no imprime los últimos milímetros. El USB hacía otra cosa (mandaba todo el largo): una plantilla horizontal de 105 mm salía
     del celular más larga y con otro margen que del computador. `fitToPaper` aplica al camino USB la MISMA cuenta (misma fórmula: escala = min(1, 96 mm / alto), centrado a lo ancho); la prueba
     tests/js/label_paths_check.js comprueba que la constante coincida con la de la ventana de impresión. Etiquetas de hasta 96 mm (las de 100 mm de plantilla miden 95,08) no cambian. */
  var MAX_IMG_MM = 96;
  /* Tamaño relativo del USB (29-oct-2026): medido con la MISMA escarapela impresa por los dos caminos, la del USB sale ~8 % más grande que la de la ventana de Chrome en la Brother (el controlador
     de Windows no la imprime a 1:1). Se reduce el bitmap del USB por este factor para que las dos salgan del mismo tamaño; es la perilla de calibración (con la regla: nuevo = actual × medida Chrome / medida USB). */
  var USB_SCALE = 0.92;
  function fitToPaper(out, factor) {
    var scale = Math.min(factor || 1, (MAX_IMG_MM * DPM) / out.height);
    if (scale >= 1) return { bitmap: out.bitmap, width: out.tapeDots, height: out.height, scale: 1 };
    var W = out.tapeDots, H = out.height, nw = Math.max(1, Math.round(W * scale)), nh = Math.max(1, Math.round(H * scale));
    var dst = new Uint8Array(W * nh), off = Math.floor((W - nw) / 2);
    for (var y = 0; y < nh; y++) {
      var sy = Math.min(H - 1, Math.floor(y / scale));
      for (var x = 0; x < nw; x++) dst[y * W + off + x] = out.bitmap[sy * W + Math.min(W - 1, Math.floor(x / scale))];
    }
    return { bitmap: dst, width: W, height: nh, scale: scale };
  }

  /* El margen de avance (feedMm) lo agrega la impresora arriba y abajo SOLO por USB; en la ventana de Chrome no existe. Para que la etiqueta mida lo mismo por los dos caminos se le quita al bitmap
     esa cantidad de blanco al inicio y al final (nunca tinta): bitmap recortado + avance = el bitmap original. 29-oct-2026: el celular salía con más margen arriba (vertical) y más largo (horizontal). */
  /* Medido por Juan en la Brother (29-oct-2026, 3.ª ronda): VERTICAL el USB salía 1 mm más largo que Chrome y ese milímetro estaba en el margen de arriba → USB_LEAD_TRIM_MM;
     HORIZONTAL el USB salía de 9,5-9,6 cm y Chrome de 9,0 cm (más grande en proporción): el controlador de Windows encoge lo de Chrome (tope de 96 mm × ~0,935) → USB_SCALE_LANDSCAPE aplicado
     después del tope de 96 mm. Perillas de calibración: nuevo = actual × medida Chrome / medida USB. */
  var USB_LEAD_TRIM_MM = 1, USB_SCALE_LANDSCAPE = 0.935;
  function usbFit(out) {
    var landscape = out.layout && (out.layout.rotation === 90 || out.layout.rotation === 270);
    if (!landscape) return fitToPaper(out, USB_SCALE);
    var f = fitToPaper(out, 1), s = fitToPaper({ bitmap: f.bitmap, tapeDots: out.tapeDots, height: f.height }, USB_SCALE_LANDSCAPE);
    return { bitmap: s.bitmap, width: s.width, height: s.height, scale: f.scale * s.scale };
  }
  function trimBlankEnds(out, leadDots, tailDots) {
    var W = out.width || out.tapeDots, H = out.height, bm = out.bitmap, first = -1, last = -1, y, x;
    for (y = 0; y < H && first < 0; y++) for (x = 0; x < W; x++) if (bm[y * W + x]) { first = y; break; }
    if (first < 0) return { bitmap: bm, height: H };
    for (y = H - 1; y > first && last < 0; y--) for (x = 0; x < W; x++) if (bm[y * W + x]) { last = y; break; }
    if (last < 0) last = first;
    var from = Math.min(Math.max(0, Math.round(leadDots)), first), to = H - Math.min(Math.max(0, Math.round(tailDots)), H - 1 - last);
    return from === 0 && to === H ? { bitmap: bm, height: H } : { bitmap: bm.subarray(from * W, to * W), height: to - from };
  }

  function round2(n) { return Math.round(n * 100) / 100; }
  function pageSpec(out) {
    var w = round2(out.tapeDots / DPM), h = round2(out.height / DPM);
    return { pageWidthMm: w, pageHeightMm: h, imageWidthMm: w, imageHeightMm: h, pageCss: "@page { size: " + w + "mm " + h + "mm; margin: 0 }" };
  }

  /* El bitmap como imagen PNG en blanco y negro (`mirror`: reflejar a lo ancho, el «Espejo» elegido a propósito). */
  function bitmapToDataUrl(bitmap, width, height, mirror) {
    var canvas = root.document.createElement("canvas");
    canvas.width = width; canvas.height = height;
    var ctx = canvas.getContext("2d"), img = ctx.createImageData(width, height);
    for (var y = 0; y < height; y++) {
      for (var x = 0; x < width; x++) {
        var v = bitmap[y * width + (mirror ? width - 1 - x : x)] ? 0 : 255, i = (y * width + x) * 4;
        img.data[i] = v; img.data[i + 1] = v; img.data[i + 2] = v; img.data[i + 3] = 255;
      }
    }
    ctx.putImageData(img, 0, 0);
    return canvas.toDataURL("image/png");
  }

  return { DPM: DPM, MAX_IMG_MM: MAX_IMG_MM, USB_SCALE: USB_SCALE, USB_SCALE_LANDSCAPE: USB_SCALE_LANDSCAPE, USB_LEAD_TRIM_MM: USB_LEAD_TRIM_MM, usbFit: usbFit, renderShot: renderShot, composeBitmap: composeBitmap, fitToPaper: fitToPaper, trimBlankEnds: trimBlankEnds, pageSpec: pageSpec, bitmapToDataUrl: bitmapToDataUrl };
});
