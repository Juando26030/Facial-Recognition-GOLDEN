/* QR en formato vCard (10-nov-2026, Fase 10 bloque C): al escanear la escarapela con el celular se puede GUARDAR EL CONTACTO (nombre y, si vienen con valor: empresa, cargo/rol, teléfono, correo y categorías).
   El código que lee Golden (la cédula del QR impreso o el código firmado «gwq1…» de la credencial digital / Wallet) va en el campo NOTE con la marca «GW:». Ejemplo:

     BEGIN:VCARD
     VERSION:3.0
     N:Perez;Ana;;;
     FN:Ana Perez
     TEL:3001234567
     NOTE:GW:1016100329|Ana|Perez
     END:VCARD

   GWVcard.build({ first_name, last_name, phone, email, org, title, categories, note })  -> texto de la vCard (para dibujar el QR). Solo trae los campos con valor; sin nombre, FN = «Asistente».
   GWVcard.unwrap(texto)                                  -> el código de adentro si es una vCard de Golden; si no, el MISMO texto (el formato anterior sigue valiendo tal cual).
   GWVcard.isVcard(texto)                                 -> true si empieza con BEGIN:VCARD.
   GWVcard.QR_LEVEL                                       -> 'L': la vCard es más larga que el formato anterior; con nivel L el QR queda en una versión más chica (menos cuadritos, más grandes
                                                             al imprimir en la misma etiqueta). El tamaño de la etiqueta y de la imagen NO cambian (parámetros de impresión inamovibles).
   Misma lógica en Python: app/qr_vcard.py (el servidor también acepta ambos formatos).
   18-dic-2026 (Juan David: «eliminar que el id salga en vCard»): la escarapela IMPRESA ya no lleva la cédula en el QR de contacto: en NOTE va el código opaco «gwt.<id>.<firma>»
   (app/dynamic_qr.make_tag; lo resuelve el servidor) o nada. Con `note` vacío no se escribe la línea NOTE.
   18-dic-2026 (2.ª parte; foto de Juan David: el contacto guardado mostraba la cédula en «Notas»): el código ya NO va en NOTE sino en la propiedad propia «X-GW:<código>»
   (vCard) / «X-GW:<código>;» (MECARD). Los contactos de Android e iPhone no muestran propiedades «X-» que no conocen, así que al guardar el contacto el código no aparece.
   `note` sigue siendo el nombre del parámetro (lo que se esconde ahí). Los lectores aceptan las dos formas (X-GW y la NOTE:GW de escarapelas ya impresas).
   Lector 2D con teclado en español (deforma «:» → «Ñ», «;» → «ñ», «-» → «'», mayúsculas invertidas con Bloq Mayús, saltos de línea perdidos): unwrap() busca el código
   aunque la vCard llegue deformada o a pedazos (`scanLoose`), y `looksLikeCard`/`contactNoCode` dicen si lo leído es un QR de contacto sin código de Golden. */
