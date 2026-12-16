"""Espacios de personas (opción B, migración 0188, 15-dic-2026): CADA EVENTO TIENE SU PROPIA BASE DE PERSONAS; solo los eventos de un mismo super evento la comparten.

La llave de `users` es (tenant_id, space_key, id). Las 5 tablas hijas (event_attendees, access_logs, print_logs, area_movements, inventory_deliveries) guardan su
`space_key` y apuntan a la persona con la llave de 3 columnas (ON UPDATE CASCADE: un cambio de cédula arrastra a las hijas). Si una inserción no da `space_key`,
el disparador `fill_person_space` lo saca de `event_id` con la misma regla de `space_of` (ver `SPACE_SQL`).

Reglas (decisiones de Juan David, 15-dic-2026):
  * Leer/escribir personas SIEMPRE por espacio: `users_q`, `get`, `join_on`, `new_user`. Buscar una cédula solo por (tenant_id, id) mezcla eventos: no hacerlo
    salvo en supresión/revocación de privacidad, que aplica a TODOS los espacios del cliente.
  * Mover un evento a/desde un super evento (`move_event`) solo con el evento «creado» o «finalizado», con vista previa (`preview_move`) y confirmación del usuario.
    Al fusionar mandan los datos del super evento y los vacíos se llenan con los del evento. El rostro solo viaja con aceptación vigente en ESE evento.
  * Al borrar un evento, sus accesos sin evento quedan anónimos y el espacio que ya nadie usa se borra con sus fotos (`delete_space_if_empty`).

Las reglas puras (sin base) viven en `app/person_space_core.py` y se reexportan aquí.
"""
import logging
from typing import Iterable, Optional

from sqlalchemy import and_, event as sa_event, or_, text
from sqlalchemy.orm import Session, undefer

from app.models import AccessLog, AreaMovement, Event, EventAttendee, InventoryDelivery, PrintLog, User
from app.person_space_core import (ORPHAN, STATUS_MOVABLE, SPACE_SQL, check, is_valid, merge_values, parse, plan_move,
                                   space_of, space_of_ids)

__all__ = ["ORPHAN", "STATUS_MOVABLE", "SPACE_SQL", "CHILDREN", "CHILD_TABLES", "check", "is_valid", "merge_values", "parse", "plan_move", "space_of", "space_of_ids",
           "space_of_event_id", "users_q", "get", "join_on", "event_ids_in_space", "new_user", "preview_move", "move_event", "merge_event_into", "split_event_out",
           "copy_people", "delete_space_if_empty", "leased_in_move", "bulk_in_move", "after_commit_photo_deletes"]

log = logging.getLogger("golden.person_space")

CHILDREN = (EventAttendee, AccessLog, PrintLog, AreaMovement, InventoryDelivery)          # tablas que apuntan a users(id, tenant_id, space_key)
CHILD_TABLES = tuple(c.__tablename__ for c in CHILDREN)
_BIO_FIELDS = ("face_encoding", "biometric_consent_at", "biometric_consent_source", "face_captured_at")


# ------------------------------------------------------------------ lectura
def space_of_event_id(db: Session, event_id: int) -> str:
    """Espacio de un evento a partir de su id (una consulta). ValueError si el evento no existe."""
    row = db.query(Event.id, Event.super_event_id).filter(Event.id == int(event_id)).first()
    if row is None:
        raise ValueError("evento inexistente")
    return space_of_ids(row[0], row[1])


def users_q(db: Session, event):
    """Consulta de las personas del ESPACIO del evento (no solo las inscritas en él: en un super evento son las de todos sus eventos)."""
    return db.query(User).filter(User.tenant_id == event.tenant_id, User.space_key == space_of(event))


def get(db: Session, event, uid) -> Optional[User]:
    """La persona con esa cédula en el espacio del evento, o None."""
    return users_q(db, event).filter(User.id == str(uid)).first()


def join_on(Child):          # noqa: N803 (recibe una clase)
    """Condición de JOIN entre una tabla hija y `User` por la llave completa: `db.query(EventAttendee, User).join(User, person_space.join_on(EventAttendee))`."""
    return and_(User.id == Child.user_id, User.tenant_id == Child.tenant_id, User.space_key == Child.space_key)


