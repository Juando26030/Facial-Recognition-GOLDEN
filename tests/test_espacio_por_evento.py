"""Opción B (0188, 15-dic-2026): cada evento tiene su propia base de personas; solo los eventos de un mismo super evento la comparten.
Rutas de eventos (mover a/desde un super evento con vista previa y confirmación, borrar), duplicar y exportar/importar. DATOS SINTÉTICOS."""
import pytest

from app import event_duplicate, person_space
from app import event_transfer as et
from app import models as m
from app.timeutil import utcnow
from tests.conftest import accept, login


def _super(db, tenant="acme", name="Congreso"):
    if not db.get(m.Tenant, tenant):          # el super evento apunta al cliente por llave foránea
        db.add(m.Tenant(id=tenant, client_code=f"C{tenant}", name=tenant.upper()))
        db.flush()
    s = m.SuperEvent(tenant_id=tenant, name=name)
    db.add(s)
    db.commit()
    return s.id


def _users(db, ev):
    return {u.id: u for u in person_space.users_q(db, ev)}


def _root(client, factory):
    factory.staff("super_admin", "root")
    login(client, "root")


def test_events_of_a_super_event_share_people_and_loose_events_do_not(db, factory):
    sid = _super(db)
    e1, e2 = factory.event("creado", super_event_id=sid), factory.event("creado", super_event_id=sid)
    suelto = factory.event("creado")
    factory.person(e1, "1001", "Ana")
    assert person_space.space_of(e1) == person_space.space_of(e2) == f"s{sid}"
    u = person_space.get(db, e2, "1001")
    assert u is not None and u.first_name == "Ana"                                   # la misma fila: lo que se edite desde e2 lo ve e1
    assert person_space.get(db, suelto, "1001") is None                              # otro evento suelto NO la ve
    factory.person(suelto, "1001", "Otra")
    assert person_space.get(db, e1, "1001").first_name == "Ana" and person_space.get(db, suelto, "1001").first_name == "Otra"


def test_move_into_a_super_event_needs_preview_and_confirmation_and_the_super_event_wins(client, db, factory):
    _root(client, factory)
    sid = _super(db)
    e1 = factory.event("creado", super_event_id=sid)
    factory.person(e1, "1001", "Ana")
    ev = factory.event("finalizado")
    u = factory.person(ev, "1001", "Otra")
    u.phone = "3001112233"
    factory.person(ev, "2002", "Nueva")
    db.commit()
    pv = client.get(f"/api/events/{ev.id}/people-move-preview?super_event_id={sid}")
    assert pv.status_code == 200, pv.text
    body = pv.json()
    assert body["kind"] == "merge" and body["people"] == 2 and body["merged"] == 1 and body["new_in_target"] == 1
    assert "1001" not in pv.text and "Ana" not in pv.text                            # solo conteos: nada de datos personales
    r = client.patch(f"/api/events/{ev.id}", json={"super_event_id": sid})
    assert r.status_code == 409 and r.json()["needs_people_move_confirm"] and r.json()["people_move"]["merged"] == 1
    db.expire_all()
    assert db.get(m.Event, ev.id).super_event_id is None                             # sin confirmar no cambia nada
    r = client.patch(f"/api/events/{ev.id}", json={"super_event_id": sid, "confirm_people_move": True})
    assert r.status_code == 200, r.text
    db.expire_all()
    ev = db.get(m.Event, ev.id)
    assert ev.super_event_id == sid
    people = _users(db, ev)
    assert people["1001"].first_name == "Ana" and people["1001"].phone == "3001112233"    # mandan los datos del super evento; lo vacío se llena con los del evento
    assert people["2002"].first_name == "Nueva"
    assert db.query(m.User).filter_by(space_key=f"e{ev.id}").count() == 0             # su base vieja ya no la usa nadie: se borró
    assert {a.space_key for a in db.query(m.EventAttendee).filter_by(event_id=ev.id)} == {f"s{sid}"}
    assert db.query(m.AuditAction).filter_by(action="people_move", entity_id=str(ev.id)).count() == 1


