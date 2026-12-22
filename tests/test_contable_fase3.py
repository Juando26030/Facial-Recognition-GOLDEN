"""docs/30 · fase 3 (3-dic-2026): módulo contable por evento y pago a digitadores. Reglas puras (app/pay_core.py), API de contabilidad, jornadas que marca el coordinador,
datos de pago cifrados (nunca completos en la API salvo `reveal`) y cableado de la pantalla."""
import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from app import pay_core

ROOT = Path(__file__).resolve().parent.parent
PDF = b"%PDF-1.4 prueba"


def read(*parts):
    return ROOT.joinpath(*parts).read_text(encoding="utf8")


# ------------------------------------------------------------------ reglas puras
def test_most_specific_rate_wins_and_scales_with_the_shift_factor():
    assert pay_core.shift_pay(status="on_time", type_amount=80000)["total"] == Decimal("80000.00")
    own = pay_core.shift_pay(status="on_time", type_amount=80000, type_factor="0.5", own_rate=120000)
    assert own["base"] == Decimal("60000.00") and own["source"] == "own"
    agreed = pay_core.shift_pay(status="on_time", type_amount=80000, type_factor=1, own_rate=120000, agreed=150000)
    assert agreed["total"] == Decimal("150000.00") and agreed["source"] == "agreed"


def test_late_discount_only_when_the_event_turns_it_on_and_never_below_zero():
    base = dict(type_amount=100000, extra_hours=2, extra_hour_value=10000)
    assert pay_core.shift_pay(status="late", **base)["total"] == Decimal("120000.00")                                   # el evento no descuenta
    assert pay_core.shift_pay(status="late", late_mode="percent", late_value=10, **base)["total"] == Decimal("110000.00")   # 10 % de la jornada, no de las extras
    assert pay_core.shift_pay(status="late", late_mode="fixed", late_value=15000, **base)["total"] == Decimal("105000.00")
    assert pay_core.shift_pay(status="on_time", late_mode="fixed", late_value=15000, **base)["discount"] == 0
    assert pay_core.shift_pay(status="late", late_mode="fixed", late_value=999999, type_amount=100000)["total"] == 0
    assert pay_core.shift_pay(status="absent", late_mode="fixed", late_value=1, **base)["total"] == 0


@pytest.mark.parametrize("raw,value", [("120.000", "120000"), ("120,000", "120000"), ("$ 1.250.000,50", "1250000.50"), ("1250000.5", "1250000.5"), ("0,5", "0.5"), ("0.5", "0.5"),
                                       ("1,250,000.75", "1250000.75"), (80000, "80000")])
def test_money_is_read_the_colombian_way(raw, value):
    assert pay_core.parse_money(raw) == Decimal(value)


def test_bad_money_is_rejected_and_invoice_states():
    for bad in ("", "abc", "1.2.3x"):
        with pytest.raises(ValueError):
            pay_core.parse_money(bad)
    today = date(2026, 12, 3)
    assert pay_core.invoice_state(100, 0, None, today) == "pendiente" and pay_core.invoice_state(100, 40, None, today) == "parcial"
    assert pay_core.invoice_state(100, 100, today - timedelta(days=5), today) == "pagada" and pay_core.invoice_state(100, 40, today - timedelta(days=1), today) == "vencida"
    assert pay_core.invoice_state(100, 0, None, today, voided=True) == "anulada" and pay_core.mask_account("123-456 7890") == "7890"


# ------------------------------------------------------------------ API
def _setup(client, factory, db):
    from tests.conftest import login
    coord = factory.staff("coordinador", "coord")
    conta = factory.staff("contabilidad", "conta")
    ev = factory.event("en_proceso", coordinator=coord, start_date=date(2026, 12, 1), end_date=date(2026, 12, 2))
    ev.accounting_staff_id = conta.id
    dig = factory.staff("digitador", "1020304050", full_name="Ana Digitadora")
    factory.authorize(ev, dig)
    db.commit()
    return login, coord, conta, ev, dig


def test_only_accounting_and_admins_reach_the_module(client, factory, db):
    login, coord, conta, ev, dig = _setup(client, factory, db)
    login(client, "coord")
    assert client.get("/api/accounting/events").status_code == 403 and client.get("/api/accounting/staff").status_code == 403
    assert client.get("/contabilidad", follow_redirects=False).status_code == 302
    client.post("/logout")
    login(client, "conta")
    assert client.get("/api/accounting/events").status_code == 200
    page = client.get("/contabilidad")
    assert page.status_code == 200 and "js/contabilidad.js" in page.text
    client.post("/logout")
    factory.staff("admin", "jefe")
    login(client, "jefe")
    assert client.get("/api/accounting/events?desde=2020-01-01&hasta=2099-12-31").json()["events"][0]["id"] == ev.id