def event_ids_in_space(db: Session, tenant_id: str, space: str) -> list:
    """Eventos del cliente que HOY usan ese espacio ('e<n>' → [n] si sigue suelto; 's<n>' → los eventos del super evento; 'x' → [])."""
    kind, n = parse(space)
    if kind == ORPHAN:
        return []
    q = db.query(Event.id).filter(Event.tenant_id == tenant_id)
    if kind == "e":
        q = q.filter(Event.id == n, Event.super_event_id.is_(None))
    else:
        q = q.filter(Event.super_event_id == n)
    return [i for (i,) in q.order_by(Event.id)]


def leased_in_move(db: Session, event, new_super_id: Optional[int]) -> list:
    """Nombres de los eventos del espacio ORIGEN o DESTINO de un cambio de super evento (incluido el propio) que están en un servidor local (`local_node_name`).
    Con alguno así no se mueve nada (16-dic-2026): el servidor local sigue escribiendo en ese espacio con su copia y al subir chocaría con las personas movidas."""
    spaces = {space_of(event), space_of_ids(event.id, new_super_id)}
    ids = {event.id}
    for sp in spaces:
        ids |= set(event_ids_in_space(db, event.tenant_id, sp))
    rows = (db.query(Event.name).filter(Event.id.in_(sorted(ids)), Event.local_node_name.isnot(None), Event.local_node_name != "")
            .order_by(Event.id).all())
    return [n for (n,) in rows]


def bulk_in_move(db: Session, event, new_super_id: Optional[int]) -> list:
    """Nombres de los eventos del espacio ORIGEN o DESTINO (incluido el propio) con una carga masiva en cola o corriendo (con latido reciente,
    `bulk_jobs.STALE_AFTER`). Con alguna así no se mueve nada (IC, 16-dic-2026): la carga seguiría escribiendo personas en el espacio que se está moviendo."""
    from app.bulk_jobs import STALE_AFTER
    from app.models import BulkJob
    from app.timeutil import utcnow
    ids = {event.id}
    for sp in {space_of(event), space_of_ids(event.id, new_super_id)}:
        ids |= set(event_ids_in_space(db, event.tenant_id, sp))
    rows = (db.query(Event.name).join(BulkJob, BulkJob.event_id == Event.id)
            .filter(Event.id.in_(sorted(ids)), BulkJob.status.in_(("queued", "running")), BulkJob.updated_at > utcnow() - STALE_AFTER)
            .distinct().order_by(Event.name).all())
    return [n for (n,) in rows]


# ------------------------------------------------------------------ fotos: se borran DESPUÉS del commit (IB, 16-dic-2026)
_PENDING = "person_space_photo_deletes"


def after_commit_photo_deletes(db: Session, tenant_id: str, items: Iterable[tuple] = (), prefixes: Iterable[str] = ()) -> None:
    """Agenda borrados de fotos para DESPUÉS de que `db` confirme (si la transacción se deshace, no se borra nada: la base y las fotos no quedan desparejas).
    `items` = (cédula, espacio, legacy) para `enroll.delete_photos`; `prefixes` = carpetas completas de espacios (`storage.space_photo_prefix`). Las decisiones
    (qué borrar, si la vieja sin espacio sobra) se toman ANTES, dentro de la transacción. Un error de almacenamiento se registra solo con su tipo (la ruta lleva la cédula)."""
    items, prefixes = [(str(u), check(sp), bool(lg)) for u, sp, lg in items], [str(p) for p in prefixes]
    if not items and not prefixes:
        return
    if not db.info.get(_PENDING + "_on"):          # los oyentes se ponen UNA vez por sesión y no se quitan (quitarlos dentro del evento rompe la iteración)
        db.info[_PENDING + "_on"] = True
        sa_event.listen(db, "after_commit", _run_pending)
        sa_event.listen(db, "after_soft_rollback", _drop_pending)
    trans = db.get_nested_transaction() or db.get_transaction()          # el nivel (SAVEPOINT o transacción) donde se agendó: si ESE se deshace, se descarta
    db.info.setdefault(_PENDING, []).append((trans, tenant_id, items, prefixes))


