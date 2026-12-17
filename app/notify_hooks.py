"""Qué se avisa y a quién (docs/30, fase 1). Cada función AGREGA avisos a la transacción del que llama (campana + celular + correo según el grupo y las preferencias de cada persona;
`app/notifications.py`); no confirma. La cola se despierta sola al confirmar. Nunca se avisa a quien hizo la acción y nunca van datos personales de asistentes en el texto.

Involucrados de un evento: su coordinador, su comercial, su contable y su responsable de inventario. «Administradores»: admin y super_admin activos de la empresa.
Un fallo aquí NUNCA tumba la acción principal: cada gancho público va envuelto en `_safe` (savepoint: si el aviso falla, se deshace solo el aviso).
"""
import functools
import logging
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app import notifications
from app.models import Event, StaffUser

log = logging.getLogger(__name__)
ROLE_COLUMNS = {"coordinator_staff_id": "coordinador", "commercial_staff_id": "comercial", "accounting_staff_id": "contable", "inventory_staff_id": "responsable de inventario"}
QUIET_KEYS = ("notes",)          # cambios que quedan en el historial pero no ameritan aviso
MAX_LINES = 4


def _safe(fn):
    @functools.wraps(fn)
    def inner(db: Session, *args, **kwargs):
        db.flush()          # lo pendiente de quien llama se escribe ANTES del savepoint: si eso falla, falla la acción (no se confunde con un fallo del aviso)
        try:
            with db.begin_nested():
                return fn(db, *args, **kwargs)
        except Exception:  # noqa: BLE001 — el aviso es accesorio: la acción del usuario sigue
            log.warning("no se pudo crear un aviso (%s)", fn.__name__, exc_info=True)
            return 0
    return inner


def event_people(event: Event) -> list:
    return [getattr(event, col, None) for col in ROLE_COLUMNS if getattr(event, col, None)]


def admins(db: Session, tenant_id=None) -> list:
    q = db.query(StaffUser.id).filter(StaffUser.is_active == True, StaffUser.archived_at.is_(None), StaffUser.role.in_(("admin", "super_admin")), StaffUser.event_only.is_(False))      # noqa: E712
    return [r[0] for r in q.limit(100).all()]


def _aid(actor) -> Optional[int]:
    return int(actor.id) if actor is not None and getattr(actor, "id", None) else None


def _who(actor) -> str:
    return ((getattr(actor, "full_name", None) or "").strip() or getattr(actor, "username", "")) if actor is not None else "el sistema"


def _dates(event: Event) -> str:
    a, b = event.start_date, event.end_date
    if a and b and a != b:
        return f"{a.strftime('%d/%m/%Y')} a {b.strftime('%d/%m/%Y')}"
    return a.strftime("%d/%m/%Y") if a else ""


def event_url(event: Event, role_col: str = "") -> str:
    if role_col == "accounting_staff_id":
        return f"/contabilidad?evento={event.id}"          # fase 3: el contable abre el evento en su pantalla
    if role_col == "inventory_staff_id":
        return "/inventario"          # esa cuenta no abre el quiosco del evento
    return f"/eventos?editar={event.id}"


def _assigned(db: Session, event: Event, col: str, actor) -> int:
    sid = getattr(event, col, None)
    if not sid:
        return 0
    tenant = event.tenant.name if event.tenant is not None else ""
    body = " · ".join(x for x in (tenant, _dates(event), event.city or "") if x)
    return notifications.notify(db, [sid], kind="event_assigned", title=f"Te asignaron como {ROLE_COLUMNS[col]} del evento «{event.name}»", body=body, url=event_url(event, col),
                                event_id=event.id, exclude=_aid(actor))


@_safe
def event_created(db: Session, event: Event, actor) -> int:
    n = sum(_assigned(db, event, col, actor) for col in ROLE_COLUMNS)
    tenant = event.tenant.name if event.tenant is not None else ""
    others = [i for i in admins(db) if i not in event_people(event)]
    n += notifications.notify(db, others, kind="event_created", title=f"Evento nuevo: {event.name}", body=" · ".join(x for x in (tenant, _dates(event), f"lo creó {_who(actor)}") if x),
                              url=event_url(event), event_id=event.id, exclude=_aid(actor), mail=False)
    return n


