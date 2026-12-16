"""Espacios de personas (opción B, 15-dic-2026): cada evento con su propia base de personas; solo se comparten dentro de un super evento.

users.space_key   'e<evento>' (evento suelto) | 's<super evento>' (todos sus eventos) | 'x' (filas sin ningún evento). Llave nueva de users: (tenant_id, space_key, id).
                  Regla única en app/person_space_core.py (space_of / SPACE_SQL); este archivo la repite en SQL.
5 hijas           event_attendees, access_logs, print_logs, area_movements, inventory_deliveries: columna space_key (NOT NULL salvo access_logs) y llave foránea
                  de 3 columnas fk_<tabla>_user → users(id, tenant_id, space_key) ON UPDATE CASCADE; índice ix_<tabla>_person (tenant_id, space_key, user_id).
fill_person_space disparador BEFORE INSERT en las 5 hijas: si no viene space_key lo saca de event_id (accesos sin evento o anónimos quedan en NULL).

Cómo se reparten las personas que ya existen:
  1. Cada persona queda en cada espacio que la usa (cualquier fila hija con evento). Su fila ORIGINAL se queda en el «espacio hogar»: el que tiene una aceptación
     biométrica vigente (si hay) y, entre esos, el del evento más reciente. El resto de espacios recibe una COPIA: con rostro (vector, constancia y hora de captura)
     solo si en ese espacio hay aceptación vigente y `is_biometric_enabled`; sin rostro en otro caso. La fila hogar conserva su rostro solo con aceptación vigente
     en su espacio o si es pre-cálculo de carga masiva (I2, 16-dic-2026).
  2. Personas sin ninguna fila hija con evento → 'x' (huérfanas). Los accesos sin evento apuntan al espacio hogar de la persona (o a 'x').
  3. Las fotos NO se mueven: siguen en la clave vieja (sin espacio) y app/enroll.resolve_photo las usa de respaldo; las reparte app/photo_split.py (solo, cada
     día, antes de la purga; o a mano: `python -m app.ops_runner split-photos`).

Escrita a mano; sin SET de sesión (pooler de Neon), sin tablas temporales (las auxiliares _ev_space/_ps/_ps_acc/_ps_home son tablas normales que se borran al final).
Id <= 32 caracteres. Downgrade: deja UNA fila por (cliente, cédula) — la que tenga rostro; si no, la de un espacio real — y PIERDE las diferencias entre espacios.
Además, tras un downgrade: (a) se pierde el acceso a las fotos tomadas o separadas DESPUÉS de 0188 (viven en `known_people/<espacio>/`, que el código viejo no
lee; los objetos siguen en el bucket hasta que la purga o una limpieza manual los borre), y (b) los accesos que 0188 anonimizó (user_id = NULL al borrar un
espacio o un evento) NO se restauran.

Revision ID: 0188_person_space
Revises: 0187_code_source_field
"""
import sqlalchemy as sa
from alembic import op

revision = "0188_person_space"
down_revision = "0187_code_source_field"
branch_labels = None
depends_on = None

CHILDREN = ("event_attendees", "access_logs", "print_logs", "area_movements", "inventory_deliveries")
NULLABLE = ("access_logs",)
BIO = ("face_encoding", "biometric_consent_at", "biometric_consent_source", "face_captured_at")
SPACE_EXPR = "(CASE WHEN {a}.super_event_id IS NOT NULL THEN 's' || {a}.super_event_id::text ELSE 'e' || {a}.id::text END)"   # = person_space_core.SPACE_SQL
AUX = ("_ev_space", "_ps", "_ps_acc", "_ps_home")


def _children_union() -> str:
    return " UNION ALL ".join(f"SELECT tenant_id, user_id, event_id FROM {t} WHERE event_id IS NOT NULL AND user_id IS NOT NULL" for t in CHILDREN)


