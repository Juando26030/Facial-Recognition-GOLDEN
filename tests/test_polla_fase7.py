"""docs/30 · fase 7 (3-dic-2026): polla de pronósticos. Reglas puras (app/pool_core.py), API del personal, inscripción pública, pronósticos con cierre y comodín, tabla guardada,
cobro de la inscripción y cableado de las pantallas."""
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app import pool_core as core

ROOT = Path(__file__).resolve().parent.parent
P = core.DEFAULT_POINTS


def read(*parts):
    return ROOT.joinpath(*parts).read_text(encoding="utf8")


# ------------------------------------------------------------------ reglas puras
def test_points_for_scores_options_joker_and_phase_bonus():
    assert core.versus_points((2, 1), (2, 1), P) == (5, "exact") and core.versus_points((2, 1), (3, 2), P) == (3, "diff") and core.versus_points((2, 1), (4, 0), P) == (2, "winner")
    assert core.versus_points((2, 1), (1, 1), P) == (0, "") and core.versus_points((0, 0), (1, 1), P) == (3, "diff") and core.versus_points((1, 3), (0, 1), P) == (2, "winner")
    assert core.score(kind="versus", result={"home": 2, "away": 1}, guess={"home": 2, "away": 1}, points=P, joker=True) == {"points": 10, "hit": "exact"}
    assert core.score(kind="versus", result={"home": 2, "away": 1}, guess={"home": 2, "away": 1}, points={**P, "joker": False}, joker=True)["points"] == 5
    assert core.score(kind="trivia", result={"option": "o2"}, guess={"option": "o2"}, points=P, match_points=4) == {"points": 4, "hit": "option"}
    assert core.score(kind="options", result={"option": "o2"}, guess={"option": "o1"}, points=P, match_points=4)["points"] == 0
    assert core.score(kind="versus", result=None, guess={"home": 1, "away": 0}, points=P)["points"] == 0
    assert core.phase_bonus([True, True], 7) == 7 and core.phase_bonus([True, False], 7) == 0 and core.phase_bonus([], 7) == 0


def test_closing_time_and_table_order_with_tiebreaks():
    start, now = datetime(2026, 12, 10, 20, 0), datetime(2026, 12, 10, 19, 49)
    assert core.is_open(start, 10, now) and not core.is_open(start, 10, now + timedelta(minutes=1)) and not core.is_open(start, 10, now, has_result=True)
    assert core.is_open(None, 10, now) and not core.is_open(None, 10, now, has_result=True)
    rows = [{"id": 1, "points": 10, "exact": 1, "hits": 3, "joined": 2}, {"id": 2, "points": 10, "exact": 2, "hits": 3, "joined": 3}, {"id": 3, "points": 7, "exact": 0, "hits": 5, "joined": 1}]
    assert [(r["id"], r["place"]) for r in core.rank(rows)] == [(2, 1), (1, 2), (3, 3)]
    assert [r["id"] for r in core.rank(rows, ["first", "exact", "hits"])] == [1, 2, 3]
    same = core.rank([{"id": 1, "points": 5, "exact": 1, "hits": 1, "joined": 1}, {"id": 2, "points": 5, "exact": 1, "hits": 1, "joined": 1}])
    assert [r["place"] for r in same] == [1, 1]


# ------------------------------------------------------------------ API
@pytest.fixture(autouse=True)
def _clean_public_copies():
    from app.routers import pools
    pools._INFO.clear()
    pools._TOK.clear()
    yield
    pools._INFO.clear()
    pools._TOK.clear()


def _pool(client, factory, **settings):
    from tests.conftest import login
    factory.staff("coordinador", "coord")
    login(client, "coord")
    d = client.post("/api/pools", json={"name": "Polla del Mundial"}).json()
    d = client.put(f"/api/pools/{d['id']}", json={"status": "open", **settings}).json()
    return d, f"/api/pools/{d['id']}", d["url"].rsplit("/polla/", 1)[1]


def _join(client, token, name, doc, email=None, **extra):
    r = client.post(f"/polla/{token}/join", json={"name": name, "doc": doc, "email": email or f"{doc}@example.com", "accept": True, **extra})
    assert r.status_code == 200, r.text
    return r.json()["url"].rsplit("/polla/p/", 1)[1]


