"""Módulo contable por evento (docs/30, fase 3): lo que toca la base. Las reglas de cuánto se paga son puras y viven en `app/pay_core.py`.

Sin datos de asistentes: aquí solo hay eventos, clientes, facturas y cuentas del PERSONAL. La persona `PRUEBA` no interviene. Nada de esto escribe en logs datos de pago."""
from datetime import date
from decimal import Decimal
from typing import Iterable, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app import pay_core
from app.crm.pdfdoc import MARGIN, PAGE_W, Doc, text_width
from app.models import (Event, EventCollection, EventInvoice, EventPaySettings, EventStaffAuthorization, EventStaffRate, EventStaffShift, PayShiftType, StaffPaymentInfo, StaffPayout,
                        StaffUser, Tenant)
from app.timeutil import to_local, utcnow

DEFAULT_TYPES = (("Jornada completa", 1), ("Media jornada", 0.5), ("Jornada nocturna", 1))
METHODS = ("banco", "nequi", "daviplata", "efectivo")
COLLECT_METHODS = ("transferencia", "consignación", "cheque", "efectivo", "wompi", "otro")
SOURCE_LABEL = {"agreed": "Valor acordado en el evento", "own": "Tarifa propia", "type": "Valor del tipo de jornada", "absent": "No llegó"}
STATUS_LABEL = {"on_time": "A tiempo", "late": "Tarde", "absent": "No llegó"}


def today() -> date:
    return to_local(utcnow()).date()


def f(v) -> float:
    return float(v or 0)


def staff_name(s: Optional[StaffUser]) -> str:
    return (s.full_name or s.username) if s else ""


# ------------------------------------------------------------------ tipos de jornada
def shift_types(db: Session, only_active: bool = False) -> list:
    q = db.query(PayShiftType)
    if only_active:
        q = q.filter(PayShiftType.active.is_(True))
    rows = q.order_by(PayShiftType.position, PayShiftType.id).all()
    if not rows and db.query(PayShiftType.id).first() is None:          # primera vez: los tres de siempre, en cero, para que el contable solo les ponga el valor
        for i, (name, factor) in enumerate(DEFAULT_TYPES):
            db.add(PayShiftType(name=name, amount=0, factor=factor, active=True, position=i))
        db.flush()
        rows = db.query(PayShiftType).order_by(PayShiftType.position, PayShiftType.id).all()
    return rows


def type_json(t: PayShiftType) -> dict:
    return {"id": t.id, "name": t.name, "amount": f(t.amount), "factor": f(t.factor), "active": bool(t.active)}


# ------------------------------------------------------------------ personal que cobra por jornada
def is_payable(s: StaffUser) -> bool:
    """Digitadores y coordinadores temporales con cuenta propia (la cuenta fija la usan varios: no cobra; los clientes temporales tampoco)."""
    return (s.role == "digitador" or bool(s.event_only)) and not s.client_temp and not s.shared_account


def event_team(db: Session, event_id: int) -> list:
    rows = (db.query(StaffUser).join(EventStaffAuthorization, EventStaffAuthorization.staff_user_id == StaffUser.id)
            .filter(EventStaffAuthorization.event_id == event_id, StaffUser.archived_at.is_(None), or_(StaffUser.role == "digitador", StaffUser.event_only.is_(True)),
                    StaffUser.client_temp.isnot(True), StaffUser.shared_account.isnot(True)).order_by(StaffUser.full_name, StaffUser.username).all())
    ids = {s.id for s in rows}
    extra = [r[0] for r in db.query(EventStaffShift.staff_user_id).filter(EventStaffShift.event_id == event_id).distinct() if r[0] not in ids]      # ya no están en el evento pero trabajaron una jornada
    if extra:
        rows += db.query(StaffUser).filter(StaffUser.id.in_(extra)).order_by(StaffUser.full_name, StaffUser.username).all()
    return rows


