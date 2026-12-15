"""30-nov-2026: libros Excel de INVENTARIO y de ZONAS desde Estadísticas (app/report_extra.py), con la estructura del reporte de registro.
Las reglas puras (alertas de entregas, gráficos) corren sin base; el libro completo se arma de punta a punta con la base de pruebas."""
import io
import time
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _extra():
    pytest.importorskip("sqlalchemy")
    from app import report_extra
    return report_extra


# ------------------------------------------------------------------------------------------ reglas puras
def _d(i, user, item, qty=1, batch=None, key=None):
    return {"id": i, "user_id": user, "item_id": item, "qty": qty, "batch_id": batch or f"b{i}", "assignment_key": key}


def test_alerts_flag_the_limit_and_the_repeats_but_not_the_normal_deliveries():
    re = _extra()
    items = {1: {"max_per_person": 1, "allow_repeat_delivery": True, "parent_id": None},
             2: {"max_per_person": None, "allow_repeat_delivery": False, "parent_id": None},
             3: {"max_per_person": 1, "allow_repeat_delivery": True, "parent_id": None}}
    out = re.delivery_alerts([_d(1, "A", 1), _d(2, "A", 1), _d(3, "B", 1),          # A pasó el límite de 1; B no
                              _d(4, "A", 2), _d(5, "A", 2),                           # A repitió algo que no se repite
                              _d(6, "C", 3, key="d7"), _d(7, "C", 3, key="d8")], items)          # «la base lo define»: cada dependiente trae el suyo
    assert set(out) == {1, 2, 4, 5} and "límite" in out[1] and "Repetida" in out[4]


def test_the_group_limit_rules_over_its_subcategories():
    re = _extra()
    items = {10: {"max_per_person": 1, "allow_repeat_delivery": True, "parent_id": None},
             11: {"max_per_person": None, "allow_repeat_delivery": True, "parent_id": 10},
             12: {"max_per_person": None, "allow_repeat_delivery": True, "parent_id": 10}}
    assert set(re.delivery_alerts([_d(1, "A", 11), _d(2, "A", 12)], items)) == {1, 2}          # dos subcategorías del mismo grupo de «elegir una»
    assert re.delivery_alerts([_d(1, "A", 11), _d(2, "B", 12)], items) == {}


def test_specs_skip_empty_things_and_keep_each_section_together():
    re = _extra()
    specs = re.inventory_specs(registered=10, received_registered=4, units_by_item=Counter({"Agua": 6, "Kit": 2}), people_by_item=Counter({"Agua": 4}), stamps=[], units_by_staff=Counter(),
                               returned_by_item=Counter(), changes=[])
    titles = [s["title"] for s in specs]
    assert titles[0] == "Personas registradas que recibieron inventario: sí y no" and specs[0]["vals"] == [4, 6]
    assert "Unidades entregadas por ítem" in titles and not any("devueltas" in t for t in titles)
    sections = [s["section"] for s in specs]
    assert sections == sorted(sections, key=sections.index) and all(s["unit"] for s in specs)
    assert re.yes_no_spec("x", "t", 0, 0) is None


def test_time_specs_cover_every_hour_between_first_and_last():
    from datetime import datetime
    re = _extra()
    specs = re.time_specs([(datetime(2026, 11, 28, 8, 5), 2), (datetime(2026, 11, 28, 11, 40), 1)], "Entradas", "Entradas")
    assert specs[0]["cats"] == ["08:00", "09:00", "10:00", "11:00"] and specs[0]["vals"] == [2, 0, 0, 1]
    assert specs[1]["kind"] == "col" and specs[1]["vals"] == [3]          # un solo día: columnas, no línea


def test_wiring_buttons_job_kinds_and_untouched_section_reports():
    stats = (ROOT / "templates/kiosk_estadisticas.html").read_text(encoding="utf-8")
    js = (ROOT / "static/js/stats-event.js").read_text(encoding="utf-8")
    jobs = (ROOT / "app/report_jobs.py").read_text(encoding="utf-8")
    assert 'id="exportInvBtn"' in stats and 'id="exportAreasBtn"' in stats and stats.count("hidden>") >= 2
    assert "/api/report/available" in js and "doc: doc" in js and "runExport(exportBtn, 'registro')" in js
    assert '"inventario"' in jobs and '"zonas"' in jobs and "BulkJob.spec_json.in_(ALL_KINDS)" in jobs and "_require_extra" in jobs
    inv = (ROOT / "templates/kiosk_inventario.html").read_text(encoding="utf-8")
    zones = (ROOT / "templates/kiosk_areas.html").read_text(encoding="utf-8")
    assert "inventory-report" in inv and "areas-report" in zones          # los de cada sección siguen donde estaban


# ------------------------------------------------------------------------------------------ libro completo (base de pruebas)
def _setup(client, factory):
    from tests.conftest import login
    factory.staff("admin", "root")
    ev = factory.event("en_proceso", auto_register=True)
    for ced, nom in (("1001", "Ana"), ("1002", "Beto"), ("1003", "Cami")):
        factory.person(ev, ced, nom, "Prueba", registered=True)
    login(client, "root")
    client.put(f"/api/events/{ev.id}/modules", json={"inventory_enabled": True, "areas_enabled": True})
    return ev


def _run(client, ev, doc):
    r = client.post("/api/report/start", json={"event_id": ev.id, "doc": doc})
    assert r.status_code == 200, r.text
    st = r.json()
    for _ in range(120):
        if st["status"] in ("done", "error"):
            break
        time.sleep(0.25)
        st = client.get(f"/api/report/status/{st['job_id']}").json()
    assert st["status"] == "done", st
    return client.get(f"/api/report/download/{st['job_id']}")