def test_full_flow_predictions_close_results_and_saved_table(client, factory, db):
    from app.models import PoolParticipant
    pool, api, token = _pool(client, factory)
    assert client.post("/api/pools", json={"name": ""}).status_code == 400
    d = client.post(f"{api}/phases", json={"name": "Grupos", "bonus_points": 4}).json()
    phase = d["phases"][0]["id"]
    soon = (datetime.utcnow() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
    assert client.post(f"{api}/matches", json={"kind": "versus", "home": "Colombia"}).status_code == 400
    client.post(f"{api}/matches", json={"kind": "versus", "home": "Colombia", "away": "Brasil", "phase_id": phase, "starts_at": soon})
    client.post(f"{api}/matches", json={"kind": "versus", "home": "Argentina", "away": "Chile", "phase_id": phase, "starts_at": soon})
    assert client.post(f"{api}/matches", json={"kind": "options", "title": "¿Campeón?", "options": ["Colombia"]}).status_code == 400
    d = client.post(f"{api}/matches", json={"kind": "options", "title": "¿Quién será el campeón?", "options": ["Colombia", "Brasil", "Argentina"], "points": 8}).json()
    m1, m2, m3 = sorted(d["matches"], key=lambda m: m["id"])
    assert m3["options"][0] == {"id": "o1", "text": "Colombia"} and m1["open"] and m3["open"]
    client.post("/logout")

    page = client.get(f"/polla/{token}")
    assert page.status_code == 200 and "js/polla-publica.js" in page.text and client.get("/polla/no-existe").status_code == 404
    info = client.get(f"/polla/{token}/info").json()
    assert info["name"] == "Polla del Mundial" and len(info["matches"]) == 3 and info["fee"]["enabled"] is False and info["table"] == []
    bad = {"name": "Ana Gómez", "doc": "1020304050", "email": "ana@example.com"}
    assert client.post(f"/polla/{token}/join", json=bad).status_code == 400                                                       # sin aceptar el tratamiento de datos
    assert client.post(f"/polla/{token}/join", json={**bad, "accept": True, "email": "no-es-correo"}).status_code == 400
    ana = _join(client, token, "Ana Gómez", "1020304050", "ana@example.com")
    beto = _join(client, token, "Beto Ruiz", "1099887766")
    assert client.post(f"/polla/{token}/join", json={**bad, "accept": True}).status_code == 409                                    # el mismo documento no se inscribe dos veces
    assert client.post(f"/polla/{token}/recover", json={"email": "nadie@example.com"}).json() == client.post(f"/polla/{token}/recover", json={"email": "ana@example.com"}).json()
    row = db.query(PoolParticipant).filter_by(name="Ana Gómez").one()
    raw = db.execute(__import__("sqlalchemy").text("SELECT doc_hash FROM pool_participants WHERE id = :i"), {"i": row.id}).scalar()
    assert row.doc_enc == "1020304050" and raw and "1020304050" not in raw

    assert client.get(f"/polla/p/{ana}").status_code == 200 and client.get("/polla/p/falso/state").status_code == 404
    put = lambda who, body: client.post(f"/polla/p/{who}/predict", json=body)          # noqa: E731
    assert put(ana, {"match_id": m1["id"], "home": 2, "away": 1, "joker": True}).status_code == 200
    assert put(ana, {"match_id": m2["id"], "home": 1, "away": 1}).status_code == 200
    assert put(ana, {"match_id": m3["id"], "option": "o1"}).status_code == 200
    assert put(ana, {"match_id": m3["id"], "option": "inventada"}).status_code == 400 and put(ana, {"match_id": m1["id"], "home": 2}).status_code == 400
    put(beto, {"match_id": m1["id"], "home": 0, "away": 3})
    put(beto, {"match_id": m2["id"], "home": 2, "away": 2, "joker": True})
    st = put(beto, {"match_id": m3["id"], "option": "o2"}).json()
    assert st["matches"][0]["mine"]["guess"] == {"home": 0, "away": 3} and all(m["others"] == [] for m in st["matches"])            # mientras está abierto, nadie ve lo de los demás
    moved = put(ana, {"match_id": m2["id"], "home": 1, "away": 1, "joker": True}).json()                                             # el comodín se mueve dentro de la fase
    assert [m["mine"]["joker"] for m in moved["matches"] if m["kind"] == "versus"] == [False, True]
    put(ana, {"match_id": m1["id"], "home": 2, "away": 1, "joker": True})

    from tests.conftest import login
    login(client, "coord")
    assert client.put(f"{api}/matches/{m1['id']}/result", json={"home": 2}).status_code == 400
    client.put(f"{api}/matches/{m1['id']}/result", json={"home": 2, "away": 1})          # Ana: exacto con comodín = 10 · Beto: 0
    client.put(f"{api}/matches/{m2['id']}/result", json={"home": 0, "away": 0})          # Ana 1-1: empate con la misma diferencia = 3 · Beto 2-2 con comodín = 6
    d = client.put(f"{api}/matches/{m3['id']}/result", json={"option": "o2"}).json()      # Beto acierta el campeón = 8
    table = {r["name"]: r for r in d["table"]}
    assert (table["Ana Gómez"]["points"], table["Beto Ruiz"]["points"]) == (10 + 3 + 4, 6 + 8)                                      # Ana acertó los dos resultados de la fase: bono 4
    assert table["Ana Gómez"]["place"] == 1 and table["Ana Gómez"]["exact"] == 1 and table["Beto Ruiz"]["hits"] == 2
    db.expire_all()
    assert db.query(PoolParticipant).filter_by(name="Ana Gómez").one().points == 17                                                # la tabla está GUARDADA
    d = client.put(f"{api}/matches/{m1['id']}/result", json={"home": 0, "away": 3}).json()                                           # corregir un resultado recalcula todo
    table = {r["name"]: r for r in d["table"]}
    assert (table["Ana Gómez"]["points"], table["Beto Ruiz"]["points"]) == (3, 5 + 6 + 8 + 4)
    d = client.put(api, json={"points_exact": 10}).json()                                                                           # cambiar las reglas también
    assert {r["name"]: r["points"] for r in d["table"]}["Beto Ruiz"] == 10 + 6 + 8 + 4
    client.post("/logout")
    assert put(ana, {"match_id": m1["id"], "home": 9, "away": 9}).status_code == 400                                                # con resultado ya no se cambia
    seen = client.get(f"/polla/p/{ana}/state").json()
    assert seen["me"]["points"] == 3 and seen["me"]["place"] == 2 and seen["matches"][0]["others"][0]["name"] == "Beto Ruiz" and "1099887766" not in json.dumps(seen)


def test_predictions_close_minutes_before_and_only_open_pools_take_them(client, factory, db):
    from app.models import PoolMatch
    pool, api, token = _pool(client, factory, close_minutes=30)
    d = client.post(f"{api}/matches", json={"kind": "versus", "home": "A", "away": "B", "starts_at": (datetime.utcnow() + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M")}).json()
    mid = d["matches"][0]["id"]
    ana = _join(client, token, "Ana Gómez", "1020304050")
    assert client.post(f"/polla/p/{ana}/predict", json={"match_id": mid, "home": 1, "away": 0}).status_code == 200
    db.query(PoolMatch).filter_by(id=mid).update({"starts_at": datetime.utcnow() + timedelta(minutes=20)})                           # faltan 20 min y cierra 30 antes
    db.commit()
    assert client.post(f"/polla/p/{ana}/predict", json={"match_id": mid, "home": 5, "away": 0}).status_code == 400
    client.put(api, json={"status": "closed"})
    assert client.post(f"/polla/{token}/join", json={"name": "Otro Más", "doc": "55555555", "email": "o@example.com", "accept": True}).status_code == 400
    client.put(api, json={"status": "draft"})
    from app.routers import pools
    pools._TOK.clear()
    assert client.get(f"/polla/{token}/info").status_code == 404 and client.get(f"/polla/p/{ana}/state").status_code == 404           # en borrador nadie de afuera la ve


def test_paid_pool_blocks_predictions_until_payment_and_subgroups(client, factory, db, monkeypatch):
    from app import wompi
    monkeypatch.setenv("WOMPI_PUBLIC_KEY", "pub_test_abc123")
    monkeypatch.setenv("WOMPI_INTEGRITY_SECRET", "test_integrity_secret")
    pool, api, token = _pool(client, factory, fee_enabled=True, fee_amount=20000)
    assert client.put(api, json={"fee_enabled": True, "fee_amount": 500}).status_code == 400
    code = client.post(f"{api}/groups", json={"name": "Ventas"}).json()["groups"][0]["code"]
    mid = client.post(f"{api}/matches", json={"kind": "versus", "home": "A", "away": "B"}).json()["matches"][0]["id"]
    assert client.post(f"/polla/{token}/join", json={"name": "Ana Gómez", "doc": "1020304050", "email": "a@example.com", "accept": True, "group_code": "NOEXISTE"}).status_code == 400
    ana = _join(client, token, "Ana Gómez", "1020304050", group_code=code.lower())
    beto = _join(client, token, "Beto Ruiz", "1099887766")
    st = client.get(f"/polla/p/{ana}/state").json()
    co = st["checkout"]
    assert st["me"]["paid"] is False and st["me"]["group"] == "Ventas" and co["available"] and co["amount"] == 20000 and co["test"] is True
    assert co["url"].startswith("https://checkout.wompi.co/p/?") and "amount-in-cents=2000000" in co["url"] and "signature%3Aintegrity=" in co["url"] and "pub_test_abc123" in co["url"]
    assert client.post(f"/polla/p/{ana}/predict", json={"match_id": mid, "home": 1, "away": 0}).status_code == 402
    asked = []
    monkeypatch.setattr(wompi, "reference_state", lambda cfg, ref: asked.append(ref) or "pending")
    r = client.post(f"/polla/p/{ana}/check-payment").json()
    assert r["payment_state"] == "pending" and r["me"]["paid"] is False and asked and asked[0].startswith(f"POLLA{pool['id']}P")
    monkeypatch.setattr(wompi, "reference_state", lambda cfg, ref: "approved")
    r = client.post(f"/polla/p/{ana}/check-payment").json()
    assert r["payment_state"] == "approved" and r["me"]["paid"] is True and r["checkout"] is None
    assert client.post(f"/polla/p/{ana}/predict", json={"match_id": mid, "home": 1, "away": 0}).status_code == 200
    d = client.get(api).json()
    people = {p["name"]: p for p in d["participants"]}
    assert people["Ana Gómez"]["paid"] and not people["Beto Ruiz"]["paid"] and [r["name"] for r in d["table"]] == ["Ana Gómez"]      # sin pagar no sale en la tabla
    d = client.put(f"{api}/participants/{people['Beto Ruiz']['id']}", json={"paid": True}).json()                                    # pagó en efectivo: lo marca el organizador
    assert len(d["table"]) == 2 and client.post(f"/polla/p/{beto}/predict", json={"match_id": mid, "home": 0, "away": 0}).status_code == 200
    assert [r["name"] for r in client.get(f"/polla/p/{ana}/state").json()["group_table"]] == ["Ana Gómez"]


def test_event_attendees_join_without_the_test_person_and_staff_only(client, factory, db):
    from app.models import Job
    from tests.conftest import login
    pool, api, token = _pool(client, factory)
    ev = factory.event("en_proceso")
    for i in range(3):
        factory.person(ev, str(2000 + i), first_name=f"Persona{i}", last_name="Prueba")
    factory.person(ev, "PRUEBA", first_name="Persona", last_name="De prueba")
    assert client.post(f"{api}/participants/from-event").status_code == 400                                                         # aún no está ligada a un evento
    client.put(api, json={"event_id": ev.id})
    d = client.post(f"{api}/participants/from-event").json()
    assert d["created"] == 3 and d["participants_total"] == 3 and client.post(f"{api}/participants/from-event").json()["created"] == 0
    assert "2000" not in json.dumps(d["participants"]) and all("/polla/p/" in p["url"] for p in d["participants"])
    assert client.post(f"{api}/participants/send-links").json() == {"queued": 0, "without_email": 3}
    assert db.query(Job).filter(Job.kind == "pool_link_mail").count() == 0
    assert client.delete(api).status_code == 200 and client.get(api).status_code == 404
    client.post("/logout")
    factory.staff("digitador", "digi")
    login(client, "digi")
    assert client.get("/api/pools").status_code == 403 and client.get("/pollas", follow_redirects=False).status_code == 302


def test_screens_follow_the_rules_and_are_closed_where_they_must():
    from app import event_only, external_scope, localmode
    for page in ("pollas.html", "polla_publica.html", "polla_participante.html"):
        html = read("templates", page)
        assert not re.search(r"<script(?![^>]*\bsrc=)", html) and not re.search(r"\son[a-z]+=", html) and "style=" not in html, page
    css = read("static", "css", "gw-pollas.css")
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css) and "rgb(" not in css
    js = read("static", "js", "pollas.js") + read("static", "js", "polla-publica.js") + read("static", "js", "polla-participante.js")
    assert "setInterval(" not in js and "setTimeout(" not in js and not re.search(r"\b(alert|confirm|prompt)\(", js.replace("showConfirm(", ""))      # sin sondeos de ningún tipo
    assert not event_only.api_allowed("GET", "/api/pools") and not event_only.page_allowed("/pollas") and external_scope.page_blocked("/pollas") and external_scope.api_blocked("/api/pools/3")
    assert localmode.is_cloud_only_page("GET", "/pollas") and '"/polla/"' in read("app", "appmode.py")
    assert "\n  pollas(e) {" in read("static", "js", "portal-escenas.js") and "\n  contabilidad(e) {" in read("static", "js", "portal-escenas.js")
    router = read("app", "routers", "pools.py")
    assert "async def" not in router and '"pool_link_mail": "app.pool_mail"' in read("app", "jobs.py") and "doc_enc = Column(EncryptedText" in read("app", "models.py")
