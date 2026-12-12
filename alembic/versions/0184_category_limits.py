"""Restricción por categoría en Zonas e Inventario (12-dic-2026). Solo ADITIVA.

event_areas.allowed_categories      categorías de persona que pueden entrar a la zona (JSON); NULL = todas
inventory_items.allowed_categories  categorías de persona a las que se puede entregar el ítem (JSON); NULL = todas

Escrita a mano; sin SET de sesión (pooler de Neon). Id <= 32 caracteres.

Revision ID: 0184_category_limits
Revises: 0183_preprint_register
"""
import sqlalchemy as sa
from alembic import op

revision = "0184_category_limits"
down_revision = "0183_preprint_register"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    for table in ("event_areas", "inventory_items"):
        if "allowed_categories" not in {c["name"] for c in insp.get_columns(table)}:
            op.add_column(table, sa.Column("allowed_categories", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("inventory_items", "allowed_categories")
    op.drop_column("event_areas", "allowed_categories")
