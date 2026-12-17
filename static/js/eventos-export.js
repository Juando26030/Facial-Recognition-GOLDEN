/* Excel de eventos (17-dic-2026): elegir eventos concretos en el panel «Descargar Excel de eventos» de /eventos.
   Lista con casillas y buscador; la lista se carga UNA vez al abrir el panel (/api/events, con archivados). Lo elegido va en el campo oculto `ids` (separado por comas)
   y, si hay algo elegido, las fechas, el estado y «archivados» se desactivan (el servidor tampoco los usa). Máximo 500 eventos. */
(function () {
  'use strict';
  var MAX = 500, SHOWN = 200;

  function esc(v) { return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function norm(v) { return String(v || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase(); }
  function fmt(d) { if (!d) return ''; var p = String(d).slice(0, 10).split('-'); return p.length === 3 ? p[2] + '/' + p[1] + '/' + p[0] : ''; }

  function init() {
    var box = document.getElementById('evExport');
    var list = document.getElementById('exPickList');
    if (!box || !list) return;
    var search = document.getElementById('exPickSearch'), count = document.getElementById('exPickCount'), clear = document.getElementById('exPickClear');
    var hidden = document.getElementById('exIds'), form = box.querySelector('form');
    var grid = form.querySelector('.gw-export__grid');
    var idle = count.textContent;
    var events = [], chosen = new Set(), loaded = false;

    function sync() {
      hidden.value = Array.from(chosen).join(',');
      var n = chosen.size;
      count.textContent = n ? (n === 1 ? '1 evento elegido' : n + ' eventos elegidos') + ': salen solo esos; no cuentan las fechas, el estado ni «archivados».' : idle;
      clear.hidden = !n;
      grid.classList.toggle('is-off', n > 0);
      grid.querySelectorAll('input, select').forEach(function (el) { el.disabled = n > 0; });
    }

    function render() {
      var q = norm(search.value).split(/\s+/).filter(Boolean);
      var hits = events.filter(function (e) {
        var hay = norm([e.name, e.event_code, e.tenant_name, e.city].join(' '));
        return q.every(function (w) { return hay.indexOf(w) !== -1; });
      });
      if (!hits.length) { list.innerHTML = '<p class="gw-hint">' + (events.length ? 'Ningún evento coincide con la búsqueda.' : 'No hay eventos.') + '</p>'; return; }
      var html = hits.slice(0, SHOWN).map(function (e) {
        var meta = [e.event_code, fmt(e.start_date), e.tenant_name, e.archived ? 'Archivado' : ''].filter(Boolean).join(' · ');
        return '<label class="gw-export__item"><input type="checkbox" value="' + esc(e.id) + '"' + (chosen.has(String(e.id)) ? ' checked' : '') + '>' +
          '<span>' + esc(e.name) + (meta ? ' <small>' + esc(meta) + '</small>' : '') + '</span></label>';
      }).join('');
      if (hits.length > SHOWN) html += '<p class="gw-hint">Hay ' + hits.length + ' eventos que coinciden; escribe más para ver los demás.</p>';
      list.innerHTML = html;
    }

    function load() {
      if (loaded) return;
      loaded = true;
      fetch('/api/events?include_archived=true', { credentials: 'same-origin' }).then(function (r) {
        if (!r.ok) throw new Error('http');
        return r.json();
      }).then(function (rows) {
        events = (rows || []).slice().sort(function (a, b) { return String(b.start_date || '').localeCompare(String(a.start_date || '')); });
        render();
      }).catch(function () {
        loaded = false;
        list.innerHTML = '<p class="gw-hint">No se pudo cargar la lista de eventos. Cierra y abre el panel para intentarlo de nuevo.</p>';
      });
    }

    box.addEventListener('toggle', function () { if (box.open) load(); });
    if (box.open) load();
    search.addEventListener('input', render);
    search.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') ev.preventDefault(); });          // Enter busca, no descarga
    list.addEventListener('change', function (ev) {
      var cb = ev.target;
      if (!cb || cb.type !== 'checkbox') return;
      if (cb.checked) {
        if (chosen.size >= MAX) { cb.checked = false; if (window.showToast) window.showToast('Puedes elegir hasta ' + MAX + ' eventos a la vez.', 'error'); return; }
        chosen.add(cb.value);
      } else chosen.delete(cb.value);
      sync();
    });
    clear.addEventListener('click', function () { chosen.clear(); render(); sync(); search.focus(); });
    form.addEventListener('submit', sync);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
