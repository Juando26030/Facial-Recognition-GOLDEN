/* Enlace personal para votar en la asamblea (/asamblea/v/<token>): muestra las votaciones abiertas y por quién vota la persona (ella y quienes le dieron poder). Con el área delimitada
   encendida pide la ubicación del celular al votar: fuera del área o sin ubicación, el voto queda anulado (se le avisa ANTES de enviarlo). Pide el estado solo con la página a la vista. */
(function () {
  'use strict';
  const token = document.body.dataset.token;
  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const num = (v) => Number(v || 0).toLocaleString('es-CO', { maximumFractionDigits: 4 });
  const box = $('avQuestions'), msg = $('avMsg');
  let state = null, timer = 0, sending = false, picked = {}, askNoGeo = null, resting = false;
  const say = (text, kind) => { msg.textContent = text; msg.dataset.kind = kind || ''; msg.hidden = !text; };

  function paint(d) {
    state = d;
    const me = d.me;
    const reps = me.represents.filter((r) => !r.present);
    $('avMe').innerHTML = `<strong>${esc(me.name || 'Votante')}</strong>${me.unit ? esc(me.unit) + ' · ' : ''}tu voto pesa ${num(me.weight)}` +
      (reps.length ? `<ul>${reps.map((r) => `<li>También votas por poder de ${esc(r.name || r.unit)}${r.unit && r.name ? ' (' + esc(r.unit) + ')' : ''}: pesa ${num(r.weight)}</li>`).join('')}</ul>` : '') +
      (me.gave_proxy_to ? `<p>Le diste poder a ${esc(me.gave_proxy_to)}.</p>` : '');
    const open = d.questions.filter((q) => q.status === 'open');
    if (!open.length) { box.innerHTML = `<p class="as-idle">${d.rest ? 'No hay ninguna votación abierta. Cuando empiece, toca la pantalla para verla.' : 'No hay ninguna votación abierta en este momento. Deja esta página abierta: aparecerá aquí cuando empiece.'}</p>`; return; }
    box.innerHTML = open.map((q) => {
      if (me.voted.includes(q.id)) return `<section class="as-card"><h2>${esc(q.text)}</h2><p class="as-done">Ya votaste en esta pregunta. Gracias.</p></section>`;
      const type = q.kind === 'multiple' ? 'checkbox' : 'radio';
      const chosen = picked[q.id] || [];
      const warn = askNoGeo === q.id ? '<div class="as-warnbox"><span>No pudimos saber dónde estás. Si votas así, tu voto queda ANULADO. Activa la ubicación del celular y vuelve a intentar.</span><button type="button" class="as-btn" data-retry>Intentar otra vez con ubicación</button><button type="button" class="as-btn as-btn--ghost" data-force>Votar de todas formas (se anula)</button></div>' : '';
      return `<form class="as-card" data-q="${q.id}"><h2>${esc(q.text)}</h2><p>${esc(q.kind === 'multiple' ? 'Puedes marcar varias opciones.' : 'Elige una opción.')}${q.secret ? ' El voto es secreto.' : ''}${d.geo ? ' Para que tu voto valga debes estar en el lugar de la asamblea.' : ''}</p>` +
        q.options.map((o) => `<label class="as-choice"><input type="${type}" name="opt" value="${esc(o.id)}"${chosen.includes(o.id) ? ' checked' : ''}> <span>${esc(o.text)}</span></label>`).join('') +
        `${warn}<button type="submit" class="as-btn"${sending ? ' disabled' : ''}>Votar</button></form>`;
    }).join('');
  }
  function locate() {
    return new Promise((resolve) => {
      if (!('geolocation' in navigator)) { resolve(null); return; }
      navigator.geolocation.getCurrentPosition((p) => resolve({ lat: p.coords.latitude, lng: p.coords.longitude, accuracy: p.coords.accuracy }), () => resolve(null), { enableHighAccuracy: true, timeout: 12000, maximumAge: 30000 });
    });
  }
  async function vote(qid, options, force) {
    if (sending) return;
    sending = true; say('Enviando tu voto…');
    let where = null;
    if (state.geo) {
      where = await locate();
      if (!where && !force) { sending = false; askNoGeo = qid; say(''); paint(state); return; }
    }
    try {
      const res = await fetch(`/asamblea/v/${token}/vote`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(Object.assign({ question_id: qid, options }, where || {})) });
      const d = await res.json().catch(() => null);
      if (!res.ok) throw new Error((d && typeof d.detail === 'string' && d.detail) || 'No se pudo registrar tu voto. Inténtalo de nuevo.');
      askNoGeo = null; delete picked[qid]; sending = false;
      say(d.message, d.cast && d.cast.annulled ? 'err' : 'ok'); paint(d);
    } catch (e) { sending = false; say(e.message === 'Failed to fetch' ? 'No hay conexión. Revisa el internet e inténtalo de nuevo.' : e.message, 'err'); paint(state); }
  }
  box.addEventListener('change', (e) => { const f = e.target.closest('[data-q]'); if (f) picked[Number(f.dataset.q)] = Array.from(f.querySelectorAll('input:checked')).map((i) => i.value); });
  box.addEventListener('submit', (e) => {
    const f = e.target.closest('[data-q]'); if (!f) return;
    e.preventDefault();
    const options = Array.from(f.querySelectorAll('input:checked')).map((i) => i.value);
    if (!options.length) { say('Marca una opción antes de votar.', 'err'); return; }
    vote(Number(f.dataset.q), options, false);
  });
  box.addEventListener('click', (e) => {
    const f = e.target.closest('[data-q]'); if (!f) return;
    const options = Array.from(f.querySelectorAll('input:checked')).map((i) => i.value);
    if (e.target.closest('[data-retry]')) { askNoGeo = null; if (options.length) vote(Number(f.dataset.q), options, false); else paint(state); }
    else if (e.target.closest('[data-force]')) { if (options.length) vote(Number(f.dataset.q), options, true); }
  });
  async function tick(fresh) {
    clearTimeout(timer);
    if (document.hidden) return;
    let wait = 12;
    if (!sending) {
      try { const res = await fetch(`/asamblea/v/${token}/state${fresh === true ? '?fresh=1' : ''}`, { cache: 'no-store' }); if (res.ok) { const d = await res.json(); resting = !!d.rest; const typing = box.querySelector('input:checked') || askNoGeo; wait = d.poll || 12; if (!typing || JSON.stringify(d.questions.map((q) => [q.id, q.status, q.options.length])) !== JSON.stringify((state ? state.questions : []).map((q) => [q.id, q.status, q.options.length])) || JSON.stringify(d.me.voted) !== JSON.stringify(state ? state.me.voted : [])) paint(d); else state = d; } else if (res.status === 404) { box.innerHTML = '<p class="as-idle">Este enlace ya no está disponible.</p>'; return; } } catch (e) { wait = 6; }
    }
    timer = setTimeout(tick, wait * 1000);
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) tick(resting); });
  ['pointerdown', 'keydown'].forEach((ev) => document.addEventListener(ev, () => { if (resting) tick(true); }, { passive: true }));          // en reposo: tocar la pantalla consulta al instante
  tick();
})();
