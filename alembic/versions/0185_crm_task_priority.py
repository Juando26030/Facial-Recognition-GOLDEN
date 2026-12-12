"""Tareas del CRM (12-dic-2026): prioridad y observación al cerrar. Solo ADITIVA.

crm_activities.priority   urgent | high | normal (por defecto normal; rojo, amarillo, verde en «Mi día»)
crm_activities.done_note  observación escrita al marcarla hecha

Escrita a mano; sin SET de sesión (pooler de Neon). Id <= 32 caracteres.

Revision ID: 0185_crm_task_priority
Revises: 0184_category_limits
"""
import sqlalchemy as sa
from alembic import op

revision = "0185_crm_task_priority"
down_revision = "0184_category_limits"
branch_labels = None
depends_on = None


def upgrade() -> None:
    have = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("crm_activities")}
    if "priority" not in have:
        op.add_column("crm_activities", sa.Column("priority", sa.String(8), nullable=False, server_default="normal"))
    if "done_note" not in have:
        op.add_column("crm_activities", sa.Column("done_note", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("crm_activities", "done_note")
    op.drop_column("crm_activities", "priority")
