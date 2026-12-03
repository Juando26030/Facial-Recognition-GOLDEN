"""Recordatorios programados (docs/30, fase 1): tareas y llamadas del CRM y notas del calendario avisan a la hora elegida SIN que nada consulte la base por su cuenta.

Cada recordatorio es UN trabajo de la cola con su hora (`run_at`) y, en la nube, UNA tarea de Cloud Tasks programada a esa hora (`notifications.kick_later(db, at)`): la base solo se
despierta en ese momento. En el servidor local lo toma el hilo de la cola. Lo que quede a más de 29 días lo recoge el barrido normal de la cola cuando le llegue la hora.

Cambiar o borrar la fecha NO cancela el trabajo viejo: cuando llega, el manejador vuelve a leer el origen y, si la hora ya no coincide o la actividad se cerró, no hace nada (idempotente).

  schedule(db, src, ref_id, when)      src = "crm_remind" | "crm_due" | "calendar" | "invoice_due"; `when` en UTC (None o pasado = no programa)
"""
import logging
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from app import jobs, notifications
from app.database import SessionLocal
from app.models import CalendarNote, CrmActivity, Event, EventCollection, EventInvoice, StaffUser
from app.timeutil import to_local, utcnow

log = logging.getLogger(__name__)
KIND = "reminder_fire"
GRACE = timedelta(minutes=2)
ACTIVITY_WORDS = {"call": "Llamada", "task": "Tarea", "meeting": "Reunión", "email": "Correo"}


def _stamp(when: datetime) -> str:
    return when.replace(microsecond=0).isoformat()


def schedule(db: Session, src: str, ref_id: int, when: Optional[datetime]) -> bool:
    if when is None or when <= utcnow() - GRACE:
        return False
    when = when.replace(microsecond=0)
    jobs.enqueue(db, KIND, {"src": src, "id": int(ref_id), "at": _stamp(when)}, run_at=when, dedupe_key=f"rem:{src}:{ref_id}:{_stamp(when)}", max_attempts=3)
    notifications.kick_later(db, when)
    return True


def schedule_activity(db: Session, a: CrmActivity) -> None:
    """Programa los dos avisos de una actividad pendiente del CRM: el «avisarme» (remind_at) y la hora misma (due_at)."""
    if a.status != "planned" or not a.owner_staff_id:
        return
    schedule(db, "crm_remind", a.id, a.remind_at)
    schedule(db, "crm_due", a.id, a.due_at)


def schedule_note(db: Session, note: CalendarNote) -> None:
    schedule(db, "calendar", note.id, note.remind_at)


def invoice_due_at(due_on) -> datetime:
    """Cuándo se avisa que una factura venció: a las 13:00 UTC (8:00 a. m. de Colombia) del día siguiente al vencimiento."""
    return datetime(due_on.year, due_on.month, due_on.day, 13, 0) + timedelta(days=1)


def schedule_invoice(db: Session, inv) -> None:
    if inv.due_on is not None and inv.voided_at is None:
        schedule(db, "invoice_due", inv.id, invoice_due_at(inv.due_on))


def _hhmm(when: Optional[datetime]) -> str:
    return to_local(when).strftime("%d/%m %H:%M") if when else ""


@jobs.handler("reminder_fire")
def run(payload: dict) -> None:
    src, ref_id, at = payload.get("src"), int(payload.get("id") or 0), payload.get("at")
    with SessionLocal() as db:
        if src in ("crm_remind", "crm_due"):
            a = db.get(CrmActivity, ref_id)
            current = a and (a.remind_at if src == "crm_remind" else a.due_at)
            if a is None or a.status != "planned" or not a.owner_staff_id or current is None or _stamp(current) != at:
                return                                   # se cerró, se borró o le cambiaron la hora: este aviso ya no va
            word = ACTIVITY_WORDS.get(a.kind, "Actividad")
            title = f"{word} a las {_hhmm(a.due_at)[-5:]}: {a.subject}" if src == "crm_remind" and a.due_at else f"Es la hora: {word.lower()} «{a.subject}»"
            url = f"/crm/oportunidades/{a.opportunity_id}" if a.opportunity_id else "/crm"
            notifications.notify(db, [a.owner_staff_id], kind="reminder_crm", title=title, body=f"Programada para el {_hhmm(a.due_at)}." if a.due_at else "", url=url,
                                 dedupe_key=f"rem:{src}:{a.id}:{at}")
        elif src == "calendar":
            n = db.get(CalendarNote, ref_id)
            if n is None or n.remind_at is None or _stamp(n.remind_at) != at:
                return
            ids = n.get_targets() + [n.created_by_id]
            if not n.get_targets():                      # nota para todo el equipo: a quienes ven el calendario (coordinador en adelante, activos)
                ids += [r[0] for r in db.query(StaffUser.id).filter(StaffUser.is_active == True, StaffUser.archived_at.is_(None),      # noqa: E712
                                                                   StaffUser.role.in_(("coordinador", "comercial", "admin", "super_admin")), StaffUser.event_only.is_(False)).limit(300).all()]
            notifications.notify(db, ids, kind="reminder_calendar", title=f"Recordatorio: {n.text[:120]}", body=f"Del calendario, {n.date.strftime('%d/%m/%Y')}.", url="/calendario",
                                 dedupe_key=f"rem:calendar:{n.id}:{at}")
        elif src == "invoice_due":                       # docs/30 fase 3: el día después del vencimiento, si la factura sigue con saldo
            inv = db.get(EventInvoice, ref_id)
            if inv is None or inv.voided_at is not None or inv.due_on is None or _stamp(invoice_due_at(inv.due_on)) != at:
                return
            got = sum((c.amount for c in db.query(EventCollection).filter(EventCollection.invoice_id == inv.id)), 0)
            event = db.get(Event, inv.event_id)
            if event is None or got >= inv.amount:
                return
            from app import notify_hooks
            notify_hooks.invoice_overdue(db, event, inv.number, inv.id)
            inv.overdue_notified_at = utcnow()
        else:
            log.warning("recordatorio de origen desconocido: %s", src)
            return
        db.commit()
