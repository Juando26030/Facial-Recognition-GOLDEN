/* Enlace personal de un participante de la polla (/polla/p/<token>): sus pronósticos, la tabla y el pago de la inscripción si aplica. Carga al abrir, al guardar y con «Actualizar»:
   no hay sondeos. Los pronósticos de los demás solo llegan del servidor cuando el enfrentamiento ya cerró. */
(function () {
  'use strict';
  const token = document.body.dataset.token, base = `/polla/p/${token}`;
  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const money = (v) => '$ ' + Number(v || 0).toLocaleString('es-CO');
  const say = (text, kind) => { const m = $('pqMsg'); m.textContent = text; m.dataset.kind = kind || 'info'; m.hidden = !text; };
  let state = null, busy = false;
  async function call(path, body) {
    let res;
    try { res = await fetch(base + path, body === undefined ? { cache: 'no-store' } : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }); } catch (e) { throw new Error('No hay conexión. Revisa el internet e inténtalo de nuevo.'); }
    const d = await res.json().catch(() => null);
    if (!res.ok) throw new Error((d && typeof d.detail === 'string' && d.detail) || 'No se pudo completar. Inténtalo de nuevo.');
    return d;
  }
  const guessText = (m, g) => (m.kind === 'versus' ? `${g.home} - ${g.away}` : ((m.options.find((o) => o.id === g.option) || {}).text || ''));
  function tableHtml(rows, meName) {
    return rows.length ? '<div class="pl-tablewrap"><table class="pl-table"><thead><tr><th scope="col">Puesto</th><th scope="col">Participante</th><th scope="col">Puntos</th><th scope="col">Exactos</th></tr></thead><tbody>' + rows.map((r) => `<tr data-me="${r.name === meName ? 1 : 0}"><td>${r.place}</td><td>${esc(r.name)}</td><td><strong>${r.points}</strong></td><td>${r.exact}</td></tr>`).join('') + '</tbody></table></div>' : '<p class="pl-muted">Aún no hay puntos.</p>';
  }
  function paint(d) {
    state = d;
    const me = d.me, ok = me.paid && d.can_predict;
    $('pqHello').textContent = `Hola, ${me.name}`; $('pqPoints').textContent = me.points; $('pqPlace').textContent = me.place ? `${me.place}.º` : '—';
    const pay = $('pqPay'), co = d.checkout;
    pay.hidden = !co;
    if (co) pay.innerHTML = co.available ? `<h2>Paga tu inscripción</h2><p>Vale <strong>${money(co.amount)}</strong>. Mientras no esté paga no puedes pronosticar ni sales en la tabla.${co.test ? ' <span class="pl-badge">Pago de pruebas</span>' : ''}</p><div class="pl-row"><a class="pl-btn pl-btn--gold" href="${esc(co.url)}">Pagar ahora</a><button type="button" class="pl-btn pl-btn--ghost" id="pqCheck">Ya pagué: verificar</button></div>` : '<h2>Inscripción pendiente de pago</h2><p>El pago en línea no está disponible en este momento. Págale a quien organiza la polla para que te active.</p>';
    $('pqHint').textContent = !d.can_predict ? 'Esta polla ya no recibe pronósticos.' : (!me.paid ? 'Paga tu inscripción para empezar a pronosticar.' : `Puedes cambiar un pronóstico hasta ${d.rules.close_minutes} minuto(s) antes de que empiece.`);
    const phases = {}; d.phases.forEach((x) => { phases[x.id] = x.name; });
    let last = null;
    $('pqMatches').innerHTML = d.matches.length ? d.matches.map((m) => {
      const head = m.phase_id !== last ? `<p class="pl-phase">${esc(phases[m.phase_id] || 'General')}</p>` : ''; last = m.phase_id;
      const mine = m.mine, can = ok && m.open;
      const res = m.result ? `<span class="pl-badge" data-kind="gold">Resultado: ${esc(guessText(m, m.result))}</span>` : `<span class="pl-badge"${m.open ? ' data-kind="ok"' : ''}>${m.open ? 'Abierto' : 'Cerrado'}</span>`;
      let body;
      if (can) {
        const joker = d.rules.points.joker ? `<label class="pl-check"><input type="checkbox" data-joker ${mine && mine.joker ? 'checked' : ''}> <span>Poner aquí mi comodín de esta fase (duplica los puntos)</span></label>` : '';
        body = (m.kind === 'versus' ? `<div class="pl-score"><span>${esc(m.home)}</span><input inputmode="numeric" maxlength="3" data-g="home" value="${mine ? mine.guess.home : ''}" aria-label="Goles o puntos de ${esc(m.home)}"><span>-</span><input inputmode="numeric" maxlength="3" data-g="away" value="${mine ? mine.guess.away : ''}" aria-label="Goles o puntos de ${esc(m.away)}"><span>${esc(m.away)}</span></div>`
          : `<select class="pl-input" data-g="option" aria-label="Tu respuesta"><option value="">Elige tu respuesta</option>${m.options.map((o) => `<option value="${esc(o.id)}"${mine && mine.guess.option === o.id ? ' selected' : ''}>${esc(o.text)}</option>`).join('')}</select>`) +
          `${joker}<div><button type="button" class="pl-btn pl-btn--sm" data-save>${mine ? 'Cambiar mi pronóstico' : 'Guardar mi pronóstico'}</button></div>`;
      } else {
        body = `<p>${mine ? `Tu pronóstico: <strong>${esc(guessText(m, mine.guess))}</strong>${mine.joker ? ' <span class="pl-badge" data-kind="gold">Comodín</span>' : ''}${m.result ? ` · <strong>${mine.points}</strong> punto(s)` : ''}` : '<span class="pl-muted">No pronosticaste este.</span>'}</p>` +
          (m.others.length ? `<details><summary class="pl-muted">Ver los pronósticos de los demás (${m.others.length})</summary><ul class="pl-others">${m.others.map((o) => `<li>${esc(o.name)}: ${esc(guessText(m, o.guess))}${o.joker ? ' (comodín)' : ''}${m.result ? ` · ${o.points}` : ''}</li>`).join('')}</ul></details>` : '');
      }
      return `${head}<div class="pl-match" data-match="${m.id}" data-open="${m.open ? 1 : 0}"><h3>${m.kind === 'versus' ? `${esc(m.home)} vs ${esc(m.away)}` : esc(m.title)}</h3><p class="pl-muted">${esc(m.starts_text)}${m.kind !== 'versus' ? ` · ${m.points} punto(s)` : ''} ${res}</p>${body}</div>`;
    }).join('') : '<p class="pl-muted">Pronto se publican los enfrentamientos.</p>';
    $('pqTable').innerHTML = tableHtml(d.table, me.name);
    $('pqGroupCard').hidden = !me.group; if (me.group) { $('pqGroupTitle').textContent = 'Tabla de ' + me.group; $('pqGroupTable').innerHTML = tableHtml(d.group_table, me.name); }
  }
  async function load(quiet) { if (busy) return; busy = true; try { paint(await call('/state')); if (!quiet) say('Actualizado', 'ok'); } catch (e) { say(e.message, 'err'); } busy = false; }
  $('pqRefresh').addEventListener('click', () => load(false));
  document.addEventListener('click', async (e) => {
    if (e.target.closest('#pqCheck')) { say('Consultando tu pago…'); try { const d = await call('/check-payment', {}); paint(d); say(d.message, d.payment_state === 'approved' ? 'ok' : (d.payment_state === 'declined' ? 'err' : 'info')); } catch (err) { say(err.message, 'err'); } return; }
    const save = e.target.closest('[data-save]'); if (!save || !state) return;
    const box = save.closest('[data-match]'), id = Number(box.dataset.match), body = { match_id: id };
    const opt = box.querySelector('[data-g="option"]');
    if (opt) { if (!opt.value) { say('Elige tu respuesta antes de guardar.', 'err'); return; } body.option = opt.value; }
    else { const h = box.querySelector('[data-g="home"]').value.trim(), a = box.querySelector('[data-g="away"]').value.trim(); if (!/^\d+$/.test(h) || !/^\d+$/.test(a)) { say('Escribe el marcador de los dos.', 'err'); return; } body.home = Number(h); body.away = Number(a); }
    const j = box.querySelector('[data-joker]'); body.joker = !!(j && j.checked);
    save.disabled = true;
    try { paint(await call('/predict', body)); say('Pronóstico guardado', 'ok'); } catch (err) { say(err.message, 'err'); save.disabled = false; }
  });
  load(true).then(() => { if (/[?&]pago=1/.test(location.search) && state && state.checkout) { const b = document.getElementById('pqCheck'); if (b) b.click(); } });
})();
