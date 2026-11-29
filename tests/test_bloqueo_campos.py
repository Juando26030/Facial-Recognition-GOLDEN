"""«Bloquear a digitadores» por campo (0171, 28-nov-2026): lógica pura + piezas estáticas. Las pruebas con base corren en CI."""
import re
from pathlib import Path
from types import SimpleNamespace

from app import field_locks as fl

ROOT = Path(__file__).resolve().parent.parent


def _cur():
    u = SimpleNamespace(id="1", first_name="Ana", last_name="Paz", role="G", entity="Acme", phone="300", email="a@b.c", opt_1=None, birth_date=None,
                        get_extras=lambda: {"opcional_1": "x"})
    a = SimpleNamespace(certificate=False, digital_contact="", code="", get_categories=lambda: ["VIP"])
    return fl.current_values(u, a)


CFG = [{"key": "id", "label": "Cédula", "edit_locked": True}, {"key": "phone", "label": "Celular", "edit_locked": True},
       {"key": "entity", "label": "Empresa", "edit_locked": False}]


def test_default_nothing_locked():
    assert fl.violations(SimpleNamespace(role="digitador"), [{"key": "id", "label": "Cédula"}], {"id": "9"}, _cur()) == []
    assert fl.cedula_locked(SimpleNamespace(role="digitador"), [{"key": "id", "label": "Cédula"}]) is None


def test_digitador_blocked_only_on_change():
    dig = SimpleNamespace(role="digitador")
    assert fl.violations(dig, CFG, {"phone": "300", "entity": "Otra"}, _cur()) == []
    assert fl.violations(dig, CFG, {"phone": "301"}, _cur()) == ["Celular"]


def test_coordinator_and_above_never_blocked():
    for role in ("coordinador", "comercial", "admin", "super_admin"):
        s = SimpleNamespace(role=role)
        assert fl.violations(s, CFG, {"phone": "999", "id": "5"}, _cur()) == []
        assert fl.cedula_locked(s, CFG) is None
    assert fl.cedula_locked(SimpleNamespace(role="digitador"), CFG)


def test_static_pieces():
    assert (ROOT / "alembic/versions/0171_field_edit_locked.py").exists()
    assert len("0171_field_edit_locked") <= 32
    api = (ROOT / "app/routers/api.py").read_text(encoding="utf-8")
    assert "field_locks.violations" in api and "field_locks.cedula_locked" in api
    assert 'require_role("admin")' not in re.search(r"def update_user_cedula.*?\n\):", api, re.S).group(0)
    assert "cfg-edit-locked" in (ROOT / "templates/kiosk_parametros.html").read_text(encoding="utf-8")
    assert "lockedForMe" in (ROOT / "static/js/directory.js").read_text(encoding="utf-8")


def test_db_digitador_free_by_default_and_blocked_by_flag(client, factory, db):
    from app.models import EventFieldConfig
    from tests.conftest import login
    digi = factory.staff("digitador", "9990002")
    ev = factory.event("en_proceso")
    factory.authorize(ev, digi)
    factory.person(ev, "1001", attend=True)
    login(client, "9990002")
    assert client.patch(f"/api/users/1001?event_id={ev.id}", json={"phone": "300"}).status_code == 200      # de fábrica nada bloqueado
    db.add(EventFieldConfig(event_id=ev.id, field_key="phone", field_type="text_short", edit_locked=True)); db.commit()
    r = client.patch(f"/api/users/1001?event_id={ev.id}", json={"phone": "311"})
    assert r.status_code == 403 and "Bloqueado" in r.json()["detail"]
    assert client.patch(f"/api/users/1001?event_id={ev.id}", json={"phone": "300", "role": "Otro"}).status_code == 200      # lo mismo no cuenta


def test_obligatorio_vacio_manda_sobre_bloqueado():
    """28-nov-2026: un campo bloqueado a digitadores pero OBLIGATORIO y vacío sí lo puede llenar; con valor sigue bloqueado."""
    dig = SimpleNamespace(role="digitador")
    cfg = [{"key": "phone", "label": "Celular", "edit_locked": True, "required": True}, {"key": "entity", "label": "Empresa", "edit_locked": True, "required": True}]
    cur = _cur()
    cur["phone"] = ""
    assert fl.violations(dig, cfg, {"phone": "311"}, cur) == []                   # vacío y obligatorio: lo llena
    assert fl.violations(dig, cfg, {"entity": "Otra"}, cur) == ["Empresa"]         # con valor: sigue bloqueado
    api = (ROOT / "app/routers/api.py").read_text(encoding="utf-8")
    body = api[api.index("def person_missing_required"):api.index("def missing_required_message")]
    assert 'not c.get("locked") or c.get("required")' in body          # obligatorio manda sobre fijo
    assert "emptyVal" in (ROOT / "static/js/directory.js").read_text(encoding="utf-8")
