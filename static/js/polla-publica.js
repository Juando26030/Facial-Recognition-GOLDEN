/* Página pública de una polla (/polla/<token>): reglas, tabla, enfrentamientos e inscripción. Carga una vez al abrir (sin sondeos); la respuesta sale de una copia en memoria del servidor. */
(function () {
  'use strict';
  const token = document.body.dataset.token;
  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const money = (v) => '$ ' + Number(v || 0).toLocaleString('es-CO');
  const say = (text, kind) => { const m = $('ppMsg'); m.textContent = text; m.dataset.kind = kind || 'info'; m.hidden = !text; };
  async function post(path, body) {
    let res;
    try { res = await fetch(`/polla/${token}/${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }); } catch (e) { throw new Error('No hay conexión. Revisa el internet e inténtalo de nuevo.'); }
    const d = await res.json().catch(() => null);
    if (!res.ok) throw new Error((d && typeof d.detail === 'string' && d.detail) || 'No se pudo completar. Inténtalo de nuevo.');
    return d;
  }
  function paint(d) {
    $('ppDesc').textContent = d.description; $('ppPrize').textContent = d.prize ? 'Premio: ' + d.prize : '';
    const canJoin = d.status === 'open' && d.public_join;
    $('ppJoinCard').hidden = !canJoin; $('ppGroupBox').hidden = !d.has_groups; $('ppLoginCard').hidden = !d.participants;
    $('ppFee').textContent = d.fee.enabled ? `La inscripción vale ${money(d.fee.amount)}. Después de inscribirte podrás pagarla.` : 'La inscripción no tiene costo.';
    const p = d.rules.points;
    $('ppRules').innerHTML = `<p>Marcador exacto: <strong>${p.exact}</strong> puntos · ganador con la misma diferencia: <strong>${p.diff}</strong> · solo el resultado: <strong>${p.winner}</strong>.</p>` +
      `<p class="pl-muted">Las preguntas especiales y la trivia dicen cuántos puntos dan. ${p.joker ? 'Tienes un comodín por fase que duplica los puntos de un enfrentamiento. ' : ''}Los pronósticos cierran ${d.rules.close_minutes} minuto(s) antes de cada enfrentamiento.</p>` +
      (d.phases.some((x) => x.bonus_points) ? `<p class="pl-muted">Bonos por acertar todos los resultados de una fase: ${d.phases.filter((x) => x.bonus_points).map((x) => `${esc(x.name)} +${x.bonus_points}`).join(', ')}.</p>` : '');
    $('ppTable').innerHTML = d.table.length ? '<div class="pl-tablewrap"><table class="pl-table"><thead><tr><th scope="col">Puesto</th><th scope="col">Participante</th><th scope="col">Puntos</th><th scope="col">Exactos</th></tr></thead><tbody>' + d.table.map((r) => `<tr><td>${r.place}</td><td>${esc(r.name)}</td><td><strong>${r.points}</strong></td><td>${r.exact}</td></tr>`).join('') + '</tbody></table></div>' : `<p class="pl-muted">${d.participants ? 'Aún no hay puntos.' : 'Todavía no hay inscritos. ¡Sé el primero!'}</p>`;
    const phases = {}; d.phases.forEach((x) => { phases[x.id] = x.name; });
    let last = null;
    $('ppMatches').innerHTML = d.matches.length ? d.matches.map((m) => {
      const head = m.phase_id !== last ? `<p class="pl-phase">${esc(phases[m.phase_id] || 'General')}</p>` : ''; last = m.phase_id;
      const res = m.result ? (m.kind === 'versus' ? `${m.result.home} - ${m.result.away}` : esc((m.options.find((o) => o.id === m.result.option) || {}).text || '')) : '';
      return `${head}<div class="pl-match" data-open="${m.open ? 1 : 0}"><h3>${m.kind === 'versus' ? `${esc(m.home)} vs ${esc(m.away)}` : esc(m.title)}</h3><p class="pl-muted">${esc(m.starts_text)}${m.kind !== 'versus' ? ` · ${m.points} punto(s)` : ''} ${res ? `<span class="pl-badge" data-kind="gold">Resultado: ${res}</span>` : `<span class="pl-badge"${m.open ? ' data-kind="ok"' : ''}>${m.open ? 'Abierto' : 'Cerrado'}</span>`}</p></div>`;
    }).join('') : '<p class="pl-muted">Pronto se publican los enfrentamientos.</p>';
  }
  $('ppJoin').addEventListener('submit', async (e) => {
    e.preventDefault();
    const btn = e.target.querySelector('button[type="submit"]'); btn.disabled = true; say('Inscribiéndote…');
    try {
      const d = await post('join', { name: $('ppName').value, doc: $('ppDoc').value, email: $('ppEmail').value, group_code: $('ppGroup').value, accept: $('ppAccept').checked });
      $('ppJoinCard').hidden = true; $('ppDone').hidden = false; $('ppDoneText').textContent = `${d.name}, ya estás en la polla.`; $('ppGo').href = d.url; $('ppDone').scrollIntoView({ block: 'start' });
    } catch (err) { say(err.message, 'err'); }
    btn.disabled = false;
  });
  /* Entrar con un código que llega al correo (3-dic-2026): primero el correo, después el código. */
  const sayLog = (text, kind) => { const m = $('ppLogMsg'); m.textContent = text; m.dataset.kind = kind || 'info'; m.hidden = !text; };
  $('ppLogin').addEventListener('submit', async (e) => {
    e.preventDefault();
    try { const d = await post('login-code', { email: $('ppLogEmail').value }); sayLog(d.message, 'ok'); $('ppCode').hidden = false; $('ppCodeIn').focus(); } catch (err) { sayLog(err.message, 'err'); }
  });
  $('ppCode').addEventListener('submit', async (e) => {
    e.preventDefault();
    try { const d = await post('login', { email: $('ppLogEmail').value, code: $('ppCodeIn').value }); window.location.href = d.url; } catch (err) { sayLog(err.message, 'err'); }
  });
  fetch(`/polla/${token}/info`).then((r) => (r.ok ? r.json() : Promise.reject(new Error('x')))).then(paint).catch(() => { $('ppTable').innerHTML = '<p class="pl-muted">No se pudo cargar la polla. Recarga la página.</p>'; });
})();
