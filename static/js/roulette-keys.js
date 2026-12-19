/* Atajos de teclado de la ruleta y puntero que se oculta (17-dic-2026, pedido de Juan David: «que se maneje sin mouse; a la gente no le gusta ver
   el puntero en la pantalla mientras gira»). El mouse sigue funcionando igual: esto solo agrega el teclado.

   RouletteKeys.displayAction(e)   -> 'spin' | 'fullscreen' | 'help' | 'close' | null      pantalla del sorteo (/r/<token>)
   RouletteKeys.operatorAction(e)  -> 'authorize' | null                                    pantalla del operador (Ruleta › Autorizar)
   RouletteKeys.isTyping(target)   -> true si el foco está en un campo de texto (entonces NINGÚN atajo se dispara)
   RouletteKeys.hideIdleCursor(root, ms) oculta el puntero tras `ms` sin moverlo (clase rr-nocursor) y lo devuelve al moverlo
   RouletteKeys.DISPLAY_HELP / OPERATOR_HELP  [[tecla, qué hace]] para la ayuda de la tecla «?»                                     */
(function () {
  const DISPLAY_HELP = [
    ['Espacio o Enter', 'Girar / Detener (lo mismo que el botón)'],
    ['F', 'Pantalla completa'],
    ['Esc', 'Salir de pantalla completa'],
    ['?', 'Mostrar u ocultar esta ayuda'],
    ['A', 'Autorizar el siguiente giro: en la pantalla del operador'],
  ];
  const OPERATOR_HELP = [['A', 'Autorizar el giro (o toda la fila, en «Sorteos en fila»)']];

  function isTyping(t) {
    if (!t || !t.tagName) return false;
    const tag = t.tagName.toLowerCase();
    if (tag === 'textarea' || tag === 'select' || t.isContentEditable) return true;
    if (tag !== 'input') return false;
    return !['button', 'checkbox', 'radio', 'submit', 'reset', 'range', 'color', 'file'].includes((t.type || 'text').toLowerCase());
  }

  const plain = (e) => !e.ctrlKey && !e.metaKey && !e.altKey;

  function displayAction(e) {
    if (!e || e.repeat || isTyping(e.target) || !plain(e)) return null;
    if (e.key === ' ' || e.key === 'Spacebar' || e.key === 'Enter') return 'spin';
    if (e.key === '?') return 'help';
    if (e.key === 'Escape') return 'close';
    const k = String(e.key || '').toLowerCase();
    if (k === 'f') return 'fullscreen';
    return null;
  }

  function operatorAction(e) {
    if (!e || e.repeat || isTyping(e.target) || !plain(e) || e.shiftKey) return null;
    return String(e.key || '').toLowerCase() === 'a' ? 'authorize' : null;
  }

  function hideIdleCursor(root, ms) {
    let timer = null;
    const hide = () => root.classList.add('rr-nocursor');
    const wake = () => { root.classList.remove('rr-nocursor'); clearTimeout(timer); timer = setTimeout(hide, ms || 2000); };
    ['mousemove', 'pointerdown'].forEach((ev) => document.addEventListener(ev, wake, { passive: true }));
    wake();
    return { wake, hide };
  }

  const api = { displayAction, operatorAction, isTyping, hideIdleCursor, DISPLAY_HELP, OPERATOR_HELP };
  if (typeof window !== 'undefined') window.RouletteKeys = api;
  if (typeof module !== 'undefined') module.exports = api;
})();
