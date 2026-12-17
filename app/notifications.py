"""Notificaciones de cada cuenta del personal (Fase 5, 9-nov-2026; ampliadas el 3-dic-2026, docs/30 fase 1): un aviso se guarda para la campana, se EMPUJA al celular/navegador de la persona
(Web Push, app/webpush.py) y, si su grupo y sus preferencias lo piden, sale por correo. Nada consulta por su cuenta: todo sale en el momento en que pasa la acción.

  notify(db, staff_ids, kind=..., title=..., body=..., url=..., event_id=..., dedupe_key=...) -> cantidad de avisos nuevos
Agrega filas y trabajos a la transacción de `db` (no confirma); quien llama confirma y después llama `jobs.kick()`. Con `dedupe_key`, a la misma cuenta no se le repite el mismo aviso.
El correo va por la cola (`notification_mail`, idempotente). Nunca lleva datos personales de asistentes: solo el texto del aviso, el nombre del evento y un enlace.
"""
import html
import logging
from typing import Iterable, Optional

from datetime import timedelta

from sqlalchemy import event as sa_event
from sqlalchemy.orm import Session

from app import jobs, publicurl, webpush
from app.database import SessionLocal
from app.mailer import clean_subject, send_mail
from app.models import Notification, NotificationPref, PushSubscription, StaffUser
from app.staff_credentials import valid_email
from app.timeutil import utcnow

log = logging.getLogger(__name__)
KIND = "notification_mail"
MAX_TITLE, MAX_BODY = 160, 1500
MAX_SCHEDULE = timedelta(days=29)          # Cloud Tasks: una tarea se programa como máximo a 30 días


# ---- Grupos de aviso (docs/30, fase 1). El grupo sale del `kind` del aviso; cada persona decide por grupo si le llega al celular y por correo (la campana recibe siempre).
# `mail_default`: los grupos «importantes» mandan correo salvo que la persona lo apague; en los demás el correo va apagado salvo que lo encienda.
GROUPS = {
    "eventos": {"label": "Eventos", "help": "Creación, asignación, cambios de estado y de datos de tus eventos; bases cargadas.", "mail_default": False},
    "asignacion": {"label": "Me asignaron algo", "help": "Te asignaron a un evento, una oportunidad o una tarea.", "mail_default": True},
    "inventario": {"label": "Inventario y almacén", "help": "Inventario listo, salidas, devoluciones y alertas de existencias.", "mail_default": True},
    "crm": {"label": "CRM", "help": "Cuentas, contactos, oportunidades, cotizaciones, tareas y notas que se crean o cambian en el CRM.", "mail_default": True},          # 17-dic-2026: Juan David pidió correo por defecto
    "recordatorios": {"label": "Recordatorios", "help": "Tareas y llamadas del CRM y recordatorios del calendario, a la hora que elegiste.", "mail_default": True},
    "legalizaciones": {"label": "Legalizaciones", "help": "Legalizaciones enviadas, aprobadas o devueltas.", "mail_default": True},
    "dinero": {"label": "Facturación y pagos", "help": "Facturas, cobros, pagos a digitadores y gastos.", "mail_default": True},
    "sistema": {"label": "Sistema", "help": "Alertas del sistema y pedidos de reimpresión.", "mail_default": True},
}
_PREFIX_GROUP = (("event_assigned", "asignacion"), ("crm_assigned", "asignacion"), ("reminder", "recordatorios"), ("event", "eventos"), ("roster", "eventos"), ("inventory", "inventario"),
                 ("almacen", "inventario"), ("crm", "crm"), ("calendar", "recordatorios"), ("legalization", "legalizaciones"), ("invoice", "dinero"), ("payout", "dinero"), ("expense", "dinero"))
PUSH_KIND = "notification_push"
KICK_KEY = "gw_notify_kicks"          # session.info: horas (None = ya) en que hay que despertar la cola después del commit


def group_of(kind: str) -> str:
    k = (kind or "").lower()
    for prefix, grp in _PREFIX_GROUP:
        if k.startswith(prefix):
            return grp
    return "sistema"


