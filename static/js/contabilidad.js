/* Contabilidad (/contabilidad; docs/30 fase 3): facturas y cobros por evento, liquidación de digitadores, directorio con datos de pago y tipos de jornada.
   Todo se carga al abrir cada pestaña y al guardar; nada consulta por su cuenta. Delegación de eventos; sin JS en línea; avisos con toast.js. */
(function () {
  'use strict';
  const root = document.getElementById('ctRoot');
  if (!root) return;
  const ICONS = (document.currentScript && document.currentScript.dataset.icons) || '/static/img/icons.svg';
  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const icon = (n) => `<svg class="gw-icon" aria-hidden="true"><use href="${ICONS}#i-${n}"></use></svg>`;
  const toast = (m, k) => { if (window.showToast) window.showToast(m, k); };
  const money = (v) => '$ ' + Number(v || 0).toLocaleString('es-CO', { maximumFractionDigits: 2 });
  const dmy = (iso) => { if (!iso) return ''; const p = String(iso).slice(0, 10).split('-'); return `${p[2]}/${p[1]}/${p[0]}`; };
  const todayIso = () => { const d = new Date(); return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10); };
  const empty = (t) => `<p class="gw-ct__empty">${esc(t)}</p>`;
  const stat = (label, value, warn) => `<div class="gw-ct__stat${warn ? ' gw-ct__stat--warn' : ''}"><span>${esc(label)}</span><strong>${esc(value)}</strong></div>`;
  const STATE = { pagada: ['ok', 'Pagada'], parcial: ['info', 'Abonada'], vencida: ['err', 'Vencida'], pendiente: ['warn', 'Por cobrar'], anulada: ['', 'Anulada'] };
  const SHIFT = { on_time: 'A tiempo', late: 'Tarde', absent: 'No llegó' };
  const SOURCE = { agreed: 'valor acordado', own: 'tarifa propia', type: 'tipo de jornada', absent: '' };

  async function api(url, opts) {
    let res;
    try { res = await fetch(url, Object.assign({ cache: 'no-store' }, opts || {})); } catch (e) { throw new Error('No hay conexión. Revisa el internet e inténtalo de nuevo.'); }
    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (!res.ok) throw new Error((data && typeof data.detail === 'string' && data.detail) || 'No se pudo completar la acción. Inténtalo de nuevo.');
    return data;
  }
  const sendJson = (url, method, body) => api(url, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const fail = (e) => toast(e.message, 'error');

  /* ---------- ventana de formulario (no se cierra al pulsar afuera) ---------- */
  const modal = $('ctModal'), modalForm = modal.querySelector('form');
  let onSubmit = null, lastFocus = null;
  function openForm(title, html, okLabel, handler) {
    lastFocus = document.activeElement;
    $('ctModalTitle').textContent = title; $('ctModalBody').innerHTML = html; $('ctModalOk').textContent = okLabel || 'Guardar'; $('ctModalOk').hidden = !handler;
    onSubmit = handler; modal.dataset.open = 'true';
    const first = modalForm.querySelector('input, select, textarea'); if (first) first.focus();
  }
  function closeForm() { modal.dataset.open = 'false'; $('ctModalBody').innerHTML = ''; onSubmit = null; if (lastFocus && lastFocus.focus) lastFocus.focus(); }
  modalForm.addEventListener('submit', async (e) => {
    e.preventDefault(); if (!onSubmit) return;
    const ok = $('ctModalOk'); ok.disabled = true;
    try { if (await onSubmit(new FormData(modalForm)) !== false) closeForm(); } catch (err) { fail(err); } finally { ok.disabled = false; }
  });
  modal.addEventListener('click', (e) => { if (e.target.closest('[data-ct-close]')) closeForm(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && modal.dataset.open === 'true') closeForm(); });
  const field = (label, name, attrs, hint) => `<div class="gw-field"><label class="gw-label" for="f_${name}">${esc(label)}</label><input class="gw-input" id="f_${name}" name="${name}" ${attrs || ''}>${hint ? `<p class="gw-hint">${esc(hint)}</p>` : ''}</div>`;
  const select = (label, name, opts, value) => `<div class="gw-field"><label class="gw-label" for="f_${name}">${esc(label)}</label><select class="gw-select" id="f_${name}" name="${name}">${opts.map(([v, t]) => `<option value="${esc(v)}"${String(v) === String(value || '') ? ' selected' : ''}>${esc(t)}</option>`).join('')}</select></div>`;

  /* ---------- pestañas ---------- */
  const tabs = Array.from(root.querySelectorAll('[data-ct-tab]'));
  const loaders = {};
  function showTab(name) {
    const tab = tabs.find((t) => t.dataset.ctTab === name) || tabs[0];
    tabs.forEach((t) => { const on = t === tab; t.setAttribute('aria-selected', on ? 'true' : 'false'); t.tabIndex = on ? 0 : -1; $(t.getAttribute('aria-controls')).hidden = !on; });
    try { history.replaceState(null, '', location.pathname + location.search + '#' + tab.dataset.ctTab); } catch (e) { /* sin historial */ }
    if (loaders[tab.dataset.ctTab]) loaders[tab.dataset.ctTab]();
  }
  tabs.forEach((t, i) => {
    t.addEventListener('click', () => showTab(t.dataset.ctTab));
    t.addEventListener('keydown', (e) => { const to = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key]; if (to === undefined) return; e.preventDefault(); const n = tabs[(to + tabs.length) % tabs.length]; showTab(n.dataset.ctTab); n.focus(); });
  });

  /* ---------- Eventos: lista ---------- */
  const evBody = $('ctEvBody'), evDetail = $('ctEvDetail'), evList = $('ctEvList');
  async function loadEvents() {
    evBody.setAttribute('aria-busy', 'true');
    const p = new URLSearchParams(); if ($('ctEvFrom').value) p.set('desde', $('ctEvFrom').value); if ($('ctEvTo').value) p.set('hasta', $('ctEvTo').value); if ($('ctEvQ').value.trim()) p.set('q', $('ctEvQ').value.trim());
    try {
      const d = await api('/api/accounting/events?' + p.toString());
      if (!$('ctEvFrom').value) $('ctEvFrom').value = d.from; if (!$('ctEvTo').value) $('ctEvTo').value = d.to;
      const t = d.totals;
      $('ctEvTotals').innerHTML = stat('Facturado', money(t.invoiced)) + stat('Cobrado', money(t.collected)) + stat('Por cobrar', money(t.pending)) + stat('Vencido', money(t.overdue), t.overdue > 0) + stat('Digitadores', money(t.staff_cost));
      evBody.innerHTML = d.events.length ? '<div class="gw-table-wrap"><table class="gw-table"><caption class="gw-sr-only">Eventos con su facturación</caption><thead><tr><th scope="col">Evento</th><th scope="col">Fechas</th><th scope="col" class="gw-ct__num">Facturado</th><th scope="col" class="gw-ct__num">Cobrado</th><th scope="col" class="gw-ct__num">Por cobrar</th><th scope="col" class="gw-ct__num">Digitadores</th></tr></thead><tbody>' +
        d.events.map((e) => `<tr class="gw-ct__row" data-ev="${e.id}" tabindex="0" role="button" aria-label="Abrir ${esc(e.name)}"><td><strong>${esc(e.name)}</strong><span class="gw-ct__sub">${esc(e.client)} · ${esc(e.code)}</span></td><td>${dmy(e.start)}${e.end && e.end !== e.start ? ' a ' + dmy(e.end) : ''}</td><td class="gw-ct__num">${e.invoices ? money(e.invoiced) : '<span class="gw-badge gw-badge--warn">Sin factura</span>'}</td><td class="gw-ct__num">${money(e.collected)}</td><td class="gw-ct__num">${e.overdue > 0 ? `<span class="gw-badge gw-badge--err">${money(e.pending)}</span>` : money(e.pending)}</td><td class="gw-ct__num">${money(e.staff_cost)}</td></tr>`).join('') +
        '</tbody></table></div>' : empty('No hay eventos en esas fechas.');
    } catch (e) { evBody.innerHTML = empty(e.message); }
    evBody.removeAttribute('aria-busy');
  }
  $('ctEvFilter').addEventListener('submit', (e) => { e.preventDefault(); loadEvents(); });
  evBody.addEventListener('click', (e) => { const r = e.target.closest('[data-ev]'); if (r) openEvent(r.dataset.ev); });
  evBody.addEventListener('keydown', (e) => { if (e.key !== 'Enter' && e.key !== ' ') return; const r = e.target.closest('[data-ev]'); if (r) { e.preventDefault(); openEvent(r.dataset.ev); } });

  /* ---------- Eventos: detalle ---------- */
  let cur = null;
  async function openEvent(id) {
    try { paintEvent(await api('/api/accounting/events/' + id)); } catch (e) { fail(e); }
  }
  function paintEvent(d) {
    cur = d; evList.hidden = true; evDetail.hidden = false;
    const ev = d.event, t = d.totals, ps = d.pay_settings;
    const invoices = d.invoices.length ? d.invoices.map((i) => {
      const [k, label] = STATE[i.state] || ['', i.state];
      return `<div class="gw-ct__card" data-inv="${i.id}"><div class="gw-ct__head"><div><strong>Factura ${esc(i.number)}</strong> <span class="gw-badge ${k ? 'gw-badge--' + k : ''}">${label}</span><span class="gw-ct__sub">Emitida el ${dmy(i.issued_on)}${i.due_on ? ' · vence el ' + dmy(i.due_on) : ''}${i.concept ? ' · ' + esc(i.concept) : ''}</span></div><div><strong>${money(i.amount)}</strong>${i.voided ? '' : `<span class="gw-ct__sub">Cobrado ${money(i.collected)} · falta ${money(i.pending)}</span>`}</div></div>` +
        `<div class="gw-ct__actions">${i.has_file ? `<a class="gw-btn gw-btn--ghost gw-btn--sm" href="/api/accounting/invoices/${i.id}/file" target="_blank" rel="noopener">${icon('download')} Ver PDF</a>` : ''}` +
        (i.voided ? `<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-act="unvoid">Recuperar</button>` : `${i.pending > 0 ? `<button type="button" class="gw-btn gw-btn--primary gw-btn--sm" data-act="collect">Registrar cobro</button>` : ''}<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-act="edit">Corregir</button><button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-act="void">Anular</button>`) + '</div>' +
        (i.collections.length ? `<ul class="gw-ct__cols">${i.collections.map((c) => `<li><span>${dmy(c.paid_on)} · ${money(c.amount)}${c.method ? ' · ' + esc(c.method) : ''}${c.note ? ' · ' + esc(c.note) : ''}</span><span class="gw-ct__actions">${c.has_file ? `<a class="gw-btn gw-btn--ghost gw-btn--sm" href="/api/accounting/collections/${c.id}/file" target="_blank" rel="noopener">Soporte</a>` : ''}<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-act="delcol" data-col="${c.id}">Quitar</button></span></li>`).join('')}</ul>` : '') + '</div>';
    }).join('') : empty('Este evento todavía no tiene facturas.');
    const team = d.team.length ? '<div class="gw-table-wrap"><table class="gw-table"><caption class="gw-sr-only">Personal del evento y lo que se le paga</caption><thead><tr><th scope="col">Persona</th><th scope="col">Jornadas</th><th scope="col" class="gw-ct__num">Tarifa propia</th><th scope="col" class="gw-ct__num">Valor acordado aquí</th><th scope="col" class="gw-ct__num">Total</th></tr></thead><tbody>' +
      d.team.map((p) => `<tr><td><strong>${esc(p.name)}</strong><span class="gw-ct__sub">${esc(p.username)}</span></td><td>${p.shifts.length ? p.shifts.map((s) => `${dmy(s.day).slice(0, 5)} ${esc(s.type_name)}${s.status !== 'on_time' ? ' (' + SHIFT[s.status].toLowerCase() + ')' : ''}${s.paid ? ' ✓' : ''}`).join('<br>') : '<span class="gw-ct__sub">Sin jornadas marcadas</span>'}</td><td class="gw-ct__num">${p.own_rate != null ? money(p.own_rate) : '—'}</td><td class="gw-ct__num"><input class="gw-input gw-ct__input" inputmode="decimal" data-rate="${p.staff_id}" value="${p.agreed != null ? p.agreed : ''}" placeholder="Sin acordar" aria-label="Valor acordado para ${esc(p.name)}"></td><td class="gw-ct__num">${money(p.total)}</td></tr>`).join('') + '</tbody></table></div><p class="gw-hint">Las jornadas las marca el coordinador en «Usuarios del evento › Jornadas». Escribe un valor acordado y sal de la casilla para guardarlo.</p>' : empty('Este evento no tiene digitadores asignados.');
    const costs = d.costs.length ? '<div class="gw-table-wrap"><table class="gw-table"><caption class="gw-sr-only">Gastos del evento</caption><thead><tr><th scope="col">Fecha</th><th scope="col">Tipo</th><th scope="col">Proveedor</th><th scope="col">Detalle</th><th scope="col" class="gw-ct__num">Valor</th><th scope="col">Acciones</th></tr></thead><tbody>' +
      d.costs.map((c) => `<tr><td>${dmy(c.cost_date)}</td><td>${esc(c.category_label)}</td><td>${esc(c.provider)}</td><td>${esc(c.description)}</td><td class="gw-ct__num">${money(c.amount)}</td><td><span class="gw-ct__actions">${c.has_file ? `<a class="gw-btn gw-btn--ghost gw-btn--sm" href="/api/accounting/costs/${c.id}/file" target="_blank" rel="noopener">Soporte</a>` : ''}<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-act="delcost" data-cost="${c.id}">Quitar</button></span></td></tr>`).join('') +
      `<tr><td colspan="4"><strong>Total</strong></td><td class="gw-ct__num"><strong>${money(d.costs.reduce((a, c) => a + c.amount, 0))}</strong></td><td></td></tr></tbody></table></div>` : empty('Sin gastos registrados. Los digitadores y las legalizaciones del coordinador se suman solos en «Resultado».');
    evDetail.innerHTML = `<div class="gw-ct__head"><div><button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-act="back">${icon('chevron')} Volver a los eventos</button><h2 class="gw-tabpanel__title">${esc(ev.name)}</h2><p class="gw-tabpanel__lead">${esc(ev.client)} · ${esc(ev.code)} · ${dmy(ev.start)}${ev.end && ev.end !== ev.start ? ' a ' + dmy(ev.end) : ''}</p></div><button type="button" class="gw-btn gw-btn--primary" data-act="newinv">Registrar factura</button></div>` +
      `<div class="gw-ct__stats">${stat('Facturado', money(t.invoiced))}${stat('Cobrado', money(t.collected))}${stat('Por cobrar', money(t.pending), false)}${stat('Digitadores', money(t.staff_cost))}</div>` +
      `<h3 class="gw-ct__h3">Facturas y cobros</h3>${invoices}` +
      `<div class="gw-ct__head gw-ct__h3"><h3>Gastos del evento con proveedores</h3><button type="button" class="gw-btn gw-btn--secondary gw-btn--sm" data-act="newcost">Registrar gasto</button></div>${costs}` +
      `<h3 class="gw-ct__h3">Pago a digitadores de este evento</h3><form class="gw-ct__bar" id="ctPayCfg" autocomplete="off">` +
      select('Si llega tarde', 'late_mode', [['none', 'No descuenta'], ['fixed', 'Descuenta un valor fijo'], ['percent', 'Descuenta un porcentaje']], ps.late_mode) +
      field('Cuánto descuenta', 'late_value', `inputmode="decimal" value="${ps.late_value || ''}" placeholder="0"`) + field('Valor de la hora extra', 'extra_hour_value', `inputmode="decimal" value="${ps.extra_hour_value || ''}" placeholder="0"`) +
      `<button type="submit" class="gw-btn gw-btn--secondary">Guardar reglas</button></form>${team}`;
    evDetail.querySelector('h2').focus && evDetail.scrollIntoView({ block: 'start' });
  }
  function backToList() { cur = null; evDetail.hidden = true; evDetail.innerHTML = ''; evList.hidden = false; loadEvents(); }
  const upload = (url, fd) => api(url, { method: 'POST', body: fd });

  function invoiceForm(inv) {
    const editing = !!inv;
    const html = '<div class="gw-ct__form">' + '<div class="gw-ct__two">' + field('Número de la factura', 'number', `required maxlength="60" value="${esc(inv ? inv.number : '')}"`) + field('Valor total', 'amount', `required inputmode="decimal" value="${inv ? inv.amount : ''}" placeholder="Por ejemplo 2.500.000"`) + '</div>' +
      '<div class="gw-ct__two">' + field('Fecha de emisión', 'issued_on', `type="date" required value="${inv ? inv.issued_on : todayIso()}"`) + field('Vence el', 'due_on', `type="date" value="${inv && inv.due_on ? inv.due_on : ''}"`, 'Opcional. El día siguiente te avisa si sigue con saldo.') + '</div>' +
      field('Concepto', 'concept', `maxlength="300" value="${esc(inv ? inv.concept : '')}" placeholder="Opcional"`) +
      (editing ? '' : '<div class="gw-field"><label class="gw-label" for="f_file">PDF de la factura</label><input class="gw-input" type="file" id="f_file" name="file" accept=".pdf,.jpg,.jpeg,.png,.webp"><p class="gw-hint">Máximo 10 MB.</p></div><label class="gw-check"><input type="checkbox" name="generate" value="1"> <span>No tengo el PDF: que Orum genere un documento de cobro</span></label><p class="gw-hint">El documento sale con la plantilla «Factura (documento de cobro)» que un administrador diseña en CRM › Productos › Plantillas (logo, colores y textos). Sin plantilla sale con un formato sencillo.</p>') + '</div>';
    openForm(editing ? 'Corregir la factura' : 'Registrar factura', html, 'Guardar', async (fd) => {
      const d = editing ? await sendJson('/api/accounting/invoices/' + inv.id, 'PUT', { number: fd.get('number'), amount: fd.get('amount'), issued_on: fd.get('issued_on'), due_on: fd.get('due_on') || null, concept: fd.get('concept') })
        : await upload(`/api/accounting/events/${cur.event.id}/invoices`, fd);
      toast(editing ? 'Factura corregida' : 'Factura registrada', 'success'); paintEvent(d);
    });
  }
  function collectForm(inv) {
    const html = '<div class="gw-ct__form"><p class="gw-modal__text">Factura ' + esc(inv.number) + ': falta por cobrar <strong>' + money(inv.pending) + '</strong>.</p><div class="gw-ct__two">' + field('Fecha del cobro', 'paid_on', `type="date" required value="${todayIso()}"`) + field('Valor recibido', 'amount', `required inputmode="decimal" value="${inv.pending}"`) + '</div>' +
      select('Medio de pago', 'method', [['', 'Sin especificar']].concat(cur.collect_methods.map((m) => [m, m.charAt(0).toUpperCase() + m.slice(1)])), '') + field('Nota', 'note', 'maxlength="300" placeholder="Opcional"') +
      '<div class="gw-field"><label class="gw-label" for="f_file">Soporte</label><input class="gw-input" type="file" id="f_file" name="file" accept=".pdf,.jpg,.jpeg,.png,.webp"><p class="gw-hint">Opcional. Máximo 10 MB.</p></div></div>';
    openForm('Registrar cobro', html, 'Registrar', async (fd) => { paintEvent(await upload(`/api/accounting/invoices/${inv.id}/collections`, fd)); toast('Cobro registrado', 'success'); });
  }
  async function costForm() {
    let names = [];
    try { names = (await api('/api/accounting/providers')).providers.map((p) => p.name); } catch (e) { names = []; }
    const html = '<div class="gw-ct__form"><div class="gw-ct__two">' + select('Tipo de gasto', 'category', cur.cost_categories, 'equipos') + field('Fecha', 'cost_date', `type="date" required value="${todayIso()}"`) + '</div>' +
      `<div class="gw-field"><label class="gw-label" for="f_provider">Proveedor</label><input class="gw-input" id="f_provider" name="provider" maxlength="200" list="ctProvList" placeholder="Escribe el nombre; si es nuevo, se guarda solo"><datalist id="ctProvList">${names.map((n) => `<option value="${esc(n)}"></option>`).join('')}</datalist></div>` +
      field('Detalle', 'description', 'maxlength="300" placeholder="Qué se pagó"') + field('Valor', 'amount', 'required inputmode="decimal" placeholder="Por ejemplo 350.000"') +
      '<div class="gw-field"><label class="gw-label" for="f_file">Soporte</label><input class="gw-input" type="file" id="f_file" name="file" accept=".pdf,.jpg,.jpeg,.png,.webp"><p class="gw-hint">Opcional. Máximo 10 MB.</p></div></div>';
    openForm('Registrar gasto del evento', html, 'Registrar', async (fd) => { paintEvent(await upload(`/api/accounting/events/${cur.event.id}/costs`, fd)); toast('Gasto registrado', 'success'); });
  }
  evDetail.addEventListener('click', async (e) => {
    const b = e.target.closest('[data-act]'); if (!b || !cur) return;
    const card = b.closest('[data-inv]'); const inv = card ? cur.invoices.find((i) => String(i.id) === card.dataset.inv) : null;
    const act = b.dataset.act;
    try {
      if (act === 'back') backToList();
      else if (act === 'newcost') costForm();
      else if (act === 'delcost') { if (await window.showConfirm('¿Quitar este gasto del evento?', { confirmLabel: 'Sí, quitar' })) { paintEvent(await api('/api/accounting/costs/' + b.dataset.cost, { method: 'DELETE' })); toast('Gasto quitado', 'success'); } }
      else if (act === 'newinv') invoiceForm(null);
      else if (act === 'edit' && inv) invoiceForm(inv);
      else if (act === 'collect' && inv) collectForm(inv);
      else if (act === 'void' && inv) { if (await window.showConfirm(`¿Anular la factura ${esc(inv.number)}? Deja de contar en los totales; la puedes recuperar después.`, { confirmLabel: 'Sí, anular' })) { paintEvent(await api(`/api/accounting/invoices/${inv.id}/void`, { method: 'POST' })); toast('Factura anulada', 'success'); } }
      else if (act === 'unvoid' && inv) { paintEvent(await api(`/api/accounting/invoices/${inv.id}/unvoid`, { method: 'POST' })); toast('Factura recuperada', 'success'); }
      else if (act === 'delcol') { if (await window.showConfirm('¿Quitar este cobro? El saldo de la factura vuelve a subir.', { confirmLabel: 'Sí, quitar' })) { paintEvent(await api('/api/accounting/collections/' + b.dataset.col, { method: 'DELETE' })); toast('Cobro quitado', 'success'); } }
    } catch (err) { fail(err); }
  });
  evDetail.addEventListener('submit', async (e) => {
    if (e.target.id !== 'ctPayCfg' || !cur) return;
    e.preventDefault(); const fd = new FormData(e.target);
    try { paintEvent(await sendJson(`/api/accounting/events/${cur.event.id}/pay-settings`, 'PUT', { late_mode: fd.get('late_mode'), late_value: fd.get('late_value'), extra_hour_value: fd.get('extra_hour_value') })); toast('Reglas de pago guardadas', 'success'); } catch (err) { fail(err); }
  });
  evDetail.addEventListener('change', async (e) => {
    const inp = e.target.closest('[data-rate]'); if (!inp || !cur) return;
    try { paintEvent(await sendJson(`/api/accounting/events/${cur.event.id}/rates/${inp.dataset.rate}`, 'PUT', { amount: inp.value.trim() || null })); toast('Valor acordado guardado', 'success'); } catch (err) { fail(err); }
  });

  /* ---------- Liquidación ---------- */
  const liqBody = $('ctLiqBody');
  let liq = [];
  async function loadPayroll() {
    liqBody.setAttribute('aria-busy', 'true');
    const p = new URLSearchParams(); if ($('ctLiqFrom').value) p.set('desde', $('ctLiqFrom').value); if ($('ctLiqTo').value) p.set('hasta', $('ctLiqTo').value); if ($('ctLiqPaid').checked) p.set('pagadas', 'true');
    try {
      const d = await api('/api/accounting/payroll?' + p.toString()); liq = d.people;
      $('ctLiqTotals').innerHTML = stat('Por pagar', money(d.total_owed)) + stat('Personas', String(d.people.filter((x) => x.owed > 0).length)) + ($('ctLiqPaid').checked ? stat('Ya pagado', money(d.total_paid)) : '');
      liqBody.innerHTML = d.people.length ? d.people.map((x) => `<details class="gw-ct__person" data-staff="${x.staff_id}"${d.people.length <= 3 ? ' open' : ''}><summary><span>${esc(x.name)} <span class="gw-ct__sub">${esc(x.username)}${x.has_payment_info ? '' : ' · sin datos de pago'}</span></span><span>${money(x.owed)}</span></summary><div>` +
        '<div class="gw-table-wrap"><table class="gw-table"><caption class="gw-sr-only">Jornadas de ' + esc(x.name) + '</caption><thead><tr><th scope="col">Pagar</th><th scope="col">Día</th><th scope="col">Evento</th><th scope="col">Jornada</th><th scope="col" class="gw-ct__num">Base</th><th scope="col" class="gw-ct__num">Extras</th><th scope="col" class="gw-ct__num">Descuento</th><th scope="col" class="gw-ct__num">Total</th></tr></thead><tbody>' +
        x.shifts.map((s) => `<tr><td>${s.paid ? '<span class="gw-badge gw-badge--ok">Pagada</span>' : `<input type="checkbox" data-shift="${s.id}" ${s.total > 0 ? 'checked' : ''} aria-label="Pagar la jornada del ${dmy(s.day)}">`}</td><td>${dmy(s.day)}</td><td>${esc(s.event_name)}</td><td>${esc(s.type_name)}<span class="gw-ct__sub">${esc(SHIFT[s.status] || '')}${SOURCE[s.source] ? ' · ' + SOURCE[s.source] : ''}${s.extra_hours ? ' · ' + s.extra_hours + ' h extra' : ''}</span></td><td class="gw-ct__num">${money(s.base)}</td><td class="gw-ct__num">${money(s.extra)}</td><td class="gw-ct__num">${s.discount ? '− ' + money(s.discount) : '—'}</td><td class="gw-ct__num"><strong>${money(s.total)}</strong></td></tr>`).join('') +
        `</tbody></table></div><div class="gw-ct__actions gw-ct__h3">${x.owed > 0 ? `<button type="button" class="gw-btn gw-btn--primary gw-btn--sm" data-act="pay">Marcar como pagadas</button><a class="gw-btn gw-btn--secondary gw-btn--sm" data-act="pdf" href="/api/accounting/staff/${x.staff_id}/cuenta-de-cobro.pdf?${p.toString().replace('pagadas=true', '')}" target="_blank" rel="noopener">${icon('download')} Cuenta de cobro</a>` : ''}<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-act="reveal">Ver datos de pago</button></div></div></details>`).join('')
        : empty('No hay jornadas por pagar en esas fechas. Las marca el coordinador en «Usuarios del evento › Jornadas».');
    } catch (e) { liqBody.innerHTML = empty(e.message); }
    liqBody.removeAttribute('aria-busy');
    loadPayouts();
  }
  async function loadPayouts() {
    try {
      const d = await api('/api/accounting/payouts');
      $('ctPayouts').innerHTML = d.payouts.length ? '<div class="gw-table-wrap"><table class="gw-table"><caption class="gw-sr-only">Pagos hechos</caption><thead><tr><th scope="col">Fecha</th><th scope="col">Persona</th><th scope="col" class="gw-ct__num">Valor</th><th scope="col">Nota</th><th scope="col">Acciones</th></tr></thead><tbody>' +
        d.payouts.map((p) => `<tr data-payout="${p.id}" data-staff="${p.staff_id}"><td>${dmy(p.paid_on)}</td><td>${esc(p.name)}</td><td class="gw-ct__num">${money(p.amount)}</td><td>${esc(p.note)}</td><td><span class="gw-ct__actions"><a class="gw-btn gw-btn--ghost gw-btn--sm" href="/api/accounting/staff/${p.staff_id}/cuenta-de-cobro.pdf?payout_id=${p.id}" target="_blank" rel="noopener">Cuenta de cobro</a>${p.has_file ? `<a class="gw-btn gw-btn--ghost gw-btn--sm" href="/api/accounting/payouts/${p.id}/file" target="_blank" rel="noopener">Comprobante</a>` : ''}<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-act="undo">Deshacer</button></span></td></tr>`).join('') + '</tbody></table></div>' : empty('Todavía no se ha registrado ningún pago.');
    } catch (e) { $('ctPayouts').innerHTML = empty(e.message); }
  }
  async function reveal(staffId) {
    try {
      const d = await api(`/api/accounting/staff/${staffId}/payment/reveal`);
      openForm('Datos de pago', `<p class="gw-modal__text">Número de cuenta: <strong>${esc(d.account_number || 'No registrado')}</strong></p><p class="gw-modal__text">Documento: <strong>${esc(d.doc_number || 'No registrado')}</strong></p><p class="gw-hint">Quedó registrado que consultaste estos datos.</p>`, '', null);
    } catch (e) { fail(e); }
  }
  $('ctLiqFilter').addEventListener('submit', (e) => { e.preventDefault(); loadPayroll(); });
  liqBody.addEventListener('click', (e) => {
    const b = e.target.closest('[data-act]'); if (!b) return;
    const box = b.closest('[data-staff]'); const person = liq.find((x) => String(x.staff_id) === box.dataset.staff);
    if (b.dataset.act === 'reveal') { e.preventDefault(); reveal(box.dataset.staff); return; }
    if (b.dataset.act !== 'pay' || !person) return;
    const ids = Array.from(box.querySelectorAll('[data-shift]:checked')).map((c) => c.dataset.shift);
    if (!ids.length) { toast('Marca al menos una jornada para pagar', 'error'); return; }
    const total = person.shifts.filter((s) => ids.includes(String(s.id))).reduce((a, s) => a + s.total, 0);
    openForm('Marcar como pagadas', `<div class="gw-ct__form"><p class="gw-modal__text">${esc(person.name)}: ${ids.length} jornada(s) por <strong>${money(total)}</strong>.</p>` + field('Fecha del pago', 'paid_on', `type="date" required value="${todayIso()}"`) + field('Nota', 'note', 'maxlength="300" placeholder="Opcional: número de la transferencia"') +
      '<div class="gw-field"><label class="gw-label" for="f_file">Comprobante</label><input class="gw-input" type="file" id="f_file" name="file" accept=".pdf,.jpg,.jpeg,.png,.webp"><p class="gw-hint">Opcional. Máximo 10 MB.</p></div></div>', 'Marcar como pagadas', async (fd) => {
      fd.set('staff_id', person.staff_id); fd.set('shift_ids', ids.join(','));
      await upload('/api/accounting/payouts', fd); toast('Pago registrado', 'success'); loadPayroll();
    });
  });
  $('ctPayouts').addEventListener('click', async (e) => {
    const b = e.target.closest('[data-act="undo"]'); if (!b) return;
    const row = b.closest('[data-payout]');
    if (!(await window.showConfirm('¿Deshacer este pago? Sus jornadas vuelven a quedar por pagar.', { confirmLabel: 'Sí, deshacer' }))) return;
    try { await api(`/api/accounting/payouts/${row.dataset.payout}/undo`, { method: 'POST' }); toast('Pago deshecho', 'success'); loadPayroll(); } catch (err) { fail(err); }
  });

  /* ---------- Resultado (tablero de gerencia) ---------- */
  const resBody = $('ctResBody');
  let res = null;
  const pct = (v) => (v == null ? '—' : String(v).replace('.', ',') + ' %');
  const MONTHS = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'];
  const monthName = (m) => { const p = String(m).split('-'); return `${MONTHS[Number(p[1]) - 1] || ''} ${p[0]}`; };
  function paintResult() {
    if (!res) return;
    const t = res.totals, view = $('ctResView').value;
    $('ctResTotals').innerHTML = stat('Cotizado', money(t.quoted)) + stat('Facturado', money(t.invoiced)) + stat('Cobrado', money(t.collected)) + stat('Gastos', money(t.costs)) + stat('Utilidad', money(t.profit), t.profit < 0) + stat('Margen', pct(t.margin), t.margin != null && t.margin < 0);
    const rows = res[view];
    const first = view === 'events' ? 'Evento' : (view === 'by_client' ? 'Cliente' : 'Mes');
    const label = (r) => view === 'events' ? `<strong>${esc(r.name)}</strong><span class="gw-ct__sub">${esc(r.client)} · ${dmy(r.start)}${r.income_basis === 'cotizado' ? ' · sin facturar' : ''}</span>${r.leg_staff_skipped ? `<span class="gw-ct__sub">No se sumaron ${money(r.leg_staff_skipped)} de «Digitadores» de la legalización: ya están en las jornadas.</span>` : ''}` : (view === 'by_client' ? `<strong>${esc(r.client || 'Sin cliente')}</strong><span class="gw-ct__sub">${r.events} evento(s)</span>` : `<strong>${esc(monthName(r.month))}</strong><span class="gw-ct__sub">${r.events} evento(s)</span>`);
    resBody.innerHTML = rows.length ? `<div class="gw-table-wrap"><table class="gw-table"><caption class="gw-sr-only">Resultado por ${first.toLowerCase()}</caption><thead><tr><th scope="col">${first}</th><th scope="col" class="gw-ct__num">Cotizado</th><th scope="col" class="gw-ct__num">Facturado</th><th scope="col" class="gw-ct__num">Cobrado</th><th scope="col" class="gw-ct__num">Digitadores</th><th scope="col" class="gw-ct__num">Proveedores</th><th scope="col" class="gw-ct__num">Legalizaciones</th><th scope="col" class="gw-ct__num">Infraestructura</th><th scope="col" class="gw-ct__num">Utilidad</th><th scope="col" class="gw-ct__num">Margen</th></tr></thead><tbody>` +
      rows.map((r) => `<tr${view === 'events' ? ` class="gw-ct__row" data-ev="${r.id}" tabindex="0" role="button" aria-label="Abrir ${esc(r.name)}"` : ''}><td>${label(r)}</td><td class="gw-ct__num">${money(r.quoted)}</td><td class="gw-ct__num">${money(r.invoiced)}</td><td class="gw-ct__num">${money(r.collected)}</td><td class="gw-ct__num">${money(r.staff)}</td><td class="gw-ct__num">${money(r.providers)}</td><td class="gw-ct__num">${money(r.legalizations)}</td><td class="gw-ct__num">${money(r.infra)}</td><td class="gw-ct__num">${r.profit < 0 ? `<span class="gw-badge gw-badge--err">${money(r.profit)}</span>` : `<strong>${money(r.profit)}</strong>`}</td><td class="gw-ct__num">${pct(r.margin)}</td></tr>`).join('') + '</tbody></table></div>'
      : empty('No hay eventos en esas fechas.');
  }
  async function loadResult() {
    resBody.setAttribute('aria-busy', 'true');
    const p = new URLSearchParams(); if ($('ctResFrom').value) p.set('desde', $('ctResFrom').value); if ($('ctResTo').value) p.set('hasta', $('ctResTo').value);
    try { res = await api('/api/accounting/management?' + p.toString()); if (!$('ctResFrom').value) $('ctResFrom').value = res.from; if (!$('ctResTo').value) $('ctResTo').value = res.to; paintResult(); }
    catch (e) { resBody.innerHTML = empty(e.message); }
    resBody.removeAttribute('aria-busy');
  }
  $('ctResFilter').addEventListener('submit', (e) => { e.preventDefault(); loadResult(); });
  $('ctResView').addEventListener('change', paintResult);
  const openFromResult = (r) => { showTab('eventos'); openEvent(r.dataset.ev); };
  resBody.addEventListener('click', (e) => { const r = e.target.closest('[data-ev]'); if (r) openFromResult(r); });
  resBody.addEventListener('keydown', (e) => { if (e.key !== 'Enter' && e.key !== ' ') return; const r = e.target.closest('[data-ev]'); if (r) { e.preventDefault(); openFromResult(r); } });

  /* ---------- Digitadores ---------- */
  const dirBody = $('ctDirBody');
  let dir = [], methods = [];
  const METHOD = { banco: 'Banco', nequi: 'Nequi', daviplata: 'Daviplata', efectivo: 'Efectivo' };
  async function loadDir() {
    dirBody.setAttribute('aria-busy', 'true');
    try {
      const d = await api('/api/accounting/staff?q=' + encodeURIComponent($('ctDirQ').value.trim())); dir = d.staff; methods = d.methods;
      dirBody.innerHTML = dir.length ? '<div class="gw-table-wrap"><table class="gw-table"><caption class="gw-sr-only">Directorio de digitadores</caption><thead><tr><th scope="col">Persona</th><th scope="col">Contacto</th><th scope="col" class="gw-ct__num">Tarifa propia</th><th scope="col">Se le paga en</th><th scope="col" class="gw-ct__num">Se le debe</th><th scope="col">Acciones</th></tr></thead><tbody>' +
        dir.map((s) => `<tr data-staff="${s.staff_id}"><td><strong>${esc(s.name)}</strong><span class="gw-ct__sub">${esc(s.username)}${s.archived ? ' · cuenta archivada' : ''}</span></td><td>${esc(s.phone)}<span class="gw-ct__sub">${esc(s.email)}</span></td><td class="gw-ct__num">${s.own_rate != null ? money(s.own_rate) : '—'}</td><td>${s.method ? esc(s.method === 'banco' ? (s.bank || 'Banco') : METHOD[s.method]) + (s.account_last4 ? ' ····' + esc(s.account_last4) : '') : '<span class="gw-badge gw-badge--warn">Sin datos</span>'}</td><td class="gw-ct__num">${money(s.owed)}</td><td><button type="button" class="gw-btn gw-btn--secondary gw-btn--sm" data-act="editpay">Editar</button></td></tr>`).join('') + '</tbody></table></div>'
        : empty('No hay digitadores con ese nombre.');
    } catch (e) { dirBody.innerHTML = empty(e.message); }
    dirBody.removeAttribute('aria-busy');
  }
  $('ctDirFilter').addEventListener('submit', (e) => { e.preventDefault(); loadDir(); });
  dirBody.addEventListener('click', (e) => {
    const b = e.target.closest('[data-act="editpay"]'); if (!b) return;
    const s = dir.find((x) => String(x.staff_id) === b.closest('[data-staff]').dataset.staff); if (!s) return;
    const html = '<div class="gw-ct__form">' + field('Tarifa propia por jornada completa', 'own_rate', `inputmode="decimal" value="${s.own_rate != null ? s.own_rate : ''}" placeholder="Vacío = se usa el valor del tipo de jornada"`) +
      '<div class="gw-ct__two">' + select('Se le paga en', 'method', [['', 'Sin definir']].concat(methods.map((m) => [m, METHOD[m] || m])), s.method) + select('Tipo de cuenta', 'account_type', [['', 'No aplica'], ['ahorros', 'Ahorros'], ['corriente', 'Corriente']], s.account_type) + '</div>' +
      '<div class="gw-ct__two">' + field('Banco', 'bank', `maxlength="80" value="${esc(s.bank)}"`) + field('Número de cuenta o celular', 'account_number', `maxlength="40" inputmode="numeric" placeholder="${s.account_last4 ? 'Guardado ····' + esc(s.account_last4) : 'Sin guardar'}"`, 'Déjalo vacío para no cambiarlo.') + '</div>' +
      '<div class="gw-ct__two">' + field('Titular de la cuenta', 'holder_name', `maxlength="200" value="${esc(s.holder_name)}" placeholder="Si es distinto a la persona"`) + field('Documento del titular', 'doc_number', `maxlength="40" placeholder="${s.has_doc ? 'Guardado' : 'Opcional'}"`) + '</div>' +
      '<div class="gw-ct__two">' + field('Teléfono', 'contact_phone', `maxlength="40" value="${esc(s.phone)}"`) + field('Correo', 'contact_email', `type="email" maxlength="200" value="${esc(s.email)}"`) + '</div></div>';
    openForm('Datos de pago de ' + s.name, html, 'Guardar', async (fd) => {
      const body = {}; fd.forEach((v, k) => { body[k] = typeof v === 'string' ? v.trim() : v; });
      if (body.own_rate === '') body.own_rate = null;
      await sendJson(`/api/accounting/staff/${s.staff_id}/payment`, 'PUT', body); toast('Datos de pago guardados', 'success'); loadDir();
    });
  });

  /* ---------- Tipos de jornada ---------- */
  const tiposBody = $('ctTiposBody');
  function paintTypes(types) {
    tiposBody.innerHTML = '<div class="gw-table-wrap"><table class="gw-table"><caption class="gw-sr-only">Tipos de jornada</caption><thead><tr><th scope="col">Tipo</th><th scope="col" class="gw-ct__num">Valor</th><th scope="col" class="gw-ct__num">Parte</th><th scope="col">Se ofrece</th></tr></thead><tbody>' +
      types.map((t) => `<tr data-type="${t.id}"><td><input class="gw-input" data-f="name" maxlength="60" value="${esc(t.name)}" aria-label="Nombre del tipo de jornada"></td><td class="gw-ct__num"><input class="gw-input gw-ct__input" data-f="amount" inputmode="decimal" value="${t.amount}" aria-label="Valor de ${esc(t.name)}"></td><td class="gw-ct__num"><input class="gw-input gw-ct__input" data-f="factor" inputmode="decimal" value="${String(t.factor).replace('.', ',')}" aria-label="Parte de la jornada de ${esc(t.name)}"></td><td><label class="gw-check"><input type="checkbox" data-f="active" ${t.active ? 'checked' : ''}> <span>Al coordinador</span></label></td></tr>`).join('') + '</tbody></table></div><p class="gw-hint">Cambia un valor y sal de la casilla para guardarlo. Lo ya pagado no cambia.</p>';
    tiposBody.removeAttribute('aria-busy');
  }
  async function loadTypes() { try { paintTypes((await api('/api/accounting/shift-types')).types); } catch (e) { tiposBody.innerHTML = empty(e.message); } }
  tiposBody.addEventListener('change', async (e) => {
    const inp = e.target.closest('[data-f]'); if (!inp) return;
    const body = {}; body[inp.dataset.f] = inp.type === 'checkbox' ? inp.checked : inp.value.trim();
    try { paintTypes((await sendJson('/api/accounting/shift-types/' + inp.closest('[data-type]').dataset.type, 'PUT', body)).types); toast('Guardado', 'success'); } catch (err) { fail(err); loadTypes(); }
  });
  $('ctTipoNew').addEventListener('submit', async (e) => {
    e.preventDefault();
    try { paintTypes((await sendJson('/api/accounting/shift-types', 'POST', { name: $('ctTipoName').value, amount: $('ctTipoAmount').value || 0, factor: $('ctTipoFactor').value || 1 })).types); $('ctTipoName').value = ''; $('ctTipoAmount').value = ''; toast('Tipo de jornada agregado', 'success'); } catch (err) { fail(err); }
  });

  /* ---------- arranque ---------- */
  loaders.eventos = () => { if (!cur) loadEvents(); };
  loaders.resultado = loadResult; loaders.liquidacion = loadPayroll; loaders.digitadores = loadDir; loaders.tipos = loadTypes;
  const wanted = new URLSearchParams(location.search).get('evento');
  showTab((location.hash || '').replace('#', '') || 'eventos');
  if (wanted && /^\d+$/.test(wanted)) openEvent(wanted);
})();
