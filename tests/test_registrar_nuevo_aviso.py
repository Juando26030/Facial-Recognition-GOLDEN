"""30-nov-2026: aviso al «Registrar nuevo» (mismo nombre o cédula que empieza igual) y rechazo de códigos de relleno («na», «N/A»)."""
from pathlib import Path

import pytest

from app import person_code, similar_people

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("code", ["na", "NA", "N/A", "N/A A", "n.a.", "ninguno", "Sin código", "no aplica", "x", "--", "000", ""])
def test_placeholder_codes(code):
    assert person_code.is_placeholder(code)


@pytest.mark.parametrize("code", ["2301", "A-100", "366901", "VIP7", "NAT1"])
def test_real_codes_pass(code):
    assert not person_code.is_placeholder(code)


def test_similar_id_rules():
    s = similar_people.similar_id
    assert s("1073684660", "107368466001") and s("52165981", "5216598101") and s("52980660", "5298066001")
    assert not s("1073684660", "1073684660")             # igual: lo maneja el alta normal
    assert not s("12345", "1234501")                      # demasiado corta para comparar por prefijo
    assert not s("1073684660", "10736846600001")          # demasiados dígitos de más


def test_match_people_by_name_and_id():
    people = [("1073684660", "DUBERNEY", "CAMELO MONTAÑA"), ("999", "OTRA", "PERSONA"), ("52165981", "ANA MARLEN", "RAMOS PATINO")]
    hit = similar_people.match_people(people, "107368466001", "DUBERNEY CAMELO", "MONTAÑA")
    assert [h["id"] for h in hit] == ["1073684660"] and hit[0]["reason"] == "mismo nombre"
    hit = similar_people.match_people(people, "5216598101", "Ana Marlen", "Ramos Patiño")
    assert hit and hit[0]["id"] == "52165981"
    assert similar_people.match_people(people, "5555555555", "Pedro", "Pérez") == []
    assert similar_people.match_people(people, "1073684660", "Duberney", "Camelo Montaña") == []          # misma cédula: no es «parecida»


def test_wiring():
    api = (ROOT / "app/routers/api.py").read_text(encoding="utf-8")
    assert "POSIBLE_DUPLICADO" in api and "confirm_similar" in api and 'method != "autoregistro"' in api
    js = (ROOT / "static/js/app.js").read_text(encoding="utf-8")
    assert "POSIBLE_DUPLICADO" in js and "confirm_similar" in js and "check_similar" in js and "if check_similar and origin" in api
