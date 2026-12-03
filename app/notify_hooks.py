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
@_safe
def crm_opportunity_assigned(db: Session, opp, actor) -> int:
    return notifications.notify(db, [opp.owner_staff_id], kind="crm_assigned_opp", title=f"Te asignaron la oportunidad «{opp.name}»", body=f"La asignó {_who(actor)}.",
                                url=f"/crm/oportunidades/{opp.id}", exclude=_aid(actor))


@_safe
def crm_opportunity_moved(db: Session, opp, stage_name: str, actor) -> int:
    return notifications.notify(db, [opp.owner_staff_id], kind="crm_stage", title=f"«{opp.name}» pasó a «{stage_name}»", body=f"La movió {_who(actor)}.", url=f"/crm/oportunidades/{opp.id}",
                                exclude=_aid(actor), mail=False)


@_safe
def crm_activity_assigned(db: Session, activity, actor) -> int:
    from app.reminders import ACTIVITY_WORDS, _hhmm
    word = ACTIVITY_WORDS.get(activity.kind, "Actividad")
    url = f"/crm/oportunidades/{activity.opportunity_id}" if activity.opportunity_id else "/crm"
    return notifications.notify(db, [activity.owner_staff_id], kind="crm_assigned_task", title=f"{word} asignada: {activity.subject}", body=(f"Para el {_hhmm(activity.due_at)}. " if activity.due_at else "") + f"La asignó {_who(actor)}.",
                                url=url, exclude=_aid(actor))


@_safe
def crm_quote_stage(db: Session, quote, stage: str, actor) -> int:
    words = {"aprobada": "aprobada", "rechazada": "rechazada", "enviada": "enviada al cliente"}
    if stage not in words:
        return 0
    to = [quote.created_by_id] + ([a for a in admins(db)] if stage == "aprobada" else [])
    return notifications.notify(db, to, kind="crm_quote", title=f"Cotización {quote.number} {words[stage]}", body=(quote.title or "")[:200], url=f"/crm/cotizaciones/{quote.id}", exclude=_aid(actor),
                                mail=stage == "aprobada")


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
