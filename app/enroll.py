"""Inscripción del rostro DESPUÉS de la aceptación de la persona (camino A del quiosco y camino B de /aceptar): la foto (captura en vivo o selfie) se guarda cifrada y el VECTOR se calcula
en una tarea en segundo plano, con 25 jitters: la puerta nunca espera ese cálculo. Reglas:
  * Nunca se calcula el vector de alguien sin una aceptación vigente registrada en `audit_consent_logs` para ese evento (se vuelve a comprobar al ejecutar la tarea).
  * Menores de 18 años: nada (ni foto ni vector).
  * Si no se detecta un rostro, la foto se borra: no queda nada guardado.
Idempotente (una tarea repetida da el mismo resultado)."""
import json
import logging

from sqlalchemy import text

from app import consent, faces, jobs, minors, personform
from app.database import SessionLocal
from app.models import Event
from app.storage import get_storage, legacy_photo_key, photo_key
from app.timeutil import utcnow

log = logging.getLogger("golden.enroll")
SOURCE = "aceptacion_persona"


PENDING_SUFFIX = ".pending.jpg"
SELFIE_SUFFIX = ".selfie.jpg"

# 0188 (opción B): las fotos viven POR ESPACIO de personas (app/person_space.py): `<prefijo>/<cliente>/known_people/<espacio>/<cédula>.jpg`. Las fotos de antes
# (sin espacio, `storage.legacy_photo_key`) solo se leen como respaldo (`resolve_photo`) y se borran en las supresiones (`delete_photos(..., legacy=True)`).
# `space` es SIEMPRE obligatorio: una foto en el espacio equivocado sería la cara de la persona en otro evento.


def _swap_suffix(key: str, suffix: str) -> str:
    return key[: -len(".jpg")] + suffix


def pending_photo_key(tenant_id: str, user_id: str, space: str) -> str:
    """Clave de la selfie «pendiente de verificar» (revisión de seguridad 22-nov, hallazgo 5): la misma carpeta y prefijo biométrico que la foto de registro, con sufijo `.pending.jpg`. Nunca se muestra al operador ni viaja entre entornos."""
    return _swap_suffix(photo_key(tenant_id, str(user_id), space), PENDING_SUFFIX)


def selfie_photo_key(tenant_id: str, user_id: str, space: str) -> str:
    """Clave de la selfie desde el celular YA VERIFICADA por el personal cuando la persona tenía otra foto de registro (23-nov-2026, pedido de Juan David): NO reemplaza a la de registro, se conservan las dos y «Editar»
    las muestra como historial. Mismo prefijo biométrico que la vigente, así que toda purga, supresión y cambio de cédula la cubre por `photo_keys`."""
    return _swap_suffix(photo_key(tenant_id, str(user_id), space), SELFIE_SUFFIX)


def photo_keys(tenant_id: str, user_id: str, space: str) -> tuple:
    """Todas las claves biométricas de imagen de una persona EN UN ESPACIO: la vigente, la pendiente y la selfie verificada."""
    return (photo_key(tenant_id, str(user_id), space), pending_photo_key(tenant_id, user_id, space), selfie_photo_key(tenant_id, user_id, space))


def legacy_photo_keys(tenant_id: str, user_id: str) -> tuple:
    """Las mismas tres claves con la ruta de ANTES de 0188 (sin espacio). Solo lectura de respaldo y borrado en supresiones."""
    base = legacy_photo_key(tenant_id, str(user_id))
    return (base, _swap_suffix(base, PENDING_SUFFIX), _swap_suffix(base, SELFIE_SUFFIX))


_OWN_BIO = "(face_encoding IS NOT NULL OR biometric_consent_at IS NOT NULL)"          # «tiene rostro propio»: vector o constancia (la hora de captura sola no cuenta)


def legacy_allowed(db, tenant_id: str, user_id: str, space: str) -> bool:
    """¿La fila (cliente, espacio, cédula) puede usar la foto VIEJA sin espacio (antes de 0188) como respaldo? Regla simple y segura (16-dic-2026): solo si la fila
    EXISTE en ese espacio y (a) tiene rostro propio (vector o constancia; la hora de captura sola NO cuenta: la migración solo deja rostro a la fila hogar con
    aceptación/pre-cálculo y a las copias con aceptación vigente en su espacio) o (b) es la ÚNICA fila de esa cédula en el cliente (la persona de siempre, sin
    otros espacios). Así una persona creada DESPUÉS de 0188 en otro evento suelto, sin nada biométrico, no hereda la foto de otro evento. Son las mismas filas
    «destino» de scripts/split_person_photos.py (que corre sola cada hora en el Job de ops)."""
    rows = db.execute(text(f"SELECT space_key, {_OWN_BIO} FROM users WHERE tenant_id = :t AND id = :u"), {"t": tenant_id, "u": str(user_id)}).all()
    own = [bool(bio) for sk, bio in rows if sk == space]
    return bool(own) and (own[0] or len(rows) == 1)