def prefs_for(db: Session, staff_ids: list, grp: str) -> dict:
    """{staff_id: (push, mail)} para ese grupo, con lo de por defecto donde la persona no ha tocado nada. Una sola consulta."""
    default = (True, bool(GROUPS.get(grp, GROUPS["sistema"])["mail_default"]))
    out = {int(i): default for i in staff_ids}
    if out:
        for row in db.query(NotificationPref).filter(NotificationPref.staff_user_id.in_(list(out)), NotificationPref.grp == grp).all():
            out[int(row.staff_user_id)] = (bool(row.push), bool(row.mail))
    return out


def kick_later(db: Session, at=None) -> None:
    """Pide despertar la cola DESPUÉS de que esta transacción confirme (ahora, o a la hora `at` UTC para lo programado). Lo ejecuta el oyente `after_commit` de abajo: quien llama no tiene que acordarse de `jobs.kick()`."""
    db.info.setdefault(KICK_KEY, []).append(at)


@sa_event.listens_for(Session, "after_commit")
def _kick_after_commit(session) -> None:
    kicks = session.info.pop(KICK_KEY, None)
    if not kicks:
        return
    if any(k is None for k in kicks):
        jobs.kick()
    horizon = utcnow() + MAX_SCHEDULE
    for at in sorted({k for k in kicks if k is not None}):
        if at <= horizon:          # Cloud Tasks admite programar hasta 30 días; lo más lejano lo recoge el barrido de la cola cuando le llegue la hora
            jobs.kick(at)


@sa_event.listens_for(Session, "after_rollback")
def _drop_kicks(session) -> None:
    session.info.pop(KICK_KEY, None)


def notify(db: Session, staff_ids: Iterable[int], *, kind: str, title: str, body: str = "", url: Optional[str] = None, event_id: Optional[int] = None,
           dedupe_key: Optional[str] = None, mail: bool = True, exclude: Optional[int] = None) -> int:
    """Crea el aviso de la campana para cada cuenta y encola su envío al celular (Web Push) y, si corresponde, el correo. `mail=False`: este aviso nunca va por correo.
    `exclude`: la cuenta que hizo la acción (no se avisa a sí misma). La cola se despierta sola al confirmar la transacción."""
    created = 0
    url = internal_url(url)
    ids = [i for i in dict.fromkeys(int(i) for i in staff_ids if i) if i != exclude]
    if not ids:
        return 0
    prefs = prefs_for(db, ids, group_of(kind))
    push_on = webpush.enabled()
    for sid in ids:
        if dedupe_key and db.query(Notification.id).filter(Notification.staff_user_id == sid, Notification.dedupe_key == dedupe_key).first():
            continue
        row = Notification(staff_user_id=sid, kind=kind[:40], title=title[:MAX_TITLE], body=(body or "")[:MAX_BODY] or None, url=url, event_id=event_id, dedupe_key=dedupe_key, created_at=utcnow())
        db.add(row)
        db.flush()
        created += 1
        want_push, want_mail = prefs[sid]
        if mail and want_mail:
            jobs.enqueue(db, KIND, {"notification_id": int(row.id)}, max_attempts=4, dedupe_key=f"{KIND}:{row.id}")
        if push_on and want_push:
            jobs.enqueue(db, PUSH_KIND, {"notification_id": int(row.id)}, max_attempts=3, dedupe_key=f"{PUSH_KIND}:{row.id}")
    if created:
        kick_later(db)
    return created


@jobs.handler("notification_push")
def run_push(payload: dict) -> None:
    """Manda el aviso a todos los celulares/navegadores suscritos de la cuenta. Idempotente a efectos prácticos (un reintento repite la notificación con el mismo `tag`: el sistema la reemplaza, no la duplica)."""
    if not webpush.enabled():
        return
    with SessionLocal() as db:
        note = db.get(Notification, int(payload["notification_id"]))
        if note is None or note.read_at is not None:
            return
        subs = db.query(PushSubscription).filter(PushSubscription.staff_user_id == note.staff_user_id).all()
        if not subs:
            return
        unread = db.query(Notification.id).filter(Notification.staff_user_id == note.staff_user_id, Notification.read_at.is_(None)).count()
        data = {"id": int(note.id), "title": note.title, "body": (note.body or "")[:300], "url": note.url or "/", "unread": unread, "tag": f"gw-{note.id}"}
        failed = 0
        for sub in subs:
            try:
                code = webpush.send(sub.endpoint, sub.p256dh, sub.auth, data)
            except Exception:  # noqa: BLE001 — red caída con ese servicio de push: se cuenta y se reintenta el trabajo
                code = 0
            if code in (404, 410):
                db.delete(sub)                               # el navegador canceló la suscripción: no se vuelve a intentar
            elif 200 <= code < 300:
                sub.last_ok_at, sub.fail_count = utcnow(), 0
            else:
                sub.fail_count = int(sub.fail_count or 0) + 1
                failed += 1
                if sub.fail_count >= 20:
                    db.delete(sub)
        db.commit()
        if failed and failed == len(subs):
            raise RuntimeError("no se pudo entregar la notificación a ningún dispositivo")


