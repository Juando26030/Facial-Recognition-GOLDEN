/* QR como método de registro (Sprint 4): NO es un módulo aparte, es otra forma de entregar la cédula en el
   Registro, el Control de Áreas y el Control de Inventario. Dos piezas compartidas:

   QrCode.parse(texto)  -> { cedula, nombres, apellidos, isQr } (o null si el texto está vacío)
     Contenido de los QR propios (escarapela impresa / digital): las variables del elemento `qr` unidas por `|`
     (ver renderQr en badge-render.js). Por defecto solo la cédula ("1016100329"); también puede venir
     "cédula|nombre|apellido". La cédula es el primer trozo numérico (4+ dígitos, con o sin puntos); si ninguno lo
     es, el primero. El resto se toma como nombre para la búsqueda por nombre (igual que con la cédula vieja).
     `isQr` = true solo cuando trae `|` (un ID suelto no se distingue de una cédula escrita a mano).

   QrScanner.open({ title, onCode(texto, formato), cooldownMs, formats, modes, onCedula })
     `formats` (por defecto solo QR; el Registro pide también 'pdf417'). (19-nov-2026: se retiró «Foto del reverso (cédula nueva)»: no funcionó; la cédula nueva se lee con el modo 'new' —desde el 24-nov-2026 con foto guiada, ver abajo—.)
     `modes` (opcional, p. ej. ['old','new','qr']; con UN solo modo, ['qr'], es la misma ventana nueva sin selector: Inventario, Almacén y Expositores): la ventana muestra un selector «Cédula vieja · Cédula nueva · QR» y se prepara para lo que se elija (el Registro lo usa). 'qr' = el comportamiento de siempre (onCode);
     'old' = código de barras PDF417 de la cédula vieja y 'new' = las 3 líneas de la cédula nueva: ambos con los lectores de static/js/cedula-readers.js (se cargan al elegirlos) y entregan `onCedula(datos, 'old'|'new')`
     con { cedula, nombre1, nombre2, apellido1, apellido2, nacimiento, … }. Sin `modes` todo funciona exactamente como antes.
     24-nov-2026: la CÉDULA ya no se lee cuadro a cuadro en vivo (a veces tardaba o fallaba). Misma ventana y mismo recuadro guía, con el botón «Tomar foto»: se toma una foto en la mayor
     resolución posible y esa foto se decodifica (static/js/cedula-foto.js, CedulaFoto.attach). El QR sigue EXACTAMENTE igual, en vivo.
     Abre la cámara del dispositivo (celular, tablet o computador) y lee QR en vivo. Usa BarcodeDetector si el
     navegador lo tiene (Chrome/Edge/Android) y, si no, jsQR (copia propia en /static/vendor/jsqr, se carga bajo demanda). Se queda abierto para
     escanear varias personas seguidas; ignora el mismo código durante `cooldownMs` (3 s por defecto). */
