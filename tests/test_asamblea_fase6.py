"""docs/30 · fase 6 (3-dic-2026): asamblea. Reglas puras (app/assembly_core.py: quórum, mayorías, área delimitada), API del operador, voto por enlace personal con poderes,
anulación por ubicación y pantallas públicas sin cédulas."""
import io
import json
import re
from pathlib import Path

import pytest

from app import assembly_core as core

ROOT = Path(__file__).resolve().parent.parent
YN = [{"id": k, "text": t} for k, t in core.YES_NO]


def read(*parts):
    return ROOT.joinpath(*parts).read_text(encoding="utf8")


# ------------------------------------------------------------------ reglas puras
def test_majorities_count_weight_and_annulled_votes_never_count():
    votes = [{"options": ["yes"], "weight": "30.5", "status": "valid"}, {"options": ["no"], "weight": 20, "status": "valid"}, {"options": ["abstain"], "weight": 10, "status": "valid"},
             {"options": ["no"], "weight": 50, "status": "annulled"}]
    simple = core.tally(kind="yes_no", options=YN, votes=votes, majority="simple", total_weight=100, present_weight=70)
    assert simple["approved"] is True and simple["decision"] == "Aprobada" and simple["annulled"] == 1 and simple["cast_votes"] == 3 and simple["base_weight"] == 50.5
    assert core.tally(kind="yes_no", options=YN, votes=votes, majority="absolute", total_weight=100, present_weight=70)["approved"] is False       # 30,5 no pasa de la mitad de 70
    assert core.tally(kind="yes_no", options=YN, votes=votes, majority="absolute", total_weight=100, present_weight=60)["approved"] is True
    assert core.tally(kind="yes_no", options=YN, votes=votes, majority="qualified", majority_percent=30, total_weight=100, present_weight=70)["approved"] is True
    assert core.tally(kind="yes_no", options=YN, votes=votes, majority="qualified", majority_percent=70, total_weight=100, present_weight=70)["approved"] is False
    tie = core.tally(kind="yes_no", options=YN, votes=[{"options": ["yes"], "weight": 5, "status": "valid"}, {"options": ["no"], "weight": 5, "status": "valid"}])
    assert tie["approved"] is False and tie["decision"] == "Empate"
    opts = [{"id": "o1", "text": "Rojo"}, {"id": "o2", "text": "Azul"}]
    many = core.tally(kind="multiple", options=opts, votes=[{"options": ["o1", "o2"], "weight": 3, "status": "valid"}, {"options": ["o2"], "weight": 2, "status": "valid"}])
    assert many["winner"] == "o2" and many["decision"] == "Gana: Azul" and [o["weight"] for o in many["options"]] == [3.0, 5.0]
    assert core.tally(kind="single", options=opts, votes=[])["decision"] == "Sin votos"


def test_quorum_and_delimited_area():
    assert core.quorum(total_weight=100, present_weight=50, total_people=10, present_people=6)["reached"] is False                # exactamente la mitad no basta
    assert core.quorum(total_weight=100, present_weight=50.01, total_people=10, present_people=6)["reached"] is True
    assert core.quorum(total_weight=100, present_weight=10, total_people=10, present_people=6, basis="people")["reached"] is True
    geo = {"enabled": True, "lat": 4.65, "lng": -74.05, "radius_m": 80}
    assert core.inside_area({"enabled": False}, None, None) == (True, "")
    assert core.inside_area(geo, None, None) == (False, "sin ubicación")
    assert core.inside_area(geo, 4.6503, -74.05)[0] is True                                                                      # ~33 m
    ok, why = core.inside_area(geo, 4.66, -74.05)
    assert ok is False and why.startswith("fuera del área")
    assert core.inside_area(geo, 4.651, -74.05, accuracy=40)[0] is True and core.inside_area(geo, 4.651, -74.05, accuracy=5)[0] is False   # 111 m: entra solo con la imprecisión del GPS
    assert core.inside_area(geo, 4.66, -74.05, accuracy=5000)[0] is False                                                         # la imprecisión concedida tiene tope


