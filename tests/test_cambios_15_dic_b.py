"""15-dic-2026 (parte B): (1) QR de la escarapela con destino fijo («Un enlace» / «Un archivo») y (2) código de la persona enlazado a un campo existente.
Pruebas PURAS (sin base): correr con `python -m pytest --noconftest tests/test_cambios_15_dic_b.py`."""
import os
import re
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import qr_file_core  # noqa: E402
from app.qr_file_core import QrFileError  # noqa: E402

TOKEN = "a1" * 16


# ------------------------------------------------------------------ 1) enlace
@pytest.mark.parametrize("raw,expected", [
    ("https://golden-eventos.com", "https://golden-eventos.com"),
    ("  golden-eventos.com/programa  ", "https://golden-eventos.com/programa"),
    ("HTTP://Golden-Eventos.COM/Ruta?x=1#a", "http://golden-eventos.com/Ruta?x=1#a"),
    ("//golden-eventos.com", "https://golden-eventos.com"),
])
def test_normalize_url_ok(raw, expected):
    assert qr_file_core.normalize_url(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "javascript:alert(1)", "data:text/html,hola", "ftp://x.com/a", "https://con espacio.com", "https://sinpunto", "http://", "a" * 1001])
def test_normalize_url_bad(raw):
    with pytest.raises(QrFileError) as exc:
        qr_file_core.normalize_url(raw)
    assert str(exc.value)          # mensaje en español listo para mostrar


# ------------------------------------------------------------------ 1) archivo
def test_check_upload_ok_and_limits():
    ext, name = qr_file_core.check_upload("Programa Evento (final).PDF", b"%PDF-1.7 hola")
    assert ext == ".pdf" and name == "Programa-Evento-final.pdf"
    assert qr_file_core.check_upload("a.png", b"\x89PNG\r\n\x1a\nxx")[0] == ".png"
    for filename, data in [("x.html", b"<script>"), ("x.svg", b"<svg/>"), ("x.exe", b"MZ"), ("sin_ext", b"x"), ("x.pdf", b""), ("x.pdf", b"no soy pdf"), ("x.png", b"%PDF-"),
                           ("x.pdf", b"%PDF-" + b"0" * qr_file_core.MAX_FILE_BYTES)]:
        with pytest.raises(QrFileError):
            qr_file_core.check_upload(filename, data)


def test_public_parse_only_valid_shapes():
    assert qr_file_core.parse_public(TOKEN, "a.pdf") == (TOKEN, ".pdf")
    for token, fn in [("corto", "a.pdf"), (TOKEN.upper(), "a.pdf"), (TOKEN, "a.html"), (TOKEN, "a.svg"), (TOKEN, "a"), (TOKEN, "x" * 130 + ".pdf"), ("../" + TOKEN[3:], "a.pdf")]:
        assert qr_file_core.parse_public(token, fn) is None
    assert qr_file_core.public_path(TOKEN, "a.pdf") == f"/archivo/{TOKEN}/a.pdf"


def test_sanitize_qr_elements():
    other = {"type": "text_static", "content": "x"}
    out = qr_file_core.sanitize_qr_elements([other, {"type": "qr", "qr_mode": "url", "qr_url": "golden-eventos.com", "qr_file": {"x": 1}}])
    assert out[0] is other and out[1]["qr_url"] == "https://golden-eventos.com" and "qr_file" not in out[1]
    with pytest.raises(QrFileError):
        qr_file_core.sanitize_qr_elements([{"type": "qr", "qr_mode": "url", "qr_url": "javascript:x"}])
    with pytest.raises(QrFileError):
        qr_file_core.sanitize_qr_elements([{"type": "qr", "qr_mode": "file"}])
    good = {"type": "qr", "qr_mode": "file", "qr_url": "https://x.com", "qr_file": {"token": TOKEN, "name": "a.pdf", "size": "12", "url": f"https://app.x.com/archivo/{TOKEN}/a.pdf", "extra": "no"}}
    cleaned = qr_file_core.sanitize_qr_elements([good])[0]
    assert cleaned["qr_file"] == {"token": TOKEN, "name": "a.pdf", "ext": ".pdf", "size": 12, "url": f"https://app.x.com/archivo/{TOKEN}/a.pdf"} and "qr_url" not in cleaned
    forged = dict(good, qr_file={"token": TOKEN, "name": "a.pdf", "url": "https://malo.com/otra"})          # una URL que no es la del archivo se descarta
    assert "url" not in qr_file_core.sanitize_qr_elements([forged])[0]["qr_file"]
    plain = qr_file_core.sanitize_qr_elements([{"type": "qr", "qr_mode": "code", "qr_url": "x", "qr_file": {}}])[0]
    assert "qr_url" not in plain and "qr_file" not in plain


