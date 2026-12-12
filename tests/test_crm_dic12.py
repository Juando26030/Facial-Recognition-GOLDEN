"""CRM, ajustes del 12-dic-2026 (Juan David): búsqueda por fragmentos y por relevancia, tareas (prioridad, contacto, editar, hecha con observación, detalle), todo el CRM para la
comercial, «Asignar inventario» en productos y varias cotizaciones por oportunidad con su propio estado. Con base de datos (corren en GitHub)."""
from tests.crm_helpers import crm_on, new_account, new_contact, staff_client  # noqa: F401


def _opp(client, account_id, name="Evento en Cundinamarca"):
    r = client.post("/api/crm/opportunities", json={"account_id": account_id, "name": name})
    assert r.status_code == 200, r.text
    return r.json()


# --- búsqueda ---------------------------------------------------------------------------------------------------------------------------------------------------------
def test_top_finds_top_brand_first_and_fragments_work(client, factory, crm_on):
    staff_client(client, factory)
    for name in ("Laptop Center", "Topografía Andina", "Desktop Top", "Top Brand", "Asociación Cundinamarquesa de Municipios", "Cundinamarca Asoc"):
        new_account(client, name)
    names = [a["name"] for a in client.get("/api/crm/accounts?q=Top").json()["items"]]
    assert names[0] == "Top Brand" and names.index("Desktop Top") < names.index("Topografía Andina") < names.index("Laptop Center")
    names = [a["name"] for a in client.get("/api/crm/accounts?q=ASOC%20Cundi").json()["items"]]
    assert names[0] == "Asociación Cundinamarquesa de Municipios" and "Cundinamarca Asoc" in names
    glob = client.get("/api/crm/search?q=top").json()["accounts"]
    assert glob[0]["name"] == "Top Brand"
    assert client.get("/api/crm/accounts?q=asoc%20zzz").json()["items"] == []          # cada fragmento debe estar


def test_events_search_uses_fragments_and_relevance(client, factory, db):
    from tests.conftest import login
    s = factory.staff("admin", "admin_rank")
    for name in ("Laptop show", "Top Brand Fest", "Congreso Asociación Cundinamarquesa"):
        e = factory.event()
        e.name = name
    db.commit()
    login(client, s.username)
    names = [e["name"] for e in client.get("/api/events/search?q=top").json()]
    assert names[0] == "Top Brand Fest" and "Laptop show" in names
    assert [e["name"] for e in client.get("/api/events/search?q=asoc%20cundi").json()] == ["Congreso Asociación Cundinamarquesa"]


# --- tareas -----------------------------------------------------------------------------------------------------------------------------------------------------------
def test_task_from_account_with_contact_priority_edit_and_done_note(client, factory, crm_on):
    staff_client(client, factory)
    acc = new_account(client, "Top Brand")
    c = new_contact(client, acc["id"], "Laura", "Gómez")
    opp = _opp(client, acc["id"])
    t = client.post("/api/crm/activities", json={"kind": "call", "subject": "Llamar a Laura", "account_id": acc["id"], "contact_id": c["id"], "priority": "urgent",
                                                 "description": "Confirmar fecha", "due_at": "2026-12-20T15:00:00Z"})
    assert t.status_code == 200, t.text
    t = t.json()
    assert t["priority"] == "urgent" and t["priority_label"] == "Urgente"
    assert client.post("/api/crm/activities", json={"kind": "call", "subject": "x", "account_id": acc["id"], "priority": "rara"}).status_code == 400
    # editar: asunto, fecha, prioridad, oportunidad
    r = client.put(f"/api/crm/activities/{t['id']}", json={"subject": "Llamar a Laura (2)", "priority": "high", "opportunity_id": opp["id"], "due_at": "2026-12-21T15:00:00Z", "updated_at": t["updated_at"]})
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["opportunity_id"] == opp["id"] and t["priority"] == "high"
    # detalle completo
    d = client.get(f"/api/crm/activities/{t['id']}").json()
    assert d["account_name"] == "Top Brand" and d["contact_name"] == "Laura Gómez" and d["opportunity_name"] == opp["name"] and d["description"] == "Confirmar fecha"
    # hecha con observación, y se lee después
    r = client.post(f"/api/crm/activities/{t['id']}/complete", json={"note": "Me dijo que llamara el martes"})
    assert r.status_code == 200 and r.json()["done_note"] == "Me dijo que llamara el martes"
    listed = client.get(f"/api/crm/activities?account_id={acc['id']}").json()["items"][0]
    assert listed["done_note"] == "Me dijo que llamara el martes" and listed["contact_name"] == "Laura Gómez"
    day = client.get("/api/crm/today").json()
    assert any(x["id"] == t["id"] and x["done_note"] for x in day["done_recent"])


