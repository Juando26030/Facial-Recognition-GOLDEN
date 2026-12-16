"""Migración 0188 (espacios de personas, opción B).

Parte pura (`python3 -m pytest --noconftest -q tests/test_migracion_0188.py`): cadena, id <= 32, sin SET de sesión ni tablas temporales, las 5 hijas y el downgrade.
Parte con base (con la suite normal: alembic + SQLAlchemy + Postgres): base APARTE `<base de pruebas>_mig0188` (siempre con «test» en el nombre), baja a 0187, siembra
personas en eventos sueltos y en un super evento, sube a 0188 y comprueba el reparto (espacio hogar, copias con/sin rostro, huérfanas, accesos sin evento, disparador,
ON UPDATE CASCADE); después baja otra vez a 0187 y comprueba que queda una fila por cédula. Si no hay base alcanzable se salta."""
import importlib.util
import os
import re
import sys
import types
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import pytest

ROOT = Path(__file__).resolve().parent.parent
MIG = ROOT / "alembic/versions/0188_person_space.py"
CHILDREN = ("event_attendees", "access_logs", "print_logs", "area_movements", "inventory_deliveries")


def _load():
    for name in ("sqlalchemy", "alembic"):
        try:
            __import__(name)
        except ImportError:
            sys.modules[name] = types.ModuleType(name)
    if not hasattr(sys.modules["alembic"], "op"):
        sys.modules["alembic"].op = None
    spec = importlib.util.spec_from_file_location("m0188_test", MIG)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


USER_COLS = ["id", "tenant_id", "first_name", "last_name", "role", "entity", "phone", "email", "opt_1", "opt_2", "extra_fields", "face_encoding", "birth_date",
             "is_biometric_enabled", "biometric_consent_at", "face_captured_at", "biometric_consent_source"]


# ------------------------------------------------------------------ parte pura
def test_cadena_e_id():
    src = MIG.read_text(encoding="utf-8")
    rev = re.search(r'^revision = "([^"]+)"', src, re.M).group(1)
    down = re.search(r'^down_revision = "([^"]+)"', src, re.M).group(1)
    assert rev == "0188_person_space" and len(rev) <= 32 and down == "0187_code_source_field"
    others = [f.name for f in (ROOT / "alembic/versions").glob("*.py") if f.name != MIG.name and 'down_revision = "0187_code_source_field"' in f.read_text(encoding="utf-8")]
    assert others == []                                                    # nadie más cuelga de 0187: una sola cabeza


def test_sql_sin_set_de_sesion_ni_temporales_y_completo():
    mod = _load()
    up, down = mod.upgrade_sql(USER_COLS), mod.downgrade_sql()
    for s in up + down:
        assert not re.match(r"\s*SET\s", s, re.I) and "SET SESSION" not in s.upper() and "SET LOCAL" not in s.upper(), s
        assert "TEMP " not in s.upper() and "TEMPORARY" not in s.upper(), s
        assert "LISTEN" not in s.upper() and "pg_advisory" not in s, s
    joined = "\n".join(up)
    assert "PRIMARY KEY (tenant_id, space_key, id)" in joined and "CREATE INDEX IF NOT EXISTS ix_users_id ON users (tenant_id, id)" in joined
    for t in CHILDREN:
        assert f"ADD CONSTRAINT fk_{t}_user FOREIGN KEY (user_id, tenant_id, space_key)" in joined and "ON UPDATE CASCADE NOT VALID" in joined
        assert f"VALIDATE CONSTRAINT fk_{t}_user" in joined and f"ix_{t}_person ON {t} (tenant_id, space_key, user_id)" in joined
        assert f"CREATE TRIGGER trg_{t}_space BEFORE INSERT ON {t} FOR EACH ROW WHEN (NEW.space_key IS NULL)" in joined
        nn = f"ALTER TABLE {t} ALTER COLUMN space_key SET NOT NULL"
        assert (nn in joined) == (t != "access_logs"), t
    assert up[-1].startswith("DROP TABLE IF EXISTS _ev_space")                # las auxiliares no quedan
    # el rostro solo viaja a una copia con aceptación vigente y biometría habilitada
    assert "CASE WHEN a.sk IS NOT NULL AND u.is_biometric_enabled THEN u.face_encoding END" in joined
    assert "l.reason = 'consent' AND l.accepted_biometric AND l.confirmed_adult" in joined
    # I2: la fila hogar sin aceptación en su espacio pierde el rostro (salvo pre-cálculo de carga masiva), DESPUÉS de las copias
    i_copy = next(i for i, x in enumerate(up) if x.lstrip().startswith("INSERT INTO users"))
    i_home = next(i for i, x in enumerate(up) if "IS DISTINCT FROM 'carga_masiva'" in x)
    assert i_home > i_copy
    i_tenant = next(i for i, x in enumerate(up) if x.startswith("UPDATE access_logs a SET tenant_id = e.tenant_id"))
    assert i_tenant < next(i for i, x in enumerate(up) if x.startswith("CREATE TABLE _ps "))
    d = "\n".join(down)
    assert "PRIMARY KEY (id, tenant_id)" in d and "DROP FUNCTION IF EXISTS fill_person_space()" in d
    for t in CHILDREN:
        assert f"{t}_user_id_tenant_id_fkey FOREIGN KEY (user_id, tenant_id) REFERENCES users (id, tenant_id)" in d


