/* «Jornadas» (Usuarios del evento; docs/30 fase 3): por día, qué jornada hizo cada persona del evento, cómo llegó y sus horas extra. La marca el coordinador y contabilidad la liquida.
   Se guarda AL INSTANTE (PUT /api/events/{id}/staff-shifts). Aquí no se ven valores ni tarifas. Delegación de eventos; sin manejadores en línea. Requiere conexión. */
(function () {
  'use strict';
  const root = document.getElementById('shRoot');
  if (!root) return;
  const eventId = root.dataset.event;
  const $ = (id) => document.getElementById(id);
  const body = $('shBody'), wrap = $('shWrap'), daySel = $('shDay'), allType = $('shAllType'), counts = $('shCounts'), tabSum = $('shTabSum');
  const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const toast = (m, k) => { if (window.showToast) window.showToast(m, k); };
  const WEEK = ['domingo', 'lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado'];
  const dayLabel = (iso) => { const p = iso.split('-').map(Number); const d = new Date(p[0], p[1] - 1, p[2]); return `${WEEK[d.getDay()]} ${p[2]}/${String(p[1]).padStart(2, '0')}`; };
  const STATUS = [['on_time', 'A tiempo'], ['late', 'Tarde'], ['absent', 'No llegó']];
  let data = null, loaded = false;

  async function call(url, opts) {
    let res;
    try { res = await fetch(url, Object.assign({ cache: 'no-store' }, opts || {})); } catch (e) { throw new Error('No hay conexión'); }
    let d = null; try { d = await res.json(); } catch (e) { d = null; }
    if (!res.ok) throw new Error((d && typeof d.detail === 'string' && d.detail) || 'No se pudo guardar');
    return d;
  }
  function paintDays() {
    const keep = daySel.value;
    const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
    daySel.innerHTML = data.days.map((d) => `<option value="${d}">${esc(dayLabel(d))}</option>`).join('');
    daySel.value = data.days.includes(keep) ? keep : (data.days.includes(today) ? today : (data.days[0] || ''));
    allType.innerHTML = data.types.map((t) => `<option value="${t.id}">${esc(t.name)}</option>`).join('');
  }
  function render() {
    const day = daySel.value;
    const of = {}; data.shifts.forEach((s) => { if (s.day === day) of[s.staff_id] = s; });
    if (!data.days.length) { body.innerHTML = '<tr><td colspan="4" class="gw-att__empty">Este evento no tiene fechas. Ponle fecha de inicio y de fin para marcar las jornadas.</td></tr>'; return; }
    body.innerHTML = data.team.length ? data.team.map((p) => {
      const s = of[p.staff_id]; const paid = !!(s && s.paid); const dis = paid ? ' disabled' : '';
      const known = s && s.shift_type_id && !data.types.some((t) => t.id === s.shift_type_id) ? `<option value="${s.shift_type_id}" selected>${esc(s.type_name)}</option>` : '';
      return `<tr data-id="${p.staff_id}"><td class="gw-att__name">${esc(p.name || 'Sin nombre')}<span class="gw-att__sub">${esc(p.username)}</span>${paid ? '<span class="gw-att__sub gw-sh__paid">Ya pagada</span>' : ''}</td>` +
        `<td><select class="gw-select gw-sh__type" data-f="shift_type_id" aria-label="Jornada de ${esc(p.name || p.username)}"${dis}><option value="">Sin jornada</option>${known}${data.types.map((t) => `<option value="${t.id}"${s && s.shift_type_id === t.id ? ' selected' : ''}>${esc(t.name)}</option>`).join('')}</select></td>` +
        `<td><select class="gw-select" data-f="status" aria-label="Cómo llegó ${esc(p.name || p.username)}"${dis}${s ? '' : ' disabled'}>${STATUS.map(([v, t]) => `<option value="${v}"${(s ? s.status : (p.attendance || 'on_time')) === v ? ' selected' : ''}>${t}</option>`).join('')}</select></td>` +
        `<td><input class="gw-input gw-sh__extra" data-f="extra_hours" inputmode="decimal" value="${s && s.extra_hours ? String(s.extra_hours).replace('.', ',') : ''}" placeholder="0" aria-label="Horas extra de ${esc(p.name || p.username)}"${dis}${s ? '' : ' disabled'}></td></tr>`;
    }).join('') : '<tr><td colspan="4" class="gw-att__empty">Todavía no hay personal en este evento. Crea o asigna cuentas en «Cuentas del evento».</td></tr>';
    const marked = data.team.filter((p) => of[p.staff_id]).length;
    counts.innerHTML = `<span class="gw-badge gw-badge--ok">Con jornada: ${marked}</span><span class="gw-badge">Sin jornada: ${data.team.length - marked}</span>`;
    if (tabSum) tabSum.textContent = data.shifts.length ? `${data.shifts.length} jornada(s) marcada(s)` : 'Qué jornada hizo cada uno, por día';
  }
  async function load() {
    wrap.setAttribute('aria-busy', 'true');
    try { data = await call(`/api/events/${eventId}/staff-shifts`); loaded = true; paintDays(); render(); }
    catch (e) { body.innerHTML = '<tr><td colspan="4" class="gw-att__empty">No se pudieron cargar las jornadas. Revisa la conexión y vuelve a abrir esta pestaña.</td></tr>'; }
    wrap.removeAttribute('aria-busy');
  }
  body.addEventListener('change', async (e) => {
    const el = e.target.closest('[data-f]'); if (!el || !data) return;
    const tr = el.closest('tr'); const get = (f) => tr.querySelector(`[data-f="${f}"]`).value;
    const type = get('shift_type_id');
    try {
      data = await call(`/api/events/${eventId}/staff-shifts`, { method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ staff_id: Number(tr.dataset.id), day: daySel.value, shift_type_id: type ? Number(type) : null, status: get('status'), extra_hours: get('extra_hours').trim() || null }) });
    } catch (err) { toast(`${err.message}. La jornada no cambió.`, 'error'); }
    render();
  });
  daySel.addEventListener('change', () => { if (data) render(); });
  $('shAllBtn').addEventListener('click', async () => {
    if (!data || !daySel.value || !allType.value) return;
    try {
      data = await call(`/api/events/${eventId}/staff-shifts/bulk`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ day: daySel.value, shift_type_id: Number(allType.value), staff_ids: [] }) });
      toast(data.marked ? `${data.marked} jornada(s) marcada(s)` : 'Todos ya tenían jornada ese día', data.marked ? 'success' : 'info'); render();
    } catch (err) { toast(err.message, 'error'); }
  });
  document.addEventListener('gw:tabshow', (e) => { if (e.target && e.target.id === 'tab_jornadas') load(); });
  if (!loaded && document.getElementById('tab_jornadas') && document.getElementById('tab_jornadas').getAttribute('aria-selected') === 'true') load();
})();
