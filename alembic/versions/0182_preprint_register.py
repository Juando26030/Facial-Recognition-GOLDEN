"""Preimpresión que también registra (12-dic-2026). Solo ADITIVA.

events.preprint_register  interruptor por evento: al preimprimir escarapelas (módulo Preimpresiones) las personas pasan de «No registrado» a «Registrado». APAGADO por defecto (como hasta hoy).

Escrita a mano; sin SET de sesión (pooler de Neon). Id <= 32 caracteres.

Revision ID: 0182_preprint_register
Revises: 0181_consumo_y_bingo_sync
"""
import sqlalchemy as sa
from alembic import op

revision = "0182_preprint_register"
down_revision = "0181_consumo_y_bingo_sync"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if "preprint_register" not in {c["name"] for c in insp.get_columns("events")}:
        op.add_column("events", sa.Column("preprint_register", sa.Boolean(), nullable=False, server_default=sa.text("false")))


def downgrade() -> None:
    op.drop_column("events", "preprint_register")
