"""Reglas de persona por evento (15-dic-2026; opción B, 0188: cada evento suelto tiene su propia base de personas, `app/person_space.py`).

* «Ya existe» solo se evalúa DENTRO del espacio del evento (el evento suelto, o todos los eventos de su super evento). Otro evento del cliente no cuenta: allí la
  misma cédula es OTRA fila de `users` con sus propios datos.
* Corregir la cédula renombra la fila de `users` de ESE espacio (las 5 hijas la siguen por ON UPDATE CASCADE) y mueve las demás filas con `user_id` de los eventos
  del espacio. La misma cédula en otro espacio no se toca.

La decisión es una función pura (`plan_cedula_change`, sin base de datos) para probarla sin Postgres; el resto son ayudas pequeñas que no hacen commit.
"""
from typing import Iterable, List, Optional

# Tablas con `user_id` + `event_id` que NO se reescriben nunca: el consentimiento es solo-INSERT (trigger en la base) y la constancia pertenece a la cédula original.
NEVER_REWRITE = frozenset({"audit_consent_logs", "web_acceptances"})


def plan_cedula_change(*, exists_in_space: bool) -> dict:
    """Qué hacer al cambiar la cédula `old` -> `new` en un evento. Pura.

    exists_in_space: ya hay una persona con la cédula `new` en el espacio del evento (el evento suelto o su super evento) -> se rechaza (409).
    Si no, se renombra la persona DENTRO del espacio (rostro, constancia y fotos de ese espacio la siguen: es la misma persona con la cédula corregida).
    Devuelve {"action": "reject"|"rename"}."""
    return {"action": "reject" if exists_in_space else "rename"}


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
def person_tables():
    """Tablas del modelo con `user_id` (de persona) y `event_id`, salvo las que nunca se reescriben. Se descubren del propio modelo: una tabla nueva con esas dos columnas se mueve sola."""
    from app.models import Base
    return [t for t in Base.metadata.sorted_tables if "user_id" in t.c and "event_id" in t.c and t.name not in NEVER_REWRITE]


def move_person_rows(db, tenant_id: str, old_id: str, new_id: str, event_ids: Optional[List[int]]) -> int:
    """Pasa de `old_id` a `new_id` las filas de la persona en esos eventos (`event_ids`; None = todos los del cliente, solo para usos sin espacio). Devuelve cuántas filas.
    Sin commit. Las 5 hijas con llave a `users` ya las movió el ON UPDATE CASCADE de `rename_in_space` (aquí no encuentran nada)."""
    from sqlalchemy import select
    from app.models import Event
    moved = 0
    tenant_events = select(Event.id).where(Event.tenant_id == tenant_id)
    for table in person_tables():
        cond = [table.c.user_id == old_id]
        if "tenant_id" in table.c:
            cond.append(table.c.tenant_id == tenant_id)
        if event_ids is not None:
            cond.append(table.c.event_id.in_(list(event_ids)))
        elif "tenant_id" not in table.c:
            cond.append(table.c.event_id.in_(tenant_events))
        moved += db.execute(table.update().where(*cond).values(user_id=new_id)).rowcount or 0
    return moved


def rename_in_space(db, tenant_id: str, space: str, old_id: str, new_id: str, event_ids: List[int]) -> int:
    """Cambio de cédula DENTRO de un espacio: renombra la fila de `users` (las hijas con llave la siguen por ON UPDATE CASCADE) y mueve las demás tablas con
    `user_id` de los eventos del espacio (`event_ids` = `person_space.event_ids_in_space`). La misma cédula en otro espacio no se toca. Sin commit.
    Los objetos `User` cargados de esa persona quedan obsoletos (se renombra por SQL): quien llama debe volver a leerla si la necesita."""
    from sqlalchemy import text
    from app.person_space_core import check
    db.flush()
    n = db.execute(text("UPDATE users SET id = :new WHERE tenant_id = :t AND space_key = :s AND id = :old"),
                   {"new": str(new_id), "t": tenant_id, "s": check(space), "old": str(old_id)}).rowcount or 0
    if n:
        move_person_rows(db, tenant_id, old_id, new_id, event_ids)
    return n
