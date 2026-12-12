"""CRM 12-dic-2026: reglas puras (sin base)."""
from app import textrank


def test_rank_orders_whole_word_first():
    names = ["Laptop Center", "Topografía SAS", "Top Brand", "Desktop Top", "Stop"]
    assert textrank.rank(names, "Top", lambda x: x) == ["Top Brand", "Desktop Top", "Topografía SAS", "Laptop Center", "Stop"]


def test_fragments_in_any_place_and_order():
    names = ["Cundinamarca Asoc", "Asociación Cundinamarquesa de Municipios", "Otra"]
    assert textrank.rank(names, "ASOC Cundi", lambda x: x) == ["Asociación Cundinamarquesa de Municipios", "Cundinamarca Asoc"]
    assert textrank.score("Cámara de Comercio", "camara comer") is not None and textrank.score("Cámara", "camara zz") is None


def test_tokens_ignore_punctuation_and_repeats():
    assert textrank.tokens("  Asoc.  asoc  Cundi, ") == ["asoc", "cundi"] and textrank.tokens("") == []


def test_js_and_python_share_the_same_levels():
    src = open("static/js/gw-textrank.js", encoding="utf-8").read()
    assert "if (t === full) return 0" in src and "return 5" in src


def test_new_crm_pieces_are_wired():
    common = open("static/js/crm_common.js", encoding="utf-8").read()
    assert "activityDetail" in common and "priorityBadge" in common and "Observación" in common
    assert "crmNewTask" in open("templates/crm_cuenta.html", encoding="utf-8").read()
    assert "opNewQuote" in open("templates/crm_oportunidad.html", encoding="utf-8").read()
    assert "Asignar inventario" in open("static/js/crm_productos.js", encoding="utf-8").read()
    assert 'down_revision = "0184_category_limits"' in open("alembic/versions/0185_crm_task_priority.py", encoding="utf-8").read()
