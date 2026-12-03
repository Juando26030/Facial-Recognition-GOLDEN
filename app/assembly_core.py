"""Reglas de la asamblea (docs/30, fase 6). Módulo PURO (sin base de datos): quórum, conteo ponderado de una pregunta y distancia al área delimitada.

Cada votante tiene un PESO (coeficiente) = el propio más el «peso extra» que la asamblea le haya dado. Quien lleva un poder vota también por su representado: son votos separados, cada uno con
el peso de su dueño, así el resultado distingue lo propio de lo que llega por poder.
Mayorías (sobre PESO):
  simple      gana la opción con más peso entre los votos válidos emitidos (en sí/no: «sí» > «no»; las abstenciones no cuentan)
  absolute    la opción necesita más de la mitad del peso PRESENTE (presentes + representados por poder)
  qualified   la opción necesita al menos X % del peso TOTAL de la asamblea (todos los coeficientes, estén o no)
Un voto anulado (fuera del área delimitada o sin ubicación) no cuenta para ninguna opción, pero sí queda registrado."""
import math
from decimal import Decimal
from typing import Optional

KINDS = ("yes_no", "single", "multiple")
MAJORITIES = ("simple", "absolute", "qualified")
YES_NO = (("yes", "Sí"), ("no", "No"), ("abstain", "Abstención"))
HUNDRED = Decimal(100)


def D(v) -> Decimal:
    if v is None or v == "":
        return Decimal(0)
    return v if isinstance(v, Decimal) else Decimal(str(v))


def pct(part, whole) -> float:
    whole = D(whole)
    return float((D(part) / whole * HUNDRED).quantize(Decimal("0.01"))) if whole > 0 else 0.0


def quorum(*, total_weight, present_weight, total_people: int, present_people: int, basis: str = "weight", percent=50) -> dict:
    """¿Hay quórum? `basis` weight = por coeficientes · people = por número de personas. Se cumple con MÁS del `percent` % (50 = la mitad más algo)."""
    value = pct(present_weight, total_weight) if basis == "weight" else pct(present_people, total_people)
    return {"basis": basis, "required": float(percent), "weight_percent": pct(present_weight, total_weight), "people_percent": pct(present_people, total_people),
            "present_weight": float(D(present_weight)), "total_weight": float(D(total_weight)), "present_people": present_people, "total_people": total_people,
            "reached": value > float(percent) or (float(percent) >= 100 and value >= 100)}


def tally(*, kind: str, options: list, votes: list, majority: str = "simple", majority_percent=50, total_weight=0, present_weight=0) -> dict:
    """Resultado de una pregunta. `options` = [{id, text}] · `votes` = [{options: [ids], weight, status}] (status valid | annulled).
    Devuelve por opción su peso y número de votos, los porcentajes sobre lo emitido, y la decisión según la mayoría pedida."""
    by = {o["id"]: {"id": o["id"], "text": o["text"], "weight": Decimal(0), "votes": 0} for o in options}
    cast_w, cast_n, annulled = Decimal(0), 0, 0
    for v in votes:
        if v.get("status") == "annulled":
            annulled += 1
            continue
        w = D(v.get("weight"))
        cast_w += w
        cast_n += 1
        for oid in dict.fromkeys(v.get("options") or []):
            if oid in by:
                by[oid]["weight"] += w
                by[oid]["votes"] += 1
    counted = cast_w if kind != "yes_no" else sum((by[k]["weight"] for k in ("yes", "no") if k in by), Decimal(0))      # en sí/no la abstención no entra a la base de la mayoría simple
    rows = [{"id": o["id"], "text": o["text"], "weight": float(o["weight"]), "votes": o["votes"], "percent": pct(o["weight"], cast_w)} for o in by.values()]
    contenders = [o for o in by.values() if not (kind == "yes_no" and o["id"] == "abstain")]
    top = max(contenders, key=lambda o: o["weight"], default=None)
    tie = bool(top) and sum(1 for o in contenders if o["weight"] == top["weight"]) > 1
    if majority == "absolute":
        base, need = D(present_weight), Decimal(50)
        ok = lambda o: base > 0 and o["weight"] * 2 > base  # noqa: E731
    elif majority == "qualified":
        base, need = D(total_weight), D(majority_percent)
        ok = lambda o: base > 0 and o["weight"] * HUNDRED >= base * need  # noqa: E731
    else:
        base, need = counted, Decimal(50)
        ok = lambda o: o["weight"] > 0 and not tie  # noqa: E731
    winner = top if top is not None and top["weight"] > 0 and not tie and ok(top) else None
    if kind == "yes_no":
        yes = by.get("yes")
        approved: Optional[bool] = bool(yes and winner is yes)
        decision = "Aprobada" if approved else ("Empate" if tie and majority == "simple" else "No aprobada")
    else:
        approved = None
        decision = f"Gana: {winner['text']}" if winner else ("Empate" if tie else "Ninguna opción alcanza la mayoría")
    return {"options": rows, "cast_weight": float(cast_w), "cast_votes": cast_n, "annulled": annulled, "base_weight": float(base), "needed_percent": float(need), "majority": majority,
            "winner": winner["id"] if winner else None, "approved": approved, "decision": decision if cast_n else "Sin votos"}


def distance_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Metros entre dos puntos (fórmula del semiverseno)."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def inside_area(geo: Optional[dict], lat, lng, accuracy=None) -> tuple:
    """(¿vale el voto?, motivo si no). Sin área encendida siempre vale. Con área: sin ubicación o fuera del radio → no vale. La imprecisión que reporta el celular se le concede
    hasta un tope de 100 m (un GPS bajo techo puede errar varias decenas de metros)."""
    if not geo or not geo.get("enabled"):
        return True, ""
    if lat is None or lng is None:
        return False, "sin ubicación"
    try:
        d = distance_m(float(geo["lat"]), float(geo["lng"]), float(lat), float(lng))
        slack = min(max(float(accuracy or 0), 0.0), 100.0)
        return (True, "") if d <= float(geo.get("radius_m") or 0) + slack else (False, f"fuera del área ({int(d)} m)")
    except (TypeError, ValueError, KeyError):
        return False, "sin ubicación"
