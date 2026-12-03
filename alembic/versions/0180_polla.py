"""Fase 7 del bloque de diciembre (docs/30): polla (pronósticos de cualquier deporte o concurso). Solo ADITIVA.

pools              una polla: nombre, reglas de puntos, cierre, desempate, cobro y enlace público
pool_groups        subgrupos privados (por empresa o área) con su código
pool_phases        fases (grupos, octavos…) con su bono
pool_matches       enfrentamientos: A contra B con marcador, o una lista de opciones (preguntas especiales y trivia)
pool_participants  participantes con su enlace personal, pago y sus totales guardados (la tabla no se recalcula en cada vista)
pool_predictions   pronósticos: uno por participante y enfrentamiento

Escrita a mano; sin SET de sesión (pooler de Neon). Id <= 32 caracteres.

Revision ID: 0180_polla
Revises: 0179_asamblea
"""
import sqlalchemy as sa
from alembic import op

revision = "0180_polla"
down_revision = "0179_asamblea"
branch_labels = None
depends_on = None


def upgrade() -> None:
    have = set(sa.inspect(op.get_bind()).get_table_names())
    if "pools" not in have:
        op.create_table(
            "pools",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("org_id", sa.Integer(), nullable=True, server_default="1"),
            sa.Column("name", sa.String(160), nullable=False),
            sa.Column("description", sa.String(600), nullable=True),
            sa.Column("token", sa.String(64), nullable=False, unique=True),
            sa.Column("status", sa.String(8), nullable=False, server_default="draft"),
            sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="SET NULL"), nullable=True),
            sa.Column("settings_json", sa.Text(), nullable=True),
            sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("staff_users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("archived_at", sa.DateTime(), nullable=True),
        )
    if "pool_groups" not in have:
        op.create_table(
            "pool_groups",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("pool_id", sa.Integer(), sa.ForeignKey("pools.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("code", sa.String(24), nullable=False),
            sa.UniqueConstraint("pool_id", "code", name="uq_pool_groups_code"),
        )
    if "pool_phases" not in have:
        op.create_table(
            "pool_phases",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("pool_id", sa.Integer(), sa.ForeignKey("pools.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("bonus_points", sa.Integer(), nullable=False, server_default="0"),
        )
    if "pool_matches" not in have:
        op.create_table(
            "pool_matches",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("pool_id", sa.Integer(), sa.ForeignKey("pools.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("phase_id", sa.Integer(), sa.ForeignKey("pool_phases.id", ondelete="SET NULL"), nullable=True),
            sa.Column("kind", sa.String(8), nullable=False, server_default="versus"),
            sa.Column("title", sa.String(300), nullable=True),
            sa.Column("home", sa.String(120), nullable=True),
            sa.Column("away", sa.String(120), nullable=True),
            sa.Column("options_json", sa.Text(), nullable=True),
            sa.Column("points", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("starts_at", sa.DateTime(), nullable=True),
            sa.Column("result_json", sa.String(200), nullable=True),
            sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        )
    if "pool_participants" not in have:
        op.create_table(
            "pool_participants",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("pool_id", sa.Integer(), sa.ForeignKey("pools.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("group_id", sa.Integer(), sa.ForeignKey("pool_groups.id", ondelete="SET NULL"), nullable=True),
            sa.Column("name", sa.String(160), nullable=False),
            sa.Column("email", sa.String(200), nullable=True),
            sa.Column("doc_enc", sa.Text(), nullable=True),
            sa.Column("doc_hash", sa.String(64), nullable=True),
            sa.Column("token", sa.String(64), nullable=False, unique=True),
            sa.Column("paid", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("pay_ref", sa.String(60), nullable=True),
            sa.Column("paid_at", sa.DateTime(), nullable=True),
            sa.Column("points", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("exact_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("hit_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("joined_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("pool_id", "doc_hash", name="uq_pool_participants_doc"),
        )
    if "pool_predictions" not in have:
        op.create_table(
            "pool_predictions",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("match_id", sa.Integer(), sa.ForeignKey("pool_matches.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("participant_id", sa.Integer(), sa.ForeignKey("pool_participants.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("guess_json", sa.String(120), nullable=False),
            sa.Column("joker", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("points", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("hit", sa.String(8), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("match_id", "participant_id", name="uq_pool_predictions_once"),
        )


def downgrade() -> None:
    for t in ("pool_predictions", "pool_participants", "pool_matches", "pool_phases", "pool_groups", "pools"):
        op.drop_table(t)