def _inside(trans, root) -> bool:
    """¿`trans` es `root` o un SAVEPOINT dentro de él? (un SAVEPOINT liberado sigue colgando de su padre)."""
    while trans is not None:
        if trans is root:
            return True
        trans = trans.parent
    return False


def _drop_pending(session, previous_transaction) -> None:
    """Se deshizo `previous_transaction` (la de afuera o un SAVEPOINT): se descartan los borrados agendados en ella o en SAVEPOINT dentro de ella."""
    pend = session.info.get(_PENDING)
    if not pend:
        return
    if previous_transaction.parent is None:
        session.info.pop(_PENDING, None)
        return
    session.info[_PENDING] = [p for p in pend if not _inside(p[0], previous_transaction)]


def _run_pending(session) -> None:
    from app import enroll
    from app.storage import get_storage
    if session.get_nested_transaction() is not None:          # after_commit también se dispara al LIBERAR un SAVEPOINT: solo se borra cuando confirma la transacción de afuera
        return
    pend = session.info.pop(_PENDING, None) or []
    if not pend:
        return
    st, errors = get_storage(), 0
    for _trans, tenant_id, items, prefixes in pend:
        for prefix in prefixes:
            try:
                st.delete_prefix(prefix)
            except Exception as exc:  # noqa: BLE001
                errors += 1
                log.error("no se pudo borrar la carpeta de fotos de un espacio (%s)", type(exc).__name__)
        for uid, sp, legacy in items:
            try:
                enroll.delete_photos(tenant_id, uid, sp, legacy=legacy)
            except Exception as exc:  # noqa: BLE001
                errors += 1
                log.error("no se pudo borrar una foto tras mover/borrar un espacio (%s)", type(exc).__name__)
    if errors:
        log.warning("borrado de fotos tras confirmar: %s errores", errors)


# ------------------------------------------------------------------ escritura
def new_user(event, **campos) -> User:
    """Persona NUEVA en el espacio del evento (no hace `db.add`). `tenant_id` y `space_key` los pone esta función: pasarlos distintos es un error."""
    sk = space_of(event)
    if campos.pop("tenant_id", event.tenant_id) != event.tenant_id or campos.pop("space_key", sk) != sk:
        raise ValueError("new_user: tenant_id/space_key no coinciden con el evento")
    if "id" in campos:
        campos["id"] = str(campos["id"])
    return User(tenant_id=event.tenant_id, space_key=sk, **campos)


def _copy_row(src: User, dst_space: str, with_bio: bool) -> User:
    """Copia de una fila de `users` a otro espacio. Sin rostro salvo `with_bio`; con rostro conserva `face_captured_at` original (el tope de 180 días no se reinicia)."""
    data = {c.key: getattr(src, c.key) for c in User.__table__.columns if c.key not in ("space_key",) + _BIO_FIELDS}
    u = User(space_key=dst_space, **data)
    if with_bio and src.face_encoding:
        u.face_encoding = src.face_encoding          # el listener estampa face_captured_at = ahora...
        u.biometric_consent_at, u.biometric_consent_source = src.biometric_consent_at, src.biometric_consent_source
        u.face_captured_at = src.face_captured_at    # ...y aquí se devuelve el original
    return u


def _ids_of_event(db: Session, event_id: int, space: str) -> list:
    """Cédulas que el evento referencia en ese espacio (cualquiera de las 5 hijas)."""
    union = " UNION ".join(f"SELECT user_id FROM {t} WHERE event_id = :e AND space_key = :s AND user_id IS NOT NULL" for t in CHILD_TABLES)
    return [r[0] for r in db.execute(text(union), {"e": int(event_id), "s": space})]


def _rows(db: Session, tenant_id: str, space: str, ids: list, bio: bool = False) -> dict:
    if not ids:
        return {}
    q = db.query(User).filter(User.tenant_id == tenant_id, User.space_key == space, User.id.in_(ids))
    if bio:
        q = q.options(undefer(User.face_encoding))
    return {u.id: u for u in q}


def _chunks(seq: list, n: int = 1000):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