def test_columnas_desconocidas_de_users_se_copian_igual():
    mod = _load()
    ins = [s for s in mod.upgrade_sql(USER_COLS + ["nueva_col"]) if s.lstrip().startswith("INSERT INTO users")][0]
    assert "nueva_col" in ins and "u.nueva_col" in ins


# ------------------------------------------------------------------ parte con base
def _scratch_url():
    base = os.getenv("TEST_DATABASE_URL") or os.getenv("DATABASE_URL")
    if not base:
        pytest.skip("sin DATABASE_URL/TEST_DATABASE_URL")
    parts = urlsplit(base)
    name = parts.path.lstrip("/") or "golden"
    name = (name if "test" in name else name + "_test") + "_mig0188"
    assert "test" in name
    return urlunsplit(parts._replace(path="/" + name)), name, urlunsplit(parts._replace(path="/postgres"))


T = True
F = False
SEED = [          # (tabla, filas): las columnas NOT NULL sin valor por defecto que no se den aquí las llena _insert con un valor neutro
    ("tenants", [dict(id="acme", client_code="Cacme", name="ACME"), dict(id="otro", client_code="Cotro", name="OTRO")]),
    ("super_events", [dict(id=1, tenant_id="acme", name="Super")]),
    ("events", [dict(id=1, tenant_id="acme", event_code="EV1", name="Uno", status="creado", super_event_id=None),
                dict(id=2, tenant_id="acme", event_code="EV2", name="Dos", status="creado", super_event_id=None),
                dict(id=3, tenant_id="acme", event_code="EV3", name="Tres", status="creado", super_event_id=1),
                dict(id=4, tenant_id="acme", event_code="EV4", name="Cuatro", status="creado", super_event_id=1),
                dict(id=5, tenant_id="otro", event_code="EV5", name="Cinco", status="creado", super_event_id=None)]),
    ("event_areas", [dict(id=1, event_id=4, name="Z")]),
    ("inventory_items", [dict(id=1, event_id=2, name="Kit", initial_qty=10)]),
    ("users", [dict(id="100", tenant_id="acme", first_name="Ana", extra_fields='{"a": "1"}', face_encoding="F100", is_biometric_enabled=T, face_captured_at="2026-12-01"),
               dict(id="200", tenant_id="acme", first_name="Beto", face_encoding="F200", is_biometric_enabled=T, face_captured_at="2026-12-01"),
               dict(id="300", tenant_id="acme", first_name="Caro", face_encoding="F300", is_biometric_enabled=T),
               dict(id="400", tenant_id="acme", first_name="Dani", is_biometric_enabled=T),
               dict(id="500", tenant_id="acme", first_name="Eva", is_biometric_enabled=T),
               dict(id="600", tenant_id="acme", first_name="Menor", face_encoding="F600", is_biometric_enabled=F),
               dict(id="700", tenant_id="acme", first_name="Masiva", face_encoding="F700", is_biometric_enabled=T, biometric_consent_source="carga_masiva",
                    biometric_consent_at="2026-12-01", face_captured_at="2026-12-01"),
               dict(id="800", tenant_id="acme", first_name="SinAcept", face_encoding="F800", is_biometric_enabled=T, biometric_consent_source="kiosko",
                    biometric_consent_at="2026-12-01", face_captured_at="2026-12-01"),
               dict(id="100", tenant_id="otro", first_name="AnaOtro", face_encoding="FO", is_biometric_enabled=T)]),
    ("event_attendees", [dict(event_id=e, user_id=u, tenant_id=t) for e, u, t in
                         ((1, "100", "acme"), (2, "100", "acme"), (3, "100", "acme"), (3, "200", "acme"), (4, "200", "acme"),
                          (1, "400", "acme"), (1, "600", "acme"), (2, "600", "acme"), (5, "100", "otro"), (2, "700", "acme"), (2, "800", "acme"))]),
    ("access_logs", [dict(tenant_id="acme", user_id=u, event_id=e) for u, e in (("100", 1), ("400", None), ("500", None), (None, None), ("200", 4))]
                    + [dict(tenant_id=None, user_id="200", event_id=3)]),          # acceso viejo sin cliente: toma el de su evento antes de repartir
    ("print_logs", [dict(tenant_id="acme", user_id="100", event_id=3)]),
    ("area_movements", [dict(event_id=4, area_id=1, user_id="200", tenant_id="acme", direction="in")]),
    ("inventory_deliveries", [dict(event_id=2, item_id=1, batch_id="b1", user_id="100", tenant_id="acme", qty=1)]),
    ("audit_consent_logs", [dict(id=i, tenant_id="acme", user_id=u, cedula_hash="h", event_id=e, consent_timestamp_utc=ts, consent_version="v", legal_text_hash="h",
                                 accepted_biometric=acc, confirmed_adult=T, reason=r) for i, u, e, ts, acc, r in
                            (("a1", "100", 2, "2026-12-01", T, "consent"), ("a2", "100", 1, "2026-12-01", T, "consent"), ("a3", "100", 1, "2026-12-02", F, "revocation"),
                             ("a4", "200", 4, "2026-12-01", T, "consent"), ("a5", "600", 1, "2026-12-01", T, "consent"), ("a6", "600", 2, "2026-12-01", T, "consent"))]),
]

