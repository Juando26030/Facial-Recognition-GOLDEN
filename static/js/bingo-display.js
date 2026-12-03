/* Pantalla del proyector del bingo (/bingo/<token>): bombo, balota grande, tablero de las 75 y, al final, el ganador. Voz opcional del navegador (speechSynthesis; sin costo de nube).
   Pide el estado solo con la pestaña a la vista y al ritmo que le indica el servidor (2 s con un juego en curso, 12 s sin él); el servidor responde de una copia en memoria. */
(function () {
  'use strict';
  const token = document.body.dataset.token;
  const $ = (id) => document.getElementById(id);
  const LETTERS = 'BINGO';
  const letter = (n) => LETTERS[Math.floor((n - 1) / 15)];
  const reduce = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
  const board = $('bgBoard'), ball = $('bgBall'), statusEl = $('bgStatus');
  let resting = false, looping = false, gameId = null, shown = 0, queue = [], busy = false, voiceOn = false, voiceWanted = false, celebrated = null, timer = 0, spinning = false, live = false;

  // tablero
  for (let r = 0; r < 5; r++) {
    const row = document.createElement('div'); row.className = 'bg-row'; row.dataset.l = LETTERS[r];
    row.innerHTML = `<span class="bg-letter">${LETTERS[r]}</span>` + Array.from({ length: 15 }, (_, i) => `<span class="bg-num" data-n="${r * 15 + i + 1}">${r * 15 + i + 1}</span>`).join('');
    board.appendChild(row);
  }
  const cell = (n) => board.querySelector(`[data-n="${n}"]`);
  const chip = (n) => `<span class="bg-chip" data-l="${letter(n)}">${n}</span>`;

  // voz
  function say(text) {
    if (!voiceOn || !('speechSynthesis' in window)) return;
    try { const u = new SpeechSynthesisUtterance(text); u.lang = 'es-CO'; u.rate = 0.9; const v = speechSynthesis.getVoices().find((x) => /^es/i.test(x.lang)); if (v) u.voice = v; speechSynthesis.speak(u); } catch (e) { /* sin voz en este navegador */ }
  }
  $('bgVoice').addEventListener('click', () => { voiceOn = true; $('bgVoice').hidden = true; say('Voz activada'); });

  // bombo: balotas rebotando dentro de un círculo (solo se anima con un juego en curso y la pestaña a la vista)
  const cv = $('bgDrum'), g = cv.getContext('2d');
  const COLORS = ['#4f8fe8', '#e2574c', '#e8c25a', '#3fbf7f', '#b07be6'];
  const bits = Array.from({ length: 16 }, (_, i) => ({ x: Math.random() - 0.5, y: Math.random() - 0.5, vx: (Math.random() - 0.5) * 0.9, vy: (Math.random() - 0.5) * 0.9, c: COLORS[i % 5] }));
  function drum(now) {
    const w = cv.clientWidth * (window.devicePixelRatio || 1); if (cv.width !== w) { cv.width = w; cv.height = w; }
    const R = w / 2; g.clearRect(0, 0, w, w);
    g.beginPath(); g.arc(R, R, R * 0.96, 0, 7); g.fillStyle = 'rgba(255,255,255,.06)'; g.fill(); g.lineWidth = R * 0.035; g.strokeStyle = '#d4a63f'; g.stroke();
    const speed = spinning ? 2.4 : 0.5;
    for (const b of bits) {
      b.x += b.vx * 0.016 * speed; b.y += b.vy * 0.016 * speed; b.vy += 0.01 * speed;
      const d = Math.hypot(b.x, b.y); if (d > 0.4) { const nx = b.x / d, ny = b.y / d, dot = b.vx * nx + b.vy * ny; b.vx -= 2 * dot * nx; b.vy -= 2 * dot * ny; b.x = nx * 0.4; b.y = ny * 0.4; if (spinning) { b.vx += (Math.random() - 0.5) * 0.4; b.vy -= Math.random() * 0.4; } }
      g.beginPath(); g.arc(R + b.x * 2 * R * 0.9, R + b.y * 2 * R * 0.9, R * 0.085, 0, 7); g.fillStyle = b.c; g.fill();
    }
    looping = live && !document.hidden && !reduce;
    if (looping) requestAnimationFrame(drum);
  }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  async function reveal(n, fast) {
    if (!fast && !reduce) { spinning = true; ball.dataset.on = '0'; await sleep(900); spinning = false; }
    ball.dataset.l = letter(n); $('bgBallL').textContent = letter(n); $('bgBallN').textContent = n;
    ball.dataset.on = '0'; void ball.offsetWidth; ball.dataset.on = '1';
    const c = cell(n); if (c) { c.dataset.on = '1'; if (!fast) { c.dataset.new = '1'; setTimeout(() => { delete c.dataset.new; }, 1600); } }
    if (!fast) { say(`${letter(n)}. ${n}`); await sleep(reduce ? 200 : 900); }
  }
  async function drain() {
    if (busy) return; busy = true;
    while (queue.length) { const fast = queue.length > 3; await reveal(queue.shift(), fast); }
    busy = false;
  }
  function confetti() {
    if (reduce) return;
    const c = $('bgConfetti'), x = c.getContext('2d'); c.width = innerWidth; c.height = innerHeight;
    const p = Array.from({ length: 160 }, () => ({ x: Math.random() * c.width, y: -Math.random() * c.height, v: 2 + Math.random() * 4, s: 6 + Math.random() * 8, c: COLORS[(Math.random() * 5) | 0], r: Math.random() * 6 }));
    let frames = 0;
    (function tick() { x.clearRect(0, 0, c.width, c.height); for (const q of p) { q.y += q.v; q.r += 0.1; if (q.y > c.height) q.y = -10; x.save(); x.translate(q.x, q.y); x.rotate(q.r); x.fillStyle = q.c; x.fillRect(-q.s / 2, -q.s / 2, q.s, q.s * 0.6); x.restore(); }
      if (++frames < 600 && $('bgWin').dataset.on === '1' && !document.hidden) requestAnimationFrame(tick); })();
  }
  function paint(d) {
    const gm = d.game;
    voiceWanted = !!d.voice; $('bgVoice').hidden = !voiceWanted || voiceOn || !('speechSynthesis' in window);
    if (!gm) { statusEl.textContent = 'Esperando el juego…'; $('bgGame').textContent = ''; $('bgFigure').hidden = true; return; }
    if (gm.id !== gameId) {           // juego nuevo: tablero limpio
      gameId = gm.id; shown = 0; queue = []; celebrated = null; $('bgWin').dataset.on = '0'; ball.dataset.on = '0';
      board.querySelectorAll('.bg-num').forEach((c) => { delete c.dataset.on; delete c.dataset.new; }); $('bgLast').innerHTML = '';
    }
    $('bgGame').textContent = gm.label; $('bgFigure').hidden = false; $('bgFigureName').textContent = gm.pattern_label;
    $('bgMini').innerHTML = Array.from({ length: 25 }, (_, i) => `<i data-on="${gm.pattern_cells.includes(i) ? 1 : 0}"></i>`).join('');
    if (gm.balls.length > shown) { queue.push(...gm.balls.slice(shown)); shown = gm.balls.length; drain(); }
    $('bgLast').innerHTML = gm.balls.slice(-6, -1).reverse().map(chip).join('');
    $('bgCount').textContent = gm.count ? `${gm.count} de 75 balotas` : '';
    const wasLive = live; live = gm.status === 'running';
    if (live && !wasLive && !looping) requestAnimationFrame(drum);
    statusEl.textContent = gm.status === 'ready' ? 'El juego está por empezar' : gm.status === 'paused' ? 'Juego en pausa' : gm.status === 'finished' ? 'Juego terminado' : (gm.pace === 'manual' ? 'Atentos a la siguiente balota' : 'Cantando balotas…');
    if (gm.status === 'finished' && celebrated !== gm.id) {
      celebrated = gm.id;
      const show = () => { if (busy) { setTimeout(show, 400); return; }
        const w = gm.winners || [];
        $('bgWinN').textContent = w.length ? w.map((x) => x.name || `Cartón ${x.card}`).join(' · ') : 'Tenemos ganador';
        $('bgWinC').textContent = w.filter((x) => x.card).length ? 'Cartón ' + w.filter((x) => x.card).map((x) => x.card).join(', ') : '';
        $('bgWin').dataset.on = '1'; confetti(); say('¡Bingo! ' + (w.length ? w.map((x) => x.name || `cartón ${x.card}`).join(' y ') : '')); };
      show();
    }
  }
  async function tick(fresh) {
    clearTimeout(timer);
    if (document.hidden) return;
    let wait = 12;
    try { const res = await fetch(`/bingo/${token}/state${fresh === true ? '?fresh=1' : ''}`, { cache: 'no-store' }); if (res.ok) { const d = await res.json(); paint(d); wait = d.poll || 12; resting = !!d.rest; if (resting) statusEl.textContent = 'Pantalla en reposo. Tócala para reanudar.'; } else if (res.status === 404) { statusEl.textContent = 'Pantalla no disponible'; return; } } catch (e) { wait = 5; }
    timer = setTimeout(tick, wait * 1000);
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) { tick(resting); if (live && !looping) requestAnimationFrame(drum); } });
  ['pointerdown', 'keydown'].forEach((ev) => document.addEventListener(ev, () => { if (resting) tick(true); }, { passive: true }));          // en reposo: tocar la pantalla consulta al instante
  requestAnimationFrame(drum);
  tick();
})();
