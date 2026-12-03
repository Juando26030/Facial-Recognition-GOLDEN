/* Campana de notificaciones de la cuenta (Fase 5; ampliada el 3-dic-2026, docs/30 fase 1). Va ARRIBA A LA DERECHA (dentro del encabezado; flotante arriba si la pantalla no tiene encabezado).
   Sin sondeo (Neon no se apaga si hay consultas frecuentes): UNA petición al abrir la página; después la campana se actualiza sola cuando el servidor EMPUJA un aviso (Web Push →
   static/js/gw-push-sw.js → mensaje a esta pestaña). Si la pestaña estuvo oculta más de 5 minutos, al volver refresca el número una vez.
   También: activar los avisos en este dispositivo (celular o computador, aunque Orum esté cerrado) y elegir qué grupos llegan al celular o al correo.
   Delegación de eventos, todo texto escapado, sin alert/confirm. */
(function () {
  'use strict';
  if (document.getElementById('gwBell')) return;
  const esc = (t) => String(t == null ? '' : t).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const icon = (n) => `<svg class="gw-icon" aria-hidden="true"><use href="/static/img/icons.svg#i-${n}"/></svg>`;
  const toast = (m, k) => { if (typeof window.showToast === 'function') window.showToast(m, k || 'info'); };
  const wrap = document.createElement('div');
  wrap.className = 'gw-bell'; wrap.id = 'gwBell';
  wrap.innerHTML = '<button type="button" class="gw-btn gw-btn--secondary gw-bell__btn" id="gwBellBtn" data-gw-busy-off aria-haspopup="dialog" aria-expanded="false" aria-controls="gwBellPanel" aria-label="Notificaciones">' +
    icon('bell') + '<span class="gw-bell__n" id="gwBellN" hidden>0</span></button>' +
    '<div class="gw-bell__panel" id="gwBellPanel" role="dialog" aria-label="Notificaciones" hidden>' +
    '<div class="gw-bell__head"><strong id="gwBellTitle">Notificaciones</strong><span class="gw-bell__tools">' +
    '<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" id="gwBellAll">Marcar leídas</button>' +
    '<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm gw-bell__gear" id="gwBellPrefs" aria-label="Elegir qué avisos recibo" title="Elegir qué avisos recibo">' + icon('settings') + '</button></span></div>' +
    '<div class="gw-bell__push" id="gwBellPush" hidden></div>' +
    '<div id="gwBellList" aria-live="polite"></div>' +
    '<div id="gwBellPrefsBox" hidden></div></div>';
  const nav = document.querySelector('.golden-header .golden-nav') || document.querySelector('.golden-header .golden-header-container');
  if (nav) { wrap.classList.add('gw-bell--inline'); const out = nav.querySelector('a[href*="logout"], form[action*="logout"], [data-gw-logout]'); const anchor = out ? (out.closest('form') || out) : null; if (anchor && anchor.parentNode === nav) nav.insertBefore(wrap, anchor); else nav.appendChild(wrap); } else document.body.appendChild(wrap);
  if (!document.querySelector('link[rel="manifest"]')) { const m = document.createElement('link'); m.rel = 'manifest'; m.href = '/manifest.webmanifest'; document.head.appendChild(m); }          // «Agregar a inicio» (requisito de Apple para los avisos en iPhone)
  const $ = (id) => wrap.querySelector('#' + id);
  const btn = $('gwBellBtn'), panel = $('gwBellPanel'), badge = $('gwBellN'), list = $('gwBellList'), pushBox = $('gwBellPush'), prefsBox = $('gwBellPrefsBox'), title = $('gwBellTitle');
  let me = null, pushCfg = { enabled: false, key: '' }, swReg = null, lastCheck = Date.now(), prefsOpen = false;

  function paintCount(n) {
    n = Number(n) || 0;
    badge.textContent = n > 99 ? '99+' : String(n); badge.hidden = !n; btn.setAttribute('aria-label', n ? `Notificaciones: ${n} sin leer` : 'Notificaciones');
    try { if (navigator.setAppBadge) { if (n) navigator.setAppBadge(n); else if (navigator.clearAppBadge) navigator.clearAppBadge(); } } catch (e) { /* sin insignia */ }
  }
  async function load() {
    if (!list.firstChild && window.GW && window.GW.skeleton) window.GW.skeleton(list, { kind: 'list', rows: 3, label: 'Cargando notificaciones…' });      // abre y carga: la campana no se ve vacía
    try {
      const res = await fetch('/api/notifications?limit=20');
      if (res.status === 401) { wrap.remove(); return; }
      if (!res.ok) throw new Error();
      const d = await res.json();
      paintCount(d.unread); lastCheck = Date.now();
      list.innerHTML = d.items.length ? d.items.map((n) => `<div class="gw-bell__item${n.read ? '' : ' gw-bell__item--new'}" data-id="${n.id}" data-url="${esc(n.url || '')}" role="button" tabindex="0">` +
        `<strong>${esc(n.title)}</strong>${n.body ? `<p>${esc(n.body)}</p>` : ''}<span class="gw-hint">${esc(new Date(n.created_at).toLocaleString())}</span></div>`).join('') : '<p class="gw-hint">No tienes notificaciones.</p>';
    } catch (e) { list.innerHTML = '<p class="gw-hint">No se pudieron cargar las notificaciones.</p>'; }
  }
  function showPrefs(o) { prefsOpen = o; prefsBox.hidden = !o; list.hidden = o; pushBox.hidden = o || !pushBox.firstChild; title.textContent = o ? 'Qué avisos recibo' : 'Notificaciones'; $('gwBellAll').hidden = o; }
  async function open(o) { panel.hidden = !o; btn.setAttribute('aria-expanded', o ? 'true' : 'false'); if (o) { showPrefs(false); paintPush(); await load(); } }
  async function readItem(el) {
    const id = el.dataset.id;
    try { const res = await fetch(`/api/notifications/${id}/read`, { method: 'POST' }); if (res.ok) { const d = await res.json(); paintCount(d.unread); el.classList.remove('gw-bell__item--new'); } } catch (e) { /* sin conexión: se queda sin leer */ }
    if (/^\/(?![\/\\])/.test(el.dataset.url || '')) window.location.href = el.dataset.url;          // solo rutas internas («//otro-sitio» o «/\otro» no)
  }

  // ---- Avisos en este dispositivo (Web Push) -----------------------------------------------------------------------------------------------------------------------------------
  const pushSupported = 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
  const isIos = /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  const standalone = (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) || window.navigator.standalone === true;
  function keyBytes(b64) { const pad = '='.repeat((4 - (b64.length % 4)) % 4), raw = atob((b64 + pad).replace(/-/g, '+').replace(/_/g, '/')); const out = new Uint8Array(raw.length); for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i); return out; }
  const ownerKey = 'gw_push_owner';
  function owner() { try { return localStorage.getItem(ownerKey) || ''; } catch (e) { return ''; } }
  function setOwner(v) { try { if (v) localStorage.setItem(ownerKey, v); else localStorage.removeItem(ownerKey); } catch (e) { /* sin almacenamiento */ } }
  async function registration() {
    if (swReg) return swReg;
    swReg = await navigator.serviceWorker.register('/gw-push-sw.js', { scope: '/' });
    return swReg;
  }
  async function sendSub(sub) {
    const j = sub.toJSON();
    const res = await fetch('/api/notifications/push/subscribe', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ endpoint: j.endpoint, keys: j.keys }) });
    if (!res.ok) throw new Error('subscribe');
    setOwner(me + '|' + j.endpoint.slice(-24));
  }
  async function ensureSub(interactive) {
    const reg = await registration();
    let sub = await reg.pushManager.getSubscription();
    if (!sub) { if (!interactive) return null; sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(pushCfg.key) }); }
    if (interactive || owner() !== me + '|' + sub.endpoint.slice(-24)) await sendSub(sub);          // dispositivo compartido: pasa a la cuenta que tiene la sesión
    return sub;
  }
  async function paintPush() {
    pushBox.innerHTML = '';
    if (!pushCfg.enabled) { pushBox.hidden = true; return; }
    let html = '';
    if (!pushSupported) {
      html = isIos && !standalone ? '<p class="gw-hint">Para recibir avisos en este iPhone: toca Compartir y luego «Agregar a inicio». Abre Orum desde ese ícono y activa los avisos aquí.</p>' : '';
    } else if (Notification.permission === 'denied') {
      html = '<p class="gw-hint">Los avisos están bloqueados en este navegador. Actívalos en los permisos del sitio (el candado junto a la dirección).</p>';
    } else {
      let sub = null;
      try { sub = await (await registration()).pushManager.getSubscription(); } catch (e) { sub = null; }
      html = sub && Notification.permission === 'granted'
        ? '<p class="gw-hint">' + icon('check') + ' Este dispositivo recibe los avisos aunque Orum esté cerrado. <button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-bell-push="test">Probar</button> <button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-bell-push="off">Desactivar</button></p>'
        : '<button type="button" class="gw-btn gw-btn--primary gw-btn--sm" data-bell-push="on">' + icon('bell') + ' Recibir avisos en este dispositivo</button><p class="gw-hint">Te llegan al celular o al computador aunque Orum esté cerrado.</p>';
    }
    pushBox.innerHTML = html; pushBox.hidden = !html || prefsOpen;
  }
  async function pushAction(what) {
    try {
      if (what === 'on') {
        const perm = await Notification.requestPermission();
        if (perm !== 'granted') { toast('No se activaron: el navegador no dio permiso para mostrar avisos.', 'error'); return paintPush(); }
        await ensureSub(true); toast('Listo: este dispositivo recibirá los avisos.', 'success');
      } else if (what === 'off') {
        const sub = await (await registration()).pushManager.getSubscription();
        if (sub) { await fetch('/api/notifications/push/unsubscribe', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ endpoint: sub.endpoint }) }); await sub.unsubscribe(); }
        setOwner(''); toast('Este dispositivo ya no recibirá avisos.', 'info');
      } else if (what === 'test') {
        const res = await fetch('/api/notifications/push/test', { method: 'POST' });
        toast(res.ok ? 'Enviado: debe llegarte en unos segundos.' : 'No se pudo enviar la prueba.', res.ok ? 'success' : 'error');
      }
    } catch (e) { toast('No se pudo completar. Revisa la conexión e intenta de nuevo.', 'error'); }
    paintPush();
  }

  // ---- Qué avisos recibo ----------------------------------------------------------------------------------------------------------------------------------------------------------
  async function loadPrefs() {
    showPrefs(true);
    prefsBox.innerHTML = '<p class="gw-hint">Cargando…</p>';
    try {
      const res = await fetch('/api/notifications/prefs');
      if (!res.ok) throw new Error();
      const d = await res.json();
      prefsBox.innerHTML = '<p class="gw-hint">La campana recibe todo. Elige qué llega además al celular y al correo.' + (d.has_email ? '' : ' Tu cuenta no tiene correo registrado: los de correo no saldrán.') + '</p>' +
        '<div class="gw-bell__prefs">' + d.groups.map((g) => `<div class="gw-bell__pref" data-group="${esc(g.group)}"><div><strong>${esc(g.label)}</strong><span class="gw-hint">${esc(g.help)}</span></div>` +
          `<label class="gw-check"><input type="checkbox" data-pref="push"${g.push ? ' checked' : ''}${d.push_enabled ? '' : ' disabled'}> Celular</label>` +
          `<label class="gw-check"><input type="checkbox" data-pref="mail"${g.mail ? ' checked' : ''}> Correo</label></div>`).join('') + '</div>' +
        '<button type="button" class="gw-btn gw-btn--secondary gw-btn--sm" id="gwBellPrefsBack">Volver a las notificaciones</button>';
    } catch (e) { prefsBox.innerHTML = '<p class="gw-hint">No se pudieron cargar tus preferencias.</p><button type="button" class="gw-btn gw-btn--secondary gw-btn--sm" id="gwBellPrefsBack">Volver</button>'; }
  }
  async function savePref(row) {
    const body = { group: row.dataset.group, push: row.querySelector('[data-pref="push"]').checked, mail: row.querySelector('[data-pref="mail"]').checked };
    try { const res = await fetch('/api/notifications/prefs', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }); if (!res.ok) throw new Error(); }
    catch (e) { toast('No se pudo guardar la preferencia.', 'error'); }
  }

  btn.addEventListener('click', () => open(panel.hidden));
  $('gwBellAll').addEventListener('click', async () => { try { await fetch('/api/notifications/read-all', { method: 'POST' }); } catch (e) { /* nada */ } paintCount(0); list.querySelectorAll('.gw-bell__item--new').forEach((x) => x.classList.remove('gw-bell__item--new')); });
  $('gwBellPrefs').addEventListener('click', () => { if (prefsOpen) { showPrefs(false); paintPush(); } else loadPrefs(); });
  panel.addEventListener('click', (e) => {
    const p = e.target.closest('[data-bell-push]'); if (p) { pushAction(p.dataset.bellPush); return; }
    if (e.target.closest('#gwBellPrefsBack')) { showPrefs(false); paintPush(); return; }
    const it = e.target.closest('#gwBellList [data-id]'); if (it) readItem(it);
  });
  prefsBox.addEventListener('change', (e) => { const row = e.target.closest('[data-group]'); if (row) savePref(row); });
  list.addEventListener('keydown', (e) => { if (e.key === 'Enter') { const it = e.target.closest('[data-id]'); if (it) readItem(it); } });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !panel.hidden) { open(false); btn.focus(); } });
  document.addEventListener('click', (e) => { if (!panel.hidden && !wrap.contains(e.target)) open(false); });

  // El servidor empujó un aviso: el service worker lo muestra y avisa aquí (la campana cambia sola, sin consultar).
  if ('serviceWorker' in navigator) navigator.serviceWorker.addEventListener('message', (e) => {
    const d = e.data || {};
    if (d.type !== 'gw-notification') return;
    if (typeof d.unread === 'number') paintCount(d.unread);
    lastCheck = Date.now();
    if (!panel.hidden && !prefsOpen) load();
    if (document.visibilityState === 'visible') toast(d.title || 'Tienes una notificación nueva', 'info');
  });
  // Al volver a la pestaña después de un rato largo, un solo refresco del número (no es un sondeo: lo dispara la persona al volver).
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible' && me && Date.now() - lastCheck > 5 * 60 * 1000) { lastCheck = Date.now(); fetch('/api/notifications?unread=1&limit=1').then((r) => (r.ok ? r.json() : null)).then((d) => { if (d) paintCount(d.unread); }).catch(() => {}); } });
  // Al cerrar sesión, este dispositivo deja de recibir los avisos de esta cuenta (equipos compartidos).
  document.addEventListener('submit', (e) => {
    const f = e.target; if (!f || !f.getAttribute || f.getAttribute('action') !== '/logout' || !pushSupported || !owner()) return;
    setOwner('');
    navigator.serviceWorker.getRegistration('/').then((reg) => reg && reg.pushManager.getSubscription()).then((sub) => { if (sub) { fetch('/api/notifications/push/unsubscribe', { method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ endpoint: sub.endpoint }) }).catch(() => {}); sub.unsubscribe().catch(() => {}); } }).catch(() => {});
  }, true);

  fetch('/api/notifications/setup').then((r) => { if (r.status === 401) { wrap.remove(); return null; } return r.ok ? r.json() : null; }).then((d) => {
    if (!d) return;
    me = String(d.me); pushCfg = d.push || pushCfg; paintCount(d.unread); lastCheck = Date.now();
    if (pushCfg.enabled && pushSupported && Notification.permission === 'granted') ensureSub(false).catch(() => {});          // ya había dado permiso: se mantiene al día sin preguntar
  }).catch(() => {});
})();
