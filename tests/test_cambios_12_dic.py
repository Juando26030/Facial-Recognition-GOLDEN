"""Cambios del 12-dic-2026 (pedido de Juan David, 12 puntos). Pruebas puras (sin base): reglas, fórmulas del Excel y que el código/plantillas mantengan lo acordado."""
import re
from types import SimpleNamespace

from app import cat_restrict
from app import report_charts as rc


def _read(path):
    return open(path, encoding="utf-8").read()


# --- restricción por categoría (zonas e inventario) ---------------------------------------------------------------------------------------------------------------------
def test_sin_lista_no_hay_restriccion():
    assert cat_restrict.problem([], ["VIP"], "Zona A") is None
    assert cat_restrict.problem([], [], "Zona A") is None


def test_basta_una_categoria_en_comun_sin_importar_mayusculas():
    assert cat_restrict.problem(["vip", "Prensa"], ["PRENSA"], "Zona A") is None


def test_el_mensaje_dice_la_categoria_de_la_persona_y_las_admitidas():
    msg = cat_restrict.problem(["VIP"], ["Staff"], "Backstage", "Ana Pérez")
    assert "Ana Pérez" in msg and "Staff" in msg and "Backstage" in msg and "VIP" in msg
    assert "sin categoría" in cat_restrict.problem(["VIP"], [], "Backstage") or "no tiene categoría" in cat_restrict.problem(["VIP"], [], "Backstage")


def test_subcategoria_hereda_la_lista_del_principal():
    parent = SimpleNamespace(allowed_categories='["VIP"]')
    child = SimpleNamespace(allowed_categories=None)
    own = SimpleNamespace(allowed_categories='["Staff"]')
    assert cat_restrict.effective(child, parent) == ["VIP"]
    assert cat_restrict.effective(own, parent) == ["Staff"]


def test_clean_acepta_texto_y_quita_repetidos():
    assert cat_restrict.clean("VIP, Prensa\nvip") == ["VIP", "Prensa"]
    assert cat_restrict.dump([]) is None and cat_restrict.load("no json") == []


def test_la_restriccion_esta_cableada_en_zonas_y_entrega():
    src = _read("app/routers/areas_inventory.py")
    assert "cat_restrict.problem(cat_restrict.effective(area, parent)" in src and '"result": "RESTRICTED"' in src
    assert "cat_restrict.problem(cat_restrict.effective(item" in src
    assert "RESTRICTED" in _read("static/js/areas.js")
    assert "0184_category_limits" in _read("alembic/versions/0184_category_limits.py") and len("0184_category_limits") <= 32


def test_cadena_de_migraciones_0182_0183_0184():
    assert 'down_revision = "0182_compartido_a_prueba"' in _read("alembic/versions/0183_preprint_register.py")
    assert 'down_revision = "0183_preprint_register"' in _read("alembic/versions/0184_category_limits.py")


# --- Excel: los gráficos se ligan a la tabla con fórmulas -----------------------------------------------------------------------------------------------------------------
SOURCE = {"sheet": "Reporte", "first": 6, "last": 500, "cols": {"Ciudad": "C", "Categoría": "D", "Asiste": "E", "Estado": "B"}, "filter": None}


def test_formulas_por_igualdad_escapan_comodines():
    spec = {"cats": ["Cali", "A*B"], "vals": [1, 1], "src": {"header": "Ciudad", "mode": "eq", "values": ["Cali", "A*B"]}}
    f = rc.count_formulas(spec, SOURCE)
    assert f[0] == "=COUNTIFS('Reporte'!$C$6:$C$500,\"=Cali\")" and "A~*B" in f[1]


def test_formulas_de_categoria_no_confunden_vip_con_vip_plus():
    spec = {"cats": ["VIP", "VIP Plus"], "vals": [1, 1], "src": {"header": "Categoría", "mode": "contains", "values": ["VIP", "VIP Plus"]}}
    f = rc.count_formulas(spec, SOURCE)
    assert all(x.startswith("=SUMPRODUCT(") for x in f) and '", VIP,"' in f[0] and '", VIP Plus,"' in f[1]


