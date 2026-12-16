"""Sube `events.faces_version` cada vez que cambia lo que el reconocimiento facial de un evento debe ver (ver app/faces.py).

Se engancha al `flush` de cualquier sesión, así que cubre por igual las rutas de la API, los scripts y las pruebas sin tener que acordarse
de llamar nada en cada sitio:
  * un rostro nuevo, cambiado o borrado en `users.face_encoding`  -> sube la versión de los eventos del ESPACIO de esa fila (0188, opción B: la persona
    de un evento suelto solo la ve ese evento; la de un super evento, todos sus eventos);
  * una persona con rostro que entra o sale de un evento (`event_attendees`) -> sube la de ESE evento.
Las operaciones masivas que no pasan por la sesión (`query.delete()`/`update()`) deben llamar a `bump()` a mano: ver `delete_user_from_event`."""
from typing import Iterable, Optional, Set

from sqlalchemy import event, inspect, text
from sqlalchemy.orm import Session

from app.models import Event, EventAttendee, User
from app.person_space_core import SPACE_SQL, check, space_of_ids

_IN_SPACE = text(f"UPDATE events SET faces_version = faces_version + 1 WHERE tenant_id = :t AND {SPACE_SQL('events')} = :s")  # nosec B608 - expresión fija del código


def bump(connection_or_session, tenant_id: Optional[str] = None, event_ids: Iterable[int] = (), spaces: Iterable[tuple] = ()) -> None:
    """`UPDATE events SET faces_version = faces_version + 1` para el cliente entero (`tenant_id`), los eventos indicados y/o los eventos de cada espacio
    `(cliente, espacio)` de `spaces` (dentro de la transacción en curso)."""
    execute = connection_or_session.execute
    if tenant_id:
        execute(text("UPDATE events SET faces_version = faces_version + 1 WHERE tenant_id = :t"), {"t": tenant_id})
    for tenant, space in sorted(set(spaces)):
        execute(_IN_SPACE, {"t": tenant, "s": check(space)})
    ids = sorted(set(event_ids))
    if ids:
        execute(text("UPDATE events SET faces_version = faces_version + 1 WHERE id = ANY(:ids)"), {"ids": ids})


def _face_changed(user: User) -> bool:
    return inspect(user).attrs.face_encoding.history.has_changes()


def _space_of_row(session: Session, obj, cache: dict) -> Optional[str]:
    """Espacio de una fila hija: el suyo si ya lo trae; si no (lo pone el disparador al insertar), el de su evento."""
    if getattr(obj, "space_key", None):
        return obj.space_key
    eid = obj.event_id
    if eid not in cache:
        ev = session.get(Event, eid)
        cache[eid] = space_of_ids(ev.id, ev.super_event_id) if ev is not None else None
    return cache[eid]


def _with_face(session: Session, wanted: dict) -> Set[tuple]:
    """{(cliente, espacio, cédula)} de las personas pedidas que tienen rostro guardado: UNA consulta por cada 2.000 cédulas de un espacio."""
    found: Set[tuple] = set()
    for (tenant, space), ids in wanted.items():
        ordered = sorted(ids)
        for i in range(0, len(ordered), 2000):
            rows = session.execute(text("SELECT id FROM users WHERE tenant_id = :t AND space_key = :s AND id = ANY(:ids) AND face_encoding IS NOT NULL"),
                                   {"t": tenant, "s": space, "ids": ordered[i:i + 2000]})
            found.update((tenant, space, r[0]) for r in rows)
    return found


@event.listens_for(Session, "before_flush")
def _collect(session: Session, flush_context, instances) -> None:
    spaces: Set[tuple] = set()
    events: Set[int] = set()
    for obj in session.new:
        if isinstance(obj, User) and obj.face_encoding:
            spaces.add((obj.tenant_id, obj.space_key))
    for obj in session.dirty:
        if isinstance(obj, User) and _face_changed(obj):
            spaces.add((obj.tenant_id, obj.space_key))
    for obj in session.deleted:
        if isinstance(obj, User):
            spaces.add((obj.tenant_id, obj.space_key))
    spaces = {(t, s) for t, s in spaces if t and s}
    # Una persona con rostro que entra o sale de un evento sube la versión de ESE evento: lo pendiente en la sesión se resuelve en memoria y lo demás con UNA
    # consulta por cada 2.000 cédulas de un espacio (misma regla: tiene `face_encoding`).
    skip = session.info.get("faces_no_bump", ())          # «solo agregar»: personas que se inscriben sin aceptación en el evento (no entran a la matriz): la versión no sube, el quiosco no la reconstruye
    cache: dict = {}
    attendees = []
    for o in list(session.new) + list(session.deleted):
        if not isinstance(o, EventAttendee) or o.event_id is None or (o.tenant_id, o.user_id) in skip:
            continue
        sk = _space_of_row(session, o, cache)
        if sk is None or (o.tenant_id, sk) in spaces:
            continue
        attendees.append((o, sk))
    if attendees:
        pending = {(u.tenant_id, u.space_key, u.id): u for u in session.new if isinstance(u, User)}
        to_ask: dict = {}
        for obj, sk in attendees:
            if (obj.tenant_id, sk, obj.user_id) not in pending:
                to_ask.setdefault((obj.tenant_id, sk), set()).add(obj.user_id)
        with_face = _with_face(session, to_ask)
        for obj, sk in attendees:
            user = pending.get((obj.tenant_id, sk, obj.user_id))
            if (user is not None and user.face_encoding) or (user is None and (obj.tenant_id, sk, obj.user_id) in with_face):
                events.add(obj.event_id)
    session.info["faces_bump"] = (spaces, events)


@event.listens_for(Session, "after_flush")
def _apply(session: Session, flush_context) -> None:
    spaces, events = session.info.pop("faces_bump", (set(), set()))
    if spaces:
        bump(session, spaces=spaces)
    if events:
        bump(session, event_ids=events)
