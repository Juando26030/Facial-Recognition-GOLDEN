"""Opción B (0188, 15-dic-2026): cada evento suelto tiene su propia base de personas; solo los eventos de un super evento la comparten (app/person_space.py).
Registro, cambio de cédula y borrado de personas trabajan SOLO dentro del espacio del evento."""
import pytest

from app import event_person, person_space
from app.models import AccessLog, EventAttendee, SuperEvent, User
from tests.conftest import login


def _row(db, ev, uid):
    db.expire_all()
    return db.query(User).filter_by(tenant_id=ev.tenant_id, space_key=person_space.space_of(ev), id=uid).first()


def _super(factory, db, name="Congreso"):
    factory.tenant("acme")
    sup = SuperEvent(tenant_id="acme", name=name)
    db.add(sup)
    db.commit()
    return sup


@pytest.fixture()
def coord(factory):
    return factory.staff("coordinador", "coord_esp")


def _manual(client, ev, uid, first, last="X"):
    return client.post("/api/register", data={"event_id": ev.id, "id": uid, "first_name": first, "last_name": last})


# ------------------------------------------------------------------------------------------------ puro
def test_plan_cedula_change_solo_mira_el_espacio():
    assert event_person.plan_cedula_change(exists_in_space=True) == {"action": "reject"}
    assert event_person.plan_cedula_change(exists_in_space=False) == {"action": "rename"}


# ------------------------------------------------------------------------------------------------ con base
def test_misma_cedula_en_dos_eventos_sueltos_con_datos_independientes(client, factory, db, coord):
    a, b = factory.event("en_proceso"), factory.event("en_proceso")
    factory.authorize(a, coord)
    factory.authorize(b, coord)
    login(client, "coord_esp")
    assert _manual(client, a, "5551", "Ana").status_code == 200
    r = _manual(client, b, "5551", "Beatriz")
    assert r.status_code == 200 and "Nuevo" in r.json().get("message", ""), r.text          # en B es una persona NUEVA (otro espacio), no «ya existía»
    assert _row(db, a, "5551").first_name == "Ana" and _row(db, b, "5551").first_name == "Beatriz"
    assert client.patch(f"/api/users/5551?event_id={b.id}", json={"entity": "Solo B"}).status_code == 200          # editar en B no cambia a la de A
    assert (_row(db, a, "5551").entity or "") == "" and _row(db, b, "5551").entity == "Solo B"


def test_super_evento_comparte_la_persona(client, factory, db, coord):
    sup = _super(factory, db)
    a, b = factory.event("en_proceso", super_event_id=sup.id), factory.event("en_proceso", super_event_id=sup.id)
    factory.authorize(a, coord)
    factory.authorize(b, coord)
    login(client, "coord_esp")
    assert _manual(client, a, "7771", "Carla").status_code == 200
    r = _manual(client, b, "7771", "Otra")
    assert r.status_code == 200 and "ya existía" in r.json()["message"], r.text
    assert db.query(User).filter_by(tenant_id="acme", id="7771").count() == 1 and _row(db, b, "7771").first_name == "Carla"


def test_cambio_de_cedula_solo_en_el_espacio(client, factory, db, coord):
    a, b = factory.event("en_proceso"), factory.event("en_proceso")
    factory.authorize(a, coord)
    factory.person(a, "1001", "Ana", registered=True)
    factory.person(b, "1001", "Ana B", registered=True)
    factory.person(b, "2002", "Beto")          # la cédula nueva existe en OTRO evento suelto: no bloquea
    login(client, "coord_esp")
    r = client.put(f"/api/users/1001/cedula?event_id={a.id}", json={"new_id": "2002"})
    assert r.status_code == 200, r.text
    assert _row(db, a, "1001") is None and _row(db, a, "2002").first_name == "Ana"
    assert db.query(EventAttendee).filter_by(event_id=a.id, user_id="2002").count() == 1
    assert db.query(AccessLog).filter_by(event_id=a.id, user_id="2002").count() == 1          # ON UPDATE CASCADE
    assert _row(db, b, "1001").first_name == "Ana B" and _row(db, b, "2002").first_name == "Beto"          # el otro evento queda intacto
    assert db.query(EventAttendee).filter_by(event_id=b.id, user_id="1001").count() == 1


def test_cambio_de_cedula_rechaza_si_ya_existe_en_el_espacio(client, factory, db, coord):
    a = factory.event("en_proceso")
    factory.authorize(a, coord)
    factory.person(a, "1001")
    factory.person(a, "2002", "Beto")
    login(client, "coord_esp")
    r = client.put(f"/api/users/1001/cedula?event_id={a.id}", json={"new_id": "2002"})
    assert r.status_code == 409 and "este evento" in r.json()["detail"]


def test_borrar_persona_de_evento_suelto_borra_el_user(client, factory, db, coord):
    a, b = factory.event("en_proceso"), factory.event("en_proceso")
    factory.authorize(a, coord)
    factory.person(a, "3003", "Uno")
    factory.person(b, "3003", "Otro")
    login(client, "coord_esp")
    r = client.delete(f"/api/users/3003?event_id={a.id}")
    assert r.status_code == 200 and r.json()["fully_deleted"] is True, r.text
    assert _row(db, a, "3003") is None
    assert _row(db, b, "3003").first_name == "Otro"          # la del otro evento suelto no se toca


def test_borrar_persona_en_super_evento_la_conserva_si_sigue_en_otro_evento(client, factory, db, coord):
    sup = _super(factory, db, "Feria")
    a, b = factory.event("en_proceso", super_event_id=sup.id), factory.event("en_proceso", super_event_id=sup.id)
    factory.authorize(a, coord)
    factory.person(a, "4004")
    factory.person(b, "4004")
    login(client, "coord_esp")
    r = client.delete(f"/api/users/4004?event_id={a.id}")
    assert r.status_code == 200 and r.json()["fully_deleted"] is False and "super evento" in r.json()["message"]
    assert _row(db, b, "4004") is not None


def test_traer_personas_de_otro_evento_las_copia_sin_biometria(factory, db):
    from app.routers.api import _carry_source_event
    a, b = factory.event("en_proceso"), factory.event("en_proceso")
    src = factory.person(a, "6006", "Dora")
    src.face_encoding = "[[0.1]]"
    db.commit()
    admin = factory.staff("super_admin", "sa_esp")
    ids, _ = _carry_source_event(db, b, a.id, admin)
    db.commit()
    assert ids == {"6006"}
    copy = _row(db, b, "6006")
    assert copy is not None and copy.first_name == "Dora" and copy.face_encoding is None
    assert db.query(EventAttendee).filter_by(event_id=b.id, user_id="6006").count() == 1


def test_indice_de_nombres_por_espacio(factory, db):
    from app import name_index
    name_index.clear()
    a, b = factory.event("en_proceso"), factory.event("en_proceso")
    factory.person(a, "8008", "Zoila", "Quintero")
    got_a, _ = name_index.find(db, "acme", person_space.space_of(a), "Zoila Quintero")
    got_b, _ = name_index.find(db, "acme", person_space.space_of(b), "Zoila Quintero")
    assert [g["id"] for g in got_a] == ["8008"] and got_b == []


def test_persona_de_prueba_por_espacio(factory, db):
    from app import testperson
    a, b = factory.event("creado"), factory.event("creado")
    testperson.ensure_for_event(db, a)
    testperson.ensure_for_event(db, b)
    db.commit()
    assert db.query(User).filter_by(tenant_id="acme", id="PRUEBA").count() == 2
