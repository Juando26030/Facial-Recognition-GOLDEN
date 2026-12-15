"""Caracteres permitidos por campo (15-dic-2026): ajuste «Caracteres» de Parámetros › Campos y control «Caracteres especiales» de la carga de la base.

Dos modos (por campo; se guarda en `event_field_configs.chars_mode`):
  ""        «Permitir todo» (por defecto): no cambia nada, el comportamiento de siempre.
  "strict"  «Bloquear tildes y símbolos raros».

LISTA BLANCA del modo «strict» (todo lo que no esté aquí se rechaza al escribir a mano y se limpia en las cargas):
  - letras A-Z y a-z SIN tilde, y la Ñ/ñ SIEMPRE (la ñ nunca se toca, ni se convierte en n);
  - cifras 0-9 y el espacio;
  - signos básicos: punto «.», coma «,», guion «-», guion bajo «_» y apóstrofo «'»;
  - solo en el campo de CORREO: «@» y «+»; solo en el de TELÉFONO: «+», «(» y «)».
  Quedan fuera: vocales con tilde, diéresis u otras marcas (á à â ã ä å é è ê ë í ì î ï ó ò ô õ ö ú ù û ü ý ÿ…, y también ç) y símbolos como $ @ # % & * < > ! ? = / \\ | ^ ~ ` ; : " ( ) [ ] { } y similares.

Al LIMPIAR (cargas masivas): primero se convierte lo que tiene equivalente sin marca (á→a, ã→a, ç→c, ü→u, ß→ss, œ→oe…; la ñ se conserva), después se eliminan los símbolos raros y se dejan los espacios sencillos.
Módulo puro (sin base de datos): lo usan el servidor (api.py, parametros.py, roster_text.py) y se espeja en static/js/chars-filter.js (misma lista)."""
import unicodedata
from typing import List, Optional

ALLOW_ALL, STRICT = "", "strict"
MODES = {"": ALLOW_ALL, "all": ALLOW_ALL, "todo": ALLOW_ALL, "permitir_todo": ALLOW_ALL, "strict": STRICT, "bloquear": STRICT, "quitar": STRICT, "limpiar": STRICT}
LABELS = {ALLOW_ALL: "Permitir todo", STRICT: "Bloquear tildes y símbolos raros"}

LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz" + "Ññ"
DIGITS = "0123456789"
BASIC_SIGNS = ".,-_'"
EXTRA_BY_KEY = {"email": "@+", "phone": "+()"}          # extras por campo: «@» solo en el correo (y «+»), paréntesis y «+» solo en el teléfono
NEVER_KEYS = ("categories", "certificate", "digital_contact", "birth_date", "dependents", "code")          # estos campos no son texto libre: el ajuste no aplica
_SPECIAL = {"ß": "ss", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ø": "o", "Ø": "O", "đ": "d", "Đ": "D", "ł": "l", "Ł": "L", "ð": "d", "Ð": "D", "þ": "th", "Þ": "TH", "ı": "i", "’": "'", "‘": "'", "´": "'", "`": "'"}


def parse_mode(value: Optional[str]) -> Optional[str]:
    """Valor recibido → modo («» o «strict»); None si no es válido (la ruta responde 400)."""
    return MODES.get(str(value if value is not None else "").strip().lower().replace(" ", "_"))


def applies_to(key: str, field_type: str = "text_short") -> bool:
    """¿Admite el ajuste «Caracteres»? Solo campos de texto escrito (texto corto/largo/solo texto, correo): nunca listas, fechas, casillas, firmas ni la categoría."""
    if key in NEVER_KEYS:
        return False
    return field_type in ("text_short", "text_long", "text_only", "email")


def allowed_chars(key: str = "") -> str:
    return LETTERS + DIGITS + " " + BASIC_SIGNS + EXTRA_BY_KEY.get(key, "")


def bad_chars(text, key: str = "") -> List[str]:
    """Los caracteres de `text` que el modo «strict» no admite (sin repetir, en orden de aparición). Vacío = todo bien."""
    if not isinstance(text, str) or not text:
        return []
    ok = set(allowed_chars(key))
    out: List[str] = []
    for ch in unicodedata.normalize("NFC", text):
        if ch not in ok and ch not in out:
            out.append(ch)
    return out


def _show(ch: str) -> str:
    if ch == "\n":
        return "salto de línea"
    if ch == "\t":
        return "tabulación"
    return f"«{ch}»"


def message(label: str, chars: List[str]) -> str:
    """Mensaje claro con el motivo: qué carácter no vale y en qué campo."""
    shown = ", ".join(_show(c) for c in chars[:5]) + ("…" if len(chars) > 5 else "")
    return f"«{label}» no admite {shown}: este campo bloquea tildes y símbolos raros (la ñ sí se puede). Escríbelo sin ellos."


def check(text, key: str, label: str) -> None:
    """Escritura MANUAL: lanza ValueError con el motivo si `text` trae algo que el modo «strict» no admite."""
    bad = bad_chars(text, key)
    if bad:
        raise ValueError(message(label, bad))


def strip_accents(text: str) -> str:
    """á→a, ã→a, ç→c, ü→u, ß→ss… La Ñ/ñ se conserva SIEMPRE. No quita ningún otro carácter."""
    if not isinstance(text, str) or not text:
        return text
    s = unicodedata.normalize("NFC", text)          # «n» + tilde suelta ya compone la ñ (y se protege abajo)
    out = []
    for ch in s:
        if ch in "Ññ":
            out.append(ch)
        elif ch in _SPECIAL:
            out.append(_SPECIAL[ch])
        else:
            base = unicodedata.normalize("NFD", ch)
            out.append("".join(c for c in base if not unicodedata.combining(c)))
    return "".join(out)


def clean(text, key: str = "") -> str:
    """CARGAS: quita las marcas (á→a…), elimina lo que no está en la lista blanca y deja los espacios sencillos y sin sobrantes en los bordes. La ñ se conserva."""
    if not isinstance(text, str) or not text:
        return text
    ok = set(allowed_chars(key))
    kept = "".join(ch if ch in ok else (" " if ch.isspace() else "") for ch in strip_accents(text))
    return " ".join(kept.split())


def clean_loose(text) -> str:
    """Igual que `clean` pero sin campo concreto (la lista blanca básica, sin «@»); para el control «Caracteres especiales» de la carga de la base."""
    return clean(text, "")


def js_pattern() -> str:
    """Documentación para el espejo del navegador: los mismos caracteres permitidos como lista (no se usa en el servidor)."""
    return allowed_chars("")
