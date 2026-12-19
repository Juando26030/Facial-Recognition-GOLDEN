"""17-dic-2026 (Juan David): el día de HOY sombreado en el calendario y todas las barras de búsqueda con un color propio (fáciles de ubicar).
Pruebas de archivos (sin base de datos)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DS = (ROOT / "static/css/design-system.css").read_text(encoding="utf-8")
CAL_CSS = (ROOT / "static/css/p-calendario.css").read_text(encoding="utf-8")
CAL_HTML = (ROOT / "templates/calendario.html").read_text(encoding="utf-8")
MARK = "Revisión 22-nov-2026 (docs/revision_2026-11-22/13)"


def _search_block():
    start = DS.index("Barras de búsqueda fáciles de ubicar (17-dic-2026")
    end = DS.index(MARK)
    assert start < end, "el bloque de buscadores va ANTES del marcador de la revisión 22-nov"
    return DS[start:end]


def test_one_common_rule_tints_every_search_bar_with_tokens_only():
    block = _search_block()
    for sel in ('.gw-input[type="search"]', ".gw-search .gw-input", '.gw-input[placeholder^="Busca"]', ".gw-search-field"):
        assert sel in block, sel
    body = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
    assert "var(--gw-gold-2)" in body and "var(--gw-surface)" in body
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|\b\d+px\b", body), "solo tokens --gw-* en el bloque de buscadores"
    assert ":not(:disabled)" in body, "un buscador deshabilitado se ve como cualquier campo apagado"


def test_text_search_boxes_carry_the_utility_class():
    expect = {
        "templates/_gw_buscador.html": ["searchCedula"],
        "templates/kiosk_registro.html": ["searchCedula", "searchNombre", "searchEntidad"],
        "templates/kiosk_areas.html": ["scanInput", "histInput"],
        "templates/kiosk_inventario.html": ["scanInput", "histInput", "depSearchInput"],
    }
    for path, ids in expect.items():
        html = (ROOT / path).read_text(encoding="utf-8")
        for i in ids:
            tags = [t for t in re.findall(r"<input\b[^>]*>", html) if f'id="{i}"' in t]
            assert tags, f"{path}: falta #{i}"
            for t in tags:
                assert "gw-search-field" in t, f"{path}: #{i} sin .gw-search-field"


def test_today_is_marked_in_month_week_list_and_day_views():
    assert "cal-cell--today" in CAL_HTML
    assert "function todayTag(" in CAL_HTML and CAL_HTML.count("${todayTag(") >= 4          # mes/semana (eventos y CRM) + día (eventos y CRM)
    assert "cal-daylabel--today" in CAL_HTML
    assert "const dayIsToday = isSameDay(refDate, todayDate());" in CAL_HTML
    assert "cal-day--today" in CAL_HTML
    # «hoy» es el día local del navegador (no UTC)
    assert "function todayDate() { const t = new Date(); t.setHours(0,0,0,0); return t; }" in CAL_HTML


def test_today_shading_uses_tokens_and_keeps_the_sticky_number_on_the_same_background():
    start = CAL_CSS.index("Hoy sombreado (17-dic-2026")
    block = re.sub(r"/\*.*?\*/", "", CAL_CSS[start:], flags=re.S)
    assert "#calBody .cal-cell--today {" in block and "color-mix(in srgb, var(--gw-text)" in block
    assert "#calBody .cal-cell--today .cal-daynum { background: var(--cal-today-bg)" in block
    assert ".cal-today-tag" in block and "#calBody .cal-day--today .cal-day__title" in block
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|\b\d+px\b", block)
    # el número pegado (sticky) sigue existiendo
    assert "#calBody .cal-daynum { position: sticky;" in CAL_CSS