(function () {
  const NUMERIC_ID = /^\d[\d.\s-]{2,}\d$/;

  /* Fase 10 (C): el QR de la escarapela / credencial digital / Wallet ahora es una vCard (static/js/vcard.js) con el código de siempre en NOTE; se acepta ese formato y el anterior.
     unwrap() saca el código de la vCard de Golden y deja IGUAL cualquier otro texto. */
  function vc() { return (typeof module !== 'undefined' && typeof require === 'function') ? require('./vcard.js') : (typeof window !== 'undefined' ? window.GWVcard : null); }
  function unwrap(raw) { const v = vc(); return v ? v.unwrap(raw) : String(raw == null ? '' : raw); }

  /* Lector de mano (teclado): una vCard llega como VARIAS líneas, cada una con su Enter. collect(línea) devuelve null mientras la vCard no termina (quien llama no hace nada) y, al completarse,
     el texto completo; cualquier otra lectura se devuelve tal cual. */
  /* 18-dic-2026 (foto de Juan David en Control de zonas): con el teclado en español el lector escribe «BEGINÑVCARD» / «ENDÑVCARD» (o «beginñvcard» con Bloq Mayús) y a veces
     la primera línea se pierde: se junta también lo que llega deformado y cualquier pedazo que PAREZCA de una vCard (GWVcard.looksLikeCard), hasta END o 5 s sin líneas. */
  let vcBuf = null, vcAt = 0;
  const BEGIN_LINE = /^BEGIN[:;\u00d1\u00f1]VCARD$/i, END_LINE = /END[:;\u00d1\u00f1]VCARD$/i;
  function collect(line) {
    const t = String(line == null ? '' : line).trim();
    const now = Date.now();
    if (vcBuf !== null && now - vcAt > 5000) vcBuf = null;           // quedó a medias: se descarta
    if (vcBuf === null) {
      if (/^END[:;\u00d1\u00f1]VCARD$/i.test(t)) return null;          // el final de una vCard cuyo código ya se leyó (o que llegó a pedazos): nada que buscar
      const v = vc();
      const fragment = !BEGIN_LINE.test(t) && v && v.looksLikeCard && !END_LINE.test(t) && !/^\s*(?:BEGIN|MECARD)/i.test(t) && v.looksLikeCard(t) && !v.codeOf(t)
        && (t.match(/(?:VERSION|FN|ORG|TEL|EMAIL|NOTE|TITLE|CATEGORIES|X['\-]GW)[:;\u00d1\u00f1]/gi) || []).length < 2;          // con 2+ campos es la lectura ENTERA (sin saltos), no una línea
      if (!BEGIN_LINE.test(t) && !fragment) return t;
      vcBuf = [];
    }
    vcAt = now;
    if (t) vcBuf.push(t);
    if (END_LINE.test(t)) { const full = vcBuf.join('\n'); vcBuf = null; return full; }
    return null;
  }
  /* Lo leído es un QR de CONTACTO sin el código de la persona (deformado o a pedazos): quien lo lee muestra este aviso en vez de buscar por un nombre deformado. */
  const NO_CODE_MSG = 'Este QR es de contacto y no trae el código de la persona; escanea otro o búscala por cédula.';
  function contactNoCode(raw) { const v = vc(); return !!(v && v.contactNoCode && v.contactNoCode(raw)); }

  function parse(raw) {
    const text = unwrap(raw).trim();
    if (!text) return null;
    if (!text.includes('|')) return { cedula: text, nombres: '', apellidos: '', isQr: false };
    const parts = text.split('|').map((p) => p.trim()).filter(Boolean);
    if (!parts.length) return null;
    let idx = parts.findIndex((p) => NUMERIC_ID.test(p) && p.replace(/\D/g, '').length >= 4);
    if (idx < 0) idx = 0;
    const cedula = parts[idx].replace(/[.\s]/g, '');
    const names = parts.filter((_, i) => i !== idx);
    const nombres = names.length > 1 ? names[0] : names.join(' ');
    const apellidos = names.length > 1 ? names.slice(1).join(' ') : '';
    return { cedula, nombres, apellidos, isQr: true };
  }

  /* Cédula colombiana con código de barras PDF417 (la de la foto, con huella y código al reverso): la cámara entrega el contenido SIN CIFRAR en campos de ancho fijo (los vacíos, con caracteres nulos):
       0-48 encabezado («PubDSK_1»…) · 48-58 cédula · 58-81 1.er apellido · 81-104 2.º apellido · 104-127 1.er nombre · 127-150 2.º nombre · 151 sexo · 152-160 nacimiento AAAAMMDD.
     Devuelve { cedula, nombres, apellidos, nacimiento } o null si no tiene esa forma (entonces sigue el camino de siempre: CSV del lector de mano o el primer número de la cédula). */
  function parsePdf417Cedula(raw) {
    const t = String(raw == null ? '' : raw);
    if (t.length < 150) return null;
    const cut = (a, b) => t.slice(a, b).replace(/[^A-Za-z\u00c0-\u00ff ]/g, ' ').replace(/\s+/g, ' ').trim();
    const num = t.slice(48, 58).replace(/\D/g, '').replace(/^0+/, '');
    if (num.length < 4 || num.length > 10 || t.slice(48, 58).replace(/[\d\0 ]/g, '') !== '') return null;
    const a1 = cut(58, 81), a2 = cut(81, 104), n1 = cut(104, 127), n2 = cut(127, 150);
    if (!a1 && !n1) return null;
    const birth = t.slice(152, 160);
    return { cedula: num, nombres: [n1, n2].filter(Boolean).join(' '), apellidos: [a1, a2].filter(Boolean).join(' '), nacimiento: /^\d{8}$/.test(birth) ? birth : '' };
  }


  /* Un solo «Escanear»: la cámara lee QR y, si el navegador lo permite (BarcodeDetector), también el PDF417 de la cédula colombiana. classify() decide qué se leyó:
       { kind: 'qr', cedula, nombres, apellidos }      QR propio (escarapela): trae `|`.
       { kind: 'cedula', cedula, nombres, apellidos }  PDF417 de la cédula (CSV del lector viejo «cédula,nombres,apellidos») o un número suelto de cédula.
       null                                            nada utilizable.
     `format` es el que informa el detector ('qr_code' | 'pdf417'); jsQR (sin detector) solo lee QR. */
  function classify(raw, format, parseOld) {
    const fixed = format === 'pdf417' || String(raw == null ? '' : raw).length >= 150 ? parsePdf417Cedula(raw) : null;
    if (fixed) return { kind: 'cedula', cedula: fixed.cedula, nombres: fixed.nombres, apellidos: fixed.apellidos };
    const text = unwrap(raw).trim();
    if (!text) return null;
    const q = parse(text);
    if (q && q.isQr) return { kind: 'qr', cedula: q.cedula, nombres: q.nombres, apellidos: q.apellidos };
    const old = parseOld ? parseOld(text) : null;
    if (old) return { kind: 'cedula', cedula: old.cedula, nombres: old.nombres, apellidos: old.apellidos };
    const plain = text.replace(/[.\s]/g, '');
    if (/^\d{4,12}$/.test(plain)) return { kind: format === 'pdf417' ? 'cedula' : 'qr', cedula: plain, nombres: '', apellidos: '' };
    if (format === 'pdf417') {                                   // PDF417 con bytes de más: el primer número de 6 a 10 dígitos es la cédula
      const m = text.match(/(?:^|\D)(\d{6,10})(?!\d)/);
      if (m) return { kind: 'cedula', cedula: m[1], nombres: '', apellidos: '' };
    }
    return format === 'pdf417' ? null : { kind: 'qr', cedula: q ? q.cedula : plain, nombres: '', apellidos: '' };
  }

  /* QR DINÁMICO de la credencial digital (Fase 8, app/dynamic_qr.py): «gwq1.<id>.<ventana>.<firma>» (cambia cada 30 s) o «gwq1s.<id>.<firma>» (el del pase de Wallet). No trae la cédula: el SERVIDOR valida firma y vigencia
     y devuelve la persona. `resolveDynamic(texto, eventId)` devuelve el mismo texto si NO es dinámico y, si lo es, «cédula|nombres|apellidos» (el formato del QR de la escarapela, así el resto del flujo no cambia).
     Rechaza con Error(mensaje en español) si el código es inválido, vencido o de otro evento. */
  const DYNAMIC_RE = /^gwq1s?\.\d{1,12}(?:\.\d{1,12})?\.[0-9a-f]{20}$/i;
  /* 18-dic-2026: la escarapela IMPRESA con QR de contacto ya no lleva la cédula: en la vCard/MECARD va «gwt.<id>.<firma>» y en el modo enlace la ruta corta …/t/<id>.<firma>
     (app/dynamic_qr.make_tag). Lo resuelve el servidor igual que el dinámico (mismo /api/qr/resolve). El enlace se reconoce aunque un lector con teclado en español cambie «:» y «/». */
  const TAG_RE = /^gwt\.\d{1,12}\.(?:[0-9a-z]{12})?$/i;          // firma vacía «gwt.<id>.» = escarapela impresa SIN RED (kiosk-sw.js): solo ubica a la persona
  const TAG_URL_RE = /^https?[:\u00d1\u00f1][\/\-]{2}\S*?[\/\-]t[\/\-]\d{1,12}\.[0-9a-z]{12}\/?$/i;
  function isTag(raw) { const t = unwrap(raw).trim(); return TAG_RE.test(t) || TAG_URL_RE.test(t); }
  function isDynamic(raw) { return DYNAMIC_RE.test(unwrap(raw).trim()) || isTag(raw); }
  /* 18-dic-2026: SIN RED el código de la escarapela impresa se busca en la copia completa del dispositivo (contingency.js › peopleLoad) por el id de la inscripción (`att_id` de las
     filas del directorio). Sin red no se comprueba la firma (antes la cédula iba sin firma); con red manda el servidor. Devuelve «cédula|nombres|apellidos», como el servidor. */
  function tagAttId(text) {
    const t = String(text == null ? '' : text).trim();
    const m = TAG_RE.test(t) ? t.match(/^gwt\.(\d{1,12})\./i) : (TAG_URL_RE.test(t) ? t.match(/[\/\-]t[\/\-](\d{1,12})\.[0-9a-z]{12}\/?$/i) : null);
    return m ? m[1] : null;
  }
  function gcInstance() { const r = typeof window !== 'undefined' ? window : globalThis; return r.GoldenContingency && r.GoldenContingency.instance; }
  function contingencyActive() { const g = gcInstance(); try { return !!(g && g.active && g.active()); } catch (e) { return false; } }
  async function resolveTagLocal(attId) {
    const g = gcInstance();
    let rows = null;
    if (g) { try { await g.ready; } catch (e) { /* sin copia */ } try { rows = g.supported !== false && g.peopleLoad ? await g.peopleLoad() : null; } catch (e) { rows = null; } }
    const u = Array.isArray(rows) ? rows.find((r) => r && r.att_id != null && String(r.att_id) === String(attId)) : null;
    if (!u) throw new Error('Sin conexión y esta persona no está en la copia de este dispositivo. Escribe su cédula o búscala por su nombre.');
    return [u.id, u.first_name, u.last_name].map((x) => String(x == null ? '' : x).replace(/\|/g, ' ').trim()).join('|');
  }
  async function resolveDynamic(raw, eventId, purpose) {          // purpose: 'entry' (por defecto) | 'area' | 'inventory' — el código estático del pase de Wallet solo vale en la entrada
    const text = unwrap(raw).trim();
    if (!isDynamic(text)) return unwrap(raw);
    const attId = tagAttId(text);
    if (attId && contingencyActive()) return resolveTagLocal(attId);          // contingencia sin red: la copia local del dispositivo
    let res;
    try { res = await fetch('/api/qr/resolve', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text, event_id: eventId == null ? window.EVENT_ID : eventId, purpose: purpose || 'entry' }) }); }
    catch (e) {
      if (attId) return resolveTagLocal(attId);
      throw new Error('Sin conexión: este QR se valida con internet. Escribe la cédula de la persona o búscala por su nombre.');
    }
    let data = await res.json().catch(() => ({}));
    if (!res.ok && res.status === 400 && attId && !/\.$/.test(text) && TAG_RE.test(text)) {          // 18-dic-2026: firma deformada por el lector: se ubica por el id en ESTE evento, como la impresa sin red
      try { res = await fetch('/api/qr/resolve', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: 'gwt.' + attId + '.', event_id: eventId == null ? window.EVENT_ID : eventId, purpose: purpose || 'entry' }) }); data = await res.json().catch(() => ({})); }
      catch (e) { return resolveTagLocal(attId); }
    }
    if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'No se pudo validar el código');
    return [data.cedula, data.first_name, data.last_name].map((x) => String(x == null ? '' : x).replace(/\|/g, ' ').trim()).join('|');
  }

  // Copia PROPIA de jsQR (static/vendor/jsqr, Apache-2.0): sin CDN, así el escáner de QR por cámara también funciona sin red (el service worker del quiosco la guarda en la primera visita).
  const JSQR_URL = '/static/vendor/jsqr/jsQR.js?v=1.4.0';
  let jsQrPromise = null;
  function loadJsQr() {
    if (window.jsQR) return Promise.resolve(window.jsQR);
    if (!jsQrPromise) {
      jsQrPromise = new Promise((resolve, reject) => {
        const s = document.createElement('script');
        s.src = JSQR_URL;
        s.onload = () => resolve(window.jsQR);
        s.onerror = () => reject(new Error('No se pudo cargar el lector de QR'));
        document.head.appendChild(s);
      });
    }
    return jsQrPromise;
  }

  // Lectores de cédula (vieja: PDF417 · nueva: las 3 líneas): archivo generado desde la página de prueba (scripts/build_cedula_readers.py); se carga solo si el operador elige uno de esos modos.
  const READERS_URL = '/static/js/cedula-readers.js?v=5';
  const FOTO_URL = '/static/js/cedula-foto.js?v=9';               // cámara con guía + foto en alta resolución para la cédula (24-nov-2026)
  const MODE_KEY = 'gw_scan_mode';
  let readersPromise = null, fotoPromise = null;
  function loadFoto() {
    if (window.CedulaFoto) return Promise.resolve(window.CedulaFoto);
    if (!fotoPromise) {
      fotoPromise = new Promise((resolve, reject) => {
        const s = document.createElement('script');
        s.src = FOTO_URL;
        s.onload = () => resolve(window.CedulaFoto);
        s.onerror = () => { fotoPromise = null; reject(new Error('No se pudo cargar el lector de cédulas (sin conexión).')); };
        document.head.appendChild(s);
      });
    }
    return fotoPromise;
  }
  function loadReaders() {
    if (window.CedulaReaders) return Promise.resolve(window.CedulaReaders);
    if (window.CEDULA_VENDOR === undefined) window.CEDULA_VENDOR = '/static/vendor/cedula';        // copia propia de zxing/tesseract si se generó (scripts/vendor_cedula_readers.sh); si no, los lectores usan el CDN
    if (!readersPromise) {
      readersPromise = new Promise((resolve, reject) => {
        const s = document.createElement('script');
        s.src = READERS_URL;
        s.onload = () => resolve(window.CedulaReaders);
        s.onerror = () => { readersPromise = null; reject(new Error('No se pudo cargar el lector de cédulas (sin conexión).')); };
        document.head.appendChild(s);
      });
    }
    return readersPromise;
  }

  /* Precarga en reposo (19-nov-2026): abrir el escáner trababa la página porque en ESE momento se bajaba y compilaba el lector de la cédula vieja (zxing-wasm). Si el último modo
     usado fue una cédula, se deja listo cuando la página está quieta (unos segundos después de cargar). Con QR no se precarga nada (no lo necesita). */
  let warmPromise = null;
  function warm() {
    let m = null; try { m = localStorage.getItem(MODE_KEY); } catch (e) { /* sin almacenamiento */ }
    if ((m !== 'old' && m !== 'new') || warmPromise) return;
    const run = () => {
      warmPromise = Promise.all([loadReaders(), loadFoto()]).then(([R]) => (m === 'old' ? new R.CedulaScanner({}).init() : null)).catch(() => { warmPromise = null; });
    };
    const idle = window.requestIdleCallback ? (f) => window.requestIdleCallback(f, { timeout: 8000 }) : (f) => setTimeout(f, 1500);
    setTimeout(() => idle(run), 3000);
  }

  function open(opts) {
    opts = opts || {};
    const onCode = opts.onCode || function () {};
    const cooldown = opts.cooldownMs || 3000;

    const overlay = document.createElement('div');
    overlay.className = 'gw-modal-backdrop gw-modal-backdrop--top'; overlay.setAttribute('data-open', 'true');
    overlay.setAttribute('role', 'dialog'); overlay.setAttribute('aria-modal', 'true'); overlay.setAttribute('aria-label', opts.title || 'Escanear código QR');
    const box = document.createElement('div');
    box.className = 'gw-modal gw-modal--dialog gw-cam';
    const MODE_LABEL = { old: 'Cédula vieja', new: 'Cédula nueva', qr: 'QR' };
    const modes = Array.isArray(opts.modes) ? opts.modes.filter((m) => MODE_LABEL[m]) : [];
    const modesHtml = modes.length > 1 ? `<div class="gw-segment gw-cam__modes" role="group" aria-label="¿Qué vas a escanear?">${modes.map((m) => `<button type="button" class="gw-segment__opt" data-mode="${m}" aria-pressed="false">${MODE_LABEL[m]}</button>`).join('')}</div><canvas hidden></canvas>` : (modes.length ? '<canvas hidden></canvas>' : '');
    const videoHtml = modes.length ? '<div class="gw-cam__stage"><video class="gw-cam__video" autoplay playsinline muted aria-label="Vista de la cámara"></video><canvas class="gw-cam__overlay" aria-hidden="true"></canvas>'
        + (modes.some((m) => m !== 'qr') ? '<button type="button" class="gw-btn gw-btn--primary gw-btn--block gw-cam__shoot" hidden>Tomar foto</button>' : '') + '</div>'
      : '<div class="gw-cam__stage"><video class="gw-cam__video" autoplay playsinline muted aria-label="Vista de la cámara"></video></div><canvas hidden></canvas>';
    box.innerHTML = `
      <div class="gw-modal__head"><h2 class="gw-modal__title"></h2></div>
      <div class="gw-modal__body">
        ${modesHtml}
        ${videoHtml}
        <p class="gw-cam__status qr-status" role="status" aria-live="polite">Apunta la cámara al código QR.</p>
      </div>
      <div class="gw-modal__foot">
        <button type="button" class="gw-btn gw-btn--secondary qr-close">Cerrar</button>
      </div>`;
    box.querySelector('.gw-modal__title').textContent = opts.title || 'Escanear código QR';
    overlay.appendChild(box);
    document.body.appendChild(overlay);

    if (opts.formats && opts.formats.includes('pdf417')) box.querySelector('.qr-status').textContent = 'Apunta la cámara al código QR o al código de barras del reverso de la cédula.';
    const video = box.querySelector('video');
    const canvas = box.querySelector('canvas');
    const status = box.querySelector('.qr-status');
    const overlayCv = box.querySelector('.gw-cam__overlay');
    const shootBtn = box.querySelector('.gw-cam__shoot');
    let stream = null, stopped = false, last = { text: '', at: 0 }, loopId = 0, epoch = 0, reader = null, mode = null;
    const qrMsg = () => (opts.formats && opts.formats.includes('pdf417') ? 'Apunta la cámara al código QR o al código de barras del reverso de la cédula.' : 'Apunta la cámara al código QR.') + ' Si el QR es pequeño, ponlo dentro del recuadro, a unos 15 cm.';
    status.textContent = qrMsg();

    function stopQr() {
      loopId++; if (stream) { stream.getTracks().forEach((t) => t.stop()); stream = null; }
      if (zoomUi) { zoomUi.remove(); zoomUi = null; }
    }
    function stopReader() {
      if (reader) { try { reader.stop(); } catch (e) { /* ya detenido */ } reader = null; }
      if (shootBtn) shootBtn.hidden = true;
      if (overlayCv) overlayCv.getContext('2d').clearRect(0, 0, overlayCv.width, overlayCv.height);
    }
    function close() {
      stopped = true; epoch++;
      stopQr(); stopReader();
      overlay.remove();
    }
    box.querySelector('.qr-close').addEventListener('click', close);
    overlay.addEventListener('click', (e) => { if (e.target === overlay) close(); });

    function emit(text, format) {
      const now = Date.now();
      if (text === last.text && now - last.at < cooldown) return;
      last = { text, at: now };
      status.textContent = 'Código leído.';                      // sin eco del contenido: puede traer una cédula
      onCode(unwrap(text), format);                              // una vCard de Golden entrega el código de adentro; todo lo demás, igual
    }
    /* 26-nov-2026 (Juan David): el QR oficial mide 1 × 1 cm y la cámara no lo leía (el lector 2D sí). Causas: la cámara abría en su resolución por defecto
       (casi siempre 640×480: un QR de 1 cm quedaba de pocos píxeles), sin enfoque continuo ni zoom (de cerca muchas cámaras no enfocan) y siempre se analizaba
       el cuadro completo. Ahora: cámara en alta resolución, enfoque continuo, zoom (automático 2× donde la cámara lo permite, con «Acercar» para ajustarlo) y,
       cuadro de por medio, además del cuadro completo se analiza el CENTRO ampliado (el recuadro guía), que es donde se pone el QR pequeño. */
    const AIM = 0.5;                                              // lado del recuadro central (fracción del lado corto del video)
    let zoomUi = null;
    async function tuneCamera(track) {
      if (!track || !track.getCapabilities) return;
      let caps = {};
      try { caps = track.getCapabilities() || {}; } catch (e) { return; }
      const adv = {};
      if (Array.isArray(caps.focusMode) && caps.focusMode.includes('continuous')) adv.focusMode = 'continuous';
      const z = caps.zoom && caps.zoom.max > (caps.zoom.min || 1) ? caps.zoom : null;
      if (z) adv.zoom = Math.min(z.max, Math.max(z.min || 1, 2));
      if (Object.keys(adv).length) { try { await track.applyConstraints({ advanced: [adv] }); } catch (e) { /* la cámara no lo acepta: sigue igual */ } }
      if (z && !zoomUi && video.parentElement) {          // «Acercar»: para el QR pequeño, más zoom y la cámara un poco más lejos (así sí enfoca)
        zoomUi = document.createElement('label'); zoomUi.className = 'gw-cam__zoom';
        zoomUi.innerHTML = '<span>Acercar</span><input type="range" aria-label="Acercar la cámara">';
        const r = zoomUi.querySelector('input');
        r.min = String(z.min || 1); r.max = String(Math.min(z.max, 8)); r.step = String(z.step || 0.1); r.value = String(adv.zoom || z.min || 1);
        r.addEventListener('input', () => { const t = stream && stream.getVideoTracks()[0]; if (t) t.applyConstraints({ advanced: [{ zoom: Number(r.value) }] }).catch(() => {}); });
        video.parentElement.appendChild(zoomUi);
      }
    }
    async function start() {
      const id = ++loopId;
      let s;
      try {
        s = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment', width: { ideal: 1920 }, height: { ideal: 1080 } } });          // alta resolución: el QR de 1 cm necesita píxeles
      } catch (e) {
        try { s = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } }); } catch (e2) { s = null; }
        if (!s) {
          status.classList.add('gw-cam__status--err');
          status.textContent = 'No se pudo acceder a la cámara — revisa los permisos del navegador (la cámara solo funciona en una página segura, https).';
          return;
        }
      }
      if (stopped || id !== loopId) { s.getTracks().forEach((t) => t.stop()); return; }       // se cerró o se cambió de modo mientras se pedía el permiso
      stream = s;
      video.srcObject = stream;
      tuneCamera(stream.getVideoTracks()[0]);
      let detector = null;
      if ('BarcodeDetector' in window) {
        try {
          let formats = opts.formats || ['qr_code'];
          if (BarcodeDetector.getSupportedFormats) { const ok = await BarcodeDetector.getSupportedFormats(); formats = formats.filter((f) => ok.includes(f)); }
          detector = formats.length ? new BarcodeDetector({ formats }) : null;
        } catch (e) { detector = null; }
      }
      const jsQR = detector ? null : await loadJsQr().catch(() => null);
      if (stopped || id !== loopId) return;
      if (!detector && !jsQR) { status.classList.add('gw-cam__status--err'); status.textContent = 'No se pudo cargar el lector de QR (sin internet). Usa el lector de mano o escribe la cédula.'; return; }
      const ctx = canvas.getContext('2d', { willReadFrequently: true });
      const crop = document.createElement('canvas'), cctx = crop.getContext('2d', { willReadFrequently: true });
      let pass = 0;
      /* El centro del video (el recuadro guía), ampliado: un QR de 1 cm ocupa ahí mucho más de la imagen que se analiza. */
      function center() {
        const vw = video.videoWidth, vh = video.videoHeight, side = Math.round(Math.min(vw, vh) * AIM);
        const out = Math.min(1000, Math.max(side, Math.round(side * 1.6)));
        crop.width = out; crop.height = out;
        cctx.imageSmoothingEnabled = false;
        cctx.drawImage(video, Math.round((vw - side) / 2), Math.round((vh - side) / 2), side, side, 0, 0, out, out);
        return crop;
      }
      function readJs(cv, c2) {
        const img = c2.getImageData(0, 0, cv.width, cv.height);
        return jsQR(img.data, img.width, img.height, { inversionAttempts: 'dontInvert' });
      }

      async function tick() {
        if (stopped || id !== loopId) return;
        if (video.videoWidth) {
          pass++;
          try {
            if (detector) {
              let codes = await detector.detect(video);
              if (!codes.length && pass % 2 === 0) codes = await detector.detect(center());
              if (codes.length) emit(codes[0].rawValue, codes[0].format);
            } else if (pass % 2 === 0) {
              const code = readJs(center(), cctx);
              if (code && code.data) emit(code.data, 'qr_code');
            } else {
              const k = Math.min(1, 1280 / video.videoWidth);          // el cuadro completo, a lo sumo 1280 de ancho (jsQR en un iPhone)
              canvas.width = Math.round(video.videoWidth * k); canvas.height = Math.round(video.videoHeight * k);
              ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
              const code = readJs(canvas, ctx);
              if (code && code.data) emit(code.data, 'qr_code');
            }
          } catch (e) { /* un cuadro que no se pudo leer: sigue con el siguiente */ }
        }
        setTimeout(tick, 150);
      }
      tick();
    }

    /* ---- Cédula vieja / nueva (solo con `modes`): cámara con el recuadro guía y «Tomar foto» (static/js/cedula-foto.js); la foto se lee con static/js/cedula-readers.js ---- */
    function failStatus(msg) { status.classList.add('gw-cam__status--err'); status.textContent = msg; }
    function onCedulaRead(d, kind, my) {
      if (stopped || my !== epoch) return;
      status.classList.remove('gw-cam__status--err');
      status.textContent = 'Cédula leída.';                       // sin eco del contenido: es un dato personal
      try { if (opts.onCedula) opts.onCedula(d, kind); } catch (e) { console.error(e); }
    }
    async function startCedula(kind, my) {
      status.classList.remove('gw-cam__status--err'); status.textContent = 'Cargando el lector…';
      let F;
      try { F = await loadFoto(); } catch (e) { if (my === epoch) failStatus(e.message); return; }
      if (stopped || my !== epoch) return;
      if (shootBtn) shootBtn.hidden = false;
      reader = F.attach({
        kind, video, overlay: overlayCv, button: shootBtn, status, eventId: opts.eventId != null ? opts.eventId : window.EVENT_ID,
        readers: async () => { if (warmPromise) await warmPromise; return loadReaders(); },          // si la precarga va a mitad, se espera a ella (no se baja ni compila dos veces)
        onStatus: (m, k) => { if (!stopped && my === epoch) { status.textContent = m; status.classList.toggle('gw-cam__status--err', k === 'err'); } },
        onResult: (d) => onCedulaRead(d, kind, my),
      });
    }
    async function setMode(m) {
      const my = ++epoch;
      stopQr(); stopReader(); mode = m;
      box.querySelectorAll('.gw-cam__modes [data-mode]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.mode === m)));
      if (modes.length > 1) { try { localStorage.setItem(MODE_KEY, m); } catch (e) { /* sin almacenamiento: no se recuerda */ } }      // con un solo modo (Inventario, Almacén, Expositor) no se toca lo recordado por el Registro
      const isQr = m === 'qr';
      if (overlayCv) overlayCv.hidden = isQr;
      box.classList.toggle('gw-cam--photo', !isQr);          // cédula: todo en una pantalla, cámara grande y «Tomar foto» encima de la parte baja del video (fuera del recuadro)
      if (isQr) { status.classList.remove('gw-cam__status--err'); status.textContent = qrMsg(); await start(); } else await startCedula(m, my);
    }

    if (modes.length) {
      box.querySelectorAll('.gw-cam__modes [data-mode]').forEach((b) => b.addEventListener('click', () => { if (b.dataset.mode !== mode) setMode(b.dataset.mode); }));
      let saved = null; try { saved = localStorage.getItem(MODE_KEY); } catch (e) { /* ignorar */ }
      setMode(modes.includes(saved) ? saved : modes.includes(opts.defaultMode) ? opts.defaultMode : modes.includes('qr') ? 'qr' : modes[0]);
    } else start();
    return { close };
  }

  if (typeof window !== 'undefined') { window.QrCode = { parse, classify, parsePdf417Cedula, isDynamic, isTag, tagAttId, resolveDynamic, unwrap, collect, contactNoCode, NO_CODE_MSG }; window.QrScanner = { open, warm, loadJsQr, JSQR_URL, READERS_URL, FOTO_URL }; }
  if (typeof module !== 'undefined') module.exports = { parse, classify, parsePdf417Cedula, isDynamic, isTag, tagAttId, resolveDynamic, unwrap, collect, contactNoCode, NO_CODE_MSG };  // para las pruebas en Node
})();