(function () {
  const CTRL = /[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029]/g;
  const PREFIX = 'GW:';
  const XKEY = 'X-GW';
  const QR_LEVEL = 'L';

  function esc(v) {
    return String(v == null ? '' : v).replace(CTRL, ' ').replace(/\s+/g, ' ').trim()
      .replace(/\\/g, '\\\\').replace(/,/g, '\\,').replace(/;/g, '\\;');
  }
  function unesc(v) { return String(v).replace(/\\([\\,;nN])/g, (m, c) => (c === 'n' || c === 'N' ? '\n' : c)); }

  function build(o) {
    const d = o || {};
    const first = String(d.first_name == null ? '' : d.first_name).trim();
    const last = String(d.last_name == null ? '' : d.last_name).trim();
    const full = [first, last].filter(Boolean).join(' ') || 'Asistente';
    const phone = String(d.phone == null ? '' : d.phone).replace(/[^\d+()\-.\s]/g, '').trim();
    const lines = ['BEGIN:VCARD', 'VERSION:3.0', `N:${esc(last)};${esc(first)};;;`, `FN:${esc(full)}`];
    if (String(d.org == null ? '' : d.org).trim()) lines.push(`ORG:${esc(d.org)}`);
    if (String(d.title == null ? '' : d.title).trim()) lines.push(`TITLE:${esc(d.title)}`);
    if (phone) lines.push(`TEL:${esc(phone)}`);
    const mail = String(d.email == null ? '' : d.email).trim();
    if (mail && mail.indexOf('@') > 0) lines.push(`EMAIL:${esc(mail)}`);
    const cats = String(d.categories == null ? '' : d.categories).split(',').map((c) => c.trim()).filter(Boolean);
    if (cats.length) lines.push('CATEGORIES:' + cats.map(esc).join(','));
    if (String(d.note == null ? '' : d.note).trim()) lines.push(`${XKEY}:${esc(d.note)}`);          // 18-dic-2026: en X-GW (el celular no la muestra al guardar el contacto); sin código, sin línea
    lines.push('END:VCARD');
    return lines.join('\n');
  }

  /* 18-nov-2026: otros dos formatos de QR (cada QR de la escarapela elige el suyo, ver badge-render.js qrText):
       MECARD  «MECARD:N:Apellido,Nombre;TEL:…;EMAIL:…;NOTE:GW:código;;»  más corto que la vCard (no admite empresa ni rol); iPhone y Android lo leen distinto, probar en los celulares del evento.
       ENLACE  «https://…/tarjeta/<token>#GW:código»  el QR solo lleva el enlace de la tarjeta de la persona (que muestra datos SOLO si ella aceptó compartirlos); el código va en el fragmento (#), que el
               celular no envía a ningún servidor, y los lectores de Golden lo sacan sin red. */
  function mesc(v) { return String(v == null ? '' : v).replace(CTRL, ' ').replace(/\s+/g, ' ').trim().replace(/([\\;,:])/g, '\\$1'); }
  function buildMecard(o) {
    const d = o || {};
    const first = String(d.first_name == null ? '' : d.first_name).trim(), last = String(d.last_name == null ? '' : d.last_name).trim();
    const phone = String(d.phone == null ? '' : d.phone).replace(/[^\d+()\-.\s]/g, '').trim();
    const mail = String(d.email == null ? '' : d.email).trim();
    let t = 'MECARD:N:' + mesc(last) + ',' + mesc(first || (last ? '' : 'Asistente')) + ';';
    if (phone) t += 'TEL:' + mesc(phone) + ';';
    if (mail && mail.indexOf('@') > 0) t += 'EMAIL:' + mesc(mail) + ';';
    return t + (String(d.note == null ? '' : d.note).trim() ? XKEY + ':' + mesc(d.note) + ';' : '') + ';';
  }
  function buildLink(url, code) {
    const u = String(url == null ? '' : url).trim().split('#')[0];
    if (!String(code == null ? '' : code).trim()) return u;                                    // 18-dic-2026: el enlace corto /t/<id>.<firma> ya identifica a la persona: sin fragmento
    return u + '#' + PREFIX + encodeURIComponent(String(code == null ? '' : code));
  }
  function isMecard(text) { return /^\s*MECARD:/i.test(String(text == null ? '' : text)); }
  function isLink(text) { return /^https?:\/\/\S+#GW:\S*$/i.test(String(text == null ? '' : text).trim()); }

  /* Lector 2D con el teclado de Windows en ESPAÑOL (19-nov-2026): el lector «teclea» como si el teclado fuera inglés, así que «:» sale «Ñ» y «;» sale «ñ»
     («BEGINÑVCARDVERSIONÑ3.0NÑMORENO FLOREZñLUIS…»). Si el texto empieza con BEGINÑVCARD y no trae ningún «:», se deshace ese cambio. Los nombres con Ñ no importan: el código sale del NOTE. */
  function fixLayout(text) {
    const t = String(text == null ? '' : text);
    if (t.indexOf(':') !== -1) return t;
    const m = t.match(/^\s*(?:BEGIN|MECARD)([\u00d1\u00f1])/i);
    if (!m) return t;
    const colon = m[1], semi = colon === '\u00d1' ? '\u00f1' : '\u00d1';          // con Bloq Mayús se invierten: «:» → «ñ» y «;» → «Ñ»
    return t.split(colon).join('\u0000').split(semi).join(';').split('\u0000').join(':').replace(/X'GW:/gi, 'X-GW:');
  }
  function isVcard(text) { return /^\s*BEGIN:VCARD/i.test(fixLayout(text)); }

  function strictUnwrap(text) {
    const raw = fixLayout(text);
    if (isLink(raw)) { const frag = raw.trim().slice(raw.trim().indexOf('#GW:') + 4); try { return decodeURIComponent(frag).trim(); } catch (e) { return frag.trim(); } }
    if (isMecard(raw)) { const mm = raw.match(/(?:X-GW:|NOTE:GW:)((?:\\.|[^;\\])*);/i); return mm ? mm[1].replace(/\\(.)/g, '$1').trim() : raw; }
    if (!isVcard(raw)) return raw;
    const t = raw.trim().replace(/\r\n|\r/g, '\n').replace(/\n[ \t]/g, '');            // líneas dobladas (RFC) y saltos de cualquier sistema
    let m = t.match(/^X-GW(?:;[^:\n]*)?:(.*)$/im) || t.match(/^NOTE(?:;[^:\n]*)?:GW:(.*)$/im);
    if (!m) m = t.match(/(?:X-GW|NOTE:GW):([\s\S]*?)\s*END:VCARD/i);                    // un lector que «se comió» los saltos de línea
    if (!m) return raw;                                                                    // vCard ajena: no es de Golden
    return unesc(m[1].replace(/END:VCARD\s*$/i, '')).trim();
  }

  /* Lo leído PARECE un QR de contacto (vCard o MECARD), aunque venga deformado por el teclado o a pedazos: palabras de la vCard con «:»/«;» o sus reemplazos «Ñ»/«ñ». */
  const CARD_WORD = /BEGIN[:;\u00d1\u00f1]?\s*VCARD|END[:;\u00d1\u00f1]\s*VCARD|MECARD[:;\u00d1\u00f1]|VERSION[:;\u00d1\u00f1]\s*[234][.,]\d|X['\-]GW[:;\u00d1\u00f1]/i;
  const CARD_FIELD_DEFORMED = /(?:FN|ORG|TEL|EMAIL|NOTE|TITLE|CATEGORIES)[\u00d1\u00f1]/i;          // «FNÑ», «ORGÑ», «NOTEÑ»: solo los escribe un lector con el teclado en español
  const CARD_FIELD = /(?:^|[^A-Za-z])(?:N|FN|ORG|TEL|EMAIL|NOTE|TITLE)[:;]/gi;
  function looksLikeCard(text) {
    const t = String(text == null ? '' : text);
    if (t.length < 4) return false;
    if (CARD_WORD.test(t) || CARD_FIELD_DEFORMED.test(t) || /[;\u00d1\u00f1]{3}/.test(t)) return true;          // «ñññ» = el final de N:Apellido;Nombre;;;
    return (t.match(CARD_FIELD) || []).length >= 2;
  }
  /* El código de Golden dentro de un QR de contacto deformado: el de la escarapela impresa («gwt.<id>.<firma>», con «.» cambiado por «:»/«Ñ» y mayúsculas cambiadas), el dinámico de
     la credencial digital («gwq1…») o, en escarapelas VIEJAS ya impresas, la cédula de NOTE («NOTEÑGWÑ94071128», «NOTEÑ94071128»). '' si no trae ninguno. */
  const SEP = '[.:;,\u00d1\u00f1]';
  const LOOSE_TAG = new RegExp('gwt' + SEP + '?(\\d{1,12})' + SEP + '([0-9a-z]{12})?', 'i');
  const LOOSE_DYN = new RegExp('gwq1(s?)' + SEP + '(\\d{1,12})(?:' + SEP + '(\\d{1,12}))?' + SEP + '([0-9a-f]{20})', 'i');
  const LOOSE_NOTE = /NOTE[:;\u00d1\u00f1]\s*(?:GW[:;\u00d1\u00f1]\s*)?(\d[\d.]{3,14}\d)(?=\s*(?:$|END|X|[;|\u00d1\u00f1\r\n]))/i;          // el número SOLO (una nota ajena «Llamar al 300…» no cuenta)
  function scanLoose(text) {
    const t = String(text == null ? '' : text);
    let m = t.match(LOOSE_TAG);
    if (m) return 'gwt.' + m[1] + '.' + (m[2] || '').toLowerCase();
    m = t.match(LOOSE_DYN);
    if (m) return 'gwq1' + m[1].toLowerCase() + '.' + m[2] + (m[3] ? '.' + m[3] : '') + '.' + m[4].toLowerCase();
    m = t.match(LOOSE_NOTE);
    return m ? m[1].replace(/\./g, '') : '';
  }

  function unwrap(text) {
    const s = String(text == null ? '' : text);
    const out = strictUnwrap(s);
    if (out !== fixLayout(s) && out !== s) {                                               // vCard/MECARD/enlace de Golden bien leída
      const tag = /^gwt/i.test(out) ? scanLoose(out) : '';                                 // «GWT.123.ABC…» (Bloq Mayús) → minúsculas
      return tag && /^gwt/.test(tag) ? tag : out;
    }
    if (looksLikeCard(s) || new RegExp('^\\s*gwt' + SEP + '?\\d', 'i').test(s)) { const c = scanLoose(s); if (c) return c; }
    return out;
  }
  /* El código de Golden que trae lo leído ('' si no trae). */
  function codeOf(text) { const s = String(text == null ? '' : text), u = unwrap(s); return u !== s && u !== fixLayout(s) ? u : ''; }
  /* QR de contacto SIN código de Golden que no se puede buscar por nombre de forma confiable (deformado por el teclado o a pedazos): quien lo lee avisa
     «Este QR es de contacto y no trae el código de la persona». Una vCard/MECARD ajena BIEN leída (con «:») se sigue buscando por su nombre (person-finder.js). */
  function contactNoCode(text) {
    const s = String(text == null ? '' : text);
    if (!looksLikeCard(s) || codeOf(s)) return false;
    const wellFormed = s.indexOf(':') !== -1 && /^\s*(?:BEGIN:VCARD|MECARD:)/i.test(s);
    return !wellFormed;
  }

  /* Lector 2D que escribe la vCard SIN saltos de línea («BEGIN:VCARDVERSION:3.0N:PEREZ;ANA;;;FN:ANA PEREZTEL:300…NOTE:GW:123END:VCARD»): los campos se separan por su ORDEN fijo
     (el de build), buscando cada nombre desde donde terminó el anterior. Sirve igual con saltos de línea. Devuelve { campo: valor } con las claves en MAYÚSCULAS. */
  const ORDER = ['BEGIN:VCARD', 'VERSION:', 'N:', 'FN:', 'ORG:', 'TITLE:', 'TEL:', 'EMAIL:', 'CATEGORIES:', 'NOTE:', 'X-GW:', 'END:VCARD'];
  function fields(text) {
    const t = fixLayout(text).replace(/\r\n|\r/g, '\n').replace(/\n[ \t]/g, '');
    const found = [];
    let pos = 0;
    for (const key of ORDER) {
      const name = key.replace(/:$/, '');
      const re = key === 'END:VCARD' ? /END:VCARD/i : new RegExp(name + '(?:;[^:\\n]*)?:', 'i');       // con parámetros opcionales: «TEL;TYPE=CELL:»
      const m = re.exec(t.slice(pos));
      if (!m) continue;
      found.push({ key: name, at: pos + m.index, len: m[0].length });
      pos += m.index + m[0].length;
    }
    const out = {};
    found.forEach((f, i) => { const end = i + 1 < found.length ? found[i + 1].at : t.length; out[f.key] = t.slice(f.at + f.len, end).replace(/\n+$/g, '').trim(); });
    return out;
  }
  /* Qué trae lo leído: { golden, code, name, phone }. `golden` = lleva el código de Golden (NOTE:GW:…); `name` sale de FN (o de N: Apellido;Nombre); null si no es una vCard. */
  function parseCard(text) {
    if (!isVcard(text)) return null;
    const f = fields(text);
    const note = f.NOTE || '', xgw = f['X-GW'] || '';
    const golden = !!xgw || /^GW:/i.test(note);
    let name = f.FN ? unesc(f.FN).trim() : '';
    if (!name && f.N) { const p = f.N.split(';'); name = (unesc(p[1] || '') + ' ' + unesc(p[0] || '')).trim(); }
    return { golden, code: golden ? unesc(xgw || note.replace(/^GW:/i, '')).trim() : '', name, phone: f.TEL || '' };
  }
  /* Una vCard que todavía se está escribiendo (el lector teclea carácter por carácter): sin END:VCARD no se busca nada. */
  function isPartial(text) { return isVcard(text) && !/END:VCARD/i.test(fixLayout(text)); }

  const api = { fixLayout, build, looksLikeCard, scanLoose, codeOf, contactNoCode, XKEY, buildMecard, buildLink, unwrap, isVcard, isMecard, isLink, fields, parseCard, isPartial, QR_LEVEL, PREFIX };
  if (typeof window !== 'undefined') window.GWVcard = api;
  if (typeof module !== 'undefined') module.exports = api;       // para las pruebas en Node
})();
