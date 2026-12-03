"""Correo con el enlace personal de un participante de la polla (docs/30, fase 7). Un trabajo de la cola por participante (`pool_link_mail`), idempotente. El trabajo solo lleva el id
del participante (nunca el documento ni el correo)."""
import html
import logging

from app import jobs, publicurl
from app.database import SessionLocal
from app.mailer import clean_subject, send_mail
from app.models import Pool, PoolParticipant

log = logging.getLogger(__name__)


def render(pool_name: str, person: str, url: str) -> dict:
    e = html.escape
    title = f"Tu enlace de la polla: {pool_name}"
    text = (f"Hola{(' ' + person) if person else ''}:\n\nEste es tu enlace personal de la polla «{pool_name}». Con él haces tus pronósticos y ves la tabla:\n\n{url}\n\n"
            "Es solo tuyo: no lo compartas. Guárdalo para volver a entrar.")
    page = (f"<div style=\"font-family:Agrandir,Arial,Helvetica,sans-serif;max-width:600px;margin:0 auto;color:#222;line-height:1.5\"><p>Hola{(' ' + e(person)) if person else ''}:</p>"
            f"<p>Este es tu enlace personal de la polla <b>{e(pool_name)}</b>. Con él haces tus pronósticos y ves la tabla:</p>"
            f"<p><a href=\"{e(url)}\">Abrir mi polla</a></p><p>Es solo tuyo: no lo compartas. Guárdalo para volver a entrar.</p></div>")
    return {"subject": clean_subject(title), "text": text, "html": page}


@jobs.handler("pool_link_mail")
def run(payload: dict) -> None:
    base = publicurl.base()
    if not base:
        log.warning("sin dirección pública: no se envía el enlace de la polla")
        return
    with SessionLocal() as db:
        p = db.get(PoolParticipant, int(payload.get("participant_id") or 0))
        pool = db.get(Pool, p.pool_id) if p is not None else None
        if p is None or pool is None or pool.archived_at is not None or "@" not in (p.email or ""):
            return
        mail = render(pool.name, (p.name or "").split(" ")[0], f"{base}/polla/p/{p.token}")
        result = send_mail(p.email, mail["subject"], mail["text"], html=mail["html"])
        if not result.get("sent") and "quedó guardado" not in str(result.get("detail")):
            raise RuntimeError("no se pudo enviar el enlace de la polla")


# ------------------------------------------------------------------ código para entrar (3-dic-2026)
def render_code(pool_name: str, person: str, code: str) -> dict:
    e = html.escape
    title = f"Tu código para entrar a la polla: {pool_name}"
    text = (f"Hola{(' ' + person) if person else ''}:\n\nTu código para entrar a la polla «{pool_name}» es:\n\n{code}\n\nSirve durante unos 10 minutos y es solo tuyo: no lo compartas. "
            "Si no lo pediste, no hagas nada.")
    page = (f"<div style=\"font-family:Agrandir,Arial,Helvetica,sans-serif;max-width:600px;margin:0 auto;color:#222;line-height:1.5\"><p>Hola{(' ' + e(person)) if person else ''}:</p>"
            f"<p>Tu código para entrar a la polla <b>{e(pool_name)}</b> es:</p><p style=\"font-size:28px;font-weight:700;letter-spacing:4px\">{e(code)}</p>"
            "<p>Sirve durante unos 10 minutos y es solo tuyo: no lo compartas. Si no lo pediste, no hagas nada.</p></div>")
    return {"subject": clean_subject(title), "text": text, "html": page}


def secret() -> bytes:
    """Llave de los códigos de entrada, derivada de SECRET_KEY (como el QR dinámico de la escarapela)."""
    import hashlib
    import hmac
    import os
    return hmac.new((os.getenv("SECRET_KEY") or "dev-only-insecure-key-do-not-use-in-production").encode(), b"pool-login-v1", hashlib.sha256).digest()


@jobs.handler("pool_code_mail")
def run_code(payload: dict) -> None:
    """El código se calcula AQUÍ (el trabajo solo lleva el id del participante y la ventana): nunca queda escrito en la cola."""
    from app import pool_core
    with SessionLocal() as db:
        p = db.get(PoolParticipant, int(payload.get("participant_id") or 0))
        pool = db.get(Pool, p.pool_id) if p is not None else None
        if p is None or pool is None or pool.archived_at is not None or "@" not in (p.email or ""):
            return
        mail = render_code(pool.name, (p.name or "").split(" ")[0], pool_core.login_code(secret(), p.token, int(payload.get("window") or 0)))
        result = send_mail(p.email, mail["subject"], mail["text"], html=mail["html"])
        if not result.get("sent") and "quedó guardado" not in str(result.get("detail")):
            raise RuntimeError("no se pudo enviar el código de la polla")
