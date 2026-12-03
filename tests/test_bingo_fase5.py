"""docs/30 · fase 5 (3-dic-2026): bingo del evento. Motor puro (app/bingo_core.py: cartones, figuras, sorteo dirigido creíble), API del operador, pantallas públicas (nunca sale el orden
de las balotas ni la cédula) y voz opcional en la ruleta."""
import json
import random
import re
from datetime import timedelta
from pathlib import Path

import pytest

from app import bingo_core as core

ROOT = Path(__file__).resolve().parent.parent


def read(*parts):
    return ROOT.joinpath(*parts).read_text(encoding="utf8")


# ------------------------------------------------------------------ motor puro
def test_cards_are_valid_and_patterns_have_the_expected_shape():
    rng = random.Random(1)
    for _ in range(200):
        c = core.generate_card(rng)
        assert core.valid_card(c) and c[core.FREE] == 0
    assert len(core.PATTERNS["line"]["masks"]) == 12 and len(core.PATTERNS["full"]["masks"][0]) == 25 and core.PATTERNS["corners"]["masks"][0] == frozenset((0, 4, 20, 24))
    assert not core.valid_card([1] * 25) and core.call_text(17) == "I 17" and core.letter_of(75) == "O"
    with pytest.raises(ValueError):
        core.pattern_masks("custom", [12])                     # solo el centro libre no es una figura
    assert core.pattern_masks("custom", [0, 6, 12]) == [frozenset((0, 6, 12))]


@pytest.mark.parametrize("pattern", ["line", "corners", "x", "full"])
def test_directed_game_makes_the_chosen_card_win_alone_and_inside_the_natural_window(pattern):
    rng = random.Random(42)
    cards = {i: core.generate_card(rng) for i in range(1, 121)}
    masks = core.pattern_masks(pattern)
    early, typical, late = core.natural_window(cards, masks, rng, 120)
    assert 0 < early <= typical <= late <= 75
    for _ in range(8):
        winner = rng.choice(list(cards))
        order, at = core.directed_order(cards, masks, winner, rng)
        assert sorted(order) == list(range(1, 76))
        assert core.first_winners(cards, masks, order) == (at, [winner])          # nadie más completa antes ni en la misma balota
        assert early - 4 <= at <= late + 6                                         # nunca «demasiado pronto»


def test_identical_cards_cannot_be_separated_and_random_games_end_at_the_first_winner():
    rng = random.Random(3)
    a = core.generate_card(rng)
    with pytest.raises(core.Impossible):
        core.directed_order({1: a, 2: list(a)}, core.pattern_masks("full"), 1, rng)
    cards = {i: core.generate_card(rng) for i in range(1, 40)}
    order = core.random_order(rng)
    at, who = core.first_winners(cards, core.pattern_masks("line"), order)
    pos = core.positions(order[:at - 1])
    assert who and all(core.completion_index(core.card_needs(c, core.pattern_masks("line")), pos) is None for c in cards.values())


# ------------------------------------------------------------------ API
@pytest.fixture(autouse=True)
def _clean_public_copies():
    from app.routers import bingo
    bingo._SNAP.clear()
    bingo._TOKENS.clear()
    yield
    bingo._SNAP.clear()
    bingo._TOKENS.clear()


def _setup(client, factory, people=6):
    from tests.conftest import login
    coord = factory.staff("coordinador", "coord")
    ev = factory.event("en_proceso", coordinator=coord)
    for i in range(people):
        factory.person(ev, str(1000 + i), first_name=f"Persona{i}", last_name="Prueba")
    login(client, "coord")
    return ev, f"/api/events/{ev.id}/bingo"


