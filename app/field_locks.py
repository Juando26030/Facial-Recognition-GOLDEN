"""Campos BLOQUEADOS para los digitadores (28-nov-2026, Juan David): en Parámetros › Campos cada campo —también la cédula— tiene la casilla «Bloquear a los digitadores». Un obligatorio vacío igual lo llena el digitador. Por defecto NADA queda
bloqueado. El bloqueo solo aplica al digitador (rol por debajo de coordinador): el coordinador, el comercial, el admin y el super_admin editan todo. Se aplica en la pantalla (Editar persona muestra el
campo sin poder tocarlo) Y en el servidor (`PATCH /users/{id}`, `PUT /users/{id}/cedula` y la bandeja sin red), porque lo de la pantalla solo guía. Solo cuenta si el valor CAMBIA: reenviar lo mismo no
es una violación. Columna: `event_field_configs.edit_locked` (NULL/false = libre). Sin datos personales en los mensajes."""
from typing import Optional

from app import minors
from app.auth import ROLE_HIERARCHY

_TRUE = {"1", "true", "on", "si", "sí", "yes"}


def applies_to(staff) -> bool:
    """¿Los bloqueos de campos le aplican a esta cuenta? Solo al digitador (por debajo de coordinador)."""
    return ROLE_HIERARCHY.get(getattr(staff, "role", ""), 0) < ROLE_HIERARCHY["coordinador"]


def locked_map(configs: list) -> dict:
    """{clave: nombre visible} de los campos que este evento bloquea a los digitadores."""
    return {c["key"]: (c.get("label") or c["key"]) for c in configs if c.get("edit_locked")}


def current_values(user, attendee=None) -> dict:
    """Lo que la persona tiene guardado hoy, por clave de campo (para saber si algo cambia)."""
    cur = {k: getattr(user, k, None) for k in ("first_name", "last_name", "role", "entity", "phone", "email", "opt_1")}
    cur["id"] = user.id
    cur.update(user.get_extras())
    cur["birth_date"] = user.birth_date.isoformat() if getattr(user, "birth_date", None) else ""
    cur["categories"] = list(attendee.get_categories()) if attendee else []
    cur["certificate"] = bool(attendee and attendee.certificate)
    cur["digital_contact"] = (attendee.digital_contact if attendee else "") or ""
    cur["code"] = (attendee.code if attendee else "") or ""
    return cur


def _norm(key: str, v) -> object:
    if key == "categories":
        return tuple(sorted(str(x).strip() for x in (v or []) if str(x).strip())) if isinstance(v, (list, tuple)) else ((str(v).strip(),) if v else ())
    if key == "certificate":
        return "1" if (v is True or str(v).strip().lower() in _TRUE) else ""
    if key == "birth_date":
        raw = str(v or "").strip()
        parsed = minors.parse_birth(raw) if raw else None
        return parsed.isoformat() if parsed else raw
    return str(v if v is not None else "").strip()


def violations(staff, configs: list, incoming: dict, current: dict) -> list:
    """Nombres de los campos bloqueados que esta edición intenta CAMBIAR (vacío = nada que objetar). `incoming` lleva las claves planas, con los `opcional_N` ya sacados de `extra_fields`."""
    if not applies_to(staff):
        return []
    locks = locked_map(configs)
    required = {c["key"] for c in configs if c.get("required")}
    # 28-nov-2026 (Juan David): OBLIGATORIO manda sobre BLOQUEADO. Un campo obligatorio que está VACÍO sí lo puede llenar el digitador (si no, la persona quedaría sin poder completarse); con valor, sigue bloqueado.
    return [name for key, name in locks.items() if key in incoming and _norm(key, incoming[key]) != _norm(key, current.get(key)) and not (key in required and not _norm(key, current.get(key)))]


def flatten(data: dict) -> dict:
    """Las claves de un cuerpo de edición, con `extra_fields` aplanado."""
    out = {k: v for k, v in data.items() if k != "extra_fields"}
    extra = data.get("extra_fields")
    if isinstance(extra, dict):
        out.update(extra)
    return out


def message(names: list) -> str:
    return "Bloqueado para digitadores: " + ", ".join(f"«{n}»" for n in names) + ". Solo un coordinador puede cambiarlo."


def cedula_locked(staff, configs: list) -> Optional[str]:
    """Mensaje si a este usuario le bloquean el cambio de la cédula en este evento; None si puede."""
    if applies_to(staff) and "id" in locked_map(configs):
        return message([locked_map(configs)["id"]])
    return None