@_safe
def event_changed(db: Session, event: Event, actor, changes: list, source: str = "edit") -> int:
    """`changes`: lo que devuelve event_history.diff_event ([{key, label, old, new, source}]). Reasignaciones → aviso personal al nuevo; estado → a los involucrados; resto de datos → a los involucrados."""
    n = 0
    rest = []
    for c in changes:
        key = c["key"]
        if key in ROLE_COLUMNS:
            n += _assigned(db, event, key, actor)
        elif key == "state_id":
            n += notifications.notify(db, event_people(event), kind="event_state", title=f"El evento «{event.name}» pasó a «{c['new'] or ''}»", body=f"Antes: {c['old'] or '(sin estado)'} · lo cambió {_who(actor)}",
                                      url=event_url(event), event_id=event.id, exclude=_aid(actor), mail=False)
        elif c.get("source") != "switch" and key not in QUIET_KEYS and source != "switch":
            rest.append(c)
    if rest:
        lines = [f"{c['label']}: {c['old'] or '(vacío)'} → {c['new'] or '(vacío)'}" for c in rest[:MAX_LINES]]
        if len(rest) > MAX_LINES:
            lines.append(f"y {len(rest) - MAX_LINES} cambio(s) más")
        n += notifications.notify(db, event_people(event), kind="event_changed", title=f"Cambiaron datos del evento «{event.name}»", body="\n".join(lines) + f"\nLo cambió {_who(actor)}.",
                                  url=event_url(event), event_id=event.id, exclude=_aid(actor), mail=False)          # el correo de campos clave ya lo manda event_history
    return n


@_safe
def roster_loaded(db: Session, event: Event, count: int, actor) -> int:
    if count <= 0:
        return 0
    return notifications.notify(db, event_people(event), kind="roster_loaded", title=f"Se cargó la base del evento «{event.name}»", body=f"{count} persona(s) cargadas por {_who(actor)}.",
                                url=f"/kiosk/{event.id}", event_id=event.id, exclude=_aid(actor), mail=False)


@_safe
def legalization(db: Session, event: Event, what: str, actor, note: str = "", reviewers: Iterable[int] = ()) -> int:
    """what: submitted (a los revisores) | approved | returned (al coordinador y a quien la envió)."""
    url = f"/kiosk/{event.id}/legalizaciones"
    if what == "submitted":
        return notifications.notify(db, list(reviewers), kind="legalization_submitted", title=f"Legalización por revisar: {event.name}", body=f"La envió {_who(actor)}.", url=url, event_id=event.id, exclude=_aid(actor))
    title = f"Legalización aprobada: {event.name}" if what == "approved" else f"Legalización devuelta: {event.name}"
    to = [event.coordinator_staff_id] + list(reviewers) + ([event.accounting_staff_id] if what == "approved" else [])
    return notifications.notify(db, to, kind=f"legalization_{what}", title=title, body=(f"Qué corregir: {note[:400]}" if note else f"La revisó {_who(actor)}."), url=url, event_id=event.id, exclude=_aid(actor))


@_safe
def inventory_progress(db: Session, event: Event, mode: str, actor) -> int:
    """Después de una salida o una entrada de almacén: si con ella SALIÓ todo lo asignado al evento («inventario listo») o VOLVIÓ todo lo que salió, se avisa UNA vez a los involucrados."""
    from sqlalchemy import func
    from app.models import EventInventoryItem as Item
    a, o, r, c = db.query(func.coalesce(func.sum(Item.qty_assigned), 0), func.coalesce(func.sum(Item.qty_out), 0), func.coalesce(func.sum(Item.qty_returned), 0),
                          func.coalesce(func.sum(func.coalesce(Item.qty_consumed, 0)), 0)).filter(Item.event_id == event.id).one()
    short = db.query(Item.id).filter(Item.event_id == event.id, Item.qty_out < Item.qty_assigned).first()
    if mode == "salida" and a > 0 and short is None:
        return notifications.notify(db, event_people(event), kind="inventory_ready", title=f"Inventario listo para el evento «{event.name}»", body=f"Ya salió de bodega todo lo asignado ({int(o)} unidades).",
                                    url="/inventario", event_id=event.id, exclude=_aid(actor), dedupe_key=f"inv_ready:{event.id}")
    if mode == "entrada" and o > 0 and o - r - c <= 0:
        return notifications.notify(db, event_people(event), kind="inventory_back", title=f"Inventario devuelto: «{event.name}»", body="Volvió a bodega todo lo que salió para el evento.",
                                    url="/inventario", event_id=event.id, exclude=_aid(actor), dedupe_key=f"inv_back:{event.id}")
    return 0


