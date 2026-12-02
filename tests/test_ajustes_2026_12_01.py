"""1-dic-2026: guardar en «Editar persona» nunca queda colgado; títulos de tabla fijos; «Resaltar campo»; Usuarios del evento en el servidor local."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
read = lambda *p: (ROOT.joinpath(*p)).read_text(encoding="utf-8")          # noqa: E731


def test_edit_save_has_timeouts_and_never_fails_silently():
    js = read("static", "js", "directory.js")
    seg = js[js.index("const saveHandler = async () => {"):js.index("if (canManageStatus && !isRegistered) {")]
    assert "explainInvalid(form)" in seg and seg.count("await timed(") >= 5
    assert "showToast('Error de red', 'error')" not in seg and "netMsg(e)" in seg
    assert "SAVE_TIMEOUT_MS = 25000" in js and "!(e && e.gwTimeout)" in seg          # un servidor lento no pasa el kiosco a «sin red»


def test_sticky_table_headers_everywhere():
    head = read("templates", "_gw_head.html")
    assert "js/gw-sticky-head.js" in head
    js = read("static", "js", "gw-sticky-head.js")
    assert "document.querySelectorAll('table')" in js and "data-gw-sticky" in js and "o.click()" in js


def test_highlight_field_column_model_and_screens():
    assert "highlight_color = Column(String(7)" in read("app", "models.py")
    mig = read("alembic", "versions", "0172_field_highlight.py")
    assert 'down_revision = "0171_field_edit_locked"' in mig
    par = read("app", "routers", "parametros.py")
    assert 'cfg["highlight"]' in par and '"highlight" in data' in par
    tpl = read("templates", "kiosk_parametros.html")
    assert "cfg-hl-on" in tpl and "cfg-hl-color" in tpl and "highlight: tr.querySelector('.cfg-hl-on')" in tpl
    d = read("static", "js", "directory.js")
    assert "gw-hl" in d and "gw-hl-cell" in d and "window.FIELD_CONFIGS" in d


def test_highlight_validation():
    from app.routers.parametros import valid_highlight
    assert valid_highlight("#FFE066") and not valid_highlight("red") and not valid_highlight("#fff") and not valid_highlight(None)


def test_local_server_users_page_only_assigns():
    tpl = read("templates", "kiosk_usuarios.html")
    assert "{% if is_local_server %}" in tpl and "localAccountsNote" in tpl and "{% if not is_local_server %}" in tpl
    assert '"is_local_server": localmode.is_local_server()' in read("app", "main.py")
    js = read("static", "js", "usuarios.js")
    assert "const LOCAL = !!window.IS_LOCAL_SERVER" in js and "if (tempForm) tempForm.addEventListener" in js and "usrFind" in js
