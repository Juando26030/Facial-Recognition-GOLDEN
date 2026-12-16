"""«Código» opcional por evento (0140): un serial aparte de la cédula que identifica a la persona al escanear su QR.

Reglas (pedido de Juan David, 12-nov-2026):
- El evento decide si lo usa (`Event.code_enabled`) y si es obligatorio al registrar (`Event.code_required`).
- El código vive en `EventAttendee.code` (por persona y evento). Es único dentro del evento SIN distinguir mayúsculas y NUNCA puede ser igual a una identificación
  (ni la de una persona del cliente, ni la de una de este evento); y a la inversa, no se puede registrar una identificación igual a un código ya usado en el evento.
- Al escanear se busca primero por identificación y, si no está y el evento usa código, por código. Un código que no existe se trata igual que una cédula que no existe.

Solo lógica de datos: no hace commit (lo hace quien llama) y no escribe en logs (ni cédulas ni códigos).
"""
from typing import Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app import person_space
from app.models import Event, EventAttendee, User

MAX_CODE_LENGTH = 64


# 30-nov-2026 (Juan David): en el evento 23164001 quedaron códigos «na», «N/A» y «N/A A» (el código era obligatorio y se escribió cualquier cosa para pasar). No son códigos.
_PLACEHOLDERS = {"na", "naa", "no", "noaplica", "ninguno", "ninguna", "sin", "sincodigo", "sc", "nn", "null", "none", "x", "xx", "xxx", "nd", "ns", "nr"}


def is_placeholder(code) -> bool:
    """«N/A», «na», «ninguno», «sin código», solo símbolos o solo ceros: texto de relleno, no un código."""
    import unicodedata
    text = unicodedata.normalize("NFKD", str(code or "")).encode("ascii", "ignore").decode().lower()
    key = "".join(ch for ch in text if ch.isalnum())
    return not key or key in _PLACEHOLDERS or set(key) == {"0"}


class CodeError(ValueError):
    """El código no es válido; el mensaje se muestra tal cual al usuario (español, sin datos personales)."""


def normalize(value) -> str:
    """Código limpio: sin espacios en los extremos. Vacío = sin código."""
    return str(value or "").strip()


def _holder(db: Session, event: Event, code: str) -> Optional[EventAttendee]:
    return db.query(EventAttendee).filter(EventAttendee.event_id == event.id, func.lower(EventAttendee.code) == code.lower()).first()


def validate(db: Session, event: Event, code, user_id: Optional[str] = None) -> str:
    """Devuelve el código limpio o lanza `CodeError`. `user_id` = la persona que lo recibe (puede conservar el suyo). Código vacío = '' (sin código)."""
    code = normalize(code)
    if not code:
        return ""
    if len(code) > MAX_CODE_LENGTH:
        raise CodeError(f"El código es demasiado largo (máximo {MAX_CODE_LENGTH} caracteres)")
    if is_placeholder(code):
        raise CodeError(f"«{code[:20]}» no es un código válido: escribe el código real de la persona")
    if user_id is not None and code.lower() == str(user_id).strip().lower():
        raise CodeError("El código no puede ser igual a la identificación de la persona")
    taken_by_id = db.query(User.id).filter(User.tenant_id == event.tenant_id, User.space_key == person_space.space_of(event), func.lower(User.id) == code.lower()).first()
    if taken_by_id:
        raise CodeError("Ese código es igual a una identificación ya registrada: usa otro")
    holder = _holder(db, event, code)
    if holder and (user_id is None or holder.user_id != user_id):
        raise CodeError("Ese código ya está asignado a otra persona de este evento")
    return code


def id_collides_with_code(db: Session, event: Event, user_id) -> bool:
    """¿La identificación que se va a registrar es igual a un código ya usado en el evento? (con el código apagado nunca choca)."""
    if not event.code_enabled:
        return False
    user_id = str(user_id or "").strip()
    return bool(user_id) and _holder(db, event, user_id) is not None


def require_free_id(db: Session, event: Event, user_id) -> None:
    if id_collides_with_code(db, event, user_id):
        raise CodeError("Esa identificación es igual a un código ya asignado en este evento: revisa el número")


def set_code(db: Session, event: Event, user_id: str, code, *, required: Optional[bool] = None) -> Optional[str]:
    """Fija (o borra, con vacío) el código de la persona en el evento. Con `required` (por defecto el del evento) y el código activo, no se puede dejar vacío al ASIGNAR por primera vez.
    Devuelve el código guardado (None = sin código). La persona debe estar en el evento (`EventAttendee`)."""
    if not event.code_enabled:
        raise CodeError("Este evento no usa código")
    row = db.query(EventAttendee).filter_by(event_id=event.id, user_id=user_id).first()
    if row is None:
        raise CodeError("La persona no está en este evento")
    clean = validate(db, event, code, user_id)
    must = event.code_required if required is None else required
    if must and not clean:
        raise CodeError("En este evento el código es obligatorio")
    row.code = clean or None
    db.flush()
    return row.code


