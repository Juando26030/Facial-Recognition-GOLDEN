"""Módulo contable por evento y pago a digitadores (docs/30, fase 3; tablas de la 0176).

Contabilidad (rol `contabilidad`, principal o sumado) y administradores:
  GET  /api/accounting/events                          eventos del rango con facturado, cobrado, pendiente, vencido y costo de digitadores
  GET  /api/accounting/events/{id}                     detalle: facturas con sus cobros, reglas de pago, personal con su valor acordado y jornadas
  POST /api/accounting/events/{id}/invoices            registrar una factura (adjunta el PDF, o `generate=1` para que Orum arme el documento de cobro)
  PUT  /api/accounting/invoices/{id}                   corregir número, valor, fechas o concepto      POST …/void | …/unvoid    anular / recuperar
  GET  /api/accounting/invoices/{id}/file              el PDF
  POST /api/accounting/invoices/{id}/collections       registrar un cobro (parcial o total, con soporte opcional)      DELETE /api/accounting/collections/{id}
  PUT  /api/accounting/events/{id}/pay-settings        descuento por llegar tarde y valor de la hora extra del evento
  PUT  /api/accounting/events/{id}/rates/{staff_id}    valor acordado de un digitador en el evento (null = quitarlo)
  GET/POST /api/accounting/shift-types · PUT /api/accounting/shift-types/{id}      tipos de jornada y su valor
  GET  /api/accounting/staff                           directorio de digitadores: contacto, tarifa propia y datos de pago (cuenta SOLO con sus últimos 4 dígitos)
  PUT  /api/accounting/staff/{id}/payment              guardar tarifa y datos de pago (el número de cuenta y el documento se cifran)
  GET  /api/accounting/staff/{id}/payment/reveal       ver el número de cuenta completo para pagar (queda en la auditoría)
  GET  /api/accounting/payroll                         liquidación: por persona, sus jornadas del rango y lo que se le debe
  POST /api/accounting/payouts                         marcar jornadas como pagadas (fecha, nota y comprobante)      GET /api/accounting/payouts · …/{id}/file
  GET  /api/accounting/staff/{id}/cuenta-de-cobro.pdf  cuenta de cobro del digitador por sus jornadas (pendientes del rango, o las de un pago)

Coordinador del evento (y más), salvo la comercial pura:
  GET /api/events/{id}/staff-shifts                    personal, días del evento, tipos de jornada y lo marcado
  PUT /api/events/{id}/staff-shifts                    marcar la jornada de una persona en un día (tipo, cómo llegó, horas extra); sin tipo = quitarla

Nada consulta por su cuenta y los totales se calculan al abrir la pantalla. Sin datos personales en logs; los datos de pago nunca salen completos salvo en `reveal`."""
import logging
import os
import uuid
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import List, Optional, Union

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app import accounting as acc
from app import audit_actions, company, event_archive, notify_hooks, pay_core, reminders
from app.auth import get_event_for_staff, require_platform_role_or_any, require_role_excluding
from app.database import get_db
from app.models import (Event, EventCollection, EventCost, EventInvoice, EventPaySettings, EventStaffAttendance, EventStaffRate, EventStaffShift, PayShiftType, Provider, StaffPaymentInfo, StaffPayout, StaffUser,
                        Tenant)
from app.storage import get_storage, key_of
from app.timeutil import utcnow

log = logging.getLogger("golden.accounting")

router = APIRouter()
ACC = require_platform_role_or_any("admin", ("contabilidad",))
COORD = require_role_excluding("coordinador", ("comercial",))
MAX_MONEY = Decimal("999999999999.99")
MAX_FILE = 10 * 1024 * 1024
FILE_EXT = (".pdf", ".jpg", ".jpeg", ".png", ".webp")
Money = Optional[Union[str, float, int]]


def _json(data, status: int = 200) -> JSONResponse:
    return JSONResponse(data, status_code=status, headers={"Cache-Control": "no-store"})


def _money(raw, label: str, required: bool = False, positive: bool = False) -> Optional[Decimal]:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if required:
            raise HTTPException(status_code=400, detail=f"{label}: escribe un valor")
        return None
    try:
        v = pay_core.parse_money(raw)
        if not v.is_finite() or v < 0 or v > MAX_MONEY or (positive and v <= 0):
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        raise HTTPException(status_code=400, detail=f"{label}: escribe un número {'mayor que 0' if positive else 'mayor o igual a 0'}") from None
    return pay_core.money(v)


def _day(raw, label: str, required: bool = False) -> Optional[date]:
    if not raw:
        if required:
            raise HTTPException(status_code=400, detail=f"{label}: elige una fecha")
        return None
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{label}: la fecha no es válida") from None


def _text(raw, limit: int) -> Optional[str]:
    v = " ".join(str(raw or "").split())
    return v[:limit] or None


def _store(kind: str, ref_id: int, upload: Optional[UploadFile]) -> tuple:
    """Guarda el soporte y devuelve (clave, nombre). Sin archivo: (None, None)."""
    if upload is None or not upload.filename:
        return None, None
    ext = os.path.splitext(upload.filename)[1].lower()
    if ext not in FILE_EXT:
        raise HTTPException(status_code=400, detail="El soporte debe ser un PDF o una imagen (JPG, PNG o WEBP)")
    content = upload.file.read(MAX_FILE + 1)
    if len(content) > MAX_FILE:
        raise HTTPException(status_code=413, detail="El archivo pesa más de 10 MB")
    if not content:
        raise HTTPException(status_code=400, detail="El archivo está vacío")
    key = get_storage().put(key_of("contable", kind, ref_id, f"{uuid.uuid4().hex}{ext}"), content)
    return key, os.path.basename(upload.filename)[:150]


