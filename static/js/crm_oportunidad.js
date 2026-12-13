/* CRM - Ficha de oportunidad (C2). Los datos se guardan con la barra única de la pantalla (GWParams, bloque «oportunidad»); mover de etapa, crear el evento y archivar son actos inmediatos.
   Guarda con la versión (`updated_at`) que la persona vio: si otra persona guardó antes, el servidor responde 409 y se pide recargar.
   El historial se carga solo cuando se pide. Sin temporizadores ni sondeos. Lo escrito por personas se pinta con textContent / .value. */
(function () {
  "use strict";
  const X = window.CRMX, root = document.getElementById("oppDetail");
  if (!X || !root) return;
  const { $, el, api, fmtMoney, fmtDay, fmtDateTime, stateBlock, busy } = X;
  const id = root.dataset.opportunityId;
  const form = $("opForm"), inputs = () => Array.from(form.querySelectorAll("[name]"));
  let opp = null, meta = null, acts = null;

  /* Un acto inmediato (mover de etapa, ganar, archivar) vuelve a leer la ficha del servidor: si hay datos pendientes, primero se guardan (si no se pudieron guardar, el acto no sigue y no se pierde nada). */
  async function savePendingFirst() {
    if (!window.GWParams || !GWParams.hasDirty()) return true;
    const r = await GWParams.flush("oportunidad");
    if (r.failed.length) { showToast("Primero guarda los cambios de los datos: " + r.failed[0].error, "error"); return false; }
    return true;
  }

  function showError(title, text, retry) {
    $("opLoading").hidden = true; $("opMain").hidden = true; $("opActions").hidden = true; const box = $("opState"); box.hidden = false; box.replaceChildren(stateBlock("error", title, text, retry));
    if (!retry) { const a = el("a", "gw-btn gw-btn--secondary", "Volver a las oportunidades"); a.href = "/crm/oportunidades"; box.firstChild.appendChild(a); }
  }

  /* ---------------------------------------------------------------- barra de etapas */
  function stages() { const p = meta.pipelines.find((x) => x.id === opp.pipeline_id); return p ? p.stages : []; }
  function drawStagebar() {
    const bar = $("opStagebar"); bar.replaceChildren();
    const list = stages(), idx = list.findIndex((s) => s.id === opp.stage_id);
    list.forEach((s, i) => {
      const li = el("li", "gw-stagebar__step"), isCurrent = s.id === opp.stage_id;
      if (isCurrent) li.setAttribute("aria-current", "step");
      if (!isCurrent && s.kind === "open" && idx >= 0 && i < idx) li.classList.add("is-done");
      if (isCurrent && s.kind === "lost") li.classList.add("is-lost");
      if (s.kind === "open" && opp.outcome === "won") li.classList.add("is-done");
      const b = el("button"); b.type = "button"; b.dataset.stage = s.id; const live = Boolean(opp.event_id) && !opp.event_archived; const locked = live && opp.event_status !== "creado" && s.kind !== "won";          // un evento en proceso o finalizado no deja salir de «ganada»; uno «creado» sí (se archiva)
      b.disabled = isCurrent || opp.archived || locked; if (locked) b.title = "El evento ya está en proceso o finalizado: no se puede sacar de «ganada».";
      b.appendChild(el("span", null, s.name));
      b.appendChild(el("span", "gw-stagebar__state", isCurrent ? "Etapa actual" : locked ? "No disponible" : s.kind === "won" ? "Cerrar como ganada" : s.kind === "lost" ? "Cerrar como perdida" : "Mover aquí"));
      li.appendChild(b); bar.appendChild(li);
    });
    $("opStageHint").textContent = opp.outcome === "won" ? "Ganada el " + fmtDay(opp.closed_at) + "." : opp.outcome === "lost" ? "Perdida el " + fmtDay(opp.closed_at) + (opp.lost_reason ? " · Motivo: " + opp.lost_reason : ".") : "Pulsa una etapa para mover la oportunidad.";
    if (opp.event_id && !opp.event_archived) $("opStageHint").textContent += opp.event_status === "creado" ? " Su evento (" + (opp.event_code || opp.code) + ") está «Creado»: si la sacas de «Ganada», el evento se archiva y vuelve cuando la ganes otra vez." : " Como su evento (" + (opp.event_code || opp.code) + ") ya está en proceso o finalizado, no puede volver a una etapa anterior.";
    if (opp.event_id && opp.event_archived) $("opStageHint").textContent += " Su evento (" + (opp.event_code || opp.code) + ") está archivado: al ganarla otra vez se restaura.";
  }
  $("opStagebar").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-stage]"); if (!b || b.disabled) return;
    const s = stages().find((x) => x.id === Number(b.dataset.stage)), payload = { stage_id: s.id, updated_at: opp.updated_at };
    if (s.kind === "lost") { const reason = await showPrompt("Motivo por el que se perdió (opcional)", { title: "Marcar como perdida", confirmLabel: "Marcar perdida" }); if (reason === null) return; payload.lost_reason = reason.trim(); }
    else if (s.kind === "won" && !await showConfirm("", { variant: "warning", title: "Marcar como ganada", text: "La oportunidad se cierra como ganada y se crea el evento con el número " + opp.code + (opp.account_is_client ? "." : ", junto con el cliente de la plataforma (la cuenta aún no lo es)."), confirmLabel: "Ganar y crear evento" })) return;
    await busy(b, async () => {
      if (!(await savePendingFirst())) return;
      payload.updated_at = opp.updated_at;
      try { opp = await api("POST", "/api/crm/opportunities/" + id + "/move", payload); fill(); showToast("Movida a «" + s.name + "».", "success"); } catch (err) { handleError(err); }
    });
  });

  $("opBadges").addEventListener("click", async (e) => {
    const b = e.target.closest("#opMakeEvent"); if (!b) return;
    await busy(b, async () => { if (!(await savePendingFirst())) return; try { opp = await api("POST", "/api/crm/opportunities/" + id + "/win"); fill(); showToast("Evento " + opp.event.event_code + " creado.", "success"); } catch (err) { handleError(err); } });
  });

  /* ---------------------------------------------------------------- datos */
  function fill() {
    inputs().forEach((i) => { const v = i.name === "probability" ? opp.own_probability : opp[i.name]; i.value = v == null ? "" : String(v); });
    $("opTitle").textContent = opp.name; document.title = opp.name + " | CRM | Orum";
    $("opEyebrow").textContent = "CRM · Oportunidad " + opp.code;
    $("opSub").textContent = (opp.account_name || "") + " · " + fmtMoney(opp.amount, opp.currency) + " · " + opp.probability + " %";
    const badges = $("opBadges"); badges.replaceChildren();
    badges.appendChild(el("span", "gw-badge gw-badge--info", opp.stage_name));
    if (opp.outcome === "won") badges.appendChild(el("span", "gw-badge gw-badge--ok", "Ganada")); if (opp.outcome === "lost") badges.appendChild(el("span", "gw-badge gw-badge--warn", "Perdida")); if (opp.archived) badges.appendChild(el("span", "gw-badge", "Archivada"));
    if (opp.event_id && !opp.event_archived) { const ev = el("a", "gw-badge gw-badge--ok", "Ver evento " + (opp.event_code || opp.code)); ev.href = "/kiosk/" + opp.event_id; badges.appendChild(ev); }
    if (opp.outcome === "won" && !opp.event_id && !opp.archived) { const mk = el("button", "gw-btn gw-btn--primary gw-btn--sm", "Crear el evento"); mk.type = "button"; mk.id = "opMakeEvent"; badges.appendChild(mk); }
    if (opp.no_next_activity) badges.appendChild(el("span", "gw-badge gw-badge--warn", "Sin próxima actividad"));
    const link = el("a", "gw-badge", "Cuenta " + (opp.account_name || "")); link.href = "/crm/cuentas/" + opp.account_id; badges.appendChild(link);
    const lbl = $("opArchiveLabel"); if (lbl) lbl.textContent = opp.archived ? "Restaurar oportunidad" : "Archivar oportunidad";
    inputs().forEach((i) => { i.disabled = !!opp.archived; });          // archivada: no se edita (antes se bloqueaba el botón Guardar)
    drawStagebar();
  }
  function handleError(err) {
    if (err.status === 409 && /modific/i.test(err.message)) { $("opConflict").hidden = false; $("opConflict").scrollIntoView({ block: "center" }); }
    else showToast(err.message, "error");
  }
  /* Lo guarda la barra única. Lanza Error(mensaje) si falla; el conflicto de versión (409) también muestra el aviso de recarga. */
  async function saveData() {
    const body = {}; inputs().forEach((i) => { body[i.name] = i.value.trim(); });
    ["owner_staff_id", "primary_contact_id"].forEach((k) => { if (body[k] === "") body[k] = null; else body[k] = Number(body[k]); });
    body.updated_at = opp.updated_at;
    try { opp = await api("PUT", "/api/crm/opportunities/" + id, body); }
    catch (err) { if (err.status === 409 && /modific/i.test(err.message)) { $("opConflict").hidden = false; $("opConflict").scrollIntoView({ block: "center" }); } throw err; }
    $("opConflict").hidden = true; fill();
  }
  form.addEventListener("submit", (e) => { e.preventDefault(); const b = $("paramsSaveBtn"); if (b && !b.disabled) b.click(); });       // Enter en un campo = el mismo botón de la barra
  if (window.GWParams) GWParams.register({ key: "oportunidad", label: "Datos de la oportunidad", order: 10, save: saveData });
  $("opReload").addEventListener("click", () => window.location.reload());
  const arch = $("opArchive");
  if (arch) arch.addEventListener("click", async () => {
    const archiving = !opp.archived;
    if (!await showConfirm("", { variant: "warning", title: archiving ? "Archivar oportunidad" : "Restaurar oportunidad", confirmLabel: archiving ? "Archivar" : "Restaurar",
      text: archiving ? "La oportunidad deja de salir en el tablero y en la lista normal, pero no se borra." : "La oportunidad vuelve al tablero." })) return;
    await busy(arch, async () => { if (!(await savePendingFirst())) return; try { opp = await api("POST", "/api/crm/opportunities/" + id + (archiving ? "/archive" : "/restore")); fill(); showToast(archiving ? "Oportunidad archivada." : "Oportunidad restaurada.", "success"); } catch (err) { showToast(err.message, "error"); } });
  });

  /* ---------------------------------------------------------------- historial (bajo demanda) */
  const FIELD = { name: "Nombre", account_id: "Cuenta", pipeline_id: "Embudo", stage_id: "Etapa", amount: "Monto", currency: "Moneda", probability: "Probabilidad", expected_close: "Cierre esperado", opp_type: "Tipo",
    source: "Origen", next_step: "Siguiente paso", description: "Descripción", owner_staff_id: "Responsable", primary_contact_id: "Contacto principal", event_start: "Inicio del evento", city: "Ciudad",
    outcome: "Resultado", lost_reason: "Motivo de pérdida", event_id: "Evento", archived_at: "Archivada" };
  $("opHistLoad").addEventListener("click", async (e) => {
    const box = $("opHist");
    await busy(e.currentTarget, async () => {
      try {
        const rows = await api("GET", "/api/crm/opportunities/" + id + "/history"); box.replaceChildren();
        if (!rows.length) { box.appendChild(el("p", "gw-hint", "Todavía no hay cambios registrados.")); return; }
        const wrap = el("div", "gw-table-wrap"), t = el("table", "gw-table gw-table-cards crm-history"), head = el("thead"), hr = el("tr");
        ["Cuándo", "Quién", "Qué cambió"].forEach((h) => { const th = el("th", null, h); th.scope = "col"; hr.appendChild(th); }); head.appendChild(hr); t.appendChild(head);
        const body = el("tbody");
        rows.forEach((r) => {
          const tr = el("tr"), c = (label, text) => { const td = el("td", null, text); td.dataset.label = label; tr.appendChild(td); return td; };
          c("Cuándo", fmtDateTime(r.at)); c("Quién", r.by || "Sistema");
          const free = r.field === "description" || r.field === "next_step", fld = FIELD[r.field] || r.field;
          c("Qué cambió", free ? fld + " (cambió)" : fld + ": " + (r.old || "—") + " → " + (r.new || "—")).classList.add("crm-history__change"); body.appendChild(tr);
        });
        t.appendChild(body); wrap.appendChild(t); box.appendChild(wrap);
      } catch (err) { box.replaceChildren(stateBlock("error", "No se pudo cargar el historial", err.message)); }
    });
  });

  /* ---------------------------------------------------------------- arranque */
  /* 12-dic-2026 (Juan David): varias cotizaciones por oportunidad, cada una con SU estado. Se agrupan por número (cada número = una alternativa); se ve la versión vigente con su estado,
     se cambia el estado ahí mismo y las versiones anteriores quedan plegadas. «La que toma el inventario» = la aprobada más reciente (o la más reciente si ninguna está aprobada). */
  const Q_STAGE = { borrador: "Borrador", enviada: "Enviada", negociada: "En negociación", aprobada: "Aprobada", rechazada: "Rechazada", vencida: "Vencida" };
  const Q_BADGE = { borrador: "", enviada: "gw-badge--info", negociada: "gw-badge--info", aprobada: "gw-badge--ok", rechazada: "gw-badge--err", vencida: "gw-badge--warn" };
  const Q_NEXT = { borrador: ["enviada", "aprobada", "rechazada"], enviada: ["negociada", "aprobada", "rechazada"], negociada: ["aprobada", "rechazada"], aprobada: ["rechazada"], rechazada: ["aprobada"], vencida: [] };
  let quoteRows = [];
  async function loadQuotes() {
    const box = $("opQuotes");
    try {
      const d = await api("GET", "/api/crm/opportunities/" + id + "/quotes"); box.replaceChildren(); quoteRows = d.items;
      if (!d.items.length) { box.appendChild(el("p", "gw-hint", "Todavía no hay cotizaciones de esta oportunidad. Usa «Nueva cotización».")); return; }
      const groups = new Map(); d.items.forEach((q) => { if (!groups.has(q.number)) groups.set(q.number, []); groups.get(q.number).push(q); });          // ya vienen de la más nueva a la más vieja
      const ul = el("ul", "crm-quote-alts");
      groups.forEach((list) => {
        const q = list[0], li = el("li", "crm-quote-alt" + (q.is_last || list.some((x) => x.is_last) ? " crm-quote-alt--main" : ""));
        const head = el("div", "crm-quote-alt__head");
        head.appendChild(el("span", "gw-badge " + (Q_BADGE[q.stage] || ""), Q_STAGE[q.stage] || q.stage));
        const t = el("a", "crm-name", q.title || ("Cotización " + q.number)); t.href = "/crm/cotizaciones/" + q.id; head.appendChild(t);
        if (list.some((x) => x.is_last)) head.appendChild(el("span", "gw-badge gw-badge--ok", "Toma el inventario"));
        li.appendChild(head);
        li.appendChild(el("p", "crm-sub", "N.º " + q.number + " · versión " + q.version + " · " + fmtMoney(q.total, q.currency) + " · " + fmtDateTime(q.created_at) + (q.archived ? " · archivada" : "")));
        if (q.meeting_notes) li.appendChild(el("p", "crm-sub", "Anotación: " + q.meeting_notes));
        const acts2 = el("div", "crm-card-actions");
        const v = el("a", "gw-btn gw-btn--secondary gw-btn--sm", "Abrir"); v.href = "/crm/cotizaciones/" + q.id; v.setAttribute("aria-label", "Abrir la cotización " + q.number); acts2.appendChild(v);
        const p = el("a", "gw-btn gw-btn--secondary gw-btn--sm", "Descargar PDF"); p.href = "/api/crm/quotes/" + q.id + "/pdf"; p.target = "_blank"; p.rel = "noopener"; p.setAttribute("aria-label", "Descargar el PDF de la cotización " + q.number); acts2.appendChild(p);
        const next = q.archived ? [] : (Q_NEXT[q.stage] || []);
        if (next.length) {
          const sel = el("select", "gw-select crm-quote-stage"); sel.setAttribute("aria-label", "Cambiar el estado de la cotización " + q.number); sel.dataset.quoteStage = String(q.id);
          sel.appendChild(new Option("Cambiar estado…", "")); next.forEach((s2) => sel.appendChild(new Option("Pasar a «" + (Q_STAGE[s2] || s2) + "»", s2))); acts2.appendChild(sel);
        }
        li.appendChild(acts2);
        if (list.length > 1) {
          const det = el("details", "crm-quote-alt__old"), sum = el("summary", "", "Versiones anteriores (" + (list.length - 1) + ")"); det.appendChild(sum);
          const ol = el("ul", "crm-history-list");
          list.slice(1).forEach((o) => { const r = el("li", ""), a2 = el("a", "", "Versión " + o.version + " · " + (Q_STAGE[o.stage] || o.stage) + " · " + fmtMoney(o.total, o.currency)); a2.href = "/crm/cotizaciones/" + o.id; r.appendChild(a2); ol.appendChild(r); });
          det.appendChild(ol); li.appendChild(det);
        }
        ul.appendChild(li);
      });
      box.appendChild(ul);
    } catch (e) { box.replaceChildren(stateBlock("error", "No se pudieron cargar las cotizaciones", e.message, loadQuotes)); }
  }
  $("opQuotes").addEventListener("change", async (e) => {
    const sel = e.target.closest("[data-quote-stage]"); if (!sel || !sel.value) return;
    const q = quoteRows.find((x) => String(x.id) === sel.dataset.quoteStage), to = sel.value; sel.value = "";
    if (!q) return;
    if ((to === "aprobada" || to === "rechazada") && !await showConfirm("", { variant: to === "rechazada" ? "warning" : "info", title: to === "aprobada" ? "Aprobar cotización" : "Rechazar cotización",
      text: "La cotización «" + (q.title || q.number) + "» pasa a «" + Q_STAGE[to] + "». La oportunidad no cambia de etapa por esto." + (to === "aprobada" ? " El inventario del evento tomará esta cotización." : ""), confirmLabel: Q_STAGE[to] })) return;
    try { await api("POST", "/api/crm/quotes/" + q.id + "/stage", { stage: to, updated_at: q.updated_at }); showToast("Cotización en «" + Q_STAGE[to] + "».", "success"); loadQuotes(); } catch (err) { showToast(err.message, "error"); loadQuotes(); return; }
    /* 12-dic-2026 (revisión de usabilidad): con una cotización aprobada, el paso siguiente natural es ganar la oportunidad (crea el evento). Se ofrece, nunca se hace solo. */
    if (to === "aprobada" && opp && opp.outcome === "open") {
      const won = document.querySelector("#opStages button[data-stage].is-won, #opStages button[data-stage][data-kind='won']") || Array.prototype.find.call(document.querySelectorAll("button[data-stage]"), (b) => { const s = stages().find((x) => x.id === Number(b.dataset.stage)); return s && s.kind === "won"; });
      if (won && !won.disabled) won.click();          // abre la misma confirmación de siempre («Marcar como ganada… se crea el evento»); si dice que no, nada cambia
    }
  });
  $("opNewQuoteTop").addEventListener("click", () => $("opNewQuote").click());
  $("opNewQuote").addEventListener("click", async (e) => {
    if (!opp) return;
    const title = await showPrompt("Ponle un nombre que la distinga de las otras (por ejemplo «Con computadores»).", { title: "Nueva cotización para esta oportunidad", confirmLabel: "Crear y abrir" });
    if (!title || !String(title).trim()) return;
    await X.busy(e.currentTarget, async () => {
      try { const q = await api("POST", "/api/crm/quotes", { account_id: opp.account_id, opportunity_id: id, title: String(title).trim() }); window.location.href = "/crm/cotizaciones/" + q.id; }
      catch (err) { showToast(err.message, "error"); }
    });
  });

  async function init() {
    try {
      meta = await X.meta(); const [o, own] = await Promise.all([api("GET", "/api/crm/opportunities/" + id), X.owners()]); opp = o;
      const ownerSel = $("f_owner_staff_id"); own.forEach((x) => ownerSel.appendChild(new Option(x.name, x.id)));
      try {
        const contacts = await api("GET", "/api/crm/accounts/" + opp.account_id + "/contacts"), sel = $("f_primary_contact_id");
        contacts.forEach((c) => sel.appendChild(new Option(c.full_name + (c.is_primary ? " (principal de la cuenta)" : ""), c.id)));
      } catch (e) { /* sin contactos: el campo queda en «Sin contacto» */ }
      fill(); if (window.GWParams) GWParams.markClean("oportunidad"); $("opLoading").hidden = true; $("opMain").hidden = false; $("opActions").hidden = false;
      loadQuotes();
      acts = X.activityList($("opActs"), { opportunity_id: id, _account: opp.account_id },          // 12-dic-2026: «_account» = para ofrecer los contactos de la cuenta (no se envía)
        () => { /* la fecha de la próxima actividad se ve al recargar la ficha */ });
    } catch (e) { showError(e.status === 404 ? "No encontramos esta oportunidad" : "No se pudo cargar la oportunidad", e.status === 404 ? "Puede que se haya borrado. Vuelve a la lista." : e.message, e.status === 404 ? null : init); }
  }
  [$("opSchedule"), $("opSchedule2")].forEach((b) => b.addEventListener("click", () => acts && acts.schedule()));
  init();
})();
