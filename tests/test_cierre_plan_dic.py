"""Cierre del bloque de diciembre (docs/30, 3-dic-2026): lo que había quedado distinto del plan. Factura y acta con el diseñador de PDF del CRM, área de la asamblea dibujada en el mapa,
botones en la escarapela digital, polla con código por correo y aviso de Wompi, consumo medido por evento, bingo del servidor local a la nube y digitadores sin doble conteo."""
import json
import time
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from app import assembly_core, pool_core, usage_meter
from app.crm import quote_free as qf
from app.crm import quote_layout as ql
from app.crm import quote_rules as qr

ROOT = Path(__file__).resolve().parent.parent


def read(*parts):
    return ROOT.joinpath(*parts).read_text(encoding="utf8")


# ------------------------------------------------------------------ factura y acta con el diseñador del CRM
def test_invoice_and_act_are_template_kinds_with_their_own_blocks_and_render():
    assert qr.TEMPLATE_KINDS == ("quote", "proforma", "invoice", "act") and set(ql.KINDS) == set(qr.TEMPLATE_KINDS)
    assert qr.clean_template({"kind": "invoice", "name": "Factura"}, creating=True)["kind"] == "invoice"
    assert "body" in ql.KINDS["act"]["palette"] and "table" not in ql.KINDS["act"]["palette"] and "body" not in ql.KINDS["invoice"]["palette"] and "body" not in ql.KINDS["quote"]["palette"]
    for kind in qr.TEMPLATE_KINDS:
        layout = ql.clean_layout(qf.starter("classic", kind), 7)
        doc, ctx = ql.sample_for(kind, "2026-12-03")
        assert set(ql.KINDS[kind]["variables"]) <= set(ctx) and ql.render(layout, doc, {}.get, {}, "2026-12-03", ctx).startswith(b"%PDF")
    assert [b["type"] for b in qf.starter("classic", "act")["flow"]["blocks"]] == ["fields", "spacer", "body"]
    js = read("static", "js", "crm_plantilla.js")
    assert 'invoice: "factura"' in js and "meta.palette" in js and '"body"' in js and "invoice:" in read("static", "js", "crm_productos.js")


def test_invoice_uses_quote_lines_only_when_the_totals_match():
    quote = {"lines": [{"position": 1, "product_id": None, "name": "Stand", "description": "", "qty": "1", "unit_price": "100", "discount_percent": "0", "line_total": "100"}],
             "subtotal": "100", "tax_total": "19", "total": "119.00"}
    same = ql.invoice_doc({"number": "F1", "amount": Decimal("119"), "concept": "Todo", "event_name": "Feria"}, quote)
    part = ql.invoice_doc({"number": "F2", "amount": Decimal("59.5"), "concept": "Anticipo del 50 %", "event_name": "Feria"}, quote)
    assert same["lines"] == quote["lines"] and same["tax_total"] == "19"
    assert [ln["name"] for ln in part["lines"]] == ["Anticipo del 50 %"] and part["tax_total"] == 0 and part["total"] == Decimal("59.5")      # una factura parcial nunca muestra una tabla que sume distinto
    assert ql.invoice_doc({"number": "F3", "amount": 10, "event_name": "Feria"})["lines"][0]["name"] == "Servicios del evento Feria"
    ctx = ql.invoice_context({"number": "F1", "amount": 119, "issued_on": "2026-12-03", "due_on": "2027-01-02", "state": "vencida", "client_nit": "900"}, None, "2026-12-03")
    assert (ctx["emision"], ctx["vence"], ctx["estado"], ctx["nit"]) == ("03/12/2026", "02/01/2027", "Vencida", "900")


