"""Cambios del 15-dic-2026 (grupo A): «Caracteres» por campo, «Caracteres especiales» de la carga, categoría única/múltiple y obligatoria sin «Sin categoría», y «Tipo de Asistente» fuera de los eventos nuevos.
La parte de lectura de archivos corre sin base (`python3 -m pytest --noconftest tests/test_cambios_15_dic_a.py -k source`); el resto usa la base de pruebas (CI)."""
import json
from pathlib import Path

from app import chars_filter
try:          # sin las dependencias de la app (sqlalchemy…) solo corren las pruebas «source»; en CI corre todo
    from app.models import Event, EventAttendee, EventFieldConfig, User
    from app.routers import parametros
    from tests.test_roster_columns import _coord, _csv, _upload
except ModuleNotFoundError:  # pragma: no cover
    parametros = None

ROOT = Path(__file__).resolve().parent.parent


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# ------------------------------------------------------------------ archivos (sin base de datos)
def test_source_js_whitelist_mirrors_python():
    js = _read("static/js/chars-filter.js")
    assert '"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyzÑñ" + "0123456789" + " " + ".,-_\'"' in js
    assert "email: '@+', phone: '+()'" in js
    assert chars_filter.allowed_chars("") == "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyzÑñ0123456789 .,-_'"
    assert chars_filter.EXTRA_BY_KEY == {"email": "@+", "phone": "+()"}


def test_source_campos_table_has_the_chars_column_and_sends_it():
    html = _read("templates/kiosk_parametros.html")
    assert 'class="gw-select cfg-chars"' in html and "chars_mode:" in html and "Bloquear tildes y símbolos raros" in html and "Permitir todo" in html
    assert 'id="multiCategory"' in html and "multi_category:" in html and "Una persona puede tener más de una categoría" in html
    assert "ay_chars" in html


def test_source_registro_loads_the_filter_and_no_sin_categoria_radio():
    assert "js/chars-filter.js" in _read("templates/kiosk_registro.html")
    fr = _read("static/js/field-render.js")
    assert "radio('', 'Sin categoría'" not in fr and "data-cat-clear" in fr and "config.multi" in fr


def test_source_roster_step_two_has_the_special_characters_control():
    html = _read("templates/kiosk_roster.html")
    assert 'id="charsMode"' in html and "Quitar tildes y símbolos raros" in html and "Dejar como vienen" in html
    assert html.count('append("chars_mode"') == 3          # lotes, vista previa y «solo agregar»


def test_source_migration_0186_chains_after_0185_and_id_fits():
    text = _read("alembic/versions/0186_chars_multicat.py")
    assert 'revision = "0186_chars_multicat"' in text and 'down_revision = "0185_crm_task_priority"' in text and len("0186_chars_multicat") <= 32
    assert "chars_mode" in text and "multi_category" in text


# ------------------------------------------------------------------ «Caracteres» por campo
def test_chars_mode_is_saved_listed_and_validated(client, factory, db):
    ev = _coord(client, factory)
    cfgs = lambda: {c["key"]: c for c in client.get(f"/api/events/{ev.id}/field-configs").json()}  # noqa: E731
    assert cfgs()["first_name"]["chars_mode"] == "" and cfgs()["first_name"]["chars_capable"] is True
    r = client.put(f"/api/events/{ev.id}/field-configs/first_name", json={"chars_mode": "strict"})
    assert r.status_code == 200 and r.json()["chars_mode"] == "strict"
    assert cfgs()["first_name"]["chars_mode"] == "strict"
    assert client.put(f"/api/events/{ev.id}/field-configs/first_name", json={"chars_mode": ""}).json()["chars_mode"] == ""
    assert client.put(f"/api/events/{ev.id}/field-configs/first_name", json={"chars_mode": "raro"}).status_code == 400
    assert client.put(f"/api/events/{ev.id}/field-configs/role", json={"field_type": "select", "options": ["a"], "chars_mode": "strict"}).status_code == 400          # una lista no es texto escrito


def test_manual_register_rejects_blocked_characters_with_the_reason(client, factory, db):
    ev = _coord(client, factory, "en_proceso")
    client.put(f"/api/events/{ev.id}/field-configs/first_name", json={"chars_mode": "strict"})
    r = client.post("/api/register", data={"event_id": ev.id, "id": "2001", "first_name": "José $", "last_name": "Pérez"})
    assert r.status_code == 400 and "«é»" in r.json()["detail"] and "«$»" in r.json()["detail"] and "Nombres" in r.json()["detail"]
    assert db.query(User).filter_by(id="2001").first() is None
    ok = client.post("/api/register", data={"event_id": ev.id, "id": "2002", "first_name": "Nuño-Ñu", "last_name": "Pérez"})          # ñ sí; el apellido no tiene el ajuste
    assert ok.status_code == 200, ok.text


