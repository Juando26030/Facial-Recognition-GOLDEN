/* Estado del evento desde el kiosco (15-dic-2026). Botón GRANDE en la franja «Cliente · Evento · Código» de toda pantalla de un evento (/kiosk/<id>/…); al tocarlo se abre una ventana
   con los tres estados (Creado, En proceso, Finalizado), qué significa cada uno y el cambio. Usa el MISMO servidor que la lista de eventos: PATCH /api/events/<id> con {status}; el motivo
   cuando no se puede cambiar es el que devuelve el servidor (inventario que no cuadra, personas ya cargadas, etc.). Los datos llegan en atributos data-* de la etiqueta del script
   (templates/_event_status_bar.html). Requiere toast.js (showConfirm, showToast, confirmStatusChange, gwApiError); con gw-confirm-typed.js (reabrir) y revert-event.js (devolver a Creado, solo admin) cargados antes. Sin red el botón se ve pero no deja cambiar y lo explica. */
(function () {
  'use strict';
  var script = document.currentScript;
  if (!script || !script.dataset.eventId || document.querySelector('[data-gw-evstatus]')) return;
  var EVENT_ID = script.dataset.eventId;
  var STATUS = script.dataset.status || '';
  var STATE_NAME = script.dataset.stateName || '';
  var ROLE = script.dataset.role || '';
  var LABELS = { creado: 'Creado', en_proceso: 'En proceso', finalizado: 'Finalizado' };
  var HELP = {
    creado: 'Preparación: se configura el evento y se carga la base. Todavía no se registra gente (solo la persona de prueba).',
    en_proceso: 'El evento está en curso: se registra, se imprime y se reconoce a las personas.',
    finalizado: 'El evento terminó: nadie registra más y empieza el plazo de 7 días para borrar los rostros. Se puede reabrir.'
  };
  var MOD = { creado: 'info', en_proceso: 'ok', finalizado: 'neutral' };
  var CAN_CHANGE = ['coordinador', 'comercial', 'admin', 'super_admin'].indexOf(ROLE) !== -1;
  var CUSTOM_STATE = !!STATE_NAME && ['Creado', 'En proceso', 'Finalizado'].indexOf(STATE_NAME) === -1;          // un estado propio (p. ej. «Facturado») se cambia desde la lista de eventos
  var chip, backdrop, busy = false;

  function el(tag, cls, text) { var n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; }
  function online() { return navigator.onLine !== false; }

  function paintChip() {
    chip.className = 'gw-evstatus gw-evstatus--' + (MOD[STATUS] || 'neutral');
    chip.textContent = '';
    chip.appendChild(el('span', 'gw-evstatus__lbl', 'Estado del evento:'));
    chip.appendChild(el('strong', 'gw-evstatus__val', STATE_NAME || LABELS[STATUS] || STATUS));
    chip.appendChild(el('span', 'gw-evstatus__act', CAN_CHANGE ? 'Cambiar' : 'Ver'));
    chip.setAttribute('aria-label', 'Estado del evento: ' + (STATE_NAME || LABELS[STATUS] || STATUS) + '. ' + (CAN_CHANGE ? 'Abrir para cambiarlo.' : 'Abrir para ver qué significa.'));
  }

  function close() {
    if (!backdrop) return;
    document.removeEventListener('keydown', onKey, true);
    backdrop.remove(); backdrop = null;
    try { chip.focus(); } catch (e) { /* sin foco */ }
  }
  function onKey(e) {
    if (document.querySelector('.gw-modal-backdrop--top:not([data-gw-evstatus-dialog])')) return;          // hay otra ventana encima (confirmación, «REABRIR»…): el Escape y el Tab son de ELLA, no de esta
    if (e.key === 'Escape') { e.stopPropagation(); close(); return; }
    if (e.key !== 'Tab' || !backdrop) return;
    var f = backdrop.querySelectorAll('button:not([disabled])');
    if (!f.length) return;
    var first = f[0], last = f[f.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }

  function note() {
    if (!CAN_CHANGE) return 'Tu cuenta puede ver el estado, pero no cambiarlo. Pídele el cambio a un coordinador.';
    if (CUSTOM_STATE) return 'Este evento está en el estado «' + STATE_NAME + '». Ese estado se cambia desde la lista de eventos.';
    if (!online()) return 'Sin conexión: el estado solo se puede cambiar con internet. Vuelve a intentarlo cuando se recupere la conexión.';
    return '';
  }

  async function change(next) {
    if (busy || next === STATUS) return;
    busy = true;
    try {
      if (STATUS === 'en_proceso' && next === 'creado' && (ROLE === 'coordinador' || ROLE === 'admin' || ROLE === 'super_admin') && window.revertEventToCreated) {
        if (await window.revertEventToCreated(EVENT_ID)) done('creado');          // el retroceso tiene su propia ventana y su rastro (solo admin)
        return;
      }
      if (STATUS === 'finalizado' && next === 'en_proceso' && window.GWConfirm && window.GWConfirm.reopenEvent) {
        if (!(await window.GWConfirm.reopenEvent(LABELS[next]))) return;          // reabrir pide escribir REABRIR, igual que en la lista de eventos
      } else if (!(await window.confirmStatusChange(next, LABELS[next]))) return;
      var ok = false, why = '';
      try {
        var res = await fetch('/api/events/' + encodeURIComponent(EVENT_ID), { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ status: next }) });
        ok = res.ok;
        if (!ok) why = await window.gwApiError(res, '');
      } catch (err) { why = 'Sin conexión con el servidor.'; }
      if (ok) done(next);
      else window.showToast('No se pudo cambiar el estado' + (why ? ': ' + why : '.'), 'error');
    } finally { busy = false; }
  }
  function done(next) {
    window.showToast('El evento pasó a «' + LABELS[next] + '».', 'success');
    STATUS = next; STATE_NAME = ''; paintChip(); close();
    setTimeout(function () { location.reload(); }, 900);          // las pantallas dependen del estado (registrar solo «En proceso»): se recargan con lo nuevo
  }

  function open() {
    if (backdrop) return;
    backdrop = el('div', 'gw-modal-backdrop gw-modal-backdrop--top');
    backdrop.setAttribute('data-open', 'true');
    backdrop.setAttribute('data-gw-evstatus-dialog', '');
    var dlg = el('div', 'gw-modal gw-modal--dialog');
    dlg.setAttribute('role', 'dialog'); dlg.setAttribute('aria-modal', 'true'); dlg.setAttribute('aria-labelledby', 'gwEvstatusTitle');
    var head = el('div', 'gw-modal__head'); var ttl = el('h2', 'gw-modal__title', 'Estado del evento'); ttl.id = 'gwEvstatusTitle'; head.appendChild(ttl);
    var body = el('div', 'gw-modal__body');
    body.appendChild(el('p', 'gw-hint', 'Ahora está en «' + (STATE_NAME || LABELS[STATUS] || STATUS) + '». Elige el estado nuevo:'));
    var seg = el('div', 'gw-segment gw-segment--lg gw-evstatus__opts'); seg.setAttribute('role', 'group'); seg.setAttribute('aria-label', 'Estados del evento');
    var blocked = note();
    Object.keys(LABELS).forEach(function (k) {
      var b = el('button', 'gw-segment__opt', LABELS[k]);
      b.type = 'button'; b.dataset.status = k;
      b.setAttribute('aria-pressed', k === STATUS && !CUSTOM_STATE ? 'true' : 'false');
      b.setAttribute('title', HELP[k]);
      if (blocked || k === STATUS) b.disabled = !!blocked;
      seg.appendChild(b);
    });
    body.appendChild(seg);
    var list = el('ul', 'gw-evstatus__help');
    Object.keys(LABELS).forEach(function (k) { var li = el('li'); li.appendChild(el('strong', null, LABELS[k] + ': ')); li.appendChild(document.createTextNode(HELP[k])); list.appendChild(li); });
    body.appendChild(list);
    if (blocked) { var al = el('p', 'gw-alert', blocked); al.setAttribute('role', 'note'); body.appendChild(al); }
    var foot = el('div', 'gw-modal__foot'); var x = el('button', 'gw-btn gw-btn--secondary', 'Cerrar'); x.type = 'button'; x.dataset.close = ''; foot.appendChild(x);
    dlg.appendChild(head); dlg.appendChild(body); dlg.appendChild(foot); backdrop.appendChild(dlg);
    backdrop.addEventListener('click', function (e) {
      if (e.target === backdrop || e.target.closest('[data-close]')) { close(); return; }
      var opt = e.target.closest('[data-status]');
      if (opt && !opt.disabled) change(opt.dataset.status);
    });
    document.body.appendChild(backdrop);
    document.addEventListener('keydown', onKey, true);
    var f = backdrop.querySelector('.gw-segment__opt:not([disabled])') || x; f.focus();
  }

  function mount() {
    var inner = document.querySelector('.golden-event-strip-inner');
    chip = el('button', 'gw-evstatus');
    chip.type = 'button'; chip.setAttribute('data-gw-evstatus', ''); chip.setAttribute('aria-haspopup', 'dialog');
    paintChip();
    chip.addEventListener('click', open);
    if (inner) inner.appendChild(chip);
    else { var row = el('div', 'gw-backrow'); row.appendChild(chip); (document.querySelector('main') || document.body).insertBefore(row, (document.querySelector('main') || document.body).firstChild); }
    window.addEventListener('online', function () { if (backdrop) { close(); open(); } });
    window.addEventListener('offline', function () { if (backdrop) { close(); open(); } });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount); else mount();
})();