_NEUTRAL = {"boolean": False, "integer": 0, "bigint": 0, "smallint": 0, "numeric": 0, "double precision": 0, "real": 0, "date": "2026-01-01",
            "timestamp without time zone": "2026-01-01", "timestamp with time zone": "2026-01-01"}


def _insert(c, sa, table, row):
    """INSERT con las columnas dadas + un valor neutro para cada NOT NULL sin valor por defecto que falte (el esquema real de 0187 tiene muchas)."""
    need = c.execute(sa.text("""SELECT column_name, data_type FROM information_schema.columns
                                WHERE table_name = :t AND is_nullable = 'NO' AND column_default IS NULL AND is_identity = 'NO'"""), {"t": table}).all()
    row = dict(row)
    for col, typ in need:
        if col not in row:
            row[col] = _NEUTRAL.get(typ, "")
    cols = list(row)
    c.execute(sa.text(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(':' + k for k in cols)})"), row)


def test_upgrade_y_downgrade_con_datos(monkeypatch):
    pytest.importorskip("sqlalchemy")
    pytest.importorskip("alembic")
    psycopg2 = pytest.importorskip("psycopg2")
    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config

    url, name, admin = _scratch_url()
    try:
        conn = psycopg2.connect(admin)
    except Exception:
        pytest.skip("Postgres no alcanzable")
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute(f'DROP DATABASE IF EXISTS "{name}"')
        cur.execute(f'CREATE DATABASE "{name}"')
    conn.close()
    monkeypatch.setenv("DIRECT_DATABASE_URL", url)          # alembic/env.py usa esta primero: la base de pruebas normal no se toca
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    eng = sa.create_engine(url)
    try:
        command.upgrade(cfg, "0187_code_source_field")
        with eng.begin() as c:
            for table, rows in SEED:
                for row in rows:
                    _insert(c, sa, table, row)
        command.upgrade(cfg, "0188_person_space")
        with eng.begin() as c:
            users = {(r[0], r[1], r[2]): (r[3], r[4]) for r in c.execute(sa.text(
                "SELECT tenant_id, space_key, id, face_encoding IS NOT NULL, face_captured_at IS NOT NULL FROM users"))}
            assert users == {
                ("acme", "e2", "100"): (True, True),       # hogar: aceptación vigente en el evento 2
                ("acme", "e1", "100"): (False, False),     # revocó en el evento 1: copia sin rostro
                ("acme", "s1", "100"): (False, False),     # super evento sin aceptación: copia sin rostro
                ("acme", "s1", "200"): (True, True),       # una sola fila para los dos eventos del super evento
                ("acme", "x", "300"): (True, False),       # sin ningún evento: huérfana
                ("acme", "e1", "400"): (False, False),
                ("acme", "x", "500"): (False, False),      # solo un acceso sin evento
                ("acme", "e2", "600"): (False, False),     # menor: la original se queda en el hogar SIN rostro (I2: biometría deshabilitada)
                ("acme", "e1", "600"): (False, False),     # ... y la copia no lleva rostro (is_biometric_enabled = false)
                ("acme", "e2", "700"): (True, True),       # pre-cálculo de carga masiva: el hogar lo conserva aunque no haya aceptación
                ("acme", "e2", "800"): (False, True),      # I2: sin aceptación en su espacio el hogar pierde el rostro (se conserva la hora de captura: reloj de retención)
                ("otro", "e5", "100"): (False, False),     # I2: sin aceptación en e5
            }
            assert c.execute(sa.text("SELECT tenant_id, space_key FROM access_logs WHERE event_id = 3")).one() == ("acme", "s1")
            acc = {(r[0], r[1]): r[2] for r in c.execute(sa.text("SELECT user_id, event_id, space_key FROM access_logs"))}
            assert acc[("400", None)] == "e1" and acc[("500", None)] == "x" and acc[(None, None)] is None and acc[("200", 4)] == "s1"
            for t in CHILDREN:
                assert c.execute(sa.text(f"SELECT count(*) FROM {t} WHERE space_key IS NULL AND user_id IS NOT NULL AND event_id IS NOT NULL")).scalar() == 0, t
            assert c.execute(sa.text("SELECT count(*) FROM information_schema.tables WHERE table_name LIKE '\\_ps%' OR table_name = '_ev_space'")).scalar() == 0
            # disparador: una inserción sin space_key lo saca del evento
            c.execute(sa.text("INSERT INTO event_attendees (event_id, user_id, tenant_id) VALUES (4, '100', 'acme')"))
            assert c.execute(sa.text("SELECT space_key FROM event_attendees WHERE event_id = 4 AND user_id = '100'")).scalar() == "s1"
            # ON UPDATE CASCADE: cambiar la cédula en un espacio arrastra a sus hijas y no toca los otros espacios
            c.execute(sa.text("UPDATE users SET id = '101' WHERE tenant_id = 'acme' AND space_key = 's1' AND id = '100'"))
            assert c.execute(sa.text("SELECT user_id FROM print_logs WHERE event_id = 3")).scalar() == "101"
            assert c.execute(sa.text("SELECT user_id FROM event_attendees WHERE event_id = 1 AND user_id IN ('100','101')")).scalar() == "100"
            c.execute(sa.text("UPDATE users SET id = '100' WHERE tenant_id = 'acme' AND space_key = 's1' AND id = '101'"))
            # la llave impide apuntar a una persona que no existe en ese espacio
            with pytest.raises(Exception):
                with c.begin_nested():
                    c.execute(sa.text("INSERT INTO event_attendees (event_id, user_id, tenant_id) VALUES (4, '400', 'acme')"))
        command.downgrade(cfg, "0187_code_source_field")
        with eng.begin() as c:
            rows = c.execute(sa.text("SELECT tenant_id, id, face_encoding FROM users ORDER BY 1, 2")).all()
            assert [(r[0], r[1]) for r in rows] == [("acme", "100"), ("acme", "200"), ("acme", "300"), ("acme", "400"), ("acme", "500"), ("acme", "600"), ("acme", "700"),
                                                    ("acme", "800"), ("otro", "100")]
            assert dict(((r[0], r[1]), r[2]) for r in rows)[("acme", "100")] == "F100"          # se queda la fila con rostro
            cols = {r[0] for r in c.execute(sa.text("SELECT column_name FROM information_schema.columns WHERE table_name = 'event_attendees'"))}
            assert "space_key" not in cols
    finally:
        eng.dispose()
        conn = psycopg2.connect(admin)
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute(f'DROP DATABASE IF EXISTS "{name}"')
        conn.close()
