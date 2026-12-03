/* Pollas, pantalla del personal (/pollas; docs/30 fase 7): crear pollas, fases, enfrentamientos y resultados, participantes (pago, enlaces), tabla y ajustes.
   Todo se carga al abrir y al guardar: nada consulta por su cuenta. Delegación de eventos; avisos con toast.js. */
(function () {
  'use strict';
  const root = document.getElementById('plRoot');
  if (!root) return;
  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const toast = (m, k) => { if (window.showToast) window.showToast(m, k); };
  const money = (v) => '$ ' + Number(v || 0).toLocaleString('es-CO');
  const empty = (t) => `<p class="gw-pl__empty">${esc(t)}</p>`;
  let cur = null, settingsFor = null;

  async function api(url, opts) {
    let res;
    try { res = await fetch(url, Object.assign({ cache: 'no-store' }, opts || {})); } catch (e) { throw new Error('No hay conexión. Revisa el internet e inténtalo de nuevo.'); }
    let d = null; try { d = await res.json(); } catch (e) { d = null; }
    if (!res.ok) throw new Error((d && typeof d.detail === 'string' && d.detail) || 'No se pudo completar la acción.');
    return d;
  }
  const send = (url, method, body) => api(url, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  const fail = (e) => toast(e.message, 'error');
  const copy = async (text) => { const ok = window.copyText ? await window.copyText(text) : false; toast(ok ? 'Enlace copiado' : 'No se pudo copiar', ok ? 'success' : 'error'); };

  /* ---------- lista ---------- */
  async function loadList() {
    const box = $('plPools'); box.setAttribute('aria-busy', 'true');
    try {
      const d = await api('/api/pools');
      box.innerHTML = d.pools.length ? '<div class="gw-table-wrap"><table class="gw-table"><caption class="gw-sr-only">Pollas</caption><thead><tr><th scope="col">Polla</th><th scope="col">Estado</th><th scope="col" class="gw-pl__num">Participantes</th><th scope="col">Creada</th></tr></thead><tbody>' +
        d.pools.map((p) => `<tr class="gw-pl__row" data-pool="${p.id}" tabindex="0" role="button" aria-label="Abrir ${esc(p.name)}"><td><strong>${esc(p.name)}</strong></td><td><span class="gw-badge ${p.status === 'open' ? 'gw-badge--ok' : ''}">${esc(p.status_label)}</span></td><td class="gw-pl__num">${p.participants}</td><td>${esc(p.created)}</td></tr>`).join('') + '</tbody></table></div>'
        : empty('Todavía no hay ninguna polla. Crea la primera aquí arriba.');
    } catch (e) { box.innerHTML = empty(e.message); }
    box.removeAttribute('aria-busy');
  }
  $('plNew').addEventListener('submit', async (e) => { e.preventDefault(); try { paint(await send('/api/pools', 'POST', { name: $('plNewName').value })); $('plNewName').value = ''; toast('Polla creada. Agrega los enfrentamientos y ábrela cuando esté lista.', 'success'); } catch (err) { fail(err); } });
  const open = async (id) => { try { paint(await api('/api/pools/' + id)); } catch (e) { fail(e); } };
  $('plPools').addEventListener('click', (e) => { const r = e.target.closest('[data-pool]'); if (r) open(r.dataset.pool); });
  $('plPools').addEventListener('keydown', (e) => { if (e.key !== 'Enter' && e.key !== ' ') return; const r = e.target.closest('[data-pool]'); if (r) { e.preventDefault(); open(r.dataset.pool); } });
  $('plBack').addEventListener('click', async () => {
    if (window.GWParams.hasDirty() && !(await window.showConfirm('Tienes cambios sin guardar en los ajustes de esta polla. Si sales ahora se pierden.', { confirmLabel: 'Salir sin guardar' }))) return;
    window.GWParams.markClean('polla'); cur = null; settingsFor = null; $('plDetail').hidden = true; $('plList').hidden = false; loadList(); });

  /* ---------- pestañas ---------- */
  /* Las pestañas las maneja el motor común (static/js/params-save.js: recuerda la última, teclado y barra de guardado única); aquí solo se carga lo de la pestaña que se abre. */
  const showTab = (name) => { const t = root.querySelector('[role="tab"][data-tab="' + name + '"]'); if (t) t.click(); };
  root.addEventListener('gw:tabshow', (e) => { const name = e.target.dataset.tab; void name; });

  /* ---------- detalle ---------- */
  function matchRow(m, phases) {
    const phase = phases[m.phase_id] || '';
    const name = m.kind === 'versus' ? `${esc(m.home)} <span class="gw-pl__sub">contra</span> ${esc(m.away)}` : esc(m.title);
    const result = m.kind === 'versus'
      ? `<span class="gw-pl__score"><input class="gw-input" inputmode="numeric" data-r="home" value="${m.result ? m.result.home : ''}" aria-label="Marcador de ${esc(m.home)}"> - <input class="gw-input" inputmode="numeric" data-r="away" value="${m.result ? m.result.away : ''}" aria-label="Marcador de ${esc(m.away)}"></span>`
      : `<select class="gw-select" data-r="option" aria-label="Opción correcta"><option value="">Sin resultado</option>${m.options.map((o) => `<option value="${esc(o.id)}"${m.result && m.result.option === o.id ? ' selected' : ''}>${esc(o.text)}</option>`).join('')}</select>`;
    return `<tr data-match="${m.id}"><td>${name}<span class="gw-pl__sub">${esc(phase)}${m.kind !== 'versus' ? ` · ${m.points} punto(s)` : ''}</span></td><td>${esc(m.starts_text) || '<span class="gw-pl__sub">Sin hora</span>'}</td><td><span class="gw-badge ${m.open ? 'gw-badge--ok' : ''}">${m.result ? 'Con resultado' : (m.open ? 'Recibe pronósticos' : 'Cerrado')}</span></td><td>${result}</td><td><span class="gw-pl__actions"><button type="button" class="gw-btn gw-btn--primary gw-btn--sm" data-act="result">Guardar resultado</button>${m.result ? '<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-act="clear">Quitar resultado</button>' : ''}<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-act="delmatch">Borrar</button></span></td></tr>`;
  }
  function tableHtml(rows) {
    return rows.length ? '<div class="gw-table-wrap"><table class="gw-table"><caption class="gw-sr-only">Tabla de posiciones</caption><thead><tr><th scope="col">Puesto</th><th scope="col">Participante</th><th scope="col" class="gw-pl__num">Puntos</th><th scope="col" class="gw-pl__num">Exactos</th><th scope="col" class="gw-pl__num">Aciertos</th></tr></thead><tbody>' +
      rows.map((r) => `<tr><td><strong>${r.place}</strong></td><td>${esc(r.name)}</td><td class="gw-pl__num"><strong>${r.points}</strong></td><td class="gw-pl__num">${r.exact}</td><td class="gw-pl__num">${r.hits}</td></tr>`).join('') + '</tbody></table></div>' : empty('Todavía no hay participantes en la tabla.');
  }
  function paint(d) {
    cur = d; $('plList').hidden = true; $('plDetail').hidden = false;
    const s = d.settings, phases = {}; d.phases.forEach((p) => { phases[p.id] = p.name; });
    $('plTitle').textContent = d.name;
    $('plSub').textContent = `${d.status_label} · ${d.participants_total} participante(s)${s.fee.enabled ? ' · inscripción ' + money(s.fee.amount) : ' · sin cobro'}`;
    $('plHeadActions').innerHTML = d.url && d.status !== 'draft' ? `<button type="button" class="gw-btn gw-btn--secondary gw-btn--sm" data-copy="${esc(d.url)}">Copiar el enlace de la polla</button><a class="gw-btn gw-btn--secondary gw-btn--sm" href="${esc(d.url)}" target="_blank" rel="noopener">Abrirla</a>` : '<span class="gw-badge gw-badge--warn">En borrador: ábrela en Ajustes para compartirla</span>';
    $('plMatches').innerHTML = d.matches.length ? '<div class="gw-table-wrap"><table class="gw-table"><caption class="gw-sr-only">Enfrentamientos</caption><thead><tr><th scope="col">Enfrentamiento</th><th scope="col">Cuándo</th><th scope="col">Estado</th><th scope="col">Resultado</th><th scope="col">Acciones</th></tr></thead><tbody>' + d.matches.map((m) => matchRow(m, phases)).join('') + '</tbody></table></div><p class="gw-hint">Al guardar un resultado se calculan los puntos de todos y se actualiza la tabla.</p>' : empty('Todavía no hay enfrentamientos. Agrega el primero aquí abajo.');
    $('plTabPartSum').textContent = d.matches.length ? `${d.matches.length} enfrentamiento(s)` : 'Partidos, preguntas y resultados';
    $('plKind').innerHTML = d.kinds.map((k) => `<option value="${k.key}">${esc(k.label)}</option>`).join('');
    $('plPhase').innerHTML = '<option value="">Sin fase</option>' + d.phases.map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join('');
    paintKind();
    $('plPhases').innerHTML = d.phases.length ? '<p class="gw-hint">Fases: ' + d.phases.map((p) => `<span class="gw-badge" data-phase="${p.id}">${esc(p.name)}${p.bonus_points ? ` · bono ${p.bonus_points}` : ''} <button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-act="delphase" aria-label="Borrar la fase ${esc(p.name)}">Quitar</button></span>`).join(' ') + '</p>' : '';
    $('plGenteActions').innerHTML = `${d.event ? `<button type="button" class="gw-btn gw-btn--primary" data-act="fromevent">Inscribir a los asistentes de «${esc(d.event.name)}»</button>` : ''}<button type="button" class="gw-btn gw-btn--secondary" data-act="sendlinks">Enviar a cada uno su enlace por correo</button>`;
    $('plPeople').innerHTML = d.participants.length ? '<div class="gw-table-wrap"><table class="gw-table"><caption class="gw-sr-only">Participantes</caption><thead><tr><th scope="col">Participante</th><th scope="col">Subgrupo</th><th scope="col" class="gw-pl__num">Pronósticos</th><th scope="col" class="gw-pl__num">Puntos</th><th scope="col">Pago</th><th scope="col">Acciones</th></tr></thead><tbody>' +
      d.participants.map((p) => `<tr data-person="${p.id}"><td><strong>${esc(p.name)}</strong><span class="gw-pl__sub">${esc(p.email)}</span></td><td>${esc(p.group)}</td><td class="gw-pl__num">${p.predictions}</td><td class="gw-pl__num">${p.points}</td><td>${s.fee.enabled ? `<label class="gw-check"><input type="checkbox" data-paid ${p.paid ? 'checked' : ''}> <span>${p.paid ? 'Pagó' : 'Sin pagar'}</span></label>` : '<span class="gw-pl__sub">No aplica</span>'}</td><td><span class="gw-pl__actions">${p.url ? `<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-copy="${esc(p.url)}">Copiar enlace</button>` : ''}<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-act="delperson">Quitar</button></span></td></tr>`).join('') +
      `</tbody></table></div>${d.participants_total > d.participants.length ? `<p class="gw-hint">Se muestran ${d.participants.length} de ${d.participants_total}.</p>` : ''}` : empty('Todavía no hay inscritos. Comparte el enlace de la polla o inscribe a los asistentes de un evento.');
    $('plTabGenteSum').textContent = d.participants_total ? `${d.participants_total} inscrito(s)` : 'Inscritos, pagos y enlaces';
    $('plTable').innerHTML = tableHtml(d.table);
    $('plGroups').innerHTML = d.groups.length ? '<div class="gw-table-wrap"><table class="gw-table"><caption class="gw-sr-only">Subgrupos</caption><thead><tr><th scope="col">Subgrupo</th><th scope="col">Código para inscribirse</th><th scope="col">Acciones</th></tr></thead><tbody>' + d.groups.map((g) => `<tr data-group="${g.id}"><td>${esc(g.name)}</td><td><strong>${esc(g.code)}</strong></td><td><button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-act="delgroup">Quitar</button></td></tr>`).join('') + '</tbody></table></div>' : '';
    if (settingsFor !== d.id) {          // el formulario de ajustes se llena una vez por polla (no se pisa lo que la persona esté escribiendo)
      settingsFor = d.id;
      $('plName').value = d.name; $('plStatus').value = d.status; $('plDesc').value = d.description; $('plPrize').value = s.prize;
      $('plExact').value = s.points.exact; $('plDiff').value = s.points.diff; $('plWinner').value = s.points.winner; $('plClose').value = s.close_minutes; $('plJoker').checked = s.points.joker; $('plPublic').checked = s.public_join;
      $('plTie').value = s.tiebreak.join(','); if (!$('plTie').value) $('plTie').value = 'exact,hits,first';
      $('plFee').checked = s.fee.enabled; $('plFeeAmount').value = s.fee.amount || '';
      $('plFeeAccount').innerHTML = '<option value="">La cuenta de Golden</option>' + d.accounts.map((a) => `<option value="${a.id}"${s.fee.account_id === a.id ? ' selected' : ''}>${esc(a.name)}</option>`).join('');
      fillEvents(d.event);
      showTab('partidos');
    }
  }
  /* El evento ligado se elige de una lista (los eventos de esta persona), no escribiendo su número. La lista se pide una vez. */
  let eventOptions = null;
  async function fillEvents(current) {
    const sel = $('plEvent');
    const draw = () => {
      const list = (eventOptions || []).slice();
      if (current && !list.some((e) => e.id === current.id)) list.unshift(current);
      sel.innerHTML = '<option value="">Ninguno</option>' + list.map((e) => `<option value="${e.id}">${esc(e.name)}</option>`).join('');
      sel.value = current ? String(current.id) : '';
    };
    draw();
    if (eventOptions === null) { try { eventOptions = (await api('/api/pools/event-options')).events; } catch (e) { eventOptions = []; } draw(); }
  }
  function paintKind() { const versus = $('plKind').value === 'versus'; $('plVersusBox').hidden = !versus; $('plOptionsBox').hidden = versus; }
  $('plKind').addEventListener('change', paintKind);
  const P = () => '/api/pools/' + cur.id;

  $('plMatchNew').addEventListener('submit', async (e) => {
    e.preventDefault();
    const kind = $('plKind').value;
    const body = { kind, phase_id: $('plPhase').value ? Number($('plPhase').value) : null, starts_at: $('plStarts').value || null };
    if (kind === 'versus') { body.home = $('plHome').value; body.away = $('plAway').value; } else { body.title = $('plQuestion').value; body.options = $('plOptions').value.split('\n').map((x) => x.trim()).filter(Boolean); body.points = Number($('plPoints').value) || 0; }
    try { const keepKind = kind, keepPhase = $('plPhase').value; paint(await send(P() + '/matches', 'POST', body)); $('plKind').value = keepKind; $('plPhase').value = keepPhase; paintKind(); ['plHome', 'plAway', 'plQuestion', 'plOptions'].forEach((i) => { $(i).value = ''; }); toast('Enfrentamiento agregado', 'success'); } catch (err) { fail(err); }
  });
  $('plPhaseNew').addEventListener('submit', async (e) => { e.preventDefault(); try { paint(await send(P() + '/phases', 'POST', { name: $('plPhaseName').value, bonus_points: Number($('plPhaseBonus').value) || 0 })); $('plPhaseName').value = ''; toast('Fase agregada', 'success'); } catch (err) { fail(err); } });
  $('plGroupNew').addEventListener('submit', async (e) => { e.preventDefault(); try { paint(await send(P() + '/groups', 'POST', { name: $('plGroupName').value })); $('plGroupName').value = ''; toast('Subgrupo creado', 'success'); } catch (err) { fail(err); } });
  /* Guardado único de la pantalla (barra «Guardar cambios», static/js/params-save.js). */
  $('plSettings').addEventListener('submit', (e) => { e.preventDefault(); $('paramsSaveBtn').click(); });
  window.GWParams.register({ key: 'polla', label: 'Ajustes de la polla', save: async () => {
    if (!cur) return;
    const body = { name: $('plName').value, status: $('plStatus').value, description: $('plDesc').value, prize: $('plPrize').value, points_exact: Number($('plExact').value) || 0, points_diff: Number($('plDiff').value) || 0, points_winner: Number($('plWinner').value) || 0,
      close_minutes: Number($('plClose').value) || 0, joker: $('plJoker').checked, public_join: $('plPublic').checked, tiebreak: $('plTie').value.split(','), fee_enabled: $('plFee').checked, fee_amount: Number($('plFeeAmount').value) || 0,
      fee_account_id: $('plFeeAccount').value ? Number($('plFeeAccount').value) : null, event_id: $('plEvent').value ? Number($('plEvent').value) : null };
    const d = await send(P(), 'PUT', body);
    settingsFor = null; paint(d); showTab('ajustes');
  } });
  $('plArchive').addEventListener('click', async () => {
    if (!(await window.showConfirm(`¿Archivar la polla «${esc(cur.name)}»? Sus enlaces dejan de funcionar.`, { confirmLabel: 'Sí, archivar' }))) return;
    try { await api(P(), { method: 'DELETE' }); toast('Polla archivada', 'success'); $('plBack').click(); } catch (err) { fail(err); }
  });
  $('plDetail').addEventListener('change', async (e) => {
    const paid = e.target.closest('[data-paid]'); if (!paid || !cur) return;
    try { paint(await send(`${P()}/participants/${paid.closest('[data-person]').dataset.person}`, 'PUT', { paid: paid.checked })); toast(paid.checked ? 'Marcado como pagó' : 'Marcado sin pagar', 'success'); } catch (err) { fail(err); }
  });
  $('plDetail').addEventListener('click', async (e) => {
    const c = e.target.closest('[data-copy]'); if (c) { copy(c.dataset.copy); return; }
    const b = e.target.closest('[data-act]'); if (!b || !cur) return;
    const act = b.dataset.act;
    try {
      if (act === 'result' || act === 'clear') {
        const tr = b.closest('[data-match]'); let body = { clear: act === 'clear' };
        if (act === 'result') {
          const opt = tr.querySelector('[data-r="option"]');
          if (opt) { if (!opt.value) { toast('Elige la opción correcta', 'error'); return; } body = { option: opt.value }; }
          else { const h = tr.querySelector('[data-r="home"]').value.trim(), a = tr.querySelector('[data-r="away"]').value.trim(); if (!/^\d+$/.test(h) || !/^\d+$/.test(a)) { toast('Escribe el marcador de los dos', 'error'); return; } body = { home: Number(h), away: Number(a) }; }
        }
        paint(await send(`${P()}/matches/${tr.dataset.match}/result`, 'PUT', body)); toast(act === 'clear' ? 'Resultado quitado' : 'Resultado guardado y tabla actualizada', 'success');
      } else if (act === 'delmatch') { if (await window.showConfirm('¿Borrar este enfrentamiento? Se pierden sus pronósticos.', { confirmLabel: 'Sí, borrar' })) paint(await api(`${P()}/matches/${b.closest('[data-match]').dataset.match}`, { method: 'DELETE' })); }
      else if (act === 'delphase') { if (await window.showConfirm('¿Quitar esta fase? Sus enfrentamientos quedan sin fase.', { confirmLabel: 'Sí, quitar' })) paint(await api(`${P()}/phases/${b.closest('[data-phase]').dataset.phase}`, { method: 'DELETE' })); }
      else if (act === 'delgroup') { if (await window.showConfirm('¿Quitar este subgrupo?', { confirmLabel: 'Sí, quitar' })) paint(await api(`${P()}/groups/${b.closest('[data-group]').dataset.group}`, { method: 'DELETE' })); }
      else if (act === 'delperson') { if (await window.showConfirm('¿Quitar a esta persona de la polla? Se pierden sus pronósticos.', { confirmLabel: 'Sí, quitar' })) paint(await api(`${P()}/participants/${b.closest('[data-person]').dataset.person}`, { method: 'DELETE' })); }
      else if (act === 'fromevent') { const d = await api(P() + '/participants/from-event', { method: 'POST' }); paint(d); toast(d.created ? `${d.created} persona(s) inscritas` : 'Todos los asistentes ya estaban inscritos', d.created ? 'success' : 'info'); }
      else if (act === 'sendlinks') { if (await window.showConfirm('¿Enviar a cada participante su enlace personal por correo?', { confirmLabel: 'Sí, enviar' })) { const d = await api(P() + '/participants/send-links', { method: 'POST' }); toast(`${d.queued} correo(s) en camino${d.without_email ? ` · ${d.without_email} sin correo` : ''}`, 'success'); } }
    } catch (err) { fail(err); }
  });

  loadList();
})();
