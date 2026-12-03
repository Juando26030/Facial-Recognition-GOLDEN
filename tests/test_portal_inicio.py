"""Portal de inicio (1-dic-2026): las tarjetas son el menú lateral contado en grande. Reglas puras por rol y cableado de la pantalla (fuentes). No necesita base de datos ni servidor."""
import re
from pathlib import Path

from app import portal

ROOT = Path(__file__).resolve().parent.parent


def read(*parts):
    return (ROOT.joinpath(*parts)).read_text(encoding="utf8")


def keys(role, **kw):
    return [i["key"] for i in portal.portal_items(role, **kw)]


def test_each_role_sees_only_what_its_menu_offers():
    assert keys("coordinador") == ["clientes", "eventos", "calendario", "inventario", "configuracion", "pollas"]
    assert keys("comercial", crm_visible=True) == ["clientes", "crm", "eventos", "calendario", "inventario", "configuracion", "pollas"]
    assert keys("admin", crm_visible=True) == ["clientes", "crm", "eventos", "calendario", "inventario", "cuentas_cobro", "configuracion", "sistema", "gastos", "pollas", "contabilidad"]
    assert keys("super_admin", crm_visible=True)[-1] == "plataforma" and len(keys("super_admin", crm_visible=True)) == 12


def test_temporary_coordinator_only_gets_events_and_calendar():
    assert keys("coordinador", event_only=True, crm_visible=True) == ["eventos", "calendario"]
    assert keys("super_admin", event_only=True, crm_visible=True, local_server=True) == ["eventos", "calendario"]


def test_external_company_never_sees_crm_money_or_system_status():
    got = keys("admin", external=True, crm_visible=True)
    assert not {"crm", "cuentas_cobro", "sistema", "gastos", "contabilidad", "pollas"} & set(got) and "clientes" in got and "inventario" in got
    assert "plataforma" not in got


def test_local_server_swaps_cloud_only_screens_for_its_own():
    got = keys("super_admin", local_server=True, crm_visible=True)
    assert not {"inventario", "cuentas_cobro", "gastos", "contabilidad", "pollas", "plataforma"} & set(got)
    assert "servidor_local" in got and "sincronizacion" in got and "sistema" in got


def test_crm_card_needs_the_same_switch_as_the_menu():
    assert "crm" not in keys("super_admin") and "crm" in keys("super_admin", crm_visible=True)


def test_portal_and_sidebar_offer_exactly_the_same_destinations():
    side = set(re.findall(r'<a href="(/[a-z-]+)"', read("templates", "_sidebar.html"))) - {"/inicio"}
    assert side == {href for _, href, _, _ in portal.ITEMS}
    assert 'href="/inicio"' in read("templates", "_sidebar.html")


def test_every_card_has_a_scene_and_plain_spanish_text():
    page, scenes = read("templates", "portal.html"), read("static", "js", "portal-escenas.js")
    assert 'data-escena="{{ it.key }}"' in page and 'data-escena="desfile"' in page
    for key, href, title, text in portal.ITEMS:
        assert f"\n  {key}(e) {{" in scenes, key          # cada opción del menú tiene su escena 3D
        assert title and 20 <= len(text) <= 110 and text.endswith(".")
    assert sum(1 for i in portal.portal_items("super_admin") if i["most_used"]) == 1


def test_entry_goes_to_the_portal_and_the_page_asks_for_coordinator_or_more():
    main = read("app", "main.py")
    assert 'return RedirectResponse("/inicio", status_code=302)' in main
    block = main.split('@app.get("/inicio")')[1].split("@app.")[0]
    assert "def inicio_page(request: Request):" in block and '_require_page_role(request, "coordinador")' in block and "get_db" not in block
    assert 'request.session.get("staff_event_only")' in block and 'request.session.get("staff_external")' in block and "_crm_nav_visible(request)" in block


def test_page_follows_the_visual_rules():
    page, css, js = read("templates", "portal.html"), read("static", "css", "gw-portal.css"), read("static", "js", "portal.js") + read("static", "js", "portal-escenas.js")
    assert not re.search(r"<script(?![^>]*\bsrc=)", page) and not re.search(r"\son[a-z]+=", page) and "style=" not in page
    assert "url_for('static', path='css/gw-portal.css')" in page and "url_for('static', path='js/portal.js')" in page and "url_for('static', path='js/portal-escenas.js')" in page
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css) and "rgb(" not in css and "rgba(" not in css          # solo tokens --gw-*
    assert "prefers-reduced-motion: reduce" in css and "prefers-reduced-motion" in js
    assert "min-height: var(--gw-tap)" in css and "var(--gw-ring)" in css
    assert not re.search(r"\b(alert|confirm|prompt)\(", js) and "fetch(" not in js and "setInterval(" not in js and "XMLHttpRequest" not in js
    assert "IntersectionObserver" in js and "visibilitychange" in js          # solo se anima lo que está a la vista y con la pestaña activa