# ---- CRM ----------------------------------------------------------------------------------------------------------------------------------------------------------------------
# 17-dic-2026 (Juan David): todo lo que se llena en el CRM avisa (campana + celular + correo, grupo «crm» con correo encendido por defecto). A quién: los administradores, el responsable del
# registro (y el de su oportunidad/cuenta) y, si la oportunidad ya tiene evento, su gente (`event_people`); nunca a quien hizo la acción. Los avisos de edición dicen QUÉ campos cambiaron por su
# nombre, nunca sus valores (pueden ser datos de una persona o montos). Los llama el router DESPUÉS de guardar, una vez por petición: varios cambios del mismo registro = un solo aviso.
CRM_LABELS = {
    "account": {"name": "Nombre", "status": "Estado", "nit": "NIT", "email": "Correo", "phone": "Teléfono", "billing_address": "Dirección de facturación", "billing_city": "Ciudad",
                "billing_state": "Departamento", "billing_country": "País", "shipping_address": "Dirección de envío", "shipping_city": "Ciudad de envío", "shipping_country": "País de envío",
                "billing_contact_name": "Contacto de facturación", "billing_contact_phone": "Teléfono de facturación", "payment_term": "Forma de pago", "payment_days": "Días de pago",
                "billing_close": "Cierre de facturación", "agency_percent": "Porcentaje de agencia", "owner_staff_id": "Responsable", "description": "Descripción", "category": "Categoría",
                "account_type": "Tipo de cuenta", "industry": "Sector", "website": "Sitio web"},
    "contact": {"first_name": "Nombre", "last_name": "Apellido", "job_title": "Cargo", "email": "Correo", "phone": "Teléfono", "mobile": "Celular", "notes": "Notas"},
    "opportunity": {"name": "Nombre", "amount": "Monto", "currency": "Moneda", "probability": "Probabilidad", "expected_close": "Fecha de cierre esperada", "opp_type": "Tipo", "source": "Origen",
                    "next_step": "Siguiente paso", "description": "Descripción", "owner_staff_id": "Responsable", "primary_contact_id": "Contacto principal", "event_start": "Fecha del evento",
                    "city": "Ciudad", "event_id": "Evento"},
    "quote": {"title": "Título", "currency": "Moneda", "valid_until": "Válida hasta", "event_start": "Fecha del evento", "terms_id": "Condiciones", "total": "Total", "meeting_notes": "Notas de reunión",
              "contact_id": "Contacto", "opportunity_id": "Oportunidad", "owner_staff_id": "Responsable", "template_id": "Plantilla"},
    "proforma": {"issued_at": "Fecha de emisión", "due_at": "Vencimiento", "status": "Estado", "event_name": "Nombre del evento", "city": "Ciudad"},
    "activity": {"kind": "Tipo", "subject": "Asunto", "description": "Descripción", "due_at": "Fecha", "remind_at": "Recordatorio", "priority": "Prioridad", "owner_staff_id": "Responsable",
                 "contact_id": "Contacto", "opportunity_id": "Oportunidad"},
}
MAX_FIELDS = 8
QUOTE_STAGE_WORDS = {"enviada": "enviada al cliente", "negociada": "en negociación", "aprobada": "aprobada", "rechazada": "rechazada", "vencida": "vencida"}


def crm_snapshot(obj, entity: str) -> dict:
    """Los campos que avisan, tal como están ahora (texto). Se toma ANTES de editar y se compara con `crm_changed` después. Pura."""
    return {k: "" if getattr(obj, k, None) is None else str(getattr(obj, k)) for k in CRM_LABELS[entity]}


def crm_changed(before: dict, obj, entity: str) -> list:
    after = crm_snapshot(obj, entity)
    return [k for k in CRM_LABELS[entity] if before.get(k, "") != after[k]]