def event_days(event: Event, extra: Iterable[date] = ()) -> list:
    days = set(extra)
    if event.start_date:
        end = event.end_date or event.start_date
        d, n = event.start_date, 0
        while d <= end and n < 62:          # un evento de más de dos meses solo muestra los primeros 62 días (más los que ya tengan jornada)
            days.add(d)
            d = date.fromordinal(d.toordinal() + 1)
            n += 1
    return sorted(days)


# ------------------------------------------------------------------ cálculo de jornadas
def pay_context(db: Session, shifts: list) -> dict:
    """Todo lo que hace falta para valorar estas jornadas, en 4 consultas (no una por jornada)."""
    ev_ids = {s.event_id for s in shifts}
    st_ids = {s.staff_user_id for s in shifts}
    return {
        "types": {t.id: t for t in db.query(PayShiftType).all()},
        "settings": {x.event_id: x for x in db.query(EventPaySettings).filter(EventPaySettings.event_id.in_(ev_ids))} if ev_ids else {},
        "agreed": {(x.event_id, x.staff_user_id): x.amount for x in db.query(EventStaffRate).filter(EventStaffRate.event_id.in_(ev_ids))} if ev_ids else {},
        "own": {x.staff_user_id: x.own_rate for x in db.query(StaffPaymentInfo).filter(StaffPaymentInfo.staff_user_id.in_(st_ids))} if st_ids else {},
    }


def value_shift(s: EventStaffShift, ctx: dict) -> dict:
    t = ctx["types"].get(s.shift_type_id)
    cfg = ctx["settings"].get(s.event_id)
    return pay_core.shift_pay(status=s.status, type_amount=t.amount if t else 0, type_factor=t.factor if t else 1, own_rate=ctx["own"].get(s.staff_user_id),
                              agreed=ctx["agreed"].get((s.event_id, s.staff_user_id)), extra_hours=s.extra_hours, extra_hour_value=cfg.extra_hour_value if cfg else 0,
                              late_mode=cfg.late_mode if cfg else "none", late_value=cfg.late_value if cfg else 0)


def shift_json(s: EventStaffShift, ctx: dict, events: Optional[dict] = None) -> dict:
    pay = value_shift(s, ctx)
    t = ctx["types"].get(s.shift_type_id)
    paid = s.payout_id is not None
    out = {"id": s.id, "event_id": s.event_id, "staff_id": s.staff_user_id, "day": s.day.isoformat(), "shift_type_id": s.shift_type_id, "type_name": t.name if t else "Sin tipo",
           "status": s.status, "extra_hours": f(s.extra_hours), "note": s.note or "", "paid": paid, "payout_id": s.payout_id,
           "base": f(pay["base"]), "extra": f(pay["extra"]), "discount": f(pay["discount"]), "source": pay["source"],
           "total": f(s.paid_amount) if paid and s.paid_amount is not None else f(pay["total"])}
    if events is not None:
        ev = events.get(s.event_id)
        out["event_name"] = ev.name if ev else ""
    return out


def event_staff_cost(db: Session, event_ids: list) -> dict:
    """{evento: lo que cuestan sus jornadas (pagadas o no)}."""
    if not event_ids:
        return {}
    shifts = db.query(EventStaffShift).filter(EventStaffShift.event_id.in_(event_ids)).all()
    ctx = pay_context(db, shifts)
    out: dict = {}
    for s in shifts:
        v = s.paid_amount if s.payout_id is not None and s.paid_amount is not None else value_shift(s, ctx)["total"]
        out[s.event_id] = out.get(s.event_id, Decimal(0)) + pay_core.D(v)
    return out


# ------------------------------------------------------------------ facturas y cobros
def collected_by_invoice(db: Session, invoice_ids: list) -> dict:
    if not invoice_ids:
        return {}
    return {i: pay_core.D(v) for i, v in db.query(EventCollection.invoice_id, func.coalesce(func.sum(EventCollection.amount), 0)).filter(EventCollection.invoice_id.in_(invoice_ids)).group_by(EventCollection.invoice_id)}


