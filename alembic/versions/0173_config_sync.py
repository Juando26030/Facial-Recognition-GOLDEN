"""Configuración del evento compartida entre servidores locales (1-dic-2026, Juan David). Solo ADITIVA: una columna nullable.

events.config_sync_json  versión y huella por sección de la configuración (app/config_sync.py). En la nube: lo que ya se repartió; en el servidor local: lo que ya se sincronizó.
Escrita a mano; sin SET de sesión (pooler de Neon). Id <= 32 caracteres.

Revision ID: 0173_config_sync
Revises: 0172_field_highlight
"""
import sqlalchemy as sa
from alembic import op

revision = "0173_config_sync"
down_revision = "0172_field_highlight"
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("events")}
    if "config_sync_json" not in cols:
        op.add_column("events", sa.Column("config_sync_json", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("events", "config_sync_json")
