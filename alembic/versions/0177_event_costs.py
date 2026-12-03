"""Fase 4 del bloque de diciembre (docs/30): gastos por evento con proveedores, para el tablero de gerencia. Solo ADITIVA.

providers     proveedores de la empresa (alquiler de equipos, transporte, alimentación…)
event_costs   gasto de un evento pagado a un proveedor (los digitadores salen de las jornadas y las legalizaciones de `event_expenses`: aquí va lo demás)

Escrita a mano; sin SET de sesión (pooler de Neon). Id <= 32 caracteres.

Revision ID: 0177_event_costs
Revises: 0176_contable
"""
import sqlalchemy as sa
from alembic import op

revision = "0177_event_costs"
down_revision = "0176_contable"
branch_labels = None
depends_on = None


def upgrade() -> None:
    have = set(sa.inspect(op.get_bind()).get_table_names())
    if "providers" not in have:
        op.create_table(
            "providers",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("org_id", sa.Integer(), nullable=True, server_default="1"),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("tax_id", sa.String(40), nullable=True),
            sa.Column("phone", sa.String(40), nullable=True),
            sa.Column("email", sa.String(200), nullable=True),
            sa.Column("archived_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        )
    if "event_costs" not in have:
        op.create_table(
            "event_costs",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("category", sa.String(20), nullable=False, server_default="otros"),
            sa.Column("provider_id", sa.Integer(), sa.ForeignKey("providers.id", ondelete="SET NULL"), nullable=True),
            sa.Column("description", sa.String(300), nullable=True),
            sa.Column("amount", sa.Numeric(14, 2), nullable=False),
            sa.Column("cost_date", sa.Date(), nullable=False),
            sa.Column("file_key", sa.String(), nullable=True),
            sa.Column("file_name", sa.String(), nullable=True),
            sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("staff_users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        )


def downgrade() -> None:
    op.drop_table("event_costs")
    op.drop_table("providers")