def upgrade_sql(user_cols) -> list:
    """Sentencias del upgrade, en orden. `user_cols` = columnas actuales de `users` (se leen de la base: una columna que no conozca este archivo se copia igual)."""
    plain = [c for c in user_cols if c not in BIO and c not in ("id", "tenant_id", "space_key")]
    bio = [c for c in BIO if c in user_cols]
    ins_cols = ["id", "tenant_id", "space_key"] + plain + bio
    sel = ["u.id", "u.tenant_id", "p.sk"] + [f"u.{c}" for c in plain] + [f"CASE WHEN a.sk IS NOT NULL AND u.is_biometric_enabled THEN u.{c} END" for c in bio]
    s = [f"DROP TABLE IF EXISTS {', '.join(AUX)}",
         "ALTER TABLE users ADD COLUMN IF NOT EXISTS space_key varchar(24)"]
    s += [f"ALTER TABLE {t} ADD COLUMN IF NOT EXISTS space_key varchar(24)" for t in CHILDREN]
    # accesos viejos sin cliente: toman el de su evento ANTES de repartir (si no, no contarían para el espacio y su llave no cuadraría con la persona)
    s.append("UPDATE access_logs a SET tenant_id = e.tenant_id FROM events e WHERE a.tenant_id IS NULL AND a.event_id = e.id")
    # --- auxiliares
    s += [f"CREATE TABLE _ev_space AS SELECT e.id AS event_id, e.tenant_id, {SPACE_EXPR.format(a='e')} AS sk FROM events e",
          "CREATE UNIQUE INDEX ix__ev_space ON _ev_space (event_id)",
          f"""CREATE TABLE _ps AS
              SELECT c.tenant_id, c.user_id, es.sk, max(c.event_id) AS last_ev
              FROM ({_children_union()}) c JOIN _ev_space es ON es.event_id = c.event_id
              WHERE c.tenant_id IS NOT NULL
              GROUP BY c.tenant_id, c.user_id, es.sk""",
          """CREATE TABLE _ps_acc AS
              SELECT DISTINCT l.tenant_id, l.user_id, es.sk
              FROM (SELECT DISTINCT ON (tenant_id, user_id, event_id) tenant_id, user_id, event_id, reason, accepted_biometric, confirmed_adult
                    FROM audit_consent_logs ORDER BY tenant_id, user_id, event_id, consent_timestamp_utc DESC, id DESC) l
              JOIN _ev_space es ON es.event_id = l.event_id
              WHERE l.reason = 'consent' AND l.accepted_biometric AND l.confirmed_adult""",
          """CREATE TABLE _ps_home AS
              SELECT DISTINCT ON (p.tenant_id, p.user_id) p.tenant_id, p.user_id, p.sk
              FROM _ps p LEFT JOIN _ps_acc a ON a.tenant_id = p.tenant_id AND a.user_id = p.user_id AND a.sk = p.sk
              ORDER BY p.tenant_id, p.user_id, (a.sk IS NOT NULL) DESC, p.last_ev DESC""",
          "CREATE UNIQUE INDEX ix__ps_home ON _ps_home (tenant_id, user_id)"]
    # --- soltar todas las llaves foráneas hacia users y su llave primaria (nombres reales leídos del catálogo)
    s.append("""DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT conrelid::regclass AS tbl, conname FROM pg_constraint WHERE contype = 'f' AND confrelid = 'users'::regclass LOOP
    EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I', r.tbl, r.conname);
  END LOOP;
  FOR r IN SELECT conname FROM pg_constraint WHERE contype = 'p' AND conrelid = 'users'::regclass LOOP
    EXECUTE format('ALTER TABLE users DROP CONSTRAINT %I', r.conname);
  END LOOP;
END $$""")
    # --- espacio hogar, huérfanas y copias
    s += ["UPDATE users u SET space_key = h.sk FROM _ps_home h WHERE h.tenant_id = u.tenant_id AND h.user_id = u.id AND u.space_key IS NULL",
          "UPDATE users SET space_key = 'x' WHERE space_key IS NULL",
          f"""INSERT INTO users ({', '.join(ins_cols)})
              SELECT {', '.join(sel)}
              FROM _ps p
              JOIN _ps_home h ON h.tenant_id = p.tenant_id AND h.user_id = p.user_id
              JOIN users u ON u.tenant_id = p.tenant_id AND u.id = p.user_id AND u.space_key = h.sk
              LEFT JOIN _ps_acc a ON a.tenant_id = p.tenant_id AND a.user_id = p.user_id AND a.sk = p.sk
              WHERE p.sk <> h.sk""",
          # I2 (16-dic-2026): la fila hogar tampoco conserva un rostro sin aceptación vigente EN SU ESPACIO, salvo el pre-cálculo de la carga masiva
          # (`biometric_consent_source = 'carga_masiva'`: declaración del organizador en un evento con pre-cálculo autorizado; faces._build lo usa solo con
          # `ungated`). Con `is_biometric_enabled = false` (menor) tampoco, como las copias. La hora de captura se conserva: es el reloj de retención de la foto que pudiera quedar (7 días / tope de 180). Va DESPUÉS de las copias
          # (que leen el rostro de la fila hogar). Decisión documentada en docs/35.
          """UPDATE users u SET face_encoding = NULL, biometric_consent_at = NULL, biometric_consent_source = NULL
              FROM _ps_home h
              WHERE h.tenant_id = u.tenant_id AND h.user_id = u.id AND h.sk = u.space_key
                AND (u.face_encoding IS NOT NULL OR u.biometric_consent_at IS NOT NULL OR u.biometric_consent_source IS NOT NULL)
                AND (u.is_biometric_enabled IS FALSE
                     OR (u.biometric_consent_source IS DISTINCT FROM 'carga_masiva'
                         AND NOT EXISTS (SELECT 1 FROM _ps_acc a WHERE a.tenant_id = h.tenant_id AND a.user_id = h.user_id AND a.sk = h.sk)))""",
          "ALTER TABLE users ALTER COLUMN space_key SET NOT NULL",
          "ALTER TABLE users ADD CONSTRAINT users_pkey PRIMARY KEY (tenant_id, space_key, id)",
          "CREATE INDEX IF NOT EXISTS ix_users_id ON users (tenant_id, id)"]
    # --- llenar las hijas
    s += [f"UPDATE {t} c SET space_key = es.sk FROM _ev_space es WHERE es.event_id = c.event_id AND c.space_key IS NULL AND c.user_id IS NOT NULL" for t in CHILDREN]
    s.append("""UPDATE access_logs a SET space_key = COALESCE((SELECT h.sk FROM _ps_home h WHERE h.tenant_id = a.tenant_id AND h.user_id = a.user_id), 'x')
                WHERE a.event_id IS NULL AND a.user_id IS NOT NULL AND a.space_key IS NULL""")
    s += [f"ALTER TABLE {t} ALTER COLUMN space_key SET NOT NULL" for t in CHILDREN if t not in NULLABLE]
    # --- llaves foráneas nuevas e índices. NOT VALID + VALIDATE solo acorta el bloqueo fuerte (ADD CONSTRAINT) en una base viva; aquí todo va en la MISMA
    # transacción de la migración, así que las tablas quedan bloqueadas hasta el final igual (correr 0188 en una ventana sin eventos en curso).
    for t in CHILDREN:
        s += [f"""ALTER TABLE {t} ADD CONSTRAINT fk_{t}_user FOREIGN KEY (user_id, tenant_id, space_key)
                  REFERENCES users (id, tenant_id, space_key) ON UPDATE CASCADE NOT VALID""",
              f"ALTER TABLE {t} VALIDATE CONSTRAINT fk_{t}_user",
              f"CREATE INDEX IF NOT EXISTS ix_{t}_person ON {t} (tenant_id, space_key, user_id)"]
    # --- disparador: space_key desde event_id cuando la inserción no lo trae
    s.append(f"""CREATE OR REPLACE FUNCTION fill_person_space() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.space_key IS NULL AND NEW.event_id IS NOT NULL AND NEW.user_id IS NOT NULL THEN
    SELECT {SPACE_EXPR.format(a='e')} INTO NEW.space_key FROM events e WHERE e.id = NEW.event_id;
  END IF;
  RETURN NEW;
END $$""")
    for t in CHILDREN:
        s += [f"DROP TRIGGER IF EXISTS trg_{t}_space ON {t}",
              f"CREATE TRIGGER trg_{t}_space BEFORE INSERT ON {t} FOR EACH ROW WHEN (NEW.space_key IS NULL) EXECUTE FUNCTION fill_person_space()"]
    s.append(f"DROP TABLE IF EXISTS {', '.join(AUX)}")
    return s


