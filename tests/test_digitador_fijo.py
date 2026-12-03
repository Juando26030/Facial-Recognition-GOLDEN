"""docs/30 · fase 2 (3-dic-2026): «digitador fijo» = cuenta de digitador compartida. Varios equipos y eventos a la vez, sin autorización del coordinador, pide el nombre de quien la usa,
no se borra con los temporales del evento y no entra al llamado de asistencia (no cuenta para pagos)."""
from fastapi.testclient import TestClient

from app.models import AuditAction, EventStaffAuthorization, StaffUser
from tests.conftest import login


def _make(client, factory, db):
    coord = factory.staff("coordinador", "coord")
    ev = factory.event("en_proceso", coordinator=coord)
    login(client, "coord")
    r = client.post(f"/api/events/{ev.id}/staff-users", json={"username": "apoyo1", "role": "digitador", "fixed": True})
    assert r.status_code == 200, r.text
    return coord, ev, r.json()


def test_fixed_account_is_created_with_a_generated_password_shown_once(client, factory, db):
    coord, ev, d = _make(client, factory, db)
    assert d["shared"] is True and d["credentials"]["username"] == "apoyo1" and len(d["credentials"]["password"]) >= 10
    acc = db.query(StaffUser).filter_by(username="apoyo1").one()
    assert acc.shared_account and acc.role == "digitador" and not acc.must_change_password
    assert client.post(f"/api/events/{ev.id}/staff-users", json={"username": "12345678", "role": "digitador", "fixed": True}).status_code == 400          # no puede parecer una cédula
    listed = client.get(f"/api/events/{ev.id}/staff-users").json()
    assert [u["shared"] for u in listed if u["username"] == "apoyo1"] == [True] and all("password" not in u for u in listed)


def test_same_fixed_account_serves_several_events_and_a_normal_account_is_not_converted(client, factory, db):
    coord, ev, d = _make(client, factory, db)
    ev2 = factory.event("en_proceso", coordinator=coord)
    again = client.post(f"/api/events/{ev2.id}/staff-users", json={"username": "apoyo1", "role": "digitador", "fixed": True}).json()
    assert again["existing"] is True and again["already"] is False and "credentials" not in again
    assert db.query(EventStaffAuthorization).filter_by(staff_user_id=d["id"]).count() == 2
    client.post(f"/api/events/{ev.id}/staff-users", json={"username": "1020304050", "role": "digitador", "full_name": "Ana"})
    assert client.post(f"/api/events/{ev.id}/staff-users", json={"username": "1020304050", "role": "digitador", "fixed": True}).status_code == 400


def test_login_from_two_devices_at_once_without_approval_and_asks_who_is_using_it(client, factory, db):
    coord, ev, d = _make(client, factory, db)
    pw = d["credentials"]["password"]
    from app.main import app
    a, b = TestClient(app), TestClient(app)
    for c in (a, b):
        r = c.post("/login", data={"username": "apoyo1", "password": pw}, follow_redirects=False)
        assert r.status_code in (302, 303) and "/ingreso/espera" not in r.headers["location"]          # sin fila de espera del coordinador
    assert a.get("/api/my-events").status_code == 403                                              # todavía no dijo quién es
    assert a.get("/", follow_redirects=False, headers={"accept": "text/html"}).headers["location"] == "/quien-usa"
    assert a.post("/quien-usa", data={"person": "x"}, follow_redirects=False).status_code == 400
    assert a.post("/quien-usa", data={"person": "Laura Gómez"}, follow_redirects=False).status_code == 303
    assert b.post("/quien-usa", data={"person": "Pedro Ruiz"}, follow_redirects=False).status_code == 303
    assert a.get("/api/my-events").status_code == 200 and b.get("/api/my-events").status_code == 200  # las dos sesiones siguen vivas a la vez
    notes = [r.detail for r in db.query(AuditAction).filter(AuditAction.action == "shared_login").all()]
    assert len(notes) == 2 and any("Laura Gómez" in n for n in notes) and any("Pedro Ruiz" in n for n in notes)


def test_fixed_account_survives_purge_and_is_out_of_attendance(client, factory, db):
    coord, ev, d = _make(client, factory, db)
    client.post(f"/api/events/{ev.id}/staff-users", json={"username": "1020304050", "role": "digitador", "full_name": "Ana"})
    att = client.get(f"/api/events/{ev.id}/staff-attendance").json()
    names = str(att)
    assert "1020304050" in names or "Ana" in names
    assert "apoyo1" not in names
    assert client.post(f"/api/events/{ev.id}/staff-users/purge-temporary").status_code == 200
    db.expire_all()
    assert db.query(StaffUser).filter_by(username="apoyo1").count() == 1                         # la cuenta fija queda (solo se quita del evento)
    assert db.query(StaffUser).filter_by(username="1020304050").count() == 0
    assert db.query(EventStaffAuthorization).filter_by(staff_user_id=d["id"], event_id=ev.id).count() == 0


def test_reset_generates_a_new_password_for_the_fixed_account(client, factory, db):
    coord, ev, d = _make(client, factory, db)
    r = client.put(f"/api/staff/{d['id']}/password", json={"generate": True})
    assert r.status_code == 200 and r.json().get("new_password") not in (None, d["credentials"]["password"])
    assert client.put(f"/api/staff/{d['id']}/password", json={"use_username": True}).status_code == 400
