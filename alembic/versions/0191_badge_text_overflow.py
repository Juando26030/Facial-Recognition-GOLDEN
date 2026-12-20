"""Texto largo en la escarapela (18-dic-2026, pedido de Juan David). Solo ADITIVA.

badge_templates.text_overflow        'grow' = «Dar prioridad al texto» (el texto baja de línea a su tamaño, lo de abajo se corre y la escarapela se alarga)
saved_badge_templates.text_overflow  'shrink' o NULL = «Respetar el tamaño» (achica la letra y corta con «…»): TODAS las plantillas de antes quedan así

Las plantillas nuevas se crean con 'grow' (app/routers/badges.py). Escrita a mano; sin ajustes de sesión (pooler de Neon). Id <= 32 caracteres.

Revision ID: 0191_badge_text_overflow
Revises: 0190_event_uniform
"""
import sqlalchemy as sa
from alembic import op

revision = "0191_badge_text_overflow"
down_revision = "0190_event_uniform"
branch_labels = None
depends_on = None

TABLES = ("badge_templates", "saved_badge_templates")


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    for table in TABLES:
        if "text_overflow" not in {c["name"] for c in insp.get_columns(table)}:
            op.add_column(table, sa.Column("text_overflow", sa.String(8), nullable=True))


def downgrade() -> None:
    for table in TABLES:
        op.drop_column(table, "text_overflow")