def test_allow_all_is_the_default_and_changes_nothing(client, factory, db):
    ev = _coord(client, factory, "en_proceso")
    ok = client.post("/api/register", data={"event_id": ev.id, "id": "2003", "first_name": "José $", "last_name": "Pérez"})
    assert ok.status_code == 200, ok.text


def test_edit_only_checks_what_was_typed_now(client, factory, db):
    ev = _coord(client, factory, "en_proceso")
    factory.person(ev, "3001", "José", "Pérez")          # ya guardado con tilde, antes de activar la regla
    client.put(f"/api/events/{ev.id}/field-configs/first_name", json={"chars_mode": "strict"})
    assert client.patch(f"/api/users/3001?event_id={ev.id}", json={"role": "Jefe"}).status_code == 200          # no se frena por lo que ya estaba
    bad = client.patch(f"/api/users/3001?event_id={ev.id}", json={"first_name": "Ángel"})
    assert bad.status_code == 400 and "«Á»" in bad.json()["detail"]


def test_bulk_load_cleans_instead_of_rejecting(client, factory, db):
    ev = _coord(client, factory)
    base = _csv("id,nombres,apellidos,cargo", "1001,José Ñandú,Pérez $#,Dirección & Ventas")
    r = _upload(client, ev, base, data={"chars_mode": "strict"})
    assert r.status_code == 200, r.text
    db.expire_all()
    u = db.query(User).filter_by(id="1001", tenant_id=ev.tenant_id).one()
    assert (u.first_name, u.last_name, u.role) == ("Jose Ñandu", "Perez", "Direccion Ventas")
    assert _upload(client, ev, base, data={"chars_mode": "raro"}).status_code == 400


def test_bulk_load_default_keeps_characters(client, factory, db):
    ev = _coord(client, factory)
    assert _upload(client, ev, _csv("id,nombres,apellidos", "1002,José,Pérez")).status_code == 200
    db.expire_all()
    assert db.query(User).filter_by(id="1002", tenant_id=ev.tenant_id).one().first_name == "José"


def test_preview_reflects_the_special_characters_control(client, factory, db):
    ev = _coord(client, factory)
    r = client.post("/api/bulk_roster/preview", data={"event_id": str(ev.id), "mode": "normal", "chars_mode": "strict"}, files={"roster_file": ("n.csv", _csv("id,nombres,apellidos", "7001,José,Pérez"), "text/csv")})
    assert r.status_code == 200, r.text
    assert "Jose" in json.dumps(r.json(), ensure_ascii=False) and "José" not in json.dumps(r.json(), ensure_ascii=False)


def test_field_chars_setting_cleans_the_bulk_load_too(client, factory, db):
    ev = _coord(client, factory)
    client.put(f"/api/events/{ev.id}/field-configs/last_name", json={"chars_mode": "strict"})
    assert _upload(client, ev, _csv("id,nombres,apellidos", "1003,José,Muñoz Pérez")).status_code == 200
    db.expire_all()
    u = db.query(User).filter_by(id="1003", tenant_id=ev.tenant_id).one()
    assert (u.first_name, u.last_name) == ("José", "Muñoz Perez")          # solo el campo con el ajuste se limpia; la ñ se conserva


# ------------------------------------------------------------------ categorías
def _cats(client, ev, cats, **extra):
    return client.put(f"/api/events/{ev.id}/categories", json={"categories": cats, **extra})


def test_sin_categoria_is_never_saved_as_a_category(client, factory, db):
    ev = _coord(client, factory, "en_proceso")
    r = _cats(client, ev, ["Sin categoría", "VIP", "sin categoria", "Staff"])
    assert r.status_code == 200 and r.json()["categories"] == ["VIP", "Staff"] and r.json()["multi_category"] is False
    assert _upload(client, ev, _csv("id,nombres,categoria", "1001,Ana,Sin categoría", "1002,Beto,VIP")).status_code == 200          # vacío = sin categoría, nunca la frase
    db.expire_all()
    att = {a.user_id: a.get_categories() for a in db.query(EventAttendee).filter_by(event_id=ev.id)}
    assert att["1001"] == [] and att["1002"] == ["VIP"]
    assert db.get(Event, ev.id).get_categories() == ["VIP", "Staff"]


