"""Fase 6 del bloque de diciembre (docs/30): asamblea (módulo del kiosco): votantes con peso, poderes, preguntas y votos. Solo ADITIVA.

assembly_configs     una por evento: regla de quórum, tope de poderes, área delimitada y código de la pantalla pública
assembly_voters      persona del evento que vota: unidad, peso (coeficiente), peso extra, enlace personal y a quién le dio poder
assembly_questions   preguntas en orden, con su tipo, sus opciones y la mayoría que exigen
assembly_votes       votos: uno por votante y pregunta; solo se INSERTAN (nunca se cambian ni se borran); anulados si fueron fuera del área

Escrita a mano; sin SET de sesión (pooler de Neon). Id <= 32 caracteres.

Revision ID: 0179_asamblea
Revises: 0178_bingo
"""
import sqlalchemy as sa
from alembic import op

revision = "0179_asamblea"
down_revision = "0178_bingo"
branch_labels = None
depends_on = None

WEIGHT = sa.Numeric(12, 4)


def upgrade() -> None:
    have = set(sa.inspect(op.get_bind()).get_table_names())
    if "assembly_configs" not in have:
        op.create_table(
            "assembly_configs",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False, unique=True),
            sa.Column("settings_json", sa.Text(), nullable=True),
            sa.Column("display_token", sa.String(64), nullable=True, unique=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )
    if "assembly_voters" not in have:
        op.create_table(
            "assembly_voters",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("user_id", sa.String(), nullable=False),
            sa.Column("name", sa.String(200), nullable=True),
            sa.Column("unit", sa.String(80), nullable=True),
            sa.Column("weight", WEIGHT, nullable=False, server_default="1"),
            sa.Column("extra_weight", WEIGHT, nullable=False, server_default="0"),
            sa.Column("extra_note", sa.String(200), nullable=True),
            sa.Column("token", sa.String(64), nullable=False, unique=True),
            sa.Column("proxy_voter_id", sa.Integer(), sa.ForeignKey("assembly_voters.id", ondelete="SET NULL"), nullable=True),
            sa.Column("proxy_file_key", sa.String(), nullable=True),
            sa.Column("proxy_file_name", sa.String(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("event_id", "user_id", name="uq_assembly_voters_person"),
        )
    if "assembly_questions" not in have:
        op.create_table(
            "assembly_questions",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("text", sa.String(500), nullable=False),
            sa.Column("kind", sa.String(10), nullable=False, server_default="yes_no"),
            sa.Column("options_json", sa.Text(), nullable=False),
            sa.Column("majority", sa.String(10), nullable=False, server_default="simple"),
            sa.Column("majority_percent", sa.Numeric(5, 2), nullable=False, server_default="50"),
            sa.Column("secret", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("status", sa.String(8), nullable=False, server_default="draft"),
            sa.Column("opened_at", sa.DateTime(), nullable=True),
            sa.Column("closed_at", sa.DateTime(), nullable=True),
            sa.Column("result_json", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        )
    if "assembly_votes" not in have:
        op.create_table(
            "assembly_votes",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("question_id", sa.Integer(), sa.ForeignKey("assembly_questions.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("voter_id", sa.Integer(), sa.ForeignKey("assembly_voters.id", ondelete="CASCADE"), nullable=False),
            sa.Column("cast_by_voter_id", sa.Integer(), nullable=True),
            sa.Column("options_json", sa.String(400), nullable=False),
            sa.Column("weight", WEIGHT, nullable=False),
            sa.Column("via", sa.String(10), nullable=False, server_default="phone"),
            sa.Column("status", sa.String(10), nullable=False, server_default="valid"),
            sa.Column("annul_reason", sa.String(120), nullable=True),
            sa.Column("lat", sa.Float(), nullable=True),
            sa.Column("lng", sa.Float(), nullable=True),
            sa.Column("operator_id", sa.Integer(), sa.ForeignKey("staff_users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("question_id", "voter_id", name="uq_assembly_votes_once"),
        )


def downgrade() -> None:
    for t in ("assembly_votes", "assembly_questions", "assembly_voters", "assembly_configs"):
        op.drop_table(t)