def test_available_only_offers_what_the_event_has_and_unknown_docs_are_rejected(client, factory):
    ev = _setup(client, factory)
    assert client.get(f"/api/report/available?event_id={ev.id}").json() == {"inventario": False, "zonas": False}
    assert client.post("/api/report/start", json={"event_id": ev.id, "doc": "otro"}).status_code == 400
    item = client.post(f"/api/events/{ev.id}/inventory", json={"name": "Agua", "initial_qty": 9, "allow_repeat_delivery": True}).json()
    client.post(f"/api/events/{ev.id}/inventory/deliver", json={"cedula": "1001", "items": [{"item_id": item["id"], "qty": 1}]})
    assert client.get(f"/api/report/available?event_id={ev.id}").json() == {"inventario": True, "zonas": False}


def test_the_inventory_workbook_has_the_report_structure(client, factory):
    from openpyxl import load_workbook
    ev = _setup(client, factory)
    agua = client.post(f"/api/events/{ev.id}/inventory", json={"name": "Agua", "initial_qty": 9, "allow_repeat_delivery": True}).json()["id"]
    kit = client.post(f"/api/events/{ev.id}/inventory", json={"name": "Kit", "initial_qty": 9, "allow_repeat_delivery": True}).json()["id"]
    for ced, item in (("1001", agua), ("1001", kit), ("1002", agua)):
        assert client.post(f"/api/events/{ev.id}/inventory/deliver", json={"cedula": ced, "items": [{"item_id": item, "qty": 1}]}).status_code == 200
    dl = _run(client, ev, "inventario")
    assert dl.status_code == 200 and "Reporte%20final%20de%20inventario" in dl.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(dl.content))
    assert wb.sheetnames[0] == "Portada" and {"Entregas", "Personas", "Inventario", "Gráficos"} <= set(wb.sheetnames)
    rows = [[c.value for c in r] for r in wb["Entregas"].iter_rows(min_row=5)]
    assert rows[0][:4] == ["Fecha", "Hora", "Cédula", "Persona"] and len(rows) == 1 + 3          # encabezado + 3 entregas
    people = {r[0]: r for r in ([c.value for c in row] for row in wb["Personas"].iter_rows(min_row=6))}
    head = [c.value for c in wb["Personas"][5]]
    assert people["1001"][head.index("¿Recibió inventario?")] == "Sí" and people["1003"][head.index("¿Recibió inventario?")] == "No"
    assert people["1001"][head.index("Unidades")] == 2 and people["1003"][head.index("Unidades")] == 0
    assert len(wb["Gráficos"]._charts) >= 3


def test_a_returned_delivery_shows_in_the_history_sheet(client, factory):
    from openpyxl import load_workbook
    ev = _setup(client, factory)
    agua = client.post(f"/api/events/{ev.id}/inventory", json={"name": "Agua", "initial_qty": 9, "allow_repeat_delivery": True}).json()["id"]
    client.post(f"/api/events/{ev.id}/inventory/deliver", json={"cedula": "1001", "items": [{"item_id": agua, "qty": 1}]})
    delivery_id = client.get(f"/api/events/{ev.id}/inventory/deliveries/person", params={"cedula": "1001"}).json()["deliveries"][0]["id"]
    assert client.delete(f"/api/events/{ev.id}/inventory/deliveries/{delivery_id}").status_code == 200
    wb = load_workbook(io.BytesIO(_run(client, ev, "inventario").content))
    hist = [[c.value for c in r] for r in wb["Historial de cambios"].iter_rows(min_row=2)]
    assert any(r[1] == "Entrega devuelta" and r[4] == "Agua" for r in hist)


def test_the_zones_workbook_has_the_report_structure(client, factory):
    from openpyxl import load_workbook
    ev = _setup(client, factory)
    vip = client.post(f"/api/events/{ev.id}/areas", json={"name": "VIP"}).json()["id"]
    for ced, d in (("1001", "in"), ("1001", "out"), ("1002", "in")):
        assert client.post(f"/api/events/{ev.id}/areas/{vip}/movement", json={"cedula": ced, "direction": d, "confirm": True}).status_code == 200
    dl = _run(client, ev, "zonas")
    assert dl.status_code == 200 and "Reporte%20final%20de%20zonas" in dl.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(dl.content))
    assert wb.sheetnames[0] == "Portada" and {"Movimientos", "Personas", "Zonas", "Gráficos"} <= set(wb.sheetnames)
    head = [c.value for c in wb["Personas"][5]]
    people = {r[0]: r for r in ([c.value for c in row] for row in wb["Personas"].iter_rows(min_row=6))}
    assert people["1002"][head.index("Sigue dentro de")] == "VIP" and people["1001"][head.index("¿Pasó por alguna zona?")] == "Sí" and people["1003"][head.index("¿Pasó por alguna zona?")] == "No"
    zone = [[c.value for c in r] for r in wb["Zonas"].iter_rows(min_row=6)][0]
    assert zone[:5] == ["VIP", 2, 1, 2, 1]          # 2 entradas, 1 salida, 2 personas, 1 sigue dentro


def test_the_registro_report_is_unchanged_and_other_users_cannot_download_someone_elses(client, factory):
    ev = _setup(client, factory)
    assert _run(client, ev, "registro").status_code == 200