# ------------------------------------------------------------------ API
@pytest.fixture(autouse=True)
def _clean_public_copies():
    from app.routers import assembly
    for box in (assembly._SNAP, assembly._TOKENS, assembly._MINE):
        box.clear()
    yield
    for box in (assembly._SNAP, assembly._TOKENS, assembly._MINE):
        box.clear()


def _setup(client, factory, db, present=("1000", "1001", "1002")):
    from tests.conftest import login
    coord = factory.staff("coordinador", "coord")
    ev = factory.event("en_proceso", coordinator=coord)
    for i in range(5):
        factory.person(ev, str(1000 + i), first_name=f"Persona{i}", last_name="Prueba", registered=str(1000 + i) in present)
    factory.person(ev, "PRUEBA", first_name="Persona", last_name="De prueba", registered=True)
    login(client, "coord")
    api = f"/api/events/{ev.id}/assembly"
    d = client.post(f"{api}/voters/sync").json()
    assert d["created"] == 5 and d["total"] == 5                                                                                # la persona de prueba no vota
    return ev, api, {v["name"]: v for v in d["voters"]}


def _token(v):
    return v["url"].rsplit("/asamblea/v/", 1)[1]


def test_voters_weights_presence_proxies_and_cap(client, factory, db):
    ev, api, who = _setup(client, factory, db)
    p0, p1, p3, p4 = who["Persona0 Prueba"], who["Persona1 Prueba"], who["Persona3 Prueba"], who["Persona4 Prueba"]
    assert p0["presence"] == "present" and p3["presence"] == "absent" and p0["weight"] == 1 and "/asamblea/v/" in p0["url"] and "1000" not in p0["url"]
    client.put(f"{api}/voters/{p0['id']}", json={"unit": "Apto 101", "weight": "12,5", "extra_weight": "2"})
    q = client.get(api).json()["quorum"]
    assert q["total_weight"] == 18.5 and q["present_weight"] == 16.5 and q["present_people"] == 3 and q["reached"] is True
    assert client.put(f"{api}/voters/{p0['id']}", json={"weight": "abc"}).status_code == 400
    client.put(f"{api}/settings", json={"max_proxies": 1})
    assert client.post(f"{api}/voters/{p3['id']}/proxy", data={"holder_id": str(p3["id"])}).status_code == 400                    # a sí mismo
    r = client.post(f"{api}/voters/{p3['id']}/proxy", data={"holder_id": str(p0["id"])}, files={"file": ("poder.pdf", b"%PDF-1.4 x", "application/pdf")})
    assert r.status_code == 200
    rows = {v["name"]: v for v in r.json()["voters"]}
    assert rows["Persona3 Prueba"]["presence"] == "proxy" and rows["Persona3 Prueba"]["proxy_has_file"] and rows["Persona0 Prueba"]["represents"] == 1
    assert r.json()["quorum"]["by_proxy_people"] == 1 and r.json()["quorum"]["present_people"] == 4
    assert client.post(f"{api}/voters/{p4['id']}/proxy", data={"holder_id": str(p0["id"])}).status_code == 400                    # tope de poderes = 1
    assert client.post(f"{api}/voters/{p0['id']}/proxy", data={"holder_id": str(p1["id"])}).status_code == 400                    # quien lleva poderes no da el suyo
    assert client.post(f"{api}/voters/{p4['id']}/proxy", data={"holder_id": str(p3["id"])}).status_code == 400                    # sin cadenas
    assert client.get(f"{api}/voters/{p3['id']}/proxy-file").status_code == 200
    assert client.delete(f"{api}/voters/{p3['id']}/proxy").json()["quorum"]["by_proxy_people"] == 0


