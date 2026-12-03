"""Notificaciones dentro de la aplicación (campana): cada cuenta ve SOLO las suyas. Cualquier cuenta con sesión (incluidos digitador y cliente). Sin sondeo: la página las pide al abrir y al pulsar la campana."""
from typing import Dict

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import notifications, webpush
from app.auth import get_current_staff
from app.database import get_db
from app.models import Notification, NotificationPref, PushSubscription, StaffUser
from app.timeutil import utcnow

router = APIRouter()


@router.get("/notifications")
def list_notifications(unread: bool = False, limit: int = 30, db: Session = Depends(get_db), staff: StaffUser = Depends(get_current_staff)):
    limit = max(1, min(int(limit or 30), 100))
    base = db.query(Notification).filter(Notification.staff_user_id == staff.id)
    count = base.filter(Notification.read_at.is_(None)).count()
    q = base.filter(Notification.read_at.is_(None)) if unread else base
    rows = q.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit).all()
    return {"unread": count, "items": [notifications.serialize(n) for n in rows]}


@router.post("/notifications/read-all")
def read_all(db: Session = Depends(get_db), staff: StaffUser = Depends(get_current_staff)):
    n = db.query(Notification).filter(Notification.staff_user_id == staff.id, Notification.read_at.is_(None)).update({"read_at": utcnow()}, synchronize_session=False)
    db.commit()
    return {"marked": n, "unread": 0}


@router.post("/notifications/{notification_id}/read")
def read_one(notification_id: int, db: Session = Depends(get_db), staff: StaffUser = Depends(get_current_staff)):
    row = db.query(Notification).filter(Notification.id == notification_id, Notification.staff_user_id == staff.id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Notificación no encontrada")
    if row.read_at is None:
        row.read_at = utcnow()
        db.commit()
    unread = db.query(Notification).filter(Notification.staff_user_id == staff.id, Notification.read_at.is_(None)).count()
    return {"ok": True, "unread": unread}


# ---- Notificaciones al celular (Web Push) y preferencias (docs/30, fase 1) -----------------------------------------------------------------------------------------------------
class PushSubIn(BaseModel):
    endpoint: str
    keys: Dict[str, str]


class PushOffIn(BaseModel):
    endpoint: str


class PrefIn(BaseModel):
    group: str
    push: bool
    mail: bool


@router.get("/notifications/setup")
def setup(db: Session = Depends(get_db), staff: StaffUser = Depends(get_current_staff)):
    """Lo que la campana necesita UNA vez por página: quién soy, cuántas sin leer, si el envío al celular está encendido y su llave pública. Una sola consulta de conteo."""
    unread = db.query(Notification.id).filter(Notification.staff_user_id == staff.id, Notification.read_at.is_(None)).count()
    return {"me": staff.id, "unread": unread, "push": {"enabled": webpush.enabled(), "key": webpush.public_key_b64()}}


@router.post("/notifications/push/subscribe")
def push_subscribe(data: PushSubIn, request: Request, db: Session = Depends(get_db), staff: StaffUser = Depends(get_current_staff)):
    """Este navegador/celular queda recibiendo los avisos de ESTA cuenta. Si el mismo dispositivo estaba a nombre de otra cuenta (equipo compartido), pasa a esta."""
    if not webpush.enabled():
        raise HTTPException(status_code=409, detail="Las notificaciones al celular no están configuradas en este servidor")
    p256dh, auth = (data.keys.get("p256dh") or "").strip(), (data.keys.get("auth") or "").strip()
    if not webpush.allowed_endpoint(data.endpoint) or not (60 <= len(p256dh) <= 200) or not (10 <= len(auth) <= 100):
        raise HTTPException(status_code=400, detail="Este navegador no entregó una suscripción válida")
    row = db.query(PushSubscription).filter(PushSubscription.endpoint == data.endpoint).first()
    if row is None:
        if db.query(PushSubscription.id).filter(PushSubscription.staff_user_id == staff.id).count() >= 20:          # tope por cuenta: se borra la más vieja
            old = db.query(PushSubscription).filter(PushSubscription.staff_user_id == staff.id).order_by(PushSubscription.created_at).first()
            db.delete(old)
        row = PushSubscription(endpoint=data.endpoint, created_at=utcnow())
        db.add(row)
    row.staff_user_id, row.p256dh, row.auth, row.fail_count = staff.id, p256dh, auth, 0
    row.user_agent = (request.headers.get("user-agent") or "")[:200] or None
    db.commit()
    return {"ok": True}


@router.post("/notifications/push/unsubscribe")
def push_unsubscribe(data: PushOffIn, db: Session = Depends(get_db), staff: StaffUser = Depends(get_current_staff)):
    n = db.query(PushSubscription).filter(PushSubscription.endpoint == data.endpoint, PushSubscription.staff_user_id == staff.id).delete(synchronize_session=False)
    db.commit()
    return {"ok": True, "removed": n}


@router.post("/notifications/push/test")
def push_test(db: Session = Depends(get_db), staff: StaffUser = Depends(get_current_staff)):
    """«Probar»: un aviso de prueba a la propia cuenta (campana + celular), para confirmar que el dispositivo quedó recibiendo."""
    notifications.notify(db, [staff.id], kind="system_test", title="Prueba de notificaciones", body="Si ves esto en tu celular o computador, las notificaciones de Orum quedaron activas.", url="/inicio", mail=False)
    db.commit()
    return {"ok": True, "devices": db.query(PushSubscription.id).filter(PushSubscription.staff_user_id == staff.id).count()}


@router.get("/notifications/prefs")
def get_prefs(db: Session = Depends(get_db), staff: StaffUser = Depends(get_current_staff)):
    saved = {r.grp: r for r in db.query(NotificationPref).filter(NotificationPref.staff_user_id == staff.id).all()}
    out = []
    for key, g in notifications.GROUPS.items():
        r = saved.get(key)
        out.append({"group": key, "label": g["label"], "help": g["help"], "push": bool(r.push) if r else True, "mail": bool(r.mail) if r else bool(g["mail_default"])})
    return {"groups": out, "has_email": bool((staff.email or "").strip()), "push_enabled": webpush.enabled()}


@router.put("/notifications/prefs")
def put_pref(data: PrefIn, db: Session = Depends(get_db), staff: StaffUser = Depends(get_current_staff)):
    if data.group not in notifications.GROUPS:
        raise HTTPException(status_code=400, detail="Ese grupo de avisos no existe")
    row = db.query(NotificationPref).filter(NotificationPref.staff_user_id == staff.id, NotificationPref.grp == data.group).first()
    if row is None:
        row = NotificationPref(staff_user_id=staff.id, grp=data.group)
        db.add(row)
    row.push, row.mail = bool(data.push), bool(data.mail)
    db.commit()
    return {"ok": True}
