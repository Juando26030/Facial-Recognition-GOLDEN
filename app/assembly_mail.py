"""Correo con el enlace personal para votar en la asamblea (docs/30, fase 6). Un trabajo de la cola por votante (`assembly_link_mail`), idempotente: si la persona ya no es votante
o no tiene correo, no hace nada. El trabajo solo lleva el id del votante (nunca la cédula ni el correo)."""
import html
import logging

from app import person_space
from app import jobs, publicurl
from app.database import SessionLocal
from app.mailer import clean_subject, send_mail
from app.models import AssemblyVoter, Event, User

log = logging.getLogger(__name__)


def render(event_name: str, person: str, url: str) -> dict:
    e = html.escape
    title = f"Tu enlace para votar: {event_name}"
    text = (f"Hola{(' ' + person) if person else ''}:\n\nEste es tu enlace personal para votar en «{event_name}». Ábrelo en tu celular cuando empiece la votación:\n\n{url}\n\n"
            "Es solo tuyo: no lo compartas. Quien lo abra vota a tu nombre.")
    page = (f"<div style=\"font-family:Agrandir,Arial,Helvetica,sans-serif;max-width:600px;margin:0 auto;color:#222;line-height:1.5\"><p>Hola{(' ' + e(person)) if person else ''}:</p>"
            f"<p>Este es tu enlace personal para votar en <b>{e(event_name)}</b>. Ábrelo en tu celular cuando empiece la votación:</p>"
            f"<p><a href=\"{e(url)}\">Abrir mi enlace para votar</a></p><p>Es solo tuyo: no lo compartas. Quien lo abra vota a tu nombre.</p></div>")
    return {"subject": clean_subject(title), "text": text, "html": page}


@jobs.handler("assembly_link_mail")
def run(payload: dict) -> None:
    base = publicurl.base()
    if not base:
        log.warning("sin dirección pública: no se envía el enlace de la asamblea")
        return
    with SessionLocal() as db:
        voter = db.get(AssemblyVoter, int(payload.get("voter_id") or 0))
        event = db.get(Event, voter.event_id) if voter is not None else None
        if voter is None or event is None or event.archived_at is not None:
            return
        user = person_space.users_q(db, event).filter(User.id == voter.user_id).first()
        to = (user.email or "").strip() if user is not None else ""
        if "@" not in to:
            return
        mail = render(event.name, (voter.name or "").split(" ")[0], f"{base}/asamblea/v/{voter.token}")
        result = send_mail(to, mail["subject"], mail["text"], html=mail["html"])
        if not result.get("sent") and "quedó guardado" not in str(result.get("detail")):
            raise RuntimeError("no se pudo enviar el enlace de la asamblea")