def downgrade_sql() -> list:
    s = []
    for t in CHILDREN:
        s += [f"DROP TRIGGER IF EXISTS trg_{t}_space ON {t}",
              f"ALTER TABLE {t} DROP CONSTRAINT IF EXISTS fk_{t}_user",
              f"DROP INDEX IF EXISTS ix_{t}_person"]
    s += ["DROP FUNCTION IF EXISTS fill_person_space()",
          # una fila por (cliente, cédula): la que tenga rostro; si no, la de un espacio real (no 'x'); después la de captura más reciente
          """DELETE FROM users u USING (
                SELECT tenant_id, id, space_key, row_number() OVER (PARTITION BY tenant_id, id
                       ORDER BY (face_encoding IS NOT NULL) DESC, (space_key <> 'x') DESC, face_captured_at DESC NULLS LAST, space_key DESC) AS rn
                FROM users) r
             WHERE r.tenant_id = u.tenant_id AND r.id = u.id AND r.space_key = u.space_key AND r.rn > 1""",
          "ALTER TABLE users DROP CONSTRAINT IF EXISTS users_pkey",
          "DROP INDEX IF EXISTS ix_users_id",
          "ALTER TABLE users DROP COLUMN space_key",
          "ALTER TABLE users ADD CONSTRAINT users_pkey PRIMARY KEY (id, tenant_id)"]
    for t in CHILDREN:
        s += [f"ALTER TABLE {t} DROP COLUMN IF EXISTS space_key",
              f"ALTER TABLE {t} ADD CONSTRAINT {t}_user_id_tenant_id_fkey FOREIGN KEY (user_id, tenant_id) REFERENCES users (id, tenant_id)"]
    return s


def upgrade() -> None:
    bind = op.get_bind()
    cols = [c["name"] for c in sa.inspect(bind).get_columns("users")]
    for stmt in upgrade_sql(cols):
        op.execute(stmt)          # «::text» no es un parámetro para text() de SQLAlchemy; no hay «:nombre» en estas sentencias


def downgrade() -> None:
    for stmt in downgrade_sql():
        op.execute(stmt)