def crm_fields_line(entity: str, keys: Iterable[str], extra: Iterable[str] = ()) -> str:
    """«Campos: Monto, Fecha del evento y 2 más». Solo NOMBRES de campo, nunca valores. Pura."""
    names = list(dict.fromkeys([CRM_LABELS[entity].get(k, k) for k in keys] + list(extra)))
    if not names:
        return ""
    shown = ", ".join(names[:MAX_FIELDS])
    return f"Campos: {shown}" + (f" y {len(names) - MAX_FIELDS} más" if len(names) > MAX_FIELDS else "") + "."


def _crm_targets(db: Session, *staff_ids, event_id=None, skip: Iterable = ()) -> list:
    ids = list(admins(db)) + [i for i in staff_ids if i]
    if event_id:
        ev = db.get(Event, event_id)
        if ev is not None:
            ids += event_people(ev)
    gone = {int(s) for s in skip if s}
    return [i for i in dict.fromkeys(int(x) for x in ids) if i not in gone]


def _account_name(db: Session, account_id) -> str:
    from app.models import CrmAccount
    acc = db.get(CrmAccount, account_id) if account_id else None
    return acc.name if acc is not None else ""


def _join(*parts) -> str:
    return " · ".join(p for p in parts if p)


@_safe
def crm_account_saved(db: Session, account, actor, changed: Optional[list] = None) -> int:
    """`changed=None`: cuenta nueva; lista: campos que cambiaron (sin ninguno, no avisa)."""
    url = f"/crm/cuentas/{account.id}"
    if changed is None:
        return notifications.notify(db, _crm_targets(db, account.owner_staff_id), kind="crm_account", title=f"Cuenta nueva: «{account.name}»", body=f"La creó {_who(actor)}.", url=url, exclude=_aid(actor))
    keys = [k for k in changed if k in CRM_LABELS["account"]]
    if not keys:
        return 0
    return notifications.notify(db, _crm_targets(db, account.owner_staff_id), kind="crm_account", title=f"Cambiaron datos de la cuenta «{account.name}»",
                                body=f"{crm_fields_line('account', keys)}\nLo cambió {_who(actor)}.", url=url, exclude=_aid(actor))


@_safe
def crm_contact_saved(db: Session, contact, account, actor, changed: Optional[list] = None) -> int:
    """Sin el nombre del contacto en el texto (es una persona): solo la cuenta y qué campos."""
    url = f"/crm/cuentas/{account.id}"
    to = _crm_targets(db, account.owner_staff_id)
    if changed is None:
        return notifications.notify(db, to, kind="crm_contact", title=f"Contacto nuevo en la cuenta «{account.name}»", body=f"Lo agregó {_who(actor)}.", url=url, exclude=_aid(actor))
    keys = [k for k in changed if k in CRM_LABELS["contact"]]
    if not keys:
        return 0
    return notifications.notify(db, to, kind="crm_contact", title=f"Cambiaron datos de un contacto de «{account.name}»", body=f"{crm_fields_line('contact', keys)}\nLo cambió {_who(actor)}.",
                                url=url, exclude=_aid(actor))


@_safe
def crm_note_added(db: Session, account, actor) -> int:
    """Nota de la cuenta: sin su texto (texto libre que puede nombrar a una persona; se lee en la cuenta)."""
    return notifications.notify(db, _crm_targets(db, account.owner_staff_id), kind="crm_note", title=f"Nota nueva en la cuenta «{account.name}»", body=f"La escribió {_who(actor)}.",
                                url=f"/crm/cuentas/{account.id}", exclude=_aid(actor))


@_safe
def crm_opportunity_assigned(db: Session, opp, actor) -> int:
    return notifications.notify(db, [opp.owner_staff_id], kind="crm_assigned_opp", title=f"Te asignaron la oportunidad «{opp.name}»", body=f"La asignó {_who(actor)}.",
                                url=f"/crm/oportunidades/{opp.id}", exclude=_aid(actor))


