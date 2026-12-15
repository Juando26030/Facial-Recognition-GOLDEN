"""Restricción por categoría de la persona en Zonas e Inventario (12-dic-2026, pedido de Juan David).

Cada zona y cada ítem de inventario puede decir QUÉ categorías de persona (las del evento: VIP, Prensa, Staff…) pueden entrar o recibirlo. Vacío = todas (como hasta hoy).
Una subcategoría sin lista propia hereda la de su principal. Módulo puro salvo `person_categories` (lee la categoría de la persona en el evento).
Los mensajes dicen QUÉ categoría tiene la persona y cuáles se admiten, para que quien opera sepa por qué se bloquea."""
import json
from typing import List, Optional

from app import category_rules

MAX_CATEGORIES = 60


def clean(raw) -> List[str]:
    """Lista de nombres de categoría sin vacíos ni repetidos (conserva el orden). Acepta una lista o un texto separado por saltos de línea o comas."""
    if isinstance(raw, str):
        raw = [p for chunk in raw.splitlines() for p in chunk.split(",")]
    out, seen = [], set()
    for item in raw or []:
        name = str(item or "").strip()[:80]
        key = name.lower()
        if name and key not in seen and not category_rules.is_none_label(name):          # 15-dic-2026: «Sin categoría» no es una categoría que se pueda exigir
            seen.add(key)
            out.append(name)
        if len(out) >= MAX_CATEGORIES:
            break
    return out


def dump(names: List[str]) -> Optional[str]:
    return json.dumps(names, ensure_ascii=False) if names else None


def load(text) -> List[str]:
    if not text:
        return []
    try:
        data = json.loads(text)
    except ValueError:
        return []
    return clean(data) if isinstance(data, list) else []


def effective(row, parent=None) -> List[str]:
    """Las categorías que admite la zona/ítem: las suyas o, si no tiene, las de su principal. Vacío = todas."""
    own = load(getattr(row, "allowed_categories", None))
    if own or parent is None:
        return own
    return load(getattr(parent, "allowed_categories", None))


def problem(allowed: List[str], person_cats: List[str], name: str, who: str = "") -> Optional[str]:
    """Mensaje si la persona NO puede (None si puede). Basta UNA categoría en común; sin lista no hay restricción."""
    if not allowed:
        return None
    person_cats = category_rules.keep(person_cats, True)          # un «Sin categoría» guardado antes de 15-dic-2026 cuenta como «no tiene categoría»
    have = {c.strip().lower() for c in person_cats if str(c).strip()}
    if have & {a.lower() for a in allowed}:
        return None
    sujeto = f"{who} " if who else "La persona "
    tiene = ("es de la categoría «" + "», «".join(person_cats) + "»") if person_cats else "no tiene categoría asignada"
    return f"{sujeto}{tiene} y «{name}» solo admite: {', '.join(allowed)}."


def person_categories(db, event_id: int, user_id: str) -> List[str]:
    from app.models import EventAttendee
    att = db.query(EventAttendee).filter(EventAttendee.event_id == event_id, EventAttendee.user_id == user_id).first()
    return att.get_categories() if att is not None else []