def _event(db: Session, event_id: int) -> Event:
    event = db.get(Event, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Ese evento no existe")
    return event


def _invoice(db: Session, invoice_id: int, lock: bool = False) -> EventInvoice:
    q = db.query(EventInvoice).filter(EventInvoice.id == invoice_id)
    inv = (q.with_for_update() if lock else q).first()
    if inv is None:
        raise HTTPException(status_code=404, detail="Esa factura no existe")
    return inv


def _payable(db: Session, staff_id: int) -> StaffUser:
    s = db.get(StaffUser, staff_id)
    if s is None or not acc.is_payable(s):
        raise HTTPException(status_code=404, detail="Esa persona no está en el directorio de digitadores")
    return s


# ------------------------------------------------------------------ eventos, facturas y cobros
@router.get("/accounting/events")
def list_events(desde: Optional[str] = None, hasta: Optional[str] = None, q: str = "", db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    today = acc.today()
    end = _day(hasta, "Hasta") or today + timedelta(days=60)
    start = _day(desde, "Desde") or today - timedelta(days=120)
    if start > end:
        raise HTTPException(status_code=400, detail="La fecha inicial es posterior a la final")
    rows = acc.events_summary(db, start, end, q)
    totals = {k: round(sum(r[k] for r in rows), 2) for k in ("invoiced", "collected", "pending", "overdue", "staff_cost")}
    return _json({"from": start.isoformat(), "to": end.isoformat(), "events": rows, "totals": totals})


def _detail(db: Session, event: Event) -> dict:
    invoices = db.query(EventInvoice).filter(EventInvoice.event_id == event.id).order_by(EventInvoice.issued_on, EventInvoice.id).all()
    cols: dict = {}
    for c in db.query(EventCollection).filter(EventCollection.event_id == event.id).order_by(EventCollection.paid_on, EventCollection.id):
        cols.setdefault(c.invoice_id, []).append(c)
    cfg = db.get(EventPaySettings, event.id)
    team = acc.event_team(db, event.id)
    shifts = db.query(EventStaffShift).filter(EventStaffShift.event_id == event.id).order_by(EventStaffShift.day, EventStaffShift.id).all()
    ctx = acc.pay_context(db, shifts)
    agreed = {r.staff_user_id: r.amount for r in db.query(EventStaffRate).filter(EventStaffRate.event_id == event.id)}
    own = {i.staff_user_id: i.own_rate for i in db.query(StaffPaymentInfo).filter(StaffPaymentInfo.staff_user_id.in_([s.id for s in team]))} if team else {}
    by_staff: dict = {}
    for s in shifts:
        by_staff.setdefault(s.staff_user_id, []).append(acc.shift_json(s, ctx))
    tenant = db.get(Tenant, event.tenant_id)
    inv_json = [acc.invoice_json(i, sum((c.amount for c in cols.get(i.id, [])), Decimal(0)), cols.get(i.id, [])) for i in invoices]
    live = [i for i in inv_json if not i["voided"]]
    return {
        "event": {"id": event.id, "name": event.name, "code": event.event_code, "client": tenant.name if tenant else "", "start": event.start_date.isoformat() if event.start_date else None,
                  "end": event.end_date.isoformat() if event.end_date else None, "status": event.status},
        "invoices": inv_json,
        "totals": {"invoiced": round(sum(i["amount"] for i in live), 2), "collected": round(sum(i["collected"] for i in live), 2), "pending": round(sum(i["pending"] for i in live), 2),
                   "staff_cost": round(sum(j["total"] for js in by_staff.values() for j in js), 2)},
        "pay_settings": {"late_mode": cfg.late_mode if cfg else "none", "late_value": acc.f(cfg.late_value) if cfg else 0.0, "extra_hour_value": acc.f(cfg.extra_hour_value) if cfg else 0.0},
        "team": [{"staff_id": s.id, "name": acc.staff_name(s), "username": s.username, "agreed": acc.f(agreed[s.id]) if s.id in agreed else None,
                  "own_rate": acc.f(own[s.id]) if own.get(s.id) is not None else None, "shifts": by_staff.get(s.id, []), "total": round(sum(j["total"] for j in by_staff.get(s.id, [])), 2)} for s in team],
        "collect_methods": list(acc.COLLECT_METHODS),
        "costs": acc.event_costs_json(db, event.id), "cost_categories": [list(c) for c in acc.COST_CATEGORIES],
    }


@router.get("/accounting/events/{event_id}")
def event_detail(event_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    return _json(_detail(db, _event(db, event_id)))


@router.post("/accounting/events/{event_id}/invoices")
def add_invoice(event_id: int, number: str = Form(...), amount: str = Form(...), issued_on: str = Form(...), due_on: str = Form(""), concept: str = Form(""), generate: str = Form(""),
                file: UploadFile = File(None), db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    event = _event(db, event_id)
    num = _text(number, 60)
    if not num:
        raise HTTPException(status_code=400, detail="Escribe el número de la factura")
    if db.query(EventInvoice.id).filter(EventInvoice.number == num, EventInvoice.voided_at.is_(None)).first():
        raise HTTPException(status_code=409, detail=f"Ya hay una factura con el número {num}")
    issued, due = _day(issued_on, "Fecha de emisión", required=True), _day(due_on, "Vencimiento")
    if due and due < issued:
        raise HTTPException(status_code=400, detail="El vencimiento no puede ser anterior a la emisión")
    make = generate in ("1", "true", "on")
    if not make and (file is None or not file.filename):
        raise HTTPException(status_code=400, detail="Adjunta el PDF de la factura o elige que Orum genere el documento de cobro")
    inv = EventInvoice(event_id=event.id, number=num, amount=_money(amount, "Valor", required=True, positive=True), issued_on=issued, due_on=due, concept=_text(concept, 300),
                       source="orum" if make else "adjunta", created_by_id=staff.id, created_at=utcnow())
    db.add(inv)
    db.flush()
    if not make:
        inv.file_key, inv.file_name = _store("facturas", inv.id, file)
    reminders.schedule_invoice(db, inv)
    audit_actions.record(db, staff, "create", "event_invoice", inv.id, num, f"evento {event.id}")
    notify_hooks.invoice_registered(db, event, num, staff)
    db.commit()
    return _json(_detail(db, event))


class InvoiceIn(BaseModel):
    number: Optional[str] = Field(None, max_length=60)
    amount: Money = None
    issued_on: Optional[str] = None
    due_on: Optional[str] = None
    concept: Optional[str] = Field(None, max_length=300)


@router.put("/accounting/invoices/{invoice_id}")
def edit_invoice(invoice_id: int, body: InvoiceIn, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    inv = _invoice(db, invoice_id, lock=True)
    if inv.voided_at is not None:
        raise HTTPException(status_code=400, detail="La factura está anulada: recupérala antes de cambiarla")
    sent = body.model_dump(exclude_unset=True)
    if "number" in sent:
        num = _text(body.number, 60)
        if not num:
            raise HTTPException(status_code=400, detail="Escribe el número de la factura")
        if db.query(EventInvoice.id).filter(EventInvoice.number == num, EventInvoice.voided_at.is_(None), EventInvoice.id != inv.id).first():
            raise HTTPException(status_code=409, detail=f"Ya hay una factura con el número {num}")
        inv.number = num
    if "amount" in sent:
        inv.amount = _money(body.amount, "Valor", required=True, positive=True)
    if "issued_on" in sent:
        inv.issued_on = _day(body.issued_on, "Fecha de emisión", required=True)
    if "due_on" in sent:
        inv.due_on = _day(body.due_on, "Vencimiento")
        inv.overdue_notified_at = None
    if inv.due_on and inv.due_on < inv.issued_on:
        raise HTTPException(status_code=400, detail="El vencimiento no puede ser anterior a la emisión")
    if "concept" in sent:
        inv.concept = _text(body.concept, 300)
    reminders.schedule_invoice(db, inv)
    audit_actions.record(db, staff, "update", "event_invoice", inv.id, inv.number, f"evento {inv.event_id}")
    db.commit()
    return _json(_detail(db, _event(db, inv.event_id)))


@router.post("/accounting/invoices/{invoice_id}/void")
def void_invoice(invoice_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    return _void(db, staff, invoice_id, "void")


@router.post("/accounting/invoices/{invoice_id}/unvoid")
def unvoid_invoice(invoice_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    return _void(db, staff, invoice_id, "unvoid")


def _void(db: Session, staff: StaffUser, invoice_id: int, action: str):
    inv = _invoice(db, invoice_id, lock=True)
    if action == "void":
        if db.query(EventCollection.id).filter(EventCollection.invoice_id == inv.id).first():
            raise HTTPException(status_code=400, detail="La factura tiene cobros registrados: quítalos antes de anularla")
        inv.voided_at = inv.voided_at or utcnow()
    else:
        if db.query(EventInvoice.id).filter(EventInvoice.number == inv.number, EventInvoice.voided_at.is_(None), EventInvoice.id != inv.id).first():
            raise HTTPException(status_code=409, detail=f"Ya hay otra factura vigente con el número {inv.number}")
        inv.voided_at = None
        reminders.schedule_invoice(db, inv)
    audit_actions.record(db, staff, "archive" if action == "void" else "restore", "event_invoice", inv.id, inv.number, f"evento {inv.event_id}")
    db.commit()
    return _json(_detail(db, _event(db, inv.event_id)))


def _invoice_designed(db: Session, inv: EventInvoice, event: Event, client: str, client_nit: str) -> Optional[bytes]:
    """El documento de cobro con la plantilla «Factura» del diseñador de PDF del CRM (la predeterminada, o la primera). None = no hay plantilla con diseño: sale el formato sencillo."""
    try:
        from app.crm import doc_assets, quote_layout
        from app.crm import quotes as crm_quotes
        default = crm_quotes.default_template(db, "invoice")
        tpl = crm_quotes.serialize_template(default) if default else next(iter(crm_quotes.list_templates(db, "invoice")), None)
        if not tpl or not tpl.get("layout"):
            return None
        quote = None
        if inv.quote_id:
            try:
                quote = crm_quotes.quote_detail(db, crm_quotes.get_quote(db, inv.quote_id))
            except Exception:  # noqa: BLE001 — la cotización pudo borrarse: la factura sale con su concepto
                quote = None
        collected = acc.collected_by_invoice(db, [inv.id]).get(inv.id, 0)
        data = {"number": inv.number, "client": client, "client_nit": client_nit, "event_name": event.name, "concept": inv.concept or "", "issued_on": inv.issued_on.isoformat() if inv.issued_on else "",
                "due_on": inv.due_on.isoformat() if inv.due_on else "", "amount": inv.amount, "state": pay_core.invoice_state(inv.amount, collected, inv.due_on, acc.today(), inv.voided_at is not None)}
        doc = quote_layout.invoice_doc(data, quote)
        today = utcnow().date().isoformat()
        images = doc_assets.product_images(db, [ln.get("product_id") for ln in doc["lines"]])
        return quote_layout.render(tpl["layout"], doc, get_storage().get, images, today, quote_layout.invoice_context(data, quote, today))
    except Exception:  # noqa: BLE001 — una plantilla dañada no deja a contabilidad sin documento
        log.error("documento de cobro con plantilla: no se pudo armar; sale el sencillo (factura %s)", inv.id, exc_info=True)
        return None


@router.get("/accounting/invoices/{invoice_id}/file")
def invoice_file(invoice_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    inv = _invoice(db, invoice_id)
    if inv.source == "orum":
        event = _event(db, inv.event_id)
        tenant = db.get(Tenant, event.tenant_id)
        client_nit = getattr(tenant, "nit", None) or ""
        pdf = _invoice_designed(db, inv, event, tenant.name if tenant else "", client_nit) or acc.invoice_pdf(
            company=company.get("COMPANY_NAME"), company_nit=company.get("COMPANY_NIT"), client=tenant.name if tenant else "", client_nit=client_nit,
            number=inv.number, issued=inv.issued_on, due=inv.due_on, event_name=event.name, concept=inv.concept or "", amount=inv.amount)
        return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="documento-de-cobro-{inv.id}.pdf"', "Cache-Control": "no-store"})
    if not inv.file_key:
        raise HTTPException(status_code=404, detail="Esta factura no tiene archivo")
    return get_storage().response(inv.file_key, filename=inv.file_name or f"factura-{inv.id}.pdf", headers={"Cache-Control": "no-store"})


@router.post("/accounting/invoices/{invoice_id}/collections")
def add_collection(invoice_id: int, paid_on: str = Form(...), amount: str = Form(...), method: str = Form(""), note: str = Form(""), file: UploadFile = File(None),
                   db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    inv = _invoice(db, invoice_id, lock=True)          # el candado evita que dos cobros simultáneos pasen el saldo
    if inv.voided_at is not None:
        raise HTTPException(status_code=400, detail="La factura está anulada")
    value = _money(amount, "Valor del cobro", required=True, positive=True)
    got = sum((c.amount for c in db.query(EventCollection).filter(EventCollection.invoice_id == inv.id)), Decimal(0))
    if got + value > inv.amount:
        raise HTTPException(status_code=400, detail="El cobro supera el saldo pendiente de la factura")
    m = _text(method, 40)
    if m and m not in acc.COLLECT_METHODS:
        raise HTTPException(status_code=400, detail="Elige un medio de pago de la lista")
    col = EventCollection(invoice_id=inv.id, event_id=inv.event_id, paid_on=_day(paid_on, "Fecha del cobro", required=True), amount=value, method=m, note=_text(note, 300),
                          created_by_id=staff.id, created_at=utcnow())
    db.add(col)
    db.flush()
    col.file_key, col.file_name = _store("cobros", col.id, file)
    event = _event(db, inv.event_id)
    audit_actions.record(db, staff, "create", "event_collection", col.id, inv.number, f"evento {inv.event_id}")
    notify_hooks.invoice_collected(db, event, inv.number, got + value >= inv.amount, staff)
    db.commit()
    return _json(_detail(db, event))


@router.delete("/accounting/collections/{collection_id}")
def delete_collection(collection_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    col = db.get(EventCollection, collection_id)
    if col is None:
        raise HTTPException(status_code=404, detail="Ese cobro no existe")
    event, key = _event(db, col.event_id), col.file_key
    audit_actions.record(db, staff, "delete", "event_collection", col.id, None, f"evento {col.event_id}")
    db.delete(col)
    db.commit()
    if key:
        try:
            get_storage().delete(key)
        except Exception:  # noqa: BLE001 — el cobro ya se quitó; un soporte huérfano no debe dar error al usuario
            pass
    return _json(_detail(db, event))


@router.get("/accounting/collections/{collection_id}/file")
def collection_file(collection_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    col = db.get(EventCollection, collection_id)
    if col is None or not col.file_key:
        raise HTTPException(status_code=404, detail="Ese cobro no tiene soporte")
    return get_storage().response(col.file_key, filename=col.file_name or f"cobro-{col.id}", headers={"Cache-Control": "no-store"})


# ------------------------------------------------------------------ gastos del evento con proveedores y tablero de gerencia (docs/30, fase 4)
def _provider(db: Session, name: Optional[str]) -> Optional[Provider]:
    """El proveedor con ese nombre (sin distinguir mayúsculas); si no existe, se crea. Vacío = sin proveedor."""
    clean = _text(name, 200)
    if not clean:
        return None
    p = db.query(Provider).filter(Provider.name.ilike(clean.replace("%", "").replace("_", " "))).order_by(Provider.id).first()
    if p is None:
        p = Provider(name=clean, created_at=utcnow())
        db.add(p)
        db.flush()
    elif p.archived_at is not None:
        p.archived_at = None
    return p


@router.get("/accounting/providers")
def list_providers(db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    rows = db.query(Provider).filter(Provider.archived_at.is_(None)).order_by(Provider.name).limit(2000).all()
    return _json({"providers": [{"id": p.id, "name": p.name, "tax_id": p.tax_id or "", "phone": p.phone or "", "email": p.email or ""} for p in rows]})


class ProviderIn(BaseModel):
    name: Optional[str] = Field(None, max_length=200)
    tax_id: Optional[str] = Field(None, max_length=40)
    phone: Optional[str] = Field(None, max_length=40)
    email: Optional[str] = Field(None, max_length=200)
    archived: Optional[bool] = None


@router.put("/accounting/providers/{provider_id}")
def edit_provider(provider_id: int, body: ProviderIn, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    p = db.get(Provider, provider_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Ese proveedor no existe")
    sent = body.model_dump(exclude_unset=True)
    if "name" in sent:
        name = _text(body.name, 200)
        if not name:
            raise HTTPException(status_code=400, detail="Escribe el nombre del proveedor")
        p.name = name
    for field, limit in (("tax_id", 40), ("phone", 40), ("email", 200)):
        if field in sent:
            setattr(p, field, _text(getattr(body, field), limit))
    if body.archived is not None:
        p.archived_at = utcnow() if body.archived else None
    audit_actions.record(db, staff, "update", "provider", p.id, p.name, None)
    db.commit()
    return list_providers(db, staff)


@router.post("/accounting/events/{event_id}/costs")
def add_cost(event_id: int, category: str = Form("otros"), provider: str = Form(""), description: str = Form(""), amount: str = Form(...), cost_date: str = Form(...),
             file: UploadFile = File(None), db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    event = _event(db, event_id)
    if category not in acc.COST_LABEL:
        raise HTTPException(status_code=400, detail="Elige el tipo de gasto de la lista")
    prov = _provider(db, provider)
    cost = EventCost(event_id=event.id, category=category, provider_id=prov.id if prov else None, description=_text(description, 300),
                     amount=_money(amount, "Valor", required=True, positive=True), cost_date=_day(cost_date, "Fecha", required=True), created_by_id=staff.id, created_at=utcnow())
    db.add(cost)
    db.flush()
    cost.file_key, cost.file_name = _store("gastos", cost.id, file)
    audit_actions.record(db, staff, "create", "event_cost", cost.id, None, f"evento {event.id}")
    db.commit()
    return _json(_detail(db, event))


@router.delete("/accounting/costs/{cost_id}")
def delete_cost(cost_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    cost = db.get(EventCost, cost_id)
    if cost is None:
        raise HTTPException(status_code=404, detail="Ese gasto no existe")
    event, key = _event(db, cost.event_id), cost.file_key
    audit_actions.record(db, staff, "delete", "event_cost", cost.id, None, f"evento {cost.event_id}")
    db.delete(cost)
    db.commit()
    if key:
        try:
            get_storage().delete(key)
        except Exception:  # noqa: BLE001
            pass
    return _json(_detail(db, event))


@router.get("/accounting/costs/{cost_id}/file")
def cost_file(cost_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    cost = db.get(EventCost, cost_id)
    if cost is None or not cost.file_key:
        raise HTTPException(status_code=404, detail="Ese gasto no tiene soporte")
    return get_storage().response(cost.file_key, filename=cost.file_name or f"gasto-{cost.id}", headers={"Cache-Control": "no-store"})


@router.get("/accounting/management")
def management(desde: Optional[str] = None, hasta: Optional[str] = None, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    """Tablero de gerencia: cotizado, facturado y cobrado frente a los gastos de cada evento (digitadores, proveedores, legalizaciones aprobadas e infraestructura), con utilidad y margen."""
    today = acc.today()
    end = _day(hasta, "Hasta") or today
    start = _day(desde, "Desde") or (today.replace(day=1) - timedelta(days=150)).replace(day=1)
    if start > end:
        raise HTTPException(status_code=400, detail="La fecha inicial es posterior a la final")
    if (end - start).days > 800:
        raise HTTPException(status_code=400, detail="Elige un rango de máximo dos años")
    return _json(acc.management(db, start, end))


# ------------------------------------------------------------------ reglas de pago del evento
class PaySettingsIn(BaseModel):
    late_mode: str = "none"
    late_value: Money = None
    extra_hour_value: Money = None


@router.put("/accounting/events/{event_id}/pay-settings")
def save_pay_settings(event_id: int, body: PaySettingsIn, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    event = _event(db, event_id)
    if body.late_mode not in pay_core.LATE_MODES:
        raise HTTPException(status_code=400, detail="El descuento por llegar tarde debe ser: no descuenta, valor fijo o porcentaje")
    late = _money(body.late_value, "Descuento por llegar tarde") or Decimal(0)
    if body.late_mode == "percent" and late > 100:
        raise HTTPException(status_code=400, detail="El porcentaje de descuento no puede pasar de 100")
    cfg = db.get(EventPaySettings, event.id)
    if cfg is None:
        cfg = EventPaySettings(event_id=event.id)
        db.add(cfg)
    cfg.late_mode, cfg.late_value = body.late_mode, (late if body.late_mode != "none" else Decimal(0))
    cfg.extra_hour_value = _money(body.extra_hour_value, "Valor de la hora extra") or Decimal(0)
    audit_actions.record(db, staff, "update", "event_pay_settings", event.id, None, f"evento {event.id}")
    db.commit()
    return _json(_detail(db, event))


class RateIn(BaseModel):
    amount: Money = None


@router.put("/accounting/events/{event_id}/rates/{staff_id}")
def save_rate(event_id: int, staff_id: int, body: RateIn, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    event = _event(db, event_id)
    if staff_id not in {s.id for s in acc.event_team(db, event.id)}:
        raise HTTPException(status_code=404, detail="Esa persona no está en el personal de este evento")
    value = _money(body.amount, "Valor acordado")
    row = db.query(EventStaffRate).filter_by(event_id=event.id, staff_user_id=staff_id).first()
    if value is None or value == 0:
        if row is not None:
            db.delete(row)
    elif row is None:
        db.add(EventStaffRate(event_id=event.id, staff_user_id=staff_id, amount=value))
    else:
        row.amount = value
    audit_actions.record(db, staff, "update", "event_staff_rate", staff_id, None, f"evento {event.id}")
    db.commit()
    return _json(_detail(db, event))


# ------------------------------------------------------------------ tipos de jornada
class ShiftTypeIn(BaseModel):
    name: Optional[str] = Field(None, max_length=60)
    amount: Money = None
    factor: Money = None
    active: Optional[bool] = None


def _factor(raw) -> Decimal:
    v = _money(raw, "Parte de la jornada")
    if v is None or v <= 0 or v > 3:
        raise HTTPException(status_code=400, detail="La parte de la jornada va entre 0,1 y 3 (1 = completa; 0,5 = media)")
    return v


@router.get("/accounting/shift-types")
def get_shift_types(db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    rows = acc.shift_types(db)
    db.commit()
    return _json({"types": [acc.type_json(t) for t in rows]})


@router.post("/accounting/shift-types")
def add_shift_type(body: ShiftTypeIn, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    name = _text(body.name, 60)
    if not name:
        raise HTTPException(status_code=400, detail="Escribe el nombre del tipo de jornada")
    rows = acc.shift_types(db)
    if any(t.name.lower() == name.lower() for t in rows):
        raise HTTPException(status_code=409, detail="Ya hay un tipo de jornada con ese nombre")
    db.add(PayShiftType(name=name, amount=_money(body.amount, "Valor") or Decimal(0), factor=_factor(body.factor) if body.factor not in (None, "") else Decimal(1), active=True, position=len(rows)))
    audit_actions.record(db, staff, "create", "pay_shift_type", 0, name, None)
    db.commit()
    return _json({"types": [acc.type_json(t) for t in acc.shift_types(db)]})


@router.put("/accounting/shift-types/{type_id}")
def edit_shift_type(type_id: int, body: ShiftTypeIn, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    t = db.get(PayShiftType, type_id)
    if t is None:
        raise HTTPException(status_code=404, detail="Ese tipo de jornada no existe")
    sent = body.model_dump(exclude_unset=True)
    if "name" in sent:
        name = _text(body.name, 60)
        if not name:
            raise HTTPException(status_code=400, detail="Escribe el nombre del tipo de jornada")
        if db.query(PayShiftType.id).filter(PayShiftType.id != t.id, PayShiftType.name.ilike(name)).first():
            raise HTTPException(status_code=409, detail="Ya hay un tipo de jornada con ese nombre")
        t.name = name
    if "amount" in sent:
        t.amount = _money(body.amount, "Valor") or Decimal(0)
    if "factor" in sent:
        t.factor = _factor(body.factor)
    if "active" in sent and body.active is not None:
        t.active = bool(body.active)
    audit_actions.record(db, staff, "update", "pay_shift_type", t.id, t.name, None)
    db.commit()
    return _json({"types": [acc.type_json(x) for x in acc.shift_types(db)]})


# ------------------------------------------------------------------ directorio de digitadores y datos de pago
def _info_json(s: StaffUser, i: Optional[StaffPaymentInfo], owed: float = 0.0) -> dict:
    return {"staff_id": s.id, "name": acc.staff_name(s), "username": s.username, "archived": s.archived_at is not None, "phone": (i.contact_phone if i and i.contact_phone else s.phone) or "",
            "email": (i.contact_email if i and i.contact_email else s.email) or "", "own_rate": acc.f(i.own_rate) if i and i.own_rate is not None else None,
            "holder_name": (i.holder_name if i else "") or "", "method": (i.method if i else "") or "", "bank": (i.bank if i else "") or "", "account_type": (i.account_type if i else "") or "",
            "account_last4": (i.account_last4 if i else "") or "", "has_doc": bool(i and i.doc_enc), "owed": owed}


@router.get("/accounting/staff")
def staff_directory(q: str = "", db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    """Digitadores y coordinadores temporales con cuenta propia. Los archivados salen solo si tienen jornadas o datos de pago (siguen cobrando lo que trabajaron)."""
    with_history = {r[0] for r in db.query(EventStaffShift.staff_user_id).distinct()} | {r[0] for r in db.query(StaffPaymentInfo.staff_user_id)}
    query = db.query(StaffUser).filter(or_(StaffUser.role == "digitador", StaffUser.event_only.is_(True)), StaffUser.client_temp.isnot(True), StaffUser.shared_account.isnot(True))
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(StaffUser.full_name.ilike(like), StaffUser.username.ilike(like)))
    people = [s for s in query.order_by(StaffUser.full_name, StaffUser.username).limit(1000).all() if s.archived_at is None or s.id in with_history]
    info = {i.staff_user_id: i for i in db.query(StaffPaymentInfo).filter(StaffPaymentInfo.staff_user_id.in_([s.id for s in people]))} if people else {}
    owed = {r["staff_id"]: r["owed"] for r in acc.payroll(db, None, None)}
    return _json({"staff": [_info_json(s, info.get(s.id), owed.get(s.id, 0.0)) for s in people], "methods": list(acc.METHODS)})


class PaymentIn(BaseModel):
    own_rate: Money = None
    holder_name: Optional[str] = Field(None, max_length=200)
    method: Optional[str] = Field(None, max_length=20)
    bank: Optional[str] = Field(None, max_length=80)
    account_type: Optional[str] = Field(None, max_length=20)
    account_number: Optional[str] = Field(None, max_length=40)      # vacío = no cambiarlo; "-" = borrarlo
    doc_number: Optional[str] = Field(None, max_length=40)
    contact_phone: Optional[str] = Field(None, max_length=40)
    contact_email: Optional[str] = Field(None, max_length=200)


@router.put("/accounting/staff/{staff_id}/payment")
def save_payment(staff_id: int, body: PaymentIn, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    target = _payable(db, staff_id)
    i = db.get(StaffPaymentInfo, target.id)
    if i is None:
        i = StaffPaymentInfo(staff_user_id=target.id)
        db.add(i)
    sent = body.model_dump(exclude_unset=True)
    if "own_rate" in sent:
        i.own_rate = _money(body.own_rate, "Tarifa propia")
    if "method" in sent:
        m = (body.method or "").strip().lower() or None
        if m and m not in acc.METHODS:
            raise HTTPException(status_code=400, detail="La forma de pago debe ser banco, Nequi, Daviplata o efectivo")
        i.method = m
    if "account_type" in sent:
        t = (body.account_type or "").strip().lower() or None
        if t and t not in ("ahorros", "corriente"):
            raise HTTPException(status_code=400, detail="El tipo de cuenta debe ser ahorros o corriente")
        i.account_type = t
    for field, limit in (("holder_name", 200), ("bank", 80), ("contact_phone", 40), ("contact_email", 200)):
        if field in sent:
            setattr(i, field, _text(getattr(body, field), limit))
    for field, enc in (("account_number", "account_enc"), ("doc_number", "doc_enc")):
        raw = (getattr(body, field) or "").strip()
        if not raw:
            continue                                   # vacío: se deja como estaba (la pantalla nunca recibe el número, así que no puede reenviarlo)
        if raw == "-":
            setattr(i, enc, None)
            if field == "account_number":
                i.account_last4 = None
            continue
        clean = "".join(ch for ch in raw if ch.isalnum())
        if len(clean) < 5:
            raise HTTPException(status_code=400, detail="El número está incompleto")
        setattr(i, enc, clean)
        if field == "account_number":
            i.account_last4 = pay_core.mask_account(clean)
    i.updated_by_id, i.updated_at = staff.id, utcnow()
    audit_actions.record(db, staff, "update", "staff_payment_info", target.id, None, "datos de pago actualizados")          # sin nombre ni número
    db.commit()
    return _json(_info_json(target, i))


@router.get("/accounting/staff/{staff_id}/payment/reveal")
def reveal_payment(staff_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    target = _payable(db, staff_id)
    i = db.get(StaffPaymentInfo, target.id)
    if i is None or not (i.account_enc or i.doc_enc):
        raise HTTPException(status_code=404, detail="Esta persona no tiene datos de pago guardados")
    audit_actions.record(db, staff, "view", "staff_payment_info", target.id, None, "vio el número de cuenta completo")
    db.commit()
    return _json({"account_number": i.account_enc or "", "doc_number": i.doc_enc or ""})


# ------------------------------------------------------------------ liquidación y pagos
@router.get("/accounting/payroll")
def get_payroll(desde: Optional[str] = None, hasta: Optional[str] = None, event_id: Optional[int] = None, pagadas: bool = False, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    rows = acc.payroll(db, _day(desde, "Desde"), _day(hasta, "Hasta"), event_id, include_paid=pagadas)
    return _json({"people": rows, "total_owed": round(sum(r["owed"] for r in rows), 2), "total_paid": round(sum(r["paid"] for r in rows), 2)})


@router.post("/accounting/payouts")
def add_payout(staff_id: int = Form(...), shift_ids: str = Form(...), paid_on: str = Form(...), note: str = Form(""), file: UploadFile = File(None),
               db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    target = _payable(db, staff_id)
    try:
        ids = sorted({int(x) for x in shift_ids.split(",") if x.strip()})
    except ValueError:
        raise HTTPException(status_code=400, detail="La lista de jornadas no es válida") from None
    if not ids or len(ids) > 500:
        raise HTTPException(status_code=400, detail="Elige las jornadas que estás pagando (máximo 500 a la vez)")
    shifts = db.query(EventStaffShift).filter(EventStaffShift.id.in_(ids), EventStaffShift.staff_user_id == target.id).order_by(EventStaffShift.id).with_for_update().all()
    if len(shifts) != len(ids):
        raise HTTPException(status_code=400, detail="Alguna jornada no es de esta persona o ya no existe: vuelve a cargar la liquidación")
    if any(s.payout_id is not None for s in shifts):
        raise HTTPException(status_code=409, detail="Alguna de esas jornadas ya estaba pagada: vuelve a cargar la liquidación")
    ctx = acc.pay_context(db, shifts)
    values = {s.id: acc.value_shift(s, ctx)["total"] for s in shifts}
    total = sum(values.values(), Decimal(0))
    if total <= 0:
        raise HTTPException(status_code=400, detail="Esas jornadas suman cero: revisa los valores de los tipos de jornada o las tarifas")
    pay = StaffPayout(staff_user_id=target.id, amount=total, paid_on=_day(paid_on, "Fecha del pago", required=True), note=_text(note, 300), created_by_id=staff.id, created_at=utcnow())
    db.add(pay)
    db.flush()
    pay.file_key, pay.file_name = _store("pagos", pay.id, file)
    for s in shifts:
        s.payout_id, s.paid_amount = pay.id, values[s.id]          # el valor queda congelado: cambiar una tarifa después no mueve lo ya pagado
    audit_actions.record(db, staff, "create", "staff_payout", pay.id, None, f"{len(shifts)} jornada(s) pagada(s)")
    notify_hooks.payout_done(db, target.id, staff)
    db.commit()
    return _json({"result": "OK", "payout_id": pay.id, "amount": acc.f(total), "shifts": len(shifts)})


@router.get("/accounting/payouts")
def list_payouts(desde: Optional[str] = None, hasta: Optional[str] = None, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    q = db.query(StaffPayout)
    start, end = _day(desde, "Desde"), _day(hasta, "Hasta")
    if start:
        q = q.filter(StaffPayout.paid_on >= start)
    if end:
        q = q.filter(StaffPayout.paid_on <= end)
    rows = q.order_by(StaffPayout.paid_on.desc(), StaffPayout.id.desc()).limit(500).all()
    people = {s.id: s for s in db.query(StaffUser).filter(StaffUser.id.in_({p.staff_user_id for p in rows}))} if rows else {}
    return _json({"payouts": [{"id": p.id, "staff_id": p.staff_user_id, "name": acc.staff_name(people.get(p.staff_user_id)), "amount": acc.f(p.amount), "paid_on": p.paid_on.isoformat(),
                               "note": p.note or "", "has_file": bool(p.file_key)} for p in rows], "total": round(sum(acc.f(p.amount) for p in rows), 2)})


@router.post("/accounting/payouts/{payout_id}/undo")
def undo_payout(payout_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    """Deshacer un pago marcado por error: sus jornadas vuelven a «por pagar»."""
    pay = db.get(StaffPayout, payout_id)
    if pay is None:
        raise HTTPException(status_code=404, detail="Ese pago no existe")
    key = pay.file_key
    db.query(EventStaffShift).filter(EventStaffShift.payout_id == pay.id).update({"payout_id": None, "paid_amount": None}, synchronize_session=False)
    audit_actions.record(db, staff, "delete", "staff_payout", pay.id, None, "pago deshecho")
    db.delete(pay)
    db.commit()
    if key:
        try:
            get_storage().delete(key)
        except Exception:  # noqa: BLE001
            pass
    return _json({"result": "OK"})


@router.get("/accounting/payouts/{payout_id}/file")
def payout_file(payout_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    pay = db.get(StaffPayout, payout_id)
    if pay is None or not pay.file_key:
        raise HTTPException(status_code=404, detail="Ese pago no tiene comprobante")
    return get_storage().response(pay.file_key, filename=pay.file_name or f"pago-{pay.id}", headers={"Cache-Control": "no-store"})


@router.get("/accounting/staff/{staff_id}/cuenta-de-cobro.pdf")
def cuenta_de_cobro(staff_id: int, desde: Optional[str] = None, hasta: Optional[str] = None, payout_id: Optional[int] = None, event_id: Optional[int] = None,
                    db: Session = Depends(get_db), staff: StaffUser = Depends(ACC)):
    target = _payable(db, staff_id)
    q = db.query(EventStaffShift).filter(EventStaffShift.staff_user_id == target.id, EventStaffShift.status != "absent")
    if payout_id:
        q = q.filter(EventStaffShift.payout_id == payout_id)
    else:
        q = q.filter(EventStaffShift.payout_id.is_(None))
        start, end = _day(desde, "Desde"), _day(hasta, "Hasta")
        if start:
            q = q.filter(EventStaffShift.day >= start)
        if end:
            q = q.filter(EventStaffShift.day <= end)
        if event_id:
            q = q.filter(EventStaffShift.event_id == event_id)
    shifts = q.order_by(EventStaffShift.day, EventStaffShift.id).limit(500).all()
    if not shifts:
        raise HTTPException(status_code=404, detail="No hay jornadas para esa cuenta de cobro")
    ctx = acc.pay_context(db, shifts)
    events = {e.id: e for e in db.query(Event).filter(Event.id.in_({s.event_id for s in shifts}))}
    rows, total = [], Decimal(0)
    for s in shifts:
        j = acc.shift_json(s, ctx, events)
        bits = [acc.STATUS_LABEL.get(s.status, "")] + ([f"{j['extra_hours']:g} h extra"] if j["extra_hours"] else []) + (["con descuento"] if j["discount"] else [])
        rows.append((s.day.strftime("%d/%m/%Y"), j.get("event_name", ""), j["type_name"], ", ".join(b for b in bits if b), j["total"]))
        total += pay_core.D(str(j["total"]))
    i = db.get(StaffPaymentInfo, target.id)
    pay_line = ""
    if i and i.method:
        label = {"banco": i.bank or "Banco", "nequi": "Nequi", "daviplata": "Daviplata", "efectivo": "Efectivo"}[i.method]
        pay_line = label + (f", cuenta {'de ' + i.account_type + ' ' if i.account_type else ''}terminada en {i.account_last4}" if i.account_last4 else "")
    doc = (i.doc_enc if i and i.doc_enc else (target.username if target.username.isdigit() else ""))
    number = f"{target.id}-{(payout_id or 0)}-{shifts[-1].day.strftime('%Y%m%d')}"
    pdf = acc.cuenta_de_cobro_pdf(company=company.get("COMPANY_NAME"), company_nit=company.get("COMPANY_NIT"), person=(i.holder_name if i and i.holder_name else acc.staff_name(target)),
                                  person_doc=doc, city="Bogotá D.C.", rows=rows, total=total, pay_line=pay_line, number=number, on=acc.today())
    audit_actions.record(db, staff, "export", "cuenta_de_cobro", target.id, None, f"{len(shifts)} jornada(s)")
    db.commit()
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="cuenta-de-cobro-{number}.pdf"', "Cache-Control": "no-store"})


# ------------------------------------------------------------------ jornadas: las marca el coordinador en «Usuarios del evento»
class ShiftIn(BaseModel):
    staff_id: int
    day: str
    shift_type_id: Optional[int] = None
    status: str = "on_time"
    extra_hours: Money = None
    note: Optional[str] = Field(None, max_length=300)


class ShiftBulkIn(BaseModel):
    day: str
    shift_type_id: int
    staff_ids: List[int] = Field(default_factory=list, max_length=500)


def _shifts_payload(db: Session, event: Event) -> dict:
    team = acc.event_team(db, event.id)
    shifts = db.query(EventStaffShift).filter(EventStaffShift.event_id == event.id).all()
    marks = {m.staff_user_id: m.status for m in db.query(EventStaffAttendance).filter(EventStaffAttendance.event_id == event.id)}
    types = acc.shift_types(db, only_active=True)
    names = {t.id: t.name for t in db.query(PayShiftType).all()}
    return {"days": [d.isoformat() for d in acc.event_days(event, [s.day for s in shifts])],
            "types": [{"id": t.id, "name": t.name} for t in types],                                 # sin valores: el coordinador marca, no ve tarifas
            "team": [{"staff_id": s.id, "name": acc.staff_name(s), "username": s.username, "attendance": marks.get(s.id)} for s in team],
            "shifts": [{"staff_id": s.staff_user_id, "day": s.day.isoformat(), "shift_type_id": s.shift_type_id, "type_name": names.get(s.shift_type_id, "Sin tipo"), "status": s.status,
                        "extra_hours": acc.f(s.extra_hours), "note": s.note or "", "paid": s.payout_id is not None} for s in shifts]}


@router.get("/events/{event_id}/staff-shifts")
def get_shifts(event_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = get_event_for_staff(event_id, db, staff)
    data = _shifts_payload(db, event)
    db.commit()          # la primera vez crea los tipos de jornada por defecto
    return _json(data)


def _set_shift(db: Session, event: Event, staff: StaffUser, team_ids: set, type_ids: set, staff_id: int, day: date, type_id: Optional[int], status: str, extra, note) -> None:
    if staff_id not in team_ids:
        raise HTTPException(status_code=404, detail="Esa persona no está en el personal de este evento")
    row = db.query(EventStaffShift).filter_by(event_id=event.id, staff_user_id=staff_id, day=day).with_for_update().first()
    if row is not None and row.payout_id is not None:
        raise HTTPException(status_code=409, detail="Esa jornada ya fue pagada y no se puede cambiar. Si hay un error, avisa a contabilidad.")
    if type_id is None:
        if row is not None:
            db.delete(row)
        return
    if type_id not in type_ids:
        raise HTTPException(status_code=400, detail="Elige un tipo de jornada de la lista")
    if row is None:
        row = EventStaffShift(event_id=event.id, staff_user_id=staff_id, day=day)
        db.add(row)
    row.shift_type_id, row.status, row.extra_hours, row.note = type_id, status, extra, note
    row.marked_by_id, row.marked_at = staff.id, utcnow()


def _shift_day(event: Event, raw: str) -> date:
    day = _day(raw, "Día", required=True)
    lo = (event.start_date or day) - timedelta(days=7)
    hi = (event.end_date or event.start_date or day) + timedelta(days=7)
    if not lo <= day <= hi:
        raise HTTPException(status_code=400, detail="Ese día está fuera de las fechas del evento (se admite hasta una semana antes o después, por montaje y desmontaje)")
    return day


@router.put("/events/{event_id}/staff-shifts")
def put_shift(event_id: int, body: ShiftIn, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    event = get_event_for_staff(event_id, db, staff)
    event_archive.require_data_open(event, staff)
    if body.status not in pay_core.STATUSES:
        raise HTTPException(status_code=400, detail="Marca si llegó a tiempo, tarde o no llegó")
    extra = _money(body.extra_hours, "Horas extra") or Decimal(0)
    if extra > 24:
        raise HTTPException(status_code=400, detail="Las horas extra de un día no pueden pasar de 24")
    team_ids = {s.id for s in acc.event_team(db, event.id)}
    type_ids = {t.id for t in acc.shift_types(db, only_active=True)}
    _set_shift(db, event, staff, team_ids, type_ids, body.staff_id, _shift_day(event, body.day), body.shift_type_id, body.status, extra, _text(body.note, 300))
    audit_actions.record(db, staff, "update", "event_staff_shift", body.staff_id, None, f"evento {event.id} · {body.day[:10]}")
    notify_hooks.shifts_marked(db, event, staff)
    db.commit()
    return _json(_shifts_payload(db, event))


@router.post("/events/{event_id}/staff-shifts/bulk")
def bulk_shifts(event_id: int, body: ShiftBulkIn, db: Session = Depends(get_db), staff: StaffUser = Depends(COORD)):
    """«Marcar a todos»: pone el mismo tipo de jornada a las personas indicadas (o a todo el personal) en un día, sin tocar a quien ya tenía jornada ese día."""
    event = get_event_for_staff(event_id, db, staff)
    event_archive.require_data_open(event, staff)
    day = _shift_day(event, body.day)
    team = acc.event_team(db, event.id)
    team_ids = {s.id for s in team}
    type_ids = {t.id for t in acc.shift_types(db, only_active=True)}
    if body.shift_type_id not in type_ids:
        raise HTTPException(status_code=400, detail="Elige un tipo de jornada de la lista")
    have = {r[0] for r in db.query(EventStaffShift.staff_user_id).filter(EventStaffShift.event_id == event.id, EventStaffShift.day == day)}
    marks = {m.staff_user_id: m.status for m in db.query(EventStaffAttendance).filter(EventStaffAttendance.event_id == event.id)}
    done = 0
    for sid in (body.staff_ids or sorted(team_ids)):
        if sid in team_ids and sid not in have:
            _set_shift(db, event, staff, team_ids, type_ids, sid, day, body.shift_type_id, marks.get(sid) or "on_time", Decimal(0), None)
            done += 1
    audit_actions.record(db, staff, "update", "event_staff_shift", 0, None, f"evento {event.id} · {day.isoformat()} · {done} jornada(s)")
    notify_hooks.shifts_marked(db, event, staff)
    db.commit()
    return _json({**_shifts_payload(db, event), "marked": done})