def invoice_json(inv: EventInvoice, collected, collections: Optional[list] = None) -> dict:
    out = {"id": inv.id, "event_id": inv.event_id, "number": inv.number, "amount": f(inv.amount), "issued_on": inv.issued_on.isoformat(), "due_on": inv.due_on.isoformat() if inv.due_on else None,
           "concept": inv.concept or "", "source": inv.source, "has_file": bool(inv.file_key) or inv.source == "orum", "file_name": inv.file_name or "", "voided": inv.voided_at is not None,
           "collected": f(collected), "pending": f(max(pay_core.D(inv.amount) - pay_core.D(collected), Decimal(0))) if inv.voided_at is None else 0.0,
           "state": pay_core.invoice_state(inv.amount, collected, inv.due_on, today(), inv.voided_at is not None)}
    if collections is not None:
        out["collections"] = [{"id": c.id, "paid_on": c.paid_on.isoformat(), "amount": f(c.amount), "method": c.method or "", "note": c.note or "", "has_file": bool(c.file_key), "file_name": c.file_name or ""} for c in collections]
    return out


def events_summary(db: Session, start: date, end: date, q: str = "") -> list:
    """Un renglón por evento cuyo rango toca [start, end]: facturado, cobrado, pendiente, vencido y costo de digitadores."""
    query = db.query(Event).filter(Event.archived_at.is_(None), func.coalesce(Event.end_date, Event.start_date) >= start, Event.start_date <= end, ~Event.event_code.like("LOAD-%"))
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(or_(Event.name.ilike(like), Event.event_code.ilike(like)))
    events = query.order_by(Event.start_date.desc(), Event.id.desc()).limit(300).all()
    ids = [e.id for e in events]
    tenants = {t.id: t.name for t in db.query(Tenant).filter(Tenant.id.in_({e.tenant_id for e in events}))} if events else {}
    invoices = db.query(EventInvoice).filter(EventInvoice.event_id.in_(ids), EventInvoice.voided_at.is_(None)).all() if ids else []
    got = collected_by_invoice(db, [i.id for i in invoices])
    cost = event_staff_cost(db, ids)
    now = today()
    agg: dict = {}
    for inv in invoices:
        a = agg.setdefault(inv.event_id, {"invoiced": Decimal(0), "collected": Decimal(0), "overdue": Decimal(0), "count": 0})
        c = got.get(inv.id, Decimal(0))
        a["invoiced"] += pay_core.D(inv.amount)
        a["collected"] += c
        a["count"] += 1
        if inv.due_on and inv.due_on < now and c < pay_core.D(inv.amount):
            a["overdue"] += pay_core.D(inv.amount) - c
    rows = []
    for e in events:
        a = agg.get(e.id, {"invoiced": Decimal(0), "collected": Decimal(0), "overdue": Decimal(0), "count": 0})
        rows.append({"id": e.id, "name": e.name, "code": e.event_code, "client": tenants.get(e.tenant_id, ""), "start": e.start_date.isoformat() if e.start_date else None,
                     "end": e.end_date.isoformat() if e.end_date else None, "status": e.status, "invoices": a["count"], "invoiced": f(a["invoiced"]), "collected": f(a["collected"]),
                     "pending": f(max(a["invoiced"] - a["collected"], Decimal(0))), "overdue": f(a["overdue"]), "staff_cost": f(cost.get(e.id, 0))})
    return rows


