"""Motor del bingo de 75 balotas (docs/30, fase 5). Módulo PURO (sin base de datos ni reloj): cartones, figuras, simulación y el orden de las balotas.

Cartón: 25 casillas en orden de lectura (fila por fila); columnas B 1-15, I 16-30, N 31-45, G 46-60, O 61-75; la casilla del centro (índice 12) es libre y vale 0.
Figura: una lista de «máscaras» (conjuntos de casillas); el cartón completa la figura cuando TODAS las casillas de ALGUNA máscara ya salieron. «Línea» tiene 12 máscaras (5 filas, 5 columnas, 2 diagonales).

Sorteo dirigido (igual que la ruleta: el operador decide quién gana y queda en la auditoría interna): `directed_order` arma un orden de balotas en el que el cartón elegido completa la figura
EXACTAMENTE en la balota T y ningún otro cartón conocido la completa antes ni en esa misma balota. T se elige dentro de la ventana en la que un juego limpio suele terminar
(`natural_window`, por simulación con los cartones en juego), así nunca gana «demasiado pronto». Si no hay forma de garantizarlo (p. ej. dos cartones idénticos) lanza `Impossible`."""
import random
from typing import Iterable, List, Optional, Sequence

BALLS = 75
FREE = 12
LETTERS = "BINGO"
COLUMN_RANGES = ((1, 15), (16, 30), (31, 45), (46, 60), (61, 75))


class Impossible(ValueError):
    """No se puede garantizar el resultado pedido con los cartones en juego."""


