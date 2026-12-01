// Portal de inicio (templates/portal.html): saludo según la hora del equipo y un leve giro 3D de la escena al mover el mouse sobre la tarjeta.
// Las animaciones son CSS (static/css/gw-portal.css); sin este archivo la pantalla funciona igual. No pide nada al servidor.
(function () {
  'use strict';
  var greet = document.querySelector('[data-pt-greeting]');
  if (greet) { var h = new Date().getHours(); greet.textContent = h < 12 ? 'Buenos días' : (h < 19 ? 'Buenas tardes' : 'Buenas noches'); }

  var still = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var mouse = window.matchMedia && window.matchMedia('(hover: hover) and (pointer: fine)').matches;
  if (still || !mouse) return;
  document.querySelectorAll('[data-pt-card]').forEach(function (card) {
    var scene = card.querySelector('.pt-scene'), frame = 0;
    if (!scene) return;
    card.addEventListener('pointermove', function (e) {
      if (frame) return;
      frame = requestAnimationFrame(function () {
        frame = 0;
        var r = card.getBoundingClientRect();
        var x = (e.clientX - r.left) / r.width - 0.5, y = (e.clientY - r.top) / r.height - 0.5;
        scene.style.setProperty('--pt-ry', (x * 10).toFixed(2) + 'deg');
        scene.style.setProperty('--pt-rx', (y * -8).toFixed(2) + 'deg');
      });
    });
    card.addEventListener('pointerleave', function () { scene.style.removeProperty('--pt-ry'); scene.style.removeProperty('--pt-rx'); });
  });
})();
