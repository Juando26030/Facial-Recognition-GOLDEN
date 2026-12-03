"""docs/30 · fase 1 (3-dic-2026): contable e inventario asignables al evento, notificaciones de las acciones (campana + celular + correo según grupo y preferencias) y recordatorios programados."""
import json
from datetime import timedelta
from pathlib import Path

import pytest

from app import jobs, notifications, reminders, webpush
from app.models import CalendarNote, Job, Notification, NotificationPref, PushSubscription
from app.timeutil import utcnow
from tests.conftest import login

SRC = Path(__file__).resolve().parent.parent
ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc123"
KEYS = {"p256dh": "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4", "auth": "BTBZMqHH6r4Tts7J_aSIgg"}


# ------------------------------------------------------------------ parte pura
def test_webpush_encryption_matches_the_rfc_8291_example():
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.derive_private_key(int.from_bytes(webpush.unb64u("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
    out = webpush.encrypt(b"When I grow up, I want to be a watermelon", KEYS["p256dh"], KEYS["auth"], salt=webpush.unb64u("DGv6ra1nlYgDCS1FRnbzlw"), server_key=key)
    assert webpush.b64u(out) == ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


def test_webpush_is_off_without_key_and_only_talks_to_known_push_services(monkeypatch):
    monkeypatch.delenv("WEBPUSH_VAPID_KEY", raising=False)
    assert not webpush.enabled() and webpush.public_key_b64() == ""
    monkeypatch.setenv("WEBPUSH_VAPID_KEY", webpush.new_private_key_b64())
    assert webpush.enabled() and len(webpush.unb64u(webpush.public_key_b64())) == 65
    assert webpush.vapid_header(ENDPOINT).startswith("vapid t=")
    assert webpush.allowed_endpoint(ENDPOINT) and webpush.allowed_endpoint("https://web.push.apple.com/x") and webpush.allowed_endpoint("https://updates.push.services.mozilla.com/wpush/v2/x")
    for bad in ("http://fcm.googleapis.com/x", "https://evil.example/x", "https://fcm.googleapis.com.evil.example/x", "https://169.254.169.254/latest", ""):
        assert not webpush.allowed_endpoint(bad)


def test_groups_cover_every_kind_and_default_to_sistema():
    g = notifications.group_of
    assert g("event_assigned") == "asignacion" and g("event_state") == "eventos" and g("roster_loaded") == "eventos" and g("inventory_ready") == "inventario"
    assert g("crm_assigned_task") == "asignacion" and g("crm_stage") == "crm" and g("reminder_crm") == "recordatorios" and g("legalization_approved") == "legalizaciones"
    assert g("system_alert") == "sistema" and g("lo_que_sea") == "sistema"
    assert all({"label", "help", "mail_default"} <= set(v) for v in notifications.GROUPS.values())


def test_handlers_are_registered_for_the_general_queue():
    for kind, mod in ((notifications.PUSH_KIND, "app.notifications"), (reminders.KIND, "app.reminders")):
        assert kind in jobs.GENERAL_KINDS and jobs.HANDLER_MODULES[kind] == mod


def test_bell_is_top_right_pushes_instead_of_polling_and_service_worker_does_not_intercept():
    js = (SRC / "static/js/notifications.js").read_text(encoding="utf-8")
    assert "setInterval" not in js and "GW.poll" not in js                      # nada consulta por su cuenta
    assert "navigator.serviceWorker.addEventListener('message'" in js and "/gw-push-sw.js" in js and "/api/notifications/setup" in js
    assert ".golden-header .golden-nav" in js and "alert(" not in js and "confirm(" not in js
    sw = (SRC / "static/js/gw-push-sw.js").read_text(encoding="utf-8")
    assert "addEventListener('push'" in sw and "addEventListener('notificationclick'" in sw and "addEventListener('fetch'" not in sw
    css = (SRC / "static/css/gw-notifications.css").read_text(encoding="utf-8")
    assert "top: var(--gw-sp-3)" in css and "bottom: var(--gw-sp-4)" not in css


# ------------------------------------------------------------------ con base de datos
@pytest.fixture
def pushes(monkeypatch):
    monkeypatch.setenv("WEBPUSH_VAPID_KEY", webpush.new_private_key_b64())
    sent = []

    def fake(endpoint, p256dh, auth, payload, urgency="normal"):
        sent.append({"endpoint": endpoint, **payload})
        return 410 if "gone" in endpoint else 201

    monkeypatch.setattr("app.notifications.webpush.send", fake)
    return sent


@pytest.fixture
def mails(monkeypatch):
    sent = []

    def fake(to, subject, body, attachments=None, html=None, reply_to=None):
        sent.append({"to": to, "subject": subject})
        return {"sent": True, "detail": "prueba"}

    monkeypatch.setattr("app.notifications.send_mail", fake)
    return sent


def _team(factory):
    factory.staff("super_admin", "sup")
    return {"coord": factory.staff("coordinador", "coord", email="coord@ejemplo.com"), "com": factory.staff("comercial", "com", email="com@ejemplo.com"),
            "cont": factory.staff("contabilidad", "cont", email="cont@ejemplo.com"), "alm": factory.staff("almacen", "alm", email="alm@ejemplo.com")}


def test_event_roles_list_and_assignment_validates_the_role(client, factory, db):
    t = _team(factory)
    ev = factory.event("creado", coordinator=t["coord"], commercial=t["com"])
    login(client, "sup")
    roles = client.get("/api/staff/event-roles").json()
    assert [p["id"] for p in roles["accounting"]] == [t["cont"].id] and [p["id"] for p in roles["inventory"]] == [t["alm"].id]
    r = client.patch(f"/api/events/{ev.id}", json={"accounting_staff_id": t["cont"].id, "inventory_staff_id": t["alm"].id})
    assert r.status_code == 200 and r.json()["accounting_staff_id"] == t["cont"].id and r.json()["inventory_name"] and r.json()["accounting_name"]
    assert client.patch(f"/api/events/{ev.id}", json={"accounting_staff_id": t["alm"].id}).status_code == 400          # almacén no es contable
    assert client.patch(f"/api/events/{ev.id}", json={"inventory_staff_id": t["coord"].id}).status_code == 400
    assert client.patch(f"/api/events/{ev.id}", json={"name": "Otro nombre"}).json()["accounting_staff_id"] == t["cont"].id          # no mandarlo = no tocarlo
    assert client.patch(f"/api/events/{ev.id}", json={"accounting_staff_id": None}).json()["accounting_staff_id"] is None          # null explícito = quitarlo


def test_assigning_notifies_the_new_person_by_bell_push_and_mail_but_never_the_actor(client, factory, db, pushes, mails):
    t = _team(factory)
    ev = factory.event("creado", coordinator=t["coord"], commercial=t["com"])
    db.add(PushSubscription(staff_user_id=t["cont"].id, endpoint=ENDPOINT, p256dh=KEYS["p256dh"], auth=KEYS["auth"], created_at=utcnow()))
    db.commit()
    login(client, "sup")
    assert client.patch(f"/api/events/{ev.id}", json={"accounting_staff_id": t["cont"].id}).status_code == 200
    db.expire_all()
    mine = db.query(Notification).filter(Notification.staff_user_id == t["cont"].id).all()
    assert len(mine) == 1 and mine[0].kind == "event_assigned" and "contable" in mine[0].title and mine[0].event_id == ev.id
    assert [p["id"] for p in pushes] == [mine[0].id] and pushes[0]["unread"] == 1 and pushes[0]["url"].startswith("/")
    assert [m["to"] for m in mails] == ["cont@ejemplo.com"]                      # «me asignaron algo» va por correo por defecto
    sup = db.query(Notification).join(notifications.StaffUser, notifications.StaffUser.id == Notification.staff_user_id).filter(notifications.StaffUser.username == "sup").count()
    assert sup == 0                                                              # quien hizo el cambio no se avisa a sí mismo


def test_event_data_change_goes_to_the_people_of_the_event_without_mail(client, factory, db, mails):
    t = _team(factory)
    ev = factory.event("creado", coordinator=t["coord"], commercial=t["com"], accounting_staff_id=t["cont"].id, inventory_staff_id=t["alm"].id, city="Bogotá")
    login(client, "sup")
    assert client.patch(f"/api/events/{ev.id}", json={"city": "Cali"}).status_code == 200
    db.expire_all()
    rows = db.query(Notification).filter(Notification.event_id == ev.id, Notification.kind == "event_changed").all()
    assert sorted(n.staff_user_id for n in rows) == sorted(x.id for x in t.values()) and all("Cali" in (n.body or "") for n in rows)
    assert not [m for m in mails if "Cambiaron" in m["subject"]]                 # la campana y el celular bastan: el correo de campos clave ya existía aparte


def test_preferences_turn_off_push_and_mail_per_group_and_the_bell_always_gets_it(client, factory, db, pushes, mails):
    t = _team(factory)
    ev = factory.event("creado", coordinator=t["coord"])
    db.add(PushSubscription(staff_user_id=t["cont"].id, endpoint=ENDPOINT, p256dh=KEYS["p256dh"], auth=KEYS["auth"], created_at=utcnow()))
    db.commit()
    login(client, "cont")
    groups = {g["group"]: g for g in client.get("/api/notifications/prefs").json()["groups"]}
    assert groups["asignacion"]["mail"] is True and groups["eventos"]["mail"] is False and all(g["push"] for g in groups.values())
    assert client.put("/api/notifications/prefs", json={"group": "asignacion", "push": False, "mail": False}).status_code == 200
    assert client.put("/api/notifications/prefs", json={"group": "no_existe", "push": True, "mail": True}).status_code == 400
    assert db.query(NotificationPref).filter_by(staff_user_id=t["cont"].id, grp="asignacion").one().push is False
    login(client, "sup")
    client.patch(f"/api/events/{ev.id}", json={"accounting_staff_id": t["cont"].id})
    db.expire_all()
    assert db.query(Notification).filter(Notification.staff_user_id == t["cont"].id).count() == 1 and pushes == [] and mails == []


def test_push_subscribe_moves_a_shared_device_to_the_current_account_and_gone_endpoints_are_removed(client, factory, db, pushes):
    t = _team(factory)
    login(client, "coord")
    setup = client.get("/api/notifications/setup").json()
    assert setup["me"] == t["coord"].id and setup["push"]["enabled"] and setup["push"]["key"] and setup["unread"] == 0
    assert client.post("/api/notifications/push/subscribe", json={"endpoint": "https://evil.example/x", "keys": KEYS}).status_code == 400
    assert client.post("/api/notifications/push/subscribe", json={"endpoint": ENDPOINT, "keys": KEYS}).status_code == 200
    login(client, "com")
    assert client.post("/api/notifications/push/subscribe", json={"endpoint": ENDPOINT, "keys": KEYS}).status_code == 200
    db.expire_all()
    assert db.query(PushSubscription).one().staff_user_id == t["com"].id          # mismo dispositivo, otra sesión: pasa a la cuenta actual
    assert client.post("/api/notifications/push/test").json()["devices"] == 1 and len(pushes) == 1 and pushes[0]["title"] == "Prueba de notificaciones"
    db.add(PushSubscription(staff_user_id=t["com"].id, endpoint=ENDPOINT + "-gone", p256dh=KEYS["p256dh"], auth=KEYS["auth"], created_at=utcnow()))
    db.commit()
    client.post("/api/notifications/push/test")
    db.expire_all()
    assert [s.endpoint for s in db.query(PushSubscription).all()] == [ENDPOINT]          # el servicio dijo 410: se borra y no se reintenta
    assert client.post("/api/notifications/push/unsubscribe", json={"endpoint": ENDPOINT}).json()["removed"] == 1


def test_calendar_note_with_reminder_schedules_one_job_at_its_hour_and_fires_once(client, factory, db):
    t = _team(factory)
    login(client, "coord")
    when = utcnow() + timedelta(days=2)
    local = notifications_local(when)
    r = client.post("/api/calendar/notes", json={"date": when.date().isoformat(), "text": "Confirmar transporte", "target_staff_ids": [t["com"].id], "remind_at": local})
    assert r.status_code == 200 and r.json()["remind_at"] == local
    note = db.query(CalendarNote).one()
    assert db.query(Notification).filter_by(staff_user_id=t["com"].id, kind="calendar_note").count() == 1          # aviso inmediato a quien se dirigió
    job = db.query(Job).filter(Job.kind == reminders.KIND).one()
    assert job.status == "queued" and abs((job.run_at - note.remind_at).total_seconds()) < 1 and json.loads(job.payload_json)["src"] == "calendar"          # UNA tarea, a su hora
    reminders.run(json.loads(job.payload_json))
    reminders.run(json.loads(job.payload_json))                                  # idempotente
    db.expire_all()
    fired = db.query(Notification).filter(Notification.kind == "reminder_calendar").all()
    assert sorted(n.staff_user_id for n in fired) == sorted([t["com"].id, t["coord"].id]) and "Confirmar transporte" in fired[0].title
    assert client.post("/api/calendar/notes", json={"date": when.date().isoformat(), "text": "x", "remind_at": "2020-01-01T08:00"}).status_code == 400


def notifications_local(when):
    from app.timeutil import to_local
    return to_local(when).strftime("%Y-%m-%dT%H:%M")


def test_changed_reminder_hour_makes_the_old_job_a_no_op(factory, db):
    t = _team(factory)
    note = CalendarNote(date=utcnow().date(), text="Llamar", created_by_id=t["coord"].id, remind_at=(utcnow() + timedelta(hours=3)).replace(microsecond=0))
    db.add(note)
    db.flush()
    reminders.schedule_note(db, note)
    db.commit()
    old = json.loads(db.query(Job).filter(Job.kind == reminders.KIND).one().payload_json)
    note.remind_at = note.remind_at + timedelta(hours=1)
    db.commit()
    reminders.run(old)
    assert db.query(Notification).filter(Notification.kind == "reminder_calendar").count() == 0


def test_manifest_and_push_worker_are_served(client):
    m = client.get("/manifest.webmanifest")
    assert m.status_code == 200 and m.json()["display"] == "standalone" and m.json()["start_url"] == "/inicio"
    sw = client.get("/gw-push-sw.js")
    assert sw.status_code == 200 and sw.headers["service-worker-allowed"] == "/" and "javascript" in sw.headers["content-type"]