# ------------------------------------------------------------------ ciclo de vida: mover un evento entre espacios
def preview_move(db: Session, event, new_super_id: Optional[int]) -> dict:
    """Vista previa (no escribe nada) de cambiarle el super evento a un evento: `plan_move` + cuántas personas se copian nuevas, cuántas se fusionan con una
    existente en el destino y cuántas llevan su rostro (aceptación vigente en este evento). Para mostrar antes de pedir la confirmación."""
    from app import consent
    plan = plan_move(event.id, event.status, event.super_event_id, new_super_id)
    out = dict(plan, people=0, new_in_target=0, merged=0, with_face=0)
    if plan["kind"] == "noop":
        return out
    ids = _ids_of_event(db, event.id, plan["old"])
    accepted = consent.accepted_user_ids(db, event.tenant_id, event.id)
    have = set()
    for part in _chunks(ids):
        have |= {r[0] for r in db.query(User.id).filter(User.tenant_id == event.tenant_id, User.space_key == plan["new"], User.id.in_(part))}
    src_face, dst_face = set(), set()
    for part in _chunks(ids):
        src_face |= {r[0] for r in db.query(User.id).filter(User.tenant_id == event.tenant_id, User.space_key == plan["old"], User.id.in_(part),
                                                             User.face_encoding.isnot(None), User.is_biometric_enabled.is_(True))}
        dst_face |= {r[0] for r in db.query(User.id).filter(User.tenant_id == event.tenant_id, User.space_key == plan["new"], User.id.in_(part),
                                                             or_(User.face_encoding.isnot(None), User.is_biometric_enabled.is_(False)))}
    # `with_face` = rostros que de verdad viajan: aceptación vigente aquí y el destino no tiene ya el suyo (ni lo tiene bloqueado), como en `move_event`
    out.update(people=len(ids), merged=len(have & set(ids)), new_in_target=len(set(ids) - have), with_face=len((src_face & accepted) - dst_face))
    return out


BULK_BUSY_MSG = "No se puede mover mientras haya una carga de base en curso en un evento de la base de origen o de destino: espera a que termine ("


