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


# ---------------------------------------------------------------- 17-dic-2026 (Juan David): contraseña escrita a mano y que nunca se pide cambiar
MANUAL_PW = "PlanB2026apoyo"


def _make_manual(client, factory, db, pw=MANUAL_PW):
    coord = factory.staff("coordinador", "coord")
    ev = factory.event("en_proceso", coordinator=coord)
    login(client, "coord")
    r = client.post(f"/api/events/{ev.id}/staff-users", json={"username": "apoyo2", "role": "digitador", "fixed": True, "password": pw, "password_confirm": pw})
    assert r.status_code == 200, r.text
    return coord, ev, r.json()


def test_fixed_password_rules_are_pure():
    from app import security
    assert security.fixed_password_problem("", None, "apoyo2") == "Escribe la contraseña de la cuenta fija"
    assert security.fixed_password_problem(MANUAL_PW, "otra", "apoyo2") == "Las contraseñas no coinciden"
    assert security.fixed_password_problem("corta1", "corta1", "apoyo2") is not None
    assert security.fixed_password_problem("soloLetrasLargas", None, "apoyo2") is not None
    assert security.fixed_password_problem(MANUAL_PW, MANUAL_PW, "apoyo2") is None
    assert security.must_change_on_set_by_other("digitador", shared=True) is False and security.must_change_on_set_by_other("coordinador", shared=True) is False
    assert security.must_change_on_set_by_other("coordinador") is True


def test_fixed_account_with_manual_password_logs_in_and_is_never_asked_to_change_it(client, factory, db):
    coord, ev, d = _make_manual(client, factory, db)
    assert d["password_set"] == "manual" and "credentials" not in d and MANUAL_PW not in str(d)          # la que se escribió no vuelve
    acc = db.query(StaffUser).filter_by(username="apoyo2").one()
    assert acc.shared_account and not acc.must_change_password
    assert all(MANUAL_PW not in (a.detail or "") for a in db.query(AuditAction).all())
    from app.main import app
    c = TestClient(app)
    r = c.post("/login", data={"username": "apoyo2", "password": MANUAL_PW}, follow_redirects=False)
    assert r.status_code in (302, 303) and "cambiar-contrasena" not in r.headers["location"]
    assert c.post("/quien-usa", data={"person": "Laura Gómez"}, follow_redirects=False).status_code == 303
    assert c.get("/api/my-events").status_code == 200
    assert c.get("/cambiar-contrasena", follow_redirects=False).status_code == 302          # quien la usa no la cambia
    assert c.post("/cambiar-contrasena", data={"current": MANUAL_PW, "password": "OtraClave2026x", "confirm": "OtraClave2026x"}).status_code == 403
    # aunque la marca quedara encendida por un dato viejo, al entrar nunca se pide cambiarla
    acc.must_change_password = True
    db.commit()
    c2 = TestClient(app)
    r = c2.post("/login", data={"username": "apoyo2", "password": MANUAL_PW}, follow_redirects=False)
    assert r.status_code in (302, 303) and "cambiar-contrasena" not in r.headers["location"]


def test_manual_password_is_validated_and_must_match(client, factory, db):
    coord = factory.staff("coordinador", "coord")
    ev = factory.event("en_proceso", coordinator=coord)
    login(client, "coord")
    r = client.post(f"/api/events/{ev.id}/staff-users", json={"username": "apoyo3", "role": "digitador", "fixed": True, "password": MANUAL_PW, "password_confirm": "distinta123"})
    assert r.status_code == 400 and "no coinciden" in r.json()["detail"]
    r = client.post(f"/api/events/{ev.id}/staff-users", json={"username": "apoyo3", "role": "digitador", "fixed": True, "password": "abc", "password_confirm": "abc"})
    assert r.status_code == 400
    assert db.query(StaffUser).filter_by(username="apoyo3").count() == 0


def test_existing_fixed_account_keeps_its_password_when_assigned_again(client, factory, db):
    coord, ev, d = _make_manual(client, factory, db)
    ev2 = factory.event("en_proceso", coordinator=coord)
    again = client.post(f"/api/events/{ev2.id}/staff-users", json={"username": "apoyo2", "role": "digitador", "fixed": True, "password": "OtraClave2026x", "password_confirm": "OtraClave2026x"}).json()
    assert again["existing"] is True and again["password_ignored"] is True
    from app.auth import verify_password
    db.expire_all()
    assert verify_password(MANUAL_PW, db.query(StaffUser).filter_by(username="apoyo2").one().password_hash)


def test_manual_password_survives_purge_of_temporary_accounts(client, factory, db):
    coord, ev, d = _make_manual(client, factory, db)
    ev2 = factory.event("en_proceso", coordinator=coord)
    client.post(f"/api/events/{ev2.id}/staff-users", json={"username": "apoyo2", "role": "digitador", "fixed": True})
    assert client.post(f"/api/events/{ev.id}/staff-users/purge-temporary").status_code == 200
    db.expire_all()
    acc = db.query(StaffUser).filter_by(username="apoyo2").one()
    from app.auth import verify_password
    assert verify_password(MANUAL_PW, acc.password_hash) and not acc.must_change_password
    from app.main import app
    r = TestClient(app).post("/login", data={"username": "apoyo2", "password": MANUAL_PW}, follow_redirects=False)
    assert r.status_code in (302, 303) and "cambiar-contrasena" not in r.headers["location"]


def test_admin_changes_the_fixed_password_by_hand_and_it_is_never_echoed(client, factory, db):
    coord, ev, d = _make_manual(client, factory, db)
    new = "NuevaClave2027b"
    assert client.put(f"/api/staff/{d['id']}/password", json={"new_password": new, "confirm": "otra"}).status_code == 400
    assert client.put(f"/api/staff/{d['id']}/password", json={}).status_code == 400
    r = client.put(f"/api/staff/{d['id']}/password", json={"new_password": new, "confirm": new})
    assert r.status_code == 200 and new not in r.text and "new_password" not in r.json() and r.json()["credentials_mail"] == "disabled"
    db.expire_all()
    acc = db.query(StaffUser).filter_by(username="apoyo2").one()
    assert not acc.must_change_password
    from app.main import app
    c = TestClient(app)
    assert c.post("/login", data={"username": "apoyo2", "password": MANUAL_PW}, follow_redirects=False).status_code == 401
    r = c.post("/login", data={"username": "apoyo2", "password": new}, follow_redirects=False)
    assert r.status_code in (302, 303) and "cambiar-contrasena" not in r.headers["location"]
    assert all(new not in (a.detail or "") for a in db.query(AuditAction).all())