def test_leaving_a_super_event_copies_people_and_only_faces_accepted_in_that_event(client, db, factory):
    _root(client, factory)
    sid = _super(db)
    ev, otro = factory.event("creado", super_event_id=sid), factory.event("creado", super_event_id=sid)
    for uid in ("1001", "1002"):
        u = factory.person(ev, uid, "P" + uid)
        u.face_encoding, u.is_biometric_enabled = "[[0.1,0.2]]", True
    factory.person(otro, "3003", "Hermana")
    factory.person(otro, "1002")                                                      # 1002 también está en el otro evento del super evento
    db.commit()
    accept(db, ev, "1001")                                                            # 1001 aceptó en ESTE evento; 1002 no
    accept(db, otro, "1002")                                                          # (aceptar en otro evento del super evento no cuenta)
    body = client.get(f"/api/events/{ev.id}/people-move-preview").json()
    assert body["kind"] == "split" and body["people"] == 2 and body["with_face"] == 1 and body["faces_left_behind"] == 1
    r = client.patch(f"/api/events/{ev.id}", json={"super_event_id": None, "confirm_people_move": True})
    assert r.status_code == 200, r.text
    db.expire_all()
    ev = db.get(m.Event, ev.id)
    assert ev.super_event_id is None and person_space.space_of(ev) == f"e{ev.id}"
    own = db.query(m.User).filter_by(tenant_id=ev.tenant_id, space_key=f"e{ev.id}").all()
    faces = {u.id: bool(u.face_encoding) for u in own}
    assert faces == {"1001": True, "1002": False}
    assert person_space.get(db, otro, "3003") is not None and person_space.get(db, otro, "1002") is not None    # el super evento conserva lo suyo (1002 sigue en «otro»)
    assert person_space.get(db, otro, "1002").face_encoding                            # y allí su rostro no se toca


def test_moving_is_blocked_while_the_event_is_in_progress(client, db, factory):
    _root(client, factory)
    sid = _super(db)
    ev = factory.event("en_proceso")
    factory.person(ev, "1001", "Ana")
    r = client.get(f"/api/events/{ev.id}/people-move-preview?super_event_id={sid}")
    assert r.status_code == 400 and "en proceso" in r.json()["detail"]
    r = client.patch(f"/api/events/{ev.id}", json={"super_event_id": sid, "confirm_people_move": True})
    assert r.status_code == 400 and "en proceso" in r.json()["detail"]
    r = client.patch(f"/api/events/{ev.id}", json={"super_event_id": None, "notes": "sin cambio de super evento"})
    assert r.status_code == 200                                                       # null explícito sin cambio real: no es un movimiento
    db.expire_all()
    assert db.get(m.Event, ev.id).super_event_id is None and person_space.get(db, ev, "1001") is not None


def test_moving_is_blocked_while_any_event_of_either_base_is_on_a_local_server(client, db, factory):
    """16-dic-2026: ni la base de origen ni la de destino pueden tener un evento en un servidor local (seguiría escribiendo con su copia)."""
    _root(client, factory)
    sid = _super(db)
    other = factory.event("creado", super_event_id=sid)
    ev = factory.event("creado")
    factory.person(ev, "1001", "Ana")
    other.local_node_name = "Puerta A"                                                # un evento del super evento DESTINO está en un servidor local
    db.commit()
    r = client.get(f"/api/events/{ev.id}/people-move-preview?super_event_id={sid}")
    assert r.status_code == 423 and "servidor local" in r.json()["detail"]
    r = client.patch(f"/api/events/{ev.id}", json={"super_event_id": sid, "confirm_people_move": True})
    assert r.status_code == 423
    with pytest.raises(ValueError, match="servidor local"):
        person_space.move_event(db, db.get(m.Event, ev.id), None, sid)
    db.rollback()
    other.local_node_name = None
    db.commit()
    r = client.patch(f"/api/events/{ev.id}", json={"super_event_id": sid, "confirm_people_move": True})
    assert r.status_code == 200, r.text
    ev2 = factory.event("creado", super_event_id=sid)                                 # y al SACAR uno del super evento: el origen es todo el super evento
    db.get(m.Event, ev.id).local_node_name = "Puerta B"
    db.commit()
    r = client.patch(f"/api/events/{ev2.id}", json={"super_event_id": None, "confirm_people_move": True})
    assert r.status_code == 423