# ------------------------------------------------------------------ liquidación
def payroll(db: Session, start: Optional[date], end: Optional[date], event_id: Optional[int] = None, staff_id: Optional[int] = None, include_paid: bool = False) -> list:
    """Por persona: sus jornadas del rango con el desglose y lo que se le debe. Solo jornadas con tipo o marcadas (las «no llegó» salen en cero)."""
    q = db.query(EventStaffShift)
    if start:
        q = q.filter(EventStaffShift.day >= start)
    if end:
        q = q.filter(EventStaffShift.day <= end)
    if event_id:
        q = q.filter(EventStaffShift.event_id == event_id)
    if staff_id:
        q = q.filter(EventStaffShift.staff_user_id == staff_id)
    if not include_paid:
        q = q.filter(EventStaffShift.payout_id.is_(None))
    shifts = q.order_by(EventStaffShift.day, EventStaffShift.id).limit(5000).all()
    ctx = pay_context(db, shifts)
    events = {e.id: e for e in db.query(Event).filter(Event.id.in_({s.event_id for s in shifts}))} if shifts else {}
    people = {s.id: s for s in db.query(StaffUser).filter(StaffUser.id.in_({s.staff_user_id for s in shifts}))} if shifts else {}
    info = {i.staff_user_id: i for i in db.query(StaffPaymentInfo).filter(StaffPaymentInfo.staff_user_id.in_(list(people)))} if people else {}
    out: dict = {}
    for s in shifts:
        p = people.get(s.staff_user_id)
        row = out.setdefault(s.staff_user_id, {"staff_id": s.staff_user_id, "name": staff_name(p), "username": p.username if p else "", "shifts": [], "owed": 0.0, "paid": 0.0,
                                               "has_payment_info": bool(info.get(s.staff_user_id) and (info[s.staff_user_id].account_last4 or info[s.staff_user_id].method == "efectivo"))})
        j = shift_json(s, ctx, events)
        row["shifts"].append(j)
        row["paid" if j["paid"] else "owed"] = round(row["paid" if j["paid"] else "owed"] + j["total"], 2)
    return sorted(out.values(), key=lambda r: r["name"].lower())


# ------------------------------------------------------------------ PDF
def _money(v) -> str:
    d = pay_core.money(v)
    whole, frac = f"{abs(d):.2f}".split(".")
    groups = []
    while whole:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    return ("-" if d < 0 else "") + "$ " + ".".join(groups) + ("," + frac if frac != "00" else "")


def _dmy(d) -> str:
    return d.strftime("%d/%m/%Y") if d else ""


def cuenta_de_cobro_pdf(*, company: str, company_nit: str, person: str, person_doc: str, city: str, rows: list, total, pay_line: str, number: str, on: date, note: str = "") -> bytes:
    """Cuenta de cobro de un digitador: a quién le cobra, por qué jornadas y cuánto. `rows` = [(fecha, evento, jornada, detalle, valor)]."""
    doc = Doc(f"Cuenta de cobro {number}")
    title = "CUENTA DE COBRO"
    doc.text((PAGE_W - text_width(title, 15, True)) / 2, doc.y - 16, title, 15, bold=True)
    doc.y -= 34
    doc.text(PAGE_W - MARGIN - text_width(f"No. {number}", 10), doc.y, f"No. {number}", 10, gray=0.3)
    doc.paragraph(f"{city}, {_dmy(on)}" if city else _dmy(on), 10, gap=14)
    for line, bold in ((company, True), (f"NIT {company_nit}" if company_nit else "", False), ("", False), ("DEBE A:", False), (person, True), (f"C.C. {person_doc}" if person_doc else "", False)):
        if line:
            doc.paragraph(line, 11 if bold else 10, bold=bold, gap=2)
        else:
            doc.y -= 8
    doc.y -= 6
    doc.paragraph(f"La suma de {_money(total)} por concepto de servicios de apoyo logístico en los siguientes eventos:", 10, gap=10)
    widths, aligns = [62, 170, 90, 109, 80], ["l", "l", "l", "l", "r"]
    doc.table_row(["Fecha", "Evento", "Jornada", "Detalle", "Valor"], widths, aligns, bold=True, shade=True)
    for day, event, kind, detail, value in rows:
        doc.table_row([day, event, kind, detail, _money(value)], widths, aligns)
    doc.table_row(["", "", "", "TOTAL", _money(total)], widths, aligns, bold=True, shade=True)
    doc.y -= 14
    if pay_line:
        doc.paragraph("Forma de pago: " + pay_line, 10, gap=6)
    if note:
        doc.paragraph(note, 9, gray=0.3, gap=6)
    doc.need(90)
    doc.y -= 50
    doc.line(MARGIN, doc.y, MARGIN + 220, doc.y, 0.6, 0.2)
    doc.y -= 4
    doc.paragraph(person, 10, bold=True, gap=1)
    if person_doc:
        doc.paragraph(f"C.C. {person_doc}", 10, gap=1)
    return doc.render()


