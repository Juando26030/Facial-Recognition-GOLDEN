/* Usuarios del evento (/kiosk/{id}/usuarios): carga y acciones sobre las cuentas del evento. Delegación de eventos (sin onclick en línea).
   Las rutas, los permisos y los textos de confirmación son los de siempre; GW.busy da la rueda a los botones que hacen una petición. */
(function () {
    'use strict';
    const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const ROLES = { digitador: 'Digitador', cliente: 'Cliente', coordinador: 'Coordinador', comercial: 'Comercial', admin: 'Administrador', super_admin: 'Superadministrador' };
    const busy = (btn, work) => (window.GW && window.GW.busy ? window.GW.busy(btn, work) : Promise.resolve(work()));
    const tempForm = document.getElementById('tempUserForm');
    const assignForm = document.getElementById('assignExistingForm');
    const listEl = document.getElementById('tempUsersList');
    const statusEl = document.getElementById('tempUsersStatus');
    const eventId = window.EVENT_ID;
    const iconsScript = document.querySelector('script[data-icons]');
    const ICONS = (iconsScript && iconsScript.dataset.icons) || '/static/img/icons.svg';

    function setStatus(text, isErr) {
        statusEl.textContent = text || '';
        statusEl.classList.toggle('gw-msg--err', !!(text && isErr));
    }

    const LOCAL = !!window.IS_LOCAL_SERVER;
    if (LOCAL) { const g = document.getElementById('grpExistente'); if (g) g.open = true; }          // en el servidor local lo único que se hace aquí es asignar: ese grupo ya abierto          // 1-dic-2026: en el servidor local no se cambian contraseñas, correos ni se borran cuentas (todo eso es de la nube)
    function cardHtml(u) {
        const PL = window.UsuariosCompromiso;
        const rol = u.event_only ? 'Coordinador (temporal)' : (u.client_temp ? 'Cliente (temporal)' : (u.shared ? 'Digitador fijo (cuenta compartida)' : (ROLES[u.role] || u.role)));
        const nombre = u.full_name || 'Sin nombre';
        const st = loginState[u.id] || {};
        const estado = (u.is_active ? '<span class="gw-badge gw-badge--ok">Activo</span>' : '<span class="gw-badge gw-badge--warn">Inactivo</span>')
            + (st.locked ? ' <span class="gw-badge gw-badge--err">Bloqueada</span>' : '')
            + (st.login_pending ? ' <span class="gw-badge gw-badge--warn">Está intentando ingresar</span>' : '')
            + (PL && u.role === 'digitador' ? PL.badges(u.id) : '');
        // S1: ingreso autorizado por el coordinador y desbloqueo (app/routers/login_approval.py). Solo lo ve quien administra las cuentas temporales de este evento.
        const PLG = PL && u.role === 'digitador';      // compromiso digital (usuarios-compromiso.js): sin firmar no se ofrece «Permitir»; el servidor también lo rechaza
        const allowBtn = PLG && PL.blocked(u.id) ? ''
            : `<button type="button" class="gw-btn gw-btn--sm gw-btn--primary" data-act="allow" data-id="${esc(u.id)}" data-username="${esc(u.username)}"><span>Permitir</span></button>`;
        const loginBtns = !canManage || u.role !== 'digitador' || u.client_temp || u.shared ? '' : (st.login_pending
            ? allowBtn
              + `<button type="button" class="gw-btn gw-btn--sm gw-btn--danger-outline" data-act="deny" data-id="${esc(u.id)}" data-username="${esc(u.username)}"><span>No permitir</span></button>`
            : '') + (st.locked
            ? `<button type="button" class="gw-btn gw-btn--sm gw-btn--secondary" data-act="unlock" data-id="${esc(u.id)}" data-username="${esc(u.username)}"><svg class="gw-icon gw-icon--sm" aria-hidden="true"><use href="${esc(ICONS)}#i-lock"/></svg><span>Desbloquear</span></button>`
            : '');
        const reset = !LOCAL && u.role === 'digitador'
            ? `<button type="button" class="gw-btn gw-btn--sm gw-btn--secondary" data-act="reset" data-id="${esc(u.id)}" data-username="${esc(u.username)}" data-client="${u.client_temp || u.shared ? '1' : '0'}" data-fixed="${u.shared ? '1' : '0'}"><svg class="gw-icon gw-icon--sm" aria-hidden="true"><use href="${esc(ICONS)}#i-lock"/></svg><span>${u.shared ? 'Cambiar contraseña' : 'Restablecer contraseña'}</span></button>` : '';
        const resend = !LOCAL && canManage && u.role === 'digitador' && !u.client_temp && !u.shared
            ? (u.has_email
                ? `<button type="button" class="gw-btn gw-btn--sm gw-btn--secondary" data-act="resend" data-id="${esc(u.id)}" data-username="${esc(u.username)}"><span>Reenviar correo</span></button>`
                : `<button type="button" class="gw-btn gw-btn--sm gw-btn--secondary" data-act="setmail" data-id="${esc(u.id)}" data-username="${esc(u.username)}"><span>Agregar correo</span></button>`) : '';
        return `<article class="gw-card-row gw-usr__row${PL && u.role === 'digitador' && PL.hasAlert && PL.hasAlert(u.id) ? ' gw-usr__row--alert' : ''}">
            <div class="gw-card-row__head gw-usr__head">
                <div class="gw-usr__c-user" title="${esc(nombre)} · usuario ${esc(u.username)}"><span class="gw-card-row__title gw-usr__name">${esc(nombre)}</span><span class="gw-usr__login">Usuario: ${esc(u.username)}</span></div>
                <span class="gw-rowact gw-usr__badges"><span class="gw-badge gw-badge--info gw-usr__c-role">${esc(rol)}</span><span class="gw-usr__c-state">${estado}</span></span>
            </div>
            <div class="gw-card-row__actions gw-usr__actions gw-usr__c-act">
                ${loginBtns}
                ${PLG ? PL.actions(u.id) : ''}
                ${reset}
                ${resend}
                <button type="button" class="gw-btn gw-btn--sm gw-btn--danger-outline" data-act="revoke" data-id="${esc(u.id)}"><svg class="gw-icon gw-icon--sm" aria-hidden="true"><use href="${esc(ICONS)}#i-close"/></svg><span>Quitar de este evento</span></button>
                ${LOCAL ? '' : `<div class="gw-menu gw-usr__more"><button type="button" class="gw-btn gw-btn--secondary gw-btn--sm gw-menu__btn" data-menu aria-haspopup="true" aria-expanded="false" aria-label="Más acciones de ${esc(u.username)}"><svg class="gw-icon" aria-hidden="true"><use href="${esc(ICONS)}#i-more"/></svg></button>
                    <div class="gw-menu__panel" role="menu" hidden><button type="button" class="gw-menu__item gw-menu__item--danger" role="menuitem" data-act="delete" data-id="${esc(u.id)}" data-username="${esc(u.username)}" data-role="${esc(u.event_only ? 'digitador' : u.role)}"><svg class="gw-icon gw-icon--sm" aria-hidden="true"><use href="${esc(ICONS)}#i-trash"/></svg><span>${u.role === 'digitador' || u.event_only ? 'Eliminar cuenta' : 'Archivar cuenta'}</span></button></div></div>`}
            </div>
        </article>`;
    }

    let allUsers = [], pageIdx = 0;
    let loginState = {}, loginStateKey = '', canManage = false, prevPending = new Set();
    const LOGIN_STATE_MS = 10000;
    let pendingCount = 0;
    const approveAllBtn = document.getElementById('approveAllBtn');
    const approveAllLabel = document.getElementById('approveAllLabel');

    // «Autorizar a todos los pendientes»: solo se ve si hay alguien esperando (y quien lo ve puede administrar las cuentas y el evento está en proceso).
    function updateApproveAll() {
        if (!approveAllBtn) return;
        approveAllBtn.hidden = pendingCount < 1;
        if (approveAllLabel) approveAllLabel.textContent = pendingCount > 0 ? `Autorizar a todos los pendientes (${pendingCount})` : 'Autorizar a todos los pendientes';
    }

    async function approveAll() {
        const n = pendingCount;
        if (n < 1) return;
        if (!(await showConfirm(`Se autorizará el ingreso de <strong>${n}</strong> ${n === 1 ? 'persona que está esperando' : 'personas que están esperando'} en este evento. ¿Autorizar?`, { confirmLabel: 'Autorizar a todos' }))) return;
        approveAllBtn.disabled = true;
        approveAllBtn.setAttribute('aria-busy', 'true');
        try {
            const reqs = {};          // solo se autorizan las solicitudes que se están viendo (su código); una nueva que llegue después no se autoriza a ciegas
            Object.values(loginState).forEach((a) => { if (a.login_pending && a.req) reqs[a.id] = a.req; });
            const res = await fetch(`/api/events/${eventId}/staff-users/approve-all`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reqs }) });
            const d = await res.json().catch(() => ({}));
            if (!res.ok) {
                showToast(typeof d.detail === 'string' ? d.detail : 'No se pudo autorizar a los pendientes', 'error');
            } else {
                const why = Object.entries(d.skipped_reasons || {}).map(([k, v]) => `${v} por ${k}`).join(', ');
                let msg = `${d.approved} autorizado(s)`;
                if (d.skipped) msg += `. ${d.skipped} omitido(s)${why ? ' (' + why + ')' : ''}`;
                if (d.truncated) msg += '. Quedan más pendientes: vuelve a pulsar el botón';
                showToast(msg, d.approved ? 'success' : 'info');
            }
        } catch (e) {
            showToast('No se pudo autorizar. Revisa la conexión.', 'error');
        } finally {
            approveAllBtn.disabled = false;
            approveAllBtn.removeAttribute('aria-busy');
            await loadLoginState();
        }
    }
    if (approveAllBtn) approveAllBtn.addEventListener('click', approveAll);

    // Bloqueos e intentos de ingreso: se piden al cargar y cada ~10 s SOLO mientras la página está abierta y visible (document.visibilityState).
    async function loadLoginState() {
        try {
            const res = await fetch(`/api/events/${eventId}/staff-users/login-state`, { cache: 'no-store' });
            if (!res.ok) return;
            const d = await res.json();
            const map = {};
            (d.accounts || []).forEach((a) => { map[a.id] = a; });
            const key = JSON.stringify([d.can_manage, (d.accounts || []).map((a) => [a.id, a.locked, a.login_pending, a.req])]);
            canManage = !!d.can_manage;
            loginState = map;
            pendingCount = canManage && d.event_in_progress ? (d.accounts || []).filter((a) => a.login_pending).length : 0;
            updateApproveAll();
            if (key !== loginStateKey) {
                const firstPending = (d.accounts || []).some((a) => a.login_pending && !prevPending.has(a.id));
                prevPending = new Set((d.accounts || []).filter((a) => a.login_pending).map((a) => a.id));
                loginStateKey = key;
                const menuOpen = listEl.querySelector('.gw-menu__panel:not([hidden])');
                if (!menuOpen) drawUsers();
                if (firstPending && canManage) showToast('Alguien de este evento está intentando ingresar: revisa la lista para permitirlo o no.', 'info');
            }
        } catch (e) { /* sin red un momento: se vuelve a intentar en el siguiente turno */ }
    }
    const tickLoginState = () => { if (document.visibilityState === 'visible') loadLoginState(); };
    if (window.GW && window.GW.poll) window.GW.poll(tickLoginState, LOGIN_STATE_MS); else setInterval(tickLoginState, LOGIN_STATE_MS);      // sin uso 60 s no consulta la base (toast.js, GW.idle)
    document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') loadLoginState(); });
    document.addEventListener('compromiso:cambio', () => { if (!listEl.querySelector('.gw-menu__panel:not([hidden])')) drawUsers(); });      // usuarios-compromiso.js: firmas nuevas o cambios
    const PAGER_KEY = 'usuarios';
    const pagerEl = document.getElementById('tempUsersPager');
    const purgeBtn = document.getElementById('purgeTempBtn');
    const purgeZone = document.getElementById('purgeTempZone');      // zona de peligro al final de la lista (22-nov-2026): se muestra y se oculta junto con el botón
    const showPurge = (on) => { if (purgeBtn) purgeBtn.hidden = !on; if (purgeZone) purgeZone.hidden = !on; };

    const findEl = document.getElementById('usrFind'), countEl = document.getElementById('usrCount');
    const normTxt = (v) => String(v == null ? '' : v).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
    if (findEl) findEl.addEventListener('input', () => { pageIdx = 0; drawUsers(); });          // buscar en la lista por nombre, usuario o rol
    function drawUsers() {
        if (!allUsers.length) {
            listEl.innerHTML = `<div class="gw-empty" role="note"><p>Todavía no hay cuentas asignadas a este evento.</p><p class="gw-hint">${LOCAL ? 'Asigna una con «Asignar una cuenta que ya existe».' : 'Crea la primera con «Crear una cuenta nueva» o sube un Excel.'}</p></div>`;
            if (countEl) countEl.textContent = '';
            if (pagerEl) pagerEl.replaceChildren();
            showPurge(false);
            return;
        }
        const q = findEl ? normTxt(findEl.value).trim() : '';
        const shown = q ? allUsers.filter((u) => normTxt(`${u.username} ${u.full_name || ''} ${ROLES[u.role] || u.role}`).includes(q)) : allUsers;
        if (countEl) countEl.textContent = q ? `${shown.length} de ${allUsers.length} cuentas` : `${allUsers.length} ${allUsers.length === 1 ? 'cuenta' : 'cuentas'}`;
        const pg = window.GW && window.GW.pageSlice ? window.GW.pageSlice(PAGER_KEY, shown, pageIdx) : { items: shown, page: 0 };
        pageIdx = pg.page;
        listEl.innerHTML = '<div class="gw-rows__head gw-usr__colhead" aria-hidden="true"><span>Persona</span><span>Rol</span><span>Estado</span><span>Acciones</span></div>'
            + (shown.length ? pg.items.map(cardHtml).join('') : '<div class="gw-empty" role="note"><p>Ninguna cuenta coincide con la búsqueda.</p></div>');
        if (pagerEl && window.GW && window.GW.pagerBar) {
            pagerEl.replaceChildren(window.GW.pagerBar({ key: PAGER_KEY, total: shown.length, page: pageIdx, onPage: (i) => { pageIdx = i; drawUsers(); }, onSize: () => { pageIdx = 0; drawUsers(); } }));
        }
        showPurge(allUsers.some((u) => u.role === 'digitador'));
    }

    async function loadTempUsers() {
        listEl.setAttribute('aria-busy', 'true');
        try {
            const res = await fetch(`/api/events/${eventId}/staff-users`);
            if (!res.ok) throw new Error('http ' + res.status);
            allUsers = await res.json();
            setStatus('');
            drawUsers();
            loadLoginState();
        } catch (e) {
            listEl.innerHTML = '';
            if (pagerEl) pagerEl.replaceChildren();
            setStatus('No se pudieron cargar las cuentas. Revisa la conexión y vuelve a intentar.', true);
            const retry = document.createElement('button');
            retry.type = 'button'; retry.className = 'gw-btn gw-btn--secondary gw-btn--sm'; retry.setAttribute('data-act', 'reload'); retry.textContent = 'Reintentar';
            listEl.appendChild(retry);
        } finally {
            listEl.removeAttribute('aria-busy');
        }
    }

    /* Combobox «Asignar cuenta ya existente»: escribir filtra por usuario, nombre y rol; el id elegido va en #assignableValue (lo que lee el envío). */
    const combo = { items: [], shown: [], active: -1 };
    const cInput = document.getElementById('assignableSelect');
    const cList = document.getElementById('assignableList');
    const cValue = document.getElementById('assignableValue');
    const norm = (v) => String(v == null ? '' : v).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
    const comboLabel = (s) => `${s.username}${s.full_name ? ' - ' + s.full_name : ''} (${s.event_only ? 'coordinador temporal' : s.role})`;

    function comboOpen(open) {
        cList.hidden = !open;
        cInput.setAttribute('aria-expanded', open ? 'true' : 'false');
        if (!open) { combo.active = -1; cInput.removeAttribute('aria-activedescendant'); }
    }
    function comboSetActive(i) {
        const opts = cList.querySelectorAll('[role="option"]');
        opts.forEach((o, k) => o.setAttribute('aria-selected', k === i ? 'true' : 'false'));
        combo.active = i;
        if (i >= 0 && opts[i]) { cInput.setAttribute('aria-activedescendant', opts[i].id); opts[i].scrollIntoView({ block: 'nearest' }); }
        else cInput.removeAttribute('aria-activedescendant');
    }
    function comboRender() {
        const q = norm(cInput.value).trim();
        combo.shown = combo.items.filter((s) => !q || norm(`${s.username} ${s.full_name || ''} ${s.role} ${ROLES[s.role] || ''} ${s.event_only ? 'coordinador temporal' : ''}`).includes(q));
        cList.innerHTML = combo.shown.length
            ? combo.shown.map((s, i) => `<li role="option" id="assignableOpt${i}" class="gw-combo__opt" data-i="${i}" aria-selected="false">${esc(comboLabel(s))}</li>`).join('')
            : '<li class="gw-combo__empty" role="presentation">No hay usuarios que coincidan.</li>';
        comboSetActive(-1);
    }
    function comboPick(i) {
        const s = combo.shown[i];
        if (!s) return;
        cValue.value = s.id;
        cInput.value = comboLabel(s);
        comboOpen(false);
    }
    function comboInit() {
        cInput.addEventListener('input', () => { cValue.value = ''; comboRender(); comboOpen(true); });
        cInput.addEventListener('focus', () => { comboRender(); comboOpen(true); });
        cInput.addEventListener('keydown', (ev) => {
            const n = combo.shown.length;
            if (ev.key === 'ArrowDown') { ev.preventDefault(); if (cList.hidden) { comboRender(); comboOpen(true); } if (n) comboSetActive((combo.active + 1) % n); }
            else if (ev.key === 'ArrowUp') { ev.preventDefault(); if (cList.hidden) { comboRender(); comboOpen(true); } if (n) comboSetActive(combo.active <= 0 ? n - 1 : combo.active - 1); }
            else if (ev.key === 'Enter') { if (!cList.hidden && combo.active >= 0) { ev.preventDefault(); comboPick(combo.active); } else if (!cList.hidden && n === 1 && cInput.value.trim()) { ev.preventDefault(); comboPick(0); } }
            else if (ev.key === 'Escape') { if (!cList.hidden) { ev.preventDefault(); comboOpen(false); } }
        });
        cList.addEventListener('mousedown', (ev) => ev.preventDefault());      // el clic no le quita el foco al campo
        cList.addEventListener('click', (ev) => { const o = ev.target.closest('[data-i]'); if (o) comboPick(Number(o.getAttribute('data-i'))); });
        document.addEventListener('click', (ev) => { if (!ev.target.closest('#assignableCombo')) comboOpen(false); });
        cInput.addEventListener('blur', () => comboOpen(false));
    }

    async function loadAssignableOptions() {
        if (!assignForm) return;
        const res = await fetch('/api/staff/assignable');
        const list = await res.json();
        combo.items = list.filter((s) => s.role !== 'cliente');          // las cuentas cliente de evento ya no se asignan: para eso están los enlaces con vencimiento
        comboInit();
    }

    async function errDetail(res, fallback) {
        const err = await res.json().catch(() => ({}));
        return typeof err.detail === 'string' ? err.detail : fallback;
    }

    // Cliente temporal (12-nov-2026): sin cédula (el servidor genera usuario y contraseña) y los datos se muestran UNA sola vez.
    const roleSel = document.getElementById('eventRoleSelect');
    const userField = document.getElementById('uUsernameField');
    const userInput = document.getElementById('uUsername');
    const roleHint = document.getElementById('uRoleHint');
    const credBox = document.getElementById('clientCreds');
    const HINT_DIG = 'La contraseña de la cuenta es la misma cédula: no hay que escribirla.';
    const HINT_COO = 'Tiene los permisos de un coordinador, pero SOLO sobre este evento: no ve otros eventos, clientes, CRM ni configuraciones, y su acceso termina cuando el evento finaliza. Se crea igual que un coordinador normal: tú le pones usuario, contraseña inicial y teléfono (el correo es opcional); la persona cambia la contraseña al primer ingreso.';
    const HINT_CLI = 'Para el cliente que también interviene en la base: tiene los mismos permisos del digitador, pero entra con un usuario y una contraseña propios que se generan solos, sin que el coordinador tenga que autorizar cada ingreso. Escribe solo su nombre.';
    const HINT_FIX = 'Cuenta compartida para cuando no alcanzaste a crearle usuario a alguien: sirve en varios equipos y en varios eventos al mismo tiempo, entra sin esperar tu autorización y le pide a cada persona su nombre. Tú eliges el usuario (por ejemplo «apoyo1») y escribes la contraseña (o dejas que el sistema la genere y la muestre una vez); nunca se le pide cambiarla. Si ese usuario ya existe como cuenta fija, solo se asigna a este evento. No cuenta para el pago de digitadores.';
    function syncRole() {
        const isFixed = !!roleSel && roleSel.value === 'digitador_fijo';
        const isClient = !!roleSel && roleSel.value === 'cliente_temp';
        const isCoord = !!roleSel && roleSel.value === 'coordinador_temp';
        if (userField) userField.hidden = isClient;
        if (userInput) userInput.required = !isClient;
        const pwField = document.getElementById('uPasswordField'), pwInput = document.getElementById('uPassword'), phInput = document.getElementById('uPhone'), phLabel = document.getElementById('uPhoneLabel');
        if (pwField) pwField.hidden = !isCoord;
        if (pwInput) { pwInput.required = isCoord; if (!isCoord) pwInput.value = ''; }
        if (phInput) phInput.required = isCoord;
        if (phLabel) phLabel.textContent = isCoord ? 'Teléfono (obligatorio)' : 'Teléfono (opcional, para notificaciones por WhatsApp)';
        if (userInput) userInput.placeholder = isCoord ? 'Ej. maria.perez' : (isFixed ? 'Ej. apoyo1' : '');
        if (roleHint) roleHint.textContent = isCoord ? HINT_COO : (isClient ? HINT_CLI : (isFixed ? HINT_FIX : HINT_DIG));
        syncFixedPw(isFixed);
    }
    // 17-dic-2026 (Juan David): contraseña de la cuenta fija escrita a mano («La escribo yo») o generada por el sistema, como antes.
    function fixedPwManual() { const m = document.getElementById('uFixedPwManual'); return !m || m.checked; }
    function syncFixedPw(isFixed) {
        const box = document.getElementById('uFixedPwField'), inputs = document.getElementById('uFixedPwInputs'), hint = document.getElementById('uFixedPwHint');
        const manual = isFixed && fixedPwManual();
        if (box) box.hidden = !isFixed;
        if (inputs) inputs.hidden = !manual;
        if (hint) hint.textContent = manual ? FIXED_PW_HINT : 'Se genera una contraseña segura y se muestra UNA sola vez al crear la cuenta. Nunca se le pide cambiarla.';
        ['uFixedPw', 'uFixedPw2'].forEach((id) => { const i = document.getElementById(id); if (i) { i.required = manual; if (!manual) i.value = ''; } });
    }
    const FIXED_PW_HINT = 'Mínimo 10 caracteres, con al menos una letra y un número. Queda así siempre: nunca se le pide cambiarla; solo cambia si tú la cambias con «Cambiar contraseña».';
    function fixedPwProblem(pw, pw2, username) {          // misma regla del servidor (security.fixed_password_problem); el servidor decide de todas formas
        if (!pw) return 'Escribe la contraseña de la cuenta fija';
        if (pw !== pw2) return 'Las contraseñas no coinciden';
        if (pw.length < 10) return 'La contraseña debe tener al menos 10 caracteres';
        if (!/[A-Za-zÀ-ÿ]/.test(pw) || !/[0-9]/.test(pw)) return 'La contraseña debe tener al menos una letra y un número';
        if (username && pw.trim().toLowerCase() === String(username).trim().toLowerCase()) return 'La contraseña no puede ser igual al usuario';
        return null;
    }
    document.querySelectorAll('input[name="fixed_pw_mode"]').forEach((r) => r.addEventListener('change', () => syncFixedPw(!!roleSel && roleSel.value === 'digitador_fijo')));
    function showCredentials(user, pass, coord) {
        if (!credBox) return;
        const title = document.getElementById('clientCredTitle'), lost = document.getElementById('clientCredLost');
        if (title) title.textContent = coord === 'fixed' ? 'Datos de ingreso de la cuenta fija' : (coord ? 'Datos de ingreso del coordinador temporal' : 'Datos de ingreso del cliente');
        if (lost) lost.textContent = coord === true ? 'Si se pierden, elimina esta cuenta y crea otra.' : 'Si se pierden, usa «Restablecer contraseña» para generar una nueva.';
        document.getElementById('clientCredUser').textContent = user;
        document.getElementById('clientCredPass').textContent = pass;
        credBox.hidden = false;
        credBox.scrollIntoView({ block: 'nearest' });
    }
    function hideCredentials() {
        if (!credBox) return;
        credBox.hidden = true;
        document.getElementById('clientCredUser').textContent = '';
        document.getElementById('clientCredPass').textContent = '';
    }
    if (roleSel) roleSel.addEventListener('change', syncRole);
    if (credBox) credBox.addEventListener('click', async (ev) => {
        const b = ev.target.closest('button');
        if (!b) return;
        if (b.id === 'clientCredDone') { hideCredentials(); return; }
        const which = b.getAttribute('data-cred-copy');
        if (!which) return;
        const text = document.getElementById(which === 'user' ? 'clientCredUser' : 'clientCredPass').textContent;
        if (await window.copyText(text)) showToast(which === 'user' ? 'Usuario copiado' : 'Contraseña copiada', 'success');
        else showToast('No se pudo copiar: selecciónalo y cópialo a mano', 'error');
    });
    syncRole();

    if (tempForm) tempForm.addEventListener('submit', (ev) => {
        ev.preventDefault();
        const form = ev.target;
        const btn = form.querySelector('[data-gw-submit]');
        const payload = Object.fromEntries(new FormData(form).entries());
        const isClient = payload.role === 'cliente_temp';
        const isCoord = payload.role === 'coordinador_temp';
        if (isClient) { payload.role = 'digitador'; payload.client = true; delete payload.username; delete payload.password; }
        if (!isCoord && !isClient) delete payload.password;          // el servidor genera el usuario y la contraseña
        const isFixed = payload.role === 'digitador_fijo';
        const fixedManual = isFixed && payload.fixed_pw_mode !== 'generate';
        delete payload.fixed_pw_mode;
        if (isFixed) { payload.role = 'digitador'; payload.fixed = true; }          // 0175: cuenta fija (compartida)
        if (fixedManual) {          // 17-dic-2026: la contraseña la escribe quien crea la cuenta; si no, la genera el servidor y se muestra una vez
            const pw = (document.getElementById('uFixedPw') || {}).value || '', pw2 = (document.getElementById('uFixedPw2') || {}).value || '';
            const problem = fixedPwProblem(pw, pw2, payload.username);
            if (problem) { showToast(problem, 'error'); const i = document.getElementById(pw && pw !== pw2 ? 'uFixedPw2' : 'uFixedPw'); if (i) i.focus(); return null; }
            payload.password = pw; payload.password_confirm = pw2;
        }
        if (isCoord) { payload.role = 'digitador'; payload.temp_coordinator = true; }          // coordinador temporal (16-nov-2026): se crea como un coordinador normal (usuario, contraseña y teléfono los pone quien lo crea)
        return busy(btn, async () => {
            const res = await fetch(`/api/events/${eventId}/staff-users`, {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
            });
            if (res.ok && (isClient || isCoord || isFixed)) {
                const d = await res.json().catch(() => ({}));
                form.reset(); syncRole(); loadTempUsers();
                if (d.credentials) showCredentials(d.credentials.username, d.credentials.password, isFixed ? 'fixed' : false);
                showToast(isFixed ? (d.existing ? (d.already ? 'Esa cuenta fija ya estaba en este evento' : 'La cuenta fija ya existía: quedó asignada también a este evento') + (d.password_ignored ? '. Su contraseña no cambió: usa «Cambiar contraseña»' : '')
                    : (d.password_set === 'manual' ? 'Cuenta fija creada con la contraseña que escribiste y asignada al evento' : 'Cuenta fija creada y asignada al evento'))
                    : (isCoord ? 'Coordinador temporal creado y asignado al evento' : 'Cliente creado y asignado al evento'), 'success');
            }
            else if (res.ok) {
                const d = await res.json().catch(() => ({}));
                form.reset(); loadTempUsers();
                showToast(d.existing ? (d.already ? 'Esa persona ya estaba en este evento' : 'Esa cédula ya tenía cuenta: la asignamos a este evento') : 'Cuenta creada y asignada al evento', 'success');
            }
            else showToast(await errDetail(res, 'Revisa los datos: falta algún campo o no es válido'), 'error');
        }).catch(() => showToast('No se pudo crear la cuenta. Revisa la conexión.', 'error'));
    });

    if (assignForm) {
        assignForm.addEventListener('submit', (ev) => {
            ev.preventDefault();
            const btn = assignForm.querySelector('button[type="submit"]');
            const staffId = cValue.value;
            if (!staffId) { showToast('Elige un usuario de la lista', 'error'); cInput.focus(); return null; }
            return busy(btn, async () => {
                const res = await fetch(`/api/events/${eventId}/staff-users/assign-existing`, {
                    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ staff_id: Number(staffId) }),
                });
                if (res.ok) { cValue.value = ''; cInput.value = ''; loadTempUsers(); showToast('Cuenta asignada al evento', 'success'); }
                else { const err = await res.json().catch(() => ({})); showToast(err.detail || 'No se pudo asignar', 'error'); }
            }).catch(() => showToast('No se pudo asignar. Revisa la conexión.', 'error'));
        });
    }

    async function revokeTempUser(btn, staffId) {
        if (!(await showConfirm('¿Quitar a esta persona de este evento? Perderá el acceso aquí de inmediato; la cuenta sigue existiendo y se puede volver a asignar.', { confirmLabel: 'Quitar del evento' }))) return;
        await busy(btn, async () => {
            const res = await fetch(`/api/events/${eventId}/staff-users/${staffId}`, { method: 'DELETE' });
            loadTempUsers();
            showToast(res.ok ? 'Acceso revocado' : 'No se pudo revocar el acceso', res.ok ? 'success' : 'error');
        });
    }

    async function resetClientPassword(btn, staffId, username) {
        if (!(await showConfirm(`Se generará una contraseña NUEVA para "${window.escapeHtml(username)}" y la anterior dejará de servir. Se muestra una sola vez. ¿Continuar?`, { confirmLabel: 'Generar contraseña' }))) return;
        await busy(btn, async () => {
            const res = await fetch(`/api/staff/${staffId}/password`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ generate: true }) });
            const data = await res.json().catch(() => ({}));
            if (res.ok && data.new_password) { showCredentials(username, data.new_password); showToast('Contraseña nueva generada', 'success'); }
            else showToast(data.detail || 'No se pudo restablecer', 'error');
        });
    }

    /* Cuenta fija (17-dic-2026): «Cambiar contraseña» = escribir una nueva (dos veces) o generar una aleatoria. Nunca queda obligada a cambiarla; la que se escribe no vuelve del servidor. */
    function askFixedPassword(username) {
        return new Promise((resolve) => {
            let d;
            const done = (v) => { d.close(); resolve(v); };
            d = window.openGwDialog({
                title: 'Cambiar contraseña de la cuenta fija',
                bodyHtml: '<div class="gw-stack"><p class="gw-modal__text">Cuenta <strong>' + window.escapeHtml(username) + '</strong>. La nueva contraseña queda así hasta que tú la vuelvas a cambiar; quienes la usan no tienen que cambiarla. Los equipos que la tengan abierta deberán ingresar de nuevo.</p>'
                    + '<div class="gw-field"><label class="gw-label" for="fxPw1">Contraseña nueva</label><input class="gw-input" type="password" id="fxPw1" autocomplete="new-password" data-gw-eye></div>'
                    + '<div class="gw-field"><label class="gw-label" for="fxPw2">Repetir contraseña</label><input class="gw-input" type="password" id="fxPw2" autocomplete="new-password" data-gw-eye></div>'
                    + '<p class="gw-hint">' + FIXED_PW_HINT.split('.')[0] + '.</p>'
                    + '<div id="fxPwErr" class="gw-alert gw-alert--err" role="alert" hidden></div></div>',
                buttons: [
                    { id: 'fxPwCancel', cls: 'gw-btn--secondary', label: 'Cancelar' },
                    { id: 'fxPwGen', cls: 'gw-btn--secondary', label: 'Generar una aleatoria' },
                    { id: 'fxPwOk', cls: 'gw-btn--primary', label: 'Guardar contraseña' },
                ],
                onEscape: () => done(null),
            });
            const p1 = d.dlg.querySelector('#fxPw1'), p2 = d.dlg.querySelector('#fxPw2'), err = d.dlg.querySelector('#fxPwErr');
            const ok = () => {
                const problem = fixedPwProblem(p1.value, p2.value, username);
                if (problem) { err.textContent = problem; err.hidden = false; (p1.value && p1.value !== p2.value ? p2 : p1).focus(); return; }
                done({ new_password: p1.value, confirm: p2.value });
            };
            [p1, p2].forEach((i) => { i.addEventListener('input', () => { err.hidden = true; }); i.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); ok(); } }); });
            d.dlg.querySelector('#fxPwCancel').addEventListener('click', () => done(null));
            d.dlg.querySelector('#fxPwGen').addEventListener('click', () => done({ generate: true }));
            d.dlg.querySelector('#fxPwOk').addEventListener('click', ok);
            if (window.GwPassword && window.GwPassword.init) window.GwPassword.init();          // ojito de mostrar contraseña en los dos campos
            p1.focus();
        });
    }
    async function changeFixedPassword(btn, staffId, username) {
        const body = await askFixedPassword(username);
        if (!body) return;
        await busy(btn, async () => {
            const res = await fetch(`/api/staff/${staffId}/password`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
            const data = await res.json().catch(() => ({}));
            if (res.ok && data.new_password) { showCredentials(username, data.new_password, 'fixed'); showToast('Contraseña nueva generada', 'success'); }
            else showToast(res.ok ? (data.message || 'Contraseña cambiada') : (typeof data.detail === 'string' ? data.detail : 'No se pudo cambiar la contraseña'), res.ok ? 'success' : 'error');
        });
    }

    async function resetTempPassword(btn, staffId, username) {
        if (!(await showConfirm(`La contraseña de "${window.escapeHtml(username)}" volverá a ser su cédula (el mismo usuario). ¿Restablecer?`, { confirmLabel: 'Restablecer' }))) return;
        await busy(btn, async () => {
            const res = await fetch(`/api/staff/${staffId}/password`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ use_username: true }) });
            const data = await res.json().catch(() => ({}));
            showToast(res.ok ? (data.message || 'Contraseña restablecida') : (data.detail || 'No se pudo restablecer'), res.ok ? 'success' : 'error');
        });
    }

    async function resendCredentials(btn, staffId) {
        await busy(btn, async () => {
            const res = await fetch(`/api/events/${eventId}/staff-users/${staffId}/resend-credentials`, { method: 'POST' });
            const d = await res.json().catch(() => ({}));
            showToast(res.ok ? (d.message || 'Correo en camino') : (typeof d.detail === 'string' ? d.detail : 'No se pudo reenviar el correo'), res.ok ? 'success' : 'error');
        });
    }

    async function setStaffMail(btn, staffId) {
        const email = await showPrompt('Correo de la persona (recibirá cómo ingresar, sin contraseñas)', { title: 'Agregar correo', confirmLabel: 'Guardar' });
        if (email == null || !String(email).trim()) return;
        await busy(btn, async () => {
            const res = await fetch(`/api/events/${eventId}/staff-users/${staffId}/email`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email: String(email).trim() }) });
            const d = await res.json().catch(() => ({}));
            if (res.ok) { loadTempUsers(); showToast('Correo guardado', 'success'); }
            else showToast(typeof d.detail === 'string' ? d.detail : 'No se pudo guardar el correo', 'error');
        });
    }

    const mailToggle = document.getElementById('staffMailToggle');
    if (mailToggle) {
        // Queda pendiente hasta «Guardar cambios» (barra única); el aviso lo da el guardado general.
        GWParams.register({ key: 'staffmail', label: 'Aviso por correo a los digitadores', order: 10, save: async () => {
            const res = await fetch(`/api/events/${eventId}/staff-mail`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled: mailToggle.checked }) });
            if (!res.ok) { const d = await res.json().catch(() => ({})); throw new Error(typeof d.detail === 'string' ? d.detail : 'No se pudo guardar el aviso por correo'); }
        } });
    }

    async function decideLogin(btn, staffId, username, allow) {
        await busy(btn, async () => {
            const res = await fetch(`/api/events/${eventId}/staff-users/${staffId}/login-request`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ allow, req: (loginState[staffId] || {}).req }) });
            const d = await res.json().catch(() => ({}));
            if (res.ok) showToast(allow ? `Ingreso de ${username} autorizado` : `Ingreso de ${username} no autorizado`, 'success');
            else showToast(typeof d.detail === 'string' ? d.detail : 'No se pudo responder la solicitud', 'error');
            await loadLoginState();
        });
    }

    async function unlockAccount(btn, staffId, username) {
        if (!(await showConfirm(`¿Desbloquear la cuenta de "${window.escapeHtml(username)}"? Podrá volver a intentar ingresar (y tú tendrás que permitir el ingreso).`, { confirmLabel: 'Desbloquear' }))) return;
        await busy(btn, async () => {
            const res = await fetch(`/api/events/${eventId}/staff-users/${staffId}/unlock`, { method: 'POST' });
            const d = await res.json().catch(() => ({}));
            showToast(res.ok ? (d.message || 'Cuenta desbloqueada') : (typeof d.detail === 'string' ? d.detail : 'No se pudo desbloquear'), res.ok ? 'success' : 'error');
            await loadLoginState();
        });
    }

    async function deleteTempUser(btn, staffId, username, role) {     // digitador: se ELIMINA la cuenta (8-nov-2026); otros roles: se ARCHIVA (administrador o superior; se restaura desde Staff → «Ver archivados»)
        const name = window.escapeHtml(username);
        if (role === 'digitador') {
            if (!(await showConfirm(`¿Eliminar la cuenta de "${name}"? Se borra de verdad y no se puede deshacer. Si firmó el compromiso, su evidencia se conserva en el evento. Si además está en otro evento, solo se quita de este.`, { confirmLabel: 'Eliminar cuenta' }))) return;
            await busy(btn, async () => {
                const res = await fetch(`/api/events/${eventId}/staff-users/${staffId}/delete-account`, { method: 'POST' });
                if (res.ok) {
                    const d = await res.json().catch(() => ({}));
                    loadTempUsers();
                    showToast(d.deleted ? 'Cuenta eliminada' : d.kept_archived ? 'La cuenta tiene registros que no se pueden soltar: quedó archivada y sin acceso' : 'La cuenta sigue en otro evento: solo se quitó de este', d.deleted ? 'success' : 'info');
                } else { const err = await res.json().catch(() => ({})); showToast(typeof err.detail === 'string' ? err.detail : 'No se pudo eliminar', 'error'); }
            });
            return;
        }
        if (!(await showConfirm(`¿Archivar la cuenta de "${name}"? Pierde el acceso a este y a todos los eventos y no podrá iniciar sesión. <strong>No se borra nada</strong>: un administrador puede restaurarla.`, { confirmLabel: 'Archivar cuenta' }))) return;
        await busy(btn, async () => {
            const res = await fetch(`/api/staff/${staffId}/archive`, { method: 'POST' });
            if (res.ok) { loadTempUsers(); showToast('Cuenta archivada', 'success'); }
            else { const err = await res.json().catch(() => ({})); showToast(typeof err.detail === 'string' ? err.detail : 'No se pudo archivar', 'error'); }
        });
    }

    // Eliminar de una vez todos los usuarios temporales (digitadores) de este evento (8-nov-2026: se borran de verdad, salvo los que tienen compromiso firmado); pide confirmar con el número exacto.
    if (purgeBtn) {
        purgeBtn.addEventListener('click', () => {
            const n = allUsers.filter((u) => u.role === 'digitador').length;
            return busy(purgeBtn, async () => {
                const ok = await GWConfirm.typed(GWConfirm.fill(GWConfirm.TEXT.purgeTemp, { n }), 'ELIMINAR', { title: 'Eliminar los usuarios temporales', confirmLabel: `Eliminar ${n} cuenta(s)` });      // confirmación FUERTE (22-nov-2026): escribir ELIMINAR
                if (!ok) return;
                const res = await fetch(`/api/events/${eventId}/staff-users/purge-temporary`, { method: 'POST' });
                const d = await res.json().catch(() => ({}));
                if (res.ok) {
                    pageIdx = 0;
                    loadTempUsers();
                    showToast(`${d.deleted} cuenta(s) eliminada(s)` + (d.kept_archived ? ` · ${d.kept_archived} quedaron archivadas (tienen otros registros que no se pueden soltar)` : '') + (d.only_unassigned ? ` · ${d.only_unassigned} solo se quitaron de este evento (están en otros)` : ''), 'success');
                } else showToast(d.detail || 'No se pudieron eliminar las cuentas', 'error');
            }).catch(() => showToast('No se pudo completar la acción. Revisa la conexión.', 'error'));
        });
    }

    // Asignar por Excel (Identificación, Nombres, Apellidos): crea las que no existen (usuario y contraseña = cédula) y asigna todas a este evento.
    const importForm = document.getElementById('importStaffForm');
    if (importForm) {
        importForm.addEventListener('submit', (ev) => {
            ev.preventDefault();
            const fileInput = document.getElementById('importStaffFile');
            const out = document.getElementById('importStaffResult');
            const btn = importForm.querySelector('button[type="submit"]');
            if (!fileInput.files.length) { showToast('Elige el archivo de Excel', 'error'); return null; }
            const fd = new FormData();
            fd.append('file', fileInput.files[0]);
            return busy(btn, async () => {
                const res = await fetch(`/api/events/${eventId}/staff-users/import`, { method: 'POST', body: fd });
                const d = await res.json().catch(() => ({}));
                if (!res.ok) { out.textContent = typeof d.detail === 'string' ? d.detail : 'No se pudo cargar el archivo'; out.classList.add('gw-msg--err'); showToast(out.textContent, 'error'); return; }
                out.classList.remove('gw-msg--err');
                const lines = [`Creadas y asignadas: ${d.created} · Ya existían y se asignaron: ${d.assigned_existing} · Ya estaban en este evento: ${d.already}` + (d.problems_total ? ` · Con problema: ${d.problems_total}` : '')];
                (d.problems || []).slice(0, 5).forEach((p) => lines.push(`Fila ${p.row}: ${p.detail}`));
                if (d.problems_total > 5) lines.push(`… y ${d.problems_total - 5} más.`);
                out.textContent = lines.join('\n');
                out.classList.add('gw-msg--lines');
                fileInput.value = '';
                pageIdx = 0;
                loadTempUsers();
                showToast(`${d.created + d.assigned_existing} cuenta(s) asignadas a este evento`, d.problems_total ? 'info' : 'success');
            }).catch(() => showToast('No se pudo cargar el archivo. Revisa la conexión.', 'error'));
        });
    }

    // Acción principal de la pantalla: «Crear usuario» lleva al formulario (abierto) y deja el cursor en el primer campo.
    document.addEventListener('click', (ev) => {
        const go = ev.target.closest('[data-open-group]');
        if (!go) return;
        const grp = document.getElementById(go.getAttribute('data-open-group'));
        if (!grp) return;
        grp.open = true;
        grp.scrollIntoView({ behavior: 'smooth', block: 'start' });
        const first = grp.querySelector('input:not([type="hidden"])');
        if (first) first.focus({ preventScroll: true });
    });

    // Menú «Más acciones» (Eliminar cuenta): se abre aquí y se cierra con clic afuera, Escape o al elegir.
    function closeMenus(except) {
        listEl.querySelectorAll('.gw-usr__more').forEach((m) => {
            if (m === except) return;
            m.querySelector('.gw-menu__panel').hidden = true;
            m.querySelector('[data-menu]').setAttribute('aria-expanded', 'false');
        });
    }
    document.addEventListener('click', (ev) => { if (!ev.target.closest('.gw-usr__more')) closeMenus(null); });
    document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') closeMenus(null); });

    listEl.addEventListener('click', (ev) => {
        const tog = ev.target.closest('[data-menu]');
        if (tog && listEl.contains(tog)) {
            const wrap = tog.closest('.gw-usr__more'), panel = wrap.querySelector('.gw-menu__panel'), open = panel.hidden;
            closeMenus(wrap);
            panel.hidden = !open;
            tog.setAttribute('aria-expanded', open ? 'true' : 'false');
            if (open && panel.firstElementChild) panel.firstElementChild.focus();
            return;
        }
        const btn = ev.target.closest('button[data-act]');
        if (btn && btn.closest('.gw-usr__more')) closeMenus(null);
        if (!btn || !listEl.contains(btn)) return;
        const act = btn.getAttribute('data-act'), id = btn.getAttribute('data-id'), user = btn.getAttribute('data-username') || '';
        const run = act === 'reload' ? loadTempUsers()
            : act === 'revoke' ? revokeTempUser(btn, id)
            : act === 'reset' ? (btn.dataset.fixed === '1' ? changeFixedPassword(btn, id, user) : (btn.dataset.client === '1' ? resetClientPassword(btn, id, user) : resetTempPassword(btn, id, user)))
            : act === 'resend' ? resendCredentials(btn, id)
            : act === 'setmail' ? setStaffMail(btn, id)
            : act === 'delete' ? deleteTempUser(btn, id, user, btn.dataset.role)
            : act === 'allow' ? decideLogin(btn, id, user, true)
            : act === 'deny' ? decideLogin(btn, id, user, false)
            : act === 'unlock' ? unlockAccount(btn, id, user) : null;
        if (run && run.catch) run.catch(() => showToast('No se pudo completar la acción. Revisa la conexión.', 'error'));
    });

    loadTempUsers();
    loadAssignableOptions();
})();
