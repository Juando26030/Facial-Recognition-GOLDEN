/* CRM (etapa C2): utilidades compartidas por el tablero, la ficha de oportunidad, los leads y los embudos (window.CRMX).
   Todo lo que escribió una persona se pinta con textContent / .value, nunca con HTML armado a mano. Sin onclick en línea. Sin temporizadores ni sondeos: nada se refresca solo. */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const busy = (btn, work) => (window.GW && GW.busy ? GW.busy(btn, work) : Promise.resolve(work()));

  function el(tag, cls, text) { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; }
  function icon(name, cls) {
    const ns = "http://www.w3.org/2000/svg", s = document.createElementNS(ns, "svg"), u = document.createElementNS(ns, "use");
    s.setAttribute("class", "gw-icon " + (cls || "")); s.setAttribute("aria-hidden", "true"); u.setAttribute("href", "/static/img/icons.svg#i-" + name); s.appendChild(u); return s;
  }
  async function api(method, url, body) {
    const r = await fetch(url, { method, headers: { Accept: "application/json", "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) { const err = new Error(typeof data.detail === "string" ? data.detail : "No se pudo completar la acción."); err.status = r.status; throw err; }
    return data;
  }
  const qs = (obj) => { const p = new URLSearchParams(); Object.keys(obj).forEach((k) => { const v = obj[k]; if (v !== "" && v != null && v !== false) p.set(k, v === true ? "true" : v); }); const s = p.toString(); return s ? "?" + s : ""; };
  const plural = (n, one, many) => n + " " + (n === 1 ? one : many);

  function utc(iso) { return new Date(iso + (/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? "" : "Z")); }
  function fmtDateTime(iso) { return iso ? utc(iso).toLocaleString("es-CO", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : ""; }
  function fmtDay(iso) { if (!iso) return ""; const d = /^\d{4}-\d\d-\d\d$/.test(iso) ? new Date(iso + "T12:00:00") : utc(iso); return d.toLocaleDateString("es-CO", { day: "2-digit", month: "short", year: "numeric" }); }
  function fmtMoney(amount, currency) {
    const n = Number(amount);
    if (!isFinite(n)) return "—";
    return (currency || "COP") + " " + n.toLocaleString("es-CO", { maximumFractionDigits: 0 });
  }
  /* <input type="datetime-local"> trabaja en hora local; el servidor guarda UTC: se manda ISO con «Z». */
  function localToIso(value) { if (!value) return null; const d = new Date(value); return isNaN(d.getTime()) ? null : d.toISOString(); }

  function stateBlock(kind, title, text, retry, iconName) {
    const box = el("div", "gw-state" + (kind === "error" ? " gw-state--error" : "")), ic = el("div", "gw-state__icon");
    ic.appendChild(icon(kind === "error" ? "error" : (iconName || "inbox"))); box.appendChild(ic);
    box.appendChild(el("p", "gw-state__title", title)); if (text) box.appendChild(el("p", "gw-state__text", text));
    if (retry) { const b = el("button", "gw-btn gw-btn--primary", "Reintentar"); b.type = "button"; b.addEventListener("click", retry); box.appendChild(b); }
    return box;
  }
  function dialog(cfg) { const d = window.openGwDialog(cfg); d.dlg.classList.add("crm-dialog"); return d; }

  function field(id, label, control) {
    const w = el("div", "gw-field"), l = el("label", "gw-label", label); l.htmlFor = id; control.id = id; w.appendChild(l); w.appendChild(control); return w;
  }
  function input(type, max) { const i = el("input", "gw-input"); i.type = type; if (max) i.maxLength = max; i.autocomplete = "off"; return i; }
  function select(options, first) {
    const s = el("select", "gw-select"); if (first != null) s.appendChild(new Option(first, ""));
    options.forEach((o) => s.appendChild(new Option(o.label, o.value))); return s;
  }
  function errorBox() {
    const a = el("div", "gw-alert gw-alert--err"); a.setAttribute("role", "alert"); a.hidden = true; a.appendChild(el("div", "gw-alert__body"));
    a.show = (t) => { a.hidden = false; a.firstChild.textContent = t; }; a.clear = () => { a.hidden = true; }; return a;
  }

  /* Menú «Más» / «Mover a…» con el patrón .gw-menu de la plataforma: se abre con clic o teclado y se cierra al elegir o al hacer clic afuera. */
  function menu(label, items, ariaLabel) {
    const wrap = el("div", "gw-menu"), toggle = el("button", "gw-btn gw-btn--secondary gw-btn--sm", label);
    toggle.type = "button"; toggle.dataset.menuToggle = ""; toggle.setAttribute("aria-haspopup", "true"); toggle.setAttribute("aria-expanded", "false"); if (ariaLabel) toggle.setAttribute("aria-label", ariaLabel);
    wrap.appendChild(toggle);
    const panel = el("div", "gw-menu__panel"); panel.hidden = true; panel.setAttribute("role", "group");
    items.forEach((it) => { const b = el("button", "gw-menu__item", it.label); b.type = "button"; Object.keys(it.data || {}).forEach((k) => { b.dataset[k] = it.data[k]; }); panel.appendChild(b); });
    wrap.appendChild(panel); return wrap;
  }
  function closeMenus(scope) {
    (scope || document).querySelectorAll(".gw-menu").forEach((m) => { const p = m.querySelector(".gw-menu__panel"); if (p) p.hidden = true; const t = m.querySelector("[data-menu-toggle]"); if (t) t.setAttribute("aria-expanded", "false"); });
  }
  /* Un solo oyente por pantalla: devuelve true si el clic fue en un botón de menú (ya lo atendió). */
  function menuClick(e) {
    const t = e.target.closest("[data-menu-toggle]");
    if (t) { const wrap = t.closest(".gw-menu"), panel = wrap.querySelector(".gw-menu__panel"), open = panel.hidden; closeMenus(); panel.hidden = !open; t.setAttribute("aria-expanded", open ? "true" : "false"); return true; }
    return false;
  }
  document.addEventListener("click", (e) => { if (!e.target.closest || !e.target.closest(".gw-menu")) closeMenus(); });

  let metaCache = null, ownersCache = null;
  async function meta() { if (!metaCache) metaCache = await api("GET", "/api/crm/pipeline/meta"); return metaCache; }
  async function owners() { if (!ownersCache) ownersCache = (await api("GET", "/api/crm/meta")).owners; return ownersCache; }

  /* ---------------------------------------------------------------- actividades (se usan en la ficha de oportunidad y en los leads) */
  const toInputLocal = (iso) => { if (!iso) return ""; const d = utc(iso), p = (n) => String(n).padStart(2, "0"); return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate()) + "T" + p(d.getHours()) + ":" + p(d.getMinutes()); };

  /* 12-dic-2026: prioridad (rojo / amarillo / verde), contacto opcional, editar todo (tipo, asunto, fecha, contacto, oportunidad, prioridad), marcar hecha con observación y detalle completo. */
  const PRIORITY_BADGE = { urgent: "gw-badge--err", high: "gw-badge--warn", normal: "gw-badge--ok" };
  function priorityBadge(a) { const p = a.priority || "normal"; return el("span", "gw-badge crm-prio crm-prio--" + p + " " + (PRIORITY_BADGE[p] || ""), a.priority_label || (p === "urgent" ? "Urgente" : p === "high" ? "Prioridad" : "Normal")); }
  async function accountChoices(accountId) {
    if (!accountId) return { contacts: [], opps: [] };
    const [contacts, opps] = await Promise.all([
      api("GET", "/api/crm/accounts/" + accountId + "/contacts").catch(() => []),
      api("GET", "/api/crm/opportunities" + qs({ account_id: accountId, size: 100 })).then((d) => d.items || []).catch(() => []),
    ]);
    return { contacts, opps };
  }
  function fillSelect(sel, items, first, valueOf, labelOf, keep, keepLabel) {
    sel.replaceChildren(new Option(first, "")); items.forEach((it) => sel.appendChild(new Option(labelOf(it), valueOf(it))));
    if (keep != null && keep !== "") {
      sel.value = String(keep);
      if (sel.value !== String(keep)) { sel.appendChild(new Option(keepLabel || "El que ya tenía", String(keep))); sel.value = String(keep); }          // archivado o fuera de la lista: no se pierde la liga
    }
  }

  /* link: {account_id} | {opportunity_id, _account} | {lead_id} | {pick: true, due?}. `existing` = la tarea a editar. */
  async function activityForm(link, existing, onDone) {
    const m = await meta();
    const body = el("form", "gw-stack"); body.noValidate = true;
    const err = errorBox(); body.appendChild(err);
    const kind = select(m.activity_kinds.filter((k) => k.key !== "note").map((k) => ({ value: k.key, label: k.label })));          // 12-dic-2026: una nota nace hecha; no va en «Nueva tarea»
    const prio = select((m.priorities || [{ key: "urgent", label: "Urgente" }, { key: "high", label: "Prioridad" }, { key: "normal", label: "Normal" }]).map((p) => ({ value: p.key, label: p.label })));
    prio.value = "normal";
    const subject = input("text", 200), when = input("datetime-local"), remind = input("datetime-local"), desc = el("textarea", "gw-textarea"); desc.rows = 3; desc.maxLength = 20000;
    const contactSel = select([], "Ninguno en particular"), oppSel = select([], "Ninguna en particular");
    const pick = !!(link && link.pick && !existing);
    const isLead = !!(link && link.lead_id) || !!(existing && existing.lead_id && !existing.account_id);
    let accountId = existing ? existing.account_id : (link && (link.account_id || link._account)) || null;
    const loadChoices = async (keepContact, keepOpp) => {
      const c = await accountChoices(accountId);
      fillSelect(contactSel, c.contacts, "Ninguno en particular", (x) => x.id, (x) => x.full_name + (x.job_title ? " · " + x.job_title : "") + (x.is_primary ? " (principal)" : ""), keepContact, existing && existing.contact_name);
      fillSelect(oppSel, c.opps, "Ninguna en particular", (x) => x.id, (x) => x.name + (x.code ? " · N.º " + x.code : ""), keepOpp, existing && existing.opportunity_name);
      contactSel.disabled = !accountId; oppSel.disabled = !accountId || !!(link && link.opportunity_id && !existing);
    };
    const accPick = pick ? window.CRMX.accountPicker("act_account", null, (it) => { accountId = it ? it.id : null; loadChoices(null, null); }) : null;
    if (pick) body.appendChild(window.CRMX.pickerField("act_account", "¿De qué cuenta?", accPick, "Toda tarea va ligada a una cuenta. Escribe parte del nombre o el código y elige de la lista."));
    body.appendChild(field("act_subject", "¿Qué hay que hacer?", subject));
    const row1 = el("div", "gw-fields-row gw-fields-row--2"); row1.appendChild(field("act_kind", "Tipo", kind)); row1.appendChild(field("act_prio", "Prioridad", prio)); body.appendChild(row1);
    const row2 = el("div", "gw-fields-row gw-fields-row--2"); row2.appendChild(field("act_due", "Fecha y hora", when)); row2.appendChild(field("act_remind", "Recordarme (opcional)", remind)); body.appendChild(row2);
    if (!isLead) {
      const row3 = el("div", "gw-fields-row gw-fields-row--2"); row3.appendChild(field("act_contact", "Contacto (opcional)", contactSel)); row3.appendChild(field("act_opp", "Oportunidad (opcional)", oppSel)); body.appendChild(row3);
      if (pick) body.appendChild(el("p", "gw-hint", "Primero elige la cuenta: así aparecen sus contactos y oportunidades."));
    }
    body.appendChild(field("act_desc", "Descripción (opcional)", desc));
    body.appendChild(el("p", "gw-hint", "No escribas datos personales de terceros en el asunto ni en la descripción: ese texto es libre."));
    if (existing) {
      kind.value = existing.kind; subject.value = existing.subject; when.value = toInputLocal(existing.due_at); remind.value = toInputLocal(existing.remind_at); desc.value = existing.description || "";
      prio.value = existing.priority || "normal";
    }
    if (!isLead) await loadChoices(existing ? existing.contact_id : null, existing ? existing.opportunity_id : (link && link.opportunity_id) || null);
    const d = dialog({ title: existing ? "Editar tarea" : "Nueva tarea", bodyHtml: "", onEscape: () => d.close(),
      buttons: [{ id: "actCancel", cls: "gw-btn--secondary", label: "Cancelar" }, { id: "actSave", cls: "gw-btn--primary", label: existing ? "Guardar cambios" : "Crear tarea" }] });
    d.dlg.querySelector(".gw-modal__body").replaceChildren(body);
    d.dlg.querySelector("#actCancel").addEventListener("click", () => d.close());
    if (link && link.due) when.value = link.due + "T09:00";          // «+ tarea» desde un día del calendario: ya trae la fecha
    else if (!existing) { const n = new Date(), p2 = (x) => String(x).padStart(2, "0"); n.setHours(n.getHours() + 1, 0, 0, 0); when.value = n.getFullYear() + "-" + p2(n.getMonth() + 1) + "-" + p2(n.getDate()) + "T" + p2(n.getHours()) + ":00"; }          // por defecto: la próxima hora en punto
    const touch = window.matchMedia && window.matchMedia("(pointer: coarse)").matches;
    if (!touch) (pick ? accPick : subject).focus();          // en celular no se abre el teclado encima del formulario
    const save = () => busy(d.dlg.querySelector("#actSave"), async () => {
      err.clear();
      if (pick && !accPick.value) { err.show("Elige la cuenta de la lista que aparece al escribir."); return; }
      if (!subject.value.trim()) { err.show("Escribe qué hay que hacer."); subject.focus(); return; }
      if (!when.value) { err.show("Elige la fecha y hora: sin fecha la tarea no aparece en «Mi día»."); when.focus(); return; }
      const payload = { subject: subject.value.trim(), description: desc.value.trim(), due_at: localToIso(when.value), remind_at: localToIso(remind.value), priority: prio.value };
      if (!isLead) { payload.contact_id = contactSel.value ? Number(contactSel.value) : null; if (!oppSel.disabled || existing) payload.opportunity_id = oppSel.value ? Number(oppSel.value) : null; }
      try {
        if (existing) { payload.updated_at = existing.updated_at; payload.kind = kind.value; await api("PUT", "/api/crm/activities/" + existing.id, payload); }
        else {
          payload.kind = kind.value;
          if (pick) payload.account_id = Number(accPick.value);
          else Object.keys(link || {}).forEach((k) => { if (k.charAt(0) !== "_" && k !== "pick" && k !== "due" && payload[k] == null) payload[k] = link[k]; });
          if (link && link.opportunity_id && !payload.opportunity_id) payload.opportunity_id = link.opportunity_id;
          await api("POST", "/api/crm/activities", payload);
        }
        d.close(); showToast(existing ? "Cambios guardados." : "Tarea creada.", "success"); if (onDone) onDone();
      } catch (e) { err.show(e.message); }
    });
    d.dlg.querySelector("#actSave").addEventListener("click", save);
    body.addEventListener("submit", (ev) => { ev.preventDefault(); save(); });
  }

  /* Marcar hecha con observación (opcional) y resultado (opcional). */
  async function completeForm(a, onDone) {
    const m = await meta();
    const body = el("form", "gw-stack"); body.noValidate = true; const err = errorBox(); body.appendChild(err);
    body.appendChild(el("p", "crm-sub", (a.kind_label || "Tarea") + " · " + a.subject));
    const note = el("textarea", "gw-textarea"); note.rows = 3; note.maxLength = 4000; note.placeholder = "Ej.: me dijeron que llamara el martes en la tarde.";
    body.appendChild(field("act_note", "Observación (opcional)", note));
    const result = select(m.results.map((r) => ({ value: r.key, label: r.label })), "Sin resultado");
    body.appendChild(field("act_result", "¿Cómo salió? (opcional)", result));
    const d = dialog({ title: "Marcar como hecha", bodyHtml: "", onEscape: () => d.close(),
      buttons: [{ id: "cmpCancel", cls: "gw-btn--secondary", label: "Cancelar" }, { id: "cmpSave", cls: "gw-btn--primary", label: "Marcar como hecha" }] });
    d.dlg.querySelector(".gw-modal__body").replaceChildren(body);
    d.dlg.querySelector("#cmpCancel").addEventListener("click", () => d.close());
    if (!(window.matchMedia && window.matchMedia("(pointer: coarse)").matches)) note.focus();
    const save = () => busy(d.dlg.querySelector("#cmpSave"), async () => {
      try { await api("POST", "/api/crm/activities/" + a.id + "/complete", { result: result.value || null, note: note.value.trim() || null }); d.close(); showToast("Tarea marcada como hecha.", "success"); if (onDone) onDone(); } catch (e) { err.show(e.message); }
    });
    d.dlg.querySelector("#cmpSave").addEventListener("click", save);
    body.addEventListener("submit", (ev) => { ev.preventDefault(); save(); });
  }

  /* Todo lo de la tarea en una ventana: tipo, prioridad, asunto, cuenta, contacto, oportunidad, fecha, recordatorio, descripción, responsable, estado y, si está hecha, su observación. */
  async function activityDetail(aIn, onDone) {
    let a = aIn;
    try { a = await api("GET", "/api/crm/activities/" + aIn.id); } catch (e) { /* se muestra lo que ya se tenía */ }
    const body = el("div", "gw-stack crm-task-detail");
    const head = el("div", "crm-act__head"); head.appendChild(el("span", "gw-badge gw-badge--info", a.kind_label || "Tarea")); head.appendChild(priorityBadge(a));
    head.appendChild(el("span", "gw-badge " + (a.status === "done" ? "gw-badge--ok" : a.status === "cancelled" ? "" : "gw-badge--info"), a.status === "done" ? "Hecha" : a.status === "cancelled" ? "Anulada" : "Pendiente"));
    body.appendChild(head); body.appendChild(el("p", "crm-task-detail__title", a.subject));
    const dl = el("dl", "crm-task-detail__list");
    const row = (label, value, href) => { if (!value) return; dl.appendChild(el("dt", "", label)); const dd = el("dd", ""); if (href) { const l = el("a", "", value); l.href = href; dd.appendChild(l); } else dd.textContent = value; dl.appendChild(dd); };
    row("Cuenta", a.account_name, a.account_id ? "/crm/cuentas/" + a.account_id : null);
    row("Contacto", a.contact_name, a.account_id ? "/crm/cuentas/" + a.account_id + "#contactos" : null);
    row("Oportunidad", a.opportunity_name ? a.opportunity_name + (a.opportunity_code ? " · N.º " + a.opportunity_code : "") : null, a.opportunity_id ? "/crm/oportunidades/" + a.opportunity_id : null);
    row("Lead", a.lead_name, a.lead_id ? "/crm/leads" : null);
    row("Fecha", a.due_at ? fmtDateTime(a.due_at) : "Sin fecha");
    row("Recordatorio", a.remind_at ? fmtDateTime(a.remind_at) : null);
    row("Responsable", a.owner_name);
    row("Descripción", a.description);
    row("Hecha el", a.done_at ? fmtDateTime(a.done_at) : null);
    row("Resultado", a.result_label);
    row("Observación", a.done_note);
    row("Creada el", a.created_at ? fmtDateTime(a.created_at) : null);
    body.appendChild(dl);
    const buttons = [{ id: "tdClose", cls: "gw-btn--secondary", label: "Cerrar" }];
    if (a.status === "planned") { buttons.push({ id: "tdEdit", cls: "gw-btn--secondary", label: "Editar" }); buttons.push({ id: "tdDone", cls: "gw-btn--primary", label: "Marcar hecha" }); }
    const d = dialog({ title: "Detalle de la tarea", bodyHtml: "", onEscape: () => d.close(), buttons });
    d.dlg.querySelector(".gw-modal__body").replaceChildren(body);
    d.dlg.querySelector("#tdClose").addEventListener("click", () => d.close());
    if (a.status === "planned") {
      d.dlg.querySelector("#tdEdit").addEventListener("click", () => { d.close(); activityForm({}, a, onDone); });
      d.dlg.querySelector("#tdDone").addEventListener("click", () => { d.close(); completeForm(a, onDone); });
    }
  }

  function activityItem(a) {
    const li = el("li", "crm-act crm-act--prio-" + (a.priority || "normal") + (a.status !== "planned" ? " crm-act--closed" : "")); li.dataset.activityId = a.id; li._activity = a;
    const head = el("div", "crm-act__head");
    head.appendChild(el("span", "gw-badge " + (a.status === "done" ? "gw-badge--ok" : a.status === "cancelled" ? "" : "gw-badge--info"), a.kind_label));
    if (a.status === "planned") head.appendChild(priorityBadge(a));
    const subj = el("button", "crm-act__subject crm-linkbtn", a.subject); subj.type = "button"; subj.dataset.act = "detail"; subj.setAttribute("aria-label", "Ver todo de la tarea: " + a.subject); head.appendChild(subj);
    if (a.status === "done") head.appendChild(el("span", "gw-badge gw-badge--ok", "Hecha"));
    if (a.status === "cancelled") head.appendChild(el("span", "gw-badge", "Anulada"));
    li.appendChild(head);
    const meta2 = [];
    if (a.due_at) meta2.push((a.status === "planned" ? "Para el " : "Era para el ") + fmtDateTime(a.due_at));
    if (a.contact_name) meta2.push("Contacto: " + a.contact_name);
    if (a.opportunity_name) meta2.push("Oportunidad: " + a.opportunity_name);
    if (a.done_at) meta2.push("Hecha el " + fmtDateTime(a.done_at));
    if (a.result_label) meta2.push("Resultado: " + a.result_label);
    if (a.owner_name) meta2.push("Responsable: " + a.owner_name);
    if (meta2.length) li.appendChild(el("p", "crm-act__meta", meta2.join(" · ")));
    if (a.description) li.appendChild(el("p", "crm-act__body", a.description));
    if (a.done_note) { const n = el("p", "crm-act__note"); n.appendChild(el("strong", "", "Observación: ")); n.appendChild(document.createTextNode(a.done_note)); li.appendChild(n); }
    if (a.status === "planned") {
      const row = el("div", "crm-act__actions");
      [["done", "Marcar hecha"], ["edit", "Editar"], ["cancel", "Anular tarea"]].forEach(([act, label]) => { const b = el("button", "gw-btn gw-btn--secondary gw-btn--sm", label); b.type = "button"; b.dataset.act = act; row.appendChild(b); });
      li.appendChild(row);
    }
    return li;
  }

  /* Línea de actividades dentro de `box` para una liga ({opportunity_id: 3} o {lead_id: 5}). Devuelve {reload}. */
  function activityList(box, link, onChange) {
    const list = el("ol", "crm-acts"); box.replaceChildren(el("p", "gw-hint", "Cargando tareas…"));
    async function reload() {
      try {
        const data = await api("GET", "/api/crm/activities" + qs(link));
        box.replaceChildren(list); list.replaceChildren();          // 12-dic-2026: si antes hubo un error, la lista vuelve a su caja
        if (!data.items.length) { list.appendChild(el("li", "gw-hint", "Todavía no hay tareas. Usa «Nueva tarea» para programar la próxima llamada, tarea o reunión.")); }
        data.items.forEach((a) => list.appendChild(activityItem(a)));
      } catch (e) { box.replaceChildren(stateBlock("error", "No se pudieron cargar las actividades", e.message, reload)); }
      if (onChange) onChange();
    }
    box.addEventListener("click", async (e) => {
      const b = e.target.closest("[data-act]"); if (!b) return;
      const li = b.closest(".crm-act"), a = li._activity;
      if (b.dataset.act === "detail") return activityDetail(a, reload);
      if (b.dataset.act === "done") return completeForm(a, reload);
      if (b.dataset.act === "edit") return activityForm(link, a, reload);
      if (b.dataset.act === "cancel") {
        if (!await showConfirm("", { variant: "warning", title: "Anular tarea", text: "La tarea queda anulada y deja de contar como pendiente. No se borra: se sigue viendo en la lista.", confirmLabel: "Anular tarea" })) return;
        try { await api("POST", "/api/crm/activities/" + a.id + "/cancel"); showToast("Tarea anulada.", "success"); reload(); } catch (err) { showToast(err.message, "error"); }
      }
    });
    reload();
    return { reload, schedule: () => activityForm(link, null, reload) };
  }


  window.CRMX = { $, el, icon, api, qs, plural, fmtDateTime, fmtDay, fmtMoney, localToIso, stateBlock, dialog, field, input, select, errorBox, menu, closeMenus, menuClick, meta, owners, busy, activityList, activityForm, completeForm, activityDetail, priorityBadge };
})();
