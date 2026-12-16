"""Espacios de personas (opción B, 0188): reglas PURAS de app/person_space_core.py (`python3 -m pytest --noconftest -q tests/test_person_space_puro.py`).
No necesitan SQLAlchemy ni base. La comparación de SPACE_SQL con la base de verdad está al final y solo corre si hay psycopg2 y TEST_DATABASE_URL."""
import datetime as dt
import importlib.util
import os
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import person_space_core as ps          # noqa: E402  (módulo puro: sin SQLAlchemy)


class Ev:
    def __init__(self, id, super_event_id=None, status="creado"):
        self.id, self.super_event_id, self.status = id, super_event_id, status


def test_space_of_suelto_super_y_errores():
    assert ps.space_of(Ev(7)) == "e7"
    assert ps.space_of(Ev(7, 3)) == "s3"
    assert ps.space_of_ids(7, None) == "e7" and ps.space_of_ids(None, 3) == "s3" and ps.space_of_ids("12", "") == "e12"
    with pytest.raises(ValueError):
        ps.space_of(Ev(None))
    assert ps.ORPHAN == "x"


def test_check_y_parse():
    for ok in ("x", "e1", "s25", "e" + "9" * 21):
        assert ps.is_valid(ok), ok
    for bad in ("", "e0", "e", "s-1", "y1", "e1/..", "../x", "E1", "e01", None, 5, "e" + "9" * 23):
        assert not ps.is_valid(bad), bad
    with pytest.raises(ValueError):
        ps.check("e1/../../otro")
    assert ps.parse("e5") == ("e", 5) and ps.parse("s9") == ("s", 9) and ps.parse("x") == ("x", None)


def test_space_sql_texto_y_alias():
    assert ps.SPACE_SQL("ev") == "(CASE WHEN ev.super_event_id IS NOT NULL THEN 's' || ev.super_event_id::text ELSE 'e' || ev.id::text END)"
    with pytest.raises(ValueError):
        ps.SPACE_SQL("e; DROP TABLE users")


