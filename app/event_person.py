"""Cada evento con su propia base de personas (15-dic-2026): reglas para que una cédula repetida en OTRO evento del mismo cliente no bloquee ni se mezcle.

Modelo (no cambia): `User` es una fila por (cédula, cliente); `EventAttendee` enlaza persona <-> evento. Aquí viven las decisiones que lo hacen seguro:

* «Ya existe» solo se evalúa DENTRO del evento y de los eventos de su superevento (que sí comparten la base). Otro evento del cliente no cuenta.
* Corregir la cédula de una persona en UN evento mueve solo las filas de ESE evento (y de su superevento) a la cédula nueva; la cédula vieja sigue intacta en los demás eventos.
* La cédula nueva NO hereda el rostro ni el consentimiento de la vieja cuando la vieja sigue en otros eventos (el reconocimiento ya exige aceptación POR EVENTO, `audit_consent_logs`).

La decisión es una función pura (`plan_cedula_change`, sin base de datos) para probarla sin Postgres; el resto son ayudas pequeñas de lectura/escritura que no hacen commit.
"""
from typing import Iterable, List, Optional

# Tablas con `user_id` + `event_id` que NO se reescriben nunca: el consentimiento es solo-INSERT (trigger en la base) y la constancia pertenece a la cédula original.
NEVER_REWRITE = frozenset({"audit_consent_logs", "web_acceptances"})


def plan_cedula_change(*, in_scope_new: bool, elsewhere: bool, target_exists: bool) -> dict:
    """Qué hacer al cambiar la cédula `old` -> `new` en un evento. Pura.

    in_scope_new : `new` ya está en este evento (o en su superevento) -> se rechaza (409).
    elsewhere    : `old` también está en eventos FUERA de este evento y su superevento.
    target_exists: ya hay un `User` con la cédula `new` en el cliente (de otro evento).

    Devuelve {"action": "reject"|"rename_all"|"move_event_only", "create_target": bool, "copy_biometrics": bool, "delete_old": bool, "scope": "tenant"|"event"}.
    * rename_all       : la persona vieja solo vive aquí -> comportamiento de siempre (se mueve TODO el historial del cliente; la fila vieja se borra).
    * move_event_only  : la persona vieja sigue en otros eventos -> solo se mueven las filas de este evento; la fila vieja se conserva.
    Si `target_exists`, se reutiliza esa fila SIN tocar sus datos (los datos de esa cédula en sus otros eventos mandan)."""
    if in_scope_new:
        return {"action": "reject", "create_target": False, "copy_biometrics": False, "delete_old": False, "scope": "event"}
    if elsewhere:
        return {"action": "move_event_only", "create_target": not target_exists, "copy_biometrics": False, "delete_old": False, "scope": "event"}
    return {"action": "rename_all", "create_target": not target_exists, "copy_biometrics": not target_exists, "delete_old": True, "scope": "tenant"}


def blocks_unregistered(user_id, registered: bool) -> bool:
    """Zonas e Inventario no operan con quien no está registrado en el evento. La persona de prueba (cédula PRUEBA) queda exenta (existe para ensayar el flujo). Pura."""
    return (not registered) and str(user_id or "").strip().upper() != "PRUEBA"


def different_fields(existing: dict, typed: dict, keys: Iterable[str]) -> List[str]:
    """Nombres (nunca valores) de los campos tecleados que difieren de lo que ya hay guardado para esa cédula. Un campo tecleado en blanco no cuenta. Pura."""
    out = []
    for key in keys:
        new = str(typed.get(key) or "").strip()
        if new and new != str(existing.get(key) or "").strip():
            out.append(key)
    return out


# ------------------------------------------------------------------------------------------------ base de datos (sin commit)
def scope_event_ids(db, event) -> List[int]:
    """Este evento + los de su superevento (la base compartida). Un evento suelto: solo él."""
    from app.models import Event
    ids = [event.id]
    if getattr(event, "super_event_id", None):
        ids += [i for (i,) in db.query(Event.id).filter(Event.super_event_id == event.super_event_id, Event.id != event.id, Event.tenant_id == event.tenant_id)]
    return ids


def in_scope(db, event, user_id: str, scope_ids: Optional[List[int]] = None) -> bool:
    """¿La persona ya está en la base de este evento (o de su superevento)? = inscrita o con algún acceso."""
    from app.models import AccessLog, EventAttendee
    ids = scope_ids or scope_event_ids(db, event)
    return (db.query(EventAttendee.id).filter(EventAttendee.event_id.in_(ids), EventAttendee.user_id == user_id, EventAttendee.tenant_id == event.tenant_id).first() is not None
            or db.query(AccessLog.id).filter(AccessLog.event_id.in_(ids), AccessLog.user_id == user_id, AccessLog.tenant_id == event.tenant_id).first() is not None)


def elsewhere(db, event, user_id: str, scope_ids: Optional[List[int]] = None) -> bool:
    """¿La persona también está en algún evento del cliente FUERA de este evento y su superevento?"""
    from app.models import AccessLog, EventAttendee
    ids = scope_ids or scope_event_ids(db, event)
    return (db.query(EventAttendee.id).filter(EventAttendee.tenant_id == event.tenant_id, EventAttendee.user_id == user_id, EventAttendee.event_id.notin_(ids)).first() is not None
            or db.query(AccessLog.id).filter(AccessLog.tenant_id == event.tenant_id, AccessLog.user_id == user_id, AccessLog.event_id.isnot(None), AccessLog.event_id.notin_(ids)).first() is not None)


def person_tables():
    """Tablas del modelo con `user_id` (de persona) y `event_id`, salvo las que nunca se reescriben. Se descubren del propio modelo: una tabla nueva con esas dos columnas se mueve sola."""
    from app.models import Base
    return [t for t in Base.metadata.sorted_tables if "user_id" in t.c and "event_id" in t.c and t.name not in NEVER_REWRITE]


def move_person_rows(db, tenant_id: str, old_id: str, new_id: str, event_ids: Optional[List[int]]) -> int:
    """Pasa de `old_id` a `new_id` las filas de la persona. `event_ids` = solo esos eventos; None = todos los del cliente. Devuelve cuántas filas. Sin commit: va dentro de la transacción de quien llama
    (la fila `new_id` ya debe existir y estar enviada con `flush()`: las llaves foráneas compuestas la exigen)."""
    from sqlalchemy import select
    from app.models import Event
    moved = 0
    tenant_events = select(Event.id).where(Event.tenant_id == tenant_id)
    for table in person_tables():
        cond = [table.c.user_id == old_id]
        if "tenant_id" in table.c:
            cond.append(table.c.tenant_id == tenant_id)
        if event_ids is not None:
            cond.append(table.c.event_id.in_(event_ids))
        elif "tenant_id" not in table.c:
            cond.append(table.c.event_id.in_(tenant_events))
        moved += db.execute(table.update().where(*cond).values(user_id=new_id)).rowcount or 0
    return moved          # con event_ids=None las tablas con tenant_id se mueven enteras (también filas con event_id NULL, como el historial de cambios de antes)
