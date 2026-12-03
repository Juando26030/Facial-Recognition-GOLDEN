/* Pantalla del proyector de la asamblea (/asamblea/<token>): quórum y la votación en curso con sus barras; al cerrarse, la decisión. Pide el estado solo con la pestaña a la vista y al
   ritmo que indica el servidor (2 s con una votación abierta, 12 s sin ella); el servidor responde de una copia en memoria. */
(function () {
  'use strict';
  const token = document.body.dataset.token;
  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const num = (v) => Number(v || 0).toLocaleString('es-CO', { maximumFractionDigits: 2 });
  let timer = 0, resting = false;
  function paint(d) {
    const q = d.quorum;
    $('asQuorum').innerHTML = `<p data-ok="${q.reached ? 1 : 0}"><span>Quórum ${q.reached ? 'alcanzado' : 'pendiente'}</span><strong>${num(q.basis === 'weight' ? q.weight_percent : q.people_percent)} %</strong></p>` +
      `<div class="as-bar" data-ok="${q.reached ? 1 : 0}"><i data-w="${Math.min(100, q.basis === 'weight' ? q.weight_percent : q.people_percent)}"></i></div><p><span>${q.present_people} de ${q.total_people} personas</span><span>se necesita más del ${num(q.required)} %</span></p>`;
    const open = d.questions.filter((x) => x.status === 'open');
    const closed = d.questions.filter((x) => x.status === 'closed');
    const cur = open[open.length - 1] || closed[closed.length - 1];
    if (!cur) { $('asMain').innerHTML = '<p class="as-wait">Esperando la primera votación…</p>'; }
    else {
      const r = cur.result, isOpen = cur.status === 'open';
      const bars = r ? `<div class="as-opts">${r.options.map((o) => `<div class="as-opt" data-win="${!isOpen && r.winner === o.id ? 1 : 0}"><span>${esc(o.text)}</span><div class="as-bar"><i data-w="${Math.min(100, o.percent)}"></i></div><b>${num(o.percent)} %</b></div>`).join('')}</div>`
        : '<p class="as-wait">Votación secreta: el resultado se muestra al cerrar.</p>';
      const ok = !isOpen && r ? (r.approved === true || (r.approved == null && r.winner) ? 1 : 0) : '';
      $('asMain').innerHTML = `<p class="as-tag" data-open="${isOpen ? 1 : 0}">${isOpen ? 'Votación abierta' : 'Resultado'}</p><h2 class="as-question">${esc(cur.text)}</h2>` +
        `<p class="as-rule">${esc(cur.majority_label)}${cur.majority === 'qualified' ? ' (' + num(cur.majority_percent) + ' %)' : ''} · han votado ${cur.participation.votes} (${num(cur.participation.weight_percent)} % de los coeficientes)</p>${bars}` +
        (!isOpen && r ? `<p class="as-decision" data-ok="${ok}">${esc(r.decision)}</p>` : '');
    }
    document.querySelectorAll('[data-w]').forEach((el) => { el.style.width = el.dataset.w + '%'; });
    $('asFoot').textContent = `${closed.length} votación(es) cerrada(s)${open.length > 1 ? ` · ${open.length} abiertas` : ''}`;
  }
  async function tick(fresh) {
    clearTimeout(timer);
    if (document.hidden) return;
    let wait = 12;
    try { const res = await fetch(`/asamblea/${token}/state${fresh === true ? '?fresh=1' : ''}`, { cache: 'no-store' }); if (res.ok) { const d = await res.json(); paint(d); wait = d.poll || 12; resting = !!d.rest; if (resting) $('asFoot').textContent = 'Pantalla en reposo. Tócala para reanudar.'; } else if (res.status === 404) { $('asMain').innerHTML = '<p class="as-wait">Pantalla no disponible</p>'; return; } } catch (e) { wait = 5; }
    timer = setTimeout(tick, wait * 1000);
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) tick(resting); });
  ['pointerdown', 'keydown'].forEach((ev) => document.addEventListener(ev, () => { if (resting) tick(true); }, { passive: true }));          // en reposo: tocar la pantalla consulta al instante
  tick();
})();