def legacy_deletable(db, tenant_id: str, user_id: str, space: str) -> bool:
    """¿Se puede borrar la foto VIEJA sin espacio de la cédula al quitar lo biométrico (o la fila) del espacio `space`? Sí, salvo que exista OTRA fila de la cédula
    en otro espacio del cliente CON rostro propio (vector o constancia): esa sí puede necesitarla de respaldo. Una copia sin rostro no la retiene (C1, 16-dic-2026)."""
    return not legacy_holders(db, tenant_id, [user_id], space)


def legacy_holders(db, tenant_id: str, user_ids, space: str) -> set:
    """De esas cédulas, las que tienen fila CON rostro propio en un espacio distinto de `space` (su foto vieja NO se borra). Por lotes."""
    ids, out = [str(u) for u in user_ids], set()
    for i in range(0, len(ids), 1000):
        part = ids[i:i + 1000]
        out |= {r[0] for r in db.execute(text(f"SELECT DISTINCT id FROM users WHERE tenant_id = :t AND id = ANY(:ids) AND space_key <> :s AND {_OWN_BIO}"),
                                         {"t": tenant_id, "ids": part, "s": space})}
    return out


def resolve_photo(tenant_id: str, user_id: str, space: str, *, db):
    """Clave de la foto de registro VIGENTE de la persona en ese espacio: la del espacio; si no existe, la vieja sin espacio SOLO si la fila puede usarla
    (`legacy_allowed`: personas de antes de 0188); None si no hay ninguna. `db` obligatorio (a propósito): sin él no se puede decidir el respaldo."""
    st = get_storage()
    key = photo_key(tenant_id, str(user_id), space)
    if st.exists(key):
        return key
    old = legacy_photo_key(tenant_id, str(user_id))
    return old if st.exists(old) and legacy_allowed(db, tenant_id, user_id, space) else None


def has_any_photo(tenant_id: str, user_id: str, space: str) -> bool:
    """¿Hay alguna imagen biométrica de la persona para ese espacio (incluida la vieja sin espacio, que todavía le sirve de respaldo)?"""
    st = get_storage()
    return any(st.exists(k) for k in photo_keys(tenant_id, user_id, space) + legacy_photo_keys(tenant_id, user_id))


def has_photo_for(db, tenant_id: str, user_id: str, space: str) -> bool:
    """¿La fila tiene alguna imagen biométrica QUE LE PERTENEZCA en ese espacio? (las del espacio, o la vieja sin espacio solo si `resolve_photo` se la da). Para
    contar y decidir purgas por fila (`privacy.stats`/`purge_event`): una foto vieja de OTRO espacio no cuenta."""
    st = get_storage()
    return any(st.exists(k) for k in photo_keys(tenant_id, user_id, space)) or resolve_photo(tenant_id, user_id, space, db=db) is not None


def delete_photos(tenant_id: str, user_id: str, space: str, all_versions: bool = False, *, legacy: bool) -> int:
    """Borra la foto vigente, la pendiente y la selfie de la persona EN ESE ESPACIO (helper único de todas las purgas y supresiones). Con `all_versions` también las versiones
    no vigentes del bucket; devuelve cuántas no se pudieron borrar. `legacy` (obligatorio, a propósito): True también borra las de antes de 0188 (sin espacio), que
    pueden estar sirviendo de respaldo a OTROS espacios de la misma cédula: solo en supresión/revocación (que aplica a todos los espacios) o cuando ya no queda
    ninguna fila de esa cédula en el cliente."""
    st, failed = get_storage(), 0
    keys = photo_keys(tenant_id, user_id, space) + (legacy_photo_keys(tenant_id, user_id) if legacy else ())
    for k in keys:
        if all_versions:
            failed += st.delete_all_versions(k)
        else:
            st.delete(k)
    return failed


def move_photos(tenant_id: str, old_id: str, new_id: str, space: str, *, legacy: bool = False, copy_only: bool = False) -> bool:
    """Cambio de cédula DENTRO de un espacio: la foto vigente, la pendiente y la selfie siguen a la persona. Si en el espacio no había foto pero sí una vieja sin
    espacio Y la fila podía usarla (`legacy`: `legacy_allowed` calculado ANTES de renombrar), se COPIA (no se mueve: puede servirle a otro espacio de la cédula
    anterior) a la clave nueva del espacio. Devuelve True si copió la vieja (quien llama asegura `face_captured_at`). `copy_only`: las del espacio también se
    COPIAN (quien llama borra las viejas después del commit, `person_space.after_commit_photo_deletes`)."""
    st, copied = get_storage(), False
    for old, new in zip(photo_keys(tenant_id, old_id, space), photo_keys(tenant_id, new_id, space)):
        if st.exists(old):
            if copy_only:
                if not st.exists(new):
                    st.put(new, st.get(old))
            else:
                st.move(old, new)
    if not legacy:
        return False
    for old, new in zip(legacy_photo_keys(tenant_id, old_id), photo_keys(tenant_id, new_id, space)):
        if not st.exists(new) and st.exists(old):
            st.put(new, st.get(old))
            copied = True
    return copied


