/* Bingo del evento, pantalla del operador (/kiosk/<id>/bingo; docs/30 fase 5): preparar juegos, sacar balotas, verificar cartones, generar cartones y ajustes.
   Mientras hay un juego en curso refresca cada 3 s por la puerta de inactividad (GW.poll): sin juego o sin uso de la pestaña no consulta nada. Delegación de eventos; avisos con toast.js. */
(function () {
  'use strict';
  const root = document.getElementById('bgRoot');
  if (!root) return;
  const eventId = root.dataset.event, API = `/api/events/${eventId}/bingo`;
  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const toast = (m, k) => { if (window.showToast) window.showToast(m, k); };
  const LETTERS = 'BINGO';
  const letter = (n) => LETTERS[Math.floor((n - 1) / 15)];
  const STATUS = { ready: 'Listo para empezar', running: 'En curso', paused: 'En pausa', finished: 'Terminado', cancelled: 'Cancelado' };
  const MODE_HINT = { all: 'Nadie decide: las balotas salen al azar y gana quien complete primero.', single_fixed: 'Tú eliges el cartón que gana. Las balotas salen de modo que ese cartón complete la figura primero, en un momento creíble.',
    ordered: 'Escribe varios cartones separados por coma: se prepara un juego por cada uno, en ese orden.', shuffled: 'Escribe varios cartones separados por coma: se prepara un juego por cada uno, en orden aleatorio.',
    filter_manual: 'Igual que elegir un cartón: úsalo cuando ya filtraste a mano quién puede ganar.', filter_random: 'El sistema sortea de verdad al ganador entre quienes cumplen el filtro y tienen cartón.' };
  let data = null, custom = new Set(), verifyHtml = '';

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
  const tabs = Array.from(root.querySelectorAll('[data-bg-tab]'));
  function showTab(name) {
    const tab = tabs.find((t) => t.dataset.bgTab === name) || tabs[0];
    tabs.forEach((t) => { const on = t === tab; t.setAttribute('aria-selected', on ? 'true' : 'false'); t.tabIndex = on ? 0 : -1; $(t.getAttribute('aria-controls')).hidden = !on; });
    if (tab.dataset.bgTab === 'cartones') loadCards();
  }
  tabs.forEach((t, i) => {
    t.addEventListener('click', () => showTab(t.dataset.bgTab));
    t.addEventListener('keydown', (e) => { const to = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key]; if (to === undefined) return; e.preventDefault(); const n = tabs[(to + tabs.length) % tabs.length]; showTab(n.dataset.bgTab); n.focus(); });
  });

  /* ---------- pintar ---------- */
  function boardHtml(balls) {
    const on = new Set(balls);
    return '<div class="gw-bg__board" aria-label="Balotas que han salido">' + Array.from({ length: 5 }, (_, r) => `<div class="gw-bg__row"><b>${LETTERS[r]}</b>${Array.from({ length: 15 }, (_, i) => { const n = r * 15 + i + 1; return `<span data-on="${on.has(n) ? 1 : 0}">${n}</span>`; }).join('')}</div>`).join('') + '</div>';
  }
  function currentHtml(g) {
    if (!g) return '<p class="gw-bg__empty">No hay ningún juego preparado. Primero genera los cartones (pestaña «Cartones») y luego prepara un juego aquí abajo.</p>';
    const last = g.balls[g.balls.length - 1];
    const live = g.status === 'running' || g.status === 'paused';
    const buttons = [];
    if (g.status === 'ready') buttons.push('<button type="button" class="gw-btn gw-btn--primary" data-act="start">Empezar el juego</button>', '<button type="button" class="gw-btn gw-btn--ghost" data-act="cancel">Cancelar</button>');
    if (g.status === 'running' && g.pace === 'manual') buttons.push('<button type="button" class="gw-btn gw-btn--primary" data-act="next">Soltar la siguiente balota</button>');
    if (g.status === 'running' && g.pace === 'auto') buttons.push('<button type="button" class="gw-btn gw-btn--secondary" data-act="pause">Pausar</button>');
    if (g.status === 'paused') buttons.push('<button type="button" class="gw-btn gw-btn--primary" data-act="resume">Reanudar</button>');
    if (live) buttons.push('<button type="button" class="gw-btn gw-btn--ghost" data-act="finish">Terminar el juego</button>');
    const winners = g.winners && g.winners.length ? `<p class="gw-bg__result gw-bg__result--ok"><strong>Ganó:</strong> ${g.winners.map((w) => esc(w.name || 'Sin nombre') + (w.card ? ` (cartón ${w.card})` : '')).join(' · ')}</p>` : (g.status === 'finished' ? '<p class="gw-bg__result gw-bg__result--no">Terminó sin ganador registrado.</p>' : '');
    return `<div class="gw-bg__live" data-game="${g.id}"><div class="gw-bg__now"><p class="gw-bg__meta"><strong>${esc(g.label)}</strong><span class="gw-bg__sub">${esc(g.pattern_label)} · ${esc(g.mode_label)}</span></p>` +
      `<div class="gw-bg__ball" aria-live="polite">${last ? `<b>${letter(last)}</b><strong>${last}</strong>` : '<b>—</b>'}</div>` +
      `<p class="gw-bg__meta"><span class="gw-badge ${g.status === 'running' ? 'gw-badge--ok' : g.status === 'paused' ? 'gw-badge--warn' : ''}">${STATUS[g.status] || g.status}</span><span class="gw-bg__sub">${g.count} de 75 balotas · ${g.cards} cartón(es) en juego${g.next_in != null ? ` · próxima en ${Math.ceil(g.next_in)} s` : ''}</span></p>` +
      `<div class="gw-bg__actions">${buttons.join('')}</div>${winners}` +
      (g.status !== 'ready' ? `<form class="gw-bg__verify" data-verify autocomplete="off"><div class="gw-field"><label class="gw-label" for="bgVerifyN">Verificar un cartón</label><input class="gw-input" id="bgVerifyN" inputmode="numeric" placeholder="Número del cartón"></div><button type="submit" class="gw-btn gw-btn--secondary">Verificar</button></form><div id="bgVerifyOut">${verifyHtml}</div>` : '') +
      `</div>${boardHtml(g.balls)}</div>`;
  }
  function gamesHtml(games) {
    if (!games.length) return '<p class="gw-bg__empty">Todavía no hay juegos.</p>';
    return '<div class="gw-table-wrap"><table class="gw-table"><caption class="gw-sr-only">Juegos del bingo</caption><thead><tr><th scope="col">Juego</th><th scope="col">Figura</th><th scope="col">Modo</th><th scope="col">Estado</th><th scope="col">Resultado</th><th scope="col">Acciones</th></tr></thead><tbody>' +
      games.map((g) => `<tr data-game="${g.id}"><td><strong>${esc(g.label)}</strong></td><td>${esc(g.pattern_label)}</td><td>${esc(g.mode_label)}<span class="gw-bg__sub">${g.is_random ? 'Azar real' : 'Ganador elegido'} · ${g.pace === 'manual' ? 'manual' : `cada ${g.interval_min}-${g.interval_max} s`}</span></td><td>${STATUS[g.status] || g.status}</td><td>${g.winners.length ? g.winners.map((w) => esc(w.name || 'Sin nombre') + (w.card ? ` (cartón ${w.card})` : '')).join(', ') + ` · balota ${g.count}` : '—'}</td><td>${g.status === 'ready' ? '<span class="gw-bg__actions"><button type="button" class="gw-btn gw-btn--primary gw-btn--sm" data-act="start">Empezar</button><button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-act="cancel">Cancelar</button></span>' : ''}</td></tr>`).join('') + '</tbody></table></div>';
  }
  function paintPatternGrid() {
    const key = $('bgPattern').value, grid = $('bgPatternGrid');
    const p = data.patterns.find((x) => x.key === key);
    const cells = key === 'custom' ? custom : new Set(p ? p.cells : []);
    grid.dataset.edit = key === 'custom' ? '1' : '0';
    grid.innerHTML = Array.from({ length: 25 }, (_, i) => `<button type="button" data-cell="${i}" aria-pressed="${cells.has(i) || (i === 12 && key !== 'custom' && cells.has(12)) ? 'true' : 'false'}" aria-label="Casilla ${i + 1}"${key === 'custom' ? '' : ' tabindex="-1"'}></button>`).join('');
    $('bgPatternHint').textContent = key === 'custom' ? 'Pulsa las casillas que forman tu figura. La del centro es libre.' : (key === 'line' ? 'Vale cualquier fila, columna o diagonal (aquí se muestra una de ejemplo).' : key === 'row' ? 'Vale cualquiera de las cinco filas.' : '');
  }
  function paintModeBoxes() {
    const m = $('bgMode').value;
    $('bgModeHint').textContent = MODE_HINT[m] || '';
    $('bgWinnerBox').hidden = !['single_fixed', 'filter_manual', 'ordered', 'shuffled'].includes(m);
    $('bgWinners').placeholder = ['ordered', 'shuffled'].includes(m) ? 'Por ejemplo 27, 105, 8' : 'Por ejemplo 27';
    $('bgFilterBox').hidden = m !== 'filter_random';
    $('bgIntervalBox').hidden = $('bgPace').value !== 'auto';
  }
  let polling = false;
  function paint(d, keepForm) {
    data = d;
    $('bgCurrent').innerHTML = currentHtml(d.current); $('bgCurrent').removeAttribute('aria-busy');
    $('bgGames').innerHTML = gamesHtml(d.games);
    const c = d.cards;
    $('bgCardStats').innerHTML = [['Cartones', c.total], ['Con dueño', c.assigned], ['Virtuales', c.virtual], ['Impresos', c.printed], ['Externos', c.external]].map(([l, v]) => `<div class="gw-bg__stat"><span>${l}</span><strong>${v}</strong></div>`).join('');
    $('bgTabCartonesSum').textContent = c.total ? `${c.total} cartón(es)` : 'Virtuales, impresos y comprados';
    $('bgTabJuegoSum').textContent = d.current ? `${d.current.label}: ${(STATUS[d.current.status] || '').toLowerCase()}` : 'Preparar y sacar balotas';
    if (!keepForm) {
      $('bgPattern').innerHTML = d.patterns.map((p) => `<option value="${p.key}">${esc(p.label)}</option>`).join('') + '<option value="custom">Figura propia (la dibujo yo)</option>';
      $('bgMode').innerHTML = d.modes.map((m) => `<option value="${m.key}">${esc(m.label)}</option>`).join('');
      $('bgVoice').checked = d.settings.voice; $('bgKindVirtual').checked = d.settings.kinds.virtual; $('bgKindPrinted').checked = d.settings.kinds.printed; $('bgKindExternal').checked = d.settings.kinds.external;
      paintPatternGrid(); paintModeBoxes();
    }
    $('bgExt').hidden = !d.settings.kinds.external; $('bgPdf').hidden = !c.printed;
    const url = d.display_url;
    $('bgDisplayUrl').textContent = url || 'Todavía no se ha creado el enlace.'; $('bgLinkMake').hidden = !!url; $('bgLinkCopy').hidden = !url; $('bgLinkNew').hidden = !url;
    $('bgOpenDisplay').hidden = !url; if (url) $('bgOpenDisplay').href = url;
    const live = !!(d.current && (d.current.status === 'running' || d.current.status === 'paused'));
    if (live && !polling) {           // solo con un juego en curso; GW.poll no corre con la pestaña sin uso
      polling = true;
      const tick = () => { if (!polling || document.hidden) return; api(API).then((x) => { const focus = document.activeElement && document.activeElement.id === 'bgVerifyN' ? document.activeElement.value : null; paint(x, true); if (focus !== null) { const i = $('bgVerifyN'); if (i) { i.value = focus; i.focus(); } } }).catch(() => {}); };
      if (window.GW && window.GW.poll) window.GW.poll(tick, 3000);
    }
    if (!live) polling = false;
  }
  async function load() { try { paint(await api(API)); } catch (e) { $('bgCurrent').innerHTML = `<p class="gw-bg__empty">${esc(e.message)}</p>`; } }

  /* ---------- juego ---------- */
  async function gameAction(id, act) {
    let body = {};
    if (act === 'cancel' && !(await window.showConfirm('¿Cancelar este juego?', { confirmLabel: 'Sí, cancelar' }))) return;
    if (act === 'finish') {
      if (!(await window.showConfirm('¿Terminar el juego ahora? No saldrán más balotas.', { confirmLabel: 'Sí, terminar' }))) return;
      const name = await window.showPrompt('Si ya hay ganador, escribe el número de su cartón o su nombre. Déjalo vacío si no hubo ganador.', { title: 'Ganador del juego', confirmLabel: 'Guardar', placeholder: 'Número de cartón o nombre' });
      const t = String(name || '').trim();
      body = /^\d+$/.test(t) ? { card_number: Number(t) } : { winner_name: t };
    }
    try { verifyHtml = act === 'start' ? '' : verifyHtml; paint(await send(`${API}/games/${id}/${act}`, 'POST', body), true); if (act === 'start') toast('Juego en marcha', 'success'); } catch (e) { fail(e); }
  }
  root.addEventListener('click', (e) => {
    const b = e.target.closest('[data-act]'); if (!b) return;
    const box = b.closest('[data-game]'); if (box) gameAction(box.dataset.game, b.dataset.act);
  });
  root.addEventListener('submit', async (e) => {
    const f = e.target.closest('[data-verify]'); if (!f) return;
    e.preventDefault();
    const n = $('bgVerifyN').value.trim(); if (!/^\d+$/.test(n)) { toast('Escribe el número del cartón', 'error'); return; }
    try {
      const r = await send(`${API}/games/${f.closest('[data-game]').dataset.game}/verify`, 'POST', { card_number: Number(n) });
      verifyHtml = r.valid ? `<p class="gw-bg__result gw-bg__result--ok"><strong>¡Bingo válido!</strong> El cartón ${r.card}${r.holder ? ' de ' + esc(r.holder) : ''} completó la figura en la balota ${r.at_ball}.</p>`
        : `<p class="gw-bg__result gw-bg__result--no"><strong>Todavía no.</strong> Al cartón ${r.card}${r.holder ? ' de ' + esc(r.holder) : ''} le falta: ${r.missing.map(esc).join(', ')}.</p>`;
      $('bgVerifyOut').innerHTML = verifyHtml;
    } catch (err) { fail(err); }
  });
  $('bgPattern').addEventListener('change', paintPatternGrid);
  $('bgMode').addEventListener('change', paintModeBoxes);
  $('bgPace').addEventListener('change', paintModeBoxes);
  $('bgPatternGrid').addEventListener('click', (e) => {
    const b = e.target.closest('[data-cell]'); if (!b || $('bgPattern').value !== 'custom') return;
    const i = Number(b.dataset.cell); if (custom.has(i)) custom.delete(i); else custom.add(i); paintPatternGrid();
  });
  $('bgNew').addEventListener('submit', async (e) => {
    e.preventDefault();
    const mode = $('bgMode').value;
    const winners = $('bgWinners').value.split(/[,\s]+/).map((x) => x.trim()).filter(Boolean);
    if (!$('bgWinnerBox').hidden && (!winners.length || winners.some((x) => !/^\d+$/.test(x)))) { toast('Escribe el número del cartón ganador', 'error'); return; }
    const conditions = [];
    if (mode === 'filter_random') { if ($('bgFilterStatus').value) conditions.push({ field: 'status', value: $('bgFilterStatus').value }); if ($('bgFilterEntity').value.trim()) conditions.push({ field: 'entity', op: 'contains', value: $('bgFilterEntity').value.trim() }); }
    try {
      paint(await send(`${API}/games`, 'POST', { label: $('bgLabel').value, pattern: $('bgPattern').value, pattern_cells: Array.from(custom), mode, winner_cards: $('bgWinnerBox').hidden ? [] : winners.map(Number),
        filter: { conditions }, pace: $('bgPace').value, interval_min: Number($('bgMin').value) || 6, interval_max: Number($('bgMax').value) || 9 }), true);
      $('bgLabel').value = ''; $('bgWinners').value = ''; toast('Juego preparado. Pulsa «Empezar» cuando estén listos.', 'success');
    } catch (err) { fail(err); }
  });

  /* ---------- cartones ---------- */
  $('bgExtGrid').innerHTML = Array.from({ length: 25 }, (_, i) => i === 12 ? '<span class="gw-bg__free">Libre</span>' : `<input class="gw-input" inputmode="numeric" maxlength="2" data-ext="${i}" aria-label="${LETTERS[i % 5]}, fila ${Math.floor(i / 5) + 1}">`).join('');
  $('bgGenTarget').addEventListener('change', () => { $('bgGenCountBox').hidden = $('bgGenTarget').value !== 'loose'; });
  $('bgGen').addEventListener('submit', async (e) => {
    e.preventDefault();
    const target = $('bgGenTarget').value;
    try {
      const d = await send(`${API}/cards/generate`, 'POST', { kind: $('bgGenKind').value, target: target === 'loose' ? 'loose' : 'people', only_registered: target === 'registered', count: target === 'loose' ? Number($('bgGenCount').value) || 0 : 0 });
      paint(d, true); toast(d.created ? `${d.created} cartón(es) creados` : 'Todas esas personas ya tenían cartón', d.created ? 'success' : 'info'); loadCards();
    } catch (err) { fail(err); }
  });
  $('bgExt').addEventListener('submit', async (e) => {
    e.preventDefault();
    const cells = Array.from({ length: 25 }, (_, i) => { if (i === 12) return 0; const v = $('bgExtGrid').querySelector(`[data-ext="${i}"]`).value.trim(); return /^\d+$/.test(v) ? Number(v) : -1; });
    if (cells.some((v) => v < 0)) { toast('Faltan números por digitar', 'error'); return; }
    try { const d = await send(`${API}/cards/external`, 'POST', { cells, holder_name: $('bgExtName').value }); paint(d, true); toast(`Cartón ${d.number} registrado`, 'success'); $('bgExt').reset(); loadCards(); } catch (err) { fail(err); }
  });
  async function loadCards() {
    const box = $('bgCardList');
    try {
      const d = await api(`${API}/cards?q=${encodeURIComponent($('bgCardQ').value.trim())}`);
      box.innerHTML = d.cards.length ? '<div class="gw-table-wrap"><table class="gw-table"><caption class="gw-sr-only">Cartones del evento</caption><thead><tr><th scope="col">Cartón</th><th scope="col">Tipo</th><th scope="col">De quién es</th><th scope="col">Acciones</th></tr></thead><tbody>' +
        d.cards.map((c) => `<tr data-card="${c.number}"><td><strong>${c.number}</strong></td><td>${esc(c.kind_label)}</td><td>${esc(c.holder) || '<span class="gw-bg__sub">Suelto</span>'}</td><td><span class="gw-bg__actions">${c.url ? `<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-copy="${esc(c.url)}">Copiar enlace</button><a class="gw-btn gw-btn--ghost gw-btn--sm" href="${esc(c.url)}" target="_blank" rel="noopener">Ver</a>` : ''}<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-del>Quitar</button></span></td></tr>`).join('') +
        `</tbody></table></div>${d.total > d.cards.length ? `<p class="gw-hint">Se muestran ${d.cards.length} de ${d.total}. Busca por número o nombre para encontrar uno.</p>` : ''}` : '<p class="gw-bg__empty">No hay cartones con esa búsqueda.</p>';
    } catch (e) { box.innerHTML = `<p class="gw-bg__empty">${esc(e.message)}</p>`; }
  }
  $('bgCardFilter').addEventListener('submit', (e) => { e.preventDefault(); loadCards(); });
  $('bgCardList').addEventListener('click', async (e) => {
    const copy = e.target.closest('[data-copy]');
    if (copy) { const ok = window.copyText ? await window.copyText(copy.dataset.copy) : false; toast(ok ? 'Enlace copiado' : 'No se pudo copiar', ok ? 'success' : 'error'); return; }
    const del = e.target.closest('[data-del]'); if (!del) return;
    const n = del.closest('[data-card]').dataset.card;
    if (!(await window.showConfirm(`¿Quitar el cartón ${esc(n)}? Su enlace deja de funcionar.`, { confirmLabel: 'Sí, quitar' }))) return;
    try { paint(await api(`${API}/cards/${n}`, { method: 'DELETE' }), true); loadCards(); toast('Cartón quitado', 'success'); } catch (err) { fail(err); }
  });

  /* ---------- ajustes ---------- */
  $('bgSettings').addEventListener('submit', async (e) => {
    e.preventDefault();
    try { paint(await send(`${API}/settings`, 'PUT', { voice: $('bgVoice').checked, kinds: { virtual: $('bgKindVirtual').checked, printed: $('bgKindPrinted').checked, external: $('bgKindExternal').checked } }), true); toast('Ajustes guardados', 'success'); } catch (err) { fail(err); }
  });
  async function makeLink(regenerate) {
    try { await api(`${API}/display-link${regenerate ? '?regenerate=true' : ''}`, { method: 'POST' }); paint(await api(API), true); toast('Enlace listo', 'success'); } catch (err) { fail(err); }
  }
  $('bgLinkMake').addEventListener('click', () => makeLink(false));
  $('bgLinkNew').addEventListener('click', async () => { if (await window.showConfirm('¿Cambiar el enlace? El anterior deja de funcionar.', { confirmLabel: 'Sí, cambiar' })) makeLink(true); });
  $('bgLinkCopy').addEventListener('click', async () => { const ok = window.copyText ? await window.copyText(data.display_url) : false; toast(ok ? 'Enlace copiado' : 'No se pudo copiar', ok ? 'success' : 'error'); });

  load();
})();