def test_formulas_con_filtro_de_estado_y_sin_fuente():
    spec = {"cats": ["Cali"], "vals": [1], "src": {"header": "Ciudad", "mode": "eq", "values": ["Cali"]}}
    f = rc.count_formulas(spec, {**SOURCE, "filter": ("B", "<>Registrado")})
    assert "$B$6:$B$500" in f[0] and "<>Registrado" in f[0]
    assert rc.count_formulas(spec, None) is None and rc.count_formulas({"cats": [], "vals": []}, SOURCE) is None
    assert rc.count_formulas(spec, {**SOURCE, "cols": {}}) is None


def test_los_specs_de_variables_traen_su_origen_y_los_de_tiempo_no():
    import pandas as pd
    df = pd.DataFrame({"Ciudad": ["Cali", "Bogotá", "Cali"] * 4, "Asiste": ["Sí", "No"] * 6})
    specs = rc.build_specs(df, {})
    assert specs and all(s.get("src") for s in specs)
    assert {s["src"]["mode"] for s in specs} == {"eq", "yesno"}
    assert not any("src" in s for s in rc.time_specs(["10:00:00"], ["2026-12-01"]))


# --- errores con motivo, atajos, «Solo texto», mayúsculas, pre-impresión, filtro, permisos, borrar base ------------------------------------------------------------------------
def test_toast_agrega_el_motivo_a_errores_genericos():
    js = _read("static/js/toast.js")
    assert "gwApiError" in js and "no se pudo" in js
    assert "gwApiError" in _read("static/js/event-actions.js")


def test_atajos_de_teclado_en_ambos_disenadores():
    for path in ("templates/badge_editor.html", "static/js/crm_plantilla_hoja.js"):
        src = _read(path)
        assert "Backspace" in src and "Delete" in src and "ArrowLeft" in src and re.search(r"ctrlKey|metaKey", src), path


def test_texto_solo_letras_en_todos_los_puntos():
    assert "text_only" in _read("app/models.py") and "TEXT_ONLY" in _read("app/routers/api.py")
    assert "text_only" in _read("app/personform.py") and "text_only" in _read("app/selfreg.py")
    assert "text_only" in _read("static/js/field-render.js") and "text_only" in _read("templates/kiosk_registro.html")
    assert "Solo texto" in _read("templates/kiosk_parametros.html")


def test_eventos_nuevos_nacen_con_mayusculas():
    src = _read("app/personform.py")
    assert "def init_new_event" in src and "roster_text.UPPER" in src
    assert "personform.init_new_event(db, event)" in _read("app/routers/events.py")


def test_preimpresion_puede_registrar_por_evento():
    assert "preprint_register" in _read("app/models.py") and "register-on-print" in _read("app/routers/preprint.py")
    assert "ppRegister" in _read("templates/kiosk_preimpresiones.html")


def test_filtro_por_variable_en_registro():
    js = _read("static/js/directory.js")
    assert "passField" in js and "fieldSelect" in js and "FILTER_BUILTIN" in js


def test_coordinador_configura_todo_lo_de_su_evento():
    assert 'require_role("coordinador")' in _read("app/routers/person_form.py")
    assert 'ADMIN = require_role("coordinador")' in _read("app/routers/forms.py")
    assert '>= ROLE_HIERARCHY["coordinador"]' in _read("app/main.py")
    # lo legal sigue siendo del administrador: borrar rostros y solicitudes de privacidad
    assert 'ADMIN = require_role("admin")' in _read("app/routers/privacy.py")


def test_borrar_base_siempre_se_ofrece():
    html = _read("templates/kiosk_roster.html")
    assert "{% if not roster_blocked and event.status != 'finalizado' %}\n    <section class=\"gw-step\" id=\"rosterWipe\"" not in html
    assert 'id="rosterWipe"' in html and "data-finished" in html
    assert "roster_uploaded = False" in _read("app/routers/api.py")
