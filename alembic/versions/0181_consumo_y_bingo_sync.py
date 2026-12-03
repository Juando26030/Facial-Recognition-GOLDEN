"""Cierre del bloque de diciembre (docs/30): lo que faltaba frente al plan. Solo ADITIVA.

event_usage_daily     consumo MEDIDO de cada evento por día (peticiones, milisegundos de servidor, reconocimientos faciales): con él se reparte la factura real de la nube
                      entre los eventos (app/usage_meter.py, app/infra_costs.py)
events.sync_bingo_at  servidor local: hasta cuándo subieron a la nube los juegos de bingo terminados (app/node_sync.py)

Escrita a mano; sin SET de sesión (pooler de Neon). Id <= 32 caracteres.

Revision ID: 0181_consumo_y_bingo_sync
Revises: 0180_polla
"""
import sqlalchemy as sa
from alembic import op

revision = "0181_consumo_y_bingo_sync"
down_revision = "0180_polla"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if "event_usage_daily" not in set(insp.get_table_names()):
        op.create_table(
            "event_usage_daily",
            sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("day", sa.Date(), primary_key=True),
            sa.Column("requests", sa.BigInteger(), nullable=False, server_default="0"),
            sa.Column("request_ms", sa.BigInteger(), nullable=False, server_default="0"),
            sa.Column("face_ops", sa.BigInteger(), nullable=False, server_default="0"),
        )
        op.create_index("ix_event_usage_daily_day", "event_usage_daily", ["day"])
    if "sync_bingo_at" not in {c["name"] for c in insp.get_columns("events")}:
        op.add_column("events", sa.Column("sync_bingo_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("events", "sync_bingo_at")
    op.drop_index("ix_event_usage_daily_day", table_name="event_usage_daily")
    op.drop_table("event_usage_daily")
