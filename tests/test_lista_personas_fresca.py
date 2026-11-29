"""28-nov-2026: Inventario y Zonas vuelven a pedir la lista de personas (alguien registrado hace poco debe aparecer sin recargar)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_inventario_refreshes_people_when_not_found():
    js = (ROOT / "static/js/inventario.js").read_text(encoding="utf-8")
    assert "function refreshUsers" in js and "ensureFresh" in js and "onMiss" in js
    assert "visibilitychange" in js and "setInterval" in js
    assert "await ensureFresh(d.cedula)" in js and "ensureFresh(r.cedula)" in js          # la cámara también actualiza antes de decir «no está»


def test_zonas_and_finder_hooks():
    assert "function refreshUsers" in (ROOT / "static/js/areas.js").read_text(encoding="utf-8")
    assert "cfg.onMiss" in (ROOT / "static/js/person-finder.js").read_text(encoding="utf-8")


def test_registro_aviso_rojo_no_convive_con_resultado_ni_parpadea():
    """28-nov-2026: «Sin coincidencias» + «Encontrado(a)» a la vez, y parpadeo rojo al guardar (la lista se recarga por páginas)."""
    js = (ROOT / "static/js/directory.js").read_text(encoding="utf-8")
    assert "kind !== 'err'" in js and "getElementById('gwNoMatch')" in js          # un resultado bueno oculta el aviso rojo
    assert "listPartial" in js and "Buscando en la lista completa" in js          # lista parcial: no se afirma «sin coincidencias»
    assert "allUsers.push(Object.assign({ status: 'No registrado' }, data.data))" in js          # hallada por el servidor: su fila entra a la lista


def test_reporte_excel_incluye_el_codigo_de_la_persona():
    """28-nov-2026: el Excel de Estadísticas no traía el código de la persona en eventos con «código» activo."""
    rep = (ROOT / "app/reports.py").read_text(encoding="utf-8")
    assert '("code", "Código de la persona")' in rep and "code_by_user" in rep and '"code": code_by_user.get(user.id, "")' in rep
    assert "event.code_enabled" in rep


def test_historiales_de_inventario_y_zonas_van_de_a_20_por_pagina():
    """28-nov-2026: «Últimas entregas»/movimientos y el historial de una persona usan la paginación compartida (20 por página)."""
    inv = (ROOT / "static/js/inventario.js").read_text(encoding="utf-8")
    zon = (ROOT / "static/js/areas.js").read_text(encoding="utf-8")
    for js, keys in ((inv, ("inv_entregas", "inv_hist_persona")), (zon, ("areas_movimientos", "areas_hist_persona"))):
        assert "GW.pageSlice" in js and "GW.pagerBar" in js
        assert all(k in js for k in keys)
    for t in ("kiosk_inventario.html", "kiosk_areas.html"):
        assert "gw-pager.js" in (ROOT / "templates" / t).read_text(encoding="utf-8")