def test_cards_virtual_printed_and_external(client, factory, db):
    from app.models import BingoCard
    ev, api = _setup(client, factory)
    d = client.post(f"{api}/cards/generate", json={"kind": "virtual", "target": "people"}).json()
    assert d["created"] == 6 and d["cards"] == {"total": 6, "assigned": 6, "virtual": 6, "printed": 0, "external": 0}
    assert client.post(f"{api}/cards/generate", json={"kind": "virtual", "target": "people"}).json()["created"] == 0          # nadie recibe dos del mismo tipo
    assert client.post(f"{api}/cards/generate", json={"kind": "printed", "target": "loose", "count": 5}).json()["created"] == 5
    pdf = client.get(f"{api}/cards.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    cards = db.query(BingoCard).filter_by(event_id=ev.id).all()
    assert len({c.cells_json for c in cards}) == 11 and all(core.valid_card([int(v) for v in c.cells_json.split(",")]) for c in cards)
    assert all((c.token is not None) == (c.kind == "virtual") for c in cards)
    listed = client.get(f"{api}/cards?q=Persona3").json()
    assert listed["total"] == 1 and "/bingo/c/" in listed["cards"][0]["url"] and "1003" not in json.dumps(listed)             # nunca la cédula
    # externos: apagados por defecto; al encenderlos se digitan
    ext = core.generate_card(random.Random(9))
    assert client.post(f"{api}/cards/external", json={"cells": ext}).status_code == 200                                       # digitar un comprado siempre se puede
    assert client.post(f"{api}/cards/external", json={"cells": ext}).status_code == 409
    assert client.post(f"{api}/cards/external", json={"cells": [1] * 25}).status_code == 400
    client.put(f"{api}/settings", json={"kinds": {"printed": False}})
    assert client.post(f"{api}/cards/generate", json={"kind": "printed", "target": "loose", "count": 1}).status_code == 400
    assert client.delete(f"{api}/cards/1").json()["cards"]["total"] == 11


def test_chosen_winner_game_runs_ball_by_ball_and_only_that_card_wins(client, factory, db):
    from app.models import BingoGame
    ev, api = _setup(client, factory)
    client.post(f"{api}/cards/generate", json={"kind": "virtual", "target": "people"})
    assert client.post(f"{api}/games", json={"mode": "single_fixed", "winner_cards": [999]}).status_code == 400
    d = client.post(f"{api}/games", json={"label": "Premio mayor", "pattern": "line", "mode": "single_fixed", "winner_cards": [3], "pace": "manual"}).json()
    g = d["current"]
    assert g["status"] == "ready" and g["balls"] == [] and g["is_random"] is False and g["stop_at"] is None
    d = client.post(f"{api}/games/{g['id']}/start").json()
    stop = d["current"]["stop_at"]
    assert d["current"]["status"] == "running" and 5 <= stop <= 75 and '"order_json"' not in json.dumps(d) and '"order":' not in json.dumps(d) and d["current"]["balls"] == []
    assert client.post(f"{api}/games/{g['id']}/pause").status_code == 400                                                    # la pausa es del ritmo automático
    seen = []
    for i in range(stop):
        cur = client.post(f"{api}/games/{g['id']}/next").json()["current"]
        seen = cur["balls"]
        if i == stop - 2:                                                                                                   # una balota antes: nadie ha completado
            for n in range(1, 7):
                assert client.post(f"{api}/games/{g['id']}/verify", json={"card_number": n}).json()["valid"] is False
    assert len(seen) == stop and len(set(seen)) == stop and cur["status"] == "finished"
    assert cur["winners"] == [{"card": 3, "name": "Persona2 Prueba"}]
    v = client.post(f"{api}/games/{g['id']}/verify", json={"card_number": 3}).json()
    assert v["valid"] and v["at_ball"] == stop and v["missing"] == []
    assert db.query(BingoGame).filter_by(id=g["id"]).one().status == "finished"
    assert client.post(f"{api}/games/{g['id']}/next").status_code == 400


def test_random_automatic_game_advances_with_the_clock_and_public_screens_never_leak(client, factory, db):
    from app.models import BingoCard, BingoGame
    from app.routers import bingo
    ev, api = _setup(client, factory)
    client.post(f"{api}/cards/generate", json={"kind": "virtual", "target": "people"})
    url = client.post(f"{api}/display-link").json()["url"]
    token = url.rsplit("/bingo/", 1)[1]
    assert client.get(f"/bingo/{token}").status_code == 200 and client.get("/bingo/no-existe").status_code == 404
    assert client.get(f"/bingo/{token}/state").json()["game"] is None
    g = client.post(f"{api}/games", json={"pattern": "full", "mode": "all", "pace": "auto", "interval_min": 5, "interval_max": 5}).json()["current"]
    cur = client.post(f"{api}/games/{g['id']}/start").json()["current"]
    assert cur["is_random"] and cur["count"] == 0 and cur["next_in"] is not None
    row = db.query(BingoGame).filter_by(id=g["id"]).one()
    row.started_at = row.started_at - timedelta(seconds=24)                                                                 # 3 s + 4 × 5 s = quinta balota a los 23 s
    db.commit()
    bingo._SNAP.clear()
    state = client.get(f"/bingo/{token}/state").json()
    assert state["game"]["count"] == 5 and len(state["game"]["balls"]) == 5 and state["poll"] == 2 and state["game"]["winners"] == []
    text = json.dumps(state)
    assert "order" not in text and "stop_at" not in text and "1000" not in text
    card = db.query(BingoCard).filter_by(event_id=ev.id, number=1).one()
    mine = client.get(f"/bingo/c/{card.token}/state").json()
    assert mine["card"]["number"] == 1 and len(mine["card"]["cells"]) == 25 and mine["card"]["complete_at"] is None and mine["game"]["balls"] == state["game"]["balls"]
    assert client.get(f"/bingo/c/{card.token}").status_code == 200 and client.get("/bingo/c/falso/state").status_code == 404
    assert client.post(f"{api}/games/{g['id']}/pause").json()["current"]["status"] == "paused"
    assert client.post(f"{api}/games/{g['id']}/resume").json()["current"]["status"] == "running"
    # el reloj lleva el juego hasta el final: queda terminado con su ganador sin que nadie lo avance
    row = db.query(BingoGame).filter_by(id=g["id"]).one()
    db.refresh(row)
    row.started_at = row.started_at - timedelta(hours=1)
    db.commit()
    bingo._SNAP.clear()
    end = client.get(f"/bingo/{token}/state").json()["game"]
    assert end["status"] == "finished" and end["count"] == row.stop_at and end["winners"] and end["winners"][0]["card"] in range(1, 7)
    over = client.get(api).json()
    assert over["current"]["status"] == "finished" and over["games"][0]["winners"] == end["winners"]


def test_several_winners_make_one_game_each_and_only_one_game_runs_at_a_time(client, factory, db):
    ev, api = _setup(client, factory)
    client.post(f"{api}/cards/generate", json={"kind": "printed", "target": "people"})
    d = client.post(f"{api}/games", json={"label": "Ronda", "pattern": "corners", "mode": "ordered", "winner_cards": [2, 5], "pace": "manual"}).json()
    ready = [g for g in d["games"] if g["status"] == "ready"]
    assert sorted(g["label"] for g in ready) == ["Ronda 1", "Ronda 2"]
    first, second = sorted(ready, key=lambda g: g["id"])
    assert client.post(f"{api}/games/{first['id']}/start").status_code == 200
    assert client.post(f"{api}/games/{second['id']}/start").status_code == 400
    done = client.post(f"{api}/games/{first['id']}/finish", json={"card_number": 2}).json()
    assert done["games"][-1]["status"] == "finished" or any(g["id"] == first["id"] and g["status"] == "finished" for g in done["games"])
    assert client.post(f"{api}/games/{second['id']}/start").status_code == 200
    assert client.post(f"{api}/games/{second['id']}/cancel").status_code == 200
    rnd = client.post(f"{api}/games", json={"mode": "filter_random", "filter": {"conditions": [{"field": "status", "value": "registrado"}]}})
    assert rnd.status_code == 400                                                                                           # nadie registrado en la puerta todavía
    ok = client.post(f"{api}/games", json={"mode": "filter_random", "filter": {"conditions": []}}).json()
    assert ok["games"][0]["planned"] and ok["games"][0]["is_random"]


def test_only_coordinators_operate_and_the_test_person_never_plays(client, factory, db):
    from tests.conftest import login
    ev, api = _setup(client, factory, people=2)
    factory.person(ev, "PRUEBA", first_name="Persona", last_name="De prueba")
    assert client.post(f"{api}/cards/generate", json={"kind": "virtual", "target": "people"}).json()["created"] == 2
    client.post("/logout")
    dig = factory.staff("digitador", "digi")
    factory.authorize(ev, dig)
    login(client, "digi")
    assert client.get(api).status_code == 403 and client.post(f"{api}/games", json={}).status_code == 403


# ------------------------------------------------------------------ voz en la ruleta y reglas visuales
def test_roulette_voice_setting_and_screens_follow_the_rules(client, factory, db):
    ev, api = _setup(client, factory, people=1)
    style = client.put(f"/api/events/{ev.id}/roulette/style", json={"voice": True}).json()
    assert style["voice"] is True and client.get(f"/api/events/{ev.id}/roulette").json()["style"]["voice"] is True
    assert "sayWinner(winner.name)" in read("templates", "roulette_display.html") and 'id="voice"' in read("templates", "kiosk_ruleta_visual.html")
    for page in ("kiosk_bingo.html", "bingo_display.html", "bingo_card.html"):
        html = read("templates", page)
        assert not re.search(r"<script(?![^>]*\bsrc=)", html) and not re.search(r"\son[a-z]+=", html) and "style=" not in html, page
    css = read("static", "css", "gw-bingo.css")
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css) and "rgb(" not in css
    js = read("static", "js", "bingo.js") + read("static", "js", "bingo-display.js") + read("static", "js", "bingo-card.js")
    assert "setInterval(" not in js and not re.search(r"\b(alert|confirm|prompt)\(", js.replace("showConfirm(", "").replace("showPrompt(", ""))
    assert "speechSynthesis" in js and "document.hidden" in js
    assert '"/bingo/"' in read("app", "appmode.py") and "tile(\"/kiosk/%s/bingo\"" in read("templates", "kiosk_select.html")
    router = read("app", "routers", "bingo.py")
    assert "async def" not in router and "order_json" not in router.split("def game_json")[1].split("def _current")[0].replace("_order(g)", "")
