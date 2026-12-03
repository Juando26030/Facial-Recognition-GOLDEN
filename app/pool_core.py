"""Reglas de la polla (docs/30, fase 7). Módulo PURO (sin base de datos): puntos de un pronóstico, cierre de un enfrentamiento y orden de la tabla.

Tres tipos de enfrentamiento:
  versus    A contra B con marcador (fútbol, baloncesto, lo que sea): marcador exacto > ganador con la misma diferencia > solo el resultado (gana A, empate o gana B)
  options   una lista de opciones y una sola correcta (campeón, goleador, quién gana el reality…)
  trivia    igual que options, pero es una pregunta de conocimiento
Comodín: duplica los puntos del enfrentamiento donde la persona lo puso (uno por fase). Bono de fase: lo gana quien acertó el RESULTADO de todos los versus de la fase.
Desempate configurable, en orden: `exact` (más marcadores exactos), `hits` (más aciertos de cualquier tipo), `first` (quien se inscribió primero)."""
from datetime import datetime, timedelta
from typing import Optional

KINDS = ("versus", "options", "trivia")
DEFAULT_POINTS = {"exact": 5, "diff": 3, "winner": 2, "joker": True}
TIEBREAKS = ("exact", "hits", "first")
DEFAULT_TIEBREAK = ["exact", "hits", "first"]


def outcome(home: int, away: int) -> int:
    return (home > away) - (home < away)


def versus_points(result: Optional[tuple], guess: Optional[tuple], points: dict) -> tuple:
    """(puntos, tipo de acierto: 'exact' | 'diff' | 'winner' | '') de un pronóstico de marcador."""
    if result is None or guess is None:
        return 0, ""
    rh, ra = result
    gh, ga = guess
    if (rh, ra) == (gh, ga):
        return int(points.get("exact", 0)), "exact"
    if outcome(rh, ra) != outcome(gh, ga):
        return 0, ""
    if rh - ra == gh - ga:
        return int(points.get("diff", 0)), "diff"
    return int(points.get("winner", 0)), "winner"


def score(*, kind: str, result: Optional[dict], guess: Optional[dict], points: dict, match_points: int = 0, joker: bool = False) -> dict:
    """{points, hit}: puntos de UN pronóstico. `result`/`guess` = {"home", "away"} en versus, {"option"} en los demás. Sin resultado o sin pronóstico: 0."""
    if not result or not guess:
        return {"points": 0, "hit": ""}
    if kind == "versus":
        try:
            pts, hit = versus_points((int(result["home"]), int(result["away"])), (int(guess["home"]), int(guess["away"])), points)
        except (KeyError, TypeError, ValueError):
            return {"points": 0, "hit": ""}
    else:
        ok = result.get("option") is not None and str(result.get("option")) == str(guess.get("option"))
        pts, hit = (int(match_points or 0), "option") if ok else (0, "")
    if joker and points.get("joker", True):
        pts *= 2
    return {"points": pts, "hit": hit}


def closes_at(starts_at: Optional[datetime], close_minutes: int) -> Optional[datetime]:
    return starts_at - timedelta(minutes=max(0, int(close_minutes or 0))) if starts_at else None


def is_open(starts_at: Optional[datetime], close_minutes: int, now: datetime, has_result: bool = False) -> bool:
    """¿Todavía se puede pronosticar? Hasta `close_minutes` antes de la hora; sin hora, hasta que se cargue el resultado."""
    if has_result:
        return False
    limit = closes_at(starts_at, close_minutes)
    return limit is None or now < limit


def phase_bonus(versus_hits: list, bonus: int) -> int:
    """Bono de la fase: `versus_hits` = por cada versus YA jugado de la fase, si la persona acertó el resultado. Se gana solo con todos acertados (y al menos uno)."""
    return int(bonus or 0) if versus_hits and all(versus_hits) else 0


def rank(rows: list, tiebreak: Optional[list] = None) -> list:
    """Ordena la tabla y pone el puesto. `rows` = [{id, points, exact, hits, joined}] (`joined` = orden de inscripción). Empate total = mismo puesto."""
    order = [t for t in (tiebreak or DEFAULT_TIEBREAK) if t in TIEBREAKS]

    def key(r):
        k = [-int(r.get("points", 0))]
        for t in order:
            k.append(-int(r.get("exact", 0)) if t == "exact" else -int(r.get("hits", 0)) if t == "hits" else int(r.get("joined", 0)))
        return tuple(k)
    out, prev, place = [], None, 0
    for i, r in enumerate(sorted(rows, key=key), start=1):
        k = key(r)
        if k != prev:
            place, prev = i, k
        out.append({**r, "place": place})
    return out


# ------------------------------------------------------------------ entrar con un código por correo (3-dic-2026)
CODE_MINUTES = 10


def code_window(now_ts: float) -> int:
    return int(now_ts // (CODE_MINUTES * 60))


def login_code(secret: bytes, participant_token: str, window: int) -> str:
    """Código de 6 dígitos para entrar a la polla: firma (HMAC-SHA256) del enlace personal del participante y de la ventana de 10 minutos. No se guarda en ninguna parte: se vuelve a
    calcular al comprobarlo. Regenerar el enlace del participante invalida sus códigos."""
    import hashlib
    import hmac
    digest = hmac.new(secret, f"pool-login-v1|{participant_token}|{window}".encode(), hashlib.sha256).digest()
    return f"{int.from_bytes(digest[:4], 'big') % 1000000:06d}"


def code_matches(secret: bytes, participant_token: str, code: str, now_ts: float) -> bool:
    """Vale el código de la ventana actual o el de la anterior (así uno pedido al final de una ventana no caduca en segundos)."""
    import hmac
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(code) != 6:
        return False
    w = code_window(now_ts)
    return any(hmac.compare_digest(login_code(secret, participant_token, x), code) for x in (w, w - 1))