# 0169 (26-nov-2026, Juan David): cómo se busca a la persona, POR PANTALLA (Parámetros › Campos › Código de la persona).
SEARCH_MODES = {
    "id_first": "Primero la cédula y luego el código",
    "code_first": "Primero el código y luego la cédula",
    "code_only": "Solo por código",
    "id_only": "Solo por cédula",
}
MODULES = {"registro": "code_search_registro", "inventario": "code_search_inventario", "zonas": "code_search_zonas"}


def search_mode(event: Event, module: str) -> str:
    """Modo de búsqueda de una pantalla. Sin «Usar código» siempre es por cédula ('id_first': el código no existe)."""
    if not getattr(event, "code_enabled", False):
        return "id_first"
    mode = getattr(event, MODULES.get(module, "code_search_registro"), None) or "id_first"
    return mode if mode in SEARCH_MODES else "id_first"


def find_user(db: Session, event: Event, value, module: str = "registro") -> Tuple[Optional[User], str]:
    """Busca a la persona por lo que trae el escaneo o lo digitado, según el modo de ESA pantalla (`module`: registro | inventario | zonas).
    Devuelve (User | None, vía) con vía = 'id' | 'code' | ''. La identificación puede ser de cualquier persona del ESPACIO del evento (el evento suelto o su super evento, app/person_space.py); el código, solo de este evento."""
    value = normalize(value)
    if not value:
        return None, ""
    mode = search_mode(event, module)

    def by_code():
        row = _holder(db, event, value)
        return person_space.users_q(db, event).filter(User.id == row.user_id).first() if row else None

    def by_id():
        return person_space.users_q(db, event).filter(User.id == value).first()

    if mode == "code_only":          # 0168: solo por código (lo que se ESCANEA o se escribe en el buscador)
        user = by_code()
        if user:
            return user, "code"
        # Hotfix 26-nov-2026: la pantalla ya encontró a la persona por su código y al ENTREGAR / ACREDITAR / REGISTRAR manda su identificación; sin esto respondía
        # «no está en la base» en vez del motivo real (p. ej. el límite por persona). Solo cuenta si la persona está inscrita en ESTE evento.
        inscribed = db.query(EventAttendee.user_id).filter(EventAttendee.event_id == event.id, EventAttendee.user_id == value).first()
        user = by_id() if inscribed else None
        return (user, "id") if user else (None, "")
    if mode == "id_only":          # 0169: solo por cédula; el código no se mira
        user = by_id()
        return (user, "id") if user else (None, "")
    if mode == "code_first":          # 0166: prioridad al código
        user = by_code()
        if user:
            return user, "code"
    user = by_id()
    if user:
        return user, "id"
    if mode == "id_first" and getattr(event, "code_enabled", False):          # con «Usar código» apagado el código no existe (aunque haya quedado guardado)
        user = by_code()
        if user:
            return user, "code"
    return None, ""


def code_of(db: Session, event: Event, user_id: str) -> Optional[str]:
    row = db.query(EventAttendee.code).filter(EventAttendee.event_id == event.id, EventAttendee.user_id == user_id).first()
    return row[0] if row else None


# ------------------------------------------------------------------------------------------------ código enlazado a un campo existente (0187, 15-dic-2026)
# «¿Ya existe en tu base con otro nombre de campo?»: el evento puede decir que su código ES un campo de la persona (Cargo, Entidad, Tipo de asistente o un opcional con rótulo).
# `EventAttendee.code` sigue siendo lo que leen la búsqueda, la escarapela y los reportes: se llena y se mantiene al día DESDE ese campo (carga masiva, Registrar y Editar).
# Sin enlace (`events.code_source_field` vacío) todo funciona exactamente como antes.
LINK_FIXED_FIELDS = ("role", "entity", "opt_1")
# Encabezados de la carga masiva (en minúsculas, como los normaliza la carga) de los campos fijos enlazables.
LINK_FIXED_HEADERS = {"role": ("cargo",), "entity": ("entidad", "empresa"), "opt_1": ("tipo de asistente", "tipo_asistente")}


def deleted_field_keys(event: Event, fresh: bool = False) -> set:
    """Campos del evento marcados como BORRADOS (event_field_configs.field_type == 'deleted'; p. ej. «Tipo de asistente» en los eventos nuevos): no se pueden enlazar ni usar en el inventario.
    Se guarda en la instancia del evento (la comprobación corre por fila en las cargas); `fresh=True` vuelve a leer. Sin sesión (objeto suelto) = ninguno."""
    from sqlalchemy.orm import object_session
    from app.models import EventFieldConfig
    cached = event.__dict__.get("_gw_deleted_keys")
    if cached is not None and not fresh:
        return cached
    try:
        db = object_session(event)
    except Exception:          # objeto suelto que no es del modelo (pruebas con objetos simples): sin sesión
        db = None
    keys = set()
    if db is not None and getattr(event, "id", None) is not None:
        keys = {k for (k,) in db.query(EventFieldConfig.field_key).filter(EventFieldConfig.event_id == event.id, EventFieldConfig.field_type == "deleted")}
    event.__dict__["_gw_deleted_keys"] = keys
    return keys