def test_acta_body_lists_quorum_results_and_nominal_votes_only():
    quorum = {"present_people": 3, "total_people": 5, "people_percent": 60, "present_weight": 62.5, "total_weight": 100, "weight_percent": 62.5, "by_proxy_people": 1, "reached": True,
              "required": 50, "basis": "weight"}
    questions = [{"id": 1, "text": "¿Aprueba?", "kind_label": "Sí / No", "majority_label": "Calificada", "majority": "qualified", "majority_percent": 70, "secret": False, "status": "closed",
                  "result": {"options": [{"text": "Sí", "votes": 2, "weight": 40.5, "percent": 64.8}], "cast_votes": 2, "cast_weight": 40.5, "annulled": 1, "decision": "NO APROBADA"}},
                 {"id": 2, "text": "Sin abrir", "kind_label": "x", "majority_label": "y", "majority": "simple", "secret": True, "status": "draft", "result": None}]
    body = assembly_core.acta_body(quorum, questions, {1: [("Apto 1", "Ana", "Sí", 20.5, "Celular")]})
    text = json.dumps(body, ensure_ascii=False)
    assert body[0] == {"t": "h", "text": "Quórum"} and "62,5 de 100" in text and "ALCANZADO" in text and "(70 %)" in text and "Anulados: 1" in text and "NO APROBADA" in text
    tables = [b for b in body if b["t"] == "table"]
    assert len(tables) == 2 and tables[1]["rows"] == [["Apto 1", "Ana", "Sí", "20,5", "Celular"]] and "No se abrió" in text
    doc = ql.act_doc({"event_name": "Asamblea", "body": body})
    assert ql.render(ql.clean_layout(qf.starter("classic", "act"), 1), doc, {}.get, {}, "2026-12-03", ql.act_context({"event_name": "Asamblea"}, "2026-12-03")).startswith(b"%PDF")


def _template(db, kind):
    from app.models import CrmDocTemplate
    db.add(CrmDocTemplate(kind=kind, name=f"Plantilla {kind}", is_default=True, layout_json=json.dumps(ql.clean_layout(qf.starter("classic", kind), None))))
    db.commit()


def _spy(monkeypatch):
    calls, real = [], ql.render

    def render(layout, q, *a, **k):
        calls.append(q)
        return real(layout, q, *a, **k)
    monkeypatch.setattr(ql, "render", render)
    return calls


def test_generated_invoice_comes_out_with_the_designed_template(client, factory, db, monkeypatch):
    from tests.conftest import login
    factory.staff("contabilidad", "conta")
    ev = factory.event("finalizado", start_date=date(2026, 12, 1), end_date=date(2026, 12, 1))
    login(client, "conta")
    client.post(f"/api/accounting/events/{ev.id}/invoices", data={"number": "DC-9", "amount": "900000", "issued_on": "2026-12-03", "concept": "Registro del evento", "generate": "1"})
    inv = client.get(f"/api/accounting/events/{ev.id}").json()["invoices"][0]
    calls = _spy(monkeypatch)
    plain = client.get(f"/api/accounting/invoices/{inv['id']}/file")
    assert plain.status_code == 200 and plain.content.startswith(b"%PDF") and calls == []                     # sin plantilla: el formato sencillo de siempre
    _template(db, "invoice")
    designed = client.get(f"/api/accounting/invoices/{inv['id']}/file")
    assert designed.status_code == 200 and designed.content.startswith(b"%PDF") and len(calls) == 1
    assert calls[0]["number"] == "DC-9" and calls[0]["lines"][0]["name"] == "Registro del evento" and calls[0]["doc_title"] == "Documento de cobro DC-9"