def test_invoice_partial_collections_and_balance(client, factory, db):
    login, coord, conta, ev, dig = _setup(client, factory, db)
    login(client, "conta")
    base = {"number": "FE-100", "amount": "2.500.000", "issued_on": "2026-12-03", "due_on": (date.today() + timedelta(days=30)).isoformat()}          # siempre en el futuro: con una fecha fija la prueba se vencía sola
    assert client.post(f"/api/accounting/events/{ev.id}/invoices", data=base).status_code == 400                       # ni PDF ni «que Orum lo genere»
    r = client.post(f"/api/accounting/events/{ev.id}/invoices", data=base, files={"file": ("factura.pdf", PDF, "application/pdf")})
    assert r.status_code == 200, r.text
    inv = r.json()["invoices"][0]
    assert inv["amount"] == 2500000 and inv["state"] == "pendiente" and inv["has_file"]
    assert client.get(f"/api/accounting/invoices/{inv['id']}/file").content == PDF
    assert client.post(f"/api/accounting/events/{ev.id}/invoices", data={**base, "generate": "1"}).status_code == 409    # número repetido
    col = {"paid_on": "2026-12-04", "amount": "1.000.000", "method": "transferencia"}
    d = client.post(f"/api/accounting/invoices/{inv['id']}/collections", data=col).json()
    assert d["invoices"][0]["state"] == "parcial" and d["totals"] == {"invoiced": 2500000.0, "collected": 1000000.0, "pending": 1500000.0, "staff_cost": 0.0}
    assert client.post(f"/api/accounting/invoices/{inv['id']}/collections", data={**col, "amount": "1.600.000"}).status_code == 400   # pasa del saldo
    assert client.post(f"/api/accounting/invoices/{inv['id']}/void").status_code == 400                                 # con cobros no se anula
    d = client.post(f"/api/accounting/invoices/{inv['id']}/collections", data={**col, "amount": "1500000"}).json()
    assert d["invoices"][0]["state"] == "pagada" and d["totals"]["pending"] == 0
    row = client.get("/api/accounting/events?desde=2020-01-01&hasta=2099-12-31").json()
    assert row["totals"]["collected"] == 2500000 and row["events"][0]["overdue"] == 0
    cid = d["invoices"][0]["collections"][0]["id"]
    assert client.delete(f"/api/accounting/collections/{cid}").json()["invoices"][0]["state"] == "parcial"


def test_generated_document_and_overdue_reminder_is_scheduled_once(client, factory, db):
    from app.models import Job
    login, coord, conta, ev, dig = _setup(client, factory, db)
    login(client, "conta")
    due = (date.today() + timedelta(days=5)).isoformat()
    r = client.post(f"/api/accounting/events/{ev.id}/invoices", data={"number": "DC-1", "amount": "900000", "issued_on": date.today().isoformat(), "due_on": due, "generate": "1"})
    assert r.status_code == 200, r.text
    inv = r.json()["invoices"][0]
    pdf = client.get(f"/api/accounting/invoices/{inv['id']}/file")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and inv["source"] == "orum"
    jobs = [j for j in db.query(Job).filter(Job.kind == "reminder_fire").all() if '"invoice_due"' in (j.payload_json or "")]
    assert len(jobs) == 1 and jobs[0].run_at is not None


