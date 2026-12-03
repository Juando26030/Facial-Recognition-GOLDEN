"""Fase 3 del bloque de diciembre (docs/30): módulo contable por evento y pago a digitadores. Solo ADITIVA (tablas nuevas; nada existente cambia).

event_invoices        factura del evento (adjunta o generada), con número, valor, emisión y vencimiento
event_collections     cobros (pagos del cliente) de una factura; admite parciales
pay_shift_types       tipos de jornada con su valor (completa, media, nocturna…)
event_pay_settings    reglas de pago del evento: descuento por llegar tarde y valor de la hora extra
event_staff_rates     valor acordado para un digitador en un evento
event_staff_shifts    jornada de un digitador en un día del evento (la marca el coordinador)
staff_payment_info    tarifa propia y datos de pago del digitador (los datos bancarios van CIFRADOS)
staff_payouts         pago hecho a un digitador (las jornadas pagadas apuntan aquí)

Las jornadas, los pagos y los datos de pago apuntan a la cuenta SIN borrado en cascada: una cuenta de digitador con historia de pagos no se borra con los temporales del evento, queda archivada (app/staff_refs.py).
Escrita a mano; sin SET de sesión (pooler de Neon). Id <= 32 caracteres.

Revision ID: 0176_contable
Revises: 0175_shared_account
"""
import sqlalchemy as sa
from alembic import op

revision = "0176_contable"
down_revision = "0175_shared_account"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(14, 2)


def upgrade() -> None:
    have = set(sa.inspect(op.get_bind()).get_table_names())
    if "event_invoices" not in have:
        op.create_table(
            "event_invoices",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("number", sa.String(60), nullable=False),
            sa.Column("amount", MONEY, nullable=False),
            sa.Column("issued_on", sa.Date(), nullable=False),
            sa.Column("due_on", sa.Date(), nullable=True),
            sa.Column("concept", sa.String(300), nullable=True),
            sa.Column("quote_id", sa.Integer(), nullable=True),
            sa.Column("source", sa.String(12), nullable=False, server_default="adjunta"),
            sa.Column("file_key", sa.String(), nullable=True),
            sa.Column("file_name", sa.String(), nullable=True),
            sa.Column("voided_at", sa.DateTime(), nullable=True),
            sa.Column("overdue_notified_at", sa.DateTime(), nullable=True),
            sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("staff_users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        )
    if "event_collections" not in have:
        op.create_table(
            "event_collections",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("event_invoices.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("paid_on", sa.Date(), nullable=False),
            sa.Column("amount", MONEY, nullable=False),
            sa.Column("method", sa.String(40), nullable=True),
            sa.Column("note", sa.String(300), nullable=True),
            sa.Column("file_key", sa.String(), nullable=True),
            sa.Column("file_name", sa.String(), nullable=True),
            sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("staff_users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        )
    if "pay_shift_types" not in have:
        op.create_table(
            "pay_shift_types",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("org_id", sa.Integer(), nullable=True, server_default="1"),
            sa.Column("name", sa.String(60), nullable=False),
            sa.Column("amount", MONEY, nullable=False, server_default="0"),
            sa.Column("factor", sa.Numeric(6, 3), nullable=False, server_default="1"),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        )
    if "event_pay_settings" not in have:
        op.create_table(
            "event_pay_settings",
            sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("late_mode", sa.String(10), nullable=False, server_default="none"),
            sa.Column("late_value", MONEY, nullable=False, server_default="0"),
            sa.Column("extra_hour_value", MONEY, nullable=False, server_default="0"),
        )
    if "event_staff_rates" not in have:
        op.create_table(
            "event_staff_rates",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False),
            sa.Column("staff_user_id", sa.Integer(), sa.ForeignKey("staff_users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("amount", MONEY, nullable=False),
            sa.UniqueConstraint("event_id", "staff_user_id", name="uq_event_staff_rates"),
        )
    if "staff_payouts" not in have:
        op.create_table(
            "staff_payouts",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("staff_user_id", sa.Integer(), sa.ForeignKey("staff_users.id"), nullable=False, index=True),
            sa.Column("amount", MONEY, nullable=False),
            sa.Column("paid_on", sa.Date(), nullable=False),
            sa.Column("note", sa.String(300), nullable=True),
            sa.Column("file_key", sa.String(), nullable=True),
            sa.Column("file_name", sa.String(), nullable=True),
            sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("staff_users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        )
    if "event_staff_shifts" not in have:
        op.create_table(
            "event_staff_shifts",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("event_id", sa.Integer(), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("staff_user_id", sa.Integer(), sa.ForeignKey("staff_users.id"), nullable=False, index=True),
            sa.Column("day", sa.Date(), nullable=False),
            sa.Column("shift_type_id", sa.Integer(), sa.ForeignKey("pay_shift_types.id", ondelete="SET NULL"), nullable=True),
            sa.Column("status", sa.String(10), nullable=False, server_default="on_time"),
            sa.Column("extra_hours", sa.Numeric(5, 2), nullable=False, server_default="0"),
            sa.Column("note", sa.String(300), nullable=True),
            sa.Column("payout_id", sa.Integer(), sa.ForeignKey("staff_payouts.id", ondelete="SET NULL"), nullable=True, index=True),
            sa.Column("paid_amount", MONEY, nullable=True),
            sa.Column("marked_by_id", sa.Integer(), sa.ForeignKey("staff_users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("marked_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("event_id", "staff_user_id", "day", name="uq_event_staff_shifts"),
        )
    if "staff_payment_info" not in have:
        op.create_table(
            "staff_payment_info",
            sa.Column("staff_user_id", sa.Integer(), sa.ForeignKey("staff_users.id"), primary_key=True),
            sa.Column("own_rate", MONEY, nullable=True),
            sa.Column("holder_name", sa.String(200), nullable=True),
            sa.Column("method", sa.String(20), nullable=True),
            sa.Column("bank", sa.String(80), nullable=True),
            sa.Column("account_type", sa.String(20), nullable=True),
            sa.Column("account_enc", sa.Text(), nullable=True),
            sa.Column("account_last4", sa.String(4), nullable=True),
            sa.Column("doc_enc", sa.Text(), nullable=True),
            sa.Column("contact_phone", sa.String(40), nullable=True),
            sa.Column("contact_email", sa.String(200), nullable=True),
            sa.Column("updated_by_id", sa.Integer(), sa.ForeignKey("staff_users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )


def downgrade() -> None:
    for t in ("staff_payment_info", "event_staff_shifts", "staff_payouts", "event_staff_rates", "event_pay_settings", "pay_shift_types", "event_collections", "event_invoices"):
        op.drop_table(t)
