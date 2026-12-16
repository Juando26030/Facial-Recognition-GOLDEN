"""Índices para mover un evento entre espacios (opción B, 16-dic-2026): `person_space.move_event` actualiza las hijas del evento por (event_id, space_key);
access_logs, print_logs y event_attendees ya tienen índice por evento, area_movements e inventory_deliveries no.

Escrita a mano; IF NOT EXISTS (se puede repetir). Id <= 32 caracteres.

Revision ID: 0189_ix_event_moves
Revises: 0188_person_space
"""
from alembic import op

revision = "0189_ix_event_moves"
down_revision = "0188_person_space"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE INDEX IF NOT EXISTS ix_area_movements_event ON area_movements (event_id, space_key)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_inventory_deliveries_event ON inventory_deliveries (event_id)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_inventory_deliveries_event")
    op.execute("DROP INDEX IF EXISTS ix_area_movements_event")
