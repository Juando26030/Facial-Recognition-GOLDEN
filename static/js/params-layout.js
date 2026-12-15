/* Parámetros del evento: diseño de la pantalla (15-dic-2026). Sin <script> en línea; todo por delegación.
   1) La columna de secciones de la izquierda se puede OCULTAR (queda una franja angosta con solo los íconos, para seguir cambiando de sección) y volver a mostrar con un botón. Se recuerda por
      persona en este navegador (localStorage, dentro de try/catch: si está bloqueado, funciona igual pero no se recuerda). Solo ≥ 900 px; en celular la lista ya es una fila que se desplaza.
   2) Tabla «Campos de la persona» (`[data-gw-fieldscroll]`): botones «← →» arriba para ver las columnas de la derecha sin bajar hasta la barra, y a cada celda se le pone su rótulo
      (`data-label`, tomado del encabezado) para que en celular cada campo se vea como una TARJETA con las mismas opciones. Es genérico: una columna nueva entra sola. */
(function () {
  'use strict';
  var NAV_MIN = '(min-width: 900px)';

  function storage() { try { return window.localStorage; } catch (e) { return null; } }
  function userKey() {
    var who = document.querySelector('.gw-parametros__who');
    return 'gw-params-nav:' + (who ? who.textContent.replace(/\s+/g, ' ').trim().toLowerCase() : 'anon');
  }
  function reduced() { return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches; }
  function el(tag, cls, text) { var n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; }

  /* ---------- 1) columna de secciones ---------- */
  function initNav() {
    var root = document.getElementById('paramsRoot');
    var list = root && root.querySelector('.gw-tablist');
    if (!root || !list || document.querySelector('[data-gw-navtoggle]')) return;
    list.id = list.id || 'paramsTablist';
    var bar = el('div', 'gw-navbar');
    var btn = el('button', 'gw-btn gw-btn--secondary gw-btn--sm');
    btn.type = 'button'; btn.setAttribute('data-gw-navtoggle', ''); btn.setAttribute('aria-controls', list.id);
    bar.appendChild(btn);
    root.parentNode.insertBefore(bar, root);
    var sym = el('span', null, '«'), lbl = el('span', null, 'Mostrar los nombres de las secciones');
    sym.setAttribute('aria-hidden', 'true');
    btn.appendChild(sym); btn.appendChild(document.createTextNode(' ')); btn.appendChild(lbl);
    function paint(collapsed) {          // texto fijo + aria-pressed (sin doble negación): presionado = los nombres se ven
      root.classList.toggle('gw-tabs--rail', collapsed);
      btn.setAttribute('aria-pressed', collapsed ? 'false' : 'true');
      sym.textContent = collapsed ? '»' : '«';
    }
    function tabTitles() {          // con la franja angosta el nombre no se ve: queda en el title junto con los avisos «Sin guardar» / «Requiere acción»
      list.querySelectorAll('.gw-tab').forEach(function (t) {
        var name = t.querySelector('.gw-tab__name'); if (!name) return;
        var parts = [name.textContent.trim()];
        t.querySelectorAll('.gw-tab__flag').forEach(function (f) { if (!f.hidden) parts.push(f.textContent.replace(/\s+/g, ' ').trim()); });
        t.title = parts.join(' · ');
      });
    }
    tabTitles();
    if (window.MutationObserver) new MutationObserver(tabTitles).observe(list, { attributes: true, attributeFilter: ['hidden'], subtree: true, characterData: true, childList: true });
    var st = storage(), key = userKey(), saved = false;
    try { saved = !!st && st.getItem(key) === '1'; } catch (e) { saved = false; }
    paint(saved);
    btn.addEventListener('click', function () {
      var now = !root.classList.contains('gw-tabs--rail');
      paint(now);
      try { if (st) st.setItem(key, now ? '1' : '0'); } catch (e) { /* sin memoria: igual funciona */ }
    });
  }

  /* ---------- 2) tabla de campos ---------- */
  function labelCells(wrap) {
    var table = wrap.querySelector('table'); if (!table) return;
    var heads = Array.prototype.map.call(table.querySelectorAll('thead th'), function (th) {
      var c = th.cloneNode(true);
      c.querySelectorAll('.gw-help, .gw-sr-only, .gw-popover').forEach(function (n) { n.remove(); });
      return c.textContent.replace(/\s+/g, ' ').trim();
    });
    table.querySelectorAll('tbody tr').forEach(function (tr) {
      Array.prototype.forEach.call(tr.children, function (td, i) {
        if (td.tagName === 'TD' && !td.hasAttribute('data-label') && heads[i]) td.setAttribute('data-label', heads[i]);
      });
    });
  }
  function initFields() {
    document.querySelectorAll('[data-gw-fieldscroll]').forEach(function (wrap) {
      if (wrap.dataset.gwReady) return;
      wrap.dataset.gwReady = '1';
      wrap.tabIndex = 0;          // se puede desplazar con las flechas del teclado
      wrap.setAttribute('role', 'region');
      wrap.setAttribute('aria-label', 'Tabla de campos del evento (se desplaza hacia los lados y hacia abajo)');
      var bar = el('div', 'gw-scrollbar');
      var left = el('button', 'gw-btn gw-btn--secondary gw-btn--sm', '← Atrás'), right = el('button', 'gw-btn gw-btn--secondary gw-btn--sm', 'Más columnas →');
      left.type = right.type = 'button';
      left.setAttribute('aria-label', 'Ver las columnas de la izquierda'); right.setAttribute('aria-label', 'Ver las columnas de la derecha');
      var hint = el('span', 'gw-hint', 'También puedes desplazarte con Mayús + la rueda del ratón o con el dedo.');
      bar.appendChild(left); bar.appendChild(right); bar.appendChild(hint);
      wrap.parentNode.insertBefore(bar, wrap);
      function step(dir) {
        var first = wrap.querySelector('thead th:nth-child(2)');
        var sticky = first ? first.offsetLeft + first.offsetWidth : 0;
        wrap.scrollBy({ left: dir * Math.max(120, (wrap.clientWidth - sticky) * 0.8), behavior: reduced() ? 'auto' : 'smooth' });
      }
      left.addEventListener('click', function () { step(-1); });
      right.addEventListener('click', function () { step(1); });
      function sync() {
        var overflow = wrap.scrollWidth - wrap.clientWidth > 4;
        bar.hidden = !overflow;
        left.disabled = wrap.scrollLeft <= 2;
        right.disabled = wrap.scrollLeft + wrap.clientWidth >= wrap.scrollWidth - 2;
      }
      wrap.addEventListener('scroll', sync, { passive: true });
      window.addEventListener('resize', sync);
      var tbody = wrap.querySelector('tbody');
      if (tbody && window.MutationObserver) new MutationObserver(function () { labelCells(wrap); sync(); }).observe(tbody, { childList: true, subtree: true });
      if (window.ResizeObserver) new ResizeObserver(sync).observe(wrap);
      labelCells(wrap); sync();
    });
  }

  function run() { initNav(); initFields(); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run); else run();
})();
