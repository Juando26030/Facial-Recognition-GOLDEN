"""Resaltar un campo con un color (1-dic-2026, Juan David). Solo ADITIVA: una columna nullable.

event_field_configs.highlight_color  color «#rrggbb» con que se resalta el campo en «Editar persona» y, si se muestra en el registro, en la tarjeta de Registro (NULL = sin resaltar).
Escrita a mano; sin SET de sesión (pooler de Neon). Id <= 32 caracteres.

Revision ID: 0172_field_highlight
Revises: 0171_field_edit_locked
"""
import sqlalchemy as sa
from alembic import op

revision = "0172_field_highlight"
down_revision = "0171_field_edit_locked"
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("event_field_configs")}
    if "highlight_color" not in cols:
        op.add_column("event_field_configs", sa.Column("highlight_color", sa.String(7), nullable=True))


def downgrade() -> None:
    op.drop_column("event_field_configs", "highlight_color")
