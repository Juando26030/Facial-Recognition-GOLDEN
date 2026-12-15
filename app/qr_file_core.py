"""«Un archivo» y «Un enlace» como destino del QR de la escarapela (15-dic-2026). Reglas PURAS (sin base ni nube) para poder probarlas sin servidor.

* Enlace: solo http/https, con dirección; se normaliza (espacios fuera, sin `javascript:`/`data:`, esquema y dominio en minúsculas) y el mensaje de error se muestra tal cual al usuario.
* Archivo: extensión permitida, tamaño máximo y que el contenido sea de verdad lo que dice la extensión (PDF e imágenes). Nunca HTML ni SVG ni programas.
"""
import re
from typing import Optional, Tuple
from urllib.parse import urlsplit, urlunsplit

MAX_URL_LENGTH = 1000
MAX_FILE_BYTES = 15 * 1024 * 1024          # 15 MB: sobra para un PDF o un folleto y cabe en una petición de Cloud Run
TOKEN_RE = re.compile(r"^[0-9a-f]{32}$")

# extensión -> (tipo, se abre en el navegador). Lo que no se abre solo se descarga.
FILE_TYPES = {
    ".pdf": ("application/pdf", True),
    ".png": ("image/png", True), ".jpg": ("image/jpeg", True), ".jpeg": ("image/jpeg", True), ".webp": ("image/webp", True), ".gif": ("image/gif", True),
    ".txt": ("text/plain; charset=utf-8", False), ".csv": ("text/csv; charset=utf-8", False),
    ".doc": ("application/msword", False), ".docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", False),
    ".xls": ("application/vnd.ms-excel", False), ".xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", False),
    ".ppt": ("application/vnd.ms-powerpoint", False), ".pptx": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", False),
    ".mp4": ("video/mp4", True), ".mp3": ("audio/mpeg", True), ".zip": ("application/zip", False),
}
_MAGIC = {".pdf": (b"%PDF-",), ".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",), ".gif": (b"GIF87a", b"GIF89a"), ".webp": (b"RIFF",),
          ".docx": (b"PK",), ".xlsx": (b"PK",), ".pptx": (b"PK",), ".zip": (b"PK",), ".doc": (b"\xd0\xcf\x11\xe0",), ".xls": (b"\xd0\xcf\x11\xe0",), ".ppt": (b"\xd0\xcf\x11\xe0",)}


class QrFileError(ValueError):
    """Mensaje listo para mostrar al usuario (español)."""


def normalize_url(raw) -> str:
    """URL lista para el QR o QrFileError. Acepta «ejemplo.com/ruta» (le pone https://); rechaza otros esquemas."""
    text = str(raw or "").strip()
    if not text:
        raise QrFileError("Escribe el enlace al que debe llevar el QR (por ejemplo https://golden-eventos.com).")
    if len(text) > MAX_URL_LENGTH:
        raise QrFileError(f"El enlace es demasiado largo (máximo {MAX_URL_LENGTH} caracteres): un QR así de apretado no se lee.")
    if re.search(r"\s", text):
        raise QrFileError("El enlace no puede tener espacios. Revisa que lo copiaste completo.")
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", text):
        text = "https://" + text.lstrip("/")          # «golden-eventos.com/x» sin esquema
    parts = urlsplit(text)
    if parts.scheme.lower() not in ("http", "https"):
        raise QrFileError("El enlace debe empezar por http:// o https://.")
    host = parts.hostname or ""
    if not host or "." not in host and host != "localhost":
        raise QrFileError("El enlace no parece una dirección web válida (falta el dominio, por ejemplo golden-eventos.com).")
    try:
        parts.port  # noqa: B018 — valida el puerto
    except ValueError:
        raise QrFileError("El puerto del enlace no es válido.")
    netloc = parts.netloc.lower() if "@" not in parts.netloc else parts.netloc
    return urlunsplit((parts.scheme.lower(), netloc, parts.path, parts.query, parts.fragment))


