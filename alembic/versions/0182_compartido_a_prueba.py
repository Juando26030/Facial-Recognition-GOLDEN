"""Evento compartido «a prueba de fallas» (4-dic-2026, docs/23_EVENTO_COMPARTIDO_NUBE.md § «4-dic-2026: a prueba de fallas»). Solo ADITIVA.

Nube:
  event_local_nodes.last_seen_at         última vez que ESE servidor del grupo habló con la nube en su sincronización (ciclo de 15 s o ciclo largo)
  event_local_nodes.pending_count        cuántos cambios dijo tener sin subir en ese reporte
  event_local_nodes.pending_reported_at  cuándo lo dijo (hora de la NUBE, UTC): «Pasar todo el evento a internet» exige reportes recientes con 0 pendientes o la palabra PASAR
  events.local_left_out_json             servidores que quedaron FUERA cuando el evento entero pasó a internet: cada uno puede seguir subiendo lo suyo («subida tardía») unos días
  events.local_left_out_at               cuándo fue la última vez que alguien quedó fuera (para que el ping filtre sin leer el JSON de todos los eventos)
Servidor local:
  events.sync_status_seen                último estado del evento (creado / en proceso / finalizado) que la nube le dijo a este servidor: con él se distingue un cambio hecho
                                         AQUÍ a mano (se sube) de uno que llegó de otro servidor (se aplica)
  events.sync_released_at                cuándo se enteró este servidor de que el evento pasó a internet desde OTRO servidor: desde ahí no registra ni edita y sube lo que quedó

Columnas nuevas sin valor por defecto (agregar una columna NULL en PostgreSQL es instantáneo).
Escrita a mano; sin SET de sesión (pooler de Neon). Id <= 32 caracteres.

Revision ID: 0182_compartido_a_prueba
Revises: 0181_consumo_y_bingo_sync
"""
import sqlalchemy as sa
from alembic import op

revision = "0182_compartido_a_prueba"
down_revision = "0181_consumo_y_bingo_sync"
branch_labels = None
depends_on = None

NODE_COLS = (("last_seen_at", sa.DateTime), ("pending_count", sa.Integer), ("pending_reported_at", sa.DateTime))
EVENT_COLS = (("local_left_out_json", sa.Text), ("local_left_out_at", sa.DateTime), ("sync_status_seen", lambda: sa.String(12)), ("sync_released_at", sa.DateTime))


def _cols(table):
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    have = _cols("event_local_nodes")
    for name, typ in NODE_COLS:
        if name not in have:
            op.add_column("event_local_nodes", sa.Column(name, typ(), nullable=True))
    have = _cols("events")
    for name, typ in EVENT_COLS:
        if name not in have:
            op.add_column("events", sa.Column(name, typ(), nullable=True))


def downgrade() -> None:
    for name, _typ in reversed(EVENT_COLS):
        op.drop_column("events", name)
    for name, _typ in reversed(NODE_COLS):
        op.drop_column("event_local_nodes", name)