def test_excel_import_sets_units_and_coefficients(client, factory, db):
    from openpyxl import Workbook
    ev, api, who = _setup(client, factory, db)
    wb = Workbook()
    ws = wb.active
    ws.append(["Cédula", "Unidad", "Coeficiente"])
    ws.append([1000, "Apto 101", 12.5])
    ws.append(["1001", "Apto 102", "7,25"])
    ws.append(["9999", "No existe", 1])
    buf = io.BytesIO()
    wb.save(buf)
    r = client.post(f"{api}/voters/import", files={"file": ("coef.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert r.status_code == 200, r.text
    d = r.json()
    rows = {v["name"]: v for v in d["voters"]}
    assert d["not_in_event"] == 1 and rows["Persona0 Prueba"]["unit"] == "Apto 101" and rows["Persona0 Prueba"]["weight"] == 12.5 and rows["Persona1 Prueba"]["weight"] == 7.25
    assert client.post(f"{api}/voters/import", files={"file": ("x.xlsx", b"no es excel", "application/octet-stream")}).status_code == 400


def test_question_lifecycle_phone_votes_proxy_votes_and_frozen_result(client, factory, db):
    from app.models import AssemblyVote
    ev, api, who = _setup(client, factory, db)
    p0, p1, p2, p3 = (who[f"Persona{i} Prueba"] for i in range(4))
    client.put(f"{api}/voters/{p0['id']}", json={"weight": "10"})
    client.post(f"{api}/voters/{p3['id']}/proxy", data={"holder_id": str(p0["id"])})
    assert client.post(f"{api}/questions", json={"text": ""}).status_code == 400
    d = client.post(f"{api}/questions", json={"text": "¿Aprueba el presupuesto?", "kind": "yes_no", "majority": "simple"}).json()
    q = d["questions"][0]
    assert q["status"] == "draft" and [o["id"] for o in q["options"]] == ["yes", "no", "abstain"]
    t0, t1, t2, t3 = _token(p0), _token(p1), _token(p2), _token(p3)
    assert client.post(f"/asamblea/v/{t1}/vote", json={"question_id": q["id"], "options": ["yes"]}).status_code == 400            # todavía no está abierta
    client.post(f"{api}/questions/{q['id']}/open")
    assert client.put(f"{api}/questions/{q['id']}", json={"text": "otra"}).status_code == 400                                     # abierta: ya no se edita
    page = client.get(f"/asamblea/v/{t0}")
    assert page.status_code == 200 and "js/asamblea-voto.js" in page.text
    mine = client.get(f"/asamblea/v/{t0}/state").json()
    assert mine["me"]["weight"] == 10 and [r["name"] for r in mine["me"]["represents"]] == ["Persona3 Prueba"] and mine["me"]["voted"] == [] and "1000" not in json.dumps(mine)
    r = client.post(f"/asamblea/v/{t0}/vote", json={"question_id": q["id"], "options": ["yes"]}).json()
    assert r["cast"] == {"own": True, "proxies": 1, "annulled": False} and r["me"]["voted"] == [q["id"]] and "por poder" in r["message"]
    assert client.post(f"/asamblea/v/{t0}/vote", json={"question_id": q["id"], "options": ["no"]}).status_code == 409              # un voto por persona y pregunta
    assert client.post(f"/asamblea/v/{t3}/vote", json={"question_id": q["id"], "options": ["no"]}).status_code in (400, 409)       # su apoderado ya votó por él
    assert client.post(f"/asamblea/v/{t1}/vote", json={"question_id": q["id"], "options": ["yes", "no"]}).status_code == 400
    assert client.post(f"/asamblea/v/{t1}/vote", json={"question_id": q["id"], "options": ["inventada"]}).status_code == 400
    client.post(f"/asamblea/v/{t1}/vote", json={"question_id": q["id"], "options": ["no"]})
    live = client.get(api).json()["questions"][0]
    assert live["participation"]["votes"] == 3 and live["by_proxy"] == 1 and {o["id"]: o["weight"] for o in live["result"]["options"]} == {"yes": 11.0, "no": 1.0, "abstain": 0.0}
    done = client.post(f"{api}/questions/{q['id']}/close").json()["questions"][0]
    assert done["status"] == "closed" and done["result"]["approved"] is True and done["result"]["decision"] == "Aprobada"
    assert client.post(f"/asamblea/v/{t2}/vote", json={"question_id": q["id"], "options": ["no"]}).status_code == 400              # cerrada
    client.put(f"{api}/voters/{p0['id']}", json={"weight": "1"})                                                                 # cambiar el peso después NO mueve el resultado cerrado
    again = client.get(api).json()["questions"][0]
    assert again["result"]["options"][0]["weight"] == 11.0
    votes = db.query(AssemblyVote).order_by(AssemblyVote.id).all()
    assert [(v.via, float(v.weight)) for v in votes] == [("phone", 10.0), ("proxy", 1.0), ("phone", 1.0)] and votes[1].cast_by_voter_id == p0["id"]
    assert client.delete(f"{api}/questions/{q['id']}").status_code == 400 and client.delete(f"{api}/voters/{p1['id']}").status_code == 400
    pdf = client.get(f"{api}/acta.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


def test_live_options_secret_question_operator_vote_and_reorder(client, factory, db):
    ev, api, who = _setup(client, factory, db)
    p0, p1, p2 = (who[f"Persona{i} Prueba"] for i in range(3))
    assert client.post(f"{api}/questions", json={"text": "Color", "kind": "single", "options": ["Rojo"]}).status_code == 400
    d = client.post(f"{api}/questions", json={"text": "¿Qué color?", "kind": "single", "options": ["Rojo", "Azul"], "secret": True}).json()
    d = client.post(f"{api}/questions", json={"text": "¿Varias?", "kind": "multiple", "options": ["A", "B", "C"], "majority": "qualified", "majority_percent": 60}).json()
    first, second = d["questions"]
    assert [q["id"] for q in client.post(f"{api}/questions/reorder", json={"ids": [second["id"], first["id"]]}).json()["questions"]] == [second["id"], first["id"]]
    client.post(f"{api}/questions/{first['id']}/open")
    live = client.post(f"{api}/questions/{first['id']}/options", json={"text": "Verde"}).json()                                    # opción agregada EN VIVO
    opts = next(q for q in live["questions"] if q["id"] == first["id"])["options"]
    assert [o["text"] for o in opts] == ["Rojo", "Azul", "Verde"]
    assert client.post(f"{api}/questions/{first['id']}/options", json={"text": "verde"}).status_code == 409
    client.post(f"/asamblea/v/{_token(p0)}/vote", json={"question_id": first["id"], "options": [opts[2]["id"]]})
    r = client.post(f"{api}/questions/{first['id']}/vote", json={"voter_id": p1["id"], "options": [opts[2]["id"]]})                # sin celular: lo digita el operador
    assert r.status_code == 200 and r.json()["cast"]["own"] is True
    assert next(q for q in r.json()["questions"] if q["id"] == first["id"])["by_operator"] == 1
    url = client.post(f"{api}/display-link").json()["url"]
    token = url.rsplit("/asamblea/", 1)[1]
    assert client.get(f"/asamblea/{token}").status_code == 200 and client.get("/asamblea/no-existe/state").status_code == 404
    pub = client.get(f"/asamblea/{token}/state").json()
    shown = pub["questions"]
    assert [q["id"] for q in shown] == [first["id"]] and shown[0]["result"] is None and shown[0]["participation"]["votes"] == 2    # secreta y abierta: no se ve cómo va; el borrador no sale
    assert pub["poll"] == 2 and "holders" not in pub and "1000" not in json.dumps(pub) and "Persona0" not in json.dumps(pub)
    client.post(f"{api}/questions/{first['id']}/close")
    from app.routers import assembly
    assembly._SNAP.clear()
    closed = client.get(f"/asamblea/{token}/state").json()["questions"][0]
    assert closed["result"]["winner"] == opts[2]["id"] and closed["result"]["decision"] == "Gana: Verde"


def test_delimited_area_annuls_votes_outside_or_without_location(client, factory, db):
    from app.models import AssemblyVote
    ev, api, who = _setup(client, factory, db)
    p0, p1, p2 = (who[f"Persona{i} Prueba"] for i in range(3))
    assert client.put(f"{api}/settings", json={"geo_enabled": True}).status_code == 400                                           # sin centro no se enciende
    s = client.put(f"{api}/settings", json={"geo_enabled": True, "geo_lat": 4.65, "geo_lng": -74.05, "geo_radius_m": 100}).json()["settings"]
    assert s["geo"] == {"enabled": True, "lat": 4.65, "lng": -74.05, "radius_m": 100, "polygon": []}
    q = client.post(f"{api}/questions", json={"text": "¿Sí?", "kind": "yes_no"}).json()["questions"][0]
    client.post(f"{api}/questions/{q['id']}/open")
    inside = client.post(f"/asamblea/v/{_token(p0)}/vote", json={"question_id": q["id"], "options": ["yes"], "lat": 4.6502, "lng": -74.05, "accuracy": 10}).json()
    far = client.post(f"/asamblea/v/{_token(p1)}/vote", json={"question_id": q["id"], "options": ["no"], "lat": 4.70, "lng": -74.05, "accuracy": 10}).json()
    blind = client.post(f"/asamblea/v/{_token(p2)}/vote", json={"question_id": q["id"], "options": ["no"]}).json()
    assert inside["cast"]["annulled"] is False and far["cast"]["annulled"] is True and blind["cast"]["annulled"] is True
    assert "ANULADO" in far["message"] and "fuera del área" in far["message"] and "no pudimos saber" in blind["message"]
    assert client.post(f"/asamblea/v/{_token(p1)}/vote", json={"question_id": q["id"], "options": ["no"], "lat": 4.6502, "lng": -74.05}).status_code == 409   # anulado es definitivo: no se repite
    res = client.post(f"{api}/questions/{q['id']}/close").json()["questions"][0]
    assert res["participation"]["annulled"] == 2 and res["result"]["cast_votes"] == 1 and res["result"]["approved"] is True
    rows = db.query(AssemblyVote).order_by(AssemblyVote.id).all()
    assert [v.status for v in rows] == ["valid", "annulled", "annulled"] and rows[1].annul_reason.startswith("fuera del área") and rows[2].annul_reason == "sin ubicación"


def test_links_by_mail_only_coordinators_and_visual_rules(client, factory, db):
    from app.models import Job, User
    from tests.conftest import login
    ev, api, who = _setup(client, factory, db)
    db.query(User).filter(User.id == "1000").update({"email": "ana@example.com"})
    db.commit()
    r = client.post(f"{api}/voters/send-links").json()
    assert r == {"queued": 1, "without_email": 4}
    jobs_rows = db.query(Job).filter(Job.kind == "assembly_link_mail").all()
    assert len(jobs_rows) == 1 and "1000" not in jobs_rows[0].payload_json and "ana@" not in jobs_rows[0].payload_json            # solo el id del votante
    assert client.post(f"{api}/voters/send-links").json()["queued"] == 1 and db.query(Job).filter(Job.kind == "assembly_link_mail").count() == 1   # el mismo día no se repite
    client.post("/logout")
    dig = factory.staff("digitador", "digi")
    factory.authorize(ev, dig)
    login(client, "digi")
    assert client.get(api).status_code == 403 and client.post(f"{api}/questions", json={"text": "x"}).status_code == 403
    for page in ("kiosk_asamblea.html", "asamblea_display.html", "asamblea_voto.html"):
        html = read("templates", page)
        assert not re.search(r"<script(?![^>]*\bsrc=)", html) and not re.search(r"\son[a-z]+=", html) and "style=" not in html, page
    css = read("static", "css", "gw-asamblea.css")
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css) and "rgb(" not in css
    js = read("static", "js", "asamblea.js") + read("static", "js", "asamblea-display.js") + read("static", "js", "asamblea-voto.js")
    assert "setInterval(" not in js and not re.search(r"\b(alert|confirm|prompt)\(", js.replace("showConfirm(", "").replace("showPrompt(", "")) and "document.hidden" in js
    assert '"/asamblea/"' in read("app", "appmode.py") and 'tile("/kiosk/%s/asamblea"' in read("templates", "kiosk_select.html")
    router = read("app", "routers", "assembly.py")
    assert "async def" not in router and '"assembly_link_mail": "app.assembly_mail"' in read("app", "jobs.py")