def clean_filename(name: str, ext: str) -> str:
    """Nombre amable para la URL y la descarga: letras, números, guion y punto; nunca vacío."""
    base = re.sub(r"\.[^.]*$", "", str(name or "").replace("\\", "/").split("/")[-1])
    base = re.sub(r"[^A-Za-z0-9_-]+", "-", base).strip("-")[:60] or "archivo"
    return f"{base}{ext}"


def check_upload(filename: str, content: bytes) -> Tuple[str, str]:
    """(extensión, nombre limpio) o QrFileError."""
    m = re.search(r"(\.[A-Za-z0-9]{1,5})$", str(filename or ""))
    ext = (m.group(1) if m else "").lower()
    if ext not in FILE_TYPES:
        raise QrFileError("Ese tipo de archivo no se puede usar. Sube un PDF, una imagen (PNG, JPG, WEBP, GIF), un documento de Office, un TXT/CSV, un MP4/MP3 o un ZIP.")
    if not content:
        raise QrFileError("El archivo está vacío.")
    if len(content) > MAX_FILE_BYTES:
        raise QrFileError(f"El archivo pesa más de {MAX_FILE_BYTES // (1024 * 1024)} MB. Reduce el peso (por ejemplo comprime el PDF) y súbelo de nuevo.")
    magic = _MAGIC.get(ext)
    if magic and not any(content.startswith(mg) for mg in magic):
        raise QrFileError(f"El archivo no es realmente un {ext.lstrip('.').upper()}: revisa que sea el correcto.")
    return ext, clean_filename(filename, ext)


def public_path(token: str, filename: str) -> str:
    return f"/archivo/{token}/{filename}"


def parse_public(token: str, filename: str) -> Optional[Tuple[str, str]]:
    """(token, extensión) si lo que pide el navegador tiene la forma válida, o None (404 sin tocar el almacenamiento)."""
    m = re.search(r"(\.[A-Za-z0-9]{1,5})$", str(filename or ""))
    ext = (m.group(1) if m else "").lower()
    if not TOKEN_RE.match(str(token or "")) or ext not in FILE_TYPES or len(filename) > 120:
        return None
    return token, ext


def sanitize_qr_elements(elements) -> list:
    """Al guardar la plantilla: deja bien armados los QR que apuntan a «Un enlace» (`qr_mode: 'url'`, `qr_url`) o «Un archivo» (`qr_mode: 'file'`, `qr_file`) o lanza QrFileError con el mensaje listo.
    Un QR de enlace con la URL normalizada; uno de archivo solo con datos de un archivo subido de verdad (token válido y la URL pública que le corresponde): nadie cuela otra dirección por esa vía."""
    out = []
    for el in elements or []:
        if not isinstance(el, dict) or el.get("type") != "qr":
            out.append(el)
            continue
        el = dict(el)
        mode = el.get("qr_mode")
        if mode == "url":
            el["qr_url"] = normalize_url(el.get("qr_url"))
            el.pop("qr_file", None)
        elif mode == "file":
            f = el.get("qr_file") if isinstance(el.get("qr_file"), dict) else {}
            parsed = parse_public(str(f.get("token") or ""), str(f.get("name") or ""))
            if parsed is None:
                raise QrFileError("Un QR está configurado para abrir un archivo, pero no hay archivo subido. Sube el archivo en las propiedades del QR.")
            name = clean_filename(str(f["name"]), parsed[1])          # el nombre se rehace siempre: nunca se guarda tal cual lo mandó el navegador
            clean = {"token": parsed[0], "name": name, "ext": parsed[1], "size": int(f.get("size") or 0)}
            url = str(f.get("url") or "")
            sp = urlsplit(url)
            if url and sp.scheme in ("http", "https") and sp.netloc and sp.path.startswith("/archivo/") and not sp.query and not sp.fragment:
                clean["url"] = f"{sp.scheme}://{sp.netloc}" + public_path(parsed[0], name)          # la URL pública se reconstruye (base + token + nombre limpio)
            el["qr_file"] = clean
            el.pop("qr_url", None)
        else:
            el.pop("qr_url", None)
            el.pop("qr_file", None)
        out.append(el)
    return out