def move_event(db: Session, event, old_super_id: Optional[int], new_super_id: Optional[int]) -> dict:
    """Cambia el super evento de un evento y mueve a sus personas al espacio nuevo (no hace commit). `old_super_id` debe ser el valor ACTUAL (control de carrera).

    1. Bloqueado si el evento está «en proceso» (ValueError con el mensaje para el usuario).
    2. Cada persona que el evento referencia en el espacio viejo:
       * si ya existe en el destino: mandan los datos del destino, los vacíos se llenan con los del evento, `extra_fields` = unión con prioridad del destino;
         rostro: el del destino, o el del evento SOLO si hay aceptación vigente en este evento (y es mayor de edad / biometría habilitada);
       * si no existe: se copia la fila, sin rostro salvo aceptación vigente en este evento.
       Las fotos viajan con el rostro (`enroll.copy_photos`).
    3. Las 5 hijas del evento pasan al espacio nuevo.
    4. Se borran las filas del espacio viejo que quedaron sin hijas (y sus fotos); si el espacio viejo ya no lo usa ningún evento, `delete_space_if_empty`.
    Devuelve el resumen (`plan_move` + contadores)."""
    from app import consent, enroll, faces_version, minors
    locked = db.query(Event.super_event_id).filter(Event.id == event.id).with_for_update().one()          # IC: un solo movimiento a la vez por evento
    if (event.super_event_id or None) != (old_super_id or None) or (locked[0] or None) != (old_super_id or None):
        raise ValueError("El evento cambió de super evento mientras tanto: vuelve a abrir la vista previa.")
    plan = plan_move(event.id, event.status, old_super_id, new_super_id)
    if not plan["allowed"]:
        raise ValueError(plan["reason"])
    if plan["kind"] == "noop":
        event.super_event_id = new_super_id
        return dict(plan, people=0, copied=0, merged=0, faces=0, removed=0)
    leased = leased_in_move(db, event, new_super_id)
    if leased:
        raise ValueError("No se puede mover mientras haya eventos de la base de origen o de destino en un servidor local ("
                         + ", ".join(leased[:3]) + ("…" if len(leased) > 3 else "") + "): devuélvelos a internet primero.")
    busy = bulk_in_move(db, event, new_super_id)
    if busy:
        raise ValueError(BULK_BUSY_MSG + ", ".join(busy[:3]) + ("…" if len(busy) > 3 else "") + ").")
    tenant, old, new = event.tenant_id, plan["old"], plan["new"]
    ids = _ids_of_event(db, event.id, old)
    accepted = consent.accepted_user_ids(db, tenant, event.id)
    copied = merged = faces = 0
    to_delete = []          # (cédula, espacio, legacy): se borran DESPUÉS del commit (IB); las copias de fotos sí van antes (no destruyen nada)
    for part in _chunks(ids):
        src_rows, dst_rows = _rows(db, tenant, old, part, bio=True), _rows(db, tenant, new, part, bio=True)
        for uid in part:
            src = src_rows.get(uid)
            if src is None:
                continue
            can_face = uid in accepted and src.is_biometric_enabled and bool(src.face_encoding) and not minors.is_minor(src.birth_date)
            dst = dst_rows.get(uid)
            if dst is None:
                db.add(_copy_row(src, new, with_bio=can_face))
                copied += 1
            else:
                changes = merge_values(_as_dict(dst), _as_dict(src))
                if "extra_fields" in changes:
                    dst.set_extras(changes.pop("extra_fields"))
                for k, v in changes.items():
                    setattr(dst, k, v)
                if not dst.face_encoding and can_face and dst.is_biometric_enabled:
                    dst.face_encoding = src.face_encoding
                    dst.biometric_consent_at, dst.biometric_consent_source = src.biometric_consent_at, src.biometric_consent_source
                    dst.face_captured_at = src.face_captured_at
                else:
                    can_face = False
                if dst.is_biometric_enabled is False or minors.is_minor(dst.birth_date):          # I1: tras fusionar, un menor (o biometría apagada) no conserva rostro en el destino
                    dst.face_encoding = None
                    dst.biometric_consent_at = dst.biometric_consent_source = dst.face_captured_at = None
                    to_delete.append((uid, new, False))
                    can_face = False
                merged += 1
            if can_face:
                faces += 1
                enroll.copy_photos(tenant, uid, old, new, db=db)
    db.flush()
    for t in CHILD_TABLES:
        db.execute(text(f"UPDATE {t} SET space_key = :new WHERE event_id = :e AND tenant_id = :t AND space_key = :old"),
                   {"new": new, "e": event.id, "t": tenant, "old": old})
    event.super_event_id = new_super_id
    db.flush()
    removed = _remove_unreferenced(db, tenant, old, ids)
    delete_space_if_empty(db, tenant, old)
    after_commit_photo_deletes(db, tenant, to_delete)
    faces_version.bump(db, event_ids=[event.id], spaces=[(tenant, sp) for sp in (old, new) if sp != ORPHAN])          # las matrices faciales del evento y de ambos espacios se reconstruyen
    log.info("evento %s movido de espacio %s a %s: %s copiadas, %s fusionadas, %s con rostro, %s borradas del espacio viejo", event.id, old, new, copied, merged, faces, removed)
    return dict(plan, people=len(ids), copied=copied, merged=merged, faces=faces, removed=removed)


def merge_event_into(db: Session, event, super_id: int) -> dict:
    """Evento suelto → super evento `super_id` (fusión). Atajo de `move_event`."""
    return move_event(db, event, None, super_id)


def split_event_out(db: Session, event, old_super_id: int) -> dict:
    """Evento de un super evento → evento suelto (sus personas se copian a su propia base). Atajo de `move_event`."""
    return move_event(db, event, old_super_id, None)


def _as_dict(u: User) -> dict:
    d = {k: getattr(u, k) for k in ("first_name", "last_name", "role", "entity", "phone", "email", "opt_1", "opt_2", "birth_date", "is_biometric_enabled")}
    try:
        d["extra_fields"] = u.get_extras()
    except (ValueError, TypeError):
        d["extra_fields"] = {}
    return d


def _referenced(db: Session, tenant_id: str, space: str, ids: list) -> set:
    union = " UNION ".join(f"SELECT user_id FROM {t} WHERE tenant_id = :t AND space_key = :s AND user_id = ANY(:ids)" for t in CHILD_TABLES)
    return {r[0] for r in db.execute(text(union), {"t": tenant_id, "s": space, "ids": list(ids)})}


