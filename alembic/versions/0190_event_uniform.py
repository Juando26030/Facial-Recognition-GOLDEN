"""Uniforme del evento (17-dic-2026, pedido de Juan David). Solo ADITIVA.

events.uniform_kind   'traje_negro' | 'informal' | 'otra' (app/event_template.UNIFORM_KINDS); NULL = sin definir (todos los eventos anteriores)
events.uniform_note   observaciones del uniforme (con «Otra», la descripción)

Es un campo base de la plantilla de evento («Uniforme», en «Revisa y crea»). Escrita a mano; sin SET de sesión (pooler de Neon). Id <= 32 caracteres.

Revision ID: 0190_event_uniform
Revises: 0189_ix_event_moves
"""
import sqlalchemy as sa
from alembic import op

revision = "0190_event_uniform"
down_revision = "0189_ix_event_moves"
branch_labels = None
depends_on = None


def upgrade() -> None:
    have = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("events")}
    if "uniform_kind" not in have:
        op.add_column("events", sa.Column("uniform_kind", sa.String(16), nullable=True))
    if "uniform_note" not in have:
        op.add_column("events", sa.Column("uniform_note", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("events", "uniform_note")
    op.drop_column("events", "uniform_kind")
