/* «Caracteres» por campo (15-dic-2026; Parámetros › Campos). Con «Bloquear tildes y símbolos raros» el campo NO deja escribir (ni pegar) vocales con tilde o diéresis (á à â ã ä…), ç, ni símbolos como $ # % & * < > ! ? = / ( ) : ; " etc.
   La ñ/Ñ SIEMPRE se permite. Lista blanca (espejo EXACTO de app/chars_filter.py; si cambia una, cambia la otra):
     letras A-Z a-z Ñ ñ · cifras 0-9 · espacio · . , - _ '   (+ «@» y «+» solo en el correo; + ( ) solo en el teléfono)
   Lee `window.FIELD_CONFIGS` (cada campo trae `chars_mode`: '' = permitir todo, 'strict' = bloquear). Actúa en «Registrar nuevo» (#regForm) y «Editar persona» (#editModalForm), por el atributo name del control.
   Quita el carácter y muestra una pista corta debajo del campo (sin alert). El servidor lo vuelve a comprobar siempre al guardar (400 con el motivo). */
(function (root) {
  const BASE = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyzÑñ" + "0123456789" + " " + ".,-_'";
  const EXTRA = { email: '@+', phone: '+()' };
  const allowed = (key) => BASE + (EXTRA[key] || '');

  function split(text, key) {
    const ok = allowed(key), kept = [], bad = [];
    for (const ch of String(text).normalize('NFC')) {
      if (ok.includes(ch)) kept.push(ch);
      else if (!bad.includes(ch)) bad.push(ch);
    }
    return { clean: kept.join(''), bad };
  }

  function configOf(name) {
    const list = Array.isArray(root.FIELD_CONFIGS) ? root.FIELD_CONFIGS : [];
    for (const c of list) if (c && c.key === name) return c;
    return null;
  }

  let seq = 0;
  function strictField(el) {
    const cfg = el && el.name ? configOf(el.name) : null;
    return cfg && cfg.chars_mode === 'strict' ? cfg : null;
  }

  /* La pista (`role="status"`) existe ya, VACÍA, antes de que la persona escriba (un aviso que aparece junto con su texto no siempre se lee); después solo cambia su texto.
     El campo la apunta con aria-describedby. */
  function hintOf(el) {
    let h = el.__gwCharsHint;
    if (!h) {
      h = root.document.createElement('p');
      h.className = 'gw-hint gw-chars-hint';
      h.id = 'gwCharsHint' + (++seq);
      h.setAttribute('role', 'status');
      el.insertAdjacentElement('afterend', h);
      const ids = (el.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean);
      ids.push(h.id);
      el.setAttribute('aria-describedby', ids.join(' '));
      el.__gwCharsHint = h;
    }
    return h;
  }

  function show(el, label, bad) {
    const shown = bad.slice(0, 4).map((c) => '«' + c + '»').join(' ');
    hintOf(el).textContent = 'En «' + label + '» no se admiten ' + shown + ' (sin tildes ni símbolos raros; la ñ sí).';          // se queda hasta la siguiente escritura buena o al salir del campo
  }

  function clear(el) { if (el.__gwCharsHint) el.__gwCharsHint.textContent = ''; }

  function apply(el) {
    const cfg = el && el.name ? configOf(el.name) : null;
    if (!cfg || cfg.chars_mode !== 'strict') return;
    if (el.tagName !== 'TEXTAREA' && !(el.tagName === 'INPUT' && ['text', 'search', 'email', 'tel', ''].includes(el.type))) return;
    const value = el.value;
    const res = split(value, cfg.key);
    if (res.clean === value.normalize('NFC') && value === value.normalize('NFC')) { clear(el); return; }
    const start = el.selectionStart;
    el.value = res.clean;
    if (start != null) {
      const caret = split(value.slice(0, start), cfg.key).clean.length;
      try { el.setSelectionRange(caret, caret); } catch (e) { /* sin selección */ }
    }
    if (res.bad.length) show(el, cfg.label || cfg.key, res.bad);
  }

  const inForm = (n) => !!(n && n.closest && n.closest('#regForm, #editModalForm, #dynamicFieldsContainer'));
  if (root.document && root.document.addEventListener) {
    root.document.addEventListener('input', (e) => { if (!e.isComposing && inForm(e.target)) apply(e.target); });
    root.document.addEventListener('focusin', (e) => { if (inForm(e.target) && strictField(e.target)) hintOf(e.target); });          // la pista vacía ya está en la página cuando se empieza a escribir
    root.document.addEventListener('focusout', (e) => { if (inForm(e.target)) clear(e.target); });
    root.document.addEventListener('compositionend', (e) => { if (inForm(e.target)) apply(e.target); });          // tecla muerta (´ + a): se revisa al terminar de componer, no a mitad
  }
  root.GWChars = { split, allowed, apply };
  if (typeof module !== 'undefined' && module.exports) module.exports = { split, allowed };
})(typeof window !== 'undefined' ? window : globalThis);
