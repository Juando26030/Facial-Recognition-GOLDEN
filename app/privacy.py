"""Privacidad de los datos biométricos (Ley 1581 de 2012, art. 5: dato sensible).

Qué se borra: el `face_encoding` de la persona, la constancia de consentimiento asociada y sus fotos (`known_people/<espacio>/<cédula>.jpg` y su pendiente/selfie;
no hay miniaturas). Todo lo demás (nombre, cédula, ingresos, formularios…) se conserva.

Espacios (0188, opción B, 15-dic-2026): cada evento tiene su propia base de personas ('e<evento>'); solo los eventos de un super evento la comparten ('s<super>').
La misma cédula puede tener una fila (y un rostro) por espacio: TODO lo de aquí trabaja por fila (cliente, espacio, cédula), salvo la supresión y la revocación
(`erase_person`, derecho del titular), que aplican a TODAS las filas de la cédula en el cliente.

Retención automática (política de Golden, 2026-09-29; debe coincidir con la Política de Privacidad publicada):
  * El rostro de una fila se borra cuando TODOS los eventos de su espacio en los que está la persona llevan al menos `BIOMETRIC_RETENTION_DAYS_AFTER_EVENT` (7)
    días finalizados (`events.finalized_at`; reabrir un evento reinicia su reloj). Si sigue en un evento abierto o finalizado hace menos de 7 días de ESE
    espacio, se conserva y la regla se aplica cuando cierre ese otro evento. Un evento de OTRO espacio no la retiene (allá su rostro es otra fila).
  * Tope: `BIOMETRIC_MAX_DAYS` (180) días desde la captura (`users.face_captured_at`) aunque algún evento siga abierto (eventos que nunca se finalizan).
  * Una fila sin ningún evento en su espacio (huérfana: se borró el evento o la sacaron de él) se borra a los `BIOMETRIC_RETENTION_DAYS_AFTER_EVENT` (7) días de la
    captura (I2, 6-nov-2026: antes solo por el tope de 180 días, aunque ya no hubiera ningún evento que justificara tener su rostro).
  * (2026-10-06, auditora) «Sigue en otro evento abierto» solo cuenta en los eventos (de su espacio) donde la persona tiene una aceptación vigente en
    `audit_consent_logs`; si nunca aceptó en ninguno de ellos, cuentan todos los suyos del espacio. El tope de 180 días no cambia.
Borrado manual: el admin puede borrar lo biométrico de un evento (`purge_event`); ahí solo se respeta a quien está en OTRO evento abierto CON reconocimiento
facial DEL MISMO ESPACIO (el principio: no romper un evento en curso que usa ese rostro). El derecho de supresión no tiene salvedades.
Fotos de antes de 0188 (sin espacio): se borran cuando la cédula ya no tiene fila en otro espacio del cliente (si no, pueden servirle de respaldo a otro
espacio: las separa `scripts/split_person_photos.py`) y siempre en la supresión/revocación.
"""
import logging
import os
from datetime import timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from app import mass_delete, person_space
from app.models import Event, EventAttendee, User
from app.person_space_core import SPACE_SQL
from app.storage import get_storage
from app.timeutil import utcnow

log = logging.getLogger("golden.privacy")
DEFAULT_DAYS_AFTER_EVENT = 7
DEFAULT_MAX_DAYS = 180