@_safe
def crm_opportunity_saved(db: Session, opp, actor, changed: Optional[list] = None) -> int:
    """Oportunidad nueva o datos editados (monto, fechas, descripción…). Al responsable que otra persona le asignó la oportunidad ya le llegó «Te asignaron»: no se le repite."""
    url, who, aid = f"/crm/oportunidades/{opp.id}", _who(actor), _aid(actor)
    if changed is None:
        skip = [opp.owner_staff_id] if opp.owner_staff_id and opp.owner_staff_id != aid else []
        return notifications.notify(db, _crm_targets(db, opp.owner_staff_id, event_id=opp.event_id, skip=skip), kind="crm_opportunity", title=f"Oportunidad nueva: «{opp.name}»",
                                    body=_join(_account_name(db, opp.account_id), f"La creó {who}."), url=url, event_id=opp.event_id, exclude=aid)
    keys = [k for k in changed if k in CRM_LABELS["opportunity"]]
    if not keys:
        return 0
    skip = [opp.owner_staff_id] if keys == ["owner_staff_id"] else []
    return notifications.notify(db, _crm_targets(db, opp.owner_staff_id, event_id=opp.event_id, skip=skip), kind="crm_opportunity", title=f"Cambiaron datos de la oportunidad «{opp.name}»",
                                body=f"{crm_fields_line('opportunity', keys)}\nLo cambió {who}.", url=url, event_id=opp.event_id, exclude=aid)


@_safe
def crm_opportunity_moved(db: Session, opp, stage_name: str, actor, stage_kind: str = "open", new_event=None) -> int:
    """Cambio de etapa; ganada/perdida con su propio título. `new_event`: el evento que se creó al ganarla (va en el mismo aviso)."""
    who = _who(actor)
    if stage_kind == "won":
        title = f"Oportunidad ganada: «{opp.name}»"
        body = _join(_account_name(db, opp.account_id), f"Se creó el evento «{new_event.name}» ({new_event.event_code})" if new_event is not None else "", f"La ganó {who}.")
    elif stage_kind == "lost":
        title = f"Oportunidad perdida: «{opp.name}»"
        body = _join(f"Motivo: {(opp.lost_reason or '')[:200]}" if getattr(opp, "lost_reason", None) else "", f"La cerró {who}.")
    else:
        title, body = f"«{opp.name}» pasó a «{stage_name}»", f"La movió {who}."
    return notifications.notify(db, _crm_targets(db, opp.owner_staff_id, event_id=opp.event_id), kind="crm_stage", title=title, body=body, url=f"/crm/oportunidades/{opp.id}",
                                event_id=opp.event_id, exclude=_aid(actor))


@_safe
def crm_event_created(db: Session, opp, event: Event, actor) -> int:
    """El evento se creó desde una oportunidad que ya estaba ganada (sin moverla de etapa); al ganarla, esto va dentro del aviso de «ganada»."""
    return notifications.notify(db, _crm_targets(db, opp.owner_staff_id, event_id=event.id), kind="crm_event", title=f"Evento creado desde la oportunidad «{opp.name}»",
                                body=_join(f"Evento «{event.name}» ({event.event_code})", f"Lo creó {_who(actor)}."), url=event_url(event), event_id=event.id, exclude=_aid(actor))


def _quote_targets(db: Session, quote) -> tuple:
    from app.models import CrmOpportunity
    opp = db.get(CrmOpportunity, quote.opportunity_id) if quote.opportunity_id else None
    ev = opp.event_id if opp is not None else None
    return _crm_targets(db, quote.owner_staff_id, quote.created_by_id, opp.owner_staff_id if opp is not None else None, event_id=ev), ev


@_safe
def crm_quote_saved(db: Session, quote, actor, changed: Optional[list] = None, lines: bool = False) -> int:
    """Cotización nueva (o versión nueva) o editada; `lines`: cambiaron sus productos."""
    to, ev = _quote_targets(db, quote)
    url = f"/crm/cotizaciones/{quote.id}"
    if changed is None:
        title = f"Cotización nueva {quote.number}" + (f" (versión {quote.version})" if (quote.version or 1) > 1 else "")
        return notifications.notify(db, to, kind="crm_quote", title=title, body=_join((quote.title or "")[:200], _account_name(db, quote.account_id), f"La creó {_who(actor)}."), url=url,
                                    event_id=ev, exclude=_aid(actor))
    keys = [k for k in changed if k in CRM_LABELS["quote"]]
    if not keys and not lines:
        return 0
    return notifications.notify(db, to, kind="crm_quote", title=f"Cambiaron la cotización {quote.number}", body=f"{crm_fields_line('quote', keys, ['Productos'] if lines else [])}\nLo cambió {_who(actor)}.",
                                url=url, event_id=ev, exclude=_aid(actor))


