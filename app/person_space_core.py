"""Espacios de personas (opción B, 15-dic-2026): reglas PURAS, sin base de datos ni SQLAlchemy (las usa `app/person_space.py` y la migración 0188).

Un ESPACIO es la base de personas de un evento:
  * evento suelto                 → 'e<id del evento>'
  * evento dentro de un super evento → 's<id del super evento>' (todos sus eventos comparten personas)
  * filas viejas sin ningún evento → 'x' (ORPHAN)

La misma cédula puede existir en varios espacios del mismo cliente con datos distintos: lo que se edita en un evento no cambia a la persona de otro evento
(salvo dentro del mismo super evento). La llave de `users` es (tenant_id, space_key, id).
"""
import re
from typing import Optional

ORPHAN = "x"
EVENT_PREFIX = "e"
SUPER_PREFIX = "s"
MAX_LEN = 24
STATUS_MOVABLE = ("creado", "finalizado")          # mover un evento a/desde un super evento solo con el evento en estos estados (decisión de Juan David)

_SPACE_RE = re.compile(r"^(x|[es][1-9][0-9]{0,20})$")
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def space_of_ids(event_id: Optional[int], super_event_id: Optional[int]) -> str:
    """Espacio de un evento a partir de sus ids: 's<super>' si pertenece a un super evento; si no, 'e<evento>'. Sin ninguno de los dos es un error (no se adivina)."""
    if super_event_id is not None and super_event_id != "":
        return f"{SUPER_PREFIX}{int(super_event_id)}"
    if event_id is None or event_id == "":
        raise ValueError("space_of_ids: falta el id del evento")
    return f"{EVENT_PREFIX}{int(event_id)}"


def space_of(event) -> str:
    """Espacio de un evento (objeto con `.id` y `.super_event_id`, p. ej. `models.Event`). El evento debe tener id (ya guardado o con flush)."""
    return space_of_ids(getattr(event, "id", None), getattr(event, "super_event_id", None))


def is_valid(space: str) -> bool:
    """¿Es una clave de espacio bien formada? ('x', 'e<n>' o 's<n>', n > 0)."""
    return isinstance(space, str) and len(space) <= MAX_LEN and bool(_SPACE_RE.match(space))


def check(space: str) -> str:
    """Devuelve el espacio si es válido; si no, ValueError (protege las rutas de archivos y el SQL armado con él)."""
    if not is_valid(space):
        raise ValueError(f"espacio de personas inválido: {space!r}")
    return space


def parse(space: str) -> tuple:
    """('e', id) | ('s', id) | ('x', None)."""
    check(space)
    if space == ORPHAN:
        return (ORPHAN, None)
    return (space[0], int(space[1:]))


def SPACE_SQL(alias: str = "e") -> str:          # noqa: N802 (nombre pedido en el plan: se usa como «constante» SQL)
    """Expresión SQL equivalente a `space_of` para la fila de `events` con ese alias (o nombre de tabla). Misma regla, en la base."""
    if not _IDENT_RE.match(alias or ""):
        raise ValueError("alias SQL inválido")
    return f"(CASE WHEN {alias}.super_event_id IS NOT NULL THEN 's' || {alias}.super_event_id::text ELSE 'e' || {alias}.id::text END)"


def plan_move(event_id: int, status: str, old_super_id: Optional[int], new_super_id: Optional[int]) -> dict:
    """Qué pasa con las personas de un evento al cambiarle el super evento (vista previa pura, sin base).

    Devuelve {"kind", "old", "new", "allowed", "reason"}:
      * kind 'noop'  → mismo espacio, nada que hacer.
      * kind 'merge' → evento suelto entra a un super evento: sus personas se fusionan con las del super evento (mandan las del super evento; vacíos se llenan).
      * kind 'split' → sale del super evento: sus personas se copian a su propia base (sin rostro salvo aceptación vigente en ESTE evento).
      * kind 'move'  → de un super evento a otro: se fusionan en el nuevo con las mismas reglas que 'merge'.
    `allowed` es False si el evento está «en proceso» (solo se mueve en creado o finalizado)."""
    old = space_of_ids(event_id, old_super_id)
    new = space_of_ids(event_id, new_super_id)
    if old == new:
        kind = "noop"
    elif old_super_id is None:
        kind = "merge"
    elif new_super_id is None:
        kind = "split"
    else:
        kind = "move"
    allowed, reason = True, None
    if kind != "noop" and status not in STATUS_MOVABLE:
        allowed, reason = False, "El evento está en proceso: solo se puede mover a o desde un super evento cuando está creado o finalizado."
    return {"kind": kind, "old": old, "new": new, "allowed": allowed, "reason": reason}


# ------------------------------------------------------------------ fusión de datos (pura): la usan merge/move y se prueba sin base
TEXT_FIELDS = ("first_name", "last_name", "role", "entity", "phone", "email", "opt_1", "opt_2")


def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and v.strip() == "")


def merge_values(target: dict, source: dict) -> dict:
    """Fusión de los datos de texto de una persona: manda `target` (la fila del super evento / destino); lo vacío en `target` se llena con `source`.
    `extra_fields` (dict) = unión con prioridad de `target` (un valor vacío del destino se llena con el del origen). `birth_date` se llena si falta.
    `is_biometric_enabled` = el más restrictivo (si cualquiera dice menor, queda sin biometría). Devuelve SOLO lo que cambia en `target`."""
    out = {}
    for k in TEXT_FIELDS + ("birth_date",):
        if _blank(target.get(k)) and not _blank(source.get(k)):
            out[k] = source.get(k)
    te, se = dict(target.get("extra_fields") or {}), dict(source.get("extra_fields") or {})
    merged = dict(te)
    for k, v in se.items():
        if _blank(merged.get(k)) and not _blank(v):
            merged[k] = v
    if merged != te:
        out["extra_fields"] = merged
    tb, sb = target.get("is_biometric_enabled"), source.get("is_biometric_enabled")
    if tb is not False and sb is False:
        out["is_biometric_enabled"] = False
    return out