def test_public_route_serves_with_right_type(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("sqlalchemy")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.routers import qr_files
    from app.storage import LocalStorage, qr_file_key

    store = LocalStorage(str(tmp_path))
    monkeypatch.setattr(qr_files, "get_storage", lambda: store)
    store.put(qr_file_key(TOKEN, ".pdf"), b"%PDF-1.4 contenido")
    store.put(qr_file_key(TOKEN, ".docx"), b"PK\x03\x04")
    app = FastAPI()
    app.include_router(qr_files.router)
    c = TestClient(app)
    r = c.get(f"/archivo/{TOKEN}/prog.pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and "attachment" not in r.headers.get("content-disposition", "")
    assert r.headers["x-content-type-options"] == "nosniff"
    r = c.get(f"/archivo/{TOKEN}/doc.docx")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert c.get(f"/archivo/{TOKEN}/otro.png").status_code == 404          # no existe con esa extensión
    assert c.get(f"/archivo/{'b' * 32}/prog.pdf").status_code == 404          # token que no existe
    assert c.get(f"/archivo/{TOKEN}/x.html").status_code == 404
    assert c.get("/archivo/corto/prog.pdf").status_code == 404


def test_archivo_is_public_prefix_and_badge_pipeline_untouched():
    from app import appmode
    assert appmode.route_allowed("/archivo/{token}/{filename}", mode="publico")
    assert not appmode.route_allowed("/archivo/{token}/{filename}", mode="web")
    js = open(os.path.join(os.path.dirname(__file__), "..", "static", "js", "badge-render.js"), encoding="utf-8").read()
    assert re.search(r"QR_MODES = \['vcard', 'mecard', 'link', 'code', 'url', 'file'\]", js)
    assert "qr_url" in js and "qrFileUrl" in js


# ------------------------------------------------------------------ 2) código enlazado a un campo
def _pc():
    pytest.importorskip("sqlalchemy")
    from app import person_code
    return person_code


def _event(source="opcional_2", enabled=True):
    labels = {"opcional_2": "Carné", "opcional_3": "Otro"}
    return SimpleNamespace(code_enabled=enabled, code_source_field=source, get_optional_labels=lambda: labels)


def _user(**kw):
    extras = kw.pop("extras", {})
    return SimpleNamespace(role=kw.get("role"), entity=kw.get("entity"), opt_1=kw.get("opt_1"), get_extras=lambda: extras)


def test_linked_key_rules():
    assert _pc().linked_key(_event("opcional_2")) == "opcional_2"
    assert _pc().linked_key(_event("role")) == "role"
    assert _pc().linked_key(_event("")) == "" and _pc().linked_key(_event(None)) == ""          # sin enlace = como hoy
    assert _pc().linked_key(_event("opcional_2", enabled=False)) == ""          # con el código apagado no hay enlace
    assert _pc().linked_key(_event("opcional_9")) == ""          # un campo que ya no existe se ignora
    assert _pc().linked_key(_event("phone")) == "" and _pc().linked_key(_event("code")) == ""
    assert _pc().is_linkable_key(_event(None), "entity") and not _pc().is_linkable_key(_event(None), "email")


def test_linked_value_and_person_values():
    u = _user(role="Jefe", entity=" ACME ", opt_1="VIP", extras={"opcional_2": "  C-100  "})
    assert _pc().linked_value(_event("opcional_2"), u) == "C-100"
    assert _pc().linked_value(_event("entity"), u) == "ACME"
    assert _pc().linked_value(_event(None), u) == ""
    assert _pc().linked_value(_event("opcional_3"), u) == ""
    assert _pc().value_from_person("opt_1", opt_1="VIP") == "VIP"
    assert _pc().value_from_person("opcional_2", extras={"opcional_2": "7"}) == "7"


def test_value_from_row_headers_and_optional_normalizer():
    norm = lambda raw: {"opcional 2": "opcional_2", "opcional_2": "opcional_2"}.get(raw)  # noqa: E731
    row = {"cargo": "Gerente", "empresa": "ACME", "tipo_asistente": "VIP", "opcional 2": " X-9 ", "opcional_3": "z"}
    assert _pc().value_from_row("role", row) == "Gerente"
    assert _pc().value_from_row("entity", row) == "ACME"
    assert _pc().value_from_row("opt_1", row) == "VIP"
    assert _pc().value_from_row("opcional_2", row, norm) == "X-9"
    assert _pc().value_from_row("opcional_9", row, norm) == "" and _pc().value_from_row("", row, norm) == ""


def test_incoming_values_uses_linked_field_for_preview():
    pytest.importorskip("sqlalchemy")
    from app import roster_preview
    row = {"codigo": "viejo", "opcional 2": "NUEVO-1", "cargo": "Jefe"}
    assert roster_preview.incoming_values(row, False, True)["code"] == "viejo"          # sin enlace: la columna «código» de siempre
    assert roster_preview.incoming_values(row, False, True, "opcional_2")["code"] == "NUEVO-1"
    assert roster_preview.incoming_values(row, False, True, "role")["code"] == "Jefe"
    assert "code" not in roster_preview.incoming_values(row, False, False, "opcional_2")


def test_migration_chain_and_model_column():
    here = os.path.join(os.path.dirname(__file__), "..", "alembic", "versions")
    src = open(os.path.join(here, "0187_code_source_field.py"), encoding="utf-8").read()
    rev = re.search(r'^revision = "([^"]+)"', src, re.M).group(1)
    assert len(rev) <= 32
    pytest.importorskip("sqlalchemy")
    from app.models import Event
    assert "code_source_field" in Event.__table__.columns