def letter_of(ball: int) -> str:
    return LETTERS[(int(ball) - 1) // 15]


def call_text(ball: int) -> str:
    return f"{letter_of(ball)} {int(ball)}"


def generate_card(rng: Optional[random.Random] = None) -> List[int]:
    rng = rng or random.SystemRandom()
    cols = [rng.sample(range(lo, hi + 1), 5) for lo, hi in COLUMN_RANGES]
    cells = [cols[c][r] for r in range(5) for c in range(5)]
    cells[FREE] = 0
    return cells


def valid_card(cells: Sequence[int]) -> bool:
    if len(cells) != 25 or cells[FREE] != 0:
        return False
    seen = set()
    for i, v in enumerate(cells):
        if i == FREE:
            continue
        lo, hi = COLUMN_RANGES[i % 5]
        if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi or v in seen:
            return False
        seen.add(v)
    return True


def card_key(cells: Sequence[int]) -> str:
    return ",".join(str(int(v)) for v in cells)


# ------------------------------------------------------------------ figuras
def _rows() -> list:
    return [frozenset(range(r * 5, r * 5 + 5)) for r in range(5)]


def _cols() -> list:
    return [frozenset(range(c, 25, 5)) for c in range(5)]


_DIAGS = [frozenset((0, 6, 12, 18, 24)), frozenset((4, 8, 12, 16, 20))]
PATTERNS = {
    "line": {"label": "Línea (fila, columna o diagonal)", "masks": _rows() + _cols() + _DIAGS},
    "row": {"label": "Línea horizontal", "masks": _rows()},
    "corners": {"label": "Cuatro esquinas", "masks": [frozenset((0, 4, 20, 24))]},
    "x": {"label": "Equis (X)", "masks": [_DIAGS[0] | _DIAGS[1]]},
    "l": {"label": "Ele (L)", "masks": [frozenset(range(0, 25, 5)) | frozenset(range(20, 25))]},
    "frame": {"label": "Marco", "masks": [frozenset(i for i in range(25) if i < 5 or i >= 20 or i % 5 in (0, 4))]},
    "full": {"label": "Cartón lleno", "masks": [frozenset(range(25))]},
}


def pattern_masks(key: str, custom: Optional[Iterable[int]] = None) -> list:
    """Máscaras de una figura. `custom` = las casillas (0-24) de una figura propia; el centro libre no cuenta."""
    if key == "custom":
        cells = frozenset(int(i) for i in (custom or []) if 0 <= int(i) < 25)
        if len(cells - {FREE}) < 1:
            raise ValueError("La figura propia necesita al menos una casilla")
        return [cells]
    if key not in PATTERNS:
        raise ValueError("Figura desconocida")
    return list(PATTERNS[key]["masks"])


def needed_numbers(cells: Sequence[int], mask: Iterable[int]) -> frozenset:
    return frozenset(cells[i] for i in mask if i != FREE and cells[i])


def card_needs(cells: Sequence[int], masks: Sequence[Iterable[int]]) -> list:
    """Por cada máscara, los números que el cartón necesita (sin repetir conjuntos)."""
    return list(dict.fromkeys(needed_numbers(cells, m) for m in masks))


def completes(needs: Sequence[frozenset], drawn: set) -> bool:
    return any(n <= drawn for n in needs)


def completion_index(needs: Sequence[frozenset], position: dict) -> Optional[int]:
    """En qué balota (1 = la primera) completa el cartón la figura con ese orden; `position` = {número: lugar}. None si le falta un número que no está en el orden."""
    best = None
    for n in needs:
        try:
            at = max(position[v] for v in n) if n else 0
        except KeyError:
            continue
        if best is None or at < best:
            best = at
    return best


def positions(order: Sequence[int]) -> dict:
    return {b: i + 1 for i, b in enumerate(order)}


def first_winners(cards: dict, masks: Sequence[Iterable[int]], order: Sequence[int]) -> tuple:
    """(balota en la que termina el juego, [ids de cartón que completan en esa balota]). Sin cartones: (None, [])."""
    pos = positions(order)
    best, who = None, []
    for cid, cells in cards.items():
        at = completion_index(card_needs(cells, masks), pos)
        if at is None:
            continue
        if best is None or at < best:
            best, who = at, [cid]
        elif at == best:
            who.append(cid)
    return best, who


def random_order(rng: Optional[random.Random] = None) -> List[int]:
    rng = rng or random.SystemRandom()
    order = list(range(1, BALLS + 1))
    rng.shuffle(order)
    return order


def natural_window(cards: dict, masks: Sequence[Iterable[int]], rng: Optional[random.Random] = None, games: int = 200) -> tuple:
    """(temprano, típico, tarde): en qué balota suele salir el primer ganador en un juego limpio con estos cartones (percentiles 25, 50 y 75 de `games` simulaciones)."""
    rng = rng or random.SystemRandom()
    if not cards:
        return (0, 0, 0)
    needs = [card_needs(c, masks) for c in cards.values()]
    ends = []
    for _ in range(max(20, games)):
        pos = positions(random_order(rng))
        ends.append(min(a for a in (completion_index(n, pos) for n in needs) if a is not None))
    ends.sort()
    pick = lambda q: ends[min(len(ends) - 1, int(len(ends) * q))]  # noqa: E731
    return (pick(0.25), pick(0.5), pick(0.75))


def directed_order(cards: dict, masks: Sequence[Iterable[int]], winner_id, rng: Optional[random.Random] = None, target: Optional[int] = None, attempts: int = 60) -> tuple:
    """(orden de las 75 balotas, balota T en la que gana `winner_id`). Garantiza que el ganador completa la figura exactamente en T y que ningún otro cartón de `cards` la completa en T o antes.
    `target` = balota deseada (por defecto, dentro de la ventana natural); si no cabe se usa la más cercana posible."""
    rng = rng or random.SystemRandom()
    if winner_id not in cards:
        raise Impossible("El cartón ganador no está en juego")
    win_needs = card_needs(cards[winner_id], masks)
    others = {cid: card_needs(c, masks) for cid, c in cards.items() if cid != winner_id}
    if target is None:
        early, typical, late = natural_window(cards, masks, rng, 120)
        target = rng.randint(max(early, 1), max(late, early, 1))
    all_balls = list(range(1, BALLS + 1))
    for _ in range(attempts):
        goal = rng.choice(win_needs)                       # con qué línea/figura gana
        if not goal:
            continue
        drawn = set(goal)
        if any(completes(n, drawn) for n in others.values()):
            continue                                       # otro cartón completaría con esos mismos números: probar otra máscara
        last = rng.choice(sorted(goal))                    # la balota del «¡bingo!»
        before = drawn - {last}
        if completes(win_needs, before):
            continue
        fillers = [b for b in all_balls if b not in drawn]
        rng.shuffle(fillers)
        size = max(target, len(drawn))
        for b in fillers:
            if len(drawn) >= size:
                break
            trial = drawn | {b}
            if completes(win_needs, trial - {last}) or any(completes(n, trial) for n in others.values()):
                continue                                   # esa balota le daría el bingo a otro (o al ganador antes de tiempo)
            drawn = trial
        head = [b for b in drawn if b != last]
        rng.shuffle(head)
        tail = [b for b in all_balls if b not in drawn]
        rng.shuffle(tail)
        order = head + [last] + tail
        at, who = first_winners(cards, masks, order)
        if at == len(head) + 1 and who == [winner_id]:
            return order, at
    raise Impossible("No se puede garantizar ese ganador con los cartones en juego (¿hay cartones repetidos o la figura es demasiado pequeña?)")
