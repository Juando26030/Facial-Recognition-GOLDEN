// Portal de inicio (templates/portal.html): saludo según la hora del equipo. Las escenas 3D viven en portal-escenas.js. No pide nada al servidor.
(function () {
  'use strict';
  var greet = document.querySelector('[data-pt-greeting]');
  if (greet) { var h = new Date().getHours(); greet.textContent = h < 12 ? 'Buenos días' : (h < 19 ? 'Buenas tardes' : 'Buenas noches'); }
})();