@_safe
def crm_quote_stage(db: Session, quote, stage: str, actor) -> int:
    if stage not in QUOTE_STAGE_WORDS:
        return 0
    to, ev = _quote_targets(db, quote)
    return notifications.notify(db, to, kind="crm_quote", title=f"Cotización {quote.number} {QUOTE_STAGE_WORDS[stage]}", body=_join((quote.title or "")[:200], f"Lo hizo {_who(actor)}."),
                                url=f"/crm/cotizaciones/{quote.id}", event_id=ev, exclude=_aid(actor))


@_safe
def crm_proforma_saved(db: Session, proforma, quote, actor, changed: Optional[list] = None) -> int:
    to, ev = _quote_targets(db, quote)
    url = f"/crm/cotizaciones/{quote.id}"
    if changed is None:
        return notifications.notify(db, to, kind="crm_proforma", title=f"Proforma {proforma.number} emitida (cotización {quote.number})", body=f"La emitió {_who(actor)}.", url=url, event_id=ev,
                                    exclude=_aid(actor))
    keys = [k for k in changed if k in CRM_LABELS["proforma"]]
    if not keys:
        return 0
    return notifications.notify(db, to, kind="crm_proforma", title=f"Cambiaron la proforma {proforma.number}", body=f"{crm_fields_line('proforma', keys)}\nLo cambió {_who(actor)}.", url=url,
                                event_id=ev, exclude=_aid(actor))


@_safe
def crm_activity_assigned(db: Session, activity, actor) -> int:
    from app.reminders import ACTIVITY_WORDS, _hhmm
    word = ACTIVITY_WORDS.get(activity.kind, "Actividad")
    url = f"/crm/oportunidades/{activity.opportunity_id}" if activity.opportunity_id else "/crm"
    return notifications.notify(db, [activity.owner_staff_id], kind="crm_assigned_task", title=f"{word} asignada: {activity.subject}", body=(f"Para el {_hhmm(activity.due_at)}. " if activity.due_at else "") + f"La asignó {_who(actor)}.",
                                url=url, exclude=_aid(actor))


def activity_url(activity) -> str:
    if activity.opportunity_id:
        return f"/crm/oportunidades/{activity.opportunity_id}"
    if activity.account_id:
        return f"/crm/cuentas/{activity.account_id}"
    return "/crm/mi-dia"


@_safe
def crm_activity_saved(db: Session, activity, what: str, actor, changed: Optional[list] = None, assigned_to_other: bool = False) -> int:
    """what: created | edited | done | cancelled. Una actividad de tipo «nota» se avisa como nota nueva. `assigned_to_other`: a su responsable ya le llegó «… asignada» (no se le repite).
    Al marcarla hecha va la observación resumida (200 caracteres)."""
    from app.models import CrmAccount, CrmOpportunity
    from app.reminders import ACTIVITY_WORDS, _hhmm
    opp = db.get(CrmOpportunity, activity.opportunity_id) if activity.opportunity_id else None
    acc = db.get(CrmAccount, activity.account_id) if activity.account_id else None
    where = f"«{opp.name}»" if opp is not None else (f"la cuenta «{acc.name}»" if acc is not None else "")
    skip = [activity.owner_staff_id] if assigned_to_other else []
    to = _crm_targets(db, activity.owner_staff_id, opp.owner_staff_id if opp is not None else None, acc.owner_staff_id if acc is not None else None,
                      event_id=opp.event_id if opp is not None else None, skip=skip)
    who, word = _who(actor), ACTIVITY_WORDS.get(activity.kind, "Actividad")
    common = {"url": activity_url(activity), "event_id": opp.event_id if opp is not None else None, "exclude": _aid(actor)}
    if activity.kind == "note":
        if what != "created":
            return 0
        return notifications.notify(db, to, kind="crm_note", title="Nota nueva" + (f" en {where}" if where else ""), body=_join((activity.subject or "")[:200], f"La escribió {who}."), **common)
    if what == "created":
        title, body = f"{word} nueva: {activity.subject}", _join(where, f"Para el {_hhmm(activity.due_at)}" if activity.due_at else "", f"La creó {who}.")
    elif what == "edited":
        keys = [k for k in (changed or []) if k in CRM_LABELS["activity"]]
        if not keys:
            return 0
        title, body = f"{word} modificada: {activity.subject}", _join(where, f"{crm_fields_line('activity', keys)}\nLo cambió {who}.")
    elif what == "done":
        note = (activity.done_note or "").strip()
        title = f"{word} hecha: {activity.subject}"
        from app.crm.pipeline_rules import RESULTS
        body = _join(where, f"Resultado: {RESULTS.get(activity.result, activity.result)}" if activity.result else "", f"Observación: {note[:200]}" if note else "", f"La marcó {who}.")
    elif what == "cancelled":
        title, body = f"{word} anulada: {activity.subject}", _join(where, f"La anuló {who}.")
    else:
        return 0
    return notifications.notify(db, to, kind="crm_task", title=title, body=body, **common)


