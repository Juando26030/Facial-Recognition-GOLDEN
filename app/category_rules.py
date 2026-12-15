"""Reglas de la categoría de la persona (15-dic-2026). Módulo puro.

- «Sin categoría» NO es una categoría: no se ofrece para elegir ni se guarda. Una persona sin categoría es simplemente una persona con la lista vacía.
- Con `Event.multi_category` apagado (por defecto) la persona tiene UNA sola categoría (como desde el 19-nov-2026); encendido, puede tener varias.
- Si la categoría es obligatoria (casilla «Obligatorio» de la fila Categoría en Parámetros › Campos) y el evento tiene categorías, hay que elegir una real."""
import re
import unicodedata
from typing import Iterable, List

NONE_LABEL = "Sin categoría"          # solo como ETIQUETA de «no tiene» en pantallas y reportes; nunca como valor guardado
EMPTY_MARK = "—"
MAX_MULTI = 10
REQUIRED_MSG = "Elige una categoría: es obligatoria en este evento."


def _norm(text) -> str:
    s = unicodedata.normalize("NFD", str(text or "").strip().lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[\s_\-]+", " ", s)


def is_none_label(text) -> bool:
    """«Sin categoría», «sin categoria», «SIN CATEGORÍA», «sin_categoria»… (y la raya «—» suelta): lo que significa «no tiene categoría»."""
    return _norm(text) in ("sin categoria", "sin categorias", "sin categoria asignada", "—")


def keep(names: Iterable, multi: bool = False) -> List[str]:
    """De una lista de categorías ya reconocidas: sin «Sin categoría», sin vacías ni repetidas; una sola si el evento no admite varias."""
    out: List[str] = []
    for n in names or []:
        n = str(n or "").strip()
        if n and not is_none_label(n) and n not in out:
            out.append(n)
    return out[:MAX_MULTI] if multi else out[:1]


def label_for(categories) -> str:
    """Lo que se muestra de las categorías de una persona (reportes, filtros): sus nombres o «—» si no tiene."""
    names = [str(c) for c in (categories or []) if str(c or "").strip() and not is_none_label(c)]
    return ", ".join(names) if names else EMPTY_MARK
