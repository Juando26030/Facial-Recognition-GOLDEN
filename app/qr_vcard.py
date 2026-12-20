"""QR en formato vCard (Fase 10, bloque C): misma lógica que static/js/vcard.js (las pruebas comparan ambas con los mismos casos).

El QR de la escarapela impresa, de la credencial digital y del pase de Wallet es una vCard (nombre y, si vienen con valor: empresa, cargo/rol, teléfono, correo y categorías) con el código de siempre en NOTE
(`NOTE:GW:<código>`), para que el celular pueda guardar el contacto al escanear. El servidor acepta las dos formas: la vCard y el texto anterior (cédula|nombre|apellido o «gwq1…»).
18-dic-2026 (Juan David: «eliminar que el id salga en vCard»): la escarapela IMPRESA ya no pone la cédula en el QR de contacto; en NOTE va el código opaco `gwt.<id>.<firma>`
(app/dynamic_qr.make_tag) o nada. Sin código (`note` vacío) la vCard/MECARD sale SIN la línea NOTE y el enlace sin fragmento.
18-dic-2026 (2.ª parte; el contacto guardado en el celular mostraba el código en «Notas»): el código va en la propiedad propia `X-GW:<código>` (vCard) / `X-GW:<código>;` (MECARD),
que los contactos de Android e iPhone no muestran. Se siguen leyendo las escarapelas ya impresas con `NOTE:GW:`. El parámetro se sigue llamando `note`.
Módulo PURO (sin base de datos)."""
import re
from typing import Optional

PREFIX = "GW:"
XKEY = "X-GW"
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f  ]")
_NOTE_LINE = re.compile(r"^(?:X-GW(?:;[^:\n]*)?|NOTE(?:;[^:\n]*)?:GW):(.*)$", re.IGNORECASE | re.MULTILINE)
_NOTE_FLAT = re.compile(r"(?:X-GW|NOTE:GW):([\s\S]*?)\s*END:VCARD", re.IGNORECASE)


def _esc(v) -> str:
    s = re.sub(r"\s+", " ", _CTRL.sub(" ", str(v if v is not None else ""))).strip()
    return s.replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;")


def _unesc(v: str) -> str:
    return re.sub(r"\\([\\,;nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), v)


def build(first_name="", last_name="", phone="", note="", email="", org="", title="", categories="") -> str:
    first, last = str(first_name or "").strip(), str(last_name or "").strip()
    full = " ".join(x for x in (first, last) if x) or "Asistente"
    tel = re.sub(r"[^\d+()\-.\s]", "", str(phone or "")).strip()
    lines = ["BEGIN:VCARD", "VERSION:3.0", f"N:{_esc(last)};{_esc(first)};;;", f"FN:{_esc(full)}"]
    if org and str(org).strip():
        lines.append(f"ORG:{_esc(org)}")
    if title and str(title).strip():
        lines.append(f"TITLE:{_esc(title)}")
    if tel:
        lines.append(f"TEL:{_esc(tel)}")
    mail = str(email or "").strip()
    if mail and "@" in mail:
        lines.append(f"EMAIL:{_esc(mail)}")
    cats = [c.strip() for c in str(categories or "").split(",") if c.strip()]
    if cats:
        lines.append("CATEGORIES:" + ",".join(_esc(c) for c in cats))
    if str(note if note is not None else "").strip():
        lines.append(f"{XKEY}:{_esc(note)}")
    lines.append("END:VCARD")
    return "\n".join(lines)


def _mesc(v) -> str:
    return re.sub(r"([\\;,:])", r"\\\1", re.sub(r"\s+", " ", _CTRL.sub(" ", str(v if v is not None else ""))).strip())


def build_mecard(first_name="", last_name="", phone="", note="", email="") -> str:
    """MECARD (más corto que la vCard; sin empresa ni rol). Misma salida que GWVcard.buildMecard."""
    first, last = str(first_name or "").strip(), str(last_name or "").strip()
    tel = re.sub(r"[^\d+()\-.\s]", "", str(phone or "")).strip()
    mail = str(email or "").strip()
    t = f"MECARD:N:{_mesc(last)},{_mesc(first or ('' if last else 'Asistente'))};"
    if tel:
        t += f"TEL:{_mesc(tel)};"
    if mail and "@" in mail:
        t += f"EMAIL:{_mesc(mail)};"
    return t + (f"{XKEY}:{_mesc(note)};" if str(note if note is not None else "").strip() else "") + ";"


def build_link(url: str, code) -> str:
    """El QR solo lleva el enlace de la tarjeta; el código va en el fragmento (#GW:…). Sin código: el enlace solo. Misma salida que GWVcard.buildLink."""
    from urllib.parse import quote
    if not str(code if code is not None else "").strip():
        return str(url or "").strip().split("#")[0]
    return str(url or "").strip().split("#")[0] + "#" + PREFIX + quote(str(code if code is not None else ""), safe="-_.!~*'()")


_LINK = re.compile(r"^https?://\S+#GW:\S*$", re.IGNORECASE)
_MECARD_NOTE = re.compile(r"(?:X-GW:|NOTE:GW:)((?:\\.|[^;\\])*);", re.IGNORECASE)


def is_vcard(text) -> bool:
    return bool(re.match(r"\s*BEGIN:VCARD", str(text or ""), re.IGNORECASE))


def unwrap(text) -> str:
    """El código de adentro si es una vCard de Golden; si no, el MISMO texto."""
    raw = str(text if text is not None else "")
    if _LINK.match(raw.strip()):
        from urllib.parse import unquote
        return unquote(raw.strip().split("#GW:", 1)[1]).strip()
    if re.match(r"\s*MECARD:", raw, re.IGNORECASE):
        mm = _MECARD_NOTE.search(raw)
        return re.sub(r"\\(.)", r"\1", mm.group(1)).strip() if mm else raw
    if not is_vcard(raw):
        return raw
    t = re.sub(r"\n[ \t]", "", raw.strip().replace("\r\n", "\n").replace("\r", "\n"))
    m: Optional[re.Match] = _NOTE_LINE.search(t) or _NOTE_FLAT.search(t)
    if not m:
        return raw
    return _unesc(re.sub(r"END:VCARD\s*$", "", m.group(1), flags=re.IGNORECASE)).strip()
