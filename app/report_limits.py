"""Tope de descargas de reportes consolidados en Excel (16-dic-2026): 30 por hora y por usuario (rate_limit_events, sin IP). Solo corta una descarga ciclada o un enlace repetido;
bajar los cuatro reportes del CRM y el de eventos una o dos veces en una hora cabe de sobra."""
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app import security
from app.models import StaffUser

KIND = "export_report"
MAX_PER_HOUR = 30


def check(db: Session, staff: StaffUser) -> None:
    wait = security.minutes_locked(db, KIND, str(staff.id), None, MAX_PER_HOUR, 0, timedelta(hours=1))
    if wait:
        raise HTTPException(status_code=429, detail=f"Hiciste muchas descargas seguidas. Inténtalo de nuevo en {wait} min.")


def done(db: Session, staff: StaffUser) -> None:
    """Cuenta la descarga y confirma la transacción (incluida la auditoría que quien llama dejó pendiente)."""
    security.record_event(db, KIND, str(staff.id), None)
