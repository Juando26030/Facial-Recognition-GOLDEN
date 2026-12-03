"""Fase 1 del bloque de diciembre (docs/30_PLAN_MODULOS_DIC_2026.md, 3-dic-2026). Solo ADITIVA.

events.accounting_staff_id / events.inventory_staff_id   contable e inventario asignados al evento (opcionales, como el comercial)
push_subscriptions                                         celulares/navegadores de cada cuenta para las notificaciones al celular (Web Push, VAPID)
notification_prefs                                         por cuenta y grupo de aviso: al celular sí/no, por correo sí/no (la campana siempre)
calendar_notes.remind_at                                   «avisarme» de una nota del calendario (recordatorio programado, app/reminders.py)
Escrita a mano; sin SET de sesión (pooler de Neon). Id <= 32 caracteres.

Revision ID: 0174_notif_push
Revises: 0173_config_sync
"""
import sqlalchemy as sa
from alembic import op

revision = "0174_notif_push"
down_revision = "0173_config_sync"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    cols = {c["name"] for c in insp.get_columns("events")}
    if "accounting_staff_id" not in cols:
        op.add_column("events", sa.Column("accounting_staff_id", sa.Integer(), sa.ForeignKey("staff_users.id"), nullable=True))
    if "inventory_staff_id" not in cols:
        op.add_column("events", sa.Column("inventory_staff_id", sa.Integer(), sa.ForeignKey("staff_users.id"), nullable=True))
    if "remind_at" not in {c["name"] for c in insp.get_columns("calendar_notes")}:
        op.add_column("calendar_notes", sa.Column("remind_at", sa.DateTime(), nullable=True))
    tables = set(insp.get_table_names())
    if "push_subscriptions" not in tables:
        op.create_table(
            "push_subscriptions",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("staff_user_id", sa.Integer(), sa.ForeignKey("staff_users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("endpoint", sa.Text(), nullable=False),
            sa.Column("p256dh", sa.String(200), nullable=False),
            sa.Column("auth", sa.String(100), nullable=False),
            sa.Column("user_agent", sa.String(200), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("last_ok_at", sa.DateTime(), nullable=True),
            sa.Column("fail_count", sa.Integer(), nullable=False, server_default="0"),
        )
        op.create_index("uq_push_endpoint", "push_subscriptions", ["endpoint"], unique=True)
        op.create_index("ix_push_staff", "push_subscriptions", ["staff_user_id"])
    if "notification_prefs" not in tables:
        op.create_table(
            "notification_prefs",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("staff_user_id", sa.Integer(), sa.ForeignKey("staff_users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("grp", sa.String(20), nullable=False),
            sa.Column("push", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("mail", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.UniqueConstraint("staff_user_id", "grp", name="uq_notif_pref"),
        )


def downgrade() -> None:
    op.drop_table("notification_prefs")
    op.drop_table("push_subscriptions")
    op.drop_column("calendar_notes", "remind_at")
    op.drop_column("events", "inventory_staff_id")
    op.drop_column("events", "accounting_staff_id")