def invoice_pdf(*, company: str, company_nit: str, client: str, client_nit: str, number: str, issued: date, due: Optional[date], event_name: str, concept: str, amount) -> bytes:
    """Documento de cobro sencillo generado por Orum para un evento (cuando no se adjunta la factura del sistema contable). No es una factura electrónica de la DIAN: lo dice en el pie."""
    doc = Doc(f"Factura {number}")
    doc.text(MARGIN, doc.y - 14, company, 14, bold=True)
    label = "DOCUMENTO DE COBRO"
    doc.text(PAGE_W - MARGIN - text_width(label, 13, True), doc.y - 14, label, 13, bold=True)
    doc.y -= 30
    doc.text(PAGE_W - MARGIN - text_width(f"No. {number}", 10), doc.y, f"No. {number}", 10, gray=0.3)
    if company_nit:
        doc.paragraph(f"NIT {company_nit}", 9, gray=0.3, gap=2)
    doc.line(MARGIN, doc.y - 4, PAGE_W - MARGIN, doc.y - 4, 0.8, 0.5)
    doc.y -= 18
    for label, value in (("Cliente", client), ("NIT", client_nit), ("Evento", event_name), ("Fecha de emisión", _dmy(issued)), ("Vence", _dmy(due))):
        if value:
            doc.need(16)
            doc.y -= 14
            doc.text(MARGIN, doc.y, label + ":", 10, bold=True)
            doc.text(MARGIN + 110, doc.y, str(value)[:90], 10)
    doc.y -= 18
    widths, aligns = [411, 100], ["l", "r"]
    doc.table_row(["Concepto", "Valor"], widths, aligns, bold=True, shade=True)
    doc.table_row([concept or f"Servicios del evento {event_name}", _money(amount)], widths, aligns)
    doc.table_row(["TOTAL", _money(amount)], widths, aligns, bold=True, shade=True)
    doc.y -= 20
    doc.paragraph("Documento interno de cobro generado por Orum. No reemplaza la factura electrónica de venta.", 8, gray=0.4)
    return doc.render()


# ------------------------------------------------------------------ gastos del evento y tablero de gerencia (docs/30, fase 4)
COST_CATEGORIES = (("equipos", "Alquiler de equipos"), ("transporte", "Transporte"), ("alimentacion", "Alimentación"), ("personal", "Personal externo"), ("materiales", "Materiales e impresos"),
                   ("otros", "Otros"))
COST_LABEL = dict(COST_CATEGORIES)


def cost_json(c, providers: dict) -> dict:
    p = providers.get(c.provider_id)
    return {"id": c.id, "category": c.category, "category_label": COST_LABEL.get(c.category, c.category), "provider": p.name if p else "", "description": c.description or "",
            "amount": f(c.amount), "cost_date": c.cost_date.isoformat(), "has_file": bool(c.file_key)}


def event_costs_json(db: Session, event_id: int) -> list:
    from app.models import EventCost, Provider
    rows = db.query(EventCost).filter(EventCost.event_id == event_id).order_by(EventCost.cost_date, EventCost.id).all()
    providers = {p.id: p for p in db.query(Provider).filter(Provider.id.in_({c.provider_id for c in rows if c.provider_id}))} if rows else {}
    return [cost_json(c, providers) for c in rows]


