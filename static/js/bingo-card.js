/* Cartón virtual del bingo (/bingo/c/<token>): la persona lo ve en su celular y las balotas se marcan solas. Pide el estado solo con la página a la vista, al ritmo que indica el servidor. */
(function () {
  'use strict';
  const token = document.body.dataset.token;
  const $ = (id) => document.getElementById(id);
  const LETTERS = 'BINGO';
  const letter = (n) => LETTERS[Math.floor((n - 1) / 15)];
  const grid = $('bcGrid');
  let built = false, timer = 0, vibrated = null, resting = false;
  function build(card) {
    grid.innerHTML = card.cells.map((v, i) => i === 12 ? '<span class="bg-cell" data-free="1" data-on="1">LIBRE</span>' : `<span class="bg-cell" data-n="${v}">${v}</span>`).join('');
    $('bcNumber').textContent = 'Cartón ' + card.number; $('bcHolder').textContent = card.holder || '';
    built = true;
  }
  function paint(d) {
    if (!built) build(d.card);
    const gm = d.game, balls = gm ? gm.balls : [], set = new Set(balls);
    grid.querySelectorAll('[data-n]').forEach((c, k) => { c.dataset.on = set.has(Number(c.dataset.n)) ? '1' : '0'; });
    Array.from(grid.children).forEach((c, i) => { c.dataset.fig = gm && gm.pattern_cells.includes(i) && gm.pattern !== 'line' && gm.pattern !== 'row' ? '1' : '0'; });
    $('bcGame').textContent = !gm ? 'Esperando el juego…' : gm.status === 'ready' ? `${gm.label}: por empezar` : gm.status === 'paused' ? `${gm.label}: en pausa` : gm.status === 'finished' ? `${gm.label}: terminado` : gm.label;
    $('bcFigure').textContent = gm ? 'Figura: ' + gm.pattern_label : '';
    const last = balls[balls.length - 1], chip = $('bcLast');
    chip.hidden = !last; if (last) { chip.textContent = `${letter(last)} ${last}`; chip.dataset.l = letter(last); }
    $('bcCount').textContent = balls.length ? `${balls.length} balotas` : '';
    $('bcBalls').innerHTML = balls.slice().reverse().map((n) => `<span class="bg-chip" data-l="${letter(n)}">${n}</span>`).join('');
    const won = !!d.card.complete_at;
    $('bcBingo').hidden = !won;
    if (won && gm && vibrated !== gm.id) { vibrated = gm.id; try { if (navigator.vibrate) navigator.vibrate([200, 100, 200, 100, 400]); } catch (e) { /* sin vibración */ } }
  }
  async function tick(fresh) {
    clearTimeout(timer);
    if (document.hidden) return;
    let wait = 12;
    try { const res = await fetch(`/bingo/c/${token}/state${fresh === true ? '?fresh=1' : ''}`, { cache: 'no-store' }); if (res.ok) { const d = await res.json(); paint(d); wait = d.poll || 12; resting = !!d.rest; if (resting) $('bcGame').textContent = 'En reposo. Toca la pantalla cuando empiece el juego.'; } else if (res.status === 404) { $('bcGame').textContent = 'Este cartón ya no está disponible'; return; } } catch (e) { wait = 6; }
    timer = setTimeout(tick, wait * 1000);
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) tick(resting); });
  ['pointerdown', 'keydown'].forEach((ev) => document.addEventListener(ev, () => { if (resting) tick(true); }, { passive: true }));          // en reposo: tocar la pantalla consulta al instante
  tick();
})();
