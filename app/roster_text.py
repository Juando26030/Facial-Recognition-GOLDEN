"""Mayúsculas / minúsculas al subir la base (Plan 5, paso 4): selector «Texto: como viene / MAYÚSCULAS / minúsculas» de la pantalla de carga.

Se aplica en el servidor, UNA vez, sobre las filas ya con sus columnas reconocidas (antes de partirlas en pasos o lotes), a los textos de la persona: nombres, apellidos, cargo, entidad, tipo de asistente
y los campos opcionales. NUNCA a la cédula, al teléfono, a la fecha de nacimiento ni a las columnas de control (categoría, certificado, registrado en formulario). El correo SIEMPRE se normaliza a
minúsculas, también con «como viene»."""
import re
from typing import Optional

AS_IS, UPPER, LOWER, TITLE = "", "upper", "lower", "title"
MODES = {"": AS_IS, "asis": AS_IS, "como_viene": AS_IS, "upper": UPPER, "mayusculas": UPPER, "lower": LOWER, "minusculas": LOWER, "title": TITLE, "titulo": TITLE, "primera_mayuscula": TITLE}
_WORD = re.compile(r"\w+")
TEXT_KEYS = ("nombres", "apellidos", "cargo", "entidad", "tipo de asistente")
LABELS = {UPPER: "MAYÚSCULAS", LOWER: "minúsculas", TITLE: "Primera Mayúscula"}


def parse_mode(value: Optional[str]) -> Optional[str]:
    """Valor del formulario → modo (AS_IS/UPPER/LOWER); None si no es uno válido (la ruta responde 400)."""
    return MODES.get(str(value or "").strip().lower().replace(" ", "_"))


def convert(value: str, mode: Optional[str]) -> str:
    """Un solo texto según el modo (el formulario de persona, app/personform.py, lo usa al guardar). Solo cambia mayúsculas/minúsculas; sin modo devuelve el texto tal cual."""
    if not isinstance(value, str) or not value:
        return value
    if mode == UPPER:
        return value.upper()
    if mode == LOWER:
        return value.lower()
    if mode == TITLE:          # «Primera Mayúscula»: la primera letra de cada palabra en mayúscula y el resto en minúscula (juan DAVID → Juan David)
        return _WORD.sub(lambda m: m.group(0)[:1].upper() + m.group(0)[1:].lower(), value)
    return value


def _is_optional(key: str) -> bool:
    return key.startswith("opcional_")


ROW_TO_FIELD = {"id": "id", "nombres": "first_name", "apellidos": "last_name", "cargo": "role", "entidad": "entity", "telefono": "phone", "correo": "email", "tipo de asistente": "opt_1"}


def apply(rows: list, mode: Optional[str], chars: Optional[str] = None, field_chars: Optional[dict] = None) -> list:
    """Devuelve las mismas filas (se modifican en el lugar) con el texto convertido y el correo en minúsculas.

    `chars` (15-dic-2026, paso 2 de la carga: «Caracteres especiales»): «strict» = quitar tildes y símbolos raros de los TEXTOS (nombres, apellidos, cargo, entidad, tipo de asistente y opcionales de texto);
    la ñ se conserva siempre. Nunca toca cédula, teléfono, correo ni fecha. `field_chars` = {clave de campo (first_name, email, opcional_3…): «strict»}: el ajuste «Caracteres» de cada campo en
    Parámetros › Campos; en las cargas LIMPIA (no rechaza) y sí alcanza correo y teléfono, con su lista blanca propia (app/chars_filter.py). Se aplica DESPUÉS de mayúsculas/minúsculas."""
    from app import chars_filter
    strip_all = chars_filter.parse_mode(chars) == chars_filter.STRICT
    per_field = {k for k, v in (field_chars or {}).items() if v == chars_filter.STRICT}
    for row in rows:
        if "correo" in row and row["correo"]:
            row["correo"] = str(row["correo"]).strip().lower()
        if not mode and not strip_all and not per_field:
            continue
        for key, value in list(row.items()):
            if not isinstance(value, str) or not value:
                continue
            is_text = key in TEXT_KEYS or _is_optional(key)
            if mode and is_text:
                value = convert(value, mode)
            field_key = ROW_TO_FIELD.get(key, key)
            if (strip_all and is_text) or field_key in per_field:
                value = chars_filter.clean(value, field_key)
            row[key] = value
    return rows