def internal_url(url: Optional[str]) -> Optional[str]:
    """Solo rutas de la propia aplicación («/inventario»); «//otro-sitio», «/\\otro», esquemas o espacios se descartan (F5-9 D, D3: la campana y el correo no redirigen afuera)."""
    if not isinstance(url, str) or not url.startswith("/") or url.startswith("//") or "\\" in url or any(c.isspace() for c in url) or len(url) > 500:
        return None
    return url


def render_mail(title: str, body: str, url: str = "") -> dict:
    link = f"\n\nAbrir en Orum: {url}" if url else ""
    e = html.escape
    page = f"<p><a href=\"{e(url)}\">Abrir en Orum</a></p>" if url else ""
    return {"subject": clean_subject(title), "text": f"{title}\n\n{body or ''}{link}".strip(),
            "html": f"<div style=\"font-family:Agrandir,Arial,Helvetica,sans-serif;max-width:600px;margin:0 auto;color:#222;line-height:1.5\"><p><b>{e(title)}</b></p><p>{e(body or '')}</p>{page}</div>"}


def absolute(url: Optional[str]) -> str:
    base = publicurl.base()
    return f"{base}{url}" if base and url and url.startswith("/") else ""


@jobs.handler("notification_mail")
def run_mail(payload: dict) -> None:
    with SessionLocal() as db:
        note = db.get(Notification, int(payload["notification_id"]))
        target = db.get(StaffUser, note.staff_user_id) if note is not None else None
        to = valid_email(target.email) if target is not None else ""
        if note is None or not to or not target.is_active or target.archived_at is not None:
            return                                           # ya no corresponde enviar: no es un error
        mail = render_mail(note.title, note.body or "", absolute(note.url))
        result = send_mail(to, mail["subject"], mail["text"], html=mail["html"])
        if not result.get("sent"):
            if "quedó guardado" in str(result.get("detail")):
                log.warning("notificación: el correo no está configurado; quedó guardado")
                return
            raise RuntimeError("no se pudo enviar el correo de la notificación")


def serialize(n: Notification) -> dict:
    return {"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "url": n.url, "event_id": n.event_id, "created_at": n.created_at.isoformat() + "Z", "read": n.read_at is not None}


# ------------------------------------------------------------------ limpieza (docs/30, fase 8)
OLD_NOTIFICATION_DAYS = 180
OLD_JOB_DAYS = 45
PRUNABLE_JOB_KINDS = ("notification_push", "notification_mail", "reminder_fire", "assembly_link_mail", "pool_link_mail", "pool_code_mail")


def purge_old(db: Session) -> dict:
    """Borra lo que ya no sirve y solo hace crecer la base: avisos LEÍDOS de hace más de 180 días y trabajos TERMINADOS de avisos y recordatorios de hace más de 45 días (los demás tipos de
    trabajo se conservan: algunos usan su llave para no repetirse nunca). La llama la purga diaria del Job de operaciones, cuando la base ya está despierta. Confirma sola."""
    from datetime import timedelta

    from app.models import Job
    now = utcnow()
    notes = db.query(Notification).filter(Notification.read_at.isnot(None), Notification.created_at < now - timedelta(days=OLD_NOTIFICATION_DAYS)).delete(synchronize_session=False)
    old_jobs = db.query(Job).filter(Job.kind.in_(PRUNABLE_JOB_KINDS), Job.status == "done", Job.finished_at < now - timedelta(days=OLD_JOB_DAYS)).delete(synchronize_session=False)
    db.commit()
    return {"notifications": int(notes or 0), "jobs": int(old_jobs or 0)}