def test_assembly_area_drawn_on_the_map_and_acta_with_template(client, factory, db, monkeypatch):
    from tests.test_asamblea_fase6 import _setup, _token
    ev, api, who = _setup(client, factory, db)
    square = [[4.65, -74.05], [4.65, -74.049], [4.651, -74.049], [4.651, -74.05]]
    assert client.put(f"{api}/settings", json={"geo_polygon": [[4.65, -74.05], [4.65, -74.049]]}).status_code == 400            # dos puntos no son un área
    s = client.put(f"{api}/settings", json={"geo_enabled": True, "geo_polygon": square}).json()["settings"]
    assert s["geo"]["enabled"] is True and s["geo"]["polygon"] == square and s["geo"]["lat"] is None                              # el dibujo basta: no hace falta centro
    q = client.post(f"{api}/questions", json={"text": "¿Sí?", "kind": "yes_no"}).json()["questions"][0]
    client.post(f"{api}/questions/{q['id']}/open")
    yes = q["options"][0]["id"]
    inside = client.post(f"/asamblea/v/{_token(who['Persona0 Prueba'])}/vote", json={"question_id": q["id"], "options": [yes], "lat": 4.6505, "lng": -74.0495, "accuracy": 10})
    outside = client.post(f"/asamblea/v/{_token(who['Persona1 Prueba'])}/vote", json={"question_id": q["id"], "options": [yes], "lat": 4.66, "lng": -74.0495, "accuracy": 10})
    assert inside.status_code == 200 and outside.status_code == 200
    r = client.get(api).json()["questions"][0]["result"]
    assert (r["cast_votes"], r["annulled"]) == (1, 1)
    assert client.put(f"{api}/settings", json={"geo_polygon": []}).status_code == 200 and client.get(api).json()["settings"]["geo"]["polygon"] == []
    calls = _spy(monkeypatch)
    assert client.get(f"{api}/acta.pdf").content.startswith(b"%PDF") and calls == []
    _template(db, "act")
    pdf = client.get(f"{api}/acta.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and len(calls) == 1 and calls[0]["body"][0]["text"] == "Quórum" and "1000" not in json.dumps(calls[0])
    page = read("templates", "kiosk_asamblea.html")
    assert 'id="asMap"' in page and "js/asamblea-mapa.js" in page and "js/gw-map.js" in page and "loadLeaflet: loadLeaflet" in read("static", "js", "gw-map.js")
    mapa = read("static", "js", "asamblea-mapa.js")
    assert "setInterval" not in mapa and "innerHTML" not in mapa and "geo_polygon" in read("static", "js", "asamblea.js")


def test_polygon_rules_are_pure_and_tolerate_gps_error():
    sq = [[4.0, -74.0], [4.0, -73.999], [4.001, -73.999], [4.001, -74.0]]
    geo = {"enabled": True, "polygon": sq, "lat": None, "lng": None}
    assert assembly_core.inside_area(geo, 4.0005, -73.9995) == (True, "")
    ok, why = assembly_core.inside_area(geo, 4.0005, -73.9985)
    assert not ok and why.startswith("fuera del área") and assembly_core.inside_area(geo, 4.0005, -73.9985, 80) == (True, "")      # a 55 m con 80 m de imprecisión: vale
    assert assembly_core.inside_area(geo, 4.0005, -73.996, 5000)[0] is False                                                        # a más de 300 m: la imprecisión que se concede tiene tope (100 m)
    assert assembly_core.inside_area(geo, None, None) == (False, "sin ubicación") and assembly_core.inside_area({**geo, "enabled": False}, None, None) == (True, "")
    assert assembly_core.clean_polygon([[1, 2], [1, 2], [3, 4]]) == [] and assembly_core.clean_polygon([[1, 2], ["x", 1], [3, 4], [5, 6], [99, 0]]) == [[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]]
    assert len(assembly_core.clean_polygon([[i / 1000, i / 1000] for i in range(80)])) == assembly_core.MAX_POLYGON
    circle = {"enabled": True, "lat": 4.0, "lng": -74.0, "radius_m": 100, "polygon": []}
    assert assembly_core.inside_area(circle, 4.0005, -74.0)[0] and not assembly_core.inside_area(circle, 4.01, -74.0)[0]              # sin dibujo sigue valiendo el círculo


# ------------------------------------------------------------------ escarapela digital
def test_digital_badge_offers_the_bingo_card_and_the_vote(client, factory, db):
    from app.models import AssemblyVoter, BingoCard, EventAttendee
    ev = factory.event("en_proceso")
    ev.digital_badge_enabled = True
    factory.person(ev, "1001")
    factory.person(ev, "1002")
    for uid, tok in (("1001", "DIG-CIERRE-1"), ("1002", "DIG-CIERRE-2")):
        db.query(EventAttendee).filter_by(event_id=ev.id, user_id=uid).update({"digital_token": tok})
    db.add(BingoCard(event_id=ev.id, number=1, kind="virtual", cells_json="0", user_id="1001", token="carton-secreto"))
    db.add(BingoCard(event_id=ev.id, number=2, kind="printed", cells_json="0", user_id="1002"))                                    # un cartón impreso no tiene enlace
    db.add(AssemblyVoter(event_id=ev.id, user_id="1001", name="Ana", token="voto-secreto"))
    db.commit()
    mods = client.get("/b/DIG-CIERRE-1/data").json()["modules"]
    assert mods == [{"key": "bingo", "label": "Mi cartón de bingo", "url": "/bingo/c/carton-secreto"}, {"key": "asamblea", "label": "Votar en la asamblea", "url": "/asamblea/v/voto-secreto"}]
    assert client.get("/b/DIG-CIERRE-2/data").json()["modules"] == []
    assert "showModules(modules)" in read("templates", "digital_badge.html")


# ------------------------------------------------------------------ polla
def test_login_code_is_stateless_short_lived_and_tied_to_the_personal_link():
    key, now = b"k" * 32, 1_800_000_000.0
    code = pool_core.login_code(key, "enlace-ana", pool_core.code_window(now))
    assert len(code) == 6 and code.isdigit() and pool_core.code_matches(key, "enlace-ana", code, now) and pool_core.code_matches(key, "enlace-ana", f" {code[:3]} {code[3:]} ", now)
    assert pool_core.code_matches(key, "enlace-ana", code, now + pool_core.CODE_MINUTES * 60)                                         # la ventana anterior todavía vale
    assert not pool_core.code_matches(key, "enlace-ana", code, now + 2 * pool_core.CODE_MINUTES * 60)
    assert not pool_core.code_matches(key, "enlace-beto", code, now) and not pool_core.code_matches(b"x" * 32, "enlace-ana", code, now)
    assert not pool_core.code_matches(key, "enlace-ana", "", now) and not pool_core.code_matches(key, "enlace-ana", "12345", now)


def test_participant_enters_with_a_code_sent_by_mail(client, factory, db, monkeypatch):
    from app import pool_mail
    from app.models import PoolParticipant
    from tests.test_polla_fase7 import _join, _pool
    sent = []
    monkeypatch.setattr(pool_mail, "send_mail", lambda to, subject, text, html=None: sent.append((to, subject, text)) or {"sent": True})
    pool, api, token = _pool(client, factory)
    client.post("/logout")
    ana = _join(client, token, "Ana Gómez", "1020304050", "ana@example.com")
    sent.clear()
    same = {"message": client.post(f"/polla/{token}/login-code", json={"email": "nadie@example.com"}).json()["message"]}
    assert sent == [] and client.post(f"/polla/{token}/login-code", json={"email": "ANA@example.com"}).json() == same               # no revela quién está inscrito
    row = db.query(PoolParticipant).filter_by(name="Ana Gómez").one()
    code = pool_core.login_code(pool_mail.secret(), row.token, pool_core.code_window(time.time()))
    assert len(sent) == 1 and sent[0][0] == "ana@example.com" and "código" in sent[0][1] and (code in sent[0][2] or pool_core.code_matches(pool_mail.secret(), row.token, "".join(ch for ch in sent[0][2] if ch.isdigit())[:6], time.time()))
    assert '{"participant_id": p.id, "window": window}' in read("app", "routers", "pools.py")                                         # ni el correo ni el código quedan escritos en la cola
    wrong = "000000" if code != "000000" else "111111"
    assert client.post(f"/polla/{token}/login", json={"email": "ana@example.com", "code": wrong}).status_code == 400
    assert client.post(f"/polla/{token}/login", json={"email": "otra@example.com", "code": code}).status_code == 400
    ok = client.post(f"/polla/{token}/login", json={"email": "ana@example.com", "code": code})
    assert ok.status_code == 200 and ok.json()["url"].endswith(f"/polla/p/{ana}") and ok.json()["name"] == "Ana Gómez"
    for _ in range(12):
        last = client.post(f"/polla/{token}/login", json={"email": "ana@example.com", "code": wrong})
    assert last.status_code == 429 and client.post(f"/polla/{token}/login", json={"email": "ana@example.com", "code": code}).status_code == 429      # tras muchos intentos ni el bueno entra
    mail = pool_mail.render_code("Polla", "Ana", "123456")
    assert "123456" in mail["text"] and "123456" in mail["html"]
    page, js = read("templates", "polla_publica.html"), read("static", "js", "polla-publica.js")
    assert 'id="ppLogin"' in page and 'id="ppCode"' in page and "login-code" in js and "setInterval" not in js


def test_wompi_notice_marks_the_pool_fee_paid_only_when_everything_matches(client, factory, db, monkeypatch):
    from app.models import PoolParticipant
    from app.routers import pools
    from tests.test_polla_fase7 import _join, _pool
    monkeypatch.setenv("WOMPI_PUBLIC_KEY", "pub_test_abc123")
    monkeypatch.setenv("WOMPI_INTEGRITY_SECRET", "test_integrity_secret")
    pool, api, token = _pool(client, factory, fee_enabled=True, fee_amount=20000)
    ana = _join(client, token, "Ana Gómez", "1020304050")
    assert client.get(f"/polla/p/{ana}/state").json()["checkout"]["available"]                                                       # al pedir el pago nace la referencia
    row = db.query(PoolParticipant).filter_by(name="Ana Gómez").one()
    ref = row.pay_ref
    assert ref.startswith("POLLA")
    txn = {"reference": ref, "amount_in_cents": 2000000, "currency": "COP", "status": "APPROVED", "id": "t1"}
    for bad in ({**txn, "amount_in_cents": 100}, {**txn, "currency": "USD"}, {**txn, "status": "DECLINED"}, {**txn, "reference": "POLLA0P0Xnada"}):
        pools.apply_wompi_event(db, bad, None, "test")
    assert pools.apply_wompi_event(db, txn, 999, "test")["ignored"] == "cuenta distinta a la del pago"
    db.refresh(row)
    assert row.paid is False
    assert pools.apply_wompi_event(db, txn, None, "test") == {"ok": True}
    db.refresh(row)
    assert row.paid is True and row.paid_at is not None and client.get(f"/polla/p/{ana}/state").json()["me"]["paid"] is True
    hook = read("app", "routers", "form_payments.py")
    assert 'startswith("POLLA")' in hook and "pools.apply_wompi_event(db, txn" in hook and hook.index("env is False") < hook.index('startswith("POLLA")')      # siempre después de comprobar la firma


# ------------------------------------------------------------------ consumo medido por evento
def test_meter_counts_only_event_routes_and_never_raises():
    usage_meter.take()
    assert [usage_meter.event_of(p) for p in ("/api/events/7/attendees", "/api/accounting/events/12/x", "/kiosk/3", "/kiosk/3/registro")] == [7, 12, 3, 3]
    assert [usage_meter.event_of(p) for p in ("/api/eventos", "/bingo/abc", "/api/events/x/1", "/static/js/a.js", "/", "")] == [None] * 6
    usage_meter.add(7, requests=1, ms=20.5)
    usage_meter.add(7, requests=1, ms=10, faces=1)
    usage_meter.add(None, requests=1)
    usage_meter.add("no-es-numero", requests=1)
    got = usage_meter.take()
    assert list(got.values()) == [[2, 30.5, 1]] and usage_meter.take() == {}
    src = read("app", "usage_meter.py")
    assert "PYTEST_CURRENT_TEST" in src and "FLUSH_SECONDS = 300" in src and "usage_meter.maybe_flush()" in read("app", "main.py") and "usage_meter.add(event.id, faces=1)" in read("app", "faces.py")


def test_measured_usage_is_saved_added_and_drives_the_variable_cost_split(client, factory, db):
    from app import infra_costs as ic
    a = factory.event("finalizado", start_date=date(2026, 11, 10), end_date=date(2026, 11, 10))
    b = factory.event("finalizado", start_date=date(2026, 11, 20), end_date=date(2026, 11, 20))
    assert usage_meter.by_event_month(db, "2026-11", "2026-11") == {}
    assert usage_meter.save(db, {(a.id, "2026-11-10"): [10, 30000.0, 2], (b.id, "2026-11-20"): [5, 10000.0, 0], (999999, "2026-11-20"): [1, 5000.0, 0]}) == 2      # un evento que no existe se salta
    usage_meter.save(db, {(a.id, "2026-11-10"): [1, 30000.0, 0]})
    assert usage_meter.by_event_month(db, "2026-11", "2026-11") == {(a.id, "2026-11"): 60, (b.id, "2026-11"): 10} and usage_meter.by_event_month(db, "2026-12", "2026-12") == {}
    costs = [{"month": "2026-11", "kind": "variable", "amount_cop": Decimal("70000")}, {"month": "2026-10", "kind": "variable", "amount_cop": Decimal("1000")}]
    activity = {(a.id, "2026-11"): 1, (b.id, "2026-11"): 99, (a.id, "2026-10"): 1, (b.id, "2026-10"): 3}
    out = ic.allocate(costs, activity, {}, "auto", usage_meter.by_event_month(db, "2026-10", "2026-11"))
    assert out["by_month"]["2026-11"] == {a.id: Decimal("60000.00"), b.id: Decimal("10000.00")}                                    # noviembre tiene medición: manda el consumo, no los ingresos
    assert out["by_month"]["2026-10"] == {a.id: Decimal("250.00"), b.id: Decimal("750.00")} and out["events"][a.id]["usage_s"] == 60      # octubre no: sigue por actividad
    assert ic.allocate(costs, activity, {}, "auto") == ic.allocate(costs, activity, {}, "auto", {})                                 # sin medición nada cambia


# ------------------------------------------------------------------ bingo del servidor local
def test_cloud_keeps_finished_bingo_games_from_a_local_server_once(client, factory, db):
    from app import node_extra
    from app.models import BingoGame
    ev = factory.event("en_proceso")
    order = list(range(75, 0, -1))
    game = BingoGame(event_id=ev.id, label="Juego 1", pattern="line", mode="all", is_random=True, order_json=json.dumps(order), status="finished", final_count=31, cards_count=40,
                     winners_json=json.dumps([{"card": 7, "name": "Ana"}]), started_at=usage_meter.utcnow().replace(microsecond=0) - timedelta(minutes=9),
                     finished_at=usage_meter.utcnow().replace(microsecond=0))
    row = node_extra.bingo_row(game)
    assert "bingo" in node_extra.SECTIONS and node_extra.count({"bingo": [row]}) == 1
    bad = [{**row, "order_json": "[1,2,3]"}, {**row, "started_at": None}, {**row, "final_count": 99}, {**row, "winners_json": "{no"}, None]
    assert node_extra.apply_bingo(db, ev, bad) == 0 and node_extra.apply_bingo(db, ev, [row]) == 1
    db.commit()
    assert node_extra.apply_bingo(db, ev, [row]) == 0                                                                                # repetir el lote no duplica
    saved = db.query(BingoGame).filter_by(event_id=ev.id).one()
    assert (saved.status, saved.final_count, saved.cards_count, saved.label) == ("finished", 31, 40, "Juego 1") and json.loads(saved.winners_json) == [{"card": 7, "name": "Ana"}]
    sync = read("app", "node_sync.py")
    assert "_bingo_query" in sync and 'BingoGame.status == "finished"' in sync and "event.sync_bingo_at = max(" in sync and "sync_bingo_at = Column(DateTime" in read("app", "models.py")


# ------------------------------------------------------------------ digitadores sin doble conteo
def test_legalization_staff_item_is_not_added_twice_when_the_event_has_shifts(client, factory, db):
    from app.models import EventExpense, EventLegalization
    from tests.test_gastos_gerencia_fase4 import _setup, login
    coord, ev, dig = _setup(client, factory, db)
    other = factory.event("finalizado", start_date=date(2026, 12, 2), end_date=date(2026, 12, 2))
    for e in (ev, other):
        db.add(EventLegalization(event_id=e.id, status="aprobada"))
        db.add(EventExpense(event_id=e.id, category="Taxis", responsible="coord", amount=50000, kind="taxi_ciudad"))
        db.add(EventExpense(event_id=e.id, category="Digitadores(as)", responsible="coord", amount=80000, kind="digitador"))
    db.commit()
    login(client, "conta")
    full = client.get("/api/accounting/shift-types").json()["types"][0]
    client.put(f"/api/accounting/shift-types/{full['id']}", json={"amount": "80000"})
    client.post("/logout")
    login(client, "coord")
    ev.status = "en_proceso"
    db.commit()
    assert client.put(f"/api/events/{ev.id}/staff-shifts", json={"staff_id": dig.id, "day": "2026-12-01", "shift_type_id": full["id"]}).status_code == 200
    client.post("/logout")
    login(client, "conta")
    rows = {r["id"]: r for r in client.get("/api/accounting/management?desde=2026-11-01&hasta=2026-12-31").json()["events"]}
    assert (rows[ev.id]["staff"], rows[ev.id]["legalizations"], rows[ev.id]["leg_staff_skipped"]) == (80000.0, 50000.0, 80000.0)      # con jornadas: el rubro de la legalización no se suma
    assert (rows[other.id]["staff"], rows[other.id]["legalizations"], rows[other.id]["leg_staff_skipped"]) == (0.0, 130000.0, 0.0)    # sin jornadas: la legalización es el único registro y cuenta completa
    assert "leg_staff_skipped" in read("static", "js", "contabilidad.js")


def test_migration_is_additive_and_new_public_routes_are_listed():
    mig = read("alembic", "versions", "0181_consumo_y_bingo_sync.py")
    assert 'revision = "0181_consumo_y_bingo_sync"' in mig and 'down_revision = "0180_polla"' in mig and len("0181_consumo_y_bingo_sync") <= 32
    assert "event_usage_daily" in mig and "sync_bingo_at" in mig and "SET " not in mig.split('"""', 2)[2]
    sec = read("tests", "test_seguridad_2026-11-22.py")
    assert '"/polla/{token}/login-code"' in sec and '"/polla/{token}/login"' in sec
    from app import jobs
    assert "pool_code_mail" in jobs.GENERAL_KINDS and jobs.HANDLER_MODULES["pool_code_mail"] == "app.pool_mail"


# ------------------------------------------------------------------ misma forma de usar que el resto de la app (3-dic-2026)
def test_new_screens_use_the_common_tabs_and_the_single_save_bar():
    """Bingo, Asamblea, Pollas y Contabilidad usan el motor común (static/js/params-save.js): pestañas que recuerdan la última y UNA barra «Guardar cambios» por pantalla."""
    for tpl, key, js, psave in (("kiosk_bingo.html", "bingo", "bingo.js", "bingo"), ("kiosk_asamblea.html", "asamblea", "asamblea.js", "asamblea"), ("pollas.html", "pollas", "pollas.js", "polla"),
                                ("contabilidad.html", "contabilidad", "contabilidad.js", None)):
        page, code = read("templates", tpl), read("static", "js", js)
        assert f'id="paramsRoot" data-tabs-key="{key}"' in page and '{% include "_gw_savebar.html" %}' in page and "js/params-save.js" in page, tpl
        assert page.index("path='js/params-save.js'") < page.index(f"path='js/{js}'") and 'aria-orientation="vertical"' in page, tpl          # el motor se carga antes que la pantalla
        assert "Guardar ajustes" not in page and "gw:tabshow" in code and "t.setAttribute('aria-selected'" not in code, tpl          # ni botón propio de guardar ni pestañas propias
        if psave:
            assert f'data-psave="{psave}"' in page and f"GWParams.register({{ key: '{psave}'" in code and "$('paramsSaveBtn').click()" in code, tpl
    assert "GWParams.markDirty('asamblea')" in read("static", "js", "asamblea.js") and "GWParams.hasDirty()" in read("static", "js", "pollas.js")


def test_setup_quiz_covers_bingo_and_assembly():
    from app import setup_quiz as sq
    assert ("actividades", "Bingo y asamblea") in sq.SECTIONS and {"bingo", "bingocarton", "asamblea", "asambleaarea"} <= set(sq.BY_ID)
    assert not sq.visible("bingocarton", {"bingo": "no"}) and sq.visible("bingocarton", {"bingo": "si"}) and not sq.visible("asambleaarea", {})
    ans = {"bingo": "si", "bingocarton": "virtual", "asamblea": "si", "asambleaarea": "si"}
    acts = {a["id"]: a for a in sq.actions(ans, {}, 7)}
    assert set(acts) == {"bingo_cards", "assembly_voters", "assembly_questions", "assembly_area"} and not any(a["done"] for a in acts.values())
    assert acts["bingo_cards"]["link"] == "/kiosk/7/bingo" and acts["assembly_area"]["link"] == "/kiosk/7/asamblea" and acts["bingo_cards"]["target"] == "qzActivitiesItem"
    done = {a["id"]: a["done"] for a in sq.actions(ans, {"bingo_cards": 5, "assembly_voters": 3, "assembly_questions": 1, "assembly_geo": True}, 7)}
    assert all(done.values())
    assert "bingo_cards" not in {a["id"] for a in sq.actions({**ans, "bingocarton": "comprado"}, {}, 7)}                           # con cartones comprados no hay nada que generar
    assert sq.actions({"bingo": "no", "asamblea": "no"}, {}, 7) == [] and 'id="qzActivitiesItem"' in read("templates", "kiosk_parametros.html")


def test_quiz_state_counts_bingo_and_assembly_and_pool_event_is_chosen_from_a_list(client, factory, db):
    from app import setup_quiz as sq
    from app.models import AssemblyConfig, AssemblyVoter, BingoCard
    from tests.conftest import login
    coord = factory.staff("coordinador", "coord")
    ev = factory.event("en_proceso", coordinator=coord)
    st = sq.collect_state(db, ev)
    assert (st["bingo_cards"], st["assembly_voters"], st["assembly_questions"], st["assembly_geo"]) == (0, 0, 0, False)
    db.add(BingoCard(event_id=ev.id, number=1, kind="printed", cells_json="0"))
    db.add(AssemblyVoter(event_id=ev.id, user_id="1001", name="Ana", token="tok-quiz"))
    db.add(AssemblyConfig(event_id=ev.id, settings_json=json.dumps({"geo": {"enabled": True, "lat": 4.6, "lng": -74.0}})))
    db.commit()
    st = sq.collect_state(db, ev)
    assert (st["bingo_cards"], st["assembly_voters"], st["assembly_geo"]) == (1, 1, True) and sq.state_flags(st)["bingo_cards"] is True
    login(client, "coord")
    opts = client.get("/api/pools/event-options")
    assert opts.status_code == 200 and {"id": ev.id, "name": ev.name} in opts.json()["events"]
    page = read("templates", "pollas.html")
    assert '<select class="gw-select" id="plEvent">' in page and "/kiosk/NÚMERO" not in read("static", "js", "pollas.js")