def copy_photos(tenant_id: str, user_id: str, src_space: str, dst_space: str, *, db) -> int:
    """Copia las imágenes de la persona de un espacio a otro (fusión/separación de un evento con aceptación vigente; app/person_space.py). La vigente sale de
    `resolve_photo` (respaldo a la vieja). No pisa lo que ya exista en el destino. Devuelve cuántas copió. Las bytes van tal cual (cifradas igual)."""
    st, n = get_storage(), 0
    src_main = resolve_photo(tenant_id, user_id, src_space, db=db)
    pairs = [(src_main, photo_key(tenant_id, str(user_id), dst_space))] if src_main else []
    pairs += [(pending_photo_key(tenant_id, user_id, src_space), pending_photo_key(tenant_id, user_id, dst_space)),
              (selfie_photo_key(tenant_id, user_id, src_space), selfie_photo_key(tenant_id, user_id, dst_space))]
    for src, dst in pairs:
        if st.exists(src) and not st.exists(dst):
            st.put(dst, st.get(src))
            n += 1
    return n


def promote_pending(db, tenant_id: str, user_id: str, event_id: int, space: str) -> bool:
    """La persona quedó verificada: la selfie pendiente se CONSERVA como segunda foto (`selfie_photo_key`) junto a la de registro, que sigue vigente (no se reemplaza nada; «Editar» muestra las dos). Si aún no hay vector,
    se encola su cálculo desde la foto vigente. No hace commit. False si no había pendiente. `space` = espacio del evento (person_space.space_of(event))."""
    st, pend = get_storage(), pending_photo_key(tenant_id, user_id, space)
    if not st.exists(pend):
        return False
    st.move(pend, selfie_photo_key(tenant_id, user_id, space))
    db.execute(text("UPDATE users SET face_captured_at = COALESCE(face_captured_at, :n) WHERE id = :u AND tenant_id = :t AND space_key = :s"),
               {"n": utcnow(), "u": str(user_id), "t": tenant_id, "s": space})
    jobs.enqueue(db, "face_enroll", {"tenant_id": tenant_id, "uref": jobs.person_ref(user_id), "event_id": int(event_id)}, max_attempts=3)      # idempotente: si ya hay vector, la tarea no hace nada
    return True


def status(db, tenant_id: str, user_id: str, space: str) -> str:
    """'ready' (hay vector en ese espacio) | 'pending' (hay foto, falta el vector) | 'none'."""
    row = db.execute(text("SELECT face_encoding IS NOT NULL FROM users WHERE id = :u AND tenant_id = :t AND space_key = :s"),
                     {"u": str(user_id), "t": tenant_id, "s": space}).first()
    if row and row[0]:
        return "ready"
    return "pending" if resolve_photo(tenant_id, user_id, space, db=db) else "none"      # la pendiente NO cuenta: no es la foto de registro


@jobs.handler("face_enroll")
def run_enroll(payload: dict) -> None:
    tenant, uid, event_id = payload["tenant_id"], jobs.payload_user_id(payload), int(payload["event_id"])
    from app import crypto, person_space
    with SessionLocal() as db:
        event = db.get(Event, event_id)
        if event is None or event.tenant_id != tenant:
            return                                             # el evento ya no existe: no hay espacio al que inscribir (sus fotos las borró quien borró el evento)
        space = person_space.space_of(event)                   # el espacio se calcula AL EJECUTAR: si el evento cambió de super evento entre tanto, va al espacio vigente
        user = person_space.get(db, event, uid)
        if user is not None and user.face_encoding:
            return                                             # idempotente: un reintento (o una tarea repetida) no recalcula ni duplica el vector
        if user is None or minors.is_minor(user.birth_date) or not consent.has_acceptance(db, tenant, uid, event_id) or personform.user_flow(db, event, uid).get("facial_off"):
            delete_photos(tenant, uid, space, legacy=False)    # sin aceptación vigente (o revocó entre tanto, o es menor, o su categoría no usa reconocimiento facial): no se calcula nada y no queda foto en ESTE espacio
            return
        key = resolve_photo(tenant, uid, space, db=db)
        arr = crypto.read_array(key) if key else None
        encodings = faces.extract(arr, is_registration=True) if arr is not None else None
        if not encodings:
            if key and key == photo_key(tenant, str(uid), space):          # la vieja sin espacio puede servirle a otro espacio: esa no se borra aquí
                get_storage().delete(key)
            log.info("inscripción facial: no se detectó un rostro (se borró la foto)")
            return
        user.face_encoding = json.dumps(encodings)
        user.biometric_consent_at, user.biometric_consent_source = utcnow(), SOURCE
        user.is_biometric_enabled = True
        db.commit()


def maybe_enqueue(db, tenant_id: str, user_id: str, event_id: int) -> bool:
    """Tras una aceptación: si la persona ya tiene una FOTO guardada (carga masiva o alta) pero aún no vector, se encola el cálculo (el vector nunca se calcula antes de aceptar). No hace commit."""
    from app import person_space
    if status(db, tenant_id, user_id, person_space.space_of_event_id(db, event_id)) != "pending":
        return False
    jobs.enqueue(db, "face_enroll", {"tenant_id": tenant_id, "uref": jobs.person_ref(user_id), "event_id": int(event_id)}, max_attempts=3)
    return True
