"""Código de la persona enlazado a un campo existente (15-dic-2026). Solo ADITIVA.

events.code_source_field   clave del campo de la persona (role | entity | opt_1 | opcional_N) que se usa COMO código; NULL = el código lo crea/escribe el sistema (como siempre)

Escrita a mano; sin SET de sesión (pooler de Neon). Id <= 32 caracteres.

Revision ID: 0187_code_source_field
Revises: 0186_chars_multicat
"""
import sqlalchemy as sa
from alembic import op

revision = "0187_code_source_field"
down_revision = "0186_chars_multicat"
branch_labels = None
depends_on = None


def upgrade() -> None:
    have = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("events")}
    if "code_source_field" not in have:
        op.add_column("events", sa.Column("code_source_field", sa.String(40), nullable=True))


def downgrade() -> None:
    op.drop_column("events", "code_source_field")
