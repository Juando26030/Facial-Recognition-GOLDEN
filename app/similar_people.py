"""Aviso al «Registrar nuevo» (30-nov-2026, Juan David): ¿ya hay en el evento alguien con el MISMO NOMBRE o con una CÉDULA que empieza igual?

Caso real (evento 23164001): tres personas se registraron de nuevo con su cédula más «01» al final y recibieron la comida dos veces. Para el sistema una cédula distinta es otra persona, así que
el aviso es la única red. Solo AVISA: quien registra decide («Crear de todos modos»). No toca la base salvo `find_similar` (una consulta liviana de id y nombres del evento). Sin datos personales en logs."""
import re
from typing import List

from sqlalchemy.orm import Session

from app import person_space
from app.models import EventAttendee, User

MIN_ID_LEN = 6          # la cédula más corta que se compara por prefijo (evita falsos avisos con números cortos)
MAX_EXTRA = 3           # cuántos dígitos de más puede tener la otra cédula («…01», «…001»)
MAX_RESULTS = 5


def _words(text) -> list:
    from app.routers.events import _words as words           # la misma normalización del buscador: sin tildes, minúsculas
    return words(text)


def name_key(first, last) -> tuple:
    """El nombre completo como conjunto ordenado de palabras: «Ana Pérez» = «PEREZ ANA» y no importa en qué casilla quedó cada palabra."""
    return tuple(sorted(_words(f"{first or ''} {last or ''}")))


def id_key(value) -> str:
    return re.sub(r"[^0-9a-z]", "", str(value or "").lower())


def similar_id(a, b) -> bool:
    """Una cédula empieza como la otra y tiene hasta MAX_EXTRA caracteres más (no son iguales: eso ya lo maneja el alta normal)."""
    a, b = id_key(a), id_key(b)
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return len(short) >= MIN_ID_LEN and 1 <= len(long_) - len(short) <= MAX_EXTRA and long_.startswith(short)


def match_people(people, new_id, first, last) -> List[dict]:
    """`people` = [(id, nombres, apellidos)]. Devuelve [{id, name, reason}] (máximo MAX_RESULTS; el nombre igual primero)."""
    key = name_key(first, last)
    out = []
    for pid, pf, pl in people:
        if id_key(pid) == id_key(new_id):
            continue
        same_name = len(key) >= 2 and name_key(pf, pl) == key
        similar = similar_id(pid, new_id)
        if same_name or similar:
            out.append({"id": pid, "name": f"{pf or ''} {pl or ''}".strip(), "reason": "mismo nombre" if same_name else "cédula parecida", "_n": 0 if same_name else 1})
    out.sort(key=lambda r: r["_n"])
    return [{k: v for k, v in r.items() if k != "_n"} for r in out[:MAX_RESULTS]]


def find_similar(db: Session, event, new_id, first, last) -> List[dict]:
    people = (db.query(User.id, User.first_name, User.last_name)
              .join(EventAttendee, person_space.join_on(EventAttendee))
              .filter(EventAttendee.event_id == event.id).all())
    return match_people(people, new_id, first, last)