def test_one_category_by_default_and_several_with_the_checkbox(client, factory, db):
    ev = _coord(client, factory, "en_proceso")
    _cats(client, ev, ["VIP", "Staff"])
    r = client.post("/api/register", data={"event_id": ev.id, "id": "4001", "first_name": "Ana", "last_name": "Uno", "categories": json.dumps(["VIP", "Staff"])})
    assert r.status_code == 200, r.text
    assert db.query(EventAttendee).filter_by(event_id=ev.id, user_id="4001").one().get_categories() == ["VIP"]
    assert _cats(client, ev, ["VIP", "Staff"], multi_category=True).json()["multi_category"] is True
    assert client.get(f"/api/events/{ev.id}/categories").json()["multi_category"] is True
    client.post("/api/register", data={"event_id": ev.id, "id": "4002", "first_name": "Beto", "last_name": "Dos", "categories": json.dumps(["VIP", "Staff"])})
    db.expire_all()
    assert db.query(EventAttendee).filter_by(event_id=ev.id, user_id="4002").one().get_categories() == ["VIP", "Staff"]
    assert _cats(client, ev, ["VIP"], multi_category="si").status_code == 400
    cat_cfg = {c["key"]: c for c in client.get(f"/api/events/{ev.id}/field-configs").json()}["categories"]
    assert cat_cfg["multi"] is True


def test_required_category_blocks_register_and_edit_until_a_real_one_is_chosen(client, factory, db):
    ev = _coord(client, factory, "en_proceso")
    _cats(client, ev, ["VIP", "Staff"])
    r = client.put(f"/api/events/{ev.id}/field-configs/categories", json={"required": True})
    assert r.status_code == 200 and r.json()["required"] is True
    assert {c["key"]: c for c in client.get(f"/api/events/{ev.id}/field-configs").json()}["categories"]["required"] is True
    no = client.post("/api/register", data={"event_id": ev.id, "id": "5001", "first_name": "Ana", "last_name": "Uno"})
    assert no.status_code == 400 and "categoría" in no.json()["detail"].lower()
    fake = client.post("/api/register", data={"event_id": ev.id, "id": "5001", "first_name": "Ana", "last_name": "Uno", "categories": json.dumps(["Sin categoría"])})
    assert fake.status_code == 400
    ok = client.post("/api/register", data={"event_id": ev.id, "id": "5001", "first_name": "Ana", "last_name": "Uno", "categories": json.dumps(["VIP"])})
    assert ok.status_code == 200, ok.text
    factory.person(ev, "5002", "Beto", "Dos")          # cargada sin categoría
    e1 = client.patch(f"/api/users/5002?event_id={ev.id}", json={"role": "x"})
    assert e1.status_code == 400 and "categoría" in e1.json()["detail"].lower()
    assert client.patch(f"/api/users/5002?event_id={ev.id}", json={"role": "x", "categories": ["Staff"]}).status_code == 200


def test_category_not_required_and_no_categories_never_blocks(client, factory, db):
    ev = _coord(client, factory, "en_proceso")
    client.put(f"/api/events/{ev.id}/field-configs/categories", json={"required": True})          # sin categorías definidas no hay nada que elegir
    assert client.post("/api/register", data={"event_id": ev.id, "id": "6001", "first_name": "Ana", "last_name": "Uno"}).status_code == 200
    _cats(client, ev, ["VIP"])
    client.put(f"/api/events/{ev.id}/field-configs/categories", json={"required": False})
    assert client.post("/api/register", data={"event_id": ev.id, "id": "6002", "first_name": "Beto", "last_name": "Dos"}).status_code == 200


def test_source_cat_restrict_treats_a_saved_sin_categoria_as_no_category():
    from app import cat_restrict
    assert "no tiene categoría asignada" in cat_restrict.problem(["VIP"], ["Sin categoría"], "Zona A")
    assert cat_restrict.clean(["Sin categoría", "VIP"]) == ["VIP"]


# ------------------------------------------------------------------ «Tipo de Asistente»
def test_new_events_do_not_get_tipo_de_asistente_but_existing_ones_keep_it(client, factory, db):
    old = factory.event("creado")
    new = factory.event("creado")
    parametros.init_new_event_fields(db, new)
    db.commit()
    keys = lambda e: [c["key"] for c in parametros.field_configs_for_event(db, db.get(Event, e.id))]  # noqa: E731
    assert "opt_1" in keys(old) and "opt_1" not in keys(new)
    assert db.query(EventFieldConfig).filter_by(event_id=new.id, field_key="opt_1").one().field_type == "deleted"
    parametros.init_new_event_fields(db, new)          # idempotente
    db.commit()
    assert db.query(EventFieldConfig).filter_by(event_id=new.id, field_key="opt_1").count() == 1


def test_source_event_creation_endpoint_drops_tipo_de_asistente():
    assert "init_new_event_fields" in _read("app/routers/events.py")
    assert 'NEW_EVENT_DROPPED_FIXED = ("opt_1",)' in _read("app/routers/parametros.py")
