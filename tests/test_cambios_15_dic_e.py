"""15-dic-2026 (revisión): correcciones tras la revisión de los cambios A/B/C/D.

Las pruebas «puras» (sin base) corren con `python3 -m pytest --noconftest tests/test_cambios_15_dic_e.py -k pure`; las que usan `client`/`factory` corren en CI."""
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


# ------------------------------------------------------------------------------------------------ sin base
@pytest.mark.skipif(not shutil.which("node"), reason="node no está instalado")
def test_pure_chars_filter_js_split_mirrors_the_server():
    out = subprocess.run(["node", "tests/js/chars_filter_check.js"], cwd=ROOT, capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr


def test_pure_qr_file_sanitize_rebuilds_name_and_url():
    from app import qr_file_core
    token = "a" * 32
    els = [{"type": "qr", "qr_mode": "file", "qr_file": {"token": token, "name": "../x y?.pdf", "size": 10, "url": f"https://h.example/archivo/{token}/x-y.pdf"}}]
    out = qr_file_core.sanitize_qr_elements(els)[0]["qr_file"]
    assert out["name"] == "x-y.pdf" and out["url"] == f"https://h.example/archivo/{token}/x-y.pdf" and out["ext"] == ".pdf"
    forged = [{"type": "qr", "qr_mode": "file", "qr_file": {"token": token, "name": "a.pdf", "url": "https://evil.example/otra/ruta"}}]
    assert "url" not in qr_file_core.sanitize_qr_elements(forged)[0]["qr_file"]          # una URL que no es de /archivo/ se descarta


def test_pure_review_fixes_are_wired():
    api = _read("app", "routers", "api.py")
    assert "_PERSON_ROW_MODELS" not in api and "_repoint_person_rows" not in api          # código muerto fuera
    upd = api[api.index("def update_user("):api.index('@router.put("/users/{user_id}/cedula")')]
    assert upd.index("_linked_before = person_code.linked_value(event, user)") < upd.index("for key, value in _clean_user_fields(data)")
    assert "_upsert_attendee(db, event.id, user.id, event.tenant_id)\n            db.flush()\n            _linked_code" not in upd          # no se inscribe a nadie solo para sincronizar el código
    assert "categories is not None or not _already_checked_in" in upd and "stored_values" in upd
    ced = api[api.index("def update_user_cedula("):api.index("def update_user_cedula(") + 5000]
    assert "_person_of_event(db, event, old_id)" in ced and "event_person.rename_in_space(" in ced          # 0188: la persona del evento, renombrada solo en su espacio
    assert "_row_code_is_linked" in api and "el campo enlazado como código no sirve" in api
    rep = _read("app", "routers", "reprint.py")
    assert "reprint.can_decide(event, staff)" in rep.split("def set_mode(")[1].split("@router")[0]
    qr = _read("app", "routers", "badges.py").split("def upload_qr_file(")[1].split("@router")[0]
    assert "event_lease.assert_writable_by(event, staff)" in qr and "event_archive.require_data_open(event, staff)" in qr
    assert "web_acceptances" in _read("app", "event_person.py").split("NEVER_REWRITE")[1].split("\n")[0]
    inv = _read("app", "inv_assign.py")
    assert "event_person.blocks_unregistered(user.id" in inv.split("def deliver(")[1][:900]
    assert "deleted_field_keys" in inv and "deleted_field_keys" in _read("app", "person_code.py")


def test_pure_visual_review_fixes_are_in_the_css_and_js():
    pcss = _read("static", "css", "parametros.css")
    assert "@media (min-width: 641px) {\n  .gw-fieldscroll .gw-table--fields thead th { position: sticky" in pcss
    assert "font-size: 0" not in pcss.split(".gw-tab__flag:not([hidden])")[1].split("}")[0] and "overscroll-behavior" not in pcss
    ds = _read("static", "css", "design-system.css")
    assert ".gw-evstatus__val { position: static" in ds and "body.editor-page .gw-evstatus" in _read("static", "css", "gw-disenador.css")
    bar = _read("static", "js", "event-status-bar.js")
    assert "GWConfirm.reopenEvent" in bar and "gw-modal-backdrop--top:not([data-gw-evstatus-dialog])" in bar and "aria-labelledby" in bar
    part = _read("templates", "_event_status_bar.html")
    assert "gw-confirm-typed.js" in part and "revert-event.js" in part
    chars = _read("static", "js", "chars-filter.js")
    assert "aria-describedby" in chars and "setTimeout" not in chars
    assert "style=" not in _read("static", "js", "field-render.js").split("field_type === 'categories'")[1].split("digital_contact")[0]
    lay = _read("static", "js", "params-layout.js")
    assert 'aria-hidden' in lay and "Ocultar los nombres" not in lay


def test_pure_template_does_not_offer_tipo_de_asistente():
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.load_workbook(os.path.join(ROOT, "static", "templates", "plantilla_carga_base_asistentes.xlsx"))
    assert "tipo de asistente" not in [c.value for c in wb["Base de Asistentes"][1]]
    assert "tipo de asistente" not in [r[0] for r in wb["Instrucciones"].iter_rows(values_only=True)]


# ------------------------------------------------------------------------------------------------ con base (CI)
def _registered(db, ev, uid):
    from app.models import AccessLog
    db.add(AccessLog(tenant_id=ev.tenant_id, user_id=uid, event_id=ev.id, record_type="Existente", registration_method="tradicional"))
    db.commit()


def test_unregistered_person_gets_409_in_zones_and_inventory_but_the_test_person_passes(client, factory):
    from tests.test_subcategorias import _area, _item, _setup
    ev = _setup(client, factory, people=("1001",), registered=False)
    factory.person(ev, "PRUEBA", first_name="Prueba")
    area, item = _area(client, ev, "Salón"), _item(client, ev, "Agua")
    mv = client.post(f"/api/events/{ev.id}/areas/{area['id']}/movement", json={"cedula": "1001", "direction": "in"})
    dl = client.post(f"/api/events/{ev.id}/inventory/deliver", json={"cedula": "1001", "items": [{"item_id": item["id"], "qty": 1}]})
    assert mv.status_code == 409 and dl.status_code == 409
    assert client.post(f"/api/events/{ev.id}/areas/{area['id']}/movement", json={"cedula": "PRUEBA", "direction": "in"}).status_code == 200
    assert client.post(f"/api/events/{ev.id}/inventory/deliver", json={"cedula": "PRUEBA", "items": [{"item_id": item["id"], "qty": 1}]}).status_code == 200


def test_coordinator_saves_the_badge_template_and_uploads_a_qr_file(client, factory):
    from tests.conftest import login
    coord = factory.staff("coordinador", "coord_tpl")
    ev = factory.event("creado", coordinator=coord)
    login(client, "coord_tpl")
    tpl = client.get(f"/api/events/{ev.id}/badge-template").json()
    assert client.put(f"/api/events/{ev.id}/badge-template", json={k: tpl[k] for k in ("name", "width_mm", "height_mm", "orientation", "background_type", "background_value", "elements")}).status_code == 200
    up = client.post(f"/api/events/{ev.id}/badge-template/upload-qr-file", files={"file": ("Programa final.pdf", b"%PDF-1.7 hola", "application/pdf")})
    assert up.status_code == 200 and up.json()["qr_file"]["name"] == "Programa-final.pdf"


def _category_required_event(factory, db, coord):
    from app.models import EventFieldConfig
    ev = factory.event("en_proceso", coordinator=coord)
    ev.set_categories(["VIP"])
    db.add(EventFieldConfig(event_id=ev.id, field_key="categories", field_type="categories", required=True))
    db.commit()
    return ev


def test_required_category_only_blocks_an_edit_that_touches_it_or_an_unregistered_person(client, factory, db):
    from tests.conftest import login
    coord = factory.staff("coordinador", "coord_cat")
    ev = _category_required_event(factory, db, coord)
    factory.person(ev, "1001")
    factory.person(ev, "1002")
    _registered(db, ev, "1002")
    login(client, "coord_cat")
    assert client.patch(f"/api/users/1002?event_id={ev.id}", json={"phone": "3001112233"}).status_code == 200          # registrado sin categoría: se le puede editar el teléfono
    assert client.patch(f"/api/users/1002?event_id={ev.id}", json={"categories": []}).status_code == 400          # pero si la edición toca la categoría, hay que elegir una
    assert client.patch(f"/api/users/1001?event_id={ev.id}", json={"phone": "3001112233"}).status_code == 400          # aún no registrada: la categoría sigue siendo obligatoria
    assert client.patch(f"/api/users/1001?event_id={ev.id}", json={"phone": "3001112233", "categories": ["VIP"]}).status_code == 200


def test_strict_chars_do_not_block_editing_someone_who_already_has_accents(client, factory, db):
    from app.models import EventFieldConfig
    from tests.conftest import login
    coord = factory.staff("coordinador", "coord_chr")
    ev = factory.event("en_proceso", coordinator=coord)
    db.add(EventFieldConfig(event_id=ev.id, field_key="first_name", field_type="text_short", chars_mode="strict"))
    db.commit()
    u = factory.person(ev, "1001", first_name="JOSÉ")
    login(client, "coord_chr")
    # el formulario manda el payload completo: lo que ya estaba guardado (aunque en otra capitalización) no se rechaza
    assert client.patch(f"/api/users/1001?event_id={ev.id}", json={"first_name": "José", "phone": "3001112233"}).status_code == 200
    bad = client.patch(f"/api/users/1001?event_id={ev.id}", json={"first_name": "José $"})
    assert bad.status_code == 400 and "$" in bad.json()["detail"]
    assert u.id == "1001"


def test_repeated_linked_code_registers_the_person_without_code_and_warns(client, factory, db):
    from app.models import EventAttendee
    from tests.conftest import login
    coord = factory.staff("coordinador", "coord_lnk")
    ev = factory.event("en_proceso", coordinator=coord, code_enabled=True, code_source_field="opt_1")
    login(client, "coord_lnk")
    a = client.post("/api/register", data={"event_id": ev.id, "id": "5001", "first_name": "Ana", "opt_1": "ABC-1"})
    assert a.status_code == 200 and "warning" not in a.json()
    b = client.post("/api/register", data={"event_id": ev.id, "id": "5002", "first_name": "Beto", "opt_1": "abc-1"})          # repetido (sin distinguir mayúsculas)
    assert b.status_code == 200 and "enlazado" in b.json().get("warning", "")
    assert db.query(EventAttendee).filter_by(event_id=ev.id, user_id="5002").first().code is None
    assert db.query(EventAttendee).filter_by(event_id=ev.id, user_id="5001").first().code == "ABC-1"


def test_reprint_mode_is_changed_only_by_the_assigned_coordinator_or_admin(client, factory):
    from tests.conftest import login
    mine = factory.staff("coordinador", "coord_mine")
    other = factory.staff("coordinador", "coord_other")
    ev = factory.event("en_proceso", coordinator=mine)
    login(client, "coord_other")
    assert client.put(f"/api/events/{ev.id}/reprint-mode", json={"disabled": True}).status_code == 403
    client.post("/logout")
    client.cookies.clear()
    login(client, "coord_mine")
    assert client.put(f"/api/events/{ev.id}/reprint-mode", json={"disabled": True}).status_code == 200
    assert other.id != mine.id