def test_coordinator_marks_shifts_without_seeing_rates_and_accounting_pays_them(client, factory, db):
    from app.models import EventStaffShift, StaffPaymentInfo
    login, coord, conta, ev, dig = _setup(client, factory, db)
    login(client, "conta")
    types = client.get("/api/accounting/shift-types").json()["types"]
    full, half = types[0], types[1]
    assert [t["name"] for t in types][:2] == ["Jornada completa", "Media jornada"] and half["factor"] == 0.5
    assert client.put(f"/api/accounting/shift-types/{full['id']}", json={"amount": "80.000"}).json()["types"][0]["amount"] == 80000
    client.put(f"/api/accounting/shift-types/{half['id']}", json={"amount": "45000"})
    client.put(f"/api/accounting/events/{ev.id}/pay-settings", json={"late_mode": "percent", "late_value": "10", "extra_hour_value": "10.000"})
    client.post("/logout")

    login(client, "coord")
    got = client.get(f"/api/events/{ev.id}/staff-shifts").json()
    assert got["days"] == ["2026-12-01", "2026-12-02"] and got["team"][0]["staff_id"] == dig.id and "amount" not in str(got["types"])
    put = lambda body: client.put(f"/api/events/{ev.id}/staff-shifts", json={"staff_id": dig.id, **body})          # noqa: E731
    assert put({"day": "2026-12-01", "shift_type_id": full["id"], "status": "late", "extra_hours": "2"}).status_code == 200
    assert put({"day": "2026-12-02", "shift_type_id": half["id"], "status": "on_time"}).status_code == 200
    assert put({"day": "2027-03-01", "shift_type_id": full["id"]}).status_code == 400                                # fuera de las fechas del evento
    assert put({"day": "2026-12-02", "shift_type_id": 999999}).status_code == 400
    assert client.get("/api/accounting/payroll").status_code == 403
    client.post("/logout")

    login(client, "conta")
    pay = client.get("/api/accounting/payroll").json()
    person = pay["people"][0]
    assert [s["total"] for s in person["shifts"]] == [92000.0, 45000.0] and person["owed"] == 137000.0 and pay["total_owed"] == 137000.0   # 80.000 − 10 % + 2 h × 10.000; media = 45.000
    # tarifa propia y datos de pago: el número se guarda cifrado y la API solo devuelve los últimos 4
    r = client.put(f"/api/accounting/staff/{dig.id}/payment", json={"own_rate": "100.000", "method": "banco", "bank": "Bancolombia", "account_type": "ahorros", "account_number": "123-456789-01"})
    assert r.status_code == 200 and r.json()["account_last4"] == "8901" and "123456789" not in r.text
    listing = client.get("/api/accounting/staff").text
    assert "8901" in listing and "12345678901" not in listing
    assert client.get(f"/api/accounting/staff/{dig.id}/payment/reveal").json()["account_number"] == "12345678901"
    db.expire_all()
    raw = db.execute(__import__("sqlalchemy").text("SELECT account_enc FROM staff_payment_info WHERE staff_user_id = :s"), {"s": dig.id}).scalar()
    assert raw and (db.get(StaffPaymentInfo, dig.id).account_enc == "12345678901")
    person = client.get("/api/accounting/payroll").json()["people"][0]
    assert [s["total"] for s in person["shifts"]] == [110000.0, 50000.0] and person["shifts"][1]["source"] == "own"   # 100.000 − 10 % + 20.000; media = 50.000
    # valor acordado en el evento manda sobre la tarifa propia
    d = client.put(f"/api/accounting/events/{ev.id}/rates/{dig.id}", json={"amount": "200000"}).json()
    assert d["team"][0]["agreed"] == 200000 and d["totals"]["staff_cost"] == 300000.0                                # (200.000 − 10 % + 20.000) + 100.000
    client.put(f"/api/accounting/events/{ev.id}/rates/{dig.id}", json={"amount": None})
    # cuenta de cobro y pago
    pdf = client.get(f"/api/accounting/staff/{dig.id}/cuenta-de-cobro.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    ids = ",".join(str(s["id"]) for s in person["shifts"])
    paid = client.post("/api/accounting/payouts", data={"staff_id": str(dig.id), "shift_ids": ids, "paid_on": "2026-12-05", "note": "transferencia 123"})
    assert paid.status_code == 200 and paid.json()["amount"] == 160000.0
    assert client.post("/api/accounting/payouts", data={"staff_id": str(dig.id), "shift_ids": ids, "paid_on": "2026-12-05"}).status_code == 409   # no se paga dos veces
    assert client.get("/api/accounting/payroll").json()["people"] == []
    client.put(f"/api/accounting/staff/{dig.id}/payment", json={"own_rate": "500000"})                                 # cambiar la tarifa después NO mueve lo pagado
    assert client.get("/api/accounting/payroll?pagadas=true").json()["total_paid"] == 160000.0
    assert db.query(EventStaffShift).filter(EventStaffShift.payout_id.isnot(None)).count() == 2
    client.post("/logout")
    login(client, "coord")
    assert client.put(f"/api/events/{ev.id}/staff-shifts", json={"staff_id": dig.id, "day": "2026-12-01", "shift_type_id": None}).status_code == 409   # pagada: el coordinador ya no la cambia
    client.post("/logout")
    login(client, "conta")
    pid = client.get("/api/accounting/payouts").json()["payouts"][0]["id"]
    assert client.get(f"/api/accounting/staff/{dig.id}/cuenta-de-cobro.pdf?payout_id={pid}").status_code == 200
    assert client.post(f"/api/accounting/payouts/{pid}/undo").status_code == 200
    assert client.get("/api/accounting/payroll").json()["people"][0]["owed"] > 0


def test_bulk_marks_only_who_had_no_shift_and_account_with_pay_history_is_archived_not_deleted(client, factory, db):
    from app.models import EventStaffShift, StaffUser
    login, coord, conta, ev, dig = _setup(client, factory, db)
    other = factory.staff("digitador", "1099887766", full_name="Beto Apoyo")
    factory.authorize(ev, other)
    login(client, "conta")
    full = client.get("/api/accounting/shift-types").json()["types"][0]
    client.post("/logout")
    login(client, "coord")
    client.put(f"/api/events/{ev.id}/staff-shifts", json={"staff_id": dig.id, "day": "2026-12-01", "shift_type_id": full["id"], "status": "late"})
    r = client.post(f"/api/events/{ev.id}/staff-shifts/bulk", json={"day": "2026-12-01", "shift_type_id": full["id"], "staff_ids": []})
    assert r.status_code == 200 and r.json()["marked"] == 1
    assert db.query(EventStaffShift).filter_by(event_id=ev.id, staff_user_id=dig.id).one().status == "late"            # no pisó la que ya estaba
    assert client.post(f"/api/events/{ev.id}/staff-users/purge-temporary").status_code == 200
    db.expire_all()
    kept = db.query(StaffUser).filter_by(username="1020304050").one()                                                  # con jornadas: queda archivada, no se borra
    assert kept.archived_at is not None and db.query(EventStaffShift).filter_by(staff_user_id=kept.id).count() == 1
    client.post("/logout")
    login(client, "conta")
    assert [p["staff_id"] for p in client.get("/api/accounting/payroll").json()["people"]].count(kept.id) == 1         # y se le sigue debiendo su jornada


def test_shared_fixed_account_is_never_payable(client, factory, db):
    login, coord, conta, ev, dig = _setup(client, factory, db)
    login(client, "coord")
    fixed = client.post(f"/api/events/{ev.id}/staff-users", json={"username": "apoyo1", "role": "digitador", "fixed": True}).json()
    assert fixed["id"] not in [p["staff_id"] for p in client.get(f"/api/events/{ev.id}/staff-shifts").json()["team"]]
    client.post("/logout")
    login(client, "conta")
    assert client.put(f"/api/accounting/staff/{fixed['id']}/payment", json={"own_rate": "1"}).status_code == 404


def test_notifications_reach_the_people_who_follow_the_money(client, factory, db):
    from app.models import Notification
    login, coord, conta, ev, dig = _setup(client, factory, db)
    boss = factory.staff("admin", "jefe")
    login(client, "conta")
    full = client.get("/api/accounting/shift-types").json()["types"][0]
    client.post(f"/api/accounting/events/{ev.id}/invoices", data={"number": "FE-7", "amount": "100000", "issued_on": "2026-12-03", "generate": "1"})
    kinds = {(n.staff_user_id, n.kind) for n in db.query(Notification).all()}
    assert (boss.id, "invoice_registered") in kinds and (conta.id, "invoice_registered") not in kinds                  # nunca a quien hizo la acción
    client.post("/logout")
    login(client, "coord")
    client.put(f"/api/events/{ev.id}/staff-shifts", json={"staff_id": dig.id, "day": "2026-12-01", "shift_type_id": full["id"]})
    client.put(f"/api/events/{ev.id}/staff-shifts", json={"staff_id": dig.id, "day": "2026-12-02", "shift_type_id": full["id"]})
    db.expire_all()
    assert db.query(Notification).filter_by(staff_user_id=conta.id, kind="payout_shifts").count() == 1                 # una vez por evento y día, no una por jornada


# ------------------------------------------------------------------ cableado y reglas visuales
def test_screen_wiring_and_visual_rules():
    page, js, css = read("templates", "contabilidad.html"), read("static", "js", "contabilidad.js") + read("static", "js", "usuarios-jornadas.js"), read("static", "css", "gw-contabilidad.css")
    assert not re.search(r"<script(?![^>]*\bsrc=)", page) and not re.search(r"\son[a-z]+=", page) and "style=" not in page
    assert "url_for('static', path='js/contabilidad.js')" in page and "url_for('static', path='css/gw-contabilidad.css')" in page
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css) and "rgb(" not in css
    assert not re.search(r"\b(alert|confirm|prompt)\(", js.replace("showConfirm(", "")) and "setInterval(" not in js and "onclick" not in js
    users = read("templates", "kiosk_usuarios.html")
    assert 'id="tab_jornadas"' in users and 'id="shRoot"' in users and "js/usuarios-jornadas.js" in users
    side = read("templates", "_sidebar.html")
    assert '{% if staff_role in ["admin", "super_admin", "contabilidad"] %}<a href="/contabilidad"' in side
    router = read("app", "routers", "accounting.py")
    assert "async def" not in router and 'ACC = require_platform_role_or_any("admin", ("contabilidad",))' in router
    assert "account_enc = Column(EncryptedText" in read("app", "models.py")


def test_accounting_is_closed_for_temp_coordinator_external_company_and_local_server():
    from app import event_only, external_scope, localmode
    assert not event_only.api_allowed("GET", "/api/accounting/events") and event_only.api_allowed("PUT", "/api/events/5/staff-shifts")
    assert external_scope.page_blocked("/contabilidad") and external_scope.api_blocked("/api/accounting/payroll")
    assert localmode.is_cloud_only_page("GET", "/contabilidad")