def _remove_unreferenced(db: Session, tenant_id: str, space: str, ids: Iterable[str]) -> int:
    """Borra del espacio las filas de esas cédulas que ya no tienen ninguna hija (y sus fotos de ese espacio; la vieja sin espacio solo si la cédula ya no existe en el cliente)."""
    from app import enroll
    ids, n = list(ids), 0
    for part in _chunks(ids):
        gone = sorted(set(part) - _referenced(db, tenant_id, space, part))
        if not gone:
            continue
        db.execute(text("DELETE FROM users WHERE tenant_id = :t AND space_key = :s AND id = ANY(:ids)"), {"t": tenant_id, "s": space, "ids": gone})
        holders = enroll.legacy_holders(db, tenant_id, gone, space)          # C1: la vieja solo se queda si otra fila CON rostro propio puede necesitarla
        after_commit_photo_deletes(db, tenant_id, [(uid, space, uid not in holders) for uid in gone])
        n += len(gone)
    return n


# ------------------------------------------------------------------ copiar personas entre eventos / borrar un espacio
def copy_people(db: Session, src_event, dst_event, ids: Iterable[str]) -> int:
    """Copia personas (por cédula) del espacio de `src_event` al de `dst_event` SIN biometría (ni rostro, ni constancia, ni fotos). Las que ya existen en el destino
    no se tocan. No crea `event_attendees` (eso lo decide quien llama). No hace commit. Devuelve cuántas filas creó."""
    if src_event.tenant_id != dst_event.tenant_id:
        raise ValueError("copy_people: los eventos son de clientes distintos")
    src_sk, dst_sk = space_of(src_event), space_of(dst_event)
    ids = [str(i) for i in dict.fromkeys(ids)]
    if src_sk == dst_sk or not ids:
        return 0
    n = 0
    for part in _chunks(ids):
        have = {r[0] for r in db.query(User.id).filter(User.tenant_id == dst_event.tenant_id, User.space_key == dst_sk, User.id.in_(part))}
        for src in db.query(User).filter(User.tenant_id == src_event.tenant_id, User.space_key == src_sk, User.id.in_([i for i in part if i not in have])):
            db.add(_copy_row(src, dst_sk, with_bio=False))
            n += 1
    db.flush()
    return n


def delete_space_if_empty(db: Session, tenant_id: str, space: str) -> bool:
    """Si NINGÚN evento usa ya el espacio: anonimiza los accesos sin evento de ese espacio (user_id = NULL, space_key = NULL), borra sus personas y la carpeta de
    fotos del espacio (y la foto vieja sin espacio de las cédulas que ya no existan en el cliente). Los objetos `User` ya cargados de ese espacio quedan
    obsoletos (se borran por SQL). Las hijas con evento deben haberse borrado o movido antes
    (si quedara alguna, la llave foránea lo impide y salta el error: es un bug de quien llama). No hace commit. True si lo borró.
    Ojo: con 'x' (huérfanas) siempre borra; solo llamarlo con 'x' a propósito."""
    from app import enroll
    from app.storage import space_photo_prefix
    check(space)
    if event_ids_in_space(db, tenant_id, space):
        return False
    db.execute(text("UPDATE access_logs SET user_id = NULL, space_key = NULL WHERE tenant_id = :t AND space_key = :s AND event_id IS NULL"), {"t": tenant_id, "s": space})
    ids = [r[0] for r in db.execute(text("DELETE FROM users WHERE tenant_id = :t AND space_key = :s RETURNING id"), {"t": tenant_id, "s": space})]
    items = []
    for part in _chunks(ids):
        holders = enroll.legacy_holders(db, tenant_id, part, space)          # C1: la vieja sin espacio solo se queda si otra fila CON rostro propio puede necesitarla
        items += [(uid, space, True) for uid in part if uid not in holders]
    after_commit_photo_deletes(db, tenant_id, items, prefixes=[space_photo_prefix(tenant_id, space)])          # IB: las fotos, DESPUÉS del commit
    log.info("espacio %s del cliente borrado (%s personas)", space, len(ids))
    return True

