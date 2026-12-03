"""Medidor de consumo por evento (3-dic-2026, docs/30 fase 4): cuánto usa la nube CADA evento, para repartir la factura real del mes entre los eventos según lo medido
(app/infra_costs.py) y no por partes iguales.

Qué se mide, por evento y por día (hora local): peticiones atendidas, milisegundos de servidor que tomaron y reconocimientos faciales. El evento sale de la ruta
(`/api/events/<id>/…`, `/api/<módulo>/events/<id>/…`, `/kiosk/<id>/…`): las páginas públicas por código (bingo, asamblea, escarapela) no se cuentan, porque leen una copia en memoria y casi no gastan.

Costo del propio medidor (regla de docs/31: nada despierta la base por su cuenta):
  · contar es sumar en un diccionario en memoria; no toca la base ni la red;
  · se GUARDA solo cuando ya hay tráfico de un evento (esa petición ya despertó la base), como mucho cada `FLUSH_SECONDS`, en un hilo corto y con UNA sentencia por evento;
  · sin tráfico no se guarda nada: si la instancia se apaga se pierden, como mucho, los últimos minutos sin escribir (es un reparto proporcional, no una factura).
En el servidor local también cuenta (no cuesta nada) pero no sube: la nube solo reparte lo que la nube gastó."""
import logging
import os
import re
import threading
import time
from datetime import timedelta
from typing import Optional

from app.timeutil import utcnow

log = logging.getLogger("golden.usage")

FLUSH_SECONDS = 300
MAX_EVENTS = 500                     # tope de eventos distintos en memoria entre dos guardadas (protege la memoria ante rutas inventadas)
LOCAL_UTC_OFFSET_H = 5               # igual que app/infra_costs.py: el día se mide en hora de Colombia
_PATH = re.compile(r"^/(?:api/(?:[a-z-]+/)?events|kiosk)/(\d{1,9})(?:/|$)")          # /api/events/7/…, /api/accounting/events/7/…, /kiosk/7/…
_lock = threading.Lock()
_buf: dict = {}                      # {(event_id, 'AAAA-MM-DD'): [peticiones, ms, rostros]}
_last_flush = time.monotonic()
_flushing = False


def enabled() -> bool:
    return os.getenv("USAGE_METER", "1") != "0"


def event_of(path: str) -> Optional[int]:
    """El evento de una ruta, o None si la ruta no es de un evento."""
    m = _PATH.match(path or "")
    return int(m.group(1)) if m else None


def _day() -> str:
    return (utcnow() - timedelta(hours=LOCAL_UTC_OFFSET_H)).strftime("%Y-%m-%d")


def add(event_id: Optional[int], *, requests: int = 0, ms: float = 0.0, faces: int = 0) -> None:
    """Suma al contador en memoria. Nunca lanza: medir no puede tumbar una petición."""
    if not event_id or not enabled():
        return
    try:
        key = (int(event_id), _day())
        with _lock:
            row = _buf.get(key)
            if row is None:
                if len(_buf) >= MAX_EVENTS:
                    return
                row = _buf[key] = [0, 0.0, 0]
            row[0] += requests
            row[1] += max(0.0, ms)
            row[2] += faces
    except Exception:  # noqa: BLE001
        pass


def take() -> dict:
    """Saca y vacía lo acumulado (lo usan la guardada y las pruebas)."""
    global _last_flush
    with _lock:
        out = dict(_buf)
        _buf.clear()
        _last_flush = time.monotonic()
    return out


def save(db, rows: dict) -> int:
    """Suma `rows` a `event_usage_daily` (una sentencia por evento y día; compatible con el pooler de Neon). Un evento que ya no existe se salta."""
    from sqlalchemy import text
    n = 0
    for (event_id, day), (reqs, ms, faces) in rows.items():
        if not reqs and not faces:
            continue
        done = db.execute(text(
            "INSERT INTO event_usage_daily (event_id, day, requests, request_ms, face_ops) "
            "SELECT :e, CAST(:d AS date), :r, :m, :f WHERE EXISTS (SELECT 1 FROM events WHERE id = :e) "
            "ON CONFLICT (event_id, day) DO UPDATE SET requests = event_usage_daily.requests + EXCLUDED.requests, "
            "request_ms = event_usage_daily.request_ms + EXCLUDED.request_ms, face_ops = event_usage_daily.face_ops + EXCLUDED.face_ops"),
            {"e": event_id, "d": day, "r": int(reqs), "m": int(round(ms)), "f": int(faces)})
        n += done.rowcount or 0
    db.commit()
    return n


def flush_now() -> int:
    """Guarda lo acumulado ya (hilo de `maybe_flush` y pruebas). Si falla (base caída, tabla sin migrar) lo medido se descarta: nunca se reintenta en bucle."""
    global _flushing
    rows = take()
    if not rows:
        _flushing = False
        return 0
    try:
        from app.database import SessionLocal
        with SessionLocal() as db:
            return save(db, rows)
    except Exception:  # noqa: BLE001
        log.warning("no se pudo guardar el consumo medido (se descarta este tramo)", exc_info=True)
        return 0
    finally:
        _flushing = False


def maybe_flush() -> None:
    """Se llama al terminar una petición DE UN EVENTO (la base ya está despierta): si pasaron `FLUSH_SECONDS` desde la última guardada, guarda en un hilo corto."""
    global _flushing
    if _flushing or not _buf or time.monotonic() - _last_flush < FLUSH_SECONDS or os.getenv("PYTEST_CURRENT_TEST"):          # en las pruebas no hay hilos sueltos: se guarda llamando a `save`
        return
    _flushing = True
    threading.Thread(target=flush_now, name="usage-flush", daemon=True).start()


def by_event_month(db, first: str, last: str) -> dict:
    """{(event_id, 'AAAA-MM'): segundos de servidor medidos} en el rango de meses. Vacío si aún no hay medición (o la tabla no existe en este entorno)."""
    from sqlalchemy import text
    try:
        rows = db.execute(text("SELECT event_id, to_char(day, 'YYYY-MM') AS m, SUM(request_ms), SUM(face_ops) FROM event_usage_daily "
                               "WHERE day >= CAST(:a AS date) AND day < (CAST(:b AS date) + INTERVAL '1 month') GROUP BY event_id, to_char(day, 'YYYY-MM')"),
                          {"a": first + "-01", "b": last + "-01"}).all()
    except Exception:  # noqa: BLE001
        db.rollback()
        return {}
    return {(int(e), m): max(1, int(round(float(ms or 0) / 1000.0))) for e, m, ms, _f in rows if (ms or 0) > 0}