def test_moving_is_blocked_with_the_base_archived(client, db, factory):
    _root(client, factory)
    sid = _super(db)
    ev = factory.event("finalizado", data_archived_at=utcnow())
    r = client.patch(f"/api/events/{ev.id}", json={"super_event_id": sid, "confirm_people_move": True})
    assert r.status_code == 400 and "archivada" in r.json()["detail"]


def test_deleting_an_event_deletes_its_people_space_but_not_a_shared_one(client, db, factory):
    _root(client, factory)
    ev = factory.event("finalizado")
    factory.person(ev, "1001", "Ana", registered=True)
    sid = _super(db)
    s1, s2 = factory.event("finalizado", super_event_id=sid), factory.event("finalizado", super_event_id=sid)
    factory.person(s1, "2002", "Compartida")
    for e in (ev, s1):
        e.archived_at = utcnow()
    db.commit()
    assert client.delete(f"/api/events/{ev.id}").status_code == 200
    assert db.query(m.User).filter_by(space_key=f"e{ev.id}").count() == 0
    log = db.query(m.AccessLog).filter_by(tenant_id="acme").one()
    assert log.event_id is None and log.user_id is None and log.space_key is None   # el acceso queda como historia, anónimo
    assert client.delete(f"/api/events/{s1.id}").status_code == 200
    db.expire_all()
    assert person_space.get(db, db.get(m.Event, s2.id), "2002") is not None          # el super evento aún tiene otro evento: su base sigue


def test_duplicate_copies_people_without_biometrics_into_its_own_space(db, factory):
    ev = factory.event("finalizado")
    u = factory.person(ev, "1001", "Ana")
    u.face_encoding, u.is_biometric_enabled = "[[0.1,0.2]]", True
    db.commit()
    accept(db, ev, "1001")
    new = event_duplicate.duplicate(db, ev, factory.staff("admin", "adm_dup"))
    db.commit()
    copy = person_space.get(db, new, "1001")
    assert person_space.space_of(new) == f"e{new.id}" and copy is not None and copy.first_name == "Ana"
    assert copy.face_encoding is None and copy.biometric_consent_at is None
    assert person_space.get(db, ev, "1001").face_encoding                             # el original conserva lo suyo


def test_duplicate_inside_a_super_event_reuses_the_shared_base(db, factory):
    sid = _super(db)
    ev = factory.event("finalizado", super_event_id=sid)
    factory.person(ev, "1001", "Ana")
    before = db.query(m.User).count()
    new = event_duplicate.duplicate(db, ev, factory.staff("admin", "adm_dup2"))
    db.commit()
    assert new.super_event_id == sid and db.query(m.User).count() == before          # la copia comparte la base del super evento
    assert db.query(m.EventAttendee).filter_by(event_id=new.id, user_id="1001").one().space_key == f"s{sid}"


def test_export_only_carries_the_people_of_the_event_space(db, factory):
    import io
    import json
    import zipfile
    a, b = factory.event("finalizado"), factory.event("finalizado")
    factory.person(a, "1001", "DeA")
    factory.person(b, "1001", "DeB")
    data, manifest = et.export_event(db, a, record=False)
    rows = [json.loads(line) for line in zipfile.ZipFile(io.BytesIO(data)).read("data/users.jsonl").splitlines()]
    assert [r["first_name"] for r in rows] == ["DeA"] and "space_key" not in rows[0]          # sin la columna del espacio (paquetes compatibles)
    rep = et.import_package(db, data, new_event_code="IMP-1", new_name="Importado", dry_run=False)
    assert rep["ok"] and rep["persons"]["new"] == 1
    new = db.query(m.Event).filter_by(event_code="IMP-1").one()
    assert person_space.get(db, new, "1001").first_name == "DeA"
    assert {x.space_key for x in db.query(m.EventAttendee).filter_by(event_id=new.id)} == {f"e{new.id}"}
