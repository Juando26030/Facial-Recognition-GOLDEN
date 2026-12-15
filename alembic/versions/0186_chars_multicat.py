"""Caracteres por campo y varias categorías por persona (15-dic-2026). Solo ADITIVA.

event_field_configs.chars_mode   NULL/'' = permitir todo (como hasta hoy); 'strict' = bloquear tildes y símbolos raros (app/chars_filter.py)
events.multi_category            false (por defecto) = una sola categoría por persona, como hasta hoy; true = puede tener varias

Escrita a mano; sin SET de sesión (pooler de Neon). Id <= 32 caracteres.

Revision ID: 0186_chars_multicat
Revises: 0185_crm_task_priority
"""
import sqlalchemy as sa
from alembic import op

revision = "0186_chars_multicat"
down_revision = "0185_crm_task_priority"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if "chars_mode" not in {c["name"] for c in insp.get_columns("event_field_configs")}:
        op.add_column("event_field_configs", sa.Column("chars_mode", sa.String(8), nullable=True))
    if "multi_category" not in {c["name"] for c in insp.get_columns("events")}:
        op.add_column("events", sa.Column("multi_category", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("events", "multi_category")
    op.drop_column("event_field_configs", "chars_mode")