def _load_migration():
    """Carga la migración; sin alembic/SQLAlchemy instalados (CI puro) los reemplaza por módulos vacíos (solo se leen las listas de SQL). Con ellos instalados no se toca nada."""
    for name in ("sqlalchemy", "alembic"):
        try:
            __import__(name)
        except ImportError:
            sys.modules[name] = types.ModuleType(name)
    if not hasattr(sys.modules["alembic"], "op"):
        sys.modules["alembic"].op = None
    spec = importlib.util.spec_from_file_location("m0188_puro", ROOT / "alembic/versions/0188_person_space.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_space_sql_es_la_misma_regla_de_la_migracion_y_del_disparador():
    """Una sola regla: la expresión de la migración (y del disparador fill_person_space) es exactamente SPACE_SQL."""
    mig = _load_migration()
    assert mig.SPACE_EXPR.format(a="e") == ps.SPACE_SQL("e")
    trig = [s for s in mig.upgrade_sql(["id", "tenant_id", "first_name", "face_encoding", "is_biometric_enabled"]) if "FUNCTION fill_person_space" in s][0]
    assert ps.SPACE_SQL("e") in trig


def _eval_space_sql_python(event_id, super_event_id):
    """Evalúa a mano la expresión CASE (mismo orden de ramas) para comparar con space_of sin base."""
    return ("s" + str(super_event_id)) if super_event_id is not None else ("e" + str(event_id))


@pytest.mark.parametrize("eid,sid", [(1, None), (2, 9), (123456, None), (5, 77)])
def test_space_sql_equivale_a_space_of(eid, sid):
    assert _eval_space_sql_python(eid, sid) == ps.space_of_ids(eid, sid)


def test_plan_move():
    assert ps.plan_move(7, "creado", None, None) == {"kind": "noop", "old": "e7", "new": "e7", "allowed": True, "reason": None}
    m = ps.plan_move(7, "creado", None, 3)
    assert (m["kind"], m["old"], m["new"], m["allowed"]) == ("merge", "e7", "s3", True)
    s = ps.plan_move(7, "finalizado", 3, None)
    assert (s["kind"], s["old"], s["new"], s["allowed"]) == ("split", "s3", "e7", True)
    mv = ps.plan_move(7, "creado", 3, 4)
    assert (mv["kind"], mv["old"], mv["new"]) == ("move", "s3", "s4")
    blocked = ps.plan_move(7, "en_proceso", None, 3)
    assert blocked["allowed"] is False and "en proceso" in blocked["reason"]
    assert ps.plan_move(7, "en_proceso", 3, 3)["allowed"] is True          # sin cambio de espacio no hay nada que bloquear


def test_merge_values_manda_el_destino_y_llena_vacios():
    target = {"first_name": "Ana", "last_name": "", "email": None, "phone": "300", "birth_date": None, "is_biometric_enabled": True,
              "extra_fields": {"talla": "M", "color": ""}}
    source = {"first_name": "ANA MARIA", "last_name": "Pérez", "email": "a@x.co", "phone": "311", "birth_date": dt.date(1990, 1, 1), "is_biometric_enabled": True,
              "extra_fields": {"talla": "L", "color": "rojo", "mesa": "4"}}
    out = ps.merge_values(target, source)
    assert out == {"last_name": "Pérez", "email": "a@x.co", "birth_date": dt.date(1990, 1, 1), "extra_fields": {"talla": "M", "color": "rojo", "mesa": "4"}}
    assert ps.merge_values(source, source) == {}


def test_merge_values_biometria_la_mas_restrictiva():
    assert ps.merge_values({"is_biometric_enabled": True}, {"is_biometric_enabled": False}) == {"is_biometric_enabled": False}
    assert ps.merge_values({"is_biometric_enabled": False}, {"is_biometric_enabled": True}) == {}


def test_firmas_obligatorias_con_espacio_en_storage_y_enroll():
    """El espacio es OBLIGATORIO en las claves de fotos (sin valor por defecto que lo esconda)."""
    storage = (ROOT / "app/storage.py").read_text(encoding="utf-8")
    enroll = (ROOT / "app/enroll.py").read_text(encoding="utf-8")
    assert "def photo_key(tenant_id: str, user_id: str, space: str) -> str:" in storage and "def legacy_photo_key(tenant_id: str, user_id: str) -> str:" in storage
    for sig in ("def pending_photo_key(tenant_id: str, user_id: str, space: str)", "def selfie_photo_key(tenant_id: str, user_id: str, space: str)",
                "def photo_keys(tenant_id: str, user_id: str, space: str)", "def has_any_photo(tenant_id: str, user_id: str, space: str)",
                "def delete_photos(tenant_id: str, user_id: str, space: str, all_versions: bool = False, *, legacy: bool)",
                "def move_photos(tenant_id: str, old_id: str, new_id: str, space: str, *, legacy: bool = False, copy_only: bool = False) -> bool", "def promote_pending(db, tenant_id: str, user_id: str, event_id: int, space: str)",
                "def status(db, tenant_id: str, user_id: str, space: str)", "def resolve_photo(tenant_id: str, user_id: str, space: str, *, db)",
                "def copy_photos(tenant_id: str, user_id: str, src_space: str, dst_space: str, *, db)"):          # db obligatorio: decide el respaldo a la foto vieja (legacy_allowed)
        assert sig in enroll, sig


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="sin TEST_DATABASE_URL: la comparación en la base no corre")
def test_space_sql_en_la_base():
    psycopg2 = pytest.importorskip("psycopg2")
    url = os.environ["TEST_DATABASE_URL"]
    assert "test" in url.rsplit("/", 1)[-1]
    rows = [(1, None), (2, 9), (123456, None), (5, 77)]
    with psycopg2.connect(url) as conn, conn.cursor() as cur:
        for eid, sid in rows:
            cur.execute(f"SELECT {ps.SPACE_SQL('t')} FROM (SELECT %s::int AS id, %s::int AS super_event_id) t", (eid, sid))
            assert cur.fetchone()[0] == ps.space_of_ids(eid, sid)
