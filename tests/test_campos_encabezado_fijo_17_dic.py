"""17-dic-2026: Parámetros › Campos. Juan David: «que el nombre de la columna siempre se mantenga aunque yo baje, y el nombre de la fila (qué campo estoy editando) también».

Puras (sin base): `python3 -m pytest --noconftest tests/test_campos_encabezado_fijo_17_dic.py`."""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def test_fields_table_opts_out_of_the_global_floating_header():
    tpl = _read("templates", "kiosk_parametros.html")
    tag = re.search(r'<table class="gw-table gw-table--fields[^"]*"[^>]*>', tpl).group(0)
    assert 'data-gw-sticky="off"' in tag          # la copia flotante global no sabía de la columna fija: la tapaba y descuadraba
    assert 'id="paramsTableBody"' in tpl and "data-gw-fieldscroll" in tpl          # ids que usan el guardado y el cuestionario
    assert 'data-gw-sticky' in _read("static", "js", "gw-sticky-head.js")


def test_css_sticks_header_and_field_column_with_tokens():
    css = _read("static", "css", "parametros.css")
    block = css[css.index("B) Tabla «Campos de la persona»"):css.index("Ayuda de columnas SOLO en celular")]
    assert "max-height: max(20rem, calc(100dvh - var(--gw-fs-top, 0px) - var(--gw-fs-bottom, 0px)" in block
    assert "thead th { position: sticky; top: var(--gw-fs-head, 0px)" in block
    assert "td:nth-child(2) { position: sticky; left: 3rem" in block
    assert "tr:focus-within > td" in block and ".gw-fieldscroll--x" in block
    # celular: el nombre del campo queda pegado arriba dentro de su tarjeta
    mobile = block[block.index("C) Celular"):]
    assert "tbody td:nth-child(2) { position: sticky; top: var(--gw-fs-top, 0px)" in mobile
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", block), "sin colores sueltos"
    assert "rgba(" not in block and "rgb(" not in block


def test_js_measures_bars_without_network():
    js = _read("static", "js", "params-layout.js")
    for needle in ("--gw-fs-top", "--gw-fs-bottom", "--gw-fs-head", ".golden-header", ".gw-savebar", "gw:tabshow", "gw-fieldscroll--x", "th.title"):
        assert needle in js, needle
    assert "fetch(" not in js and "setInterval" not in js