def legalization_total(db: Session, event_ids: list) -> dict:
    """{evento: total de su legalización APROBADA} (gastos sin archivar y no rechazados uno a uno)."""
    from app.models import EventExpense, EventLegalization
    if not event_ids:
        return {}
    rows = (db.query(EventExpense.event_id, func.coalesce(func.sum(EventExpense.amount), 0))
            .join(EventLegalization, EventLegalization.event_id == EventExpense.event_id)
            .filter(EventExpense.event_id.in_(event_ids), EventLegalization.status == "aprobada", EventExpense.archived_at.is_(None), EventExpense.approved.isnot(False))
            .group_by(EventExpense.event_id).all())
    return {e: pay_core.D(v) for e, v in rows}


def legalization_staff_total(db: Session, event_ids: list) -> dict:
    """{evento: lo que su legalización APROBADA trae en el rubro «Digitadores(as)»}. Sirve para no contar dos veces a los digitadores: si el evento ya tiene jornadas valoradas
    (app/pay_core.py), ese rubro de la legalización es el mismo pago visto desde el coordinador y no se suma (`management`)."""
    from app.models import EventExpense, EventLegalization
    if not event_ids:
        return {}
    rows = (db.query(EventExpense.event_id, func.coalesce(func.sum(EventExpense.amount), 0))
            .join(EventLegalization, EventLegalization.event_id == EventExpense.event_id)
            .filter(EventExpense.event_id.in_(event_ids), EventLegalization.status == "aprobada", EventExpense.archived_at.is_(None), EventExpense.approved.isnot(False), EventExpense.kind == "digitador")
            .group_by(EventExpense.event_id).all())
    return {e: pay_core.D(v) for e, v in rows}


def quoted_total(db: Session, event_ids: list) -> dict:
    """{evento: valor cotizado} = la última cotización aprobada de la oportunidad que originó el evento (si el evento salió del CRM). En pesos; otra moneda no se suma."""
    from app.models import CrmOpportunity, CrmQuote
    if not event_ids:
        return {}
    out: dict = {}
    rows = (db.query(CrmOpportunity.event_id, CrmQuote.total, CrmQuote.number, CrmQuote.version)
            .join(CrmQuote, CrmQuote.opportunity_id == CrmOpportunity.id)
            .filter(CrmOpportunity.event_id.in_(event_ids), CrmQuote.stage == "aprobada", CrmQuote.currency == "COP").order_by(CrmQuote.number, CrmQuote.version).all())
    for event_id, total, _n, _v in rows:
        out[event_id] = pay_core.D(total)          # la última (mayor número y versión) gana
    return out


def infra_by_event(db: Session, start: date, end: date) -> dict:
    """{evento: infraestructura que le toca} con el reparto que ya hace el panel de Gastos (app/infra_costs.py): lo variable según el CONSUMO medido de cada evento (ingresos por la puerta e
    inscripciones por formulario de ese mes) y lo fijo según sus días activos. No se mide nada aparte: sale de datos que ya están en la base, así que no cuesta nube."""
    from app import infra_costs
    try:
        if not infra_costs.table_ready(db):
            return {}
        data = infra_costs.summary(db, start.strftime("%Y-%m"), end.strftime("%Y-%m"))
    except Exception:  # noqa: BLE001 — el tablero se muestra aunque la infraestructura no se pueda calcular
        return {}
    return {r["event_id"]: pay_core.D(str(r["total"])) for r in data.get("events", [])}


