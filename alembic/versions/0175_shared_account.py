"""Fase 2 del bloque de diciembre (docs/30): «digitador fijo» = cuenta de digitador COMPARTIDA (varios equipos y varios eventos a la vez). Solo ADITIVA.

staff_users.shared_account  true = cuenta fija: sin sesión única, sin autorización del coordinador en cada ingreso, pide el nombre de quien la usa y no cuenta para pagos.
Escrita a mano; sin SET de sesión (pooler de Neon). Id <= 32 caracteres.

Revision ID: 0175_shared_account
Revises: 0174_notif_push
"""
import sqlalchemy as sa
from alembic import op

revision = "0175_shared_account"
down_revision = "0174_notif_push"
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("staff_users")}
    if "shared_account" not in cols:
        op.add_column("staff_users", sa.Column("shared_account", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("staff_users", "shared_account")
