/* Parámetros del Evento (Sprint 2.2, 2026-09-16) — un único renderer de control de formulario
   compartido entre el alta manual (kiosk_registro.html) y la edición desde el Directorio
   (directory.js: buildEditModal), para que ambos generen exactamente el mismo tipo de campo
   (texto corto/largo, lista desplegable con sus opciones, booleano) según lo que se configuró en
   /kiosk/{event_id}/parametros — antes cada uno tenía sus propios <input> fijos hardcodeados. */
(function () {
  function esc(v) {
    return String(v == null ? '' : v).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;');
  }

  /* Devuelve solo el HTML del control (name=config.key ya puesto) — quien llame decide cómo
     envolverlo (label, layout), cada template ya tiene su propio estilo para eso. */
  function renderControl(config, value) {
    const key = config.key;
    const requiredAttr = config.required ? 'required' : '';
    const val = value == null ? '' : value;

    if (config.field_type === 'text_long') {
      return `<textarea name="${key}" rows="3" ${requiredAttr} style="width:100%; box-sizing:border-box; border:1px solid #ccc; border-radius:8px; padding:8px 10px; font-size:0.95rem; font-family:inherit;">${esc(val)}</textarea>`;
    }
    if (config.field_type === 'select') {
      const options = config.options || [];
      const opts = options.map(o => `<option value="${esc(o)}" ${String(o) === String(val) ? 'selected' : ''}>${esc(o)}</option>`).join('');
      return `<select name="${key}" ${requiredAttr} style="width:100%; box-sizing:border-box; border:1px solid #ccc; border-radius:8px; padding:8px 10px; font-size:0.95rem;">
        <option value="">Selecciona…</option>${opts}
      </select>`;
    }
    if (config.field_type === 'categories') {
      // Categoría de la persona en este evento. Por defecto UNA sola (19-nov-2026; botones de opción); con «Una persona puede tener más de una categoría» (config.multi, 15-dic-2026) son casillas.
      // «Sin categoría» ya NO es una opción: no es una categoría. Si no es obligatoria, «Quitar la elección» deja a la persona sin categoría.
      const multi = !!config.multi;
      const picked = Array.isArray(value) ? value.map(String) : (value ? [String(value)] : []);
      const selected = multi ? picked : picked.slice(0, 1);          // con una sola categoría y datos viejos con varias, se muestra la primera
      const opt = (o) => `<label class="gw-check"><input type="${multi ? 'checkbox' : 'radio'}" name="categories" value="${esc(o)}" ${selected.includes(String(o)) ? 'checked' : ''} ${!multi && requiredAttr ? 'required' : ''}> <span>${esc(o)}</span></label>`;
      const clear = !multi && !config.required && (config.options || []).length ? '<button type="button" class="gw-btn gw-btn--ghost gw-btn--sm" data-cat-clear>Quitar la elección</button>' : '';
      return `<div class="gw-catgroup" role="${multi ? 'group' : 'radiogroup'}" aria-label="Categoría">${(config.options || []).map(opt).join('')}${clear}</div>`;
    }
    if (config.field_type === 'digital_contact') {
      // Escarapela digital (ítem 17): solo correo (2026-09-21, se descartó WhatsApp por costo) — el
      // servidor lo valida y, al guardar, envía el enlace.
      // Casilla «Enviar ahora» (2026-09-23): marcada por defecto; guardar NO reenvía solo — se envía únicamente si
      // sigue marcada. Si ya se había enviado, se avisa cuándo, para que quien digita decida si la desmarca.
      const sentAt = config.__sentAt ? new Date(config.__sentAt + 'Z').toLocaleString() : '';
      return `<input type="email" name="${key}" value="${esc(val)}" ${requiredAttr} autocomplete="off" placeholder="nombre@empresa.com" style="width:100%; box-sizing:border-box; border:1px solid #ccc; border-radius:8px; padding:8px 10px; font-size:0.95rem;">
        <label style="display:flex; gap:8px; align-items:center; font-weight:400; text-transform:none; margin:8px 0 0; cursor:pointer;">
          <input type="checkbox" name="send_digital_now" value="true" checked style="width:16px; height:16px;"> Enviar ahora la escarapela digital a este correo
        </label>
        ${sentAt ? `<div style="font-size:0.75rem; color:#b26a00; margin-top:4px;">Ya se envió el ${esc(sentAt)}. Si no quieres reenviarla, desmarca la casilla.</div>` : ''}`;
    }
    if (config.field_type === 'email') {
      // Correo verificado (2026-09-23): al salir del campo se comprueba que el correo sea real (ver
      // watchEmailDeliverable); el servidor lo vuelve a comprobar al guardar.
      return `<input type="email" name="${key}" value="${esc(val)}" ${requiredAttr} data-email-verify="1" autocomplete="off" placeholder="nombre@empresa.com" style="width:100%; box-sizing:border-box; border:1px solid #ccc; border-radius:8px; padding:8px 10px; font-size:0.95rem;">`;
    }
    if (config.field_type === 'certificate') {
      // Certificado Sí/No (ítem 5): default No; con Sí la persona sale en el ZIP de certificados.
      const checked = String(val).trim().toLowerCase() === 'true' ? 'checked' : '';
      return `<label style="display:flex; gap:8px; align-items:center; font-weight:400; text-transform:none; margin:0;"><input type="checkbox" name="certificate" value="true" ${checked} ${requiredAttr} style="width:18px; height:18px;"> Sí, entregar certificado</label>`;
    }
    if (config.field_type === 'consent') {
      // Casilla de tratamiento de datos (ítem 16): la política se lee justo debajo del check.
      const checked = String(val).trim().toLowerCase() === 'true' ? 'checked' : '';
      return `<label style="display:flex; gap:8px; align-items:flex-start; font-weight:400; text-transform:none; cursor:pointer;">
        <input type="checkbox" name="${key}" value="true" ${checked} ${requiredAttr} style="width:18px; height:18px; flex:0 0 auto; margin-top:2px;">
        <span style="font-size:0.82rem; color:#555; line-height:1.35; white-space:pre-line;">${esc(config.help_text)}</span>
      </label>`;
    }
    if (config.field_type === 'signature') {
      // Captura de firma (ítem 10): política pequeña junto al lienzo. El input oculto lleva un
      // marcador ("1") cuando hay firma, para que "obligatorio" funcione con la validación
      // normal; la imagen en sí se sube aparte (FieldRender.saveSignatures) tras guardar.
      return `<div class="sig-wrap" data-sig-key="${key}" data-user-id="${esc(config.__userId || '')}" style="display:flex; gap:12px; flex-wrap:wrap; align-items:flex-start;">
        <div style="flex:1 1 160px; font-size:0.72rem; color:#666; line-height:1.35; white-space:pre-line;">${esc(config.help_text)}</div>
        <div style="flex:1 1 260px;">
          <canvas class="sig-canvas" width="480" height="180" style="width:100%; max-width:360px; aspect-ratio:8/3; border:1px dashed #999; border-radius:8px; background:#fff; touch-action:none; cursor:crosshair;"></canvas>
          <input type="hidden" name="${key}" value="${val ? '1' : ''}" ${requiredAttr}>
          <div><button type="button" class="sig-clear" style="border:1px solid #ccc; background:white; border-radius:14px; padding:3px 12px; font-size:0.75rem; cursor:pointer;">Borrar firma</button></div>
        </div>
      </div>`;
    }
    if (config.field_type === 'boolean') {
      // Tres estados (2026-09-23): Sí ("true"), No ("false") o sin elegir ("") — antes era una casilla
      // y "no marcar" no distinguía entre "dijo que no" y "no respondió".
      const v = String(val).trim().toLowerCase();
      const sel = (x) => (v === x ? 'selected' : '');
      return `<select name="${key}" ${requiredAttr} style="width:100%; box-sizing:border-box; border:1px solid #ccc; border-radius:8px; padding:8px 10px; font-size:0.95rem;">
        <option value="" ${v !== 'true' && v !== 'false' ? 'selected' : ''}>— Sin elegir —</option>
        <option value="true" ${sel('true')}>Sí</option>
        <option value="false" ${sel('false')}>No</option>
      </select>`;
    }
    if (config.field_type === 'number') {
      // Número (21-nov-2026): solo cifras (con signo y decimales opcionales). Lo que no es número se quita al escribir (ver el listener de abajo); el servidor lo vuelve a comprobar al guardar.
      return `<input type="text" inputmode="decimal" pattern="-?[0-9]+([.,][0-9]+)?" title="Solo números" data-gw-number="1" name="${key}" value="${esc(val)}" ${requiredAttr} autocomplete="off" style="width:100%; box-sizing:border-box; border:1px solid #ccc; border-radius:8px; padding:8px 10px; font-size:0.95rem;">`;
    }
    if (config.field_type === 'text_only') {
      // Solo texto (12-dic-2026): las cifras se quitan al escribir o pegar (listener de abajo); el servidor lo vuelve a comprobar al guardar.
      return `<input type="text" pattern="[^0-9]*" title="Solo texto: sin números" data-gw-textonly="1" name="${key}" value="${esc(val)}" ${requiredAttr} autocomplete="off" style="width:100%; box-sizing:border-box; border:1px solid #ccc; border-radius:8px; padding:8px 10px; font-size:0.95rem;">`;
    }
    // text_short (default)
    return `<input type="text" name="${key}" value="${esc(val)}" ${requiredAttr} style="width:100%; box-sizing:border-box; border:1px solid #ccc; border-radius:8px; padding:8px 10px; font-size:0.95rem;">`;
  }

  /* Activa los lienzos de firma dentro de `root` (dibujo con mouse, dedo o lápiz vía Pointer
     Events). `opts.existingUrl(key)` (opcional) devuelve la URL de una firma ya guardada para
     mostrarla de entrada. */
  function initSignatures(root, opts) {
    root.querySelectorAll('.sig-wrap').forEach((wrap) => {
      if (wrap.dataset.ready) return;
      wrap.dataset.ready = '1';
      const canvas = wrap.querySelector('.sig-canvas');
      const hidden = wrap.querySelector('input[type="hidden"]');
      const ctx = canvas.getContext('2d');
      ctx.lineWidth = 3; ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.strokeStyle = '#111';
      let drawing = false;
      wrap._dirty = false;
      const pos = (e) => {
        const r = canvas.getBoundingClientRect();
        return [(e.clientX - r.left) * canvas.width / r.width, (e.clientY - r.top) * canvas.height / r.height];
      };
      canvas.addEventListener('pointerdown', (e) => {
        drawing = true; canvas.setPointerCapture(e.pointerId);
        const [x, y] = pos(e); ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + 0.1, y + 0.1); ctx.stroke();
        e.preventDefault();
      });
      canvas.addEventListener('pointermove', (e) => {
        if (!drawing) return;
        const [x, y] = pos(e); ctx.lineTo(x, y); ctx.stroke();
      });
      const end = () => { if (drawing) { drawing = false; wrap._dirty = true; hidden.value = '1'; } };
      canvas.addEventListener('pointerup', end);
      canvas.addEventListener('pointercancel', end);
      wrap.querySelector('.sig-clear').addEventListener('click', () => {
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        wrap._dirty = true; hidden.value = '';
      });
      const url = opts && opts.existingUrl ? opts.existingUrl(wrap.dataset.sigKey) : null;
      if (url) {
        const img = new Image();
        img.onload = () => { ctx.drawImage(img, 0, 0, canvas.width, canvas.height); hidden.value = '1'; };
        img.src = url;
      }
    });
  }

  /* Sube (o borra, si quedó vacía) las firmas modificadas dentro de `root` para `userId` — se
     llama DESPUÉS de guardar a la persona, porque la firma cuelga de (evento, persona). */
  async function saveSignatures(root, userId) {
    const base = `/api/events/${window.EVENT_ID}/users/${encodeURIComponent(userId)}/signature/`;
    for (const wrap of root.querySelectorAll('.sig-wrap')) {
      if (!wrap._dirty) continue;
      const key = wrap.dataset.sigKey;
      const empty = !wrap.querySelector('input[type="hidden"]').value;
      const send = window.gwFetch || ((u, o) => fetch(u, o));          // sin red la firma se guarda cifrada en el dispositivo y se envía al volver la conexión (outbox.js)
      const res = empty
        ? await send(base + key, { method: 'DELETE' }, 'Borrar firma')
        : await send(base + key, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ image: wrap.querySelector('canvas').toDataURL('image/png') }) }, 'Firma');
      if (!res.ok) throw new Error('No se pudo guardar la firma');
      wrap._dirty = false;
    }
  }

  /* Aviso de correo ya registrado (ítem 20): al salir del campo correo (o dejar de escribir), consulta
     el backend y muestra un aviso naranja bajo el campo. Solo informa, no bloquea el guardado.
     `getExcludeId()` = cédula de la persona que se edita (su propio correo no cuenta). */
  function watchEmail(root, getExcludeId) {
    const input = root.querySelector('input[name="email"]');
    if (!input) return;
    const note = document.createElement('div');
    note.style.cssText = 'font-size:0.75rem; color:#b26a00; margin-top:4px; display:none;';
    input.insertAdjacentElement('afterend', note);
    let timer = null, seq = 0;
    async function check() {
      const value = input.value.trim();
      const mine = ++seq;
      if (!value.includes('@')) { note.style.display = 'none'; return; }
      try {
        const qs = new URLSearchParams({ event_id: window.EVENT_ID, email: value, exclude_id: getExcludeId ? (getExcludeId() || '') : '' });
        const data = await (await fetch('/api/email-check?' + qs)).json();
        if (mine !== seq) return;
        if (data.exists) {
          note.textContent = '⚠️ Este correo ya está registrado a nombre de ' + data.matches.map(m => `${m.name || 'sin nombre'} (${m.id})`).join(', ') + '.';
          note.style.display = 'block';
        } else note.style.display = 'none';
      } catch (e) { /* solo es un aviso: si falla la consulta, no molesta */ }
    }
    input.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(check, 500); });
    input.addEventListener('blur', () => { clearTimeout(timer); check(); });
  }

  /* Campos de tipo "correo" (data-email-verify): al salir del campo pregunta al servidor si el correo es
     real (formato + dominio que recibe correo). Si no lo es, muestra el motivo en rojo y bloquea el envío
     del formulario (setCustomValidity); si la consulta falla, no molesta (el servidor decide al guardar). */
  function watchEmailDeliverable(root) {
    root.querySelectorAll('input[data-email-verify]').forEach((input) => {
      if (input.dataset.emailWatch) return;
      input.dataset.emailWatch = '1';
      const note = document.createElement('div');
      note.style.cssText = 'font-size:0.75rem; color:#c0392b; margin-top:4px; display:none;';
      input.insertAdjacentElement('afterend', note);
      let seq = 0;
      async function check() {
        const value = input.value.trim();
        const mine = ++seq;
        input.setCustomValidity('');
        note.style.display = 'none';
        if (!value) return;
        try {
          const data = await (await fetch('/api/email-validate?' + new URLSearchParams({ email: value }))).json();
          if (mine !== seq || data.valid !== false) return;
          note.textContent = '❌ Este correo no es válido: ' + data.reason + '.';
          note.style.display = 'block';
          input.setCustomValidity('Correo no válido: ' + data.reason);
        } catch (e) { /* si la consulta falla, el servidor valida al guardar */ }
      }
      input.addEventListener('blur', check);
      input.addEventListener('input', () => { input.setCustomValidity(''); note.style.display = 'none'; });
    });
  }

  /* «Quitar la elección» de la categoría (15-dic-2026): desmarca los botones de opción de ese grupo. */
  document.addEventListener('click', (e) => {
    const btn = e.target && e.target.closest ? e.target.closest('[data-cat-clear]') : null;
    if (!btn) return;
    const group = btn.parentElement;
    if (group) group.querySelectorAll('input[name="categories"]').forEach((i) => { i.checked = false; });
  });
  /* Campos de tipo «Número» (data-gw-number): al escribir o pegar solo quedan cifras, un signo «-» al inicio y un separador decimal (punto o coma). */
  document.addEventListener('input', (e) => {
    const el = e.target;
    if (!el || !el.matches || !el.matches('input[data-gw-number]')) return;
    const clean = cleanNumber(el.value);
    if (clean !== el.value) el.value = clean;
  });
  /* Campos de tipo «Solo texto» (data-gw-textonly): al escribir o pegar se quitan las cifras. */
  document.addEventListener('input', (e) => {
    const el = e.target;
    if (!el || !el.matches || !el.matches('input[data-gw-textonly]')) return;
    if (/[0-9]/.test(el.value)) el.value = el.value.replace(/[0-9]/g, '');
  });
  function cleanNumber(raw) {
    let s = String(raw || '').replace(/[^0-9.,-]/g, '');
    const neg = s.startsWith('-');
    s = s.replace(/-/g, '');
    const m = s.match(/^([0-9]*)([.,]?)([0-9.,]*)$/);
    if (m) s = m[1] + m[2] + m[3].replace(/[.,]/g, '');
    return (neg ? '-' : '') + s;
  }

  window.FieldRender = { renderControl, initSignatures, saveSignatures, watchEmail, watchEmailDeliverable };
})();