@_safe
def calendar_note(db: Session, note, actor) -> int:
    targets = note.get_targets()
    if not targets:
        return 0          # nota para todo el equipo: se ve en el calendario; solo avisa su recordatorio programado, si tiene
    return notifications.notify(db, targets, kind="calendar_note", title=f"{_who(actor)} te dejó un recordatorio para el {note.date.strftime('%d/%m/%Y')}", body=note.text[:300], url="/calendario",
                                exclude=_aid(actor), mail=False)


# ------------------------------------------------------------------ contabilidad (docs/30, fase 3)
def _accounting_people(db: Session, event: Event) -> list:
    """Quiénes siguen el dinero de un evento: su contable y su comercial, y los administradores."""
    return [event.accounting_staff_id, event.commercial_staff_id] + admins(db)


@_safe
def invoice_registered(db: Session, event: Event, number: str, actor) -> int:
    return notifications.notify(db, _accounting_people(db, event), kind="invoice_registered", title=f"Factura {number} registrada: {event.name}", body=f"La registró {_who(actor)}.",
                                url=f"/contabilidad?evento={event.id}", event_id=event.id, exclude=_aid(actor), mail=False)


@_safe
def invoice_collected(db: Session, event: Event, number: str, settled: bool, actor) -> int:
    title = f"Factura {number} pagada por completo: {event.name}" if settled else f"Abono recibido a la factura {number}: {event.name}"
    return notifications.notify(db, _accounting_people(db, event), kind="invoice_collected", title=title, body=f"Lo registró {_who(actor)}.", url=f"/contabilidad?evento={event.id}",
                                event_id=event.id, exclude=_aid(actor), mail=settled)


@_safe
def invoice_overdue(db: Session, event: Event, number: str, invoice_id: int) -> int:
    return notifications.notify(db, _accounting_people(db, event), kind="invoice_overdue", title=f"Factura {number} vencida: {event.name}", body="Ya pasó su fecha de vencimiento y tiene saldo pendiente.",
                                url=f"/contabilidad?evento={event.id}", event_id=event.id, dedupe_key=f"invoice_overdue:{invoice_id}")


@_safe
def payout_done(db: Session, staff_id: int, actor) -> int:
    """Al digitador (si tiene cuenta activa con avisos): le registraron un pago. Sin el valor en el texto (la pantalla del celular puede estar a la vista de otros)."""
    return notifications.notify(db, [staff_id], kind="payout_done", title="Te registraron un pago", body="Contabilidad marcó como pagadas tus jornadas.", exclude=_aid(actor), mail=False)


@_safe
def shifts_marked(db: Session, event: Event, actor) -> int:
    """El coordinador terminó de marcar jornadas: una sola vez por evento y día al contable asignado."""
    from app.timeutil import utcnow
    return notifications.notify(db, [event.accounting_staff_id], kind="payout_shifts", title=f"Jornadas marcadas: {event.name}", body=f"Las marcó {_who(actor)}. Ya puedes liquidarlas.",
                                url="/contabilidad#liquidacion", event_id=event.id, exclude=_aid(actor), mail=False, dedupe_key=f"shifts:{event.id}:{utcnow().date().isoformat()}")
