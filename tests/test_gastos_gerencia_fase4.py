"""docs/30 · fase 4 (3-dic-2026): gastos del evento con proveedores y tablero de gerencia (cotizado, facturado y cobrado frente a digitadores, proveedores, legalizaciones e infraestructura)."""
from datetime import date

from tests.conftest import login


def _setup(client, factory, db):
    coord = factory.staff("coordinador", "coord")
    factory.staff("contabilidad", "conta")
    ev = factory.event("finalizado", coordinator=coord, start_date=date(2026, 12, 1), end_date=date(2026, 12, 1))
    dig = factory.staff("digitador", "1020304050", full_name="Ana Digitadora")
    factory.authorize(ev, dig)
    return coord, ev, dig


def test_event_costs_create_the_provider_once_and_can_be_removed(client, factory, db):
    from app.models import Provider
    coord, ev, dig = _setup(client, factory, db)
    login(client, "coord")
    assert client.post(f"/api/accounting/events/{ev.id}/costs", data={"amount": "1", "cost_date": "2026-12-01"}).status_code == 403
    client.post("/logout")
    login(client, "conta")
    body = {"category": "equipos", "provider": "Sonido Total SAS", "description": "Alquiler de lectores", "amount": "350.000", "cost_date": "2026-12-01"}
    d = client.post(f"/api/accounting/events/{ev.id}/costs", data=body, files={"file": ("soporte.pdf", b"%PDF-1.4 x", "application/pdf")})
    assert d.status_code == 200, d.text
    cost = d.json()["costs"][0]
    assert cost["amount"] == 350000 and cost["provider"] == "Sonido Total SAS" and cost["category_label"] == "Alquiler de equipos" and cost["has_file"]
    client.post(f"/api/accounting/events/{ev.id}/costs", data={**body, "provider": "sonido total sas", "amount": "50000", "category": "transporte"})
    assert db.query(Provider).count() == 1                                                                             # mismo proveedor, no se duplica por mayúsculas
    assert [p["name"] for p in client.get("/api/accounting/providers").json()["providers"]] == ["Sonido Total SAS"]
    assert client.post(f"/api/accounting/events/{ev.id}/costs", data={**body, "category": "inventado"}).status_code == 400
    assert client.post(f"/api/accounting/events/{ev.id}/costs", data={**body, "amount": "0"}).status_code == 400
    assert client.get(f"/api/accounting/costs/{cost['id']}/file").status_code == 200
    left = client.delete(f"/api/accounting/costs/{cost['id']}").json()["costs"]
    assert len(left) == 1 and left[0]["amount"] == 50000


def test_management_board_adds_every_cost_and_computes_profit_and_margin(client, factory, db):
    from app.models import EventExpense, EventLegalization
    coord, ev, dig = _setup(client, factory, db)
    db.add(EventLegalization(event_id=ev.id, status="aprobada"))
    db.add(EventExpense(event_id=ev.id, category="Taxis", responsible="coord", amount=50000, kind="taxi_ciudad"))
    db.add(EventExpense(event_id=ev.id, category="Otros", responsible="coord", amount=99999, kind="otro", approved=False))      # rechazado uno a uno: no cuenta
    other = factory.event("finalizado", start_date=date(2026, 11, 10), end_date=date(2026, 11, 10))
    db.add(EventLegalization(event_id=other.id, status="enviada"))
    db.add(EventExpense(event_id=other.id, category="Taxis", responsible="coord", amount=70000, kind="taxi_ciudad"))           # sin aprobar: no cuenta
    db.commit()
    login(client, "conta")
    full = client.get("/api/accounting/shift-types").json()["types"][0]
    client.put(f"/api/accounting/shift-types/{full['id']}", json={"amount": "80000"})
    client.post(f"/api/accounting/events/{ev.id}/invoices", data={"number": "FE-1", "amount": "1.000.000", "issued_on": "2026-12-02", "generate": "1"})
    inv = client.get(f"/api/accounting/events/{ev.id}").json()["invoices"][0]
    client.post(f"/api/accounting/invoices/{inv['id']}/collections", data={"paid_on": "2026-12-03", "amount": "400000"})
    client.post(f"/api/accounting/events/{ev.id}/costs", data={"category": "equipos", "provider": "Sonido", "amount": "200000", "cost_date": "2026-12-01"})
    client.post("/logout")
    login(client, "coord")
    ev.status = "en_proceso"
    db.commit()
    assert client.put(f"/api/events/{ev.id}/staff-shifts", json={"staff_id": dig.id, "day": "2026-12-01", "shift_type_id": full["id"]}).status_code == 200
    client.post("/logout")
    login(client, "conta")
    d = client.get("/api/accounting/management?desde=2026-11-01&hasta=2026-12-31").json()
    row = next(r for r in d["events"] if r["id"] == ev.id)
    assert (row["invoiced"], row["collected"], row["staff"], row["providers"], row["legalizations"]) == (1000000.0, 400000.0, 80000.0, 200000.0, 50000.0)
    assert row["costs"] == 330000.0 + row["infra"] and row["profit"] == 1000000.0 - row["costs"] and row["income_basis"] == "facturado"
    assert row["margin"] == round(row["profit"] / 1000000 * 100, 1)
    idle = next(r for r in d["events"] if r["id"] == other.id)
    assert idle["legalizations"] == 0 and idle["margin"] is None and idle["income_basis"] is None
    assert [m["month"] for m in d["by_month"]] == ["2026-11", "2026-12"] and d["by_client"][0]["events"] == 2
    assert d["totals"]["invoiced"] == 1000000.0 and d["totals"]["costs"] == row["costs"] + idle["costs"]
    assert client.get("/api/accounting/management?desde=2026-12-31&hasta=2026-01-01").status_code == 400
    client.post("/logout")
    login(client, "coord")
    assert client.get("/api/accounting/management").status_code == 403