def management(db: Session, start: date, end: date) -> dict:
    """Tablero de gerencia: por evento, lo cotizado, facturado y cobrado frente a lo que costó (digitadores, proveedores, legalizaciones e infraestructura), con utilidad y margen sobre lo
    facturado (o sobre lo cotizado si aún no se factura). Además el acumulado por cliente y por mes."""
    from app.models import EventCost
    events = (db.query(Event).filter(Event.archived_at.is_(None), Event.start_date.isnot(None), func.coalesce(Event.end_date, Event.start_date) >= start, Event.start_date <= end,
                                     ~Event.event_code.like("LOAD-%")).order_by(Event.start_date.desc(), Event.id.desc()).limit(500).all())
    ids = [e.id for e in events]
    tenants = {t.id: t.name for t in db.query(Tenant).filter(Tenant.id.in_({e.tenant_id for e in events}))} if events else {}
    invoices = db.query(EventInvoice).filter(EventInvoice.event_id.in_(ids), EventInvoice.voided_at.is_(None)).all() if ids else []
    got = collected_by_invoice(db, [i.id for i in invoices])
    invoiced, collected = {}, {}
    for inv in invoices:
        invoiced[inv.event_id] = invoiced.get(inv.event_id, Decimal(0)) + pay_core.D(inv.amount)
        collected[inv.event_id] = collected.get(inv.event_id, Decimal(0)) + got.get(inv.id, Decimal(0))
    staff = event_staff_cost(db, ids)
    prov = {e: pay_core.D(v) for e, v in db.query(EventCost.event_id, func.coalesce(func.sum(EventCost.amount), 0)).filter(EventCost.event_id.in_(ids)).group_by(EventCost.event_id)} if ids else {}
    leg, quoted, infra = legalization_total(db, ids), quoted_total(db, ids), infra_by_event(db, start, end)
    leg_staff = legalization_staff_total(db, ids)
    zero = Decimal(0)
    rows, by_client, by_month = [], {}, {}
    keys = ("quoted", "invoiced", "collected", "staff", "providers", "legalizations", "infra", "costs", "profit")
    for e in events:
        r = {"quoted": quoted.get(e.id, zero), "invoiced": invoiced.get(e.id, zero), "collected": collected.get(e.id, zero), "staff": staff.get(e.id, zero), "providers": prov.get(e.id, zero),
             "legalizations": leg.get(e.id, zero), "infra": infra.get(e.id, zero)}
        # 3-dic-2026: los digitadores no se cuentan dos veces. Si el evento ya tiene jornadas valoradas, el rubro «Digitadores(as)» de la legalización es ese mismo pago: no se suma (y se avisa).
        skipped = min(leg_staff.get(e.id, zero), r["legalizations"]) if r["staff"] > 0 else zero
        r["legalizations"] -= skipped
        r["costs"] = r["staff"] + r["providers"] + r["legalizations"] + r["infra"]
        income = r["invoiced"] if r["invoiced"] > 0 else r["quoted"]
        r["profit"] = income - r["costs"]
        margin = float((r["profit"] / income * 100).quantize(Decimal("0.1"))) if income > 0 else None
        client, month = tenants.get(e.tenant_id, ""), e.start_date.strftime("%Y-%m")
        for bucket, key in ((by_client, client), (by_month, month)):
            acc = bucket.setdefault(key, {k: zero for k in keys} | {"events": 0, "income": zero})
            for k in keys:
                acc[k] += r[k]
            acc["events"] += 1
            acc["income"] += income
        rows.append({"id": e.id, "name": e.name, "code": e.event_code, "client": client, "start": e.start_date.isoformat(), "status": e.status, "income_basis": "facturado" if r["invoiced"] > 0 else ("cotizado" if r["quoted"] > 0 else None),
                     "margin": margin, "leg_staff_skipped": f(skipped), **{k: f(v) for k, v in r.items()}})

    def flat(bucket: dict, label: str) -> list:
        out = []
        for key, acc in bucket.items():
            out.append({label: key, "events": acc["events"], "margin": float((acc["profit"] / acc["income"] * 100).quantize(Decimal("0.1"))) if acc["income"] > 0 else None, **{k: f(acc[k]) for k in keys}})
        return out
    totals = {k: round(sum(r[k] for r in rows), 2) for k in keys}
    income = sum((b["income"] for b in by_month.values()), zero)
    totals["margin"] = float((pay_core.D(str(totals["profit"])) / income * 100).quantize(Decimal("0.1"))) if income > 0 else None
    return {"from": start.isoformat(), "to": end.isoformat(), "events": rows, "totals": totals, "by_client": sorted(flat(by_client, "client"), key=lambda x: -x["profit"]),
            "by_month": sorted(flat(by_month, "month"), key=lambda x: x["month"])}
