/* Orum — Encabezados de tabla que acompañan al bajar (1-dic-2026, pedido de Juan David: «los nombres de las columnas en todas las tablas de la aplicación acompañen siempre»).
   El CSS ya tenía `th { position: sticky }`, pero casi todas las tablas viven dentro de `.gw-table-wrap` (overflow-x: auto), y ahí el encabezado solo se pega dentro de esa caja,
   que no baja: al hacer scroll de la página los títulos se perdían. Este script, para CUALQUIER tabla con <thead> de la aplicación:
   - cuando el encabezado sale por arriba (debajo de la barra fija de navegación, de la barra de búsqueda o del borde superior de una ventana con scroll) y la tabla sigue a la vista,
     muestra una copia fija del encabezado con los mismos anchos de columna, colores y desplazamiento horizontal;
   - un clic en la copia hace clic en el original (casillas «seleccionar todo», ordenar…);
   - no toca la tabla ni sus datos; una tabla se excluye con `data-gw-sticky="off"`. Las tablas que en celular se vuelven tarjetas (thead oculto) se saltan solas.
   Sin dependencias; se carga en todas las páginas desde _gw_head.html. */
(function () {
  'use strict';
  if (typeof window === 'undefined' || typeof document === 'undefined' || !document.addEventListener) return;
  const STYLE_PROPS = ['backgroundColor', 'color', 'fontFamily', 'fontSize', 'fontWeight', 'textAlign', 'verticalAlign', 'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft',
    'borderBottomWidth', 'borderBottomStyle', 'borderBottomColor', 'whiteSpace', 'textTransform', 'letterSpacing', 'lineHeight'];
  const floats = new Map();          // tabla -> { box, clone, sig }
  let queued = false;

  function scrollParent(el) {
    for (let p = el.parentElement; p && p !== document.body && p !== document.documentElement; p = p.parentElement) {
      const cs = getComputedStyle(p);
      if (/(auto|scroll|overlay)/.test(cs.overflowY) && p.scrollHeight > p.clientHeight + 2) return p;
    }
    return null;
  }
  function hScroller(table) {          // la caja que desplaza la tabla de lado (overflow-x), para recortar y seguir su scroll
    for (let p = table.parentElement; p && p !== document.body; p = p.parentElement) {
      if (/(auto|scroll|hidden)/.test(getComputedStyle(p).overflowX)) return p;
    }
    return null;
  }
  /* Borde superior útil: las barras pegadas arriba (navegación, búsqueda, barra de trabajo) tapan lo que pasa por debajo. */
  function topLimit(table, sp) {
    if (sp) return Math.max(0, sp.getBoundingClientRect().top);
    let lim = 0;
    document.querySelectorAll('.gw-nav, .gw-workarea__bar, .gw-search, [data-gw-sticky-bar]').forEach((b) => {
      if (b.contains(table)) return;
      const pos = getComputedStyle(b).position;
      if (pos !== 'sticky' && pos !== 'fixed') return;
      const r = b.getBoundingClientRect();
      if (r.height && r.top <= 2 + lim && r.bottom > lim) lim = r.bottom;
    });
    return lim;
  }
  function build(table, thead) {
    const box = document.createElement('div');
    box.className = 'gw-sticky-head';
    box.setAttribute('aria-hidden', 'true');
    box.style.cssText = 'position:fixed;z-index:900;overflow:hidden;pointer-events:auto;display:none;box-shadow:var(--gw-shadow-sm, 0 2px 6px rgba(0,0,0,.15));';
    const t = document.createElement('table');
    t.className = table.className;
    t.style.cssText = 'margin:0;border-collapse:' + getComputedStyle(table).borderCollapse + ';table-layout:fixed;';
    const h = thead.cloneNode(true);
    h.querySelectorAll('[id]').forEach((n) => n.removeAttribute('id'));
    h.querySelectorAll('[name]').forEach((n) => n.removeAttribute('name'));
    h.querySelectorAll('input, button, select, a, [tabindex]').forEach((n) => n.setAttribute('tabindex', '-1'));
    t.appendChild(h);
    box.appendChild(t);
    box.addEventListener('click', (e) => {          // la copia reenvía el clic al mismo elemento del encabezado original
      const path = []; let n = e.target;
      while (n && n !== h) { const par = n.parentElement; if (!par) return; path.unshift(Array.prototype.indexOf.call(par.children, n)); n = par; }
      let o = thead; for (const i of path) { o = o && o.children[i]; }
      if (o && o.click) { e.preventDefault(); o.click(); setTimeout(() => { const f = floats.get(table); if (f) f.sig = ''; schedule(); }, 0); }
    });
    document.body.appendChild(box);
    return { box, table: t, head: h };
  }
  function sync(f, thead) {
    const src = thead.querySelectorAll('th, td'), dst = f.head.querySelectorAll('th, td');
    const srcCb = thead.querySelectorAll('input[type="checkbox"]'), dstCb = f.head.querySelectorAll('input[type="checkbox"]');
    dstCb.forEach((c, i) => { if (srcCb[i]) { c.checked = srcCb[i].checked; c.indeterminate = srcCb[i].indeterminate; } });
    src.forEach((cell, i) => {
      const d = dst[i]; if (!d) return;
      const cs = getComputedStyle(cell), w = cell.getBoundingClientRect().width;
      d.style.width = w + 'px'; d.style.minWidth = w + 'px'; d.style.maxWidth = w + 'px'; d.style.boxSizing = 'border-box';
      STYLE_PROPS.forEach((p) => { d.style[p] = cs[p]; });
      if (cs.backgroundColor === 'rgba(0, 0, 0, 0)' || cs.backgroundColor === 'transparent') d.style.backgroundColor = 'var(--gw-surface-2, #f5f5f5)';
      d.style.position = 'static';
    });
  }
  function update() {
    queued = false;
    const seen = new Set();
    document.querySelectorAll('table').forEach((table) => {
      if (table.closest('.gw-sticky-head') || table.getAttribute('data-gw-sticky') === 'off') return;
      const thead = table.tHead;
      if (!thead || !thead.offsetHeight || !table.offsetParent) return;
      seen.add(table);
      const sp = scrollParent(table);
      const lim = topLimit(table, sp);
      const tr = table.getBoundingClientRect(), hr = thead.getBoundingClientRect();
      const show = hr.top < lim - 1 && tr.bottom > lim + hr.height * 2;
      let f = floats.get(table);
      if (!show) { if (f) f.box.style.display = 'none'; return; }
      const sig = thead.innerHTML;
      if (!f || f.sig !== sig) { if (f) f.box.remove(); f = Object.assign(build(table, thead), { sig }); floats.set(table, f); }
      sync(f, thead);
      const hs = hScroller(table), cr = hs ? hs.getBoundingClientRect() : tr;
      const left = Math.max(cr.left, sp ? sp.getBoundingClientRect().left : 0), right = Math.min(cr.right, sp ? sp.getBoundingClientRect().right : window.innerWidth);
      f.box.style.display = 'block';
      f.box.style.top = lim + 'px';
      f.box.style.left = left + 'px';
      f.box.style.width = Math.max(0, right - left) + 'px';
      f.table.style.width = tr.width + 'px';
      f.table.style.transform = 'translateX(' + (tr.left - left) + 'px)';
    });
    floats.forEach((f, table) => { if (!seen.has(table) || !table.isConnected) { if (!table.isConnected) { f.box.remove(); floats.delete(table); } else f.box.style.display = 'none'; } });
  }
  function schedule() { if (!queued) { queued = true; (window.requestAnimationFrame || setTimeout)(update); } }
  document.addEventListener('scroll', schedule, true);          // captura: también el scroll de cajas internas (ventanas, listas)
  window.addEventListener('resize', schedule);
  document.addEventListener('DOMContentLoaded', schedule);
  setInterval(schedule, 1500);          // tablas que se pintan tarde o cambian de contenido sin scroll
  window.GWStickyHead = { refresh: schedule };
})();
