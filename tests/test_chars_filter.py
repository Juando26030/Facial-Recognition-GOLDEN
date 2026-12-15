"""«Caracteres» por campo y «Caracteres especiales» de la carga (15-dic-2026): lógica pura (sin base de datos). Corre con `python3 -m pytest --noconftest tests/test_chars_filter.py`."""
from app import category_rules, chars_filter, roster_text


def test_parse_mode():
    assert chars_filter.parse_mode("") == "" and chars_filter.parse_mode(None) == ""
    assert chars_filter.parse_mode("strict") == "strict" and chars_filter.parse_mode("Quitar") == "strict"
    assert chars_filter.parse_mode("raro") is None


def test_enye_always_allowed_and_accents_blocked():
    assert chars_filter.bad_chars("Ñandú Muñoz", "first_name") == ["ú"]
    assert chars_filter.bad_chars("MUÑOZ ñu ñ Ñ", "last_name") == []
    for ch in "áàâãäåéèêëíìîïóòôõöúùûüýÿç":
        assert chars_filter.bad_chars(ch, "first_name") == [ch], ch
        assert chars_filter.bad_chars(ch.upper(), "first_name") == [ch.upper()], ch


def test_odd_symbols_blocked_and_basic_signs_allowed():
    for ch in "$@#%&*<>!?=/\\|^~`;:\"()[]{}+":
        assert chars_filter.bad_chars("a" + ch, "role") == [ch], ch
    assert chars_filter.bad_chars("Ana-María_O'Neil, Jr. 3", "role") == ["í"]          # la í se bloquea; el resto (guion, guion bajo, apóstrofo, coma, punto, cifra, espacio) pasa
    assert chars_filter.bad_chars("Ana-Maria_O'Neil, Jr. 3", "role") == []


def test_at_sign_only_in_email_and_plus_in_phone():
    assert chars_filter.bad_chars("a@b.co", "email") == [] and chars_filter.bad_chars("a@b.co", "entity") == ["@"]
    assert chars_filter.bad_chars("+57 (300) 123", "phone") == [] and chars_filter.bad_chars("+57", "role") == ["+"]


def test_decomposed_enye_counts_as_enye():
    assert chars_filter.bad_chars("ñ", "first_name") == []          # «n» + tilde suelta = ñ
    assert chars_filter.clean("Peña", "last_name") == "Peña"


def test_message_says_which_char_and_field():
    try:
        chars_filter.check("Pérez $", "last_name", "Apellidos")
    except ValueError as e:
        msg = str(e)
        assert "«Apellidos»" in msg and "«é»" in msg and "«$»" in msg and "ñ" in msg
    else:
        raise AssertionError("debía rechazar")
    chars_filter.check("Perez", "last_name", "Apellidos")


def test_strip_accents_keeps_enye():
    assert chars_filter.strip_accents("áéíóú ãõ çÇ üÜ ñÑ ß œ") == "aeiou ao cC uU ñÑ ss oe"


def test_clean_removes_symbols_and_double_spaces():
    assert chars_filter.clean("  José   Ñandú $# Müller  ") == "Jose Ñandu Muller"
    assert chars_filter.clean("a@b.co", "email") == "a@b.co" and chars_filter.clean("a@b.co", "role") == "ab.co"
    assert chars_filter.clean("Ana\tLópez\nGómez") == "Ana Lopez Gomez"
    assert chars_filter.clean("") == "" and chars_filter.clean(None) is None


def test_applies_to_only_written_text():
    assert chars_filter.applies_to("first_name", "text_short") and chars_filter.applies_to("opcional_2", "text_long") and chars_filter.applies_to("email", "email")
    assert not chars_filter.applies_to("categories", "categories") and not chars_filter.applies_to("opcional_1", "select") and not chars_filter.applies_to("birth_date", "date")


# ------------------------------------------------------------------ carga de la base (paso 2)
def _rows():
    return [{"id": "1.234", "nombres": "José  Ñandú", "apellidos": "Pérez $#", "cargo": "Dirección & Ventas", "correo": "  JOSÉ@Ex.co ", "telefono": "+57 (300) 12", "opcional_1": "Medellín"}]


def test_roster_default_changes_nothing_but_email_lowercase():
    rows = roster_text.apply(_rows(), "")
    assert rows[0]["nombres"] == "José  Ñandú" and rows[0]["apellidos"] == "Pérez $#" and rows[0]["correo"] == "josé@ex.co"


def test_roster_chars_strict_cleans_texts_only():
    r = roster_text.apply(_rows(), "", "strict")[0]
    assert r["nombres"] == "Jose Ñandu" and r["apellidos"] == "Perez" and r["cargo"] == "Direccion Ventas" and r["opcional_1"] == "Medellin"
    assert r["id"] == "1.234" and r["telefono"] == "+57 (300) 12" and r["correo"] == "josé@ex.co"          # cédula, teléfono y correo no se tocan


def test_roster_chars_and_case_combine():
    r = roster_text.apply(_rows(), "upper", "strict")[0]
    assert r["nombres"] == "JOSE ÑANDU" and r["apellidos"] == "PEREZ"
    assert roster_text.apply(_rows(), "lower", "quitar")[0]["nombres"] == "jose ñandu"


def test_roster_per_field_modes_reach_email_and_phone_with_their_own_whitelist():
    r = roster_text.apply(_rows(), "", None, {"email": "strict", "phone": "strict", "last_name": "strict"})[0]
    assert r["correo"] == "jose@ex.co" and r["telefono"] == "+57 (300) 12" and r["apellidos"] == "Perez" and r["nombres"] == "José  Ñandú"


# ------------------------------------------------------------------ categorías
def test_none_label_is_not_a_category():
    for t in ("Sin categoría", "sin categoria", "SIN CATEGORÍA", "sin_categoria", " Sin  categoría "):
        assert category_rules.is_none_label(t), t
    assert not category_rules.is_none_label("VIP") and not category_rules.is_none_label("Sin límite")


def test_keep_single_or_multi_and_label():
    assert category_rules.keep(["Sin categoría", "VIP", "Staff"]) == ["VIP"]
    assert category_rules.keep(["VIP", "Staff", "VIP"], True) == ["VIP", "Staff"]
    assert category_rules.keep(["Sin categoría"], True) == []
    assert category_rules.label_for([]) == "—" and category_rules.label_for(["Sin categoría"]) == "—" and category_rules.label_for(["VIP", "Staff"]) == "VIP, Staff"
