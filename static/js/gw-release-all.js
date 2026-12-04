/* «Pasar a internet» de un evento con servidores locales (0182, 4-dic-2026, docs/23 § «a prueba de fallas»). La MISMA ventana en el servidor local (Sincronización) y en la nube
   (Editar evento › Servidor local): primero sube lo propio (si aplica), luego muestra cada servidor con ✓ / ⚠ en palabras sencillas y deja «Pasar todo el evento a internet»
   (pide escribir PASAR solo si algún servidor tiene ⚠). En el servidor local también ofrece «Salir solo este servidor» (lo de siempre).
   Se apoya en openGwDialog/showConfirm/showToast de toast.js y en GWConfirm.typed de gw-confirm-typed.js; nada de alert/confirm.
     GWReleaseAll.describe(nodo)            → { ok, text }   (lógica pura; probada en tests/js/release_all_check.js)
     GWReleaseAll.listHtml(nodos)           → HTML de la lista (texto escapado)
     GWReleaseAll.needsWord(nodos)          → boolean
     GWReleaseAll.run({ title, intro, prepare, loadNodes, releaseAll, leaveOne }) → Promise<'all' | 'one' | null> */
(function (root) {
  var WORD = 'PASAR';
  var LATER = 'lo que tenga sin subir llegará cuando vuelva a tener internet';
  var esc = function (v) { return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); };

  function ago(min) {
    if (min == null) return null;
    if (min < 1) return 'menos de 1 min';
    if (min < 60) return min + ' min';
    if (min < 48 * 60) return Math.floor(min / 60) + ' h';
    return Math.floor(min / 1440) + ' días';
  }
  function pendingText(n) { return n === 1 ? '1 pendiente' : (n == null ? 'pendientes sin saber' : n + ' pendientes'); }

  function describe(n) {
    var name = n.is_caller ? 'Este servidor (' + n.name + ')' : 'Servidor ' + n.name;
    if (n.is_caller) return { ok: true, text: name + ': todo subido ✓' };
    var when = ago(n.minutes_ago);
    if (n.ok) return { ok: true, text: name + ': reportó hace ' + when + ', 0 pendientes ✓' };
    if (when == null) return { ok: false, text: name + ': nunca ha reportado ⚠ — ' + LATER };
    if (!n.recent) return { ok: false, text: name + ': sin reporte hace ' + when + ' ⚠ — ' + LATER };
    return { ok: false, text: name + ': reportó hace ' + when + ', ' + pendingText(n.pending) + ' ⚠ — ' + LATER };
  }
  function needsWord(nodes) { return (nodes || []).some(function (n) { return !describe(n).ok; }); }
  function listHtml(nodes) {
    if (!(nodes || []).length) return '<p class="gw-hint">No hay servidores con este evento.</p>';
    return '<ul class="gw-list">' + nodes.map(function (n) {
      var d = describe(n);
      return '<li class="gw-list__item"><span class="' + (d.ok ? '' : 'gw-text-danger') + '">' + esc(d.text) + '</span></li>';
    }).join('') + '</ul>';
  }

  /* Ventana con tres botones (Cancelar / Salir solo este servidor / Pasar todo). Sin openGwDialog: un showConfirm sencillo (solo «Pasar todo»). */
  function choose(title, html, withOne) {
    if (typeof root.openGwDialog !== 'function') {
      return root.showConfirm(html, { variant: 'warning', title: title, confirmLabel: 'Pasar todo el evento a internet' }).then(function (ok) { return ok ? 'all' : null; });
    }
    return new Promise(function (resolve) {
      var d;
      var done = function (v) { d.close(); resolve(v); };
      var buttons = [{ id: 'gwRelCancel', cls: 'gw-btn--secondary', label: 'Cancelar' }];
      if (withOne) buttons.push({ id: 'gwRelOne', cls: 'gw-btn--secondary', label: 'Salir solo este servidor' });
      buttons.push({ id: 'gwRelAll', cls: 'gw-btn--primary', label: 'Pasar todo el evento a internet' });
      d = root.openGwDialog({ title: title, warning: true, bodyHtml: html, buttons: buttons, onEscape: function () { done(null); }, onBackdrop: function () { done(null); } });
      d.dlg.querySelector('#gwRelCancel').addEventListener('click', function () { done(null); });
      if (withOne) d.dlg.querySelector('#gwRelOne').addEventListener('click', function () { done('one'); });
      d.dlg.querySelector('#gwRelAll').addEventListener('click', function () { done('all'); });
      d.dlg.querySelector('#gwRelCancel').focus();
    });
  }

  function run(o) {
    o = o || {};
    var title = o.title || 'Pasar a internet';
    return Promise.resolve(o.prepare ? o.prepare() : null).then(function () { return o.loadNodes(); }).then(function (info) {
      var nodes = (info && info.nodes) || [];
      var warn = needsWord(nodes);
      var html = (o.intro ? '<p class="gw-modal__text">' + o.intro + '</p>' : '') + listHtml(nodes) +
        '<p class="gw-hint">' + (warn
          ? 'Hay servidores marcados con ⚠. Si pasas todo el evento a internet, esos servidores dejan de registrar, siguen subiendo solos lo que les quedó (hasta 7 días) y no borran nada mientras les quede algo por subir. Te pediremos escribir ' + WORD + '.'
          : 'Todos están al día: el evento entero vuelve a editarse en la nube y los servidores se limpian solos.') + '</p>' +
        (o.leaveOne ? '<p class="gw-hint">«Salir solo este servidor» devuelve solo la parte de este servidor; los demás siguen con el evento.</p>' : '');
      return choose(title, html, !!o.leaveOne).then(function (pick) {
        if (pick === 'one') return Promise.resolve(o.leaveOne()).then(function () { return 'one'; });
        if (pick !== 'all') return null;
        var ask = warn && root.GWConfirm
          ? root.GWConfirm.typed('Vas a <b>pasar TODO el evento a internet</b> aunque hay servidores sin reporte reciente o con datos sin subir. Esos servidores dejan de registrar y suben lo suyo cuando vuelvan a tener internet (hasta 7 días); no se borra nada de lo que les quede.<br><br>Para confirmar escribe la palabra <b>' + WORD + '</b>.', WORD, { title: 'Pasar todo el evento a internet', confirmLabel: 'Pasar todo' })
          : Promise.resolve(!warn);
        return ask.then(function (ok) {
          if (!ok) return null;
          return Promise.resolve(o.releaseAll(warn ? WORD : '')).then(function () { return 'all'; });
        });
      });
    });
  }

  var api = { describe: describe, listHtml: listHtml, needsWord: needsWord, ago: ago, run: run, WORD: WORD };
  root.GWReleaseAll = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
