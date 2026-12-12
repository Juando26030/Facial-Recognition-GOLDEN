"""Búsqueda por fragmentos con orden por relevancia (12-dic-2026, pedido de Juan David).

Regla única para el CRM (cuentas, contactos, oportunidades, cotizaciones, leads, productos) y los buscadores de eventos:
- Lo escrito se parte en fragmentos («asoc cundi» → «asoc», «cundi») y CADA fragmento debe estar en el texto, en cualquier parte (como «%asoc%» y «%cundi%» en SQL).
- Orden: primero el texto IGUAL a lo escrito; luego el que EMPIEZA por lo escrito; luego los que tienen el fragmento como PALABRA COMPLETA («Top» → «Top Brand»
  antes que «Laptop» o «Topografía»); luego los que tienen una palabra que EMPIEZA por el fragmento; al final los que lo tienen en medio de una palabra.
Sin tildes ni mayúsculas (mismo `normalize` del CRM). Las funciones puras se prueban sin base; `sql_*` arman la condición y el orden para SQLAlchemy."""
import re
import unicodedata
from typing import List, Optional

MAX_TOKENS = 6


def normalize(text: Optional[str]) -> str:
    s = unicodedata.normalize("NFKD", (text or "").strip().lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s)


def tokens(q: Optional[str]) -> List[str]:
    """Fragmentos de lo escrito (sin repetir, máximo 6). Los signos sueltos no cuentan como fragmento."""
    out = []
    for t in normalize(q).split(" "):
        t = t.strip(".,;:()[]\"'")
        if t and t not in out:
            out.append(t)
    return out[:MAX_TOKENS]


def _words(text: str) -> List[str]:
    return re.findall(r"[0-9a-zñ]+", text)


def score(text: Optional[str], q: Optional[str]) -> Optional[int]:
    """None si no coincide; si coincide, el nivel (menor = más arriba). Los mismos niveles que `sql_rank`:
    0 igual · 1 empieza por lo escrito como palabra(s) completa(s) · 2 todos los fragmentos son palabras completas · 3 las palabras empiezan por los fragmentos en orden
    desde el inicio («Asociación Cundinamarquesa» para «asoc cundi») · 4 alguna palabra empieza por el primer fragmento · 5 el fragmento está en medio de una palabra."""
    toks = tokens(q)
    t = normalize(text)
    if not toks or not t:
        return None
    if any(tok not in t for tok in toks):
        return None
    full = " ".join(toks)
    spaced = " " + re.sub(r"[^0-9a-zñ]", " ", t) + " "
    if t == full:
        return 0
    if t.startswith(full + " "):
        return 1
    if all((" " + tok + " ") in spaced for tok in toks):
        return 2
    if re.match(re.escape(toks[0]) + "".join(".* " + re.escape(tok) for tok in toks[1:]), t):
        return 3
    if (" " + toks[0]) in spaced:
        return 4
    return 5


def rank(items, q: Optional[str], text_of) -> list:
    """Filtra y ordena una lista en memoria. `text_of(item)` = texto donde buscar. Empates: orden original."""
    scored = []
    for i, it in enumerate(items):
        s = score(text_of(it), q)
        if s is not None:
            scored.append((s, i, it))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [it for _, _, it in scored]


def _like(t: str) -> str:
    return t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def sql_match(col, q: Optional[str]):
    """Condición «todos los fragmentos están en la columna» (la columna ya debe venir sin tildes ni mayúsculas: `name_norm` o `fold(col)`). None si no hay fragmentos."""
    from sqlalchemy import and_
    toks = tokens(q)
    if not toks:
        return None
    return and_(*[col.like("%" + _like(t) + "%", escape="\\") for t in toks])


def sql_rank(col, q: Optional[str]):
    """Expresión de orden (menor = más relevante) con los MISMOS niveles que `score`, en SQL para ordenar ANTES de paginar."""
    from sqlalchemy import and_, case, func, literal
    toks = tokens(q)
    if not toks:
        return literal(9)
    full = " ".join(toks)
    spaced = func.regexp_replace(literal(" ") + col + literal(" "), "[^0-9a-zñ]", " ", "g")
    phrase = "% ".join(_like(t) for t in toks)          # «asoc% cundi%»: cada fragmento al inicio de palabras seguidas, desde el principio
    return case(
        (col == full, 0),
        (col.like(_like(full) + " %", escape="\\"), 1),
        (and_(*[spaced.like("% " + _like(t) + " %", escape="\\") for t in toks]), 2),
        (col.like(phrase + "%", escape="\\"), 3),
        (spaced.like("% " + _like(toks[0]) + "%", escape="\\"), 4),
        else_=5,
    )
