"""Campos bloqueados para los digitadores (28-nov-2026, Juan David). Solo ADITIVA: una columna nullable.

event_field_configs.edit_locked  el campo no lo puede cambiar un digitador en «Editar persona» (NULL/false = libre; por defecto NADA queda bloqueado, tampoco la cédula). El coordinador en adelante edita todo.
Escrita a mano; sin SET de sesión (pooler de Neon). Id <= 32 caracteres.

Revision ID: 0171_field_edit_locked
Revises: 0170_staff_attendance
"""
import sqlalchemy as sa
from alembic import op

revision = "0171_field_edit_locked"
down_revision = "0170_staff_attendance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("event_field_configs")}
    if "edit_locked" not in cols:
        op.add_column("event_field_configs", sa.Column("edit_locked", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("event_field_configs", "edit_locked")