def is_linkable_key(event: Event, key) -> bool:
    """¿`key` es un campo que se puede enlazar como código en este evento? (fijos del inventario por base + opcionales ya rotulados; nunca uno borrado)."""
    key = str(key or "").strip()
    return bool(key) and (key in LINK_FIXED_FIELDS or key in event.get_optional_labels()) and key not in deleted_field_keys(event)


def linked_key(event: Event) -> str:
    """Clave del campo enlazado, o '' (sin enlace, evento sin código, o el campo ya no existe)."""
    key = str(getattr(event, "code_source_field", None) or "").strip()
    if not key or not getattr(event, "code_enabled", False) or not is_linkable_key(event, key):
        return ""
    return key


def value_from_person(key: str, role=None, entity=None, opt_1=None, extras: Optional[dict] = None) -> str:
    """Valor del campo `key` con los datos de la persona ya separados (alta manual: aún no existe el User)."""
    if key in LINK_FIXED_FIELDS:
        return normalize({"role": role, "entity": entity, "opt_1": opt_1}[key])
    return normalize((extras or {}).get(key))


def linked_value(event: Event, user) -> str:
    """Lo que dice hoy el campo enlazado para esta persona ('' = sin enlace o sin valor)."""
    key = linked_key(event)
    if not key or user is None:
        return ""
    return value_from_person(key, user.role, user.entity, user.opt_1, user.get_extras())


def value_from_row(key: str, clean_row: dict, optional_key=None) -> str:
    """Valor del campo `key` en una fila de la carga masiva (`clean_row` = encabezados en minúsculas). `optional_key` = normalizador «opcional N» → «opcional_N» (api._normalize_optional_key)."""
    if not key:
        return ""
    if key in LINK_FIXED_HEADERS:
        return normalize(next((clean_row[h] for h in LINK_FIXED_HEADERS[key] if clean_row.get(h)), ""))
    if optional_key is not None:
        for raw, value in clean_row.items():
            if optional_key(raw) == key and normalize(value):
                return normalize(value)
    return ""


def sync_from_link(db: Session, event: Event, user) -> Tuple[Optional[str], str]:
    """Copia el campo enlazado al código de la persona (si ya está inscrita en el evento). Devuelve (código nuevo | None, motivo): motivo '' = todo bien o nada que hacer.
    Si el valor no sirve como código (repetido, igual a una identificación, relleno tipo «N/A»), NO se toca el código y se devuelve el motivo. Sin commit."""
    value = linked_value(event, user)
    if not value:
        return None, ""
    row = db.query(EventAttendee).filter_by(event_id=event.id, user_id=user.id).first()
    if row is None:
        return None, ""
    if (row.code or "") == value:
        return None, ""
    try:
        clean = validate(db, event, value, user.id)
        require_free_id(db, event, user.id)
    except CodeError as exc:
        return None, str(exc)
    row.code = clean or None
    db.flush()
    return row.code, ""


def backfill_from_link(db: Session, event: Event) -> dict:
    """Al enlazar (o cambiar) el campo: llena el código de TODAS las personas del evento desde ese campo. Devuelve {"updated", "skipped"} (solo cuentas, nunca datos de personas)."""
    key = linked_key(event)
    out = {"updated": 0, "skipped": 0}
    if not key:
        return out
    rows = db.query(EventAttendee, User).join(User, person_space.join_on(EventAttendee)).filter(EventAttendee.event_id == event.id).all()
    owner = {(a.code or "").lower(): a.user_id for a, _u in rows if a.code}
    ids = {u.id.lower() for _a, u in rows}
    for att, user in rows:
        value = value_from_person(key, user.role, user.entity, user.opt_1, user.get_extras())
        if not value or (att.code or "") == value:
            continue
        low = value.lower()
        holder = owner.get(low)
        bad = (len(value) > MAX_CODE_LENGTH or is_placeholder(value) or low == user.id.lower() or (holder and holder != att.user_id)
               or (low in ids))        # igual a una identificación de alguien del evento
        if not bad:
            clash = db.query(User.id).filter(User.tenant_id == event.tenant_id, User.space_key == person_space.space_of(event), func.lower(User.id) == low).first()
            bad = bool(clash)
        if bad:
            out["skipped"] += 1
            continue
        if att.code:
            owner.pop(att.code.lower(), None)
        att.code = value
        owner[low] = att.user_id
        out["updated"] += 1
    db.flush()
    return out
