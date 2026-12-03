/* Asamblea, pantalla del operador (/kiosk/<id>/asamblea; docs/30 fase 6): preguntas (crear, ordenar, abrir, cerrar, agregar opciones en vivo), votantes (peso, peso extra, poderes, enlaces),
   voto por el operador y ajustes (quórum, tope de poderes, área delimitada, pantalla pública). Con una votación abierta refresca cada 3 s por la puerta de inactividad (GW.poll); sin
   votación abierta o sin uso de la pestaña no consulta nada. Delegación de eventos; avisos con toast.js. */
(function () {
  'use strict';
  const root = document.getElementById('asRoot');
  if (!root) return;
  const eventId = root.dataset.event, API = `/api/events/${eventId}/assembly`;
  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const toast = (m, k) => { if (window.showToast) window.showToast(m, k); };
  const num = (v) => Number(v || 0).toLocaleString('es-CO', { maximumFractionDigits: 4 });
  const STATUS = { draft: 'Borrador', open: 'Abierta', closed: 'Cerrada' };
  const HINT = { simple: 'Gana la opción con más peso entre quienes votaron. Las abstenciones no cuentan.', absolute: 'La opción necesita más de la mitad del peso de los presentes y representados.', qualified: 'La opción necesita ese porcentaje del peso TOTAL de la asamblea, estén o no.' };
  const PRES = { present: ['ok', 'Presente'], proxy: ['info', 'Por poder'], absent: ['', 'Ausente'] };
  let data = null, voters = [], formReady = false, polling = false, dragId = null, geoSaved = { polygon: [] }, mapOpen = false;

  async function api(url, opts) {
    let res;
    try { res = await fetch(url, Object.assign({ cache: 'no-store' }, opts || {})); } catch (e) { throw new Error('No hay conexión. Revisa el internet e inténtalo de nuevo.'); }
    let d = null; try { d = await res.json(); } catch (e) { d = null; }
    if (!res.ok) throw new Error((d && typeof d.detail === 'string' && d.detail) || 'No se pudo completar la acción.');
    return d;
  }
  const send = (url, method, body) => api(url, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  const fail = (e) => toast(e.message, 'error');

  /* ---------- pestañas ---------- */
  /* Las pestañas las maneja el motor común (static/js/params-save.js: recuerda la última, teclado y barra de guardado única); aquí solo se carga lo de la pestaña que se abre. */
  const showTab = (name) => { const t = root.querySelector('[role="tab"][data-tab="' + name + '"]'); if (t) t.click(); };
  root.addEventListener('gw:tabshow', (e) => { const name = e.target.dataset.tab; if (name === 'votantes') loadVoters(); if (name === 'ajustes' && mapOpen) window.AsMap.resize(); });

  /* ---------- quórum y preguntas ---------- */
  function quorumHtml(q) {
    return `<div class="gw-as__stat gw-as__stat--${q.reached ? 'ok' : 'no'}"><span>Quórum (${q.basis === 'weight' ? 'por coeficientes' : 'por personas'}, más del ${num(q.required)} %)</span><strong>${q.reached ? 'Alcanzado' : 'Pendiente'}</strong></div>` +
      `<div class="gw-as__stat"><span>Personas presentes o representadas</span><strong>${q.present_people} de ${q.total_people}</strong></div>` +
      `<div class="gw-as__stat"><span>Coeficientes presentes</span><strong>${num(q.weight_percent)} %</strong></div><div class="gw-as__stat"><span>Por poder</span><strong>${q.by_proxy_people}</strong></div>`;
  }
  function questionHtml(q, n) {
    const r = q.result, closed = q.status === 'closed';
    const bars = q.status === 'draft' ? `<p class="gw-as__sub">Opciones: ${q.options.map((o) => esc(o.text)).join(' · ')}</p>`
      : `<div class="gw-as__bars">${r.options.map((o) => `<div class="gw-as__opt" data-win="${closed && r.winner === o.id ? 1 : 0}"><strong>${esc(o.text)}</strong><span class="gw-as__track"><span class="gw-as__fill" data-w="${Math.min(100, o.percent)}"></span></span><span class="gw-as__num">${num(o.percent)} % · ${o.votes} voto(s) · peso ${num(o.weight)}</span></div>`).join('')}</div>` +
        `<p class="gw-as__sub">Han votado ${q.participation.votes} (${num(q.participation.weight_percent)} % de los coeficientes)${q.by_proxy ? ` · ${q.by_proxy} por poder` : ''}${q.by_operator ? ` · ${q.by_operator} por el operador` : ''}${q.participation.annulled ? ` · ${q.participation.annulled} anulado(s) por ubicación` : ''}</p>` +
        (closed ? `<p><span class="gw-badge ${r.approved === true || (r.approved == null && r.winner) ? 'gw-badge--ok' : 'gw-badge--warn'}">${esc(r.decision)}</span></p>` : `<p class="gw-as__sub">Si se cerrara ahora: <strong>${esc(r.decision)}</strong></p>`);
    const actions = [];
    if (q.status === 'draft') actions.push('<button type="button" class="gw-btn gw-btn--primary gw-btn--sm" data-act="open">Abrir la votación</button>', '<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-act="delete">Borrar</button>');
    if (q.status === 'open') actions.push('<button type="button" class="gw-btn gw-btn--primary gw-btn--sm" data-act="close">Cerrar la votación</button>', '<button type="button" class="gw-btn gw-btn--secondary gw-btn--sm" data-act="opvote">Votar por alguien sin celular</button>');
    if (q.status !== 'closed' && q.kind !== 'yes_no') actions.push('<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-act="addopt">Agregar opción</button>');
    return `<article class="gw-as__q" data-q="${q.id}" data-status="${q.status}"${q.status === 'draft' ? ' draggable="true"' : ''}><div class="gw-as__qhead"><div><h3>${n}. ${esc(q.text)}</h3><span class="gw-as__sub">${esc(q.kind_label)} · ${esc(q.majority_label)}${q.majority === 'qualified' ? ' (' + num(q.majority_percent) + ' %)' : ''}${q.secret ? ' · voto secreto' : ''}${q.status === 'draft' ? ' · arrástrala para cambiar el orden' : ''}</span></div><span class="gw-badge ${q.status === 'open' ? 'gw-badge--ok' : ''}">${STATUS[q.status]}</span></div>${bars}<div class="gw-as__actions">${actions.join('')}</div></article>`;
  }
  function paint(d) {
    data = d;
    $('asQuorum').innerHTML = quorumHtml(d.quorum);
    const box = $('asQuestions');
    box.innerHTML = d.questions.length ? d.questions.map((q, i) => questionHtml(q, i + 1)).join('') : `<p class="gw-as__empty">${d.voters ? 'Todavía no hay preguntas. Agrega la primera aquí abajo.' : 'Empieza por la pestaña «Votantes»: trae a las personas del evento y ponles su peso. Luego agrega las preguntas aquí abajo.'}</p>`;
    box.removeAttribute('aria-busy');
    box.querySelectorAll('[data-w]').forEach((el) => { el.style.width = el.dataset.w + '%'; });
    const open = d.questions.filter((q) => q.status === 'open').length;
    $('asTabVotSum').textContent = d.questions.length ? `${d.questions.length} pregunta(s)${open ? ` · ${open} abierta(s)` : ''}` : 'Preguntas y resultados';
    $('asTabPerSum').textContent = d.voters ? `${d.voters} votante(s)` : 'Peso, poderes y enlaces';
    if (!formReady) {
      formReady = true;
      $('asKind').innerHTML = d.kinds.map((k) => `<option value="${k.key}">${esc(k.label)}</option>`).join('');
      $('asMajority').innerHTML = d.majorities.map((k) => `<option value="${k.key}">${esc(k.label)}</option>`).join('');
      const s = d.settings;
      $('asBasis').value = s.quorum_basis; $('asQPercent').value = s.quorum_percent; $('asMaxProxies').value = s.max_proxies; $('asGeo').checked = s.geo.enabled;
      $('asLat').value = s.geo.lat == null ? '' : s.geo.lat; $('asLng').value = s.geo.lng == null ? '' : s.geo.lng; $('asRadius').value = s.geo.radius_m;
      geoSaved = s.geo; mapState(s.geo.polygon.length);
      paintForm();
    }
    const url = d.display_url;
    $('asDisplayUrl').textContent = url || 'Todavía no se ha creado el enlace.'; $('asLinkMake').hidden = !!url; $('asLinkCopy').hidden = !url; $('asOpenDisplay').hidden = !url; if (url) $('asOpenDisplay').href = url;
    if (open && !polling) {
      polling = true;
      const tick = () => { if (!polling || document.hidden || document.querySelector('.gw-modal-backdrop[data-open="true"]')) return; api(API).then(paint).catch(() => {}); };
      if (window.GW && window.GW.poll) window.GW.poll(tick, 3000);
    }
    if (!open) polling = false;
  }
  function paintForm() {
    $('asOptionsBox').hidden = $('asKind').value === 'yes_no';
    $('asPercentBox').hidden = $('asMajority').value !== 'qualified';
    $('asMajorityHint').textContent = HINT[$('asMajority').value] || '';
  }
  $('asKind').addEventListener('change', paintForm); $('asMajority').addEventListener('change', paintForm);
  async function addQuestion(openNow) {
    const body = { text: $('asText').value, kind: $('asKind').value, majority: $('asMajority').value, secret: $('asSecret').checked };
    if (body.kind !== 'yes_no') body.options = $('asOptions').value.split('\n').map((x) => x.trim()).filter(Boolean);
    if (body.majority === 'qualified') body.majority_percent = Number($('asPercent').value) || 70;
    try {
      let d = await send(`${API}/questions`, 'POST', body);
      if (openNow) { const last = d.questions[d.questions.length - 1]; d = await api(`${API}/questions/${last.id}/open`, { method: 'POST' }); }
      paint(d); $('asText').value = ''; $('asOptions').value = ''; toast(openNow ? 'Votación abierta' : 'Pregunta agregada', 'success');
    } catch (e) { fail(e); }
  }
  $('asNew').addEventListener('submit', (e) => { e.preventDefault(); addQuestion(false); });
  $('asNewOpen').addEventListener('click', () => addQuestion(true));

  async function operatorVote(q) {
    const who = await window.showPrompt('Escribe el nombre o la unidad de la persona que va a votar.', { title: 'Votar por alguien sin celular', confirmLabel: 'Buscar' });
    if (!who) return;
    let list;
    try { list = (await api(`${API}/voters?q=${encodeURIComponent(who)}`)).voters; } catch (e) { fail(e); return; }
    if (!list.length) { toast('No hay ningún votante con ese nombre o unidad', 'error'); return; }
    if (list.length > 1) { toast(`Hay ${list.length} personas con ese texto: escribe algo más preciso (por ejemplo la unidad completa)`, 'error'); return; }
    const v = list[0];
    const pick = await window.showPrompt(`${esc(v.name)}${v.unit ? ' (' + esc(v.unit) + ')' : ''}, peso ${num(v.total_weight)}${v.represents ? `, lleva ${v.represents} poder(es)` : ''}. Escribe el NÚMERO de la opción: ${q.options.map((o, i) => `${i + 1} = ${esc(o.text)}`).join(' · ')}${q.kind === 'multiple' ? ' (varias separadas por coma)' : ''}`,
      { title: 'Voto por el operador', confirmLabel: 'Registrar voto', validate: (t) => (t.split(',').every((x) => /^\d+$/.test(x.trim()) && q.options[Number(x.trim()) - 1]) ? '' : 'Escribe el número de una opción de la lista') });
    if (!pick) return;
    try { const d = await send(`${API}/questions/${q.id}/vote`, 'POST', { voter_id: v.id, options: pick.split(',').map((x) => q.options[Number(x.trim()) - 1].id) }); paint(d); toast(`Voto registrado${d.cast.proxies ? ` (y ${d.cast.proxies} por poder)` : ''}`, 'success'); } catch (e) { fail(e); }
  }
  $('asQuestions').addEventListener('click', async (e) => {
    const b = e.target.closest('[data-act]'); if (!b || !data) return;
    const id = b.closest('[data-q]').dataset.q, q = data.questions.find((x) => String(x.id) === id), act = b.dataset.act;
    try {
      if (act === 'open') { paint(await api(`${API}/questions/${id}/open`, { method: 'POST' })); toast('Votación abierta', 'success'); }
      else if (act === 'close') { if (await window.showConfirm('¿Cerrar esta votación? El resultado queda definitivo y ya nadie más puede votar.', { confirmLabel: 'Sí, cerrar' })) { paint(await api(`${API}/questions/${id}/close`, { method: 'POST' })); toast('Votación cerrada', 'success'); } }
      else if (act === 'delete') { if (await window.showConfirm('¿Borrar esta pregunta?', { confirmLabel: 'Sí, borrar' })) paint(await api(`${API}/questions/${id}`, { method: 'DELETE' })); }
      else if (act === 'addopt') { const t = await window.showPrompt('Escribe la opción nueva. Quienes ya votaron conservan su voto.', { title: 'Agregar opción', confirmLabel: 'Agregar' }); if (t) { paint(await send(`${API}/questions/${id}/options`, 'POST', { text: t })); toast('Opción agregada', 'success'); } }
      else if (act === 'opvote') operatorVote(q);
    } catch (err) { fail(err); }
  });
  // ordenar las preguntas en borrador arrastrándolas
  const qbox = $('asQuestions');
  qbox.addEventListener('dragstart', (e) => { const a = e.target.closest('[data-q][draggable]'); if (!a) return; dragId = a.dataset.q; a.classList.add('dragging'); });
  qbox.addEventListener('dragend', () => { dragId = null; qbox.querySelectorAll('.dragging').forEach((x) => x.classList.remove('dragging')); });
  qbox.addEventListener('dragover', (e) => { if (dragId) e.preventDefault(); });
  qbox.addEventListener('drop', async (e) => {
    const over = e.target.closest('[data-q]'); if (!dragId || !over || over.dataset.q === dragId) return;
    e.preventDefault();
    const ids = data.questions.map((q) => String(q.id)).filter((i) => i !== dragId); ids.splice(ids.indexOf(over.dataset.q), 0, dragId);
    try { paint(await send(`${API}/questions/reorder`, 'POST', { ids: ids.map(Number) })); } catch (err) { fail(err); }
  });

  /* ---------- votantes ---------- */
  function votersHtml(d) {
    voters = d.voters;
    if (!d.total) return '<p class="gw-as__empty">Todavía no hay votantes. Pulsa «Traer a las personas del evento».</p>';
    return '<div class="gw-table-wrap"><table class="gw-table"><caption class="gw-sr-only">Votantes de la asamblea</caption><thead><tr><th scope="col">Persona</th><th scope="col">Unidad</th><th scope="col">Peso</th><th scope="col">Peso extra</th><th scope="col">Asistencia</th><th scope="col">Poder</th><th scope="col">Acciones</th></tr></thead><tbody>' +
      d.voters.map((v) => { const [k, label] = PRES[v.presence] || ['', v.presence];
        return `<tr data-voter="${v.id}"><td><strong>${esc(v.name)}</strong>${v.represents ? `<span class="gw-as__sub">Lleva ${v.represents} poder(es)</span>` : ''}</td><td><input class="gw-input" data-f="unit" maxlength="80" value="${esc(v.unit)}" aria-label="Unidad de ${esc(v.name)}"></td><td><input class="gw-input gw-as__w" data-f="weight" inputmode="decimal" value="${String(v.weight).replace('.', ',')}" aria-label="Peso de ${esc(v.name)}"></td><td><input class="gw-input gw-as__w" data-f="extra_weight" inputmode="decimal" value="${v.extra_weight ? String(v.extra_weight).replace('.', ',') : ''}" placeholder="0" aria-label="Peso extra de ${esc(v.name)}"></td><td><span class="gw-badge ${k ? 'gw-badge--' + k : ''}">${label}</span></td><td>${v.proxy_to ? `A ${esc(v.proxy_to.name || v.proxy_to.unit)}${v.proxy_has_file ? ` · <a href="${API}/voters/${v.id}/proxy-file" target="_blank" rel="noopener">soporte</a>` : ''}` : '—'}</td><td><span class="gw-as__actions">${v.proxy_to ? '<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-act="unproxy">Quitar poder</button>' : '<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-act="proxy">Dar poder</button>'}${v.url ? `<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-copy="${esc(v.url)}">Copiar enlace</button>` : ''}<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-act="remove">Quitar</button></span></td></tr>`; }).join('') +
      `</tbody></table></div><p class="gw-hint">Cambia la unidad o el peso y sal de la casilla para guardar. El peso extra es el que la asamblea le da a alguien aparte de su coeficiente y de sus poderes.${d.total > d.shown ? ` Se muestran ${d.shown} de ${d.total}: busca para encontrar a alguien.` : ''}</p>`;
  }
  function paintVoters(d) { $('asVoters').innerHTML = votersHtml(d); if (d.quorum) $('asQuorum').innerHTML = quorumHtml(d.quorum); $('asTabPerSum').textContent = d.total ? `${d.total} votante(s)` : 'Peso, poderes y enlaces'; }
  async function loadVoters() { try { paintVoters(await api(`${API}/voters?q=${encodeURIComponent($('asVoterQ').value.trim())}`)); } catch (e) { $('asVoters').innerHTML = `<p class="gw-as__empty">${esc(e.message)}</p>`; } }
  $('asVoterFilter').addEventListener('submit', (e) => { e.preventDefault(); loadVoters(); });
  $('asSync').addEventListener('click', async () => { try { const d = await api(`${API}/voters/sync`, { method: 'POST' }); $('asVoterQ').value = ''; paintVoters(d); toast(d.created ? `${d.created} votante(s) agregados` : 'Todas las personas del evento ya eran votantes', d.created ? 'success' : 'info'); } catch (e) { fail(e); } });
  $('asImport').addEventListener('change', async (e) => {
    const file = e.target.files[0]; if (!file) return;
    const fd = new FormData(); fd.append('file', file);
    try { const d = await api(`${API}/voters/import`, { method: 'POST', body: fd }); $('asVoterQ').value = ''; paintVoters(d); toast(`Excel cargado: ${d.created} nuevo(s)${d.not_in_event ? `, ${d.not_in_event} cédula(s) que no están en el evento` : ''}${d.bad_weight ? `, ${d.bad_weight} con coeficiente inválido` : ''}`, d.not_in_event || d.bad_weight ? 'info' : 'success'); } catch (err) { fail(err); }
    e.target.value = '';
  });
  $('asSend').addEventListener('click', async () => {
    if (!(await window.showConfirm('¿Enviar a cada votante su enlace personal por correo? Solo a quienes tienen correo en el evento.', { confirmLabel: 'Sí, enviar' }))) return;
    try { const d = await api(`${API}/voters/send-links`, { method: 'POST' }); toast(`${d.queued} correo(s) en camino${d.without_email ? ` · ${d.without_email} persona(s) sin correo` : ''}`, 'success'); } catch (e) { fail(e); }
  });
  $('asVoters').addEventListener('change', async (e) => {
    const inp = e.target.closest('[data-f]'); if (!inp) return;
    const body = {}; body[inp.dataset.f] = inp.value.trim();
    try { paintVoters(await send(`${API}/voters/${inp.closest('[data-voter]').dataset.voter}`, 'PUT', body)); toast('Guardado', 'success'); } catch (err) { fail(err); loadVoters(); }
  });
  $('asVoters').addEventListener('click', async (e) => {
    const copy = e.target.closest('[data-copy]');
    if (copy) { const ok = window.copyText ? await window.copyText(copy.dataset.copy) : false; toast(ok ? 'Enlace copiado' : 'No se pudo copiar', ok ? 'success' : 'error'); return; }
    const b = e.target.closest('[data-act]'); if (!b) return;
    const id = b.closest('[data-voter]').dataset.voter, v = voters.find((x) => String(x.id) === id);
    try {
      if (b.dataset.act === 'remove') { if (await window.showConfirm(`¿Quitar a ${esc(v.name)} de la asamblea?`, { confirmLabel: 'Sí, quitar' })) paintVoters(await api(`${API}/voters/${id}`, { method: 'DELETE' })); }
      else if (b.dataset.act === 'unproxy') { paintVoters(await api(`${API}/voters/${id}/proxy`, { method: 'DELETE' })); toast('Poder quitado', 'success'); }
      else if (b.dataset.act === 'proxy') {
        const who = await window.showPrompt(`¿A quién le da poder ${esc(v.name)}? Escribe el nombre o la unidad de quien lo va a representar.`, { title: 'Dar poder', confirmLabel: 'Buscar' });
        if (!who) return;
        const found = (await api(`${API}/voters?q=${encodeURIComponent(who)}`)).voters.filter((x) => x.id !== v.id);
        if (found.length !== 1) { toast(found.length ? `Hay ${found.length} personas con ese texto: sé más preciso` : 'No hay ningún votante con ese nombre o unidad', 'error'); return; }
        if (!(await window.showConfirm(`${esc(v.name)} le da poder a <strong>${esc(found[0].name)}</strong>${found[0].unit ? ' (' + esc(found[0].unit) + ')' : ''}. ¿Confirmas?`, { confirmLabel: 'Sí, dar poder' }))) return;
        const fd = new FormData(); fd.append('holder_id', found[0].id);
        const pick = document.createElement('input'); pick.type = 'file'; pick.accept = '.pdf,.jpg,.jpeg,.png,.webp';
        const withFile = await window.showConfirm('¿Adjuntar el soporte del poder (foto o PDF)? Con «Cancelar» se registra sin soporte.', { confirmLabel: 'Sí, adjuntar' });
        if (withFile) { await new Promise((resolve) => { pick.addEventListener('change', resolve, { once: true }); pick.addEventListener('cancel', resolve, { once: true }); pick.click(); }); if (pick.files[0]) fd.append('file', pick.files[0]); }
        paintVoters(await api(`${API}/voters/${id}/proxy`, { method: 'POST', body: fd })); toast('Poder registrado', 'success');
      }
    } catch (err) { fail(err); }
  });

  /* ---------- ajustes ---------- */
  /* Guardado único de la pantalla (barra «Guardar cambios», static/js/params-save.js). */
  $('asSettings').addEventListener('submit', (e) => { e.preventDefault(); $('paramsSaveBtn').click(); });
  window.GWParams.register({ key: 'asamblea', label: 'Ajustes de la asamblea', save: async () => {
    const lat = $('asLat').value.trim().replace(',', '.'), lng = $('asLng').value.trim().replace(',', '.');
    const body = { quorum_basis: $('asBasis').value, quorum_percent: Number($('asQPercent').value) || 0, max_proxies: Number($('asMaxProxies').value) || 0, geo_enabled: $('asGeo').checked, geo_radius_m: Number($('asRadius').value) || 150 };
    if (mapOpen) body.geo_polygon = window.AsMap.value();          // sin abrir el mapa el dibujo guardado no se toca
    if (lat && lng && !isNaN(Number(lat)) && !isNaN(Number(lng))) { body.geo_lat = Number(lat); body.geo_lng = Number(lng); }
    const d = await send(`${API}/settings`, 'PUT', body); geoSaved = d.settings.geo; paint(d);
  } });
  /* El área en el mapa (static/js/asamblea-mapa.js): se carga solo cuando se pide. */
  const samePolygon = () => JSON.stringify(mapOpen ? window.AsMap.value() : geoSaved.polygon || []) === JSON.stringify(geoSaved.polygon || []);
  function mapState(n) { if (mapOpen && !samePolygon()) window.GWParams.markDirty('asamblea'); $('asMapState').textContent = n >= 3 ? `Área dibujada con ${n} puntos. Pulsa «Guardar cambios».` : n ? `Van ${n} punto(s): faltan ${3 - n} para cerrar el área.` : 'Sin dibujo: vale el círculo de centro y radio.'; }
  function geoNow() { const lat = Number($('asLat').value.trim().replace(',', '.')), lng = Number($('asLng').value.trim().replace(',', '.')); const ok = $('asLat').value.trim() && $('asLng').value.trim() && !isNaN(lat) && !isNaN(lng); return { polygon: geoSaved.polygon || [], lat: ok ? lat : null, lng: ok ? lng : null, radius_m: Number($('asRadius').value) || 150 }; }
  $('asMapOpen').addEventListener('click', async () => {
    if (mapOpen) { $('asMapBox').hidden = !$('asMapBox').hidden; $('asMapOpen').setAttribute('aria-expanded', $('asMapBox').hidden ? 'false' : 'true'); window.AsMap.resize(); return; }
    $('asMapBox').hidden = false; $('asMapOpen').setAttribute('aria-expanded', 'true');
    const ok = window.AsMap ? await window.AsMap.open($('asMap'), geoNow(), mapState) : false;
    if (!ok) { $('asMapBox').hidden = true; $('asMapOpen').setAttribute('aria-expanded', 'false'); toast('No se pudo cargar el mapa (revisa el internet). Puedes definir el área con centro y radio.', 'error'); return; }
    mapOpen = true;
  });
  $('asMapUndo').addEventListener('click', () => { if (mapOpen) window.AsMap.undo(); });
  $('asMapClear').addEventListener('click', () => { if (mapOpen) window.AsMap.clear(); });
  ['asLat', 'asLng', 'asRadius'].forEach((id) => $(id).addEventListener('change', () => { if (mapOpen) { const g = geoNow(); window.AsMap.circle(g.lat, g.lng, g.radius_m); if (g.lat != null) window.AsMap.center(g.lat, g.lng); } }));
  $('asHere').addEventListener('click', () => {
    if (!('geolocation' in navigator)) { toast('Este equipo no puede dar su ubicación', 'error'); return; }
    navigator.geolocation.getCurrentPosition((p) => { $('asLat').value = p.coords.latitude.toFixed(6); $('asLng').value = p.coords.longitude.toFixed(6); toast(`Ubicación tomada (precisión de ${Math.round(p.coords.accuracy)} m). Pulsa «Guardar cambios».`, 'success'); window.GWParams.markDirty('asamblea'); if (mapOpen) { window.AsMap.circle(p.coords.latitude, p.coords.longitude, Number($('asRadius').value) || 150); window.AsMap.center(p.coords.latitude, p.coords.longitude); } },
      () => toast('No se pudo tomar la ubicación. Revisa el permiso de ubicación del navegador.', 'error'), { enableHighAccuracy: true, timeout: 15000 });
  });
  $('asLinkMake').addEventListener('click', async () => { try { await api(`${API}/display-link`, { method: 'POST' }); paint(await api(API)); toast('Enlace listo', 'success'); } catch (e) { fail(e); } });
  $('asLinkCopy').addEventListener('click', async () => { const ok = window.copyText ? await window.copyText(data.display_url) : false; toast(ok ? 'Enlace copiado' : 'No se pudo copiar', ok ? 'success' : 'error'); });

  api(API).then(paint).catch((e) => { $('asQuestions').innerHTML = `<p class="gw-as__empty">${esc(e.message)}</p>`; });
})();