def test_editing_cannot_move_a_task_to_another_accounts_contact(client, factory, crm_on):
    staff_client(client, factory)
    a1, a2 = new_account(client, "Empresa Uno"), new_account(client, "Empresa Dos")
    other = new_contact(client, a2["id"])
    t = client.post("/api/crm/activities", json={"kind": "task", "subject": "x", "account_id": a1["id"]}).json()
    assert client.put(f"/api/crm/activities/{t['id']}", json={"contact_id": other["id"], "updated_at": t["updated_at"]}).status_code == 400


# --- permisos de la comercial ------------------------------------------------------------------------------------------------------------------------------------------
def test_comercial_sees_everything_in_the_crm(client, factory, crm_on):
    staff_client(client, factory, "comercial", "com_todo")
    assert client.post("/api/crm/products", json={"name": "Registro bidimensional", "price": "100"}).status_code == 200
    assert client.get("/api/crm/export/cuentas").status_code == 200
    assert client.get("/crm/productos").status_code == 200
    page = client.get("/crm/cotizaciones").text
    assert "Productos y plantillas" in page and 'id="quoteExport"' in page


# --- productos: inventario asignado ------------------------------------------------------------------------------------------------------------------------------------
def test_products_filter_by_assigned_inventory(client, factory, crm_on, db):
    from app.models import CrmProductCategory
    staff_client(client, factory)
    a = client.post("/api/crm/products", json={"name": "Con inventario", "price": "1"}).json()
    client.post("/api/crm/products", json={"name": "Sin inventario", "price": "1"})
    db.add(CrmProductCategory(crm_product_id=a["id"], checklist_key="portatiles", qty_per_unit=1))
    db.commit()
    assert [p["name"] for p in client.get("/api/crm/products?inventory=has").json()["items"]] == ["Con inventario"]
    assert [p["name"] for p in client.get("/api/crm/products?inventory=missing").json()["items"]] == ["Sin inventario"]


# --- varias cotizaciones por oportunidad -------------------------------------------------------------------------------------------------------------------------------
def test_each_quote_has_its_own_state_and_the_approved_one_drives_inventory(client, factory, crm_on):
    staff_client(client, factory)
    acc = new_account(client)
    opp = _opp(client, acc["id"])
    q1 = client.post("/api/crm/quotes", json={"account_id": acc["id"], "opportunity_id": opp["id"], "title": "Con computadores"}).json()
    q2 = client.post("/api/crm/quotes", json={"account_id": acc["id"], "opportunity_id": opp["id"], "title": "Sin computadores"}).json()
    q3 = client.post("/api/crm/quotes", json={"account_id": acc["id"], "opportunity_id": opp["id"], "title": "Sin electrónicos"}).json()
    items = client.get(f"/api/crm/opportunities/{opp['id']}/quotes").json()["items"]
    assert len({i["number"] for i in items}) == 3 and [i for i in items if i["is_last"]][0]["id"] == q3["id"]
    for q, stage in ((q1, "enviada"), (q1, "aprobada")):
        cur = client.get(f"/api/crm/quotes/{q['id']}").json()
        assert client.post(f"/api/crm/quotes/{q['id']}/stage", json={"stage": stage, "updated_at": cur["updated_at"]}).status_code == 200
    items = {i["id"]: i for i in client.get(f"/api/crm/opportunities/{opp['id']}/quotes").json()["items"]}
    assert items[q1["id"]]["stage"] == "aprobada" and items[q2["id"]]["stage"] == "borrador" and items[q1["id"]]["is_last"]
    assert client.get(f"/api/crm/opportunities/{opp['id']}").json()["stage_name"] == "Prospecto"          # la oportunidad conserva su propia etapa