def _days(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw.isdigit() else default


def days_after_event() -> int:
    """Días tras finalizar TODOS los eventos del espacio de la persona (BIOMETRIC_RETENTION_DAYS_AFTER_EVENT, 7 por defecto)."""
    return _days("BIOMETRIC_RETENTION_DAYS_AFTER_EVENT", DEFAULT_DAYS_AFTER_EVENT)


def max_days() -> int:
    """Tope en días desde la captura aunque el evento siga abierto (BIOMETRIC_MAX_DAYS, 180 por defecto)."""
    return _days("BIOMETRIC_MAX_DAYS", DEFAULT_MAX_DAYS)


def _event_people(db: Session, event: Event) -> list:
    """Las filas de `users` (del espacio del evento) de las personas inscritas en el evento."""
    return (db.query(User).join(EventAttendee, person_space.join_on(EventAttendee))
            .filter(EventAttendee.event_id == event.id, User.tenant_id == event.tenant_id, User.space_key == person_space.space_of(event)).all())


def _legacy_ok(db: Session, tenant_id: str, user_id: str, space: str) -> bool:
    """¿Se puede borrar la foto vieja (sin espacio) de la cédula? Sí, salvo que otra fila suya en OTRO espacio del cliente tenga rostro propio (vector o constancia):
    esa podría necesitarla de respaldo. Una copia sin rostro no la retiene (C1, 16-dic-2026; misma regla de `enroll.legacy_deletable`)."""
    from app import enroll
    return enroll.legacy_deletable(db, tenant_id, user_id, space)


def stats(db: Session, event: Event) -> dict:
    """Cuántas personas de este evento tienen datos biométricos guardados (en el espacio del evento) y con qué constancia de autorización."""
    from app import crypto, enroll
    people = _event_people(db, event)
    with_face = [u for u in people if u.face_encoding or enroll.has_photo_for(db, u.tenant_id, u.id, u.space_key)]          # I3: solo fotos de ESTA fila (no la vieja de otro espacio)
    return {"attendees": len(people), "with_biometrics": len(with_face), "encrypted": crypto.enabled(),
            "with_consent": sum(1 for u in with_face if u.biometric_consent_at), "without_consent": sum(1 for u in with_face if not u.biometric_consent_at)}


def _erase(db: Session, user: User) -> bool:
    """Borra lo biométrico de UNA fila (cliente, espacio, cédula): sus fotos de ese espacio (y la vieja sin espacio si ya nadie más la usa), vector y constancia."""
    from app import enroll
    had = bool(user.face_encoding) or enroll.has_photo_for(db, user.tenant_id, user.id, user.space_key)
    enroll.delete_photos(user.tenant_id, user.id, user.space_key, legacy=_legacy_ok(db, user.tenant_id, user.id, user.space_key))      # primero la foto: si falla, el encoding sigue y se puede reintentar
    user.face_encoding = None
    user.biometric_consent_at = None
    user.biometric_consent_source = None
    user.face_captured_at = None
    return had


def erase_minor(db: Session, tenant_id: str, user_id: str) -> int:
    """I1 (16-dic-2026): la persona resultó MENOR de 18 años. La biometría de un menor no se guarda en NINGÚN espacio: borra vector, constancia, hora de captura y
    fotos de TODAS sus filas del cliente (y la foto vieja sin espacio), y deja `is_biometric_enabled = false` en todas. NO registra revocación (no la pidió la
    persona: es la regla de menores). No hace commit. Devuelve cuántas filas tocó."""
    from app import enroll, faces_version
    rows = db.query(User).filter(User.tenant_id == tenant_id, User.id == str(user_id)).order_by(User.space_key).all()          # espacio: global (menor: todas sus filas)
    for i, user in enumerate(rows):
        enroll.delete_photos(tenant_id, str(user_id), user.space_key, all_versions=True, legacy=(i == 0))      # las viejas sin espacio, una sola vez
        user.face_encoding = None
        user.biometric_consent_at = None
        user.biometric_consent_source = None
        user.face_captured_at = None
        user.is_biometric_enabled = False
    if not rows:
        enroll.delete_photos(tenant_id, str(user_id), person_space.ORPHAN, legacy=True)
    if rows:
        faces_version.bump(db, spaces=[(tenant_id, u.space_key) for u in rows])
    return len(rows)


def purge_person(db: Session, event: Event, user_id: str) -> bool:
    """Borra el rostro de UNA persona EN EL ESPACIO DEL EVENTO (no su identidad ni su registro de asistencia; sus filas de otros eventos no se tocan).
    Lo usan «no aceptó / es menor». El derecho de supresión del titular es `erase_person` (todos los espacios). Hace commit."""
    user = person_space.get(db, event, user_id)
    if not user:
        return False
    had = _erase(db, user)
    db.commit()
    return had


def _in_other_open_facial_event(db: Session, user: User, event_id: int):
    """Eventos abiertos (no finalizados) CON reconocimiento facial, distintos de `event_id` y DEL MISMO ESPACIO de la fila, donde sigue la persona."""
    from app import consent
    rows = (db.query(Event.id, Event.event_code, Event.name).join(EventAttendee, EventAttendee.event_id == Event.id)
            .filter(EventAttendee.user_id == user.id, EventAttendee.tenant_id == user.tenant_id, EventAttendee.space_key == user.space_key, Event.id != event_id,
                    Event.status != "finalizado", Event.facial_enabled.is_(True)).all())
    return [(code, name) for eid, code, name in rows if consent.has_acceptance(db, user.tenant_id, user.id, eid)]      # solo cuentan los eventos donde aceptó


@mass_delete.expected_call
def purge_event(db: Session, event: Event) -> dict:
    """Borrado manual (admin+): lo biométrico de las personas de este evento (filas de SU espacio), salvo quien sigue en otro evento ABIERTO con reconocimiento facial
    del mismo espacio. Devuelve cuántas se borraron y cuántas se omitieron, con el motivo (nombres de eventos, nunca de personas)."""
    from app import enroll
    deleted = kept = 0
    other_events = set()
    for user in _event_people(db, event):
        if not (user.face_encoding or enroll.has_photo_for(db, user.tenant_id, user.id, user.space_key)):          # I3: solo fotos de ESTA fila
            continue
        elsewhere = _in_other_open_facial_event(db, user, event.id)
        if elsewhere:
            kept += 1
            other_events.update(f"{code} · {name}" for code, name in elsewhere)
            continue
        _erase(db, user)
        deleted += 1
    event.biometrics_purged_at = utcnow()
    db.commit()
    reason = ("siguen en otro evento abierto con reconocimiento facial: " + "; ".join(sorted(other_events)[:5])) if kept else ""
    return {"deleted": deleted, "kept_in_other_events": kept, "kept_reason": reason}


RETURNED_PURGE_PENDING = "Purga local pendiente"      # marca en `events.sync_error` de un evento devuelto a internet cuya purga local falló a medias (se reintenta sola)


@mass_delete.expected_call
def purge_returned_event(db: Session, event: Event) -> dict:
    """Servidor LOCAL: un evento ya «devuelto a internet» no debe dejar rostros en el portátil (docs/17 § «Lo que NO se borra solo»). Borra foto, vector y marca de
    consentimiento de las personas del evento (filas de su espacio), salvo quien sigue en OTRO evento del mismo espacio todavía bajado de la nube (cloud_event_id
    no nulo). Idempotente; la constancia de consentimiento (`audit_consent_logs`) no se toca. Solo devuelve conteos y NUNCA registra nombres, cédulas ni la ruta
    de una foto (la ruta lleva la cédula)."""
    from app import enroll
    deleted = kept = errors = 0
    for user in _event_people(db, event):
        if not (user.face_encoding or user.biometric_consent_at or enroll.has_any_photo(user.tenant_id, user.id, user.space_key)):
            continue
        elsewhere = (db.query(EventAttendee.id).join(Event, Event.id == EventAttendee.event_id)
                     .filter(EventAttendee.user_id == user.id, EventAttendee.tenant_id == user.tenant_id, EventAttendee.space_key == user.space_key,
                             Event.id != event.id, Event.cloud_event_id.isnot(None)).first())
        if elsewhere:
            kept += 1
            continue
        try:
            _erase(db, user)                               # primero la foto; si falla, el vector sigue y se reintenta
            deleted += 1
        except Exception as exc:  # noqa: BLE001
            errors += 1
            log.error("purga local: no se pudo borrar un rostro (%s); se reintenta", type(exc).__name__)      # solo el tipo del error: la ruta lleva la cédula
    if not errors:
        event.biometrics_purged_at = utcnow()
    db.commit()
    return {"deleted": deleted, "kept_in_other_events": kept, "errors": errors}


# Quién tiene lo biométrico vencido, POR FILA (cliente, espacio, cédula). Regla A: tiene eventos en su espacio y NINGUNO está abierto ni finalizado hace menos
# de :after días. Regla B (tope): capturado hace más de :cap días. `(tenant_id, space_key, id) > (...)` recorre por claves: una fila que falla no se vuelve a pedir
# en esta corrida. Las inscripciones cuentan solo con `a.space_key = u.space_key` (un evento de otro espacio no retiene esta fila).
_EXPIRED_SQL = text(f"""
WITH last AS (
  SELECT DISTINCT ON (tenant_id, user_id, event_id) tenant_id, user_id, event_id, (reason = 'consent' AND accepted_biometric AND confirmed_adult) AS ok
  FROM audit_consent_logs ORDER BY tenant_id, user_id, event_id, consent_timestamp_utc DESC, id DESC),
acc AS (SELECT l.tenant_id, l.user_id, l.event_id, {SPACE_SQL('e')} AS space_key FROM last l JOIN events e ON e.id = l.event_id WHERE l.ok),
-- Eventos que RETIENEN el rostro de una fila: los de su espacio donde tiene una aceptación vigente; si no tiene aceptación en ninguno del espacio, todos los suyos del espacio.
holding AS (
  SELECT u.tenant_id, u.space_key, u.id AS user_id, a.event_id
  FROM users u JOIN event_attendees a ON a.user_id = u.id AND a.tenant_id = u.tenant_id AND a.space_key = u.space_key
  WHERE EXISTS (SELECT 1 FROM acc WHERE acc.tenant_id = u.tenant_id AND acc.user_id = u.id AND acc.event_id = a.event_id)
     OR NOT EXISTS (SELECT 1 FROM acc WHERE acc.tenant_id = u.tenant_id AND acc.user_id = u.id AND acc.space_key = u.space_key))
SELECT u.tenant_id, u.space_key, u.id,
       ((NOT EXISTS (SELECT 1 FROM event_attendees a WHERE a.user_id = u.id AND a.tenant_id = u.tenant_id AND a.space_key = u.space_key) AND u.face_captured_at <= :after_cut)
        OR (EXISTS (SELECT 1 FROM event_attendees a WHERE a.user_id = u.id AND a.tenant_id = u.tenant_id AND a.space_key = u.space_key)
        AND NOT EXISTS (SELECT 1 FROM holding h JOIN events e ON e.id = h.event_id
                        WHERE h.user_id = u.id AND h.tenant_id = u.tenant_id AND h.space_key = u.space_key
                          AND NOT (e.status = 'finalizado' AND e.finalized_at IS NOT NULL AND e.finalized_at <= :after_cut)))) AS by_event
FROM users u
WHERE (u.face_encoding IS NOT NULL OR u.biometric_consent_at IS NOT NULL OR u.face_captured_at IS NOT NULL)
  AND (u.tenant_id, u.space_key, u.id) > (:last_tenant, :last_space, :last_id)
  AND ((NOT EXISTS (SELECT 1 FROM event_attendees a WHERE a.user_id = u.id AND a.tenant_id = u.tenant_id AND a.space_key = u.space_key) AND u.face_captured_at <= :after_cut)
       OR (EXISTS (SELECT 1 FROM event_attendees a WHERE a.user_id = u.id AND a.tenant_id = u.tenant_id AND a.space_key = u.space_key)
        AND NOT EXISTS (SELECT 1 FROM holding h JOIN events e ON e.id = h.event_id
                        WHERE h.user_id = u.id AND h.tenant_id = u.tenant_id AND h.space_key = u.space_key
                          AND NOT (e.status = 'finalizado' AND e.finalized_at IS NOT NULL AND e.finalized_at <= :after_cut)))
       OR u.face_captured_at <= :cap_cut)
ORDER BY u.tenant_id, u.space_key, u.id
LIMIT :batch
""")  # nosec B608 - SPACE_SQL es una expresión fija del código


@mass_delete.expected_call
def purge_expired(db: Session, now=None, batch: int = 200, dry_run: bool = False) -> dict:
    """Aplica la retención (ver el encabezado) por fila (cliente, espacio, cédula). Idempotente, por lotes y sin bloquear eventos en curso (no toma bloqueos sobre `events`).
    Por fila: PRIMERO se borran las fotos de su espacio del almacenamiento (y la vieja sin espacio si la cédula no tiene filas en otro espacio); si eso falla se
    cuenta el error y NO se toca el encoding (se reintenta en la siguiente corrida: nunca queda un encoding sin su foto ni al revés sin haberse contado). Solo
    devuelve conteos, jamás datos personales."""
    from app import enroll
    now = now or utcnow()
    params = {"after_cut": now - timedelta(days=days_after_event()), "cap_cut": now - timedelta(days=max_days())}
    total = {"people": 0, "objects": 0, "errors": 0, "by_cap": 0}
    last = ("", "", "")
    while True:
        rows = db.execute(_EXPIRED_SQL, {**params, "last_tenant": last[0], "last_space": last[1], "last_id": last[2], "batch": batch}).all()
        if not rows:
            break
        for tenant_id, space, user_id, by_event in rows:
            last = (tenant_id, space, user_id)
            user = db.query(User).filter(User.id == user_id, User.tenant_id == tenant_id, User.space_key == space).first()
            if user is None:
                continue
            try:
                if enroll.has_any_photo(tenant_id, user_id, space):
                    total["objects"] += 1
                    if not dry_run:
                        enroll.delete_photos(tenant_id, user_id, space, legacy=_legacy_ok(db, tenant_id, user_id, space))
            except Exception as exc:  # noqa: BLE001 — se reintenta en la siguiente hora
                total["errors"] += 1
                log.error("no se pudo borrar una foto biométrica (%s; se reintenta en la siguiente corrida)", type(exc).__name__)      # sin traza: la ruta lleva la cédula
                continue
            if not dry_run:
                user.face_encoding = None
                user.biometric_consent_at = None
                user.biometric_consent_source = None
                user.face_captured_at = None
            total["people"] += 1
            total["by_cap"] += 0 if by_event else 1
        db.commit()
    return total


# ------------------------------------------------------------------ supresión individual y revocación (L4)
REVOCATION_TEXT = "Revocación de la autorización o supresión de datos solicitada por la persona y atendida por el personal autorizado de Golden."
NOT_IMMEDIATE = ["versiones no vigentes de las fotos en Cloud Storage (se eliminan solas en 1 día)", "historial de la base de datos (Neon, 1 día)",
                 "copias de seguridad de recuperación técnica (se sobrescriben en un ciclo de hasta 30 días)",
                 "dispositivos sin conexión: su copia local se actualiza en la próxima sincronización"]
_FILE_KEYS = ("stored",)


def is_suppressed(db: Session, tenant_id: str, cedula: str) -> bool:
    """¿Esta cédula pidió la supresión total? (evita volver a crearla por error en una carga, un alta o una inscripción)."""
    from app import consent
    from app.models import SuppressedPerson
    return db.get(SuppressedPerson, (tenant_id, consent.cedula_hash(cedula))) is not None


def _stored_files(data_json: str) -> list:
    """Archivos adjuntos (`stored`) dentro del JSON de una inscripción, a cualquier profundidad."""
    import json
    out = []

    def walk(x):
        if isinstance(x, dict):
            if x.get("stored"):
                out.append(str(x["stored"]))
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    try:
        walk(json.loads(data_json or "{}"))
    except ValueError:
        pass
    return out


def _purge_person_jobs(db: Session, tenant: str, uid: str) -> int:
    """E2: borra de la cola los trabajos que aún llevan a esta persona (con la cédula en claro, de antes, o con su referencia sellada). Los terminados ya no la llevan (`jobs.scrub_payload`)."""
    import json

    from app import jobs
    from app.models import Job
    n = 0
    for job in db.query(Job).filter(Job.kind.in_(("face_enroll", "consent_receipt")), Job.payload_json.like(f'%"{tenant}"%')).all():
        try:
            data = json.loads(job.payload_json)
            same = data.get("tenant_id") == tenant and any(k in data for k in jobs.PERSON_KEYS) and jobs.payload_user_id(data) == uid
        except (ValueError, KeyError):
            continue
        if same:
            db.delete(job)
            n += 1
    return n


def erase_person(db: Session, event: Event, user_id: str, scope: str) -> dict:
    """Derecho del titular (decisión de Juan David, 15-dic-2026: aplica a TODAS las filas de la cédula en TODOS los espacios del cliente, no solo al del evento).
    `scope='biometric'` = REVOCACIÓN: borra vector y fotos (todas las versiones posibles, de cada espacio y las viejas sin espacio), `is_biometric_enabled=false` en
    cada fila y registra la `revocation` (en este evento); la persona sigue entrando por cédula/QR.
    `scope='all'` además borra sus datos personales (todas sus filas de users, asistencia, impresiones, movimientos de áreas, entregas de inventario, invitaciones, listas de formularios y adjuntos),
    vacía los datos de sus inscripciones (la inscripción y su pago se conservan) y deja `payer_email` en NULL, ANONIMIZA sus `access_logs` de forma irreversible (se desvincula la persona; queda
    hora, tipo de ingreso y evento) y guarda solo la huella de la cédula para no re-cargarla. NO toca `audit_consent_logs` (3 años, bloqueado) ni lo demás de `form_payments` (10 años, bloqueado).
    Devuelve conteos y lo que NO se pudo borrar al instante; nunca datos personales."""
    from app import consent, enroll, faces_version
    from app.models import SuppressedPerson
    tenant, uid = event.tenant_id, str(user_id)
    users = db.query(User).filter(User.id == uid, User.tenant_id == tenant).order_by(User.space_key).all()
    if not users:
        return {"found": False}
    result = {"found": True, "scope": scope, "had_biometrics": any(bool(u.face_encoding) for u in users), "versions_not_deleted": 0, "spaces": len(users)}
    for i, user in enumerate(users):
        result["versions_not_deleted"] += enroll.delete_photos(tenant, uid, user.space_key, all_versions=True, legacy=(i == 0))      # las viejas sin espacio, una sola vez
        user.face_encoding = None
        user.biometric_consent_at = None
        user.biometric_consent_source = None
        user.face_captured_at = None
        user.is_biometric_enabled = False
    consent.record(db, tenant_id=tenant, user_id=uid, event_id=event.id, version="revocation", legal_text_hash=consent.text_hash(REVOCATION_TEXT), accepted=False, adult=True, reason="revocation",
                   device="purga")
    if scope == "all":
        p = {"t": tenant, "u": uid}
        events_of_tenant = "(SELECT id FROM events WHERE tenant_id = :t)"
        subs = db.execute(text(f"SELECT id, form_id, data_json FROM form_submissions WHERE person_id = :u AND event_id IN {events_of_tenant}"), p).all()  # nosec B608 - tablas/subconsultas fijas en el código; la cédula y el tenant van enlazados (:u, :t)
        for _sid, form_id, data_json in subs:
            for stored in _stored_files(data_json):
                from app.storage import form_file_key
                result["versions_not_deleted"] += get_storage().delete_all_versions(form_file_key(tenant, form_id, stored))
        result["submissions_emptied"] = db.execute(text(f"UPDATE form_submissions SET data_json = '{{}}', sensitive_json = NULL, person_id = NULL WHERE person_id = :u AND event_id IN {events_of_tenant}"), p).rowcount  # nosec B608 - tablas/subconsultas fijas en el código; la cédula y el tenant van enlazados (:u, :t)
        forms_of_tenant = f"(SELECT id FROM web_forms WHERE event_id IN {events_of_tenant})"  # nosec B608 - subconsulta fija en el código
        db.execute(text(f"DELETE FROM form_people WHERE person_id = :u AND form_id IN {forms_of_tenant}"), p)  # nosec B608 - tablas/subconsultas fijas en el código; la cédula y el tenant van enlazados (:u, :t)
        db.execute(text(f"DELETE FROM form_invites WHERE person_id = :u AND form_id IN {forms_of_tenant}"), p)  # nosec B608 - tablas/subconsultas fijas en el código; la cédula y el tenant van enlazados (:u, :t)
        db.execute(text(f"UPDATE form_payments SET payer_email = NULL WHERE person_id = :u AND event_id IN {events_of_tenant}"), p)      # contacto fuera; el resto del pago se conserva (10 años, bloqueado)  # nosec B608 - tablas/subconsultas fijas en el código; la cédula y el tenant van enlazados (:u, :t)
        result["jobs_deleted"] = _purge_person_jobs(db, tenant, uid)
        for table in ("event_attendees", "print_logs", "area_movements", "inventory_deliveries", "web_acceptances"):      # E2: web_acceptances lleva la cédula (user_id); todas las filas de todos los espacios
            db.execute(text(f"DELETE FROM {table} WHERE user_id = :u AND tenant_id = :t"), p)  # nosec B608 - tablas/subconsultas fijas en el código; la cédula y el tenant van enlazados (:u, :t)
        result["access_logs_anonymized"] = db.execute(text("UPDATE access_logs SET user_id = NULL, space_key = NULL WHERE user_id = :u AND tenant_id = :t"), p).rowcount
        db.execute(text("DELETE FROM person_change_log WHERE user_id = :u AND tenant_id = :t"), p)      # historial de datos modificados (Fase 10 E): se va con la persona
        db.execute(text("DELETE FROM event_dependents WHERE holder_id = :u AND tenant_id = :t"), p)      # 0161: sus dependientes (los registró ella) se van con ella
        db.execute(text("DELETE FROM person_changes WHERE user_id = :u AND tenant_id = :t AND kind = 'birth_date'"), p)
        db.execute(text("UPDATE accept_mail_log SET user_id = NULL WHERE user_id = :u AND tenant_id = :t"), p)      # el registro de envíos se conserva sin la persona
        db.execute(text("UPDATE person_changes SET user_id = NULL WHERE user_id = :u AND tenant_id = :t"), p)      # el historial del estado de registro se conserva sin la persona
        db.flush()
        for user in users:
            db.delete(user)
        if db.get(SuppressedPerson, (tenant, consent.cedula_hash(uid))) is None:
            db.add(SuppressedPerson(tenant_id=tenant, cedula_hash=consent.cedula_hash(uid)))
    faces_version.bump(db, tenant_id=tenant)                       # todos los espacios del cliente: el reconocimiento recarga su matriz; la versión del roster local cambia sola
    db.commit()
    result["not_immediate"] = NOT_IMMEDIATE if scope == "all" or result["had_biometrics"] else NOT_IMMEDIATE[2:]
    return result
