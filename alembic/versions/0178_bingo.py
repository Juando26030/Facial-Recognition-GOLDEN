"""Fase 5 del bloque de diciembre (docs/30): bingo del evento (módulo del kiosco, como la ruleta). Solo ADITIVA.

bingo_configs   una por evento: ajustes (voz, tipos de cartón habilitados, fila de ganadores) y el código de la pantalla pública
bingo_cards     cartones: virtuales (la persona lo ve en su celular), impresos por Orum (PDF) o externos (comprados; se digitan sus números)
bingo_games     un juego: figura, modo, orden de las balotas (secreto), ritmo y resultado
bingo_claims    cada verificación de un cartón que hace el operador («¡bingo!»)

Escrita a mano; sin SET de sesión (pooler de Neon). Id <= 32 caracteres.

Revision ID: 0178_bingo
Revises: 0177_event_costs
"""
import sqlalchemy as sa
from alembic import op

revision = "0178_bingo"
down_revision = "0177_event_costs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    have = set(sa.inspect(op.get_bind()).get_table_names())
    if "bingo_configs" not in have:
        op.create_table(
            "bingo_configs",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False, unique=True),
            sa.Column("settings_json", sa.Text(), nullable=True),
            sa.Column("display_token", sa.String(64), nullable=True, unique=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )
    if "bingo_cards" not in have:
        op.create_table(
            "bingo_cards",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("number", sa.Integer(), nullable=False),
            sa.Column("kind", sa.String(10), nullable=False, server_default="virtual"),
            sa.Column("cells_json", sa.String(160), nullable=False),
            sa.Column("user_id", sa.String(), nullable=True),
            sa.Column("holder_name", sa.String(200), nullable=True),
            sa.Column("token", sa.String(64), nullable=True, unique=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("event_id", "number", name="uq_bingo_cards_number"),
        )
    if "bingo_games" not in have:
        op.create_table(
            "bingo_games",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("label", sa.String(120), nullable=True),
            sa.Column("pattern", sa.String(12), nullable=False, server_default="line"),
            sa.Column("pattern_cells", sa.String(120), nullable=True),
            sa.Column("mode", sa.String(16), nullable=False, server_default="all"),
            sa.Column("is_random", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("planned_card_id", sa.Integer(), nullable=True),
            sa.Column("order_json", sa.Text(), nullable=False),
            sa.Column("offsets_json", sa.Text(), nullable=True),
            sa.Column("pace", sa.String(8), nullable=False, server_default="auto"),
            sa.Column("interval_min", sa.Integer(), nullable=False, server_default="6"),
            sa.Column("interval_max", sa.Integer(), nullable=False, server_default="9"),
            sa.Column("status", sa.String(10), nullable=False, server_default="ready"),
            sa.Column("stop_at", sa.Integer(), nullable=True),
            sa.Column("manual_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("started_at", sa.DateTime(), nullable=True),
            sa.Column("paused_at", sa.DateTime(), nullable=True),
            sa.Column("paused_seconds", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("finished_at", sa.DateTime(), nullable=True),
            sa.Column("final_count", sa.Integer(), nullable=True),
            sa.Column("winners_json", sa.Text(), nullable=True),
            sa.Column("cards_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("staff_users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        )
    if "bingo_claims" not in have:
        op.create_table(
            "bingo_claims",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("game_id", sa.Integer(), sa.ForeignKey("bingo_games.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("card_number", sa.Integer(), nullable=False),
            sa.Column("valid", sa.Boolean(), nullable=False),
            sa.Column("at_ball", sa.Integer(), nullable=True),
            sa.Column("balls_drawn", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("checked_by_id", sa.Integer(), sa.ForeignKey("staff_users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        )


def downgrade() -> None:
    for t in ("bingo_claims", "bingo_games", "bingo_cards", "bingo_configs"):
        op.drop_table(t)
